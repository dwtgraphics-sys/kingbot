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
