"""
circuit_breaker.py - safety state machine and conduct score monitoring
(design sections 2 and 3).

States per character:
    FULL_OPERATION  - all approved tasks (score 100 and operator released it)
    SAFE_MODE       - city tasks only
    HALTED          - the bot does nothing on this character

Automatic transitions only go DOWN:
    FULL_OPERATION --(score <= 99)--> SAFE_MODE
    any            --(score <= 80)--> HALTED
    FULL_OPERATION --(no successful reading for 24 h)--> SAFE_MODE
Upward transitions are operator-only:
    -> FULL_OPERATION  only if the last score is 100
    -> SAFE_MODE       only if the last score is >= 81
A character seen for the first time starts in SAFE_MODE.

Review attribution: the game reviews at 06:55 UTC on day D and judges day D-1.
When a 06:55 moment falls between two readings, the score difference is
written to review_day for the judged day. If one gap spans more than one
review, every judged day in it is marked ambiguous (the latest carries the delta).
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone
from typing import Callable, Optional

from .database import (CAT_CITY, STATE_FULL, STATE_HALTED, STATE_SAFE, CharState,
                      HealthDB, HealthDBError, day_key, parse_ts, to_iso, utc_now)

log = logging.getLogger("health.breaker")

REVIEW_TIME_UTC = time(6, 55)
STALE_AFTER = timedelta(hours=24)
SAFE_MAX = 85    # v619 (owner, 5 Dec): score <= 85 -> SAFE_MODE (was 99)
HALT_MAX = 80    # score <= 80  -> HALTED
AUTO_UP = True   # v619 (owner): automatic both ways, no buttons - the state follows the score
FORCE_SAFE = set()   # characters the owner keeps in safe mode whatever the score (rewards only)


def review_moments_between(prev: datetime, now: datetime) -> list[datetime]:
    """All 06:55 UTC moments m with prev < m <= now, oldest first."""
    prev, now = parse_ts(prev), parse_ts(now)
    out = []
    d = prev.date()
    while d <= now.date():
        m = datetime.combine(d, REVIEW_TIME_UTC, tzinfo=timezone.utc)
        if prev < m <= now:
            out.append(m)
        d += timedelta(days=1)
    return out


class CircuitBreaker:
    """
    Owns the per-character state. bot.py should:
      * call record_score() after every successful conduct read,
      * call check_stale() every hour (and on a failed read),
      * call allowed() before every task and between steps of long tasks,
      * call can_switch_to() before switching to a character.
    """

    def __init__(self, db: HealthDB,
                 notify: Optional[Callable[[str], None]] = None,
                 clock: Callable[[], datetime] = utc_now):
        self.db = db
        self.notify = notify or (lambda msg: log.warning(msg))
        self.clock = clock

    # ------------------------------------------------------------------ #
    # State access
    # ------------------------------------------------------------------ #

    def get_state(self, char: str) -> CharState:
        """Current state; an unknown character is created in SAFE_MODE."""
        st = self.db.get_state(char)
        if st is None:
            now = self.clock()
            self.db.write_state(char, STATE_SAFE, "new character, no reading yet", now)
            self.db.log_state(char, None, STATE_SAFE, "new character, no reading yet", "auto", now)
            st = self.db.get_state(char)
        return st

    def _transition(self, char: str, new: str, reason: str, by: str) -> None:
        old = self.get_state(char).state
        if old == new:
            return
        now = self.clock()
        self.db.write_state(char, new, reason, now)
        self.db.log_state(char, old, new, reason, by, now)
        log.info("%s: %s -> %s (%s, by %s)", char, old, new, reason, by)
        if new in (STATE_SAFE, STATE_HALTED):
            try:
                self.notify(self.alert_text(char, old, new))
            except Exception as e:  # an alert failure must never stop the safety logic
                log.error("alert failed for %s: %s", char, e)

    # ------------------------------------------------------------------ #
    # Score monitoring
    # ------------------------------------------------------------------ #

    def record_score(self, char: str, score, ts=None) -> list[str]:
        """
        Store a successful reading, attribute any 06:55 review in the gap,
        and apply the automatic (downward) transitions.

        Returns the list of UTC days that were written to review_day
        (non-empty means the daily engine should run).
        """
        try:
            score = int(score)
        except (TypeError, ValueError):
            raise ValueError(f"bad conduct score {score!r}") from None
        if not 0 <= score <= 100:
            raise ValueError(f"conduct score out of range: {score}")
        ts = parse_ts(ts) if ts is not None else self.clock()

        self.get_state(char)                       # make sure the row exists
        prev = self.db.last_reading(char, before=ts)
        self.db.save_reading(char, ts, score)
        judged = self._attribute_reviews(char, prev, ts, score) if prev else []
        newest = self.db.last_reading(char)
        if newest and newest.ts > ts:
            # A late, out-of-order reading: stored for history only.
            log.warning("%s: reading at %s is older than the latest one - state not changed", char, to_iso(ts))
            return judged
        self.db.set_last_score(char, score)   # before transitions, so the alert shows it
        self._on_score(char, score)
        return judged

    def _attribute_reviews(self, char, prev, ts, score) -> list[str]:
        moments = review_moments_between(prev.ts, ts)
        if not moments:
            return []
        delta = score - prev.score
        ambiguous = len(moments) > 1
        days = []
        for i, m in enumerate(moments):
            judged_day = (m.date() - timedelta(days=1)).isoformat()
            is_latest = i == len(moments) - 1
            d = delta if is_latest else 0
            self.db.upsert_review_day(
                char, judged_day,
                delta=d,
                penalised=(d < 0),
                bot_on=self.db.minutes_on_day(char, judged_day) > 0,
                ambiguous=ambiguous,
            )
            days.append(judged_day)
        if ambiguous:
            log.warning("%s: reading gap %s..%s spans %d reviews - days marked ambiguous",
                        char, to_iso(prev.ts), to_iso(ts), len(moments))
        return days

    def _on_score(self, char: str, score: int) -> None:
        state = self.get_state(char).state
        if AUTO_UP:                                    # v619: the state is a function of the score
            want = STATE_HALTED if score <= HALT_MAX else STATE_SAFE if score <= SAFE_MAX else STATE_FULL
            if want == STATE_FULL and char in FORCE_SAFE:
                want = STATE_SAFE
            if want != state:
                why = f"score {score}" if not (want == STATE_SAFE and char in FORCE_SAFE and score > SAFE_MAX) \
                    else f"score {score} - kept in safe mode by the owner (rewards only)"
                self._transition(char, want, why, "auto")
            return
        if score <= HALT_MAX and state != STATE_HALTED:
            self._transition(char, STATE_HALTED, f"score {score}", "auto")
        elif score <= SAFE_MAX and state == STATE_FULL:
            self._transition(char, STATE_SAFE, f"score {score}", "auto")

    def check_stale(self, char: str) -> bool:
        """
        Fail-safe: if there has been no successful reading for 24 h, a character
        in FULL_OPERATION goes to SAFE_MODE. Returns True if it moved.
        Unknown characters are already SAFE_MODE from get_state().
        """
        st = self.get_state(char)
        if st.state != STATE_FULL:
            return False
        last = self.db.last_reading(char)
        ref = last.ts if last else st.since
        if self.clock() - ref >= STALE_AFTER:
            self._transition(char, STATE_SAFE, "no score reading for 24 h", "auto")
            return True
        return False

    # ------------------------------------------------------------------ #
    # Operator
    # ------------------------------------------------------------------ #

    def operator_override(self, char: str, target: str) -> tuple[bool, str]:
        """Dashboard-only upward (or sideways) move. Returns (ok, message)."""
        st = self.get_state(char)
        score = st.last_score
        if score is None:
            return False, "no conduct reading yet"
        if target == STATE_FULL:
            if score != 100:
                return False, "score is not 100"
        elif target == STATE_SAFE:
            if score <= HALT_MAX:
                return False, "score is 80 or less"
        else:
            return False, f"operator cannot set {target}"
        if st.state == target:
            return False, f"already {target}"
        self._transition(char, target, "operator", "operator")
        return True, f"{char} -> {target}"

    # ------------------------------------------------------------------ #
    # Gates
    # ------------------------------------------------------------------ #

    def allowed_by_state(self, char: str, task: str) -> bool:
        """State and blacklist only (the schedule is applied in main.py, after this)."""
        st = self.get_state(char).state
        if st == STATE_HALTED:
            return False
        if self.db.is_blacklisted(char, task):
            return False
        if st == STATE_SAFE:
            return self.db.category(char, task) == CAT_CITY
        return True

    def can_switch_to(self, char: str) -> bool:
        """HALTED characters are not switched to at all."""
        return self.get_state(char).state != STATE_HALTED

    # ------------------------------------------------------------------ #
    # Reporting
    # ------------------------------------------------------------------ #

    def delta_since_yesterday(self, char: str) -> Optional[int]:
        """Latest score minus the last reading taken before today 00:00 UTC."""
        last = self.db.last_reading(char)
        if not last:
            return None
        today0 = datetime.combine(self.clock().date(), time(0), tzinfo=timezone.utc)
        before = self.db.last_reading(char, before=today0)
        return None if before is None else last.score - before.score

    def alert_text(self, char: str, old: str, new: str) -> str:
        y = (self.clock().date() - timedelta(days=1)).isoformat()
        st = self.db.get_state(char)
        score = st.last_score if st and st.last_score is not None else "?"
        d = self.delta_since_yesterday(char)
        try:
            rows = self.db.minutes_by_task(char, y)
        except HealthDBError:
            rows = []
        body = "\n".join(f"• {t}: {m:.0f} min" for t, m in rows) or "• (no bot tasks)"
        return (f"⚠️ {char}: {old} → {new}\n"
                f"Score {score} ({'' if d is None else f'{d:+d}'})\n"
                f"Tasks on {y} UTC:\n{body}")
