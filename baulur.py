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


def filter_panel(g, img=None):
    """At the farthest zoom the map shows 'Battle List' / 'Filter' on the left -> the y of 'Barbarian Stronghold'."""
    import smart
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    boxes = smart._ocr_boxes(img[int(0.05 * h):int(0.62 * h), :int(0.13 * w)], "baulur_filter.png", 2.5)
    txt = " ".join(b[4].lower() for b in boxes)
    if "filter" not in txt and "barbarian" not in txt and "markers" not in txt:
        return None
    for b in boxes:
        if "barbar" in b[4].lower() or "strongh" in b[4].lower():
            return (int(0.05 * h) + (b[1] + b[3]) / 2.0 / 2.5) / h if False else (0.05 + ((b[1] + b[3]) / 2.0) / h)
    return 0.306


def zoom_max(g, sleep):
    """Scroll out until the Filter panel shows (the farthest zoom). True when it does."""
    import pyautogui
    import random
    for attempt in range(3):
        sx, sy = g.to_screen(0.5 + random.uniform(-0.02, 0.02), 0.5 + random.uniform(-0.02, 0.02))
        pyautogui.moveTo(sx - 30, sy - 20); sleep(0.2)
        pyautogui.moveTo(sx, sy); sleep(0.3)
        for i in range(8):
            pyautogui.scroll(-5 * 120); sleep(0.9)
        sleep(1.5)
        if filter_panel(g) is not None:
            return True
    return False


def zoom_in(g, sleep, steps=8):
    import pyautogui
    sx, sy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(sx - 20, sy); sleep(0.2)
    pyautogui.moveTo(sx, sy); sleep(0.3)
    for i in range(int(steps)):
        pyautogui.scroll(5 * 120); sleep(0.9)
    sleep(1.5)


def stronghold_on(g, sleep):
    """Ticks 'Barbarian Stronghold' in the Filter panel when it is not ticked (green tick = on)."""
    import cv2
    yb = filter_panel(g)
    if yb is None:
        return False
    img = g.screenshot()
    H, W = img.shape[:2]
    box = img[int((yb - 0.02) * H):int((yb + 0.02) * H), int(0.005 * W):int(0.032 * W)]
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    green = float(((hsv[..., 0] > 40) & (hsv[..., 0] < 85) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)).mean())
    if green < 0.15:
        g.click_rel(0.018, yb); sleep(2.0)
        log("    baulur: 'Barbarian Stronghold' ticked in the map filter")
    return True


def explore5(g, sleep):
    import smart
    ok = goto_xy(g, sleep, 885, 284)
    img = g.screenshot(); _shot(g, "baulur_e5_goto.png", img)
    log(f"  baulur explore5: went to 885,284 ({ok})")
    smart.recover_screen(g)
    z = zoom_max(g, sleep)
    log(f"  baulur explore5: farthest zoom {z}")
    if z:
        stronghold_on(g, sleep)
        img = g.screenshot(); _shot(g, "baulur_e5_max_a.png", img)
        log(f"  baulur explore5: camps at 885,284 {camp_icons(img)}")
        zoom_in(g, sleep)
        goto_xy(g, sleep, 785, 284)
        smart.recover_screen(g)
        if zoom_max(g, sleep):
            img = g.screenshot(); _shot(g, "baulur_e5_max_b.png", img)
            log(f"  baulur explore5: camps at 785,284 {camp_icons(img)}")
        zoom_in(g, sleep)
        goto_xy(g, sleep, 885, 384)
        smart.recover_screen(g)
        if zoom_max(g, sleep):
            img = g.screenshot(); _shot(g, "baulur_e5_max_c.png", img)
            log(f"  baulur explore5: camps at 885,384 {camp_icons(img)}")
        zoom_in(g, sleep)
    smart.recover_screen(g)
    return True
