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


def _type_number(n, sleep):
    from common import press_key
    for _ in range(9):
        press_key("backspace"); sleep(0.08)
    for ch in str(int(n)):
        press_key(ch); sleep(0.12)
    sleep(0.4)


def explore2(g, sleep, unit="infantry", tier=4, units=1000, train=True):
    """One troop type, photographed step by step: tier, the number field, typing, TRAIN, then the busy building."""
    import smart
    from common import press_key, close_gem_dialogs
    for attempt in range(2):
        if qm.press_row_action(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit) and \
                qm.window_open(g, ("training", "train")):
            break
        smart.recover_screen(g)
    else:
        log(f"  train explore2: {unit}: window did not open"); return True
    g.click_rel(*qm.rel(g, qm.TIER_DX[int(tier)], -94)); sleep(1.5)
    _shot(g, f"tr2_tier_{unit}.png")
    g.click_rel(*qm.rel(g, 197, 31)); sleep(1.5)
    _shot(g, f"tr2_field_{unit}.png")
    _type_number(units, sleep)
    _shot(g, f"tr2_typed_{unit}.png")
    press_key("enter"); sleep(1.5)
    _shot(g, f"tr2_enter_{unit}.png")
    if train:
        g.click_rel(*qm.rel(g, 175, 118)); sleep(3)
        _shot(g, f"tr2_after_{unit}.png")
        if close_gem_dialogs(g):
            log("  train explore2: gems asked - NO")
        if "training" in qm.window_title(g):
            qm.close_window(g, sleep)
        smart.recover_screen(g)
        if qm.tap_row(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit):
            sleep(3.0)
            img = g.screenshot(); _shot(g, f"tr2_busy_{unit}.png", img)
            btns = qm.menu_buttons(g, img); glow = qm.glowing_button(g, img)
            log(f"  train explore2: busy {unit}: glowing {glow}, buttons {[(round(x, 3), round(y, 3)) for x, y in (btns or [])]}")
            spot = glow or (btns[-1] if btns else None)
            if spot:
                g.click_rel(*spot); sleep(2.5)
                _shot(g, f"tr2_speed_{unit}.png")
                log(f"  train explore2: busy {unit}: title '{qm.window_title(g)[:50]}'")
                qm.close_window(g, sleep)
    else:
        qm.close_window(g, sleep)
    smart.recover_screen(g)
    return True


def explore3(g, sleep, unit="archer", busy="infantry"):
    """Photographs the upgrade mode of a tier-4 unit (nothing confirmed) and what USE on a speedup row opens."""
    import smart
    if qm.press_row_action(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit) and \
            qm.window_open(g, ("training", "train")):
        g.click_rel(*qm.rel(g, qm.TIER_DX[4], -94)); sleep(1.5)
        g.click_rel(*qm.rel(g, -213, -94)); sleep(2.0)
        _shot(g, f"tr3_up_{unit}.png")
        g.click_rel(*qm.rel(g, 197, 31)); sleep(1.5)
        _type_number(500, sleep)
        from common import press_key
        press_key("enter"); sleep(1.5)
        _shot(g, f"tr3_up500_{unit}.png")
        qm.close_window(g, sleep)
    smart.recover_screen(g)
    if qm.tap_row(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == busy):
        sleep(3.0)
        img = g.screenshot()
        spot = qm.glowing_button(g, img) or ((qm.menu_buttons(g, img) or [None])[-1])
        if spot:
            g.click_rel(*spot); sleep(2.5)
            if "speed" in qm.window_title(g):
                g.click_rel(*qm.rel(g, 162, 11)); sleep(2.0)       # USE of the second row (5-minute)
                _shot(g, f"tr3_use_{busy}.png")
                log(f"  train explore3: after USE title '{qm.window_title(g)[:50]}'")
    smart.recover_screen(g)
    return True
