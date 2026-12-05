"""v616 (owner, 5 Dec): City Tasks.

The dashboard sends ONE task, routine "city_tasks", with seven sub-activities in t["sub"]:
    upgrade, research, materials, crystal, crystal_research, collect, wall
expand() turns it into the bot's own routines so every one keeps its own timing:
    city_upgrade (new, here), research, materials, collect_city, repair_wall (new, here)
The crystal ones are "coming soon" (the kingdom is not in KvK) and never run.

Rules kept from the owner: speedups / resource items / builders only from the bag, gem windows are answered NO,
no ESC, the DECORATIVE build tab is never opened, only bot.py moves the account.
"""

import os
import re
import time

from common import log, recover_screen, BASE, load_json, save_json

# dashboard building key -> the kind the city survey / find_building use
UI_KIND = {"city_wall": "wall"}
KIND_NAME = {"wall": "City Wall", "city_hall": "City Hall", "archery": "Archery Range", "siege": "Siege Workshop",
             "scout_camp": "Scout Camp", "trading_post": "Trading Post", "lumber_mill": "Lumber Mill",
             "alliance_center": "Alliance Center", "state_forum": "State Forum"}
SOON_BUILDINGS = ("crystal_mine", "crystal_research")
LEVELS_FILE = "city_levels.json"
RES_PRI = {"economy": ["economy"], "prio_economy": ["economy", "economy", "military"], "balance": ["economy", "military"],
           "prio_military": ["military", "military", "economy"], "military": ["military"]}
_RES_TURN = {"i": 0}
LAST = {}            # what the last run did - read by the test report


def _sub(t):
    s = t.get("sub") if isinstance(t.get("sub"), dict) else {}
    return {k: (v if isinstance(v, dict) else {}) for k, v in s.items()}


def expand(tasks):
    """city_tasks -> the bot's own routines. The old separate tasks it replaces are dropped when it is present,
    and the queue manager no longer builds or produces materials (City Tasks does)."""
    ct = next((t for t in tasks if t.get("routine") == "city_tasks"), None)
    if not ct:
        return tasks
    on = bool(ct.get("enabled", True))
    s = _sub(ct)
    out = []
    for t in tasks:
        r = t.get("routine")
        if r in ("collect_city", "upgrade_city_hall", "research", "city_research", "build_upgrade", "materials", "repair_wall", "city_upgrade"):
            continue
        if r == "queue_manager":
            t = dict(t, build=False, materials=False)
        if r != "city_tasks":
            out.append(t)
            continue
        u, rs, m, c, w = (s.get(k, {}) for k in ("upgrade", "research", "materials", "collect", "wall"))
        every = c.get("every") if isinstance(c.get("every"), list) and len(c.get("every")) == 2 else [7, 10]
        out += [
            {"routine": "city_upgrade", "times": 1, "enabled": on and bool(u.get("on")), "every": [20, 30],
             "buildings": list(u.get("buildings") or []), "smooth": u.get("smooth", True) is not False,
             "limit_on": bool(u.get("limit_on")), "limit": int(u.get("limit") or 25), "hire": bool(u.get("hire")),
             "res_items": bool(u.get("res_items")), "speedups": bool(u.get("speedups"))},
            {"routine": "city_research", "times": 1, "enabled": on and bool(rs.get("on")), "every": [30, 45],
             "priority": rs.get("priority") or "balance", "speedups": bool(rs.get("speedups"))},
            {"routine": "materials", "times": 1, "enabled": on and bool(m.get("on")) and bool(m.get("list")),
             "kinds": [k for k in (m.get("list") or []) if k in ("leather", "ore", "ebony", "bone")]},
            {"routine": "collect_city", "times": 1, "enabled": on and bool(c.get("on")),
             "every": [max(1, int(every[0])), max(1, int(every[1]))]},
            {"routine": "repair_wall", "times": 1, "enabled": on and bool(w.get("on")), "every": [30, 45]},
        ]
    return out


# --------------------------------------------------------------------------------------------- levels memory
def _levels():
    import smart
    ck = smart._char_key()
    data = load_json(os.path.join(BASE, LEVELS_FILE), {}) or {}
    return data, ck, dict(data.get(ck) or {})


def _set_level(kind, level):
    data, ck, mine = _levels()
    mine[kind] = {"level": int(level), "at": time.strftime("%Y-%m-%d %H:%M")}
    data[ck] = mine
    save_json(os.path.join(BASE, LEVELS_FILE), data)


def known_levels():
    """{kind: level} for this character: the survey's lowest level of each kind, then the levels read from
    upgrade windows (newer)."""
    import smart
    out = {}
    try:
        lst = (smart._survey_load().get(smart._char_key()) or {}).get("list") or []
        for b in lst:
            if b.get("level"):
                k = b.get("kind")
                out[k] = min(int(b["level"]), out.get(k, 99))
    except Exception:
        pass
    _d, _c, mine = _levels()
    for k, v in mine.items():
        try:
            out[k] = int(v.get("level"))
        except Exception:
            pass
    try:
        ch = smart.city_hall_level()
        if ch:
            out["city_hall"] = int(ch)
    except Exception:
        pass
    return out


def _builders_busy():
    import control
    try:
        import queue_manager as _qm
        rows = (_qm.LAST.get("qm") or {}).get("build") or []
        if rows:
            busy = [r for r in rows if r.get("state") == "busy" and (r.get("end") or 0) > time.time()]
            return len(busy), len(rows)
    except Exception:
        pass
    busy = [q for q in control.CITY.get("queues", []) if q.get("kind") == "build" and not q.get("done")]
    return len(busy), 2


# --------------------------------------------------------------------------------------------- City Upgrade
def city_upgrade(g, sleep, buildings=(), smooth=True, limit_on=False, limit=25, hire=False, res_items=False,
                 speedups=False):
    """Upgrade the ticked buildings whenever a builder is free. Smooth growth = the lowest level first."""
    import smart
    LAST.clear(); LAST.update({"task": "city_upgrade", "at": time.strftime("%H:%M"), "speedups": 0, "items": 0})
    want = [UI_KIND.get(b, b) for b in (buildings or []) if b not in SOON_BUILDINGS]
    if not want:
        log("  - city_upgrade: no building is ticked - nothing to upgrade")
        LAST["result"] = "nothing ticked"; return True
    busy, total = _builders_busy()
    log(f"  city_upgrade: builders busy {busy}/{total}, ticked: {', '.join(want)}")
    if busy >= total:
        if hire:
            LAST["hire"] = hire_builder(g, sleep)
        if speedups:
            LAST["speedups"] += _speed_running(g, sleep)
        if busy >= total and not LAST.get("hire") == "hired":
            LAST["result"] = "builders busy"; return True
    lv = known_levels()
    ch = lv.get("city_hall")
    if limit_on and ch and ch >= int(limit) and "city_hall" in want:
        log(f"  city_upgrade: City Hall is level {ch} - the limit is {limit}, it is not upgraded")
        want.remove("city_hall")
    if ch:                                                   # nothing goes above the City Hall
        want = [k for k in want if k == "city_hall" or lv.get(k, 0) < ch]
    if not want:
        log("  - city_upgrade: every ticked building is at the City Hall level or the limit")
        LAST["result"] = "all at limit"; return True
    unknown = [k for k in want if k not in lv]
    known = sorted((k for k in want if k in lv), key=lambda k: lv[k], reverse=not smooth)
    order = (unknown + known) if smooth else (known + unknown)
    log("  city_upgrade: order " + ", ".join(f"{k}{'' if k not in lv else ' L' + str(lv[k])}" for k in order[:8]))
    for kind in order[:4]:
        res = _upgrade_one(g, sleep, kind, res_items)
        LAST.setdefault("tried", []).append(f"{kind}:{res}")
        if res == "started":
            if speedups:
                LAST["speedups"] += smart._use_speedups(g, sleep, "building") or 0
            recover_screen(g)
            LAST["result"] = f"started {kind}"
            return True
        recover_screen(g)
    LAST["result"] = "nothing started"
    return True


def _upgrade_one(g, sleep, kind, res_items=False):
    import smart
    smart._city_reset(g, sleep)
    extra = [(b["x"], b["y"]) for b in smart._survey_spots(kind) if b.get("x") and b.get("y")]
    spot = smart.find_building(g, sleep, kind, extra=extra)
    if not spot:
        log(f"    city_upgrade: {kind} was not found in this city")
        return "not_found"
    g.click_rel(*spot); sleep(2)
    res = smart._press_upgrade_on_selected(g, sleep, KIND_NAME.get(kind, kind.replace("_", " ").title()))
    t = smart.UPG_LAST.get("title") or ""
    m = re.search(r"upgrade\s+(.+?)\s+to\s+level\s+(\d{1,2})", t, re.I)
    if m and smart.UPG_LAST.get("depth") == 0:
        _set_level(kind, int(m.group(2)) - 1)
    if res in ("no_res", "not_started") and res_items:
        filled = _fill_from_bag(g, sleep, kind)
        if filled:
            LAST["items"] += filled
            recover_screen(g); smart._city_reset(g, sleep)
            spot = smart.find_building(g, sleep, kind, extra=extra)
            if spot:
                g.click_rel(*spot); sleep(2)
                res = smart._press_upgrade_on_selected(g, sleep, KIND_NAME.get(kind, kind))
    return res


def _fill_from_bag(g, sleep, kind):
    """The resources the upgrade window lists as short (have < need) -> bag items, only when the bag covers all of
    it. Which resource a line is: its 'have' number equals the amount in the top bar."""
    import smart, control, training
    need = dict(smart.UPG_LAST.get("short") or {})
    if not need:
        log("    city_upgrade: bag resources: the missing amounts were not read - nothing used")
        return 0
    if not training.bag_covers(g, sleep, need):
        log(f"    city_upgrade: bag resources do not cover {need} - nothing used (the owner's rule: all or nothing)")
        return 0
    got = training.fill_resources(g, sleep, need)
    log(f"    city_upgrade: bag resources used for {kind}: {got:,}")
    return got


def hire_builder(g, sleep):
    """Builder's Hut -> a blue USE (an owned builder item) only. Anything that costs gems is answered NO."""
    import smart
    from common import close_gem_dialogs
    smart._city_reset(g, sleep)
    extra = [(b["x"], b["y"]) for b in smart._survey_spots("builder_s_hut") if b.get("x") and b.get("y")]
    spot = None
    for (x, y) in extra:
        g.click_rel(x, y); sleep(2)
        spot = (x, y); break
    if not spot:
        log("    hire builder: the Builder's Hut is not known yet (city survey) - skipped")
        return "no_hut"
    img = g.screenshot()
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", "city_hire_hut.png"), img)
    except Exception:
        pass
    boxes = smart._ocr_boxes(img, "hire_hut.png", 1.6)
    h, w = img.shape[:2]
    hit = [b for b in boxes if re.fullmatch(r"\W*hire\W*", b[4].strip(), re.I)]
    if not hit:
        log("    hire builder: no HIRE button by the Builder's Hut (a second builder is already working?)")
        recover_screen(g); return "no_button"
    b = hit[0]; g.click_rel((b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h); sleep(2.5)
    if close_gem_dialogs(g):
        log("    hire builder: the game asked for gems - answered NO")
        recover_screen(g); return "gems"
    use = g.find_image("btn_use", 0.82)
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", "city_hire_window.png"), g.screenshot())
    except Exception:
        pass
    if not use:
        log("    hire builder: no blue USE (no builder item in the bag) - nothing done")
        recover_screen(g); return "no_item"
    g.click_rel(*use[0]); sleep(2)
    if close_gem_dialogs(g):
        log("    hire builder: a gem window appeared after USE - answered NO")
        recover_screen(g); return "gems"
    log("    hire builder: a builder item from the bag was used")
    recover_screen(g)
    return "hired"


def _speed_running(g, sleep):
    """Building speedups on a running upgrade (Queue Overview -> the building row)."""
    import smart, queue_manager as _qm
    n = 0
    try:
        if _qm.open_panel(g, sleep) is not None and _qm.tap_row(g, sleep, "build"):
            sleep(3)
            n = smart._use_speedups(g, sleep, "building") or 0
    except Exception as e:
        log(f"    city_upgrade: speedups on the running upgrade failed: {e!r}")
    recover_screen(g)
    return n


# --------------------------------------------------------------------------------------------- research
def city_research(g, sleep, priority="balance", speedups=False):
    """Technology Research with the five priorities: the tab of this turn, then the bot's research()."""
    import smart
    seq = RES_PRI.get(priority) or RES_PRI["balance"]
    focus = seq[_RES_TURN["i"] % len(seq)]
    _RES_TURN["i"] += 1
    log(f"  research: priority {priority} -> {focus} this time")
    return smart.research(g, sleep, focus=focus, speedups=speedups)


# --------------------------------------------------------------------------------------------- city wall
def repair_wall(g, sleep):
    """The wall's free repair after damage. Only a button that reads REPAIR is pressed - never EXTINGUISH or
    anything with gems (gem windows -> NO)."""
    import smart
    from common import close_gem_dialogs
    LAST.clear(); LAST.update({"task": "repair_wall", "at": time.strftime("%H:%M")})
    smart._city_reset(g, sleep)
    extra = [(b["x"], b["y"]) for b in smart._survey_spots("wall") if b.get("x") and b.get("y")]
    spot = smart.find_building(g, sleep, "wall", extra=extra)
    if not spot:
        log("  ! repair_wall: the city wall was not found")
        LAST["result"] = "not found"; recover_screen(g); return True
    g.click_rel(*spot); sleep(2)

    def press_word(word, tag):
        img = g.screenshot(); h, w = img.shape[:2]
        try:
            import cv2
            cv2.imwrite(os.path.join(BASE, "claude_out", f"wall_{tag}.png"), img)
        except Exception:
            pass
        boxes = smart._ocr_boxes(img, f"wall_{tag}.png", 1.6)
        bad = [b for b in boxes if re.search(r"extinguish|instant|gem", b[4], re.I)]
        hit = [b for b in boxes if re.fullmatch(r"\W*" + word + r"\W*", b[4].strip(), re.I)]
        hit = [b for b in hit if not any(abs(b[1] - x[1]) < 6 and abs(b[0] - x[0]) < 40 for x in bad)]
        if not hit:
            return False
        b = hit[0]
        g.click_rel((b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h); sleep(2.5)
        return True

    # the selected wall shows its round buttons; the wall window (Details / Info) holds the REPAIR button
    if not press_word("repair", "selected"):
        if not (press_word("details", "selected") or press_word("info", "selected")):
            log("  - repair_wall: no Repair and no Details button by the wall (picture kept)")
            LAST["result"] = "no button"; recover_screen(g); return True
        if not press_word("repair", "window"):
            log("  - repair_wall: the wall is not damaged (no REPAIR in its window)")
            LAST["result"] = "not damaged"; recover_screen(g); return True
    if close_gem_dialogs(g):
        log("  ! repair_wall: the game asked for gems - answered NO")
        LAST["result"] = "gems refused"; recover_screen(g); return True
    log("  repair_wall: the free repair was pressed")
    LAST["result"] = "repaired"
    recover_screen(g)
    return True


def register():
    """The routines in smart.SMART (bot.py runs a task by its routine name)."""
    import smart
    smart.SMART["city_upgrade"] = city_upgrade
    smart.SMART["city_research"] = city_research
    smart.SMART["repair_wall"] = repair_wall


register()
