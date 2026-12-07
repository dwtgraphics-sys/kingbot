"""v627 (owner, 5 Dec): Leader plan - Resource Point (alliance resource building).

The bot works only through the game's screens (it never reads the game's memory):
  Alliance (O) -> Territory -> the 'Alliance Resource Center' row (N/4)
  -> when it reads 0/4 (the alliance has no resource point) and this account sees a BUILD button
     (the leader, or a title with the Construction right): camera to X/Y, BUILD on the chosen kind,
     then the green check of the placement.
X/Y empty (0) = where the last point placed by this bot stood; never seen -> nothing placed, said once in the log.
Never gems, never ESC: windows are closed with their X.
Every page it could not read goes to this server's outbox as rp_<step>.jpg.
"""
import os
import re
import time

from common import log, BASE, load_json, save_json

KINDS = {"granary": ("granary",), "wood": ("wood lot", "wood"), "stone": ("stone pit", "stone"),
         "gold": ("mother lode", "lode")}
KIND_NAMES = {"granary": "Alliance Granary (food)", "wood": "Alliance Wood Lot (wood)",
              "stone": "Alliance Stone Pit (stone)", "gold": "Alliance Mother Lode (gold)"}
STATE = os.path.join(BASE, "state", "resource_point.json")
CHECK_EVERY = 30 * 60                       # the Territory page is read at most every 30 minutes in a round


def _st():
    return load_json(STATE, {}) or {}


def _dbg(name, img):
    try:
        import smart
        smart.send_debug_frame("rp_" + name, img, gap=0)
    except Exception:
        pass


def _close(g, sleep):
    import smart
    for _ in range(3):
        x = g.find_image("btn_x", 0.8) or g.find_image("btn_x2", 0.8)
        if not x:
            break
        g.click_rel(*x[0][:2]); sleep(1.5)
    smart.recover_screen(g)


def _boxes(g, img):
    """OCR of the window -> [(cx, cy, w, text_lower)] in screen fractions."""
    import smart
    H, W = img.shape[:2]
    x0, y0 = int(0.05 * W), int(0.05 * H)
    out = []
    for b in smart._ocr_boxes(img[y0:int(0.97 * H), x0:int(0.95 * W)], "rp_page.png", 2.0):
        cx = (x0 + (b[0] + b[2]) / 2.0) / W
        cy = (y0 + (b[1] + b[3]) / 2.0) / H
        out.append((cx, cy, (b[2] - b[0]) / W, str(b[4]).lower()))
    return out


def _territory(g, sleep):
    import smart
    if not smart._ally_open(g, sleep):
        return False
    p = smart._ally_btn(g, "ally_btn_territory", (0.596, 0.530))
    g.click_rel(*p); sleep(3)
    return True


def _center_row(g, sleep):
    """The 'Alliance Resource Center' row -> (cx, cy, (built, of) | None, img) or None.
    The game keeps the list where it was left: look, then roll to the top, then down."""
    import smart
    moves = [None, "top", "top", "down", "down", "down"]
    img = None
    for mv in moves:
        if mv == "top":
            smart._drag(g, 0.68, 0.43, 0.68, 0.74, 0.8); sleep(1.5)
        elif mv == "down":
            smart._drag(g, 0.68, 0.70, 0.68, 0.43, 0.8); sleep(1.5)
        img = g.screenshot()
        bx = _boxes(g, img)
        row = next((b for b in bx if "resource center" in b[3] or "resource centre" in b[3]), None)
        if row:
            cnt = None
            for b in bx:
                m = re.search(r"(\d)\s*[/l|]\s*(\d)", b[3])
                if m and abs(b[1] - row[1]) < 0.035 and b[0] > row[0]:
                    cnt = (int(m.group(1)), int(m.group(2)))
            if cnt is None:
                m = re.search(r"(\d)\s*/\s*(\d)", row[3])
                cnt = (int(m.group(1)), int(m.group(2))) if m else None
            if cnt is None:
                cnt = _count(img, row[1])
            return row[0], row[1], cnt, img
    _dbg("territory", img)
    return None


def _count(img, cy):
    """The small 'N/4' at the right end of the row (white on blue): its own crop, word by word, upscaled."""
    import smart
    H, W = img.shape[:2]
    for x0, x1 in ((0.66, 0.765), (0.60, 0.79)):
        crop = img[int((cy - 0.024) * H):int((cy + 0.024) * H), int(x0 * W):int(x1 * W)]
        for thr in (170, 150, 195):
            try:
                t = smart._ocr_words(crop, "rp_count.png", light=True, thr=thr) or ""
            except Exception:
                t = ""
            t = t.replace(" ", "").replace("O", "0").replace("o", "0")
            m = re.search(r"(\d)[/l|I\\](\d)", t) or re.fullmatch(r"(\d)[17](4)", t)
            if m:
                return int(m.group(1)), int(m.group(2))
    try:                                                     # the row's own name glued to the count: OCR reads a line better
        import cv2
        import numpy as np
        y0, y1 = int((cy - 0.026) * H), int((cy + 0.026) * H)
        name = img[y0:y1, int(0.30 * W):int(0.47 * W)]
        num = img[y0:y1, int(0.700 * W):int(0.745 * W)]
        gap = np.full((y1 - y0, 14, 3), name[:, :4].mean(axis=(0, 1)), dtype=img.dtype)
        line = cv2.hconcat([name, gap, num])
        t = " ".join(b[4] for b in smart._ocr_boxes(line, "rp_count3.png", 3.0))
        tt = t.replace(" ", "").replace("O", "0").replace("o", "0")
        m = re.search(r"(?:center|centre)(\d)[/l|I\\]?(\d)", tt.lower())
        if m and m.group(2) == "4":
            return int(m.group(1)), 4
        log(f"    resource_point: count line '{t[:40]}'")
    except Exception as e:
        log(f"    (resource_point: count line: {e!r})")
    try:                                                     # black text on a white sheet, whole line
        import cv2
        crop = img[int((cy - 0.026) * H):int((cy + 0.026) * H), int(0.60 * W):int(0.78 * W)]
        gr = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, bw = cv2.threshold(gr, 165, 255, cv2.THRESH_BINARY_INV)
        bw = cv2.copyMakeBorder(bw, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        t = " ".join(b[4] for b in smart._ocr_boxes(cv2.cvtColor(bw, cv2.COLOR_GRAY2BGR), "rp_count2.png", 3.0))
        t = t.replace(" ", "").replace("O", "0").replace("o", "0")
        m = re.search(r"(\d)[/l|I\\](\d)", t) or re.search(r"(\d)[17](4)", t)
        if m:
            return int(m.group(1)), int(m.group(2))
        log(f"    resource_point: count text '{t[:20]}'")
    except Exception as e:
        log(f"    (resource_point: count reader: {e!r})")
    return None


def _stands(bx):
    """A card of the opened Resource Center shows 'X:.. Y:..' (and no BUILD) when a point already stands.
    Only the cards BELOW the Resource Center row count (the Center Fortress card above also shows X/Y)."""
    row = next((b for b in bx if "resource center" in b[3] or "resource centre" in b[3]), None)
    top = row[1] if row else 0.35
    return any(re.search(r"x\s*[:;.]\s*\d+.*y\s*[:;.]\s*\d+", b[3]) for b in bx if b[1] > top + 0.02)


def _open_kinds(g, sleep, rx, ry, kind):
    """Make the chosen kind's card show whole under the opened Resource Center (its BUILD, its 'Unlocked when'
    text, or its X/Y): tap the row only when it is closed, roll the list up otherwise. -> (screenshot, boxes)."""
    import smart
    taps = 0
    img = g.screenshot()
    bx = _boxes(g, img)
    for _ in range(7):
        title = next((b for w in KINDS[kind] for b in bx if w in b[3]), None)
        if title and any(abs(b[0] - title[0]) < 0.12 and b[1] > title[1] + 0.03 and
                         (b[3].strip().startswith("build") or "unlocked" in b[3] or re.search(r"x\s*[:;.]\s*\d", b[3]))
                         for b in bx):
            break
        row = next((b for b in bx if "resource center" in b[3] or "resource centre" in b[3]), None)
        flags = next((b for b in bx if "alliance flags" in b[3] or "resource points" in b[3]), None)
        if row:                                              # closed = the next row sits right under it
            opened = not (flags and 0 < flags[1] - row[1] < 0.09)
        else:
            opened = any("safe harbor" in b[3] or "granary" in b[3] or "wood lot" in b[3] or "mother lode" in b[3] for b in bx)
        if row and not opened and taps < 1:                  # once: a second tap would close it again
            g.click_rel(0.45, row[1]); sleep(2.5); taps += 1   # the row is closed: open it
        else:
            smart._drag(g, 0.50, 0.70, 0.50, 0.40, 0.8); sleep(1.8)
        img = g.screenshot()
        bx = _boxes(g, img)
    return img, bx


def _build_button(g, kind, img):
    """The BUILD button under the chosen kind's card -> (x, y) | 'locked' | 'no_right'."""
    bx = _boxes(g, img)
    builds = [b for b in bx if b[3].strip().startswith("build") or b[3].strip() == "build"]
    title = None
    for w in KINDS[kind]:
        title = next((b for b in bx if w in b[3]), None)
        if title:
            break
    if not title:
        return "no_card"
    under = [b for b in builds if abs(b[0] - title[0]) < 0.09 and b[1] > title[1]]
    if under:
        b = min(under, key=lambda b: b[1])
        return b[0], b[1]
    if any("unlocked when" in b[3] and abs(b[0] - title[0]) < 0.12 for b in bx):
        return "locked"
    return "no_right" if not builds else "locked"


def _green_check(img):
    """The green ✓ of the placement (a solid green round button) near the middle -> (x, y) or None."""
    import cv2
    H, W = img.shape[:2]
    x0, x1, y0, y1 = 0.25, 0.75, 0.25, 0.85
    hsv = cv2.cvtColor(img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (40, 120, 120), (80, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    ok = [k for k in range(1, n) if 250 <= st[k][4] <= 9000 and 0.6 <= st[k][2] / max(1, st[k][3]) <= 1.6
          and st[k][4] >= 0.55 * st[k][2] * st[k][3]]
    best = max(ok, key=lambda k: st[k][4], default=None)
    if best is None:
        return None
    return x0 + cen[best][0] / W, y0 + cen[best][1] / H


def _top_xy(g, img):
    """The coordinates in the map's top bar ('#3796 X:63 Y:66') -> (x, y) or None."""
    import smart
    H, W = img.shape[:2]
    crop = img[0:int(0.04 * H), int(0.12 * W):int(0.30 * W)]
    import cv2
    gr = cv2.cvtColor(img[0:int(0.035 * H), int(0.14 * W):int(0.26 * W)], cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gr, 170, 255, cv2.THRESH_BINARY_INV)
    bw = cv2.cvtColor(cv2.copyMakeBorder(bw, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=255), cv2.COLOR_GRAY2BGR)
    for t in (lambda: " ".join(b[4] for b in smart._ocr_boxes(bw, "rp_topxy3.png", 3.0)),
              lambda: " ".join(b[4] for b in smart._ocr_boxes(crop, "rp_topxy.png", 3.0)),
              lambda: smart._ocr_words(crop, "rp_topxy2.png", light=True, thr=170) or "",
              lambda: smart._ocr_words(crop, "rp_topxy4.png", light=True, thr=125) or ""):
        t = t()
        log(f"      top bar: '{t[:30]}'")
        m = re.search(r"x\W{0,2}(\d{1,4})\D{0,4}y\W{0,2}(\d{1,4})", t.lower().replace(" ", ""))
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def _dialog_y(img):
    """Height of the coordinate bar that opens under the top bar: its blue magnifier square at x~0.632."""
    import cv2
    H, W = img.shape[:2]
    x0, x1 = int(0.60 * W), int(0.665 * W)
    hsv = cv2.cvtColor(img[int(0.06 * H):int(0.60 * H), x0:x1], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (92, 120, 150), (110, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    ok = [k for k in range(1, n) if st[k][4] >= 150 and 0.7 <= st[k][2] / max(1, st[k][3]) <= 1.4]
    best = max(ok, key=lambda k: st[k][4], default=None)
    if best is None:
        return 0.341
    return 0.06 + cen[best][1] / H


def _goto(g, sleep, x, y):
    """Camera to X/Y with the map's coordinate search, then check the top bar shows X/Y (2 tries)."""
    import smart
    import baulur
    from common import press_key
    for attempt in range(2):
        if smart._on_map(g):                                 # from the city, so the search really moves the view
            press_key("space"); sleep(4)
        if not smart.goto_map(g, sleep, "resource_point"):
            return False
        g.click_rel(0.19, 0.016); sleep(2)
        img = g.screenshot()
        _dbg("coords_dialog", img)
        dy = _dialog_y(img)
        bx = []
        fx, fy = (0.497, dy), (0.580, dy)                    # the fields of the '#: X: Y: [magnifier]' bar
        g.click_rel(*fx); sleep(0.8)
        baulur._type_digits(x, sleep)
        g.click_rel(*fy); sleep(0.8)
        baulur._type_digits(y, sleep)
        sleep(0.4)
        before = g.screenshot()
        g.click_rel(0.632, dy)                               # the blue magnifier right of the Y field
        sleep(3.5)
        img = g.screenshot()
        at = _top_xy(g, img)
        log(f"    resource_point: camera at {at} (wanted {x},{y})")
        if at and abs(at[0] - x) <= 2 and abs(at[1] - y) <= 2:
            return True
        if at is None:                                       # the top bar was not read: the view must have moved
            import numpy as np
            H, W = img.shape[:2]
            a_ = before[int(0.15 * H):int(0.85 * H), int(0.15 * W):int(0.85 * W)].astype(np.int16)
            b_ = img[int(0.15 * H):int(0.85 * H), int(0.15 * W):int(0.85 * W)].astype(np.int16)
            moved = float(np.abs(a_ - b_).mean())
            log(f"    resource_point: top bar not read - the view changed by {moved:.1f}")
            if moved > 12:
                return True
        _dbg("camera", img)
        smart.recover_screen(g)
    return False


def _place_button(g, img):
    """The BUILD of the placement card next to the ghost building -> (x, y) when blue, 'grey' when the
    game refuses the spot, None when not seen."""
    import cv2
    H, W = img.shape[:2]
    for b in _boxes(g, img):
        if b[3].strip().startswith("build") and 0.1 < b[0] < 0.9 and 0.2 < b[1] < 0.9:
            x0, x1 = int((b[0] - 0.05) * W), int((b[0] + 0.05) * W)
            y0, y1 = int((b[1] - 0.02) * H), int((b[1] + 0.02) * H)
            hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
            blue = cv2.inRange(hsv, (95, 110, 140), (112, 255, 255)).mean() / 255.0
            return (b[0], b[1]) if blue > 0.25 else "grey"
    return None


MAX_TRIES = 12


def _spots(x, y, search):
    """The spot itself, then spots around it (every 3 tiles), nearest first, inside +-search; at most MAX_TRIES."""
    search = max(0, min(20, int(search or 0)))
    pts = [(x, y)]
    vals = sorted({v for k in range(0, search + 1, 3) for v in (k, -k)} | {search, -search})
    cand = sorted({(dx, dy) for dx in vals for dy in vals}, key=lambda d: (d[0] ** 2 + d[1] ** 2, d))
    for dx, dy in cand:
        if (dx, dy) != (0, 0) and 0 < x + dx < 1200 and 0 < y + dy < 1200:
            pts.append((x + dx, y + dy))
    return pts[:MAX_TRIES]


def _try_spot(g, sleep, kind, x, y):
    """One spot: camera there, Territory -> BUILD on the card -> the placement card's BUILD.
    -> (bx, by) of a blue BUILD | 'grey' | 'stop' (something else went wrong)."""
    import smart
    if not _goto(g, sleep, x, y):
        log(f"  ! resource_point: the camera did not go to {x},{y} (frames rp_coords_dialog, rp_camera)")
        return "stop"
    smart.recover_screen(g)
    if not _territory(g, sleep):
        return "stop"
    img = g.screenshot()
    b = _build_button(g, kind, img)                          # the game kept the cards open where they were
    if not isinstance(b, tuple):
        row = _center_row(g, sleep)
        if not row:
            log("  ! resource_point: the Resource Center was not found again after moving the camera")
            _close(g, sleep)
            return "stop"
        img, _bx = _open_kinds(g, sleep, row[0], row[1], kind)
        b = _build_button(g, kind, img)
    if not isinstance(b, tuple):
        _dbg("kinds2", img)
        log(f"  ! resource_point: BUILD under {KIND_NAMES[kind]} not found again ({b}) (frame rp_kinds2)")
        _close(g, sleep)
        return "stop"
    g.click_rel(*b); sleep(4)
    img = g.screenshot()
    _dbg("placing", img)
    ok = _place_button(g, img)
    if ok is None:
        log("  ! resource_point: the placement's BUILD button was not seen (frame rp_placing)")
        smart.recover_screen(g)
        return "stop"
    if ok == "grey":
        log(f"    resource_point: X:{x} Y:{y} refused by the game (grey BUILD) - dragging the building around it")
        r = _drag_ghost(g, sleep)
        if isinstance(r, tuple):
            return r
        _leave_placing(g, sleep)
        return "grey"
    return ok


GHOST = (0.4915, 0.493)        # where the game puts the building to place (the middle of the view)


def _drag_ghost(g, sleep):
    """v643 (owner): the building waits at the middle of the view; drag it to the free ground around (about +-10
    tiles at this zoom, nearest first) until the game shows its BUILD blue -> (x, y) of that BUILD, else None."""
    import smart
    offs = sorted({(dx, dy) for dx in (-0.26, -0.13, 0.0, 0.13, 0.26) for dy in (-0.22, -0.11, 0.0, 0.11, 0.22)} - {(0.0, 0.0)},
                  key=lambda d: (d[0] ** 2 + d[1] ** 2, d))[:MAX_TRIES]
    cur = GHOST
    for dx, dy in offs:
        to = (GHOST[0] + dx, GHOST[1] + dy)
        smart._drag(g, cur[0], cur[1], to[0], to[1], 0.7); sleep(1.8)
        cur = to
        img = g.screenshot()
        ok = _place_button(g, img)
        if isinstance(ok, tuple):
            _dbg("placing", img)
            log(f"    resource_point: the building fits {dx:+.2f},{dy:+.2f} of the view away from the spot - BUILD is blue")
            return ok
        if ok is None:                                       # the card is gone: the drag left the placement
            _dbg("drag_lost", img)
            log("    resource_point: the placement card went away while dragging (frame rp_drag_lost)")
            return None
    _dbg("placing", g.screenshot())
    return None


def _leave_placing(g, sleep):
    """Out of the placement without ESC: Space (city view) ends it; then the normal recovery."""
    import smart
    from common import press_key
    press_key("space"); sleep(4)
    smart.recover_screen(g)


def _march_builders(g, sleep, units=0):
    """New Troop after the placement: units > 0 -> that many troops (typed), 0 -> the army the game fills in.
    MARCH. -> True when the window closed (the army left)."""
    import smart
    import flag_credit as fc
    for _ in range(3):
        if g.find_image("btn_march", 0.78):
            break
        nt = g.find_image("btn_new_troop", 0.78)
        if nt:
            g.click_rel(*nt[0][:2])
        sleep(2)
    if not g.find_image("btn_march", 0.78):
        _dbg("no_march", g.screenshot())
        log("  ! resource_point: New Troop did not open after the placement (frame rp_no_march)")
        return False
    try:
        if int(units or 0) > 0:
            fc._one_troop(g, sleep, int(units))
    except Exception as e:
        log(f"    (resource_point: troop count not set: {e!r})")
    _dbg("army", g.screenshot())
    m = g.find_image("btn_march", 0.78)
    g.click_rel(*m[0][:2]); sleep(3)
    from common import close_gem_dialogs
    if close_gem_dialogs(g):
        log("  ! resource_point: a gem window opened at MARCH - answered NO")
        return False
    if g.find_image("btn_march", 0.78):
        _dbg("stuck", g.screenshot())
        log("  ! resource_point: the army did not leave (frame rp_stuck)")
        return False
    return True


def run(g, sleep, kind="granary", x=0, y=0, marker=True, marker_type="old", marker_text="", force=False, only_char="", search=10,
        units=0, **_ignored):
    import smart
    import baulur
    kind = str(kind or "granary").lower()
    kind = {"food": "granary", "stone_pit": "stone", "mother_lode": "gold", "lode": "gold", "wood_lot": "wood"}.get(kind, kind)
    if kind not in KINDS:
        kind = "granary"
    st = _st()
    try:
        import health_link
        who = health_link.char() or "default"
    except Exception:
        who = "default"
    me = st.get(who) or {}
    if only_char and str(only_char).lower() not in str(who).lower():
        log(f"  - resource_point: meant for {only_char}, the game is on {who} - nothing done")
        return True
    if not force and time.time() - float(me.get("checked", 0)) < CHECK_EVERY:
        log(f"  - resource_point: checked {int((time.time() - me.get('checked', 0)) / 60)} min ago - next check later")
        return True
    try:
        x, y = int(x or 0), int(y or 0)
    except Exception:
        x, y = 0, 0
    if not (x > 0 and y > 0):
        x, y = (me.get("last") or [0, 0])[:2]
        if not (x > 0 and y > 0):
            if not me.get("said_no_xy"):
                log("  - resource_point: X/Y are empty and the bot never saw the old point - nothing placed")
                me["said_no_xy"] = True
                st[who] = me; save_json(STATE, st)
            return True
    me["checked"] = time.time(); st[who] = me; save_json(STATE, st)

    # 1) Territory -> Alliance Resource Center N/4
    if not _territory(g, sleep):
        return "retry"
    row = _center_row(g, sleep)
    if not row:
        img = g.screenshot()
        if isinstance(_build_button(g, kind, img), tuple) or _stands(_boxes(g, img)):
            row = (0.5, 0.0, None, img)                      # the cards show (the row is rolled away): they decide
        else:
            log("  ! resource_point: 'Alliance Resource Center' not found on the Territory page (frame rp_territory)")
            _close(g, sleep)
            return "retry"
    rx, ry, cnt, img = row
    log(f"  resource_point: Alliance Resource Center reads {cnt[0] if cnt else '?'}/{cnt[1] if cnt else '?'}")
    if cnt and cnt[0] > 0:
        log("  - resource_point: the alliance already has a resource point - nothing to place")
        _close(g, sleep)
        return True
    if not cnt:
        _dbg("center_count", img)
        log("  resource_point: the N/4 count was not read (frame rp_center_count) - the cards decide")

    # 2) the kinds: is BUILD shown under the chosen kind? (no BUILD at all = no Construction right)
    img, bx = _open_kinds(g, sleep, rx, ry, kind)
    if _stands(bx):
        log("  - resource_point: a resource point already stands (its X/Y show on the card) - nothing to place")
        _close(g, sleep)
        return True
    b = _build_button(g, kind, img)
    if not isinstance(b, tuple):
        _dbg("kinds", img)
        why = {"locked": f"{KIND_NAMES[kind]} is still locked for this alliance (members / flags)",
               "no_right": "this account may not build for the alliance (leader or the Construction right needed)",
               "no_card": f"the {KIND_NAMES[kind]} card was not read"}[b]
        log(f"  - resource_point: {why} - nothing placed (frame rp_kinds)")
        _close(g, sleep)
        return True
    _dbg("kinds_ok", img)
    _close(g, sleep)

    # 3) camera to X/Y, then BUILD -> the building is placed where the camera looks.
    #    v643 (owner, 6 Dec): when the game greys BUILD (a barbarian, a city or a tree on the spot), try the spots
    #    around it, nearest first, up to `search` tiles in every direction (default 10), `MAX_TRIES` spots per run.
    ok = None
    for (px, py) in _spots(x, y, search):
        r = _try_spot(g, sleep, kind, px, py)
        if isinstance(r, tuple):
            ok, x, y = r, px, py
            break
        if r == "stop":
            return "retry"
    if not ok:
        log(f"  - resource_point: no free spot within {search} tiles of {x},{y} this time - trying again later")
        return "retry"
    g.click_rel(*ok); sleep(3)
    img = g.screenshot()
    from common import close_gem_dialogs
    close_gem_dialogs(g)                                     # gem windows -> NO, always
    _dbg("placed", img)
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", "rp_placed.png"), img)
    except Exception:
        pass
    # v695: the placement only lays the foundation - the game then opens New Troop: an army must march there to
    #       build it, else the spot stays 'Unoccupied' (6 Dec: the bot closed that window and reported 'placed').
    sent = _march_builders(g, sleep, units)
    if not sent:
        log(f"  ! resource_point: the foundation at X:{x} Y:{y} got no army - the game removes it; trying again later")
        smart.recover_screen(g)
        return "retry"
    me.update({"last": [x, y], "placed": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind})
    st[who] = me; save_json(STATE, st)
    log(f"  resource_point: {KIND_NAMES[kind]} placed at X:{x} Y:{y} and an army is marching to build it")

    # 4) the alliance marker (only a chosen type; 'the one on the old point' needs the old point's marker)
    if marker and marker_type and marker_type != "old":
        log(f"  - resource_point: marker '{marker_type}' - placing markers is not built yet")
    elif marker:
        log("  - resource_point: no marker stood on an old point the bot saw - no marker placed")
    smart.recover_screen(g)
    return True


def marker_probe(g, sleep, x=66, y=59, only_char="", **_):
    """v649 (test only): look at how the game offers the alliance marker on the resource point - camera to X/Y,
    tap the building, frame rp_mark1; tap a 'mark' button if one is read, frame rp_mark2; nothing is confirmed."""
    import smart
    try:
        import health_link
        who = health_link.char() or "default"
    except Exception:
        who = "default"
    if only_char and str(only_char).lower() not in str(who).lower():
        log(f"  - marker_probe: meant for {only_char}, the game is on {who} - nothing done")
        return True
    if not _goto(g, sleep, int(x), int(y)):
        log("  ! marker_probe: camera did not move")
        return True
    smart.recover_screen(g)
    g.click_rel(*GHOST); sleep(2.5)
    img = g.screenshot(); _dbg("mark1", img)
    bx = _boxes(g, img)
    log("  marker_probe: words " + " | ".join(b[3][:18] for b in bx[:30]))
    m = next((b for b in bx if "mark" in b[3]), None)
    if m:
        g.click_rel(m[0], m[1]); sleep(2.5)
        img = g.screenshot(); _dbg("mark2", img)
        log("  marker_probe: after 'mark': " + " | ".join(b[3][:18] for b in _boxes(g, img)[:30]))
    _close(g, sleep)
    return True
