"""v570: Train Troops - a task of its own (dashboard: City > Train Troops).

Every troop type has its own switch, batch size and (Advanced mode) tier. Missing resources can be filled from
bag items and running trainings finished with speedup ITEMS when the owner allows it. Never INSTANT, never gems.
"""
import os
import re
import time

from common import log, BASE
import queue_manager as qm

UNITS = ("infantry", "cavalry", "archer", "siege")


def _shot(g, name, img=None):
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", name), g.screenshot() if img is None else img)
    except Exception:
        pass


def explore(g, sleep, units=UNITS, press=True):
    """Photographs what the game shows for each troop row: the building's buttons, then the window its
    right-most / glowing button opens. Nothing is used or trained."""
    import smart
    for u in units:
        if not qm.tap_row(g, sleep, "train", match=lambda r, u=u: qm.unit_of(r["name"]) == u):
            log(f"  train explore: {u}: row not found")
            continue
        sleep(3.0)
        img = g.screenshot()
        _shot(g, f"tr_a_{u}.png", img)
        glow = qm.glowing_button(g, img)
        btns = qm.menu_buttons(g, img)
        log(f"  train explore: {u}: glowing {glow}, buttons {[(round(x, 3), round(y, 3)) for x, y in (btns or [])]}")
        spot = glow or (btns[-1] if btns else None)
        if press and spot:
            g.click_rel(*spot); sleep(2.5)
            img = g.screenshot()
            _shot(g, f"tr_b_{u}.png", img)
            log(f"  train explore: {u}: window title '{qm.window_title(g, img)[:50]}'")
            qm.close_window(g, sleep)
        smart.recover_screen(g)
    return True
