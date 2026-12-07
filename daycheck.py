# -*- coding: utf-8 -*-
"""
v502: "was everything collected today?" - one record per character and game day (UTC) of the daily rewards.

The round loop calls record() after every activity. The dashboard shows the table (status.json -> city.daycheck)
and once a day, a few minutes after the game day ends, the owner gets one message with yesterday's table
(alerts: event 'daily_report', Telegram / Discord).

daycheck.json (next to bot.py, runtime file):
  {"chars": {"<character>": {"day": "2026-12-02", "items": {"vip_chests": {"ok": true, "at": "...", "n": 1, "note": ""}}}},
   "prev":  {"<character>": {... yesterday ...}}, "reported": "2026-12-01"}
"""
import os, json, time, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(BASE, "daycheck.json")

# the rewards that are there every day, in the order shown
ITEMS = ("vip_chests", "daily_objectives", "alliance_gifts", "alliance_help", "tavern", "tavern_legendary",
         "collect_city", "events", "read_mail")                 # v708: commanders are no longer read every day
LABEL = {"vip_chests": "صناديق VIP", "daily_objectives": "المهام اليومية", "alliance_gifts": "هدايا وتبرع التحالف",
         "alliance_help": "مساعدة التحالف", "tavern": "صناديق الحانة", "tavern_legendary": "الصندوق الأسطوري",
         "collect_city": "جمع موارد المدينة", "events": "مكافآت الأحداث", "read_mail": "البريد", "read_commanders": "قراءة القادة"}


def _today():
    return datetime.datetime.utcnow().strftime("%Y-%m-%d")


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, FILE)


def _roll(d, today):
    """Yesterday's tables move to 'prev' when the game day changes."""
    chars = d.setdefault("chars", {})
    for ch, rec in list(chars.items()):
        if rec.get("day") != today:
            if rec.get("items"):
                d.setdefault("prev", {})[ch] = rec
            chars[ch] = {"day": today, "items": {}}
    return d


def record(char, name, ok, note=""):
    """One activity finished for this character. ok: True / False / 'retry' / other text."""
    if name not in ITEMS:
        return
    try:
        today = _today()
        d = _roll(_load(), today)
        rec = d["chars"].setdefault(char or "default", {"day": today, "items": {}})
        it = rec["items"].setdefault(name, {"ok": False, "n": 0})
        good = ok is not False and ok != "retry"
        it["ok"] = bool(it.get("ok")) or good               # done once today = done
        it["n"] = int(it.get("n", 0)) + 1
        it["at"] = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        if not good:
            it["note"] = (str(note or ok) if ok is not False else str(note or "failed"))[:80]
        elif "note" in it:
            del it["note"]
        _save(d)
    except Exception:
        pass


def snapshot(enabled=None):
    """For the dashboard: {"day": ..., "chars": {name: {item: {"ok", "at", "n", "note"} | None}}}.
    enabled = the routines switched on in the settings (others are left out)."""
    today = _today()
    d = _roll(_load(), today)
    want = [k for k in ITEMS if enabled is None or k in enabled]
    out = {"day": today, "items": want, "chars": {}}
    own = None
    try:                                                     # v522: only this account's characters
        import smart
        own = smart.own_chars()
    except Exception:
        pass
    for ch, rec in (d.get("chars") or {}).items():
        if own is None or ch in own:
            out["chars"][ch] = {k: rec.get("items", {}).get(k) for k in want}
    return out


def _table(rec, want):
    lines = []
    for k in want:
        it = (rec.get("items") or {}).get(k)
        mark = "✅" if it and it.get("ok") else ("⚠️" if it else "—")
        note = (it or {}).get("note") or ""
        extra = "" if not it or it.get("ok") else (" (" + ("لم يكتمل، يُعاد لاحقاً" if note in ("", "retry") else note) + ")")
        lines.append(f"{mark} {LABEL.get(k, k)}{extra}")
    return "\n".join(lines)


def report_due(enabled=None, now=None):
    """Text of yesterday's report when it has not been sent yet and the new game day is 10+ minutes old, else None.
    Marks it sent."""
    now = now or datetime.datetime.utcnow()
    if now.hour == 0 and now.minute < 10:
        return None
    today = now.strftime("%Y-%m-%d")
    yday = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    d = _roll(_load(), today)
    if d.get("reported") == yday:
        return None
    prev = {ch: rec for ch, rec in (d.get("prev") or {}).items() if rec.get("day") == yday and rec.get("items")}
    d["reported"] = yday
    _save(d)
    if not prev:
        return None
    want = [k for k in ITEMS if enabled is None or k in enabled]
    parts = [f"📋 تقرير يوم {yday} (UTC)"]
    for ch, rec in prev.items():
        miss = sum(1 for k in want if not ((rec.get("items") or {}).get(k) or {}).get("ok"))
        parts.append(f"\n👤 {ch} — " + ("كل شيء استُلم" if not miss else f"{miss} لم يكتمل") + "\n" + _table(rec, want))
    return "\n".join(parts)
