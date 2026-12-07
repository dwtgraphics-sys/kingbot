"""v587: Attack Baulur (Ironhand Baulur, the boss of the barbarian camps) - first step: learn what the map shows."""
import os
import time

from common import log, BASE


def _shot(g, name, img=None):
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", name), g.screenshot() if img is None else img)
    except Exception:
        pass


def explore(g, sleep, steps=4):
    """Photographs the map while zooming out step by step. Nothing is tapped."""
    import pyautogui
    import smart
    from common import press_key
    if smart._in_city(g):
        press_key("space"); sleep(6)
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx, sy)
    _shot(g, "baulur_z0.png")
    for i in range(1, int(steps) + 1):
        pyautogui.scroll(-5 * 120); sleep(2.5)
        _shot(g, f"baulur_z{i}.png")
    log(f"  baulur explore: {steps} zoom steps photographed")
    press_key("space"); sleep(5)
    if not smart._in_city(g):
        press_key("space"); sleep(5)
    return True


def camp_icons(img):
    """Yellow camp icons on a map zoomed out a few steps (Filter: Barbarian Stronghold) -> [(x, y)] relative.
    Brighter and more saturated than the ground around them, so day, dawn and night maps all work."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    k = W / 946.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hh, ss, vv = [hsv[..., i].astype(np.int16) for i in range(3)]
    bgs = cv2.medianBlur(hsv[..., 1], 31).astype(np.int16)
    bgv = cv2.medianBlur(hsv[..., 2], 31).astype(np.int16)
    m = ((hh >= 22) & (hh <= 35) & (ss > 115) & (vv > 135) &
         (((ss - bgs >= 25) & (vv - bgv >= 12)) | ((ss - bgs >= 8) & (vv - bgv >= 40)))).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _l, st, ce = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 8 * k <= w <= 40 * k and 4 * k <= h <= 22 * k and w >= h and a >= 18 * k * k:
            cx, cy = ce[i][0] / W, ce[i][1] / H
            if (cx < 0.185 and 0.05 < cy < 0.70) or cy < 0.07 or cx > 0.875 or cy > 0.86:
                continue                                     # Filter panel legend, top bar, army list, bottom buttons
            out.append((round(float(cx), 4), round(float(cy), 4)))
    return out


def far_camps(img):
    """Camp marks at the farthest zoom: tiny yellow triangles (about 5 x 3 px at 946 wide) -> [(px, py)] in pixels."""
    import cv2
    H, W = img.shape[:2]
    k = W / 946.0
    import numpy as np
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hh, ss, vv = [hsv[..., i].astype(np.int16) for i in range(3)]
    bgs = cv2.medianBlur(hsv[..., 1], 15).astype(np.int16)            # day: green map, night: dark teal map,
    bgv = cv2.medianBlur(hsv[..., 2], 15).astype(np.int16)            # dawn: golden map
    # the mark is BRIGHTER and more saturated than the ground around it; the olive alliance-territory squares are
    # darker than the ground and are left out
    m = ((hh >= 25) & (hh <= 35) & (ss > 115) & (vv > 135) & (((ss - bgs >= 25) & (vv - bgv >= 12)) | ((ss - bgs >= 8) & (vv - bgv >= 40)))).astype(np.uint8)
    n, _l, st, ce = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 3 * k <= w <= 9 * k and 2 <= h <= 6 * k and a >= 5 and a >= 0.40 * w * h and w >= h:
            cx, cy = ce[i]
            fx, fy = cx / W, cy / H
            if (fx < 0.115 and 0.05 < fy < 0.47) or fy < 0.04 or (fy > 0.86 and (fx < 0.08 or fx > 0.70)):
                continue                                     # the Filter panel, top bar, corner buttons
            out.append((float(cx), float(cy)))
    return out


def read_coords(g, img=None):
    """'#3796 X:708 Y:678' at the top left of the map -> (kingdom, x, y) or None."""
    import re
    import smart
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    try:
        t = " ".join(b[4] for b in smart._ocr_boxes(img[:int(0.045 * h), :int(0.30 * w)], "map_coords.png", 3.0))
    except Exception:
        t = ""
    m = re.search(r"#?\s*(\d{3,5})\D{1,4}X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})", t.replace("O", "0"), re.I)
    if not m:
        log(f"    baulur: coordinates not read ('{t[:40]}')")
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def explore2(g, sleep, zoom=10):
    """The coordinate window, the fully zoomed-out map and its Filter panel - photographed, nothing attacked."""
    import pyautogui
    import smart
    from common import press_key
    if smart._in_city(g):
        press_key("space"); sleep(6)
    img = g.screenshot()
    log(f"  baulur explore2: coordinates {read_coords(g, img)}")
    g.click_rel(0.085, 0.022); sleep(2.5)
    _shot(g, "baulur_e2_coordwin.png")
    smart.recover_screen(g)
    if smart._in_city(g):
        press_key("space"); sleep(6)
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx, sy)
    for i in range(int(zoom)):
        pyautogui.scroll(-5 * 120); sleep(1.5)
    sleep(1.5)
    img = g.screenshot()
    _shot(g, "baulur_e2_max.png", img)
    h, w = img.shape[:2]
    boxes = smart._ocr_boxes(img[int(0.05 * h):int(0.75 * h), :int(0.22 * w)], "baulur_filter.png", 2.0)
    log("  baulur explore2: left panel " + " | ".join(f"{b[4]}@{b[1]:.0f}" for b in boxes)[:300])
    log(f"  baulur explore2: camps seen {camp_icons(img)}")
    press_key("space"); sleep(5)
    if not smart._in_city(g):
        press_key("space"); sleep(5)
    return True


def explore3(g, sleep, zoom=14):
    import pyautogui
    import smart
    from common import press_key
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return True
    img = g.screenshot(); _shot(g, "baulur_e3_map.png", img)
    log(f"  baulur explore3: coordinates {read_coords(g, img)}")
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx, sy)
    for i in range(int(zoom)):
        pyautogui.scroll(-5 * 120); sleep(1.2)
    sleep(2)
    img = g.screenshot(); _shot(g, "baulur_e3_max.png", img)
    log(f"  baulur explore3: coordinates at max zoom {read_coords(g, img)}")
    g.click_rel(0.018, 0.019); sleep(2.5)
    img = g.screenshot(); _shot(g, "baulur_e3_blue.png", img)
    h, w = img.shape[:2]
    boxes = smart._ocr_boxes(img[int(0.05 * h):int(0.75 * h), :int(0.22 * w)], "baulur_filter.png", 2.0)
    log("  baulur explore3: left panel " + " | ".join(f"{b[4]}@{b[1]:.0f}" for b in boxes)[:300])
    log(f"  baulur explore3: camps seen {camp_icons(img)}")
    g.click_rel(0.085, 0.019); sleep(2.5)
    _shot(g, "baulur_e3_coordtap.png")
    smart.recover_screen(g)
    return True


def explore4(g, sleep, zoom=14):
    import pyautogui
    import smart
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return True
    g.click_rel(0.19, 0.021); sleep(2.5)
    img = g.screenshot(); _shot(g, "baulur_e4_coordwin.png", img)
    h, w = img.shape[:2]
    bx = smart._ocr_boxes(img[int(0.15 * h):int(0.85 * h), int(0.2 * w):int(0.8 * w)], "baulur_cw.png", 2.0)
    log("  baulur explore4: coordinate window " + " | ".join(b[4] for b in bx)[:300])
    smart.recover_screen(g)
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return True
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx, sy)
    for i in range(int(zoom)):
        pyautogui.scroll(-5 * 120); sleep(1.2)
    sleep(2)
    g.click_rel(0.018, 0.306); sleep(2.5)
    img = g.screenshot(); _shot(g, "baulur_e4_filter.png", img)
    camps = camp_icons(img)
    log(f"  baulur explore4: camps seen after ticking Barbarian Stronghold {camps}")
    if camps:
        c = min(camps, key=lambda p: abs(p[0] - 0.5) + abs(p[1] - 0.5))
        g.click_rel(*c); sleep(3)
        _shot(g, "baulur_e4_tap1.png")
        sleep(3)
        img = g.screenshot(); _shot(g, "baulur_e4_tap2.png", img)
        log(f"  baulur explore4: tapped the camp at {c}")
    smart.recover_screen(g)
    return True


# ------------------------------------------------------------------ map helpers
def _type_digits(n, sleep):
    from common import press_key
    for _ in range(5):
        press_key("backspace"); sleep(0.06)
    for ch in str(int(n)):
        press_key(ch); sleep(0.1)


def goto_xy(g, sleep, x, y):
    """The coordinate bar at the top of the map: tap it, type X and Y, tap the magnifier. The camera centres there."""
    import smart
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return False
    g.click_rel(0.19, 0.021); sleep(1.8)
    if _filter_header(g.screenshot())[0] >= 0.75:            # still zoomed out: the tap missed the coordinate bar
        log("    baulur: still zoomed out - the coordinates were not typed")
        return False
    g.click_rel(0.497, 0.290); sleep(0.8)
    _type_digits(x, sleep)
    g.click_rel(0.580, 0.290); sleep(0.8)
    _type_digits(y, sleep)
    sleep(0.4)
    g.click_rel(0.632, 0.290); sleep(3.5)
    return True


def _filter_header(img):
    """The 'Filter' header of the map's left panel -> (score, y, open?)."""
    import cv2
    import numpy as np
    tpl = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_templates", "baulur_filter_hdr.png"))
    H, W = img.shape[:2]
    k = W / 946.0
    if abs(k - 1) > 0.03:
        tpl = cv2.resize(tpl, None, fx=k, fy=k)
    reg = img[:int(0.4 * H), :int(0.12 * W)]
    r = cv2.matchTemplate(cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY), cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
    _mn, mx, _l, loc = cv2.minMaxLoc(r)
    y = loc[1] + tpl.shape[0] / 2.0
    tri = img[int(y - 6 * k):int(y + 6 * k), int(84 * k):int(100 * k)].min(axis=2)
    ys, _xs = np.where(tri > 200)
    opened = None
    if len(ys) > 4:
        rows = {}
        for yy in ys:
            rows[yy] = rows.get(yy, 0) + 1
        ks = sorted(rows)
        opened = sum(rows[q] for q in ks[-2:]) > sum(rows[q] for q in ks[:2])
    return float(mx), y / H, opened


def filter_panel(g, img=None):
    """The y of the 'Barbarian Stronghold' checkbox when the Filter panel is on screen and open, else None."""
    img = g.screenshot() if img is None else img
    sc, y, opened = _filter_header(img)
    if sc < 0.75 or not opened:
        return None
    return y + 0.177


def zoom_max(g, sleep):
    """Scroll out to the farthest zoom (the panel shows 'Battle List' above 'Filter'). True when there."""
    import pyautogui
    import random
    for attempt in range(4):
        sx, sy = g.to_screen(0.5, 0.5)                       # v713: the map centre, no random spot (owner rule 5 Dec)
        pyautogui.moveTo(sx - 30, sy - 20); sleep(0.2)
        pyautogui.moveTo(sx, sy); sleep(0.3)
        for i in range(22):                                  # always all the way out: the scale must be the same
            pyautogui.scroll(-5 * 120); sleep(0.45)
        sleep(2.0)
        sc, y, _o = _filter_header(g.screenshot())
        if sc >= 0.75 and y > 0.11:
            return True
    return False


def zoom_in(g, sleep, steps=16):
    """Back to the normal map zoom: from the far kingdom view, scrolling in did not come back (5 Dec) - the city
    and the map again (SPACE twice) always give the normal zoom."""
    import smart
    from common import press_key
    if not smart._on_map(g) and _filter_header(g.screenshot())[0] < 0.75:
        return
    press_key("space"); sleep(5)
    if smart.what_screen(g) != "city":
        smart.ensure_screen(g, sleep, "city")
    smart.goto_map(g, sleep, "attack_baulur")


def stronghold_on(g, sleep):
    """Opens the Filter panel when folded and ticks 'Barbarian Stronghold' when it is not ticked."""
    import cv2
    img = g.screenshot()
    sc, y, opened = _filter_header(img)
    if sc < 0.75:
        return False
    if not opened:
        g.click_rel(0.06, y); sleep(1.5)
        img = g.screenshot()
        sc, y, opened = _filter_header(img)
        if not opened:
            return False
    yb = y + 0.177
    H, W = img.shape[:2]
    box = img[int((yb - 0.018) * H):int((yb + 0.018) * H), int(0.008 * W):int(0.030 * W)]
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    green = float(((hsv[..., 0] > 35) & (hsv[..., 0] < 85) & (hsv[..., 1] > 140) & (hsv[..., 2] > 140)).mean())
    if green < 0.12:
        g.click_rel(0.019, yb); sleep(2.0)
        log("    baulur: 'Barbarian Stronghold' ticked in the map filter")
    return True


def explore5(g, sleep):
    import smart
    shots = []
    for i, (x, y) in enumerate(((885, 284), (785, 284), (885, 384))):
        zoom_in(g, sleep)
        goto_xy(g, sleep, x, y)
        if i == 0:
            _shot(g, "baulur_e5_goto.png")
        smart.recover_screen(g)
        z = zoom_max(g, sleep)
        st = stronghold_on(g, sleep) if z else False
        sleep(1.5)
        img = g.screenshot(); _shot(g, f"baulur_e6_{x}_{y}.png", img)
        log(f"  baulur explore5: {x},{y}: farthest zoom {z}, filter {st}, camps {camp_icons(img)}")
    zoom_in(g, sleep)
    smart.recover_screen(g)
    return True


# ------------------------------------------------------------------ survey: every camp of the kingdom
CAMPS_FILE = os.path.join(BASE, "baulur_camps.json")


def _load_camps():
    import json
    try:
        return json.load(open(CAMPS_FILE, encoding="utf-8"))
    except Exception:
        return {}


def _save_camps(d):
    import json
    with open(CAMPS_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def _view(g, sleep, x, y, name=None):
    """Go to x,y, zoom all the way out, make sure camps are shown -> camp marks in pixels (or None)."""
    import smart
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return None
    zoom_in(g, sleep)
    if not goto_xy(g, sleep, x, y):
        return None
    smart.recover_screen(g)
    if not zoom_max(g, sleep):
        log(f"    baulur survey: {x},{y}: the farthest zoom was not reached")
        return None
    stronghold_on(g, sleep)
    sleep(1.2)
    img = g.screenshot()
    if name:
        _shot(g, name, img)
    return far_camps(img), img.shape[1], img.shape[0]


def _pairs(a, b, tol=18):
    """Marks of view a matched with marks of view b (the camera moved, so all marks moved by about the same)."""
    best = []
    for (ax, ay) in a:
        for (bx, by) in b:
            dx, dy = bx - ax, by - ay
            pr = []
            for (px, py) in a:
                q = min(b, key=lambda q: abs(px + dx - q[0]) + abs(py + dy - q[1]))
                if abs(px + dx - q[0]) <= tol and abs(py + dy - q[1]) <= tol:
                    pr.append(((px, py), q))
            if len(pr) > len(best):
                best = pr
    return best


def _phi(p, W, H):
    u, v = (p[0] - W / 2.0) / W, (p[1] - H / 2.0) / H
    return [u, v, u * v, v * v, u * u]


def survey(g, sleep, kingdom=None):
    """Finds every Baulur camp of the kingdom from the farthest zoom with the 'Barbarian Stronghold' filter, and
    saves their coordinates in baulur_camps.json under the kingdom number. The scale is measured first."""
    import smart
    kd = str(kingdom or "")
    if not kd:
        try:
            kd = str(smart.read_kingdom() if hasattr(smart, "read_kingdom") else "")
        except Exception:
            kd = ""
    kd = kd or "3796"
    import numpy as np
    c0, D = (600, 600), 150
    v0 = _view(g, sleep, *c0, name="baulur_sv_0.png")
    if not v0:
        log("  ! baulur survey: the first view failed")
        return False
    p0, W, H = v0
    rows_x, rows_y, bx, by = [], [], [], []
    for (ox, oy) in ((D, 0), (-D, 0), (0, D), (0, -D)):
        v = _view(g, sleep, c0[0] + ox, c0[1] + oy, name=f"baulur_sv_{ox}_{oy}.png")
        if not v:
            continue
        for p, q in _pairs(p0, v[0]):
            d = [b_ - a_ for a_, b_ in zip(_phi(p, W, H), _phi(q, W, H))]
            rows_x.append(d); bx.append(-ox)
            rows_y.append(d); by.append(-oy)
    if len(rows_x) < 8:
        log(f"  ! baulur survey: the scale could not be measured ({len(p0)} marks, {len(rows_x)} matches)")
        return False
    A = np.array(rows_x); BX = np.array(bx, float); BY = np.array(by, float)
    keep = np.ones(len(A), bool)
    for _it in range(3):                                     # wrongly matched marks are dropped, then fitted again
        cX = np.linalg.lstsq(A[keep], BX[keep], rcond=None)[0]
        cY = np.linalg.lstsq(A[keep], BY[keep], rcond=None)[0]
        r = np.abs(A @ cX - BX) + np.abs(A @ cY - BY)
        lim = max(4.0, 2.5 * float(np.median(r[keep])))
        nk = r <= lim
        if nk.sum() < 8 or (nk == keep).all():
            break
        keep = nk
    err = float(r[keep].mean())
    rows_x = [rw for rw, k_ in zip(rows_x, keep) if k_]
    def to_xy(cx, cy, p):
        f = _phi(p, W, H)
        return cx + float(np.dot(f, cX)), cy + float(np.dot(f, cY))
    spx = abs(to_xy(0, 0, (W * 0.9, H / 2))[0] - to_xy(0, 0, (W * 0.1, H / 2))[0])
    spy = abs(to_xy(0, 0, (W / 2, H * 0.9))[1] - to_xy(0, 0, (W / 2, H * 0.1))[1])
    log(f"  baulur survey: scale measured from {len(rows_x)} matches (mean error {err:.1f}); a view covers "
        f"about {spx:.0f} x {spy:.0f}")
    if spx < 100 or spy < 60 or err > 30:
        log("  ! baulur survey: the scale looks wrong - stopped")
        return False
    span_x, span_y = spx * 0.85, spy * 0.85
    xs = [int(span_x / 2)]
    while xs[-1] + span_x / 2 < 1199:
        xs.append(int(min(1199 - span_x / 2 + 30, xs[-1] + span_x)))
    ys = [int(span_y / 2)]
    while ys[-1] + span_y / 2 < 1199:
        ys.append(int(min(1199 - span_y / 2 + 30, ys[-1] + span_y)))
    log(f"  baulur survey: {len(xs) * len(ys)} views (x {xs}, y {ys})")
    ax = [list(map(float, cX))]
    ay = [list(map(float, cY))]
    found = []
    for cy in ys:
        for cx in xs:
            v = _view(g, sleep, cx, cy, name=f"baulur_sv_{cx}_{cy}.png")
            if not v:
                continue
            n0 = len(found)
            for p in v[0]:
                if not (0.12 * W < p[0] < 0.88 * W and 0.10 * H < p[1] < 0.90 * H):
                    continue
                X, Y = to_xy(cx, cy, p)
                if 0 <= X <= 1199 and 0 <= Y <= 1199 and not any(abs(X - a) < 40 and abs(Y - b) < 40 for a, b in found):
                    found.append((X, Y))
            log(f"    baulur survey: view {cx},{cy}: {len(v[0])} marks, {len(found) - n0} new")
    zoom_in(g, sleep)
    smart.recover_screen(g)
    d = _load_camps()
    d[kd] = {"at": time.strftime("%Y-%m-%d %H:%M"), "scale": [ax, ay],
             "camps": sorted([[int(round(a)), int(round(b))] for a, b in found])}
    _save_camps(d)
    log(f"  baulur survey: kingdom {kd}: {len(found)} camps saved")
    try:
        import control
        control.CITY["baulur_camps"] = {"kingdom": kd, "count": len(found), "at": d[kd]["at"]}
    except Exception:
        pass
    return True


# ------------------------------------------------------------------ visiting a camp / attacking
STATE_FILE = os.path.join(BASE, "baulur_state.json")


def skulls(img):
    """The red hexagon with a white skull under a standing Ironhand Baulur -> [(x, y)] relative."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    k = W / 946.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    red = (((hsv[..., 0] < 9) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 150) & (hsv[..., 2] > 140)).astype(np.uint8)
    white = (img.min(axis=2) > 200).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)))
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (14 * k <= w <= 30 * k and 14 * k <= h <= 32 * k):
            continue
        cy = (y + h / 2) / H
        if cy < 0.08 or cy > 0.86:
            continue
        m, _l2, s2, _c2 = cv2.connectedComponentsWithStats(white[y:y + h, x:x + w])
        if m < 2:
            continue
        j = max(range(1, m), key=lambda q: s2[q][4])
        bw, bh, ba = s2[j][2], s2[j][3], s2[j][4]
        if ba >= 0.08 * w * h and 0.75 <= bw / max(1, bh) <= 1.6 and bw >= 0.3 * w:
            out.append(((x + w / 2) / W, cy))
    return sorted(out, key=lambda p: abs(p[0] - 0.5) + abs(p[1] - 0.5))


def _popup_text(g, img=None):
    import smart
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    try:
        return " ".join(b[4] for b in smart._ocr_boxes(img[int(0.15 * h):int(0.85 * h), int(0.2 * w):int(0.8 * w)],
                                                      "baulur_popup.png", 2.0))
    except Exception:
        return ""


def _popup_xy_digits(img, a):
    """'X:886 Y:282' (grey on the light popup) above the ATTACK button at a -> (x, y) by the bot's digit reader."""
    import bar_digits
    H, W = img.shape[:2]
    ax, ay = a[0], a[1]
    for dy in (0, -3, 3, -6, 6):
        y0, y1 = int((ay - 0.314) * H) + dy, int((ay - 0.286) * H) + dy
        x0, x1 = int((ax - 0.019) * W), int((ax + 0.076) * W)
        if y0 < 0 or x0 < 0:
            continue
        r = bar_digits.read_xy_any(255 - img[y0:y1, x0:x1])
        if r and 0 <= r[0] <= 1199 and 0 <= r[1] <= 1199:
            return r
    return None


def _popup_xy(t):
    import re
    m = re.search(r"X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})", t)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _send(g, sleep, q):
    """ATTACK pressed: New Troop -> the queue's commanders / troops -> MARCH. True when the army left."""
    import smart
    nt = g.find_image("btn_new_troop", 0.78)
    if not nt:
        log("    baulur: no free march slot (New Troop missing)")
        return False
    g.click_rel(*nt[0]); sleep(3)
    ty = [str(x) for x in (q.get("types") or []) if str(x) in ("infantry", "cavalry", "archer", "siege")]
    n = int(q.get("limit") or 0) if q.get("limit_on") and len(ty) == 1 else 0
    c1, c2 = str(q.get("commander1") or ""), str(q.get("commander2") or "")
    try:
        smart._build_army(g, sleep, 0, c1, c2, ty[0] if len(ty) == 1 else "", n)
    except Exception as e:
        log(f"    (baulur: the army was not set: {e!r})")
    m = g.find_image("btn_march", 0.78)
    if not m:
        _shot(g, "baulur_nomarch.png")
        smart.recover_screen(g)
        return False
    g.click_rel(*m[0]); sleep(3)
    if g.find_image("btn_march", 0.78):
        _shot(g, "baulur_march_stuck.png")
        smart.recover_screen(g)
        return False
    return True


def _zoom_steps(g, sleep, n, at=(0.5, 0.5)):
    """n > 0: scroll out n steps, n < 0: scroll in, with the mouse at `at` (the zoom keeps that point in place)."""
    import pyautogui
    sx, sy = g.to_screen(*at)
    pyautogui.moveTo(sx - 15, sy); sleep(0.2); pyautogui.moveTo(sx, sy); sleep(0.3)
    for _ in range(abs(int(n))):
        pyautogui.scroll((-5 if n > 0 else 5) * 120); sleep(1.2)
    sleep(1.0)


def _read_popup(g, sleep, x, y, tag):
    img = g.screenshot()
    t = _popup_text(g, img)
    if "baulur" not in t.lower():
        return None
    _shot(g, f"baulur_popup_{x}_{y}{tag}.png", img)
    a = g.find_image("btn_attack_red", 0.75, img=img)
    xy = (_popup_xy_digits(img, a[0]) if a else None) or _popup_xy(t)
    return {"alive": bool(a), "a": a[0] if a else None, "xy": xy, "text": t}


def visit(g, sleep, x, y, q=None, dry=False):
    """Goes to a camp. Returns {'state': 'sent'|'standing'|'gone'|'nocamp'|'refused'|'fail', 'xy': (x, y)}.
    The survey's coordinates can be some 30 off: the map is zoomed out three steps, where the camp's yellow icon
    shows, and the icon nearest the middle is tapped (it opens the Baulur's popup)."""
    import smart
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return {"state": "fail"}
    zoom_in(g, sleep)
    if not goto_xy(g, sleep, x, y):
        return {"state": "fail"}
    smart.recover_screen(g)
    p = None
    # 1. a standing Baulur next to the target is tapped directly (its skull marker)
    img = g.screenshot()
    sk = [s_ for s_ in skulls(img) if abs(s_[0] - 0.5) < 0.30 and abs(s_[1] - 0.5) < 0.38]
    if sk:
        g.click_rel(sk[0][0], sk[0][1] - 0.045); sleep(2.5)
        p = _read_popup(g, sleep, x, y, "") or (g.click_rel(*sk[0]), sleep(2.5), _read_popup(g, sleep, x, y, "b"))[2]
    if p is None:
        smart.recover_screen(g)
        _zoom_steps(g, sleep, 3)
        img = g.screenshot()
        icons = camp_icons(img)
        if not icons:
            _shot(g, f"baulur_nocamp_{x}_{y}.png", img)
            _zoom_steps(g, sleep, -3)
            return {"state": "nocamp"}
        c = min(icons, key=lambda q_: abs(q_[0] - 0.5) + abs(q_[1] - 0.42))
        g.click_rel(*c); sleep(2.5)
        p = _read_popup(g, sleep, x, y, "c")
        if p is None:                                        # the tap centred the camp: its campfire opens the
            _shot(g, f"baulur_icontap_{x}_{y}.png")          # Baulur's popup (standing, or the time until he returns)
            img = g.screenshot()
            sk = sorted(skulls(img), key=lambda s_: abs(s_[0] - 0.5) + abs(s_[1] - 0.47))
            tap = (sk[0][0], sk[0][1] - 0.045) if sk and abs(sk[0][0] - 0.5) + abs(sk[0][1] - 0.47) < 0.35 else (0.497, 0.47)
            g.click_rel(*tap); sleep(2.5)
            p = _read_popup(g, sleep, x, y, "f")
        if p is None:
            smart.recover_screen(g)
            _zoom_steps(g, sleep, -3, c)                     # in on the camp itself, then its skull
            img = g.screenshot()
            sk = sorted(skulls(img), key=lambda s_: abs(s_[0] - c[0]) + abs(s_[1] - c[1]))
            if not sk:
                _shot(g, f"baulur_gone_{x}_{y}.png", img)
                return {"state": "gone"}
            g.click_rel(sk[0][0], sk[0][1] - 0.045); sleep(2.5)
            p = _read_popup(g, sleep, x, y, "d")
            if p is None:
                smart.recover_screen(g)
                return {"state": "fail"}
    if not p["alive"]:
        import re
        back = None
        m = re.search(r"about\s*(\d+)\s*([hm])", p["text"], re.I)
        if m:
            back = int(m.group(1)) * (3600 if m.group(2).lower() == "h" else 60)
        else:
            m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", p["text"])
            if m:
                back = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        smart.recover_screen(g)
        return {"state": "gone", "xy": p["xy"], "back": back, "text": p["text"][:80]}
    if dry or q is None:
        smart.recover_screen(g)
        return {"state": "standing", "xy": p["xy"]}
    g.click_rel(*p["a"][:2]); sleep(3)
    t2 = _popup_text(g).lower()
    if "pass" in t2 or "cannot" in t2 or "territor" in t2:
        _shot(g, f"baulur_refused_{x}_{y}.png")
        smart.recover_screen(g)
        return {"state": "refused", "xy": p["xy"], "text": t2[:80]}
    ok = _send(g, sleep, q)
    return {"state": "sent" if ok else "fail", "xy": p["xy"]}


def _state():
    import json
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        return {}


def run(g, sleep, queues=None, round_wait_min=10, chain_next=True, kingdom=None, dry_run=False, **_ignored):
    """Attack Baulur: one army per queue that is on, at the nearest camps whose Baulur stands."""
    import json
    import smart
    d = _load_camps()
    kd = str(kingdom or (list(d)[0] if len(d) == 1 else "3796"))
    camps = [tuple(c) for c in (d.get(kd) or {}).get("camps") or []]
    if not camps:
        log(f"  - attack_baulur: no camps saved for kingdom {kd} yet - the kingdom is surveyed first")
        survey(g, sleep, kd)
        camps = [tuple(c) for c in (_load_camps().get(kd) or {}).get("camps") or []]
        if not camps:
            return True
    merged = []
    for c in camps:                                          # two marks of one camp from two survey views
        if not any(abs(c[0] - m[0]) < 40 and abs(c[1] - m[1]) < 40 for m in merged):
            merged.append(c)
    camps = merged
    st = _state()
    now = time.time()
    if now < float(st.get("round_until") or 0) and not dry_run:
        log("  - attack_baulur: waiting after the last round until "
            + time.strftime("%H:%M", time.localtime(float(st["round_until"]))))
        return True
    qs = [q for q in (queues or []) if isinstance(q, dict) and q.get("on")] or [{}]
    skip = st.setdefault("skip", {})
    last = st.get("last") or [600, 600]
    todo = [c for c in camps if float(skip.get(f"{c[0]},{c[1]}", 0)) < now]
    log(f"  attack_baulur: kingdom {kd}: {len(camps)} camps, {len(todo)} to look at, {len(qs)} army queue(s)")
    sent, looked = 0, 0
    qi = 0
    while todo and qi < len(qs) and looked < 12:
        c = min(todo, key=lambda p: abs(p[0] - last[0]) + abs(p[1] - last[1]))
        todo.remove(c)
        looked += 1
        r = visit(g, sleep, c[0], c[1], qs[qi], dry=dry_run)
        key = f"{c[0]},{c[1]}"
        log(f"    attack_baulur: camp {key}: {r.get('state')}" + (f" (Baulur at {r['xy'][0]},{r['xy'][1]})" if r.get("xy") else ""))
        last = list(c)
        if r.get("xy") and (abs(r["xy"][0] - c[0]) > 1 or abs(r["xy"][1] - c[1]) > 1) and \
                abs(r["xy"][0] - c[0]) < 60 and abs(r["xy"][1] - c[1]) < 60:
            try:                                             # the camp's real place, read on the Baulur's popup
                dd = _load_camps()
                lst = dd[kd]["camps"]
                if [c[0], c[1]] in lst:
                    lst[lst.index([c[0], c[1]])] = [int(r["xy"][0]), int(r["xy"][1])]
                    _save_camps(dd)
                    skip.pop(key, None)
                    key = f"{r['xy'][0]},{r['xy'][1]}"
            except Exception:
                pass
        if r["state"] == "sent":
            sent += 1; qi += 1
            skip[key] = now + 9 * 3600                       # beaten -> back in about 9 hours
        elif r["state"] == "standing":
            qi += 1
        elif r["state"] == "gone":
            skip[key] = now + (min(10 * 3600, r["back"]) if r.get("back") else 45 * 60)
        elif r["state"] == "nocamp":                         # no camp there: looked at again later, and after
            miss = st.setdefault("nocamp", {})               # three misses the survey's mark is dropped
            miss[key] = int(miss.get(key, 0)) + 1
            skip[key] = now + 6 * 3600
            if miss[key] >= 3:
                try:
                    dd = _load_camps()
                    if [c[0], c[1]] in dd[kd]["camps"]:
                        dd[kd]["camps"].remove([c[0], c[1]])
                        _save_camps(dd)
                        log(f"    attack_baulur: no camp at {key} three times - removed from the list")
                except Exception:
                    pass
        elif r["state"] == "refused":
            skip[key] = now + 24 * 3600                      # outside the alliance's open passes
        if r["state"] == "fail" and looked >= 3 and not sent:
            break
    st["last"] = last
    if not todo or looked >= 12:
        st["round_until"] = now + max(0, int(round_wait_min or 0)) * 60
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f)
    zoom_in(g, sleep)
    smart.recover_screen(g)
    log(f"  attack_baulur: {sent} army(ies) sent, {looked} camp(s) looked at")
    return True


def explore6(g, sleep, x=705, y=672):
    """Zooms out step by step at a known camp and photographs each step (which zoom shows the camp icon)."""
    import pyautogui
    import smart
    if not smart.goto_map(g, sleep, "attack_baulur"):
        return True
    zoom_in(g, sleep)
    goto_xy(g, sleep, x, y)
    smart.recover_screen(g)
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx - 20, sy); sleep(0.2); pyautogui.moveTo(sx, sy); sleep(0.3)
    for i in range(1, 9):
        pyautogui.scroll(-5 * 120); sleep(1.6)
        img = g.screenshot()
        _shot(g, f"baulur_e7_{i}.png", img)
        log(f"  baulur explore6: step {i}: camp icons {camp_icons(img)} filter {_filter_header(img)[:2]}")
    zoom_in(g, sleep)
    return True
