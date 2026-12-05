"""v587: Attack Baulur (Ironhand Baulur, the boss of the barbarian camps) - first step: learn what the map shows."""
import os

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
    """Yellow camp triangles on a zoomed-out map (Filter: Barbarian Stronghold) -> [(x, y)] relative."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (22, 150, 200), (34, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _l, st, ce = cv2.connectedComponentsWithStats(m)
    out = []
    k = W / 946.0
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 8 * k <= w <= 40 * k and 4 * k <= h <= 22 * k and w >= h and a >= 18 * k * k:
            cx, cy = ce[i][0] / W, ce[i][1] / H
            if (0.045 < cx < 0.185 and 0.08 < cy < 0.70) or cy < 0.07 or cx > 0.875 or cy > 0.86:
                continue                                     # Filter panel legend, top bar, army list, bottom buttons
            out.append((round(float(cx), 4), round(float(cy), 4)))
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
        sx, sy = g.to_screen(0.5 + random.uniform(-0.02, 0.02), 0.5 + random.uniform(-0.02, 0.02))
        pyautogui.moveTo(sx - 30, sy - 20); sleep(0.2)
        pyautogui.moveTo(sx, sy); sleep(0.3)
        for i in range(8):
            pyautogui.scroll(-5 * 120); sleep(0.8)
        sleep(1.5)
        sc, y, _o = _filter_header(g.screenshot())
        if sc >= 0.75 and y > 0.11:
            return True
    return False


def zoom_in(g, sleep, steps=16):
    import pyautogui
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx - 20, sy); sleep(0.2)
    pyautogui.moveTo(sx, sy); sleep(0.3)
    for i in range(int(steps)):
        pyautogui.scroll(5 * 120); sleep(0.7)
    sleep(1.5)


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
