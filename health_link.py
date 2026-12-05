"""v617 (owner, 5 Dec): Account Health & Risk Mitigation - the glue between bot.py and the health package.

health/ (database, statistical_engine, circuit_breaker, system) is the design in the project doc
crownbot-account-health-design.md. This file:
  * keeps one HealthSystem on state/health.db (SQLite, Python's own - nothing to install),
  * puts every bot routine in the risk matrix: FIELD_TASKS -> field / HIGH, the rest -> city / UNKNOWN,
  * answers allowed(task) before every task (HALTED / blacklist / SAFE_MODE = city only),
  * records every finished task (minutes per character per UTC day) and every Conduct reading,
  * asks for a Conduct reading right after the 06:55 UTC review,
  * gives the dashboard its cards and takes the operator's buttons.
The bot's own fixed schedule (the dashboard's Scheduler) stays the schedule: it already runs before this.
Every failure here is logged and the bot carries on - except allowed(), which fails closed for field tasks.
"""

import datetime
import os
import time

from common import log, BASE

DB_PATH = os.path.join(BASE, "state", "health.db")
FIELD = set()                       # bot.py fills it: FIELD_TASKS | MARCH_ROUTINES (no "import bot" here)
ALWAYS = {"conduct_watch"}          # reading the score is monitoring: it runs in every state
_HS = [None]
_SEEDED = set()
_LAST_REVIEW_READ = [""]


def _notify(text):
    try:
        import smart
        smart.notify("info", text)
    except Exception:
        pass
    try:
        import telegram_link
        telegram_link.notify(text)
    except Exception:
        pass


def hs():
    if _HS[0] is None:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        from health.system import HealthSystem
        _HS[0] = HealthSystem(DB_PATH, None, notify=_notify)
    return _HS[0]


def char():
    try:
        import smart
        return smart._char_key() or "default"
    except Exception:
        return "default"


def _ensure(task):
    """The routine's global row in the risk matrix (never overwrites what is there)."""
    if task in _SEEDED:
        return
    field = task in FIELD
    from health.database import GLOBAL, CAT_FIELD, CAT_CITY, RISK_HIGH, RISK_UNKNOWN, to_iso, utc_now
    db = hs().db
    with db._tx("seed task") as c:
        c.execute("INSERT OR IGNORE INTO task_risk(char, task, category, risk, updated_utc) VALUES (?,?,?,?,?)",
                  (GLOBAL, task, CAT_FIELD if field else CAT_CITY, RISK_HIGH if field else RISK_UNKNOWN,
                   to_iso(utc_now())))
    _SEEDED.add(task)


TASK_CAP = {}                         # v626 (owner): {routine: most runs per character per UTC day}; 0 = no limit
DEFAULT_CAP = {"gather": 7}           # gathering: 7 a day per character unless the dashboard says otherwise


def set_task_caps(tasks):
    """bot.py, every round: each task's max_per_day (the dashboard option), else DEFAULT_CAP."""
    TASK_CAP.clear()
    for t in tasks or []:
        r = t.get("routine")
        v = t.get("max_per_day", DEFAULT_CAP.get(r))
        try:
            v = int(v)
        except Exception:
            continue
        if v > 0:
            TASK_CAP[r] = v


def runs_today(c, task):
    """Runs of this task this character started today (UTC), from the health database."""
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    rows = hs().db._query("runs today", "SELECT COUNT(*) AS n FROM task_run WHERE char=? AND task=? AND substr(start_utc,1,10)=?",
                          (c, task, day))
    return int(rows[0]["n"]) if rows else 0


def allowed(task):
    """(ok, why). Field tasks are blocked if the health system cannot answer; city tasks then go on."""
    if task in ALWAYS:
        return True, ""
    try:
        _ensure(task)
        c = char()
        s = hs()
        cap = TASK_CAP.get(task, 0)                          # v626: the owner's per-task daily limit
        if cap > 0:
            n = runs_today(c, task)
            if n >= cap:
                return False, f"daily limit reached for {c} ({n}/{cap} today, UTC)"
        if s.allowed(c, task):
            return True, ""
        st = s.breaker.get_state(c).state
        if s.db.is_blacklisted(c, task):
            return False, f"blacklisted for {c} (account health)"
        return False, f"{c} is in {st} (account health)"
    except Exception as e:
        log(f"  health: gate error ({e!r})")
        if task in FIELD:
            return False, "health check failed - field tasks wait"
        return True, ""


def record_task(task, t0, t1, ok):
    try:
        _ensure(task)
        s = hs()
        s.db.add_task_run(char(), task, datetime.datetime.fromtimestamp(t0, datetime.timezone.utc),
                          datetime.datetime.fromtimestamp(t1, datetime.timezone.utc),
                          "failed" if ok is False else "ok")
    except Exception as e:
        log(f"  health: task not recorded ({e!r})")


def record_score(v):
    try:
        hs().record_score(char(), int(v))
    except Exception as e:
        log(f"  health: score not recorded ({e!r})")


def set_force_safe(names):
    """v619: the characters the owner keeps in safe mode (rotation slots with "safe": true)."""
    from health import circuit_breaker as cb
    cb.FORCE_SAFE.clear()
    cb.FORCE_SAFE.update(n for n in (names or []) if n)


def tick():
    """Every round: the 24 h no-reading fail-safe, and a kept-safe character that is still FULL goes to SAFE."""
    try:
        from health import circuit_breaker as cb
        c = char()
        st = hs().breaker.get_state(c)
        if c in cb.FORCE_SAFE and st.state == "FULL_OPERATION":
            hs().breaker._transition(c, "SAFE_MODE", "kept in safe mode by the owner (rewards only)", "auto")
        hs().hourly_tick(char())
    except Exception as e:
        log(f"  health: tick failed ({e!r})")


def review_read_due():
    """True once a day, the first round after 06:55 UTC: the Conduct score is read right after the review."""
    now = datetime.datetime.now(datetime.timezone.utc)
    key = now.date().isoformat()
    if now.time() < datetime.time(6, 57) or _LAST_REVIEW_READ[0] == key:
        return False
    try:
        last = hs().db.last_reading(char())
        rev = datetime.datetime.combine(now.date(), datetime.time(6, 55), tzinfo=datetime.timezone.utc)
        if last and last.ts >= rev:
            _LAST_REVIEW_READ[0] = key
            return False
    except Exception:
        pass
    _LAST_REVIEW_READ[0] = key
    return True


def can_switch_to(name):
    try:
        return hs().can_switch_to(name)
    except Exception:
        return True


def cards(lang="en"):
    """Dashboard data: one card per character the system knows."""
    out = {}
    try:
        s = hs()
        rows = s.db._query("cards", "SELECT char FROM char_state ORDER BY char")
        for r in rows:
            if r["char"] == "default":                       # the moment before the bot knew the character
                continue
            out[r["char"]] = s.dashboard_card(r["char"], lang)
        out["_current"] = char()
    except Exception as e:
        out["_error"] = repr(e)[:160]
    return out


def publish():
    try:
        import control
        control.CITY["health"] = cards()
    except Exception as e:
        log(f"  health: cards not published ({e!r})")


def action(do, p):
    """Dashboard buttons. do: health_override {char, target} / health_clear_blacklist {char, task}."""
    p = p or {}
    c = str(p.get("char") or char())
    s = hs()
    if do == "health_override":
        ok, msg = s.operator_override(c, str(p.get("target") or ""))
    elif do == "health_clear_blacklist":
        ok, msg = s.operator_clear_blacklist(c, str(p.get("task") or ""))
    else:
        return False, "unknown"
    log(f"  health: operator {do} {c}: {msg}")
    publish()
    return ok, msg
