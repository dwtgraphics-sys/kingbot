"""Deployed marches from the in-game "Troops" list.

The blue expand button left of the march counter (1/5 ... X/5, top-right of the game screen) opens the
"Troops" popup. Every row there has: the two commanders, Units, the target coordinates and label, a status line
with its countdown timer (HH:MM:SS) and, when the army can come back, the yellow recall button.

read_troops(g, sleep) -> list of marches, or None when the popup could not be opened (the caller then uses the
older per-card reader). Nothing here presses recall, speed-ups or anything that costs gems: it only opens the
list, reads it, scrolls it and closes it again.
"""
import base64
import datetime
import re
import time as _time

from common import log

COUNTER = [None, None]          # last X/Y read next to the expand button
NO_BUTTON = [False]             # v687: the last look found neither the counter nor the blue expand button
TIMER = re.compile(r"(?:(\d+)\s*d\s*)?(\d{1,2}):(\d{2}):(\d{2})")
XY = re.compile(r"X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})", re.I)
NUM = re.compile(r"\d{1,3}(?:[,.]\d{3})+|\d+")
STATUS = (  # (regex, status key used by the dashboard, mission)
    (r"gather", "gather", "gather"),
    (r"camp|await", "standby", "standby"),
    (r"garrison", "garrison", "garrison"),
    (r"prepar", "preparing", "rally"),
    (r"rally", "rally", "rally"),
    (r"return", "return", ""),
    (r"attack|battle|fight", "attack", "barbarians"),
    (r"occup|station", "standby", "standby"),
    (r"march|moving|heading", "march", ""),
)


def _secs(m):
    d, hh, mm, ss = m.groups()
    return int(d or 0) * 86400 + int(hh) * 3600 + int(mm) * 60 + int(ss)


def _expand_button(g, img):
    """(rx, ry) of the blue expand button next to the march counter, or None."""
    import cv2
    import numpy as np
    import smart
    h, w = img.shape[:2]
    y0, y1, x0 = int(0.03 * h), int(0.45 * h), int(0.78 * w)
    boxes = smart._ocr_boxes(img[y0:y1, x0:], "troops_counter.png", scale=2.0)
    cnt = next((b for b in boxes if re.fullmatch(r"\s*\d\s*/\s*\d\s*", b[4])), None) or \
        next((b for b in boxes if len(b[4]) <= 9 and re.search(r"\b\d\s*/\s*[1-6]\b", b[4])), None)   # v308: '5/5 ...'
    if cnt is None:                                           # v308: the bright counter reads better inverted
        import cv2 as _cv
        inv = 255 - img[y0:y1, x0:]
        boxes = smart._ocr_boxes(inv, "troops_counter_inv.png", scale=2.5)
        cnt = next((b for b in boxes if len(b[4]) <= 9 and re.search(r"\d\s*/\s*[1-6]", b[4])), None)
    if cnt is None:                                           # v401: the counter text is often unreadable (ArchLord:
        hsv = cv2.cvtColor(img[int(.08 * h):int(.36 * h), int(.90 * w):int(.975 * w)], cv2.COLOR_BGR2HSV)   # every read fell
        # back to the old card reader) - the blue square itself.  v433: on the map the water has almost the same
        # blue and swallowed the button, so the strict (brighter, more saturated) range is tried first
        for lo in ((95, 170, 200), (92, 110, 150)):
            m = cv2.inRange(hsv, lo, (118, 255, 255))
            n, _, stats, cents = cv2.connectedComponentsWithStats(m)
            for i in range(1, n):
                x, y, bw, bh, a = stats[i]
                if 0.012 * w <= bw <= 0.03 * w and 0.7 <= bh / bw <= 1.4 and a > 0.5 * bw * bh:
                    log("    troops: counter text not read - expand button found by its colour")
                    return (int(.90 * w) + cents[i][0]) / w, (int(.08 * h) + cents[i][1]) / h
        log("    troops: march counter (X/5) not found")
        NO_BUTTON[0] = True
        try:                                                  # v686: the picture for the reader (every 3 h at most) -
            smart.send_debug_frame("troops_nocounter", img)   # no army out, or a counter this reader does not know
        except Exception:
            pass
        return None
    mm = re.search(r"(\d)\s*/\s*(\d)", cnt[4])
    COUNTER[0], COUNTER[1] = int(mm.group(1)), int(mm.group(2))
    cx1, cy1, cx2, cy2 = cnt[0] + x0, cnt[1] + y0, cnt[2] + x0, cnt[3] + y0
    band_h = max(cy2 - cy1, int(0.03 * h))
    by0, by1 = max(0, int(cy1 - band_h)), min(h, int(cy2 + band_h))
    bx0 = max(0, int(cx1 - 0.09 * w))
    crop = img[by0:by1, bx0:int(cx1)]
    if crop.size:
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, (92, 110, 150), (118, 255, 255))           # the bright blue square
        n, _, stats, cents = cv2.connectedComponentsWithStats(m)
        best = max(range(1, n), key=lambda i: stats[i][4], default=None)
        if best is not None and stats[best][4] > 0.00008 * w * h:
            x, y = cents[best]
            return (bx0 + x) / w, (by0 + y) / h
    # no blue blob seen: the button sits just left of the counter
    return (cx1 - 0.022 * w) / w, ((cy1 + cy2) / 2) / h


def _is_open(g, sleep):
    import smart
    for _ in range(3):
        img = g.screenshot()
        h, w = img.shape[:2]
        top = img[int(0.02 * h):int(0.30 * h), int(0.20 * w):int(0.80 * w)]
        boxes = smart._ocr_boxes(top, "troops_title.png", scale=1.6)
        t = next((b for b in boxes if re.search(r"\btroops?\b", b[4], re.I)), None)
        if t:
            return img, t[3] + int(0.02 * h)
        sleep(1)
    return None, None


LAST_BTN = []


def _recall_ys(img, y0, y1):
    """v433: centre y of every yellow recall button (right end of each row of the Troops list)."""
    try:
        import cv2
        h, w = img.shape[:2]
        xa, xb = int(0.70 * w), int(0.80 * w)
        hsv = cv2.cvtColor(img[int(y0):int(y1), xa:xb], cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, (12, 110, 170), (36, 255, 255))
        n, _, st, ce = cv2.connectedComponentsWithStats(m)
        ys = sorted(int(y0) + float(ce[i][1]) for i in range(1, n)
                    if st[i][4] >= 0.00006 * w * h and st[i][2] <= 0.05 * w and st[i][3] <= 0.09 * h)
        out = []
        for y in ys:
            if not out or y - out[-1] > 0.08 * h:
                out.append(y)
        return [y for y in out if y - 0.05 * h >= y0 and y + 0.05 * h <= y1]     # whole rows only
    except Exception:
        return []


def _fuzzy_names(rb, have, roster):
    """v447: commander names the exact match missed ("Seondek", "Cle0patra VII"): every run of 1-3 words of a box
    is compared with the roster; a close match (difflib >= 0.84, length within 2) counts.  Returns [(name, pos)]."""
    import difflib
    keys = {}
    for cn in roster:
        k = __import__("roster").fold(cn)
        if len(k) > 4:
            keys.setdefault(k, cn)
    import roster
    got, hk = [], {roster.fold(n) for n in have}
    for b in sorted(rb, key=lambda b: b[0]):
        t = b[4]
        if XY.search(t.replace(" ", "")) or re.search(r"units?|\d{2}:\d{2}", t, re.I):
            continue
        words = [w for w in re.split(r"[\s/|,]+", t) if w]
        for i in range(len(words)):
            for j in range(i + 1, min(len(words), i + 3) + 1):
                q = roster.fold("".join(words[i:j]).lower().replace("0", "o").replace("1", "l"))
                if len(q) < 5:
                    continue
                best, br = None, 0.0
                for k, cn in keys.items():
                    if abs(len(k) - len(q)) > 2 or k in hk:
                        continue
                    r = difflib.SequenceMatcher(None, q, k).ratio()
                    if r > br:
                        best, br = cn, r
                if best and br >= 0.84 and best not in have and all(best != g[0] for g in got):
                    got.append((best, (b[0], i)))
                    hk.add(roster.fold(best))
    return got


def _xy_ocr(img, ba):
    """v566: 4 Dec, vps-04-c001: 'X:601 Y:589' sits in small white letters on the army's light green tile; the
    digit reader and the row OCR both missed it, so every army showed no place. The strip is contrast-stretched
    (whitest channel), made dark-on-white and read by the OCR alone. (x, y) or None."""
    try:
        import cv2
        import numpy as np
        import smart
        h, w = img.shape[:2]
        crop = img[int(ba + 0.030 * h):int(ba + 0.058 * h), int(0.255 * w):int(0.335 * w)]
        if crop.size == 0:
            return None
        mn = crop.min(axis=2).astype(np.float32)
        lo, hi = np.percentile(mn, 70), np.percentile(mn, 99.5)    # the tile behind the text is light: drop 70 %
        if hi - lo < 25:
            return None
        g = np.clip((mn - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
        g = 255 - cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        g = cv2.copyMakeBorder(g, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        t = "".join(b[4] for b in smart._ocr_boxes(cv2.merge([g, g, g]), "troops_xy.png", scale=2.0))
        t = t.replace(" ", "").translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1"}))
        nums = re.findall(r"\d{1,4}", t)
        if len(nums) == 2 and all(0 <= int(n) <= 1300 for n in nums):
            return int(nums[0]), int(nums[1])
    except Exception:
        pass
    return None


def _rows(img, top_y):
    """Parse the visible rows of the popup."""
    import cv2
    import numpy as np
    import smart
    h, w = img.shape[:2]
    X0, X1, Y0, Y1 = int(0.08 * w), int(0.92 * w), int(top_y), int(0.96 * h)
    reg = img[Y0:Y1, X0:X1]
    boxes = [(b[0] + X0, b[1] + Y0, b[2] + X0, b[3] + Y0, b[4]) for b in smart._ocr_boxes(reg, "troops_rows.png", scale=2.0)]
    if not boxes:
        return []
    cy = lambda b: (b[1] + b[3]) / 2
    anchors = sorted({round(cy(b)) for b in boxes if XY.search(b[4].replace(" ", ""))})
    if not anchors:
        anchors = sorted({round(cy(b)) for b in boxes if re.search(r"units?", b[4], re.I)})
    if not anchors:
        return []
    merged = []
    for a in anchors:                          # one anchor per row
        if not merged or a - merged[-1] > 0.04 * h:
            merged.append(a)
    # v433: the OCR often reads the coordinates of one row only (4 armies out, 1 listed).  Every row has the yellow
    # recall button at its right end - when more buttons than read coordinates are seen, the buttons set the rows.
    btn_rows = _recall_ys(img, Y0, Y1)
    LAST_BTN[:] = btn_rows
    by_btn = len(btn_rows) > len(merged)
    if by_btn:
        merged = btn_rows
    rows = []
    for i, a in enumerate(merged):
        if by_btn:                               # v447: a row's band stops half-way to its neighbours' buttons -
            lo, hi = a - 0.068 * h, a + 0.070 * h    # the next army's names were read into this one
            if i:
                lo = max(lo, (merged[i - 1] + a) / 2)
            if i + 1 < len(merged):
                hi = min(hi, (a + merged[i + 1]) / 2)
        else:
            lo = (merged[i - 1] + a) / 2 if i else a - 0.09 * h
            hi = (a + merged[i + 1]) / 2 if i + 1 < len(merged) else a + 0.09 * h
        rb = sorted([b for b in boxes if lo <= cy(b) < hi], key=lambda b: (round(cy(b) / (0.012 * h)), b[0]))
        if rb:
            rows.append((lo, hi, rb))
    out = []
    for lo, hi, rb in rows:
        txt = " | ".join(b[4] for b in rb)
        flat = txt.replace(" ", "")
        a = {"raw": txt[:200]}
        m = XY.search(flat)
        if m:
            a["x"], a["y"] = int(m.group(1)), int(m.group(2))
            a["coords"] = {"x": a["x"], "y": a["y"]}
        if True:                                     # v435: the bot's own reader for the coordinates; v438: it goes
            # first - the OCR dropped a digit (59 read as 5) and the same army was listed twice
            try:
                import bar_digits
                ba = (lo + hi) / 2 - 0.001 * h if by_btn else next((y for y in btn_rows if lo <= y < hi), None)
                if ba is not None:
                    xy = bar_digits.read_xy_any(img[int(ba + 0.026 * h):int(ba + 0.060 * h), int(0.25 * w):int(0.34 * w)])
                    if not xy and "coords" not in a:
                        xy = _xy_ocr(img, ba)
                    if xy:
                        a["x"], a["y"] = xy
                        a["coords"] = {"x": xy[0], "y": xy[1]}
            except Exception:
                pass
        m = TIMER.search(txt)
        if m:
            a["timer_raw"] = m.group(0).strip()
            a["timer_seconds"] = _secs(m)
        try:                                         # v430: the bot's own digit reader on the row's bar ("Gathering
            import bar_digits, os                    # 00:45:11") - the OCR text often has no usable timer
            sb = next((b for b in rb if re.search(r"gather|return|march|prepar|rally|moving|battl|occup", b[4], re.I)), None)
            ub = next((b for b in rb if re.search(r"units?", b[4], re.I)), None)
            if sb is None and ub is not None:        # the status word was not read: the bar sits just under "Units"
                sb = (ub[0], ub[1] + 0.031 * h, ub[2], ub[3] + 0.031 * h, "")
            if sb is None and by_btn:                # nothing read in this row: the bar sits just under the button's centre
                _a = (lo + hi) / 2 - 0.001 * h
                sb = (0, _a + 0.016 * h, 0, _a + 0.016 * h, "")
            if sb is not None:
                by = int((sb[1] + sb[3]) / 2)
                bar = img[max(0, by - 8):by + 8, int(0.41 * w):int(0.665 * w)]
                try:
                    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", "bars_march")
                    os.makedirs(d, exist_ok=True)
                    if len(os.listdir(d)) < 200:
                        cv2.imwrite(os.path.join(d, f"m_{int(_time.time())}_{by}.png"), bar)
                except Exception:
                    pass
                rd = bar_digits.read_seconds(bar, 170, False)
                if not (rd and rd[2] >= 0.62):       # v436: "Marching to Gather 00:00:53" is dim grey text without a bar
                    alt = [r for r in (bar_digits.read_seconds(bar, t, False) for t in (140, 100)) if r and r[2] >= 0.70]
                    rd = max(alt, key=lambda r: r[2]) if alt else None
                if rd and rd[2] >= 0.62:
                    a["timer_raw"], a["timer_seconds"] = rd[1], int(rd[0])
                    try:                             # a green filled part = the gathering bar
                        hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
                        if cv2.inRange(hsv, (40, 120, 110), (80, 255, 255)).mean() / 255 > 0.04 and not re.search(STATUS[0][0], txt.lower()):
                            a["_bar_gather"] = True
                    except Exception:
                        pass
        except Exception:
            pass
        units = None
        for j, b in enumerate(rb):
            if re.search(r"units?", b[4], re.I):
                cand = NUM.findall(re.sub(r"units?", "", b[4], flags=re.I))
                if not cand:
                    near = sorted((x for x in rb if x is not b and abs(cy(x) - cy(b)) < 0.02 * h), key=lambda x: abs(x[0] - b[2]))
                    cand = [n for x in near for n in NUM.findall(x[4])]
                if cand:
                    units = int(re.sub(r"\D", "", cand[0]))
                    break
        if units is None:
            nums = [int(re.sub(r"\D", "", n)) for b in rb for n in re.findall(r"\d{1,3}(?:,\d{3})+", b[4])]
            units = max(nums) if nums else None
        if units is not None:
            a["units"] = a["troops"] = units
        low = flat.lower()
        names, _pos = [], {}
        import roster
        for b in sorted(rb, key=lambda b: b[0]):     # v436: both names stand on one line - the left one is the primary
            bl = roster.fold(b[4])                   # v543: "Æthelflæd" is read with its ligatures - folded to
            for cn in smart.COMMANDER_NAMES:          # "aethelflaed" like the roster name (4 Dec: only Sun Tzu was kept)
                k = roster.fold(cn)
                if len(k) > 3 and k in bl and cn not in names and not any(cn != o and k in roster.fold(o) for o in names):
                    names.append(cn)
                    _pos[cn] = (b[0], bl.find(k))
        if len(names) < 2:                           # v447: a name with one or two letters read wrong is matched loosely
            for n2, p2 in _fuzzy_names(rb, names, smart.COMMANDER_NAMES):
                names.append(n2)
                _pos[n2] = p2
                if len(names) >= 2:
                    break
        names.sort(key=lambda n: _pos[n])
        names = [n for n in names if not any(n != o and n.lower() in o.lower() for o in names)]
        if names:
            a["commanders"] = names[:2]
            a["primary_commander"] = names[0]
            a["secondary_commander"] = names[1] if len(names) > 1 else ""
        st = next((s for s in STATUS if re.search(s[0], low)), None)
        a["status"] = st[1] if st else ("gather" if a.pop("_bar_gather", False) else "march")
        a.pop("_bar_gather", None)
        if st and st[2]:
            a["mission"] = st[2]
        stl = next((b[4] for b in rb if re.search(r"gather|camp|await|garrison|prepar|rally|return|attack|occup|march|moving", b[4], re.I)), "")
        a["status_text"] = stl.strip()
        lab = next((b[4] for b in rb if re.search(r"(lv\.?|lvl|level)\s*\d|fort|fortress|flag|deposit|farm|lumber|quarry|mine|gem|barbarian|keep", b[4], re.I)
                    and not XY.search(b[4].replace(" ", ""))), "")
        if lab:
            a["target_label"] = a["target"] = lab.strip()
        kind = next((k for k, rx in (("gems", r"gem"), ("food", r"farm|crop|food"), ("wood", r"lumber|wood|log"),
                                     ("stone", r"quarry|stone"), ("gold", r"gold")) if re.search(rx, low)), "")
        if kind:
            a["kind"] = kind
        m = re.search(r"(\d{1,3})\s*%", txt)
        if m and int(m.group(1)) <= 100:
            a["progress_percent"] = a["pct"] = int(m.group(1))
        # yellow recall button at the right end of the row
        try:
            band = img[int(lo):int(hi), int(0.70 * w):X1]
            hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
            ym = cv2.inRange(hsv, (15, 130, 170), (35, 255, 255))
            a["can_recall"] = bool(ym.sum() / 255 > 0.0006 * w * h)
        except Exception:
            a["can_recall"] = False
        # commander portraits: the picture left of the first text in the row
        try:
            left = int(min(b[0] for b in rb))
            por = img[int(lo):int(hi), max(X0, left - int(0.12 * w)):max(X0 + 4, left - 4)]
            if por.size and por.shape[1] > 10:
                ph = 56
                pw = max(56, int(por.shape[1] * ph / max(1, por.shape[0])))
                ok, buf = cv2.imencode(".jpg", cv2.resize(por, (min(pw, 112), ph)), [cv2.IMWRITE_JPEG_QUALITY, 72])
                if ok:
                    a["avatar"] = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
        except Exception:
            pass
        out.append(a)
    return out


_SENT = {"at": 0.0}


def _send_frame(img, page, rows):
    """v447: the Troops list frames (and the rows read from them) go to this server's own outbox at most every
    45 min - the readers are tuned on the real pictures (troops_<page>.jpg, troops_rows.json)."""
    try:
        import cv2, json, os, control, server_config
        if page == 0:
            if _time.time() - _SENT["at"] < 2700:
                _SENT["go"] = False
                return
            _SENT["at"], _SENT["go"], _SENT["rows"] = _time.time(), True, []
        if not _SENT.get("go"):
            return
        folder = os.path.dirname(server_config.path("screen"))
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            control._gh_put_bytes(f"{folder}/troops_{page}.jpg", control._seal_bytes(buf.tobytes()), f"bot: troops frame {page}")
        _SENT["rows"].append({"page": page, "rows": [{k: v for k, v in r.items() if k != "avatar"} for r in rows]})
        control._gh_put_bytes(f"{folder}/troops_rows.json",
                              control._seal_bytes(json.dumps(_SENT["rows"], ensure_ascii=False, indent=1).encode()),
                              "bot: troops rows")
    except Exception:
        pass


def read_troops(g, sleep, expected=None):
    import smart
    from common import recover_screen
    COUNTER[0] = COUNTER[1] = None
    NO_BUTTON[0] = False
    img = g.screenshot()
    btn = _expand_button(g, img)
    if not btn:
        return None
    g.click_rel(*btn)
    sleep(2)
    img, top = _is_open(g, sleep)
    if img is None:
        log("    troops: the Troops list did not open - using the older reader")
        recover_screen(g)
        return None
    seen, out = set(), []
    try:
        for page in range(4):
            rows = _rows(img, top)
            try:                                               # v434: the frame itself, to tune the readers on real pictures
                import cv2, os
                cv2.imwrite(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", f"troops_full_{page}.png"), img)
                log(f"    troops: page {page}: {len(rows)} row(s), list top y={int(top)}")
            except Exception:
                pass
            _send_frame(img, page, rows)
            new = 0
            for a in rows:
                key = (a.get("x"), a.get("y"), a.get("units"), tuple(a.get("commanders") or ()))
                if key in seen:
                    continue
                # v436: the same army seen again after scrolling, with one field read differently
                same = lambda o: (a.get("commanders") and o.get("commanders") == a.get("commanders")) or (   # v439: a
                    a.get("units") and o.get("units") == a["units"] and (                 # commander leads one army only
                        o.get("x") is None or a.get("x") is None or (o.get("x"), o.get("y")) == (a.get("x"), a.get("y"))))
                if any(same(o) for o in out):
                    for o in out:
                        if same(o):
                            for k2, v2 in a.items():
                                if o.get(k2) in (None, "", []) and v2 not in (None, "", []):
                                    o[k2] = v2
                    continue
                seen.add(key)
                out.append(a)
                new += 1
            if not new or (expected and len(out) >= expected) or len(rows) < 3:
                break
            h, w = img.shape[:2]
            # v437: the drag began on a row's "i" icon and opened that army's details. It now begins on the
            # empty end of the last row's name line (right of the names, left of the recall button).
            sy = ((LAST_BTN[-1] - 0.042 * h) / h) if LAST_BTN else 0.66
            smart._drag(g, 0.69, sy, 0.69, max(0.30, sy - 0.28))
            sleep(1.5)
            img = g.screenshot()
    finally:
        recover_screen(g)                                      # close the popup, back to the plain view
        sleep(1)
    now = datetime.datetime.utcnow()
    for i, a in enumerate(out):
        a["index"] = a["slot"] = i + 1
        a["updated_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        a["source"] = "troops"
        a.setdefault("timer_raw", None)
        a.setdefault("timer_seconds", None)
        if a.get("timer_seconds") is not None:                # v401: when this army's timer ends (the bot reads again then)
            a["timer_end"] = int(_time.time()) + int(a["timer_seconds"])
        a.pop("avatar", None)                                 # v401 (owner): the dashboard shows the commander's own picture
        a.setdefault("progress_percent", None)
        a.pop("raw", None)
    log(f"  troops list: {len(out)} march(es): " + "; ".join(
        f"{a['index']}:{a['status']} {'/'.join(a.get('commanders') or [])} {a.get('units', '?')} "
        f"({a.get('x', '?')},{a.get('y', '?')}) {a.get('timer_raw') or ''}" for a in out))
    return out
