"""v645 (owner, 6 Dec): daily limits counted per character per UTC day (scouts sent, fort rallies launched).
LIMITS is filled by bot.py every round from each task's max_per_day (defaults below); 0 = no limit."""
import datetime
import os

from common import BASE, load_json, save_json, log

PATH = os.path.join(BASE, "state", "daily_counts.json")
DEFAULTS = {"scout": 10, "rally_fort": 15, "alliance_help": 100}   # v706: 100 helps a day (FanBot default)
LIMITS = dict(DEFAULTS)


def _who():
    try:
        import health_link
        return health_link.char() or "default"
    except Exception:
        return "default"


def _day():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def set_limits(tasks):
    for k, dv in DEFAULTS.items():
        t = next((x for x in tasks or [] if x.get("routine") == k), None) or {}
        try:
            LIMITS[k] = int(t.get("max_per_day", dv))
        except Exception:
            LIMITS[k] = dv


def count(kind):
    d = load_json(PATH, {}) or {}
    return int(((d.get(_day()) or {}).get(_who()) or {}).get(kind, 0))


def bump(kind, n=1):
    d = load_json(PATH, {}) or {}
    day = _day()
    d = {day: d.get(day) or {}}                       # only today is kept
    me = d[day].setdefault(_who(), {})
    me[kind] = int(me.get(kind, 0)) + int(n)
    save_json(PATH, d)
    return me[kind]


def reached(kind, what):
    """True (and one log line) when today's limit for this character is reached."""
    cap = int(LIMITS.get(kind, 0) or 0)
    if cap <= 0:
        return False
    n = count(kind)
    if n >= cap:
        log(f"  - {kind}: today's limit reached for {_who()} ({n}/{cap} {what}, UTC day) - skipped")
        return True
    return False
