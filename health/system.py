"""
main.py - ties the health modules together: fixed schedule (design section 5),
the final task gate, the daily engine trigger, and the data the dashboard
card needs (design section 4).

Gate order for every task (strongest first):
    1. HALTED                      -> no
    2. task blacklisted            -> no
    3. SAFE_MODE and not 'city'    -> no
    4. outside the fixed schedule  -> no
    5. otherwise                   -> yes

Schedule config (control.json, edited from the dashboard):

    "schedule": {
      "tz": "Asia/Muscat",
      "[96LSIW85": {
        "max_hours_per_day": 8,
        "windows": [
          {"days": "mon-fri", "from": "08:00", "to": "12:00", "tasks": ["city"]},
          {"days": "mon-fri", "from": "18:00", "to": "22:00", "tasks": ["city", "attack_baulur"]},
          {"days": "sat-sun", "from": "10:00", "to": "14:00", "tasks": ["city"]}
        ]
      }
    }

A character with no entry in "schedule" has no time limit (state and
blacklist still apply). The schedule is deterministic: no random offsets.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone, tzinfo
from typing import Callable, Optional

from .circuit_breaker import HALT_MAX, CircuitBreaker
from .database import (CAT_CITY, CAT_FIELD, STATE_FULL, STATE_HALTED, STATE_SAFE,
                      HealthDB, HealthDBError, parse_ts, to_iso, utc_now)
from .statistical_engine import CorrelationEngine, format_report

log = logging.getLogger("health")

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
GROUPS = {CAT_CITY, CAT_FIELD, "all"}

# Zones without daylight saving, used if the zoneinfo database is missing
# (plain Windows Python has no tzdata unless the package is installed).
FIXED_ZONES = {"Asia/Muscat": 4, "Asia/Dubai": 4, "Asia/Riyadh": 3, "Asia/Qatar": 3,
               "Asia/Kuwait": 3, "Asia/Bahrain": 3, "UTC": 0}


def load_tz(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        if name in FIXED_ZONES:
            return timezone(timedelta(hours=FIXED_ZONES[name]))
        log.error("unknown time zone %r - using UTC", name)
        return timezone.utc


# --------------------------------------------------------------------------- #
# Fixed schedule
# --------------------------------------------------------------------------- #

class ScheduleError(ValueError):
    """Bad schedule configuration."""


def _parse_days(spec: str) -> set[int]:
    """'mon-fri', 'sat,sun', 'daily' -> set of weekday numbers (Mon = 0)."""
    spec = (spec or "").strip().lower()
    if spec in ("daily", "all", "*", ""):
        return set(range(7))
    out = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = (p.strip() for p in part.split("-", 1))
            if a not in DAY_NAMES or b not in DAY_NAMES:
                raise ScheduleError(f"bad day range {part!r}")
            i, j = DAY_NAMES.index(a), DAY_NAMES.index(b)
            k = i
            while True:                      # allows wrap, e.g. 'sat-mon'
                out.add(k)
                if k == j:
                    break
                k = (k + 1) % 7
        else:
            if part not in DAY_NAMES:
                raise ScheduleError(f"bad day {part!r}")
            out.add(DAY_NAMES.index(part))
    return out


def _parse_hhmm(s: str) -> time:
    try:
        h, m = (int(x) for x in str(s).split(":"))
        return time(h, m)
    except (ValueError, TypeError):
        raise ScheduleError(f"bad time {s!r} (use HH:MM)") from None


@dataclass
class Window:
    days: set[int]
    start: time
    end: time               # end <= start means the window runs past midnight
    tasks: set[str]

    def covers_task(self, task: str, category: str) -> bool:
        return "all" in self.tasks or task in self.tasks or category in self.tasks

    def contains(self, local: datetime) -> bool:
        t, wd = local.time(), local.weekday()
        if self.start < self.end:
            return wd in self.days and self.start <= t < self.end
        # past midnight: the part after start belongs to that day,
        # the part before end belongs to the previous day's window
        if t >= self.start:
            return wd in self.days
        if t < self.end:
            return (wd - 1) % 7 in self.days
        return False


@dataclass
class CharSchedule:
    max_hours_per_day: Optional[float]
    windows: list[Window]


class Schedule:
    """Parsed, validated fixed schedule for all characters."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        self.tz = load_tz(config.get("tz", "UTC"))
        self.chars: dict[str, CharSchedule] = {}
        for char, spec in config.items():
            if char == "tz":
                continue
            try:
                self.chars[char] = self._parse_char(spec)
            except ScheduleError as e:
                # A broken entry must not silently allow everything: no windows = nothing allowed.
                log.error("schedule for %s is invalid (%s) - no tasks allowed until fixed", char, e)
                self.chars[char] = CharSchedule(0, [])

    @staticmethod
    def _parse_char(spec: dict) -> CharSchedule:
        if not isinstance(spec, dict):
            raise ScheduleError("entry must be an object")
        mh = spec.get("max_hours_per_day")
        if mh is not None:
            try:
                mh = float(mh)
            except (TypeError, ValueError):
                raise ScheduleError(f"bad max_hours_per_day {mh!r}") from None
            if mh < 0:
                raise ScheduleError("max_hours_per_day must be >= 0")
        windows = []
        for w in spec.get("windows", []):
            tasks = {str(t).strip() for t in w.get("tasks", ["all"])}
            windows.append(Window(_parse_days(w.get("days", "daily")),
                                  _parse_hhmm(w.get("from", "00:00")),
                                  _parse_hhmm(w.get("to", "00:00")),
                                  tasks))
        return CharSchedule(mh, windows)

    def has(self, char: str) -> bool:
        return char in self.chars

    def in_window(self, char: str, task: str, category: str, now: datetime) -> bool:
        cs = self.chars.get(char)
        if cs is None:
            return True                      # no schedule configured -> no time limit
        local = parse_ts(now).astimezone(self.tz)
        return any(w.contains(local) and w.covers_task(task, category) for w in cs.windows)

    def max_hours(self, char: str) -> Optional[float]:
        cs = self.chars.get(char)
        return cs.max_hours_per_day if cs else None

    def next_window_start(self, char: str, now: datetime) -> Optional[datetime]:
        """Start of the next window (UTC) within 7 days, or None."""
        cs = self.chars.get(char)
        if not cs or not cs.windows:
            return None
        local_now = parse_ts(now).astimezone(self.tz)
        best = None
        for offset in range(8):
            d = local_now.date() + timedelta(days=offset)
            for w in cs.windows:
                if d.weekday() not in w.days:
                    continue
                start = datetime.combine(d, w.start, tzinfo=self.tz)
                if start > local_now and (best is None or start < best):
                    best = start
        return best.astimezone(timezone.utc) if best else None


# --------------------------------------------------------------------------- #
# Facade used by bot.py and the dashboard
# --------------------------------------------------------------------------- #

PROMPT = {
    "ar": "العب يدويًا (جمع موارد / برابرة) لاسترجاع العداد.",
    "en": "Play manually (Gathering / Barbarians) to restore score.",
}


class HealthSystem:
    def __init__(self, db_path: str = r"C:\RisBot\health.db",
                 schedule_config: Optional[dict] = None,
                 notify: Optional[Callable[[str], None]] = None,
                 clock: Callable[[], datetime] = utc_now):
        self.clock = clock
        self.notify = notify or (lambda msg: log.warning(msg))
        self.db = HealthDB(db_path)
        self.breaker = CircuitBreaker(self.db, notify=self.notify, clock=clock)
        self.engine = CorrelationEngine(self.db, alert=self.notify)
        self.schedule = Schedule(schedule_config)

    def reload_schedule(self, schedule_config: Optional[dict]) -> None:
        self.schedule = Schedule(schedule_config)

    # ---- inputs from bot.py ---------------------------------------------- #

    def record_task_run(self, char: str, task: str, start, end, result: str = "ok") -> None:
        try:
            self.db.add_task_run(char, task, start, end, result)
        except (HealthDBError, ValueError) as e:
            log.error("cannot record task run %s/%s: %s", char, task, e)

    def record_score(self, char: str, score, ts=None) -> None:
        """After a successful conduct read. Runs the engine when a review day was recorded."""
        try:
            judged = self.breaker.record_score(char, score, ts)
        except (HealthDBError, ValueError) as e:
            log.error("cannot record score for %s: %s", char, e)
            return
        if judged:
            results = self.engine.run(char)
            log.info(format_report(char, results))

    def hourly_tick(self, char: str) -> None:
        """Call every hour and after a failed read: applies the 24 h fail-safe."""
        try:
            self.breaker.check_stale(char)
        except HealthDBError as e:
            log.error("stale check failed for %s: %s", char, e)

    # ---- gates ------------------------------------------------------------ #

    def allowed(self, char: str, task: str, now: Optional[datetime] = None) -> bool:
        """
        Call before each task and between steps of long tasks. When it turns
        False mid-task, the bot finishes the current step and stops (no
        mid-march abandon). Any database error -> False (fail closed).
        """
        now = parse_ts(now) if now is not None else self.clock()
        try:
            if not self.breaker.allowed_by_state(char, task):
                return False
            cat = self.db.category(char, task)
            if not self.schedule.in_window(char, task, cat, now):
                return False
            mh = self.schedule.max_hours(char)
            if mh is not None:
                used = self.db.minutes_on_day(char, now.date().isoformat()) / 60.0
                if used >= mh:
                    return False
            return True
        except HealthDBError as e:
            log.error("gate failed for %s/%s: %s - task blocked", char, task, e)
            return False

    def can_switch_to(self, char: str) -> bool:
        try:
            return self.breaker.can_switch_to(char)
        except HealthDBError as e:
            log.error("switch check failed for %s: %s", char, e)
            return False

    # ---- operator actions (dashboard) ------------------------------------ #

    def operator_override(self, char: str, target: str) -> tuple[bool, str]:
        try:
            return self.breaker.operator_override(char, target)
        except HealthDBError as e:
            return False, f"database error: {e}"

    def operator_clear_blacklist(self, char: str, task: str) -> tuple[bool, str]:
        try:
            if not self.db.clear_blacklist(char, task):
                return False, f"{task} is not blacklisted for {char}"
            st = self.breaker.get_state(char).state
            self.db.log_state(char, st, st, f"blacklist cleared: {task}", "operator", self.clock())
            return True, f"{task} cleared for {char}"
        except HealthDBError as e:
            return False, f"database error: {e}"

    # ---- dashboard data --------------------------------------------------- #

    def dashboard_card(self, char: str, lang: str = "en") -> dict:
        """Everything the character card needs, as plain JSON-able data."""
        now = self.clock()
        try:
            st = self.breaker.get_state(char)
            score = st.last_score
            yesterday = (now.date() - timedelta(days=1)).isoformat()
            used_h = self.db.minutes_on_day(char, now.date().isoformat()) / 60.0
            mh = self.schedule.max_hours(char)
            nxt = self.schedule.next_window_start(char, now)
            return {
                "char": char,
                "score": score,
                "tier_colour": tier_colour(score),
                "delta_since_yesterday": self.breaker.delta_since_yesterday(char),
                "sparkline_14d": self.sparkline(char, 14),
                "state": st.state,
                "state_since_utc": to_iso(st.since),
                "state_reason": st.reason,
                "prompt": PROMPT.get(lang, PROMPT["en"]) if st.state != STATE_FULL else None,
                "yesterday_utc": yesterday,
                "yesterday_tasks": [{"task": t, "minutes": round(m)} for t, m in
                                    self.db.minutes_by_task(char, yesterday)],
                "blacklist": self.db.blacklisted_tasks(char),
                "buttons": {
                    "full_operation": st.state != STATE_FULL and score == 100,
                    "resume_safe_mode": st.state == STATE_HALTED and score is not None and score > HALT_MAX,
                },
                "schedule": {
                    "configured": self.schedule.has(char),
                    "next_window_utc": to_iso(nxt) if nxt else None,
                    "hours_used_today_utc": round(used_h, 2),
                    "hours_left_today_utc": None if mh is None else round(max(0.0, mh - used_h), 2),
                },
            }
        except HealthDBError as e:
            log.error("dashboard card failed for %s: %s", char, e)
            return {"char": char, "error": str(e)}

    def sparkline(self, char: str, days: int = 14) -> list[Optional[int]]:
        """Last reading of each UTC day, oldest first; None where there was no reading."""
        start = datetime.combine(self.clock().date() - timedelta(days=days - 1), time(0), tzinfo=timezone.utc)
        by_day: dict[str, int] = {}
        for r in self.db.readings_since(char, start):
            by_day[r.ts.date().isoformat()] = r.score   # readings come oldest first
        return [by_day.get((start.date() + timedelta(days=i)).isoformat()) for i in range(days)]


def tier_colour(score: Optional[int]) -> str:
    if score is None:
        return "grey"
    if score >= 100:
        return "green"
    if score > HALT_MAX:
        return "amber"
    return "red"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    hs = HealthSystem(":memory:", {"tz": "Asia/Muscat"})
    print(hs.dashboard_card("[96LSIW85"))
