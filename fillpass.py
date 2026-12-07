"""v612: Fill Pass - reinforce a pass, an alliance flag or a fortress with up to two armies (one per queue)."""
import os
import re

from common import log, BASE


def _shot(g, name, img=None):
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", name), g.screenshot() if img is None else img)
    except Exception:
        pass


KINDS = {"pass": ("pass",), "flag": ("flag",), "fortress": ("fortress", "fort")}


def _popup(g, img):
    """OCR of the middle of the screen -> (text, [(x, y)] of 'REINFORCE')."""
    import smart
    H, W = img.shape[:2]
    x0, y0 = int(0.15 * W), int(0.10 * H)
    boxes = smart._ocr_boxes(img[y0:int(0.90 * H), x0:int(0.85 * W)], "fill_popup.png", 2.0)
    txt = " ".join(b[4] for b in boxes)
    rf = [((x0 + (b[0] + b[2]) / 2.0) / W, (y0 + (b[1] + b[3]) / 2.0) / H) for b in boxes if "reinforc" in b[4].lower()]
    return txt, rf


def _one(g, sleep, i, q):
    import baulur
    import smart
    x, y = int(q.get("x") or 0), int(q.get("y") or 0)
    kind = str(q.get("join_type") or "flag").lower()
    if not x and not y:
        log(f"    fill_pass: queue {i}: no target location chosen (0/0) - not marching")
        return "nothing"
    if not smart.goto_map(g, sleep, "fill_pass"):
        return "fail"
    baulur.zoom_in(g, sleep)
    if not baulur.goto_xy(g, sleep, x, y):
        return "fail"
    smart.recover_screen(g)
    txt, rf = "", []
    for spot in ((0.5, 0.47), (0.5, 0.42), (0.5, 0.52), (0.46, 0.45), (0.54, 0.45)):
        g.click_rel(*spot); sleep(2.5)
        img = g.screenshot()
        txt, rf = _popup(g, img)
        if rf or any(k in txt.lower() for k in ("flag", "pass", "fort")):
            break
        smart.recover_screen(g)
    _shot(g, f"fill_popup_{i}.png")
    low = txt.lower()
    if not any(w in low for w in KINDS.get(kind, (kind,))):
        log(f"    fill_pass: queue {i}: at {x},{y} the structure is not a {kind} ('{txt[:60]}') - not marching")
        smart.recover_screen(g)
        return "wrong"
    if not rf:
        log(f"    fill_pass: queue {i}: no REINFORCE button at {x},{y} ('{txt[:60]}')")
        smart.recover_screen(g)
        return "fail"
    g.click_rel(*rf[0]); sleep(3)
    nt = g.find_image("btn_new_troop", 0.78)
    if not nt:
        _shot(g, f"fill_nonew_{i}.png")
        t2 = _popup(g, g.screenshot())[0]
        log(f"    fill_pass: queue {i}: no free march slot / New Troop missing ('{t2[:60]}')")
        smart.recover_screen(g)
        return "full"
    g.click_rel(*nt[0][:2]); sleep(3)
    ty = [str(t) for t in (q.get("types") or []) if str(t) in ("infantry", "cavalry", "archer", "siege")]
    n = max(0, int(q.get("units") or 0))
    try:
        smart._build_army(g, sleep, 0, str(q.get("commander1") or ""), str(q.get("commander2") or ""),
                          ty[0] if len(ty) == 1 else "", n if len(ty) == 1 else 0)
    except Exception as e:
        log(f"    (fill_pass: the army was not set: {e!r})")
    _shot(g, f"fill_army_{i}.png")
    m = g.find_image("btn_march", 0.78)
    if not m:
        log(f"    fill_pass: queue {i}: MARCH not found")
        smart.recover_screen(g)
        return "fail"
    g.click_rel(*m[0][:2]); sleep(3)
    if g.find_image("btn_march", 0.78):
        _shot(g, f"fill_stuck_{i}.png")
        log(f"    fill_pass: queue {i}: the army did not leave (the structure may be full)")
        smart.recover_screen(g)
        return "fail"
    log(f"  fill_pass: queue {i}: army sent to reinforce the {kind} at {x},{y}")
    smart.recover_screen(g)
    return "sent"


def run(g, sleep, queues=None, only_char="", **_ignored):
    import smart
    if only_char:
        try:
            import health_link
            who = health_link.char() or ""
        except Exception:
            who = ""
        if str(only_char).lower() not in str(who).lower():
            log(f"  - fill_pass: meant for {only_char}, the game is on {who or '?'} - nothing done")
            return True
    qs = [q for q in (queues or []) if isinstance(q, dict) and q.get("on")]
    if not qs:
        log("  - fill_pass: no troop queue is switched on")
        return True
    res = []
    for i, q in enumerate((queues or [])[:2], 1):
        if isinstance(q, dict) and q.get("on"):
            res.append(f"{i}:{_one(g, sleep, i, q)}")
    try:
        import baulur
        baulur.zoom_in(g, sleep)
    except Exception:
        pass
    smart.recover_screen(g)
    log("  fill_pass: " + ", ".join(res))
    return True
