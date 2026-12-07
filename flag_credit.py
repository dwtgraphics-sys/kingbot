"""v654 (owner, 7 Dec): Daily alliance credit from building an alliance flag with a one-troop army.

Every army that builds for its alliance earns its player 1 alliance credit a second, up to 20,000 a day (UTC day).
Once a day per character: camera to the flag's X/Y; if a flag stands there being built, the army joins its
construction; if the spot is empty, the bot places an alliance flag there first (Alliance -> Territory ->
Alliance Flags -> BUILD, the same way as the Resource Point). The army is sent with 1 troop. After 20,000 seconds
of building (plus the march there) the army is called home.
The owner allowed this one task for W85 while W85 is in safe mode (7 Dec). Never gems, never ESC.
Frames fc_*.jpg go to the outbox.
"""
import datetime
import os
import re
import time

from common import log, BASE, load_json, save_json

STATE = os.path.join(BASE, "state", "flag_credit.json")
UNITS = [1]
TRAVEL = 900                                   # seconds allowed for the march to reach the flag


def _who():
    try:
        import health_link
        return health_link.char() or "default"
    except Exception:
        return "default"


def _day():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _dbg(name, img):
    try:
        import smart
        smart.send_debug_frame("fc_" + name, img, gap=0)
    except Exception:
        pass


def _words(g, img):
    import resource_point
    return resource_point._boxes(g, img)


def _one_troop(g, sleep, units=1):
    """New Troop window: CLEAR, then the first troop row's count box -> 1. Frame fc_army."""
    import smart
    g.click_rel(0.521, 0.697); sleep(1.2)                    # CLEAR
    img = g.screenshot()
    H, W = img.shape[:2]
    crop = img[int(0.31 * H):int(0.59 * H), int(0.47 * W):int(0.95 * W)]
    boxes = smart._ocr_boxes(crop, "fc_rows.png", 2.0)
    row = None
    for x1, y1, x2, y2, t in boxes:
        if re.search(r"[a-z]{4,}", str(t).lower()) and not re.search(r"\d", str(t)):
            row = (int(0.31 * H) + (y1 + y2) / 2.0) / H + 0.028      # the slider sits under the unit name
            break
    if row is None:
        _dbg("army", img)
        log("    flag_credit: no troop row read in New Troop (frame fc_army)")
        return False
    # v659: the count box at the right end of the row takes a typed number (7 Dec: the slider nudge gave 374)
    def _count():
        im = g.screenshot()
        t = " ".join(str(b[4]) for b in smart._ocr_boxes(im[int((row - 0.022) * H):int((row + 0.022) * H), int(0.66 * W):int(0.75 * W)], "fc_cnt.png", 3.0))
        m = re.search(r"\d[\d,]*", t)
        return (int(m.group(0).replace(",", "")) if m else None), im
    try:
        import baulur
        from common import press_key
        g.click_rel(0.702, row); sleep(1.0)
        baulur._type_digits(int(units), sleep)
        press_key("enter"); sleep(1.2)
    except Exception as e:
        log(f"    (flag_credit: typing the troop count failed: {e!r})")
    n, img = _count()
    if n != int(units):
        _dbg("count", img)
        log(f"    flag_credit: the count box shows {n} after typing {units} - using the slider's smallest step (frame fc_count)")
        if not n:
            smart._drag(g, 0.513, row, 0.522, row); sleep(1.2)
            n, img = _count()
    _dbg("army", img)
    log(f"    flag_credit: troop count now {n}")
    return True


def _send(g, sleep, probe):
    """New Troop is open -> 1 troop -> MARCH (probe: stop before MARCH)."""
    import smart
    nt = g.find_image("btn_new_troop", 0.78)
    if nt:
        g.click_rel(*nt[0][:2]); sleep(3)
    if not g.find_image("btn_march", 0.78):
        _dbg("no_march", g.screenshot())
        log("  ! flag_credit: the New Troop window did not open (frame fc_no_march)")
        smart.recover_screen(g)
        return False
    _one_troop(g, sleep, UNITS[0])
    if probe:
        log("  flag_credit: probe - stopped before MARCH")
        smart.recover_screen(g)
        return False
    m = g.find_image("btn_march", 0.78)
    g.click_rel(*m[0][:2]); sleep(3)
    if g.find_image("btn_march", 0.78):
        _dbg("stuck", g.screenshot())
        log("  ! flag_credit: the army did not leave (frame fc_stuck)")
        smart.recover_screen(g)
        return False
    return True


def _join_existing(g, sleep, probe):
    """A flag under construction at the camera's centre: its popup's Build / Reinforce button -> New Troop."""
    import smart
    import resource_point
    for spot in (resource_point.GHOST, (0.49, 0.44), (0.49, 0.53)):
        g.click_rel(*spot); sleep(2.5)
        img = g.screenshot()
        bx = _words(g, img)
        low = " ".join(b[3] for b in bx)
        if "flag" in low:
            _dbg("popup", img)
            btn = next((b for b in bx if b[3].strip() in ("build", "reinforce", "construct", "help build", "join")), None)
            if btn:
                g.click_rel(btn[0], btn[1]); sleep(3)
                return _send(g, sleep, probe)
            log(f"    flag_credit: a flag stands here but no Build button was read ('{low[:80]}')")
            smart.recover_screen(g)
            return None
        if "unoccupied" in low:
            smart.recover_screen(g)
            return "empty"
        smart.recover_screen(g)
    return "empty"


def _place_new(g, sleep, x, y, probe):
    """Alliance -> Territory -> Alliance Flags -> BUILD on the flag card -> the placement's blue BUILD -> New Troop."""
    import smart
    import resource_point as rp
    if not rp._territory(g, sleep):
        return False
    # v658: one loop - find the Alliance Flags row, open it only when it is closed (the 'Alliance Resource Points'
    # row sits right under it), roll the list until the BUILD under it shows. (v657 took the row's own description,
    # "Alliance flags are extremely important", for the next row and closed an open row.)
    row, builds, taps = None, [], 0
    img = g.screenshot()
    for i in range(7):
        img = g.screenshot()
        bx = _words(g, img)
        row = next((b for b in bx if b[3].strip().startswith("alliance flags") and len(b[3].strip()) < 26), None)
        if not row:
            smart._drag(g, 0.68, 0.70, 0.68, 0.43, 0.8); sleep(1.8)
            continue
        builds = [b for b in bx if b[3].strip().startswith("build") and b[1] > row[1]]
        if builds:
            break
        nxt = next((b for b in bx if b[3].strip().startswith("alliance resource points") and b[1] > row[1]), None)
        if nxt and nxt[1] - row[1] < 0.09 and taps < 1:
            g.click_rel(0.45, row[1]); sleep(2.5); taps += 1     # closed: open it (once)
            continue
        smart._drag(g, 0.68, 0.70, 0.68, 0.43, 0.8); sleep(1.8)
    if not row:
        _dbg("territory", img)
        log("  ! flag_credit: 'Alliance Flags' not found on the Territory page (frame fc_territory)")
        rp._close(g, sleep)
        return False
    _dbg("flags", img)
    if not builds:
        log("  ! flag_credit: no BUILD under Alliance Flags (no right, or no flags left) (frame fc_flags)")
        rp._close(g, sleep)
        return False
    b = min(builds, key=lambda b: b[1])
    g.click_rel(b[0], b[1]); sleep(4)
    img = g.screenshot()
    _dbg("placing", img)
    ok = rp._place_button(g, img)
    if not isinstance(ok, tuple):
        log(f"  - flag_credit: the game does not take a flag at {x},{y} ({ok or 'no BUILD card'}) (frame fc_placing)")
        rp._leave_placing(g, sleep)
        return False
    if probe:
        log("  flag_credit: probe - the flag fits here; stopped before placing it")
        rp._leave_placing(g, sleep)
        return False
    g.click_rel(*ok); sleep(3)
    return _send(g, sleep, probe)


def _recall_by_list(g, sleep):
    """v686: open the Troops list and press the Return hex (white hexagon, curved gold arrow, right side of a row)
    of every army in it. None when the list does not open (the caller then tries the old way)."""
    import smart
    import troops
    img = g.screenshot()
    btn = troops._expand_button(g, img)
    if not btn:
        return None
    g.click_rel(*btn); sleep(2)
    img, _top = troops._is_open(g, sleep)
    if img is None:
        # v691 (W85, 7 Dec 20:42): the list's title was not read (the text reader gave nothing three times), the
        # open list was closed again and nothing was called home. The Return picture decides, not the title.
        img = g.screenshot()
        smart.send_debug_frame("fc_recall2", img, gap=0)
        if not (g.find_image("btn_troops_return", 0.80, find_all=True, img=img) or []):
            smart.recover_screen(g)
            return None
    else:
        smart.send_debug_frame("fc_recall2", img, gap=0)
    n = 0
    for _ in range(6):
        hits = g.find_image("btn_troops_return", 0.80, find_all=True, img=g.screenshot()) or []
        hits = [h for h in hits if 0.60 < h[0] < 0.85 and 0.25 < h[1] < 0.85]
        if not hits:
            break
        import common
        common.LEAVE_GARRISON_OK[0] = True
        g.click_rel(*hits[0]); sleep(1.2)
        q = g.screenshot()
        smart.send_debug_frame("fc_recall_q%d" % (n + 1), q, gap=0)   # v693: what opens after Return
        try:
            bx = smart._ocr_boxes(q, "fc_recall_q.png", 1.4)
        except Exception:
            bx = []
        words = " ".join(b_[4] for b_ in bx)[:200]
        log(f"  flag_credit: Return pressed in the Troops list - the screen reads: {words}")
        # v696: 'Your troop is the garrison captain ... leave the garrison? YES / NO' (no gems) is answered YES by
        # the safety check below while LEAVE_GARRISON_OK is set (it pressed NO before the bot could press YES).
        n += 1
        from common import close_gem_dialogs
        gem = close_gem_dialogs(g)
        left = common.LEAVE_GARRISON_OK[0] == "done"
        common.LEAVE_GARRISON_OK[0] = False
        sleep(2.5)
        if left:                                             # 7 Dec 21:37: 'Retreating 00:11:22 - Your City'
            log("  flag_credit: 'leave the garrison?' answered YES - the army is going home")
            break
        if not (g.find_image("btn_troops_return", 0.80, find_all=True, img=g.screenshot()) or []):
            log("  flag_credit: the army left the garrison and is going home")
            break
        if gem:
            # 7 Dec 20:54: Return on a garrison opened a gem window (answered NO, nothing spent); pressing it again
            # five more times only opened it again. No gems are ever spent: stop here.
            log("  ! flag_credit: calling the army home asks for gems - answered NO; the army stays")
            n = 0
            break
        sleep(1.0)
    smart.send_debug_frame("fc_recall3", g.screenshot(), gap=0)   # what the list shows after (a question? retreating?)
    smart.recover_screen(g)
    return n


def _recall(g, sleep):
    """Every army of this character out on the map goes home (W85 has only this one)."""
    import smart
    from common import press_key
    smart.recover_screen(g)
    if smart.ensure_screen(g, sleep, "map", tries=2) != "map":   # v681: a blind Space went from the map INTO the city
        log("  ! flag_credit: the map is not showing - recall not tried")
        return 0
    sleep(1.5)
    img = g.screenshot()
    smart.send_debug_frame("fc_recall0", img, gap=0)
    try:                                                     # v686: the Troops list (button beside the '1/4' counter)
        n = _recall_by_list(g, sleep)                        # has a Return hex on every army that can go home -
        if n is not None:                                    # the flag's card (BUILD) has none (7 Dec, 3 tries)
            return n
    except Exception as e:
        log(f"    (flag_credit: recall from the Troops list failed: {e!r})")
        smart.recover_screen(g)
    icons = smart._march_icons(img)
    out = [(0.965, y - 0.025) for y, st in icons if st != "return"]
    if not out:
        # v678 (W85, 7 Dec): one army out is shown as a single portrait under the '1/4' counter at the top right,
        # not as the card column - no icon was found and nothing was called home.
        out = [(0.970, 0.152)]
    n = 0
    for px, py in reversed(out):
        g.click_rel(px, py); sleep(2.2)
        if n == 0:
            smart.send_debug_frame("fc_recall1", g.screenshot(), gap=0)
        hit = smart.find_icon(g, "btn_army_return", 0.6, 1.6, 11, 0.75)
        if not hit and len(out) == 1 and px > 0.95 and py < 0.17:
            smart.recover_screen(g)                              # v682 probe: the list button beside the '1/4' counter
            g.click_rel(0.948, 0.119); sleep(2.2)
            smart.send_debug_frame("fc_recall2", g.screenshot(), gap=0)
            hit = smart.find_icon(g, "btn_army_return", 0.6, 1.6, 11, 0.75)
        if hit:
            g.click_rel(hit[0], hit[1]); sleep(1.5)
            n += 1
    return n


def run(g, sleep, x=0, y=0, units=1, credit_limit=20000, only_char="", probe=False, force=False, recall=False, **_):
    import resource_point as rp
    import smart
    who = _who()
    if only_char and str(only_char).lower() not in str(who).lower():
        log(f"  - flag_credit: meant for {only_char}, the game is on {who} - nothing done")
        return True
    st = load_json(STATE, {}) or {}
    me = st.get(who) or {}
    if me.get("day") != _day() or force:
        me = {"day": _day()}
    if recall:                                               # v678: 'call the army home now' (test / a missed recall)
        n = _recall(g, sleep)
        log(f"  flag_credit: recall asked - {n} army(ies) called home")
        me["recalled"] = True
        st[who] = me; save_json(STATE, st)
        smart.recover_screen(g)
        return True
    if me.get("recalled"):
        log("  - flag_credit: today's credits are done - next UTC day")
        return True
    if me.get("sent_at"):
        left = float(me["sent_at"]) + TRAVEL + int(credit_limit) - time.time()
        if left > 0:
            log(f"  - flag_credit: the army is building - home in {int(left // 60)} min")
            return True
        n = _recall(g, sleep)
        log(f"  flag_credit: {credit_limit:,} credits reached (by time) - {n} army(ies) called home")
        me["recalled"] = True
        st[who] = me; save_json(STATE, st)
        return True
    try:
        UNITS[0] = max(1, int(units or 1))
    except Exception:
        UNITS[0] = 1
    try:
        x, y = int(x or 0), int(y or 0)
    except Exception:
        x, y = 0, 0
    if not (x > 0 and y > 0):
        log("  - flag_credit: no flag X/Y set - nothing done")
        return True
    if not rp._goto(g, sleep, x, y):
        log(f"  ! flag_credit: the camera did not go to {x},{y}")
        return "retry"
    smart.recover_screen(g)
    r = _join_existing(g, sleep, probe)
    if r == "empty":
        log(f"  flag_credit: {x},{y} is empty - placing a new alliance flag there")
        r = _place_new(g, sleep, x, y, probe)
    if r is True:
        me["sent_at"] = time.time()
        st[who] = me; save_json(STATE, st)
        log(f"  flag_credit: army sent to build the flag at {x},{y} - home after {credit_limit:,} credits")
    smart.recover_screen(g)
    return True


def recall_march(g, sleep, index=0, commander=""):
    """v710 (owner, Phase 1 "Call home"): the dashboard's button on one march card. Opens the Troops list and presses
    the Return hex of that army only. The row is found by its commander's name read next to the hex; when the name
    is not read beside any Return hex nothing is pressed (no blind tap). Never gems (the safety pass answers NO)."""
    import smart
    import troops
    import common
    want = str(commander or "").strip().split(" ")[0].lower()
    if not want:
        log("  ! recall_march: no commander name for this army - nothing pressed")
        return "failed: no commander name"
    smart.recover_screen(g)
    if smart.ensure_screen(g, sleep, "map", tries=2) != "map":
        log("  ! recall_march: the map is not showing - nothing pressed")
        return "failed: the map did not open"
    sleep(1.0)
    btn = troops._expand_button(g, g.screenshot())
    if not btn:
        log("  ! recall_march: the Troops list button was not found - nothing pressed")
        return "failed: the Troops list did not open"
    g.click_rel(*btn); sleep(2)
    img = g.screenshot()
    smart.send_debug_frame("rm_list", img, gap=0)
    hits = [h for h in (g.find_image("btn_troops_return", 0.80, find_all=True, img=img) or [])
            if 0.60 < h[0] < 0.85 and 0.25 < h[1] < 0.85]
    if not hits:
        smart.recover_screen(g)
        log("  recall_march: no army in the list can be called home now")
        return "failed: no Return button in the list (the army may be on its way home already)"
    h_, w_ = img.shape[:2]
    try:
        bx = smart._ocr_boxes(img, "rm_list.png", 1.4)
    except Exception:
        bx = []
    pick = None
    for hx, hy in sorted((h[0], h[1]) for h in hits):
        row = " ".join(b[4] for b in bx if abs((b[1] + b[3]) / 2 / h_ - hy) < 0.045 and (b[0] + b[2]) / 2 / w_ < hx).lower()
        if want and want in row:
            pick = (hx, hy)
            break
    if not pick:
        smart.recover_screen(g)
        log(f"  ! recall_march: '{commander}' was not read beside any Return button - nothing pressed")
        return f"failed: {commander} was not found in the Troops list"
    common.LEAVE_GARRISON_OK[0] = True
    g.click_rel(*pick); sleep(1.5)
    from common import close_gem_dialogs
    gem = close_gem_dialogs(g)
    common.LEAVE_GARRISON_OK[0] = False
    smart.send_debug_frame("rm_after", g.screenshot(), gap=0)
    smart.recover_screen(g)
    if gem:
        log("  ! recall_march: calling the army home asks for gems - answered NO; the army stays")
        return "failed: the game asked for gems (answered NO)"
    log(f"  recall_march: army of {commander} called home")
    return "done"
