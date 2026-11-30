"""Daily event message: at the start of the game day (00:00 UTC) send the customer, once, the names of the
Rise of Kingdoms events that START today, with a link to the dashboard's event calendar.

The schedule is events_cycle.json (the same file the dashboard calendar uses). Sent through the customer's
own alert channel (Telegram / Discord, alerts.py) and switchable in the dashboard: alerts -> "events_today".
"""
import datetime
import json
import os

from common import log

BASE = os.path.dirname(os.path.abspath(__file__))
CYCLE = os.path.join(BASE, "events_cycle.json")
STATE = os.path.join(BASE, "events_today_sent.txt")
LINK = "https://dwtgraphics-sys.github.io/kingbot-ui/#events"
TROOP_AR = {"Cavalry": "الفرسان", "Infantry": "المشاة", "Archer": "الرماة"}


def starting_on(day):
    """[(name, troop)] of the events whose run starts on `day` (a UTC date)."""
    try:
        events = json.load(open(CYCLE, encoding="utf-8")).get("events", [])
    except Exception as e:
        log(f"  ! events_today: cannot read {CYCLE}: {e!r}")
        return []
    out = []
    for e in events:
        try:
            if not e.get("start") or not e.get("every"):
                continue
            n, r = divmod((day - datetime.date.fromisoformat(e["start"])).days, int(e["every"]))
            if r:
                continue
            tr = e.get("troops") or []
            out.append((e["n"], tr[n % len(tr)] if tr else ""))
        except Exception:
            continue
    return out


def message(day):
    evs = starting_on(day)
    if not evs:
        return ""
    lines = ["📅 أحداث تبدأ اليوم في Rise of Kingdoms (" + day.isoformat() + "):"]
    for n, t in evs:
        lines.append("• " + n + (f" ({t} · {TROOP_AR.get(t, t)})" if t else ""))
    lines.append("تفقّد تفاصيل كل حدث في صفحة تقويم الأحداث: " + LINK)
    return "\n".join(lines)


def tick():
    """Cheap; called often by the bot. Sends at most one message per UTC day."""
    now = datetime.datetime.now(datetime.timezone.utc)
    day = now.date()
    try:
        if open(STATE, encoding="utf-8").read().strip() == day.isoformat():
            return False
    except Exception:
        pass
    if now.hour >= 6:                                     # bot was off at the start of the day: skip, never late spam
        _mark(day)
        return False
    try:
        open(STATE, "w", encoding="utf-8").write(day.isoformat())
    except Exception:
        return False
    text = message(day)
    if not text:
        return False
    try:
        import alerts
        ok = alerts.fire("events_today", text, screenshot=False)
        log(f"  events_today: {'sent' if ok else 'not sent (switched off)'} - {len(starting_on(day))} event(s)")
        return ok
    except Exception as e:
        log(f"  ! events_today: {e!r}")
        return False


def _mark(day):
    try:
        open(STATE, "w", encoding="utf-8").write(day.isoformat())
    except Exception:
        pass
