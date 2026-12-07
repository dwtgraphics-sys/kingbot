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


# ------------------------------------------------------------------ the task
COSTS = {"infantry": ("food", "wood", "gold"), "archer": ("wood", "stone", "gold"),
         "cavalry": ("food", "stone", "gold"), "siege": ("food", "wood", "stone", "gold")}
RES_TOP = {"food": 0.698, "wood": 0.772, "stone": 0.836, "gold": 0.903}     # the amounts in the top bar (y 0.022)
LAST_RUN = {}

# v688 (owner, 7 Dec): the training timers are read once and kept in the bot's memory (per character, on disk - a
# restart or a character switch keeps them). While every troop type is still training, the train task does nothing on
# the screen (no Queue Overview, no drags). The first look comes 10-15 min after the earliest batch ends.
MEMO_FILE = os.path.join(BASE, "train_timers.json")
NEXT_LOOK = [0.0]


def _memo_all():
    from common import load_json
    d = load_json(MEMO_FILE, {})
    return d if isinstance(d, dict) else {}


def _memo_me():
    import smart
    return str(smart._char_key() or "char")


def memo_due(units):
    """The time to look again when EVERY unit in `units` has a saved end still ahead; else None (look now)."""
    me = _memo_all().get(_memo_me()) or {}
    ends = [me.get(u) for u in units]
    if not units or any(not e for e in ends):
        return None
    due = min(ends)
    return due if due > time.time() else None


def memo_save(q, units):
    """Keep each busy troop type's end (+ 10-15 min); a troop type that is idle / done is forgotten."""
    import random
    from common import save_json
    d = _memo_all()
    me = d.setdefault(_memo_me(), {})
    for r in (q or {}).get("train") or []:
        u = r.get("unit")
        if u not in units:
            continue
        end = r.get("end") or (time.time() + r["left"] if r.get("left") else None)
        if r.get("state") == "busy" and end:
            if not me.get(u) or me[u] < end:                 # a new batch - its own extra 10-15 min, chosen once
                me[u] = int(end + 750)                       # v713: fixed 12.5 min after the end (was a random 10-15)
        else:
            me.pop(u, None)
    save_json(MEMO_FILE, d)


def memo_forget(unit=None):
    from common import save_json
    d = _memo_all()
    me = d.get(_memo_me()) or {}
    if unit:
        me.pop(unit, None)
    else:
        me.clear()
    save_json(MEMO_FILE, d)


def _open_window(g, sleep, unit):
    """Queue Overview row -> the building -> Train. True when the training window is open."""
    import smart
    for attempt in range(3):
        if qm.press_row_action(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit):
            if qm.window_open(g, ("training", "train")):
                return True
            sleep(1.5)
            if qm.window_open(g, ("training", "train")):
                return True
            log(f"    train: {unit}: the training window did not open (title '{qm.window_title(g)[:40]}')"
                + (" - trying again" if attempt < 2 else ""))
            if attempt == 0:
                smart.send_debug_frame("train_noopen", g.screenshot(), gap=600)   # v662: the screen for the reader
        smart.recover_screen(g)
    _shot(g, f"train_noopen_{unit}.png")
    return False


def _tier_state(g, img):
    """Which tiers are researched (coloured portrait) and which carry the green 'can be upgraded' arrow."""
    import cv2
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, W = img.shape[:2]
    k = W / 941.0
    opened, arrow = {}, {}
    for t in range(1, 6):
        x, y = qm.rel(g, qm.TIER_DX[t], -94, img)
        x, y = int(x * W), int(y * H)
        opened[t] = float(hsv[max(0, y - 12):y + 12, max(0, x - 12):x + 12, 1].mean()) > 40
        ax, ay = int(x - 17 * k), int(y - 22 * k)
        box = hsv[max(0, ay - 7):ay + 7, max(0, ax - 7):ax + 7]
        green = ((box[..., 0] > 38) & (box[..., 0] < 90) & (box[..., 1] > 110) & (box[..., 2] > 120)).mean() if box.size else 0
        arrow[t] = float(green) > 0.18
    return opened, arrow


def _set_amount(g, sleep, n):
    """The number next to the slider: tap it, type, Enter. Returns the number the window shows afterwards."""
    from common import press_key
    import smart
    g.click_rel(*qm.rel(g, 197, 31)); sleep(1.2)
    _type_number(n, sleep)
    press_key("enter"); sleep(1.3)
    img = g.screenshot()
    h, w = img.shape[:2]
    x0, y0 = qm.rel(g, 168, 20, img); x1, y1 = qm.rel(g, 226, 43, img)
    try:
        txt = " ".join(smart._ocr_lines(img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)], "train_amount.png", scale=3.0))
        got = int(re.sub(r"\D", "", txt) or 0)
    except Exception:
        got = 0
    return got


def _short(g, img, unit):
    """Resources whose cost is written in red in the open training window."""
    import cv2
    H, W = img.shape[:2]
    names = COSTS.get(unit, ())
    x0, y0 = qm.rel(g, -30, 50, img); x1, y1 = qm.rel(g, 232, 74, img)
    row = img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
    hsv = cv2.cvtColor(row, cv2.COLOR_BGR2HSV)
    red = ((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 150) & (hsv[..., 2] > 150)
    out = []
    n = len(names)
    for i, nm in enumerate(names):
        seg = red[:, int(i * red.shape[1] / n):int((i + 1) * red.shape[1] / n)]
        if seg.size and float(seg.mean()) > 0.012:
            out.append(nm)
    return out


def _blue_use(g, img, y):
    """SAFETY: the button of this row is the blue USE of an item that is OWNED. A row that is not owned shows a
    golden PURCHASE&USE button that costs gems - such a row is never pressed."""
    import cv2
    H, W = img.shape[:2]
    k = W / 941.0
    cx = int(qm.rel(g, 162, 0, img)[0] * W); cy = int(y * H)
    box = img[max(0, cy - int(9 * k)):cy + int(9 * k), max(0, cx - int(38 * k)):cx + int(38 * k)]
    if box.size == 0:
        return False
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    blue = ((hsv[..., 0] >= 88) & (hsv[..., 0] <= 112) & (hsv[..., 1] > 110)).mean()
    gold = ((hsv[..., 0] >= 8) & (hsv[..., 0] <= 34) & (hsv[..., 1] > 110)).mean()
    return bool(blue >= 0.55 and gold < 0.08)


def _owned_under(boxes, by1, bx1, k):
    """The 'Owned: N' line under an item name -> N (0 when the row has none: not owned)."""
    for cx1, cy1, cx2, cy2, c in boxes:
        if "owned" in c.lower() and 14 * k < (cy1 - by1) < 46 * k and abs(cx1 - bx1) < 40 * k:
            return int(re.sub(r"\D", "", c) or 0)
    return 0


def _speed_rows(g, img):
    """Rows of the SPEED UP window that are fully on screen: [{minutes, kind, y, owned, name}]."""
    import smart
    H, W = img.shape[:2]
    x0, y0 = qm.rel(g, -165, -92, img); x1, y1 = qm.rel(g, 100, 150, img)
    X0, Y0 = int(x0 * W), int(y0 * H)
    boxes = smart._ocr_boxes(img[Y0:int(y1 * H), X0:int(x1 * W)], "speed_rows.png", 2.0)
    k = W / 941.0
    rows = []
    for bx1, by1, bx2, by2, txt in boxes:
        t = txt.lower().replace("|", "l")
        m = re.match(r"^\W*([\dil]+)\s*-?\s*(minute|hour|day|min)s?\b(.*)", t)
        if not m or "speedup" not in t.replace(" ", ""):
            continue
        num = int(re.sub(r"[il]", "1", m.group(1)) or 0)
        minutes = num * {"minute": 1, "min": 1, "hour": 60, "day": 1440}[m.group(2)]
        rest = m.group(3)
        kind = "training" if "train" in rest else ("other" if re.search(r"build|research|heal", rest) else "universal")
        y = (Y0 + (by1 + by2) / 2.0) / H + 15 * k / H
        owned = _owned_under(boxes, by1, bx1, k)
        rows.append({"minutes": minutes, "kind": kind, "y": y, "owned": owned, "name": txt.strip()[:34]})
    lo = 0.5 - 70 * k / H
    hi = 0.5 + 118 * k / H
    # SAFETY: only rows that are owned AND carry the blue USE button (never the golden PURCHASE&USE, which costs gems)
    return [r for r in rows if lo <= r["y"] <= hi and r["minutes"] > 0 and r["owned"] > 0 and _blue_use(g, img, r["y"])]


def _speed_left(g, img):
    """Seconds left, from the timer on the bar at the top of the SPEED UP window (the bot's own digit reader)."""
    import bar_digits
    H, W = img.shape[:2]
    x0, y0 = qm.rel(g, -30, -118, img); x1, y1 = qm.rel(g, 60, -100, img)
    crop = img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
    best = None
    for days in (True, False):
        for th in (150, 170, 130):
            try:
                r = bar_digits.read_seconds(crop, th, days)
            except Exception:
                r = None
            if r and r[2] >= 0.70 and (best is None or r[2] > best[2]):
                best = r
        if best:
            break
    return int(best[0]) if best else None


def _bulk(g, img, y):
    """The 'xN' bubble left of a USE button that was just pressed -> N or 0."""
    import smart
    H, W = img.shape[:2]
    k = W / 941.0
    x0, _ = qm.rel(g, 28, 0, img); x1, _ = qm.rel(g, 108, 0, img)
    Y0, Y1 = int((y - 18 * k / H) * H), int((y + 18 * k / H) * H)
    try:
        txt = " ".join(smart._ocr_lines(img[Y0:Y1, int(x0 * W):int(x1 * W)], "speed_bulk.png", scale=3.0)).lower()
    except Exception:
        txt = ""
    m = re.search(r"[x×]\s*([\d,]+)", txt)
    return int(m.group(1).replace(",", "")) if m else 0


def speed_finish(g, sleep, unit, universal=False, max_steps=40, test_one_universal=False):
    """The SPEED UP window is open: finish the running queue with speedup ITEMS (never gems).
    Biggest item that still fits first; the game's own 'xN' button uses several of one item at once.
    Nothing is used while the time left cannot be read. Returns what was used: {minutes: count}."""
    import smart
    from common import close_gem_dialogs
    used, gone = {}, False
    def left_now(img):
        v = _speed_left(g, img)
        for _ in range(3):
            if v is not None:
                break
            sleep(1.2)                                       # a game banner sometimes covers the timer for a moment
            v = _speed_left(g, g.screenshot())
        return v
    for _ in range(3):                                       # the biggest items are at the bottom of the list
        smart._drag(g, *qm.rel(g, -40, 110), *qm.rel(g, -40, -60)); sleep(0.9)
    sleep(0.8)
    stuck = 0
    no_training = False
    for step in range(max_steps):
        if test_one_universal and used:
            break
        if close_gem_dialogs(g):
            log("    ! speedups: a 'spend gems' window appeared - answered NO and stopped")
            break
        img = g.screenshot()
        if "speed" not in qm.window_title(g, img):
            gone = True
            break
        left = left_now(img)
        if left is None:
            _shot(g, f"train_sp_{unit}_noleft.png", img)
            log(f"    speedups: {unit}: the time left could not be read - nothing more is used")
            break
        allrows = _speed_rows(g, img)
        kinds = ("universal",) if test_one_universal else (("training", "universal") if (universal and no_training) else ("training",))
        rows = [r for r in allrows if r["kind"] in kinds]
        _shot(g, f"train_sp_{unit}_{step}a.png", img)
        fit = [r for r in rows if r["minutes"] * 60 <= left]
        pick = max(fit, key=lambda r: r["minutes"]) if fit else None
        if test_one_universal and fit:
            pick = min(fit, key=lambda r: r["minutes"]) if any(r["minutes"] <= 5 for r in fit) else None
        if pick is None:
            before = [r["name"] for r in allrows]
            smart._drag(g, *qm.rel(g, -40, -30), *qm.rel(g, -40, 45), 1.1); sleep(1.2)   # one row up: smaller items
            after = [r["name"] for r in _speed_rows(g, g.screenshot())]
            if after != before:
                continue
            stuck += 1                                       # the top of the list: finish with the smallest item
            small = min(rows, key=lambda r: r["minutes"]) if rows else None
            if small is None or stuck > 2:
                if universal and not no_training and not test_one_universal:
                    no_training = True                       # the owner allowed universal speedups: second pass with them
                    stuck = 0
                    log(f"    speedups: {unit}: no training speedup can be used - universal speedups now")
                    for _ in range(3):
                        smart._drag(g, *qm.rel(g, -40, 110), *qm.rel(g, -40, -60)); sleep(0.9)
                    continue
                log(f"    speedups: {unit}: no usable speedup left in the bag ({left // 3600} h {left % 3600 // 60} min left)")
                break
            pick = small
        if not _blue_use(g, g.screenshot(), pick["y"]):       # SAFETY: checked again right before the press
            log(f"    speedups: {unit}: the button of '{pick['name']}' is not the blue USE - not pressed")
            break
        log(f"    speedups: {unit}: {left // 3600}:{left % 3600 // 60:02d}:{left % 60:02d} left - using '{pick['name']}'")
        g.click_rel(qm.rel(g, 162, 0)[0], pick["y"]); sleep(1.8)
        used[pick["minutes"]] = used.get(pick["minutes"], 0) + 1
        img2 = g.screenshot()
        _shot(g, f"train_sp_{unit}_{step}b.png", img2)
        if "speed" not in qm.window_title(g, img2):
            gone = True
            break
        n = _bulk(g, img2, pick["y"])
        left2 = _speed_left(g, img2)
        if n >= 1 and not test_one_universal and left2 is not None and n * pick["minutes"] * 60 <= left2 + 30:
            g.click_rel(qm.rel(g, 70, 0)[0], pick["y"]); sleep(2.0)
            used[pick["minutes"]] += n
            log(f"    speedups: {unit}: the game's x{n} button used")
    else:
        log(f"    speedups: {unit}: stopped after {max_steps} steps")
    if close_gem_dialogs(g):
        log("    ! speedups: a question window was open at the end - answered NO")
    if not gone and "speed" in qm.window_title(g):
        qm.close_window(g, sleep)
    total = sum(m * c for m, c in used.items())
    log(f"    speedups: {unit}: used " + (", ".join(f"{c} x {m} min" for m, c in sorted(used.items())) or "nothing")
        + f" ({total // 60} h {total % 60} min)")
    return {"used": used, "finished": gone, "minutes": total}


def _speed_unit(g, sleep, unit, universal, test_one_universal=False):
    """A busy troop building: its row -> the speedup button -> finish with items. Returns speed_finish's result."""
    import smart
    for attempt in range(2):
        if not qm.tap_row(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit):
            return None
        spot = None
        for _w in range(4):
            sleep(1.5)
            img = g.screenshot()
            spot = qm.glowing_button(g, img)
            if spot:
                break
        if not spot:
            hexb = g.find_image("btn_speedup_hex", 0.8, img=img)
            spot = hexb[0] if hexb else None
        if spot:
            g.click_rel(*spot); sleep(2.5)
            if "speed" in qm.window_title(g):
                res = speed_finish(g, sleep, unit, universal, test_one_universal=test_one_universal)
                smart.recover_screen(g)
                return res
        smart.recover_screen(g)
    log(f"    ! speedups: {unit}: the speed-up window did not open")
    return None


SPEED_USED = []


def _center_bubbles(img):
    """The finished-troops bubble over the building the camera has just centred on. Tier-5 troops wait in a white
    bubble with an ORANGE portrait that smart.troop_bubbles does not know - looked for near the centre only."""
    import cv2
    import smart
    H, W = img.shape[:2]
    out = [(x, y) for x, y in smart.troop_bubbles(img) if abs(x - 0.5) < 0.14 and abs(y - 0.43) < 0.17]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    whb = cv2.inRange(hsv, (0, 0, 205), (180, 45, 255))
    orange = cv2.inRange(hsv, (6, 120, 140), (20, 255, 255))
    n, _lab, st, _ce = cv2.connectedComponentsWithStats(whb, connectivity=8)
    for i in range(1, n):
        x, y, w, h, a = [int(v) for v in st[i]]
        if not (0.027 * W <= w <= 0.039 * W and 0.78 <= h / w <= 1.05):
            continue
        cx, cy = (x + w / 2) / W, (y + h / 2) / H
        if abs(cx - 0.5) >= 0.14 or abs(cy - 0.43) >= 0.17:
            continue
        wf = a / float(w * h)
        of = orange[y:y + h, x:x + w].sum() / 255.0 / (w * h)
        if 0.20 <= wf <= 0.46 and of >= 0.17:
            out.append((cx, cy - 0.012))
    return sorted(out, key=lambda p: abs(p[0] - 0.5) + abs(p[1] - 0.43))


def _collect_done(g, sleep, unit):
    """A 'Completed' troop row: its tap only moves the camera to the building - the troops wait in the bubble."""
    import smart
    got = False
    if qm.tap_row(g, sleep, "train", match=lambda r: qm.unit_of(r["name"]) == unit):
        sleep(3.0)
        spots = _center_bubbles(g.screenshot())
        if spots:
            g.click_rel(*spots[0]); sleep(2.5)
            got = True
            log(f"    train: {unit}: finished troops collected from the bubble over the building")
        else:
            _shot(g, f"train_nobubble_{unit}.png")
            # v687 (Crownss, 7 Dec 19:02/19:06): the bubble was not recognised, and the next tap on the building (meant
            # to select it) took the troops instead - the training window failed once every time. The building in the
            # centre is tapped here: it collects the troops (or just selects it; recover_screen closes its menu).
            g.click_rel(0.50, 0.46); sleep(2.0)
            got = True
            log(f"    train: {unit}: 'Completed' but no bubble recognised - the building tapped once to take the troops")
    smart.recover_screen(g)
    return got


DONE_NOW = {}


def _is_free(g, sleep, unit):
    """The Queue Overview says this troop row is idle / completed (read again, never guessed)."""
    import smart
    smart.recover_screen(g)
    q = qm.scan(g, sleep, force=True, sections=("train",))
    r = next((x for x in (q or {}).get("train") or [] if x.get("unit") == unit), None)
    if r and r["state"] == "done":
        DONE_NOW[unit] = True
    return bool(r and r["state"] in ("idle", "done"))


def _train_one(g, sleep, unit, mode, tier, units, upgrade, use_res_items):
    """One troop type, window to TRAIN. Returns 'ok' / 'upgrade' / 'no_res' / False and a text for the report."""
    import smart
    from common import close_gem_dialogs
    if not _open_window(g, sleep, unit):
        return False, "the training window did not open"
    img = g.screenshot()
    opened, arrow = _tier_state(g, img)
    top = next((t for t in range(5, 0, -1) if opened[t]), None)
    if top is None:
        qm.close_window(g, sleep)
        return False, "no researched tier seen"
    want = top if mode != "advanced" else max(1, min(5, int(tier or 1)))
    if not opened.get(want):
        low = next((t for t in range(want, 0, -1) if opened[t]), top)
        log(f"    train: {unit}: tier {want} is not researched - tier {low} instead")
        want = low
    did_up = False
    if upgrade:
        src = next((t for t in range(top - 1, 0, -1) if arrow[t]), None)
        if src is None:
            log(f"    train: {unit}: no lower-tier units to upgrade - training new ones")
        else:
            g.click_rel(*qm.rel(g, qm.TIER_DX[src], -94)); sleep(1.3)
            g.click_rel(*qm.rel(g, -213, -94)); sleep(1.8)
            _shot(g, f"train_upmode_{unit}.png")
            did_up = src
    if not did_up:
        g.click_rel(*qm.rel(g, qm.TIER_DX[want], -94)); sleep(1.3)
    got = _set_amount(g, sleep, units)
    img = g.screenshot()
    _shot(g, f"train_ready_{unit}.png", img)
    short = _short(g, img, unit)
    if short:
        log(f"    train: {unit}: not enough {', '.join(short)} for {got or units:,} units")
        if not use_res_items:
            qm.close_window(g, sleep)
            return "no_res", "not enough " + ", ".join(short)
        need = _need(g, img, unit, short)
        qm.close_window(g, sleep)
        smart.recover_screen(g)
        filled = fill_resources(g, sleep, need)
        if not filled:
            return "no_res", "not enough " + ", ".join(short) + " and no bag items used"
        return _train_one(g, sleep, unit, mode, tier, units, upgrade, False)
    g.click_rel(*qm.rel(g, 175, 118)); sleep(3)
    if close_gem_dialogs(g):
        log(f"    ! train: {unit}: the game asked for gems - answered NO")
        qm.close_window(g, sleep)
        return "no_res", "the game asked for gems (answered NO)"
    if any(w_ in qm.window_title(g) for w_ in ("training", "upgrade")):
        _shot(g, f"train_still_{unit}.png")
        qm.close_window(g, sleep)
        return "no_res", "the window stayed open after TRAIN"
    what = (f"upgrade of {got or units:,} tier-{did_up} units" if did_up else f"tier {want} x {got or units:,}")
    log(f"  train: {unit}: {what} started")
    return ("upgrade" if did_up else "ok"), what


def _amount(t):
    """'1.6M' / '400.0K' / '286,4M' / '1,000' -> a number, or None."""
    t = (t or "").strip().upper().replace("O", "0").replace("I", "1").replace("L", "1").replace(" ", "")
    m = re.search(r"(\d[\d,\.]*)([KMB]?)", t)
    if not m:
        return None
    num, suf = m.group(1), m.group(2)
    try:
        if suf:
            v = float(num.replace(",", "."))
            return int(v * {"K": 1e3, "M": 1e6, "B": 1e9}[suf])
        return int(re.sub(r"\D", "", num))
    except Exception:
        return None


def _need(g, img, unit, short):
    """How much of each short resource is missing: the cost in the window minus the amount in the top bar.
    When either cannot be read the whole cost is taken (a little too much from the bag, never too little)."""
    import smart
    H, W = img.shape[:2]
    names = COSTS.get(unit, ())
    x0, y0 = qm.rel(g, -30, 50, img); x1, y1 = qm.rel(g, 232, 74, img)
    costs = {}
    try:
        boxes = sorted(smart._ocr_boxes(img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)], "train_costs.png", 2.5),
                       key=lambda b: b[0])
        vals = [v for v in (_amount(b[4]) for b in boxes) if v]
        if len(vals) == len(names):
            costs = dict(zip(names, vals))
    except Exception:
        pass
    out = {}
    for nm in short:
        cost = costs.get(nm)
        have = None
        try:
            x = RES_TOP[nm]
            crop = img[0:int(0.045 * H), int((x - 0.022) * W):int((x + 0.030) * W)]
            have = _amount(" ".join(smart._ocr_lines(crop, "train_have.png", scale=3.0)))
        except Exception:
            pass
        if cost and have is not None and 0 < cost - have:
            out[nm] = cost - have
        elif cost:
            out[nm] = cost
        else:
            out[nm] = 0                                      # unknown: one small pack at a time (see fill_resources)
        log(f"    train: {nm}: cost {cost}, in the city {have} -> {out[nm]:,} from the bag")
    return out


def _res_rows(g, img, nm):
    """Rows of the Replenish Resources window that are fully on screen and OWNED: [{amount, y, name, owned}].
    Also returns whether a row that must be bought with gems is on screen (the owned packs end there)."""
    import smart
    H, W = img.shape[:2]
    x0, y0 = qm.rel(g, -165, -110, img); x1, y1 = qm.rel(g, 100, 150, img)
    X0, Y0 = int(x0 * W), int(y0 * H)
    k = W / 941.0
    rows, buy, seen = [], False, []
    boxes = smart._ocr_boxes(img[Y0:int(y1 * H), X0:int(x1 * W)], "res_rows.png", 2.0)
    for bx1, by1, bx2, by2, txt in boxes:
        t = txt.strip()
        seen.append(t[:24])
        m = re.match(r"^([\dOoIl][\dOoIl,\. ]*?)\s*(food|wood|stone|gold)\b", t, re.I)
        if not m or m.group(2).lower() != nm:
            continue
        amt = _amount(m.group(1).replace(" ", ""))
        y = (Y0 + (by1 + by2) / 2.0) / H + 15 * k / H
        if not amt or not ((0.5 - 100 * k / H) <= y <= (0.5 + 118 * k / H)):
            continue
        owned = _owned_under(boxes, by1, bx1, k)
        if owned > 0 and _blue_use(g, img, y):
            rows.append({"amount": amt, "y": y, "name": t[:28], "owned": owned})
        else:
            buy = True
    if not rows:
        log(f"      (bag list read: {seen[:10]})")
    return rows, buy


def _storehouse_notice(g, sleep):
    """After USE the game may ask: 'Your total resources will exceed your Storehouse's protection capacity ...
    Proceed?' - no gems are involved; the owner allowed bag resources, so YES. Any other question is left alone.
    Returns True (answered YES), False (no question), None (another question is open)."""
    import smart
    img = g.screenshot()
    H, W = img.shape[:2]
    x0, y0 = qm.rel(g, -200, -135, img); x1, y1 = qm.rel(g, 200, 20, img)
    try:
        txt = " ".join(smart._ocr_lines(img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)], "train_notice.png", scale=2.0)).lower()
    except Exception:
        txt = ""
    if "notice" not in txt and "proceed" not in txt:
        return False
    if ("storehouse" in txt or "plunder" in txt or "protection" in txt) and "gem" not in txt:
        # the bot's click guard answers NO to every question window; this one sentence is answered YES on purpose
        g._click_absolute(*qm.rel(g, -89, 76)); sleep(1.8)
        return True
    return None


def bag_covers(g, sleep, need):
    """v616 (City Tasks, owner: 'only when they cover all of it'): open each short resource's Replenish list, add
    up the OWNED packs (amount x owned, scrolling down to the gem rows) and close it again. True only when every
    short resource is covered. Nothing is used here."""
    import smart
    for nm, want in (need or {}).items():
        x = RES_TOP.get(nm)
        if not x or not want:
            continue
        g.click_rel(x, 0.022); sleep(2.5)
        img = g.screenshot()
        if "replenish" not in qm.window_title(g, img):
            log(f"    bag check: {nm}: the Replenish Resources window did not open")
            smart.recover_screen(g)
            return False
        seen, total = set(), 0
        for _ in range(8):
            rows, buy = _res_rows(g, img, nm)
            for r in rows:
                if r["name"] not in seen:
                    seen.add(r["name"]); total += r["amount"] * max(1, int(r.get("owned") or 1))
            if buy or total >= want:
                break
            smart._drag(g, *qm.rel(g, -40, 45), *qm.rel(g, -40, -30), 1.1); sleep(1.2)
            img2 = g.screenshot()
            if [r["name"] for r in _res_rows(g, img2, nm)[0]] == [r["name"] for r in rows]:
                break
            img = img2
        qm.close_window(g, sleep)
        smart.recover_screen(g)
        log(f"    bag check: {nm}: owned packs {total:,} for {int(want):,} missing")
        if total < want:
            return False
    return True


def fill_resources(g, sleep, need, max_items=40):
    """Bag items for the resources that are short. The amount in the top bar opens the game's own
    'Replenish Resources' list. Only packs the account OWNS are used (blue USE button); the rows further down
    are sold for gems and are never touched. need: {resource: amount}."""
    import smart
    from common import close_gem_dialogs
    total = 0
    for nm, want in need.items():
        x = RES_TOP.get(nm)
        if not x:
            continue
        g.click_rel(x, 0.022); sleep(2.5)
        img = g.screenshot()
        if "replenish" not in qm.window_title(g, img):
            _shot(g, f"train_res_{nm}.png", img)
            log(f"    ! train: bag items for {nm}: the Replenish Resources window did not open (picture kept)")
            smart.recover_screen(g)
            continue
        left = int(want) if want else 0
        one_small = not want
        used = {}
        _shot(g, f"train_res_{nm}.png", img)
        rows, buy = _res_rows(g, img, nm)
        for _ in range(8):                                   # down one row at a time while bigger OWNED packs follow
            if buy or one_small or not rows or max(r["amount"] for r in rows) >= left:
                break
            smart._drag(g, *qm.rel(g, -40, 45), *qm.rel(g, -40, -30), 1.1); sleep(1.2)
            rows2, buy = _res_rows(g, g.screenshot(), nm)
            if [r["name"] for r in rows2] == [r["name"] for r in rows]:
                break
            rows = rows2
        stuck = 0
        for step in range(max_items + 12):
            if sum(used.values()) >= max_items or (left <= 0 and not one_small) or (one_small and used):
                break
            if close_gem_dialogs(g):
                log("    ! train: bag items: a 'spend gems' window appeared - answered NO and stopped")
                break
            img = g.screenshot()
            if "replenish" not in qm.window_title(g, img):
                break
            rows, _buy = _res_rows(g, img, nm)
            fit = [r for r in rows if r["amount"] <= left]
            pick = max(fit, key=lambda r: r["amount"]) if fit else None
            if pick is None:
                before = [r["name"] for r in rows]
                smart._drag(g, *qm.rel(g, -40, -30), *qm.rel(g, -40, 45), 1.1); sleep(1.2)
                rows2, _buy = _res_rows(g, g.screenshot(), nm)
                if [r["name"] for r in rows2] != before:
                    continue
                stuck += 1
                if not rows2 or stuck > 2:
                    log(f"    train: bag items for {nm}: nothing more to use ({max(left, 0):,} still missing)")
                    break
                pick = min(rows2, key=lambda r: r["amount"])   # the top of the list: the smallest pack covers the rest
                img = g.screenshot()
            if not _blue_use(g, img, pick["y"]):              # checked again right before the press
                continue
            g.click_rel(qm.rel(g, 162, 0)[0], pick["y"]); sleep(1.5)
            ans = _storehouse_notice(g, sleep)
            if ans is None:
                _shot(g, f"train_res_{nm}_question.png")
                log(f"    ! train: bag items for {nm}: an unknown question appeared - answered NO, nothing more is used")
                close_gem_dialogs(g)
                break
            if ans and not used:
                log(f"    train: bag items for {nm}: the game warned that the storehouse protection is exceeded - answered YES")
            used[pick["amount"]] = used.get(pick["amount"], 0) + 1
            left -= pick["amount"]
        got = sum(a * c for a, c in used.items())
        total += got
        log(f"    train: bag items for {nm}: used " + (", ".join(f"{c} x {a:,}" for a, c in sorted(used.items())) or "nothing")
            + f" ({got:,} {nm})")
        if close_gem_dialogs(g):
            log("    ! train: bag items: a question window was open at the end - answered NO")
        if "replenish" in qm.window_title(g):
            qm.close_window(g, sleep)
        smart.recover_screen(g)
    return total


def run(g, sleep, mode="default",
        inf_on=True, inf_units=1000, inf_upgrade=False, inf_tier=1,
        cav_on=True, cav_units=1000, cav_upgrade=False, cav_tier=1,
        arch_on=True, arch_units=1000, arch_upgrade=False, arch_tier=1,
        siege_on=True, siege_units=1000, siege_upgrade=False, siege_tier=1,
        use_res_items=False, use_speedups=False, universal_speedups=False, only=None, test=None, **_ignored):
    """Train Troops. Per troop type: on/off, batch size, 'upgrade low tier first', tier (Advanced mode)."""
    import smart
    def num(v, d):
        try:
            return max(1, int(str(v).replace(",", "").strip()))
        except Exception:
            return d
    cfg = {"infantry": (inf_on, num(inf_units, 1000), inf_upgrade, inf_tier),
           "cavalry": (cav_on, num(cav_units, 1000), cav_upgrade, cav_tier),
           "archer": (arch_on, num(arch_units, 1000), arch_upgrade, arch_tier),
           "siege": (siege_on, num(siege_units, 1000), siege_upgrade, siege_tier)}
    if only:
        cfg = {u: v for u, v in cfg.items() if u in (only if isinstance(only, (list, tuple)) else [only])}
    try:
        units = [u for u, v in cfg.items() if v[0] and smart.has_building(smart.UNIT_NEEDS.get(u))]
    except Exception:
        units = [u for u, v in cfg.items() if v[0]]
    NEXT_LOOK[0] = 0.0
    if not test and not use_speedups and not _ignored.get("force"):
        due = memo_due(units)
        if due:                                              # v688: every troop type trains - nothing on the screen
            NEXT_LOOK[0] = due
            log(f"  - train: all {len(units)} troop type(s) still training (saved timers) - next look at "
                f"{time.strftime('%H:%M', time.localtime(due))}")
            return True
    if not smart._go_city(g, sleep):
        log("  ! train: not in the city view")
        return True
    report = {}
    if test == "peek_res":                                   # photographs the game's list of bag items for food
        g.click_rel(RES_TOP["food"], 0.022); sleep(2.5)
        _shot(g, "train_res_peek.png")
        log(f"  train test: resource window title '{qm.window_title(g)[:50]}'")
        smart.recover_screen(g)
        return True
    if test == "fill":                                       # one 1,000-food pack from the bag (the mechanism)
        log(f"  train test: bag items: {fill_resources(g, sleep, {'food': 1000}):,} food added")
        return True
    if test == "universal":                                  # one small universal speedup on the first busy troop type
        q = qm.scan(g, sleep, force=True, sections=("train",))
        busy = next((r["unit"] for r in (q or {}).get("train") or [] if r.get("unit") in cfg and r["state"] == "busy"), None)
        if busy:
            sp = _speed_unit(g, sleep, busy, True, test_one_universal=True)
            log(f"  train test: universal speedup on {busy}: {sp and sp['used']}")
        else:
            log("  train test: no busy troop type to try a universal speedup on")
        smart.recover_screen(g)
        return True
    if time.time() < qm.TRAIN_NORES["until"] and not use_res_items:
        log("  - train: skipped - not enough resources last time, next try after "
            + time.strftime("%H:%M", time.localtime(qm.TRAIN_NORES["until"])))
        return True
    try:
        if qm.panel_visible(g.screenshot()):
            qm.close_panel(g, sleep)
        qm.collect_trained(g, sleep)
    except Exception as e:
        log(f"    (collect trained troops failed: {e!r})")
    q = qm.scan(g, sleep, force=True, sections=("train",))
    if not q or not q.get("train"):
        log("  - train: the Unit Training rows were not read - next round")
        return "retry"
    state = {r["unit"]: r for r in q["train"] if r.get("unit")}
    try:
        memo_save(q, units)                                  # v688: the busy ones are remembered from this read
    except Exception as e:
        log(f"    (train timers not saved: {e!r})")
    started = False
    for unit, (on, n_units, upgrade, tier) in cfg.items():
        if not on:
            report[unit] = "off"
            continue
        r = state.get(unit)
        if not r:
            report[unit] = "row not read"
            continue
        if not smart.has_building(smart.UNIT_NEEDS.get(unit)):
            report[unit] = "building not built"
            continue
        notes = []
        if r["state"] == "busy":
            if not use_speedups:
                report[unit] = "still training"
                continue
            sp = _speed_unit(g, sleep, unit, universal_speedups)
            SPEED_USED.append((unit, dict(sp["used"]) if sp else {}))
            if not sp or not _is_free(g, sleep, unit):
                report[unit] = "still training (speedups: " + (f"{sp['minutes']} min used" if sp else "window not opened") + ")"
                continue
            notes.append(f"finished the running batch with {sum(sp['used'].values())} speedup(s)")
            sleep(2.0)
        got = qm.collect_trained(g, sleep)
        if (r["state"] == "done" or DONE_NOW.pop(unit, False)) and not got:
            # v684: a bubble was just tapped above - the troops are in. The row tap that looked for the bubble again
            # only moved the camera ("bubble was not seen", 4 times on 7 Dec) - skipped then.
            _collect_done(g, sleep, unit)
        res, text = _train_one(g, sleep, unit, mode, tier, n_units, upgrade, use_res_items)
        smart.recover_screen(g)
        if res == "no_res":
            qm.TRAIN_NORES["at"] = time.time()
            qm.TRAIN_NORES["until"] = time.time() + qm.TRAIN_NORES_WAIT
            report[unit] = "; ".join(notes + [text])
            log("  train: not enough resources - the other troops are skipped, tried again in "
                f"{qm.TRAIN_NORES_WAIT // 60} min")
            break
        if not res:
            report[unit] = "; ".join(notes + ["not started: " + text])
            continue
        qm.TRAIN_NORES["until"] = 0
        started = True
        notes.append(text)
        if use_speedups:
            sp = _speed_unit(g, sleep, unit, universal_speedups)
            if sp:
                SPEED_USED.append((unit, dict(sp["used"])))
                free = _is_free(g, sleep, unit)
                notes.append(f"{sum(sp['used'].values())} speedup(s), " + ("finished" if free else "not finished"))
                if free:
                    qm.collect_trained(g, sleep)
                    if DONE_NOW.pop(unit, False):
                        _collect_done(g, sleep, unit)
        report[unit] = "; ".join(notes)
    try:
        qm.reset_timers()
    except Exception:
        pass
    if started:                                              # v688: one read of the new batches' times, kept until
        try:                                                 # they end (instead of a read every round)
            smart.recover_screen(g)
            q2 = qm.scan(g, sleep, force=True, sections=("train",))
            memo_save(q2, units)
            qm.close_panel(g, sleep)
            due = memo_due(units)
            if due:
                NEXT_LOOK[0] = due
                log(f"  train: timers saved - next look at {time.strftime('%H:%M', time.localtime(due))} (+10-15 min)")
        except Exception as e:
            log(f"    (train timers not read: {e!r})")
    LAST_RUN.clear(); LAST_RUN.update(report)
    log("  train: " + " | ".join(f"{u}: {t}" for u, t in report.items()))
    if SPEED_USED:
        tot = {}
        for _u, d in SPEED_USED:
            for m, c in d.items():
                tot[m] = tot.get(m, 0) + c
        log("  train: speedups used this run: " + (", ".join(f"{c} x {m} min" for m, c in sorted(tot.items())) or "none"))
        del SPEED_USED[:]
    return True
