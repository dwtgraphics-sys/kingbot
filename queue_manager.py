# -*- coding: utf-8 -*-
"""
queue_manager (v197) - one place for everything the game's Queue Overview shows.

The Queue Overview is the side panel behind the three-line button at the top-left of the city:
    Unit Training (4 troop types) · Unit Healing · Building Queues 1/2 · Tech Research ·
    Alliance Donations · Material Production · (Armament Acquirement) · Scout Queues A/B/C
The bot opens it, expands folded sections, scrolls to the end and reads every row:
    name + state (idle / busy with seconds left / done) + counters (chances, capacity, producible).

scan()  -> the reading, also published as status["city"]["qm"] (timestamp + seconds left per row),
           so the dashboard can count down live.
run()   -> acts on it, by settings:
    train     idle troop row  -> tap the row (the game jumps to the building) -> train the chosen tier
    heal      wounded + idle  -> tap the row -> hospital -> HEAL with resources
    build     idle builder    -> the game's own building suggestion
    research  idle academy    -> research by focus
    donate    chances >= min  -> tap the row -> alliance technology -> donate with resources
    materials free slots      -> tap the row -> blacksmith -> queue the chosen materials
    scout     standing by     -> tap the row -> scout camp -> Explore
All of them: resources only, never gems, never INSTANT.
"""
import re, time, datetime

from common import log

SECTIONS = (                       # (key, words that start the header)
    ("train", ("unit training",)),
    ("heal", ("unit healing", "unit heating", "unit healng", "unit heal")),   # v653: OCR read 'Unit Heating' (Crownss)
    ("build", ("building queues",)),
    ("research", ("tech research",)),
    ("donate", ("alliance donations", "alliance donation")),
    ("materials", ("material production",)),
    ("armament", ("armament acquirement", "armament")),
    ("scout", ("scout queues",)),
)
TROOP_UNITS = {
    "infantry": ("guard", "axeman", "swordsman", "pikeman", "spearman", "warrior", "legion", "infantry", "samurai",
                 "berserker", "huskarl", "hwarang", "jaguar", "immortal", "throwing", "hoplite", "longsword"),
    "archer": ("crossbow", "bowman", "archer", "longbow", "chu-ko", "chukonu", "yumi", "camel", "hwacha", "slinger",
               "amazon"),
    "cavalry": ("knight", "cavalry", "horse", "lancer", "mamluk", "conquistador", "cataphract", "rider", "keshik",
                "elephant", "bear", "teutonic", "knig", "kmg", "kngt", "kight"),
    "siege": ("catapult", "trebuchet", "ballista", "siege", "mangonel", "battering"),
}
UNIT_BUILDING = {"infantry": "barracks", "archer": "archery", "cavalry": "stable", "siege": "siege"}
DONE_WORDS = ("completed", "complete", "collect", "finished", "ready", "healed")
LAST = {"qm": None}
PENDING = {}         # v437: a changed time waiting for a second read
TIMERS = {}          # v352: "train:infantry" -> end time (epoch). Read once, then counted down until it ends.


def _tkey(sec, r):
    if sec == "train":
        return "train:" + (r.get("unit") or norm(r.get("name", "")))
    if sec in ("heal", "materials"):
        return sec
    return sec + ":" + norm(r.get("name", ""))


def apply_timers(qm):
    """v352 (owner rule): a timer read in the Queue Overview is kept until it ends - a later read of the same
    job does not move it, and a row whose time was not read stays busy with the saved time. When a timer has
    ended the row is reported 'done' until the panel is read again."""
    now = time.time()
    rows = [(sec, r) for sec in ("train", "build", "research", "scout") for r in (qm.get(sec) or [])]
    rows += [(sec, qm[sec]) for sec in ("heal", "materials") if qm.get(sec)]
    for sec, r in rows:
        k = _tkey(sec, r)
        end = TIMERS.get(k)
        if r.get("state") == "busy" and r.get("left"):
            new_end = qm.get("at", now) + r["left"]
            if not end or end <= now:
                TIMERS[k] = end = round(new_end)            # a new job (or none saved yet) - save it once
                PENDING.pop(k, None)
            elif abs(new_end - end) > max(600, 0.15 * r["left"]):
                # v437: one misread digit (03:21 read as 01:21) moved a running timer by two hours. A running
                # timer now moves only when two reads in a row agree on the new time.
                p = PENDING.get(k)
                if p and abs(p - new_end) <= 600:
                    TIMERS[k] = end = round(new_end)
                    PENDING.pop(k, None)
                else:
                    PENDING[k] = round(new_end)
                    log(f"    queue timer {k}: read {int(r['left'])}s but {int(end - now)}s were saved - kept until read again")
            else:
                PENDING.pop(k, None)
        elif r.get("state") in ("idle", "done"):
            TIMERS.pop(k, None); end = None
        elif end and end > now:                          # time not read this time - keep the saved timer
            r["state"] = "busy"
        if end and r.get("state") == "busy":
            r["end"] = int(end)
            r["left"] = max(0, int(end - now))
    return qm


def refresh_from_timers(qm):
    """LAST reading brought up to now from the saved timers (no panel read)."""
    if not qm:
        return qm
    now = time.time()
    rows = [(sec, r) for sec in ("train", "build", "research", "scout") for r in (qm.get(sec) or [])]
    rows += [(sec, qm[sec]) for sec in ("heal", "materials") if qm.get(sec)]
    for sec, r in rows:
        end = r.get("end") or TIMERS.get(_tkey(sec, r))
        if end and r.get("state") == "busy":
            if end <= now:
                r["state"], r["left"] = "done", None
            else:
                r["left"] = int(end - now)
    return qm


def next_due(qm, sections=("train",)):
    """None when the panel must be read now; else the time the first saved timer ends (then read again).
    Read now when a queue is idle/done/unknown (it needs work) or nothing is saved yet."""
    if not qm:
        return None
    now = time.time()
    must = [r for r in (qm.get("train") or []) if r.get("unit")] if "train" in sections else []
    for sec in ("research", "build"):
        if sec in sections:
            must += list(qm.get(sec) or [])
    h = qm.get("heal")
    if "heal" in sections and h and h.get("state") != "busy" and (h.get("wounded") or 0) > 0:
        return None
    if not must:
        return None
    ends = []
    for r in must:
        end = r.get("end")
        if r.get("state") != "busy" or not end or end <= now:
            return None
        ends.append(end)
    return min(ends)


def reset_timers():
    """A character switch: the saved timers belong to the old city."""
    TIMERS.clear()
    PENDING.clear()
    LAST["qm"] = None
    LAST["quiet"] = False                                    # v689: the new character's panel is read once


def _timer_ended():
    now = time.time()
    return any(e and e <= now for e in TIMERS.values())


# ------------------------------------------------------------------ reading
def clean(t):
    """Drop what the OCR read from the round icons in front of the text ('©', 'Js)', '®)', '9)', 'A ')
    and the fold arrows behind headers."""
    toks = re.sub(r"\s+", " ", (t or "").strip()).split(" ")
    while toks and (len(toks[0]) == 1 or (len(toks[0]) <= 3 and re.search(r"[^\w]", toks[0]))
                    or not re.search(r"[A-Za-z0-9]", toks[0])):
        if len(toks) == 1:
            break
        toks.pop(0)
    out = " ".join(toks)
    return re.sub(r"\s+[^\w\s:/.]{1,3}\w{0,2}$", "", out).strip()


def norm(t):
    return re.sub(r"\s+", " ", clean(t).lower())


def secs(t):
    m = re.search(r"(?:(\d+)\s*d\D{0,3})?(\d{1,2})\s*[:.]\s*(\d{2})\s*[:.]\s*(\d{2})", t or "")
    if not m:
        m2 = re.search(r"\b(\d{1,2})\s*[:.]\s*(\d{2})\b", t or "")
        return int(m2.group(1)) * 60 + int(m2.group(2)) if m2 else None
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def fraction(t, word):
    m = re.search(word + r"\D{0,4}([\d,.\s]+?)\s*/\s*([\d,.\s]+)", norm(t))
    if not m:                                   # the label itself was misread: take the first "a/b" of the card
        m = re.search(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)", norm(t))
    if not m and word in ("producible", "chances"):  # small counters: "5,'5" / "20120" are "5/5" / "20/20"
        m = re.search(word + r"\D{0,4}(\d{1,2})\s*[,'’|]{1,3}\s*(\d{1,2})\b", norm(t))
    if not m and word == "chances":             # v240: the slash read as nothing or "1": "1820" / "18120" = 18/20
        m2 = re.search(r"chances\D{0,4}(\d{3,5})\b", norm(t))
        if m2 and m2.group(1).endswith("20"):
            a = m2.group(1)[:-2]
            if len(a) > 1 and a.endswith("1") and int(a[:-1]) <= 20 and int(a) > 20:
                a = a[:-1]
            if a and int(a) <= 20:
                return int(a), 20
    if not m and word == "producible":          # "4,'S" = 4/5 (S read for 5)
        m2 = re.search(r"producible\D{0,4}(\d)\s*[,'’|/]{1,3}\s*[s5]\b", norm(t))
        if m2:
            return int(m2.group(1)), 5
    if not m:
        return None
    a, b = (int(re.sub(r"\D", "", x) or 0) for x in m.groups())
    return a, b


def section_of(text):
    t = norm(text)
    t = re.sub(r"(unit|building|tech|alliance|material|armament|scout)(?=[a-z])", r"\1 ", t)
    for key, words in SECTIONS:
        if any(t.startswith(w) for w in words):
            return key
    for key, words in SECTIONS:
        if any(w in t for w in words) and len(t) < 40 and not re.search(r"\d", t):
            return key
    return None


STATUS_RE = re.compile(r"\b(idle|troop healed|healed|[il1]?d[lti1]e|standing by|standing|training|healing|upgrading|researching|producing|exploring|returning|"
                       r"next chance|donate|completed?|ready|collect|travels with|remaining|chances|capacity|"
                       r"producible)\b|\d{1,2}\s*[:.]\s*\d{2}\s*[:.]\s*\d{2}")


TIME_REM = re.compile(r"^\W*t[il1]\w{1,3}\s+(r\w*m\w*|[il1]?\s*d\b)|^\W*t[il1]\w{1,3}\s*d\b|rema[il1]n")


def is_status(text):
    return bool(STATUS_RE.search(norm(text)))


def is_junk(text):
    t = clean(text)
    return not re.search(r"[A-Za-z]{3,}|\d{1,2}\s*[:.]\s*\d{2}|\d+\s*/\s*\d+", t)


def row_name(section, text):
    """The row title in a stable spelling, or None when this line is not a row title of that section."""
    t = clean(text)
    low = t.lower()
    if section == "build":
        m = re.search(r"bu?i?l?ding\s*queue\s*(\d)", low)
        if m:
            return f"Building Queue {m.group(1)}"
        if re.search(r"bu?i?l?ding\s*queue", low):
            return "Building Queue ?"                   # the number was not read - named by its place below
        m = re.match(r"\W*queue\s*(\d)\b", low)          # v443: "Building" was cut off
        if m:
            return f"Building Queue {m.group(1)}"
        if re.search(r"[a-z]{4,}", low) and not is_status(t):
            return "Building Queue ?"                   # v443: a busy builder shows its job ("Lvl 9 Castle") as the title
        return None
    if section == "scout":
        m = re.search(r"scout\s*([abc8])(?:\b|$)", low)
        if m:
            return f"Scout {'B' if m.group(1) == '8' else m.group(1).upper()}"
        return "Scout ?" if re.fullmatch(r"scout\W*", low) else None
    if section == "train":
        if not unit_of(t):
            return None
        m = re.search(r"[A-Z][A-Za-z'\-]+(?:\s+[A-Za-z'\-]+)*", t)
        return m.group(0) if m else t
    if section in ("research", "armament"):
        return t if re.search(r"[A-Za-z]{3,}", t) else None
    return None


def unit_of(name):
    t = norm(name)
    for unit, words in TROOP_UNITS.items():
        if any(w in t for w in words):
            return unit
    return None


def state_of(status):
    t = norm(status)
    m = STATUS_RE.search(t)
    if m:
        t = t[m.start():]
    s = secs(t)
    if any(w in t for w in DONE_WORDS):
        return "done", None
    if s is not None:
        return "busy", s
    if re.match(r"([il1]?d[lti1]e|standing)\b", t):
        return "idle", None
    if t.startswith("donate"):
        return "ready", None
    return "unknown", None


def parse_lines(lines, start_section=None):
    """lines = [(y, x, text)] of ONE panel picture. -> (rows, last section, headers)
    rows = [{section, name, status, y}]; lines before the first header inherit start_section
    (the panel was scrolled). Each status line belongs to the nearest row title above it."""
    rows, section, headers, single = [], start_section, [], {}
    for y, x, text in sorted(lines):
        if is_junk(text) or "queue overview" in norm(text):
            continue
        sec = section_of(text)
        if sec == "research" and section == "research" and headers and headers[-1][0] == "research":
            sec = None                                   # the row under the header is also called "Tech Research"
        if sec:
            section = sec
            headers.append((sec, y))
            continue
        if section is None:
            continue
        t = clean(text)
        if TIME_REM.search(t.lower()):                   # v443: "Time Remaining: 1 d 01:03:25" under a busy builder /
            if secs(norm(t)) is None:                    # research - the OCR spells it "Timo d", "Tinto Romainine:"...
                continue                                 # no time in it: the bar reader has the time
            t = "Training " + t[re.search(r"\d", t).start():] if re.search(r"\d", t) else t
        if section in ("heal", "donate", "materials"):          # one card: collect every fact in it
            r = single.get(section)
            if r is None:
                r = single[section] = {"section": section, "name": section, "status": "", "y": y}
                rows.append(r)
            r["status"] = (r["status"] + " | " + t).strip(" |")
            continue
        name = row_name(section, t) if not (is_status(t) and section != "research") else None
        if section == "research" and is_status(t) and not re.search(r"tech research", t.lower()):
            name = None
        if name:
            rows.append({"section": section, "name": name, "status": "", "y": y})
            continue
        if is_status(t):
            owner = next((r for r in reversed(rows) if r["section"] == section and r["name"] not in
                          ("heal", "donate", "materials") and not r["status"]), None)
            if owner is not None:
                owner["status"] = t
    return rows, section, headers


def build(rows):
    """Merged rows -> the structured reading published to the dashboard."""
    now = time.time()
    qm = {"at": round(now), "read": datetime.datetime.now().strftime("%H:%M"),
          "train": [], "heal": None, "build": [], "research": [], "donate": None, "materials": None, "scout": []}
    seen = set()
    for sec, fmt_, letters in (("build", "Building Queue {}", "12"), ("scout", "Scout {}", "ABC")):
        known = [r["name"] for r in rows if r["section"] == sec]
        for r in rows:
            if r["section"] == sec and r["name"].endswith("?"):
                i = rows.index(r)
                prev = next((x["name"] for x in reversed(rows[:i]) if x["section"] == sec and not x["name"].endswith("?")), None)
                nxt = next((x["name"] for x in rows[i + 1:] if x["section"] == sec and not x["name"].endswith("?")), None)
                guess = None
                if prev and prev[-1] in letters and letters.index(prev[-1]) + 1 < len(letters):
                    guess = letters[letters.index(prev[-1]) + 1]
                elif nxt and nxt[-1] in letters and letters.index(nxt[-1]) > 0:
                    guess = letters[letters.index(nxt[-1]) - 1]
                elif not prev and not nxt:
                    guess = letters[0]
                if guess and fmt_.format(guess) not in known:
                    r["name"] = fmt_.format(guess)
                    known.append(r["name"])
    rows = [r for r in rows if not r["name"].endswith("?")]
    for r in rows:
        key = (r["section"], norm(r["name"]))
        if key in seen:
            continue
        seen.add(key)
        sec, status = r["section"], r["status"]
        if sec in ("heal", "materials"):
            parts = [p_ for p_ in status.split("|") if state_of(p_)[0] != "unknown"]
            st, left = state_of(parts[-1]) if parts else ("unknown", None)
            if st == "unknown" and re.search(r"\d\s*/\s*\d", status) and secs(norm(status)) is None:
                st = "idle"                              # v430: the card was read (5/5) and has no timer -> idle; the
                #                                          bold word "Idle" itself is often not read by the OCR
        else:
            st, left = state_of(status)
        if sec == "train":
            qm["train"].append({"name": r["name"], "unit": unit_of(r["name"]), "state": st, "left": left})
        elif sec == "research":                          # v443: one research queue; a busy one is titled by its job
            row = {"name": "Tech Research", "state": st, "left": left}
            if not re.search(r"tech\s*research", r["name"].lower()):
                row["job"] = r["name"]
            cur = qm["research"][0] if qm["research"] else None
            if cur is None or (cur["state"] != "busy" and st == "busy"):
                qm["research"] = [row]
        elif sec in ("build", "scout"):
            qm[sec].append({"name": r["name"], "state": st, "left": left})
        elif sec == "heal":
            cap = fraction(status, "capacity")
            qm["heal"] = {"wounded": cap[0] if cap else None, "capacity": cap[1] if cap else None,
                          "state": st, "left": left}
        elif sec == "donate":
            ch = fraction(status, "chances")
            nxt = re.search(r"next chance in\s*(.+)", norm(status))
            qm["donate"] = {"chances": ch[0] if ch else None, "max": ch[1] if ch else None,
                            "next_in": secs(nxt.group(1)) if nxt else None,
                            "state": "ready" if "donate" in norm(status) else ("busy" if nxt else "unknown")}
        elif sec == "materials":
            pr = fraction(status, "producible")
            qm["materials"] = {"producible": pr[0] if pr else None, "max": pr[1] if pr else None,
                               "state": st, "left": left}
    return qm


# ------------------------------------------------------------------ the game
def panel_visible(img):
    """The open panel is a light-blue column at the left edge (independent of OCR and window size)."""
    import numpy as np
    h, w = img.shape[:2]
    def frac(x0, x1):
        reg = img[int(.15 * h):int(.85 * h), int(x0 * w):int(x1 * w)].astype(np.int16)
        b, g, r = reg[..., 0], reg[..., 1], reg[..., 2]
        return float(((b > 205) & (g > 200) & (r > 175) & (b >= r + 5)).mean())
    return frac(.012, .16) > 0.45 and frac(.21, .30) < 0.30


def ocr_panel(img):
    """OCR of the panel column only, enlarged so small windows read well -> [(y, x, text)] in pixels."""
    import smart
    h, w = img.shape[:2]
    x1 = int(0.19 * w)
    crop = img[:, :x1]
    scale = max(2.0, min(4.0, 560.0 / max(1, x1)))
    boxes = smart._ocr_boxes(crop, "qm_ocr.png", scale)
    lines = [((by1 + by2) / 2.0, bx1, _own_small(crop, w, bx1, by1, bx2, by2, t)) for bx1, by1, bx2, by2, t in boxes]
    try:
        bl = _read_bars(crop, w)
        try:
            import os
            from common import BASE
            with open(os.path.join(BASE, "claude_out", "qm_bars.txt"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + " || ".join(t for _, _, t in bl) + "\n")
        except Exception:
            pass
        lines = _merge_bar_lines(lines, bl)
    except Exception as e:
        log(f"    (queue bars read failed: {e!r})")
    try:                                         # v389: the green "Completed" bar was not read either (29 Nov:
        gl = [(y, x, "Completed") for y, x in _find_done_bars(crop)]      # Crossbowman + Ballista sat finished for hours)
        lines = _merge_bar_lines(lines, gl)
    except Exception as e:
        log(f"    (queue done-bars read failed: {e!r})")
    return lines


def _own_small(crop, full_w, bx1, by1, bx2, by2, t):
    """v436: the small dark texts the OCR leaves empty - "Next Chance In 00:29:25" (alliance donations) and
    "Producible: 5/5" (materials) - read by the bot's own digit reader from the space right of the words."""
    try:
        low = re.sub(r"\s+", " ", t.strip().lower())
        nxt = re.fullmatch(r"next chance in\W*", low)
        pro = re.fullmatch(r"producible\W*", low)
        if not (nxt or pro):
            return t
        import cv2, bar_digits
        y0, y1 = max(0, int(by1) - 3), min(crop.shape[0], int(by2) + 4)
        xa = int(bx2) + 1
        xb = min(crop.shape[1], xa + int((0.075 if nxt else 0.04) * full_w))
        c = crop[y0:y1, xa:xb]
        if c.size == 0 or c.shape[1] < 8:
            return t
        d = 255 - c.min(axis=2)                      # dark (and green) text -> bright, light panel -> dark
        c3 = cv2.merge([d, d, d])
        if nxt:
            got = [r for r in (bar_digits.read_seconds(c3, th, False) for th in (150, 170, 130)) if r and r[2] >= 0.70]
            if got:
                r = max(got, key=lambda r: r[2])
                return t.rstrip() + " " + r[1]
        else:
            r = bar_digits.read_text(c3, 0.60)
            if r:
                v = r[0]
                if "/" not in v and len(v) == 2:     # the bold slash sticks out too little: "55" = 5/5
                    v = v[0] + "/" + v[1]
                if re.fullmatch(r"\d{1,2}/\d{1,2}", v) and int(v.split("/")[0]) <= int(v.split("/")[1]) <= 20:
                    return t.rstrip().rstrip(":") + ": " + v
    except Exception:
        pass
    return t


def _find_done_bars(crop):
    """The green bar of a finished row ("Completed", white on green). [(y, x0)] in pixels of the crop."""
    import numpy as np
    b, g, r = [crop[..., i].astype(int) for i in range(3)]
    gr = (g > 140) & (g - r > 45) & (g - b > 60)
    ys = np.where(gr.mean(axis=1) > 0.2)[0]
    groups = []
    for y in ys:
        if groups and y - groups[-1][1] <= 2:
            groups[-1][1] = y
        else:
            groups.append([int(y), int(y)])
    out = []
    for y0, y1 in groups:
        if y1 - y0 < 2:
            continue
        cols = np.where(gr[y0:y1 + 1].mean(axis=0) > 0.25)[0]
        if len(cols) >= 10:
            out.append(((y0 + y1) / 2.0, int(cols.min())))
    return out


def collect_trained(g, sleep):
    """v389 (owner): finished troops wait in a white bubble with the unit picture over the Barracks / Archery
    Range / Stable / Siege Workshop - one tap on the bubble takes them. Returns how many bubbles were tapped."""
    import smart
    n = 0
    for _ in range(4):
        img = g.screenshot()
        if not smart._in_city(g):
            break
        spots = smart.troop_bubbles(img)
        if not spots:
            break
        x, y = spots[0]
        g.click_rel(x, y); sleep(2.0)
        n += 1
    if n:
        log(f"  queue_manager: {n} finished troop bubble(s) tapped - troops collected")
        try:
            reset_timers()
        except Exception:
            pass
    return n


def _find_bars(crop, full_w=None):
    """The progress bars of busy rows ("Training 10:35:13"). v408: found by the whole bar - its blue filled part
    OR its grey empty part - at a fixed height. The old search needed a wide blue part, so a bar that had just
    started (Knight, 1 d left) was never found and the others were cut too thin to read. [(y0, y1, x0)]"""
    import numpy as np
    full_w = full_w or int(crop.shape[1] / 0.19)
    x0, x1 = int(0.048 * full_w), min(crop.shape[1], int(0.166 * full_w))
    seg = crop[:, x0:x1]
    mx, mn = seg.max(axis=2), seg.min(axis=2)
    b, g, r = [seg[..., i].astype(int) for i in range(3)]
    bar = ((mx < 185) & (mn > 90) & (abs(b - r) < 45)) | ((b > 150) & (r < 135) & (b - r > 55))
    ys = np.where(bar.mean(axis=1) > 0.55)[0]
    groups = []
    for y in ys:
        if groups and y - groups[-1][1] <= 2:
            groups[-1][1] = y
        else:
            groups.append([int(y), int(y)])
    hh = max(5, int(round(full_w * 0.0068)))
    out = []
    for y0, y1 in groups:
        if not (5 <= y1 - y0 <= 18) or y0 < 0.05 * crop.shape[0]:
            continue
        c = (y0 + y1) // 2
        out.append((max(0, c - hh), min(crop.shape[0], c + hh + 1), x0))
    return out


def _read_bars(crop, full_w):
    """The status OCR missed the white-on-blue timers of every row but the first (28 Nov: the dashboard showed
    only infantry). Each bar is cut out, made black-on-white and read alone -> [(y, x, text)]."""
    import cv2, numpy as np, smart
    x_end = min(crop.shape[1], int(0.168 * full_w))
    out = []
    for y0, y1, x0 in _find_bars(crop, full_w)[:8]:
        try:                                         # v424: raw bars kept for building the bot's own digit reader
            import os, time as _tm
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", "bars")
            os.makedirs(d, exist_ok=True)
            if len(os.listdir(d)) < 400:
                cv2.imwrite(os.path.join(d, f"bar_{int(_tm.time())}_{y0}.png"), crop[y0:y1, x0:x_end])
        except Exception:
            pass
        try:                                         # v429: the bot's own digit reader first (game font samples) -
            import bar_digits, os, time as _tm       # Windows OCR read only 2 of 30 of these tiny timers
            rd = bar_digits.read_seconds(crop[y0:y1, x0:x_end])
            if not (rd and rd[2] >= 0.85):           # v436: what the reader could not take is kept, to see why
                try:
                    d2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", "bars_fail")
                    os.makedirs(d2, exist_ok=True)
                    if len(os.listdir(d2)) < 60:
                        cv2.imwrite(os.path.join(d2, f"bar_{int(_tm.time())}_{y0}.png"), crop[y0:y1, x0:x_end])
                    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", "qm_bars.txt"),
                              "a", encoding="utf-8") as f:
                        f.write(f"{_tm.strftime('%H:%M:%S')} own reader failed at y={y0}: {rd!r}\n")
                except Exception:
                    pass
            if rd and rd[2] >= 0.70:
                out.append((float((y0 + y1) / 2), float(x0), "Training " + rd[1]))
                try:
                    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_out", "qm_bars.txt"),
                              "a", encoding="utf-8") as f:
                        f.write(f"{_tm.strftime('%H:%M:%S')} own reader: {rd[1]} (score {rd[2]:.2f})\n")
                except Exception:
                    pass
                continue
        except Exception as e:
            log(f"    (own timer reader failed: {e!r})")
        bar = cv2.resize(crop[y0:y1, x0:x_end], None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)
        text = ""
        for mode in ("bin", "gray"):                 # v408: the hard picture first - it read all three bars in tests                 # v354: Windows OCR misread the hard black/white picture -
            mn = bar.min(axis=2)                     # first a soft one (white text -> dark on light grey)
            if mode == "gray":
                m = 255 - mn
                m = cv2.normalize(m, None, 0, 255, cv2.NORM_MINMAX)
            else:
                m = 255 - (mn > 170).astype(np.uint8) * 255
            m = cv2.copyMakeBorder(m, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=255)
            boxes = smart._ocr_boxes_uncached(cv2.cvtColor(m, cv2.COLOR_GRAY2BGR), f"qm_bar_{mode}.png", 1.0)
            text = " ".join(t for _, t in sorted((bx1, t) for bx1, by1, bx2, by2, t in boxes))
            text = re.sub(r"(\d)\s*-\s*(\d)", r"\1:\2", text).strip()
            text = re.sub(r"\b(\d)\s*d\s*(\d)", r"\1 d \2", text).strip(" .|];'")
            if text and secs(norm(text)) is not None:
                break
        if text and is_status(text):
            out.append(((y0 + y1) / 2.0, x0, text))
    return out


def _merge_bar_lines(lines, bar_lines):
    """A bar read replaces the normal OCR lines on the same bar (their timer was missing or garbled)."""
    if not bar_lines:
        return lines
    keep = [ln for ln in lines if not any(abs(ln[0] - by) < 6 and is_status(ln[2]) for by, _, _ in bar_lines)]
    return keep + bar_lines


def open_panel(g, sleep):
    """Open the Queue Overview. Returns the screenshot or None."""
    import smart
    img = g.screenshot()
    if panel_visible(img):
        smart.qo_learn(True)                              # v513 QO-01
        return img
    from common import hotkey_open                       # v358: J = Troops shortcut, checked by the panel colour
    if smart.qo_state() is False:                        # v513: this account has no Queue Overview yet - only a look, no key, no press
        boxes, img = smart.queue_panel(g, sleep)
        return img
    if hotkey_open(g, "j", lambda: panel_visible(g.screenshot()), 2.5, "the Queue Overview"):
        smart.qo_learn(True)
        return g.screenshot()
    boxes, img = smart.queue_panel(g, sleep)
    if img is not None:
        return img
    img = g.screenshot()                      # the title OCR can miss on a small window - trust the colour
    return img if panel_visible(img) else None


def close_panel(g, sleep):
    import smart
    img = g.screenshot()
    if panel_visible(img):
        h, w = img.shape[:2]
        g.click_rel(0.188, 0.500); sleep(1.2)    # the arrow on the panel's right edge
        if panel_visible(g.screenshot()):
            smart.press_key("esc"); sleep(1.0)


def _panel_sig(g):
    try:
        import cv2
        im = g.screenshot()
        h, w = im.shape[:2]
        return cv2.resize(cv2.cvtColor(im[int(0.12 * h):int(0.92 * h), 0:int(0.18 * w)], cv2.COLOR_BGR2GRAY), (40, 120))
    except Exception:
        return None


def _scroll(g, sleep, up=False):
    """One move of the Queue Overview list. v702 (owner, 8 Dec: 'the list is dragged more than once'): the drag
    AND the mouse wheel were both done every time (two moves); the wheel now only when the drag moved nothing.
    -> True when the list moved."""
    import smart
    before = _panel_sig(g)
    a, b = (0.35, 0.75) if up else (0.75, 0.45)
    smart._drag(g, 0.085, a, 0.085, b, dur=0.9)
    sleep(1.0)
    after = _panel_sig(g)
    try:
        import numpy as np
        if before is not None and after is not None and float(np.abs(before.astype(int) - after.astype(int)).mean()) > 3:
            return True
    except Exception:
        return True
    try:                                       # v385: the drag alone did not move the list - the wheel
        import pyautogui
        sx, sy = g.to_screen(0.085, 0.60)
        pyautogui.moveTo(sx, sy)
        pyautogui.scroll((3 if up else -3) * 120)
    except Exception:
        pass
    sleep(1.0)
    try:
        import numpy as np
        again = _panel_sig(g)
        return bool(after is None or again is None or float(np.abs(after.astype(int) - again.astype(int)).mean()) > 3)
    except Exception:
        return True


def _to_top(g, sleep):
    """v702: up until the list stops moving (at most 3) - no moves when it already shows its top."""
    for _ in range(3):
        if not _scroll(g, sleep, up=True):
            break


def scan(g, sleep, publish=True, force=False, sections=("train",)):
    """Read the whole panel (expanding folded sections, scrolling to the end). -> qm dict or None.
    v352: while every training / research / building timer read before is still running, the panel is not
    read again - the saved timers count down on the dashboard; it is read when the first one ends."""
    if not force and LAST.get("qm") and LAST.get("quiet") and not _timer_ended():
        # v689 (owner, 7 Dec): the panel is read once per character; after a read with nothing to do it is read again
        # only when a saved timer ends (or on the next character switch) - it was read every round, 3-4 times an hour
        qm = refresh_from_timers(LAST["qm"])
        qm["cached"] = True
        log("  queue_manager: read once for this character - kept until a timer ends or the character changes")
        return qm
    due = None if force else next_due(LAST["qm"], sections)
    if due:
        qm = refresh_from_timers(LAST["qm"])
        qm["cached"] = True
        log(f"  queue_manager: all queues busy - saved timers kept, next read at "
            f"{time.strftime('%H:%M', time.localtime(due))}")
        if publish:
            try:
                import control
                control.CITY["qm"] = qm
            except Exception:
                pass
        return qm
    img = open_panel(g, sleep)
    if img is None:
        log("  ! queue_manager: the Queue Overview did not open")
        return None
    first = ocr_panel(img) if img is not None else []
    if not any("unit training" in t.lower() for _y, _x, t in first):   # v702: only when the top is not showing
        _to_top(g, sleep)
    img = g.screenshot()
    h = img.shape[0]
    rows, section, expanded, prev_sig = [], None, set(), None
    dump = []
    for page in range(10):
        lines = ocr_panel(img)
        dump.append(f"--- page {page}: " + " || ".join(t for _y, _x, t in sorted(lines)))
        page_rows, end_section, headers = parse_lines(lines, section)
        # a folded section: its header is followed directly by the next header -> tap it open once
        folded = None
        for i, (sec, y) in enumerate(headers):
            nxt = headers[i + 1][1] if i + 1 < len(headers) else None
            has_rows = any(r["section"] == sec for r in page_rows)
            fold = header_folded(img, y)
            if sec in ("train", "heal", "build", "research", "donate", "materials", "scout") \
                    and sec not in expanded and not has_rows and fold is not False \
                    and (fold is True or (nxt is not None and (nxt - y) < 0.075 * h)):
                folded = (sec, y)
                break
        if folded:
            expanded.add(folded[0])
            g.click_rel(0.08, folded[1] / h); sleep(1.3)
            log(f"    queue_manager: opened the folded section '{folded[0]}'")
            img = g.screenshot()
            continue
        rows += page_rows
        section = end_section
        sig = "|".join(t for _y, _x, t in sorted(lines))
        if sig == prev_sig or any(r["section"] == "scout" and norm(r["name"]).endswith(" c") for r in page_rows):
            break
        prev_sig = sig
        if not _scroll(g, sleep):              # v702: the list did not move - its end; no second read of it
            break
        img = g.screenshot()
        if not panel_visible(img):
            break
    # v702: the panel is no longer rolled back up after the reading (3 more drags + wheels); the next reader
    # looks for its top itself.
    try:
        import os
        from common import BASE
        with open(os.path.join(BASE, "claude_out", "qm_lines.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(dump))
    except Exception:
        pass
    qm = apply_timers(build(rows))
    qm.pop("cached", None)
    LAST["qm"] = qm
    n = len(qm["train"]) + len(qm["build"]) + len(qm["research"]) + len(qm["scout"]) + \
        sum(1 for k in ("heal", "donate", "materials") if qm[k])
    log(f"  queue_manager: {n} queue(s) read - " + summary(qm))
    if publish:
        try:
            import control
            control.CITY["qm"] = qm
            control.CITY["queues"] = legacy_list(qm)          # the old list some tasks still read
            control.CITY["queues_at"] = qm["read"]
            if qm["heal"] and qm["heal"].get("capacity"):
                control.CITY["hospital"] = f"{qm['heal']['wounded']:,}/{qm['heal']['capacity']:,}"
            if qm["donate"] and qm["donate"].get("max"):
                control.CITY["donations"] = f"{qm['donate']['chances']}/{qm['donate']['max']}"
        except Exception:
            pass
    return qm


def legacy_list(qm):
    out = []
    for k, rows in (("train", qm["train"]), ("build", qm["build"]), ("res", qm["research"])):
        for r in rows:
            if r["state"] == "busy":
                item = {"kind": k, "title": r["name"], "left": _fmt(r["left"]), "pct": 0}
            elif r["state"] == "done":
                item = {"kind": k, "title": r["name"], "done": True, "pct": 100}
            else:
                continue
            out.append(item)
    return out


def _fmt(s):
    if s is None:
        return ""
    h, r = divmod(int(s), 3600)
    return f"{h} h {r // 60} min" if h else f"{r // 60} min"


def summary(qm):
    parts = []
    idle_t = [r["unit"] or r["name"] for r in qm["train"] if r["state"] in ("idle", "done")]
    if qm["train"]:
        parts.append(f"training idle: {', '.join(idle_t) or 'none'}")
    if qm["heal"]:
        parts.append(f"hospital {qm['heal'].get('wounded')}/{qm['heal'].get('capacity')} {qm['heal']['state']}")
    if qm["build"]:
        parts.append("builders " + "/".join(r["state"] for r in qm["build"]))
    if qm["research"]:
        parts.append("research " + qm["research"][0]["state"])
    if qm["donate"]:
        parts.append(f"donations {qm['donate'].get('chances')}/{qm['donate'].get('max')}")
    if qm["materials"]:
        parts.append(f"materials {qm['materials'].get('producible')}/{qm['materials'].get('max')}")
    if qm["scout"]:
        parts.append("scouts " + "/".join(r["state"] for r in qm["scout"]))
    return ", ".join(parts) or "nothing readable"


def header_folded(img, y):
    """v237: a section header's chevron: '^' = open, 'v' = folded (measured on the live panel 26-11).
    Returns True (folded), False (open) or None (not readable)."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    k = w / 946.0
    y = int(y)
    c = img[max(0, y - int(8 * k)):y + int(8 * k), int(0.146 * w):int(0.171 * w)]
    if c.size == 0:
        return None
    gr = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(int)
    ys, xs = np.nonzero(gr < gr.mean() - 25)
    if len(ys) < 8:
        return None
    top = xs[ys <= ys.min() + 2]
    bot = xs[ys >= ys.max() - 2]
    t, b = top.max() - top.min(), bot.max() - bot.min()
    if abs(t - b) < 3:
        return None
    return bool(t > b)


def upgrade_button(g, img=None):
    """v245: the UPGRADE hexagon (green arrow) under a selected building -> (x, y) or None.
    Measured 26-11: an idle Building Queue row makes the game select the building it suggests (e.g. Goldmine)
    and shows Info (light-blue hexagon) with the green-arrow Upgrade button just to its right."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (45, 120, 150), (85, 255, 255))
    m[:, :int(0.2 * w)] = 0
    m[:int(0.3 * h)] = 0
    n, _l, st, _c = cv2.connectedComponentsWithStats(m)
    greens = [((x + bw / 2) / w, (y + bh / 2) / h, a, bw, bh) for x, y, bw, bh, a in (st[i] for i in range(1, n))
              if a > (0.012 * w) ** 2 and 0.7 < bw / max(1, bh) < 1.4]
    infos = hex_buttons(g, img)
    for ix, iy in infos:
        near = [gr for gr in greens if abs(gr[1] - iy) < 0.05 and 0.02 < gr[0] - ix < 0.16]
        if near:
            gx, gy = min(near, key=lambda gr: gr[0] - ix)[:2]
            return gx, gy
    return None


def tap_row(g, sleep, section, words=None, match=None, prefer_idle=False):
    """Open the panel and tap the first row of `section` whose name contains one of `words`
    (scrolling when needed). The game then jumps to that building. True when tapped."""
    img = open_panel(g, sleep)
    if img is None:
        return False
    h = img.shape[0]

    def _want(r):
        if r["section"] != section:
            return False
        if words and not any(w in norm(r["name"]) for w in words):
            return False
        if match and not match(r):
            return False
        if prefer_idle and state_of(r["status"])[0] == "busy":
            return False
        return True
    try:                                     # v684: the row is usually on the first page (Unit Training is at the top) -
        r0 = next((r for r in parse_lines(ocr_panel(img))[0] if _want(r)), None)   # tap it without the 3 drags up
        if r0:                               # (each call dragged the list 3 times: 12+ drags per training try, 7 Dec)
            g.click_rel(0.08, r0["y"] / h); sleep(3)
            log(f"    queue_manager: tapped '{r0['name']}' ({section})")
            return True
    except Exception:
        pass
    if not any("unit training" in t.lower() for _y, _x, t in ocr_panel(img)):   # v702: up only when not at the top
        _to_top(g, sleep)
    img = g.screenshot()
    h = img.shape[0]
    cur = None
    opened = False
    for page in range(6):
        lines = ocr_panel(img)
        start = cur
        rows, cur, headers = parse_lines(lines, cur)
        if not opened and not any(r["section"] == section for r in rows):   # v236: the section is folded - open it
            for i, (sec, y) in enumerate(headers):
                nxt = headers[i + 1][1] if i + 1 < len(headers) else None
                fold = header_folded(img, y)
                if sec == section and fold is not False and \
                        (fold is True or (nxt is not None and (nxt - y) < 0.075 * h)):
                    opened = True
                    g.click_rel(0.08, y / h); sleep(1.3)
                    log(f"    queue_manager: opened the folded section '{section}' to tap its row")
                    img = g.screenshot()
                    rows, cur, headers = parse_lines(ocr_panel(img), start)
                    break
        for r in rows:
            if r["section"] != section:
                continue
            if words and not any(w in norm(r["name"]) for w in words):
                continue
            if match and not match(r):
                continue
            if prefer_idle and state_of(r["status"])[0] == "busy":
                continue
            g.click_rel(0.08, r["y"] / h); sleep(3)
            log(f"    queue_manager: tapped '{r['name']}' ({section})")
            # the panel stays open; the selected building and its buttons are in the middle of the picture
            return True
        if not _scroll(g, sleep):
            break
        img = g.screenshot()
        if not panel_visible(img):
            break
    close_panel(g, sleep)
    return False


# ------------------------------------------------------------------ acting
def run(g, sleep, train=True, heal=True, build=True, research=True, donate=True, materials=True, scout=False,
        donate_min=10, mat_kinds=("leather", "ore", "ebony", "bone"),
        inf_tier="4", arch_tier="4", cav_tier="4", siege_tier="4", fast=False, use_bag=False,
        heal_speedups=False, build_mode="smart", build_speedups=False, focus="balanced", research_speedups=False,
        **_ignored):
    """The single Queue Overview task. Reads the panel, then does only what is needed."""
    import smart
    qm = LAST["qm"]
    got = 0
    if train:
        try:
            if panel_visible(g.screenshot()):
                close_panel(g, sleep)                       # bubbles under the open panel would be hidden
            got = collect_trained(g, sleep)
        except Exception as e:
            log(f"    (collect trained troops failed: {e!r})")
    if got or not qm or qm.get("cached") or time.time() - qm.get("at", 0) > 120:   # the round start just read it - no second scan (v441: a "cached" one was read for training only)
        secs_on = tuple(k for k, on in (("train", train), ("research", research), ("build", build), ("heal", heal)) if on)
        qm = scan(g, sleep, force=bool(got), sections=secs_on)   # (v352: returns the saved timers while all are busy)
    if qm is None:
        return "retry"
    if qm.get("cached"):                                     # v352: every queue busy - nothing to start now
        return True
    did = []
    if train:
        need = [r for r in qm["train"] if r["state"] in ("idle", "done") and r["unit"]]
        if not qm["train"]:
            log("  - queue_manager: no Unit Training rows were read - training is checked next time")
        tiers = {"infantry": inf_tier, "archer": arch_tier, "cavalry": cav_tier, "siege": siege_tier}
        if need and time.time() < TRAIN_NORES["until"]:     # v314: owner rule - few resources -> next task
            log(f"  - train: skipped - not enough resources at {time.strftime('%H:%M', time.localtime(TRAIN_NORES['at']))}, "
                f"next try after {time.strftime('%H:%M', time.localtime(TRAIN_NORES['until']))}")
            need = []
        try:                                                 # v337: only troops whose building exists
            import smart as _sm
            skip = [r["unit"] for r in need if not _sm.has_building(_sm.UNIT_NEEDS.get(r["unit"]))]
            if skip:
                log(f"  - train: {', '.join(skip)} skipped - not built at City Hall level {_sm.city_hall_level()}")
                need = [r for r in need if r["unit"] not in skip]
        except Exception:
            pass
        for r in need:
            if r["state"] == "done":                         # v408: "Completed" - the troops wait in the bubble over the
                try:                                         # building; the row tap only moves the camera there, so the
                    if open_panel(g, sleep) is not None and tap_row(      # training window never opened (30 Nov, infantry)
                            g, sleep, "train", match=lambda q, u=r["unit"]: unit_of(q["name"]) == u):
                        sleep(3.0)
                        import smart as _sm2
                        spots = sorted(_sm2.troop_bubbles(g.screenshot()), key=lambda p: abs(p[0] - 0.5) + abs(p[1] - 0.45))
                        if spots:
                            g.click_rel(*spots[0]); sleep(2.5)
                            log(f"    train: {r['unit']}: finished troops collected from the bubble over the building")
                        else:
                            log(f"    ! train: {r['unit']} is 'Completed' but its bubble was not seen")
                            _shot(g, f"qm_done_nobubble_{r['unit']}.png")
                        _sm2.recover_screen(g)
                except Exception as e:
                    log(f"    (collecting finished {r['unit']} failed: {e!r})")
            res = train_unit(g, sleep, r["unit"], tiers.get(r["unit"], 4))
            if res == "no_res":
                TRAIN_NORES["at"] = time.time()
                TRAIN_NORES["until"] = time.time() + TRAIN_NORES_WAIT
                log(f"  train: not enough resources - the other troops are skipped, moving to the next task "
                    f"(training tried again in {TRAIN_NORES_WAIT // 60} min)")
                break
            if res:
                TRAIN_NORES["until"] = 0
                did.append("train " + r["unit"])
    h = qm["heal"]
    if heal and h and h["state"] == "done":               # "Troop Healed - Completed": tapping it collects them
        if tap_row(g, sleep, "heal"):
            did.append("healed troops collected")
            smart.recover_screen(g)
    elif heal and h and (h.get("wounded") is None or h["wounded"] > 0) and h["state"] in ("idle", "unknown"):
        if heal_now(g, sleep):
            did.append("heal")
    if build and qm["build"] and any(r["state"] in ("idle", "done") for r in qm["build"]):
        smart.build_upgrade(g, sleep, mode=build_mode, speedups=build_speedups)
        did.append("build")
    if research and qm["research"] and qm["research"][0]["state"] in ("idle", "done"):
        smart.research(g, sleep, focus=focus, speedups=research_speedups)
        did.append("research")
    d = qm["donate"]
    if donate and d and d.get("chances") is not None and d["chances"] >= int(donate_min or 1):
        smart.alliance_tech(g, sleep, max_donations=d["chances"])
        did.append(f"donate ({d['chances']})")
    m = qm["materials"]
    if materials and m and (m.get("producible") or 0) > 0:
        n = produce_materials(g, sleep, kinds=tuple(mat_kinds or ()), slots=m.get("producible") or 1)
        if n:
            did.append(f"materials {n}")
    if scout:
        idle = [r for r in qm["scout"] if r["state"] in ("idle", "done")]
        for r in idle[:3]:
            if not send_scout(g, sleep, r["name"]):
                break
            did.append("scout " + r["name"][-1:])
    log("  queue_manager: " + (", ".join(did) if did else "nothing to do - every queue is busy or switched off"))
    LAST["quiet"] = not did                                  # v689: nothing to do -> no new read until a timer ends
    if did:
        try:
            scan(g, sleep)                       # fresh timers for the dashboard
        except Exception:
            pass
    smart.recover_screen(g)
    return True


def hex_buttons(g, img=None):
    """v206: the light-blue hexagon buttons under a selected building (left to right) -> [(x, y)] relative.
    Measured on the owner's screenshot of the Scout Camp (26-11): Info on the left, Explore (telescope) on the right."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (85, 10, 200), (105, 120, 255))
    m[:int(0.55 * h)] = 0
    m[:, :int(0.2 * w)] = 0
    m[:, int(0.8 * w):] = 0
    n, _l, st, _c = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if a > (0.02 * w) ** 2 and 0.04 * w < bw < 0.15 * w and 0.5 < bh / max(1, bw) * w / h < 4:
            out.append(((x + bw / 2) / w, (y + bh / 2) / h))
    return sorted(out)


def _scout_camp_by_row(g, sleep):
    """Scout row in the Queue Overview -> the game jumps to the Scout Camp -> the Explore (telescope) button."""
    if not tap_row(g, sleep, "scout", prefer_idle=True):
        return None
    import smart
    txt = ""
    for _w in range(3):                                     # v245: the camera can take a few seconds on a slow game
        sleep(2.5)
        img = g.screenshot()
        try:                                                # v242: only when the game really shows the Scout Camp
            hh, ww = img.shape[:2]
            txt = " ".join(smart._ocr_lines(img[int(0.1 * hh):int(0.6 * hh), int(0.2 * ww):int(0.8 * ww)], "qm_scout_title.png", 1.8)).lower()
        except Exception:
            txt = ""
        if "scout" in txt:
            break
    if "scout" not in txt:
        log(f"    scout: the queue row did not show the Scout Camp ({txt[:50]!r})")
        smart._save_failure(g, "scout_row", note="the row did not open the Scout Camp")
        return None
    btns = hex_buttons(g, img)
    if len(btns) >= 2:
        return btns[-1]
    spot = glowing_button(g, img)
    return spot


def send_scout(g, sleep, name):
    """Idle scout -> Scout Camp -> its glowing button (Explore) -> the window's Explore/Send button.
    The Queue Overview rows of idle scouts do not move the camera (tested 25-11), so the camp is found by name."""
    import smart
    from common import close_gem_dialogs
    spot = None
    try:
        spot = _scout_camp_by_row(g, sleep)                  # v206: the queue row takes the game to the camp
    except Exception as e:
        log(f"    ! scout: queue row: {e!r}")
    if spot:
        g.click_rel(*spot); sleep(2.5)
        log("    scout: Scout Camp reached from the queue row - Explore pressed")
        return _scout_send_window(g, sleep, name)
    import daily_counts
    if daily_counts.reached("scout", "scouts sent"):      # v645 (owner): 10 a day by default
        return False
    smart.recover_screen(g)
    pt = smart.find_building(g, sleep, "scout_camp")
    if not pt:
        log("    ! scout: the Scout Camp was not found in this city")
        smart.recover_screen(g)
        return False
    g.click_rel(*pt); sleep(2)
    btns = hex_buttons(g)
    spot = btns[-1] if len(btns) >= 2 else glowing_button(g)
    if not spot:
        log("    ! scout: no Explore button under the Scout Camp")
        smart._save_failure(g, "scout_camp", note="no glowing button under the camp")
        smart.recover_screen(g)
        return False
    g.click_rel(*spot); sleep(2.5)
    return _scout_send_window(g, sleep, name)


def _scout_send_window(g, sleep, name):
    import smart
    from common import close_gem_dialogs
    sent = False
    for _ in range(2):
        img = g.screenshot()
        hit = None
        for x1, y1, x2, y2, t in smart._ocr_boxes(img, "qm_scout.png", 1.6):
            if norm(t) in ("explore", "send", "scout"):
                h, w = img.shape[:2]
                hit = ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h)
                break
        if not hit:
            break
        g.click_rel(*hit); sleep(2.5)
        sent = True
    close_gem_dialogs(g)
    if not sent:
        smart._save_failure(g, "scout_after", note="no Explore / Send button found")
    if sent:
        import daily_counts
        daily_counts.bump("scout")
    log(f"  scout: {name} " + ("sent to explore" if sent else "NOT sent (button not found)"))
    smart.recover_screen(g)
    return sent

# ------------------------------------------------------------------ v201: the route the game itself offers
# Tapping a row in the Queue Overview moves the camera to that building and selects it; the action the row is
# about (Train / Heal / Material Production) is the GLOWING round button under the building. Positions below are
# pixel offsets from the centre of the game picture, measured on the live game (25-11, window 941 wide); the
# game's UI scales with the window width.
def rel(g, dx, dy, img=None):
    if img is not None:
        h, w = img.shape[:2]
    else:
        w, h = g.w, g.h
    k = w / 941.0
    return 0.5 + dx * k / w, 0.5 + dy * k / h


BTN_DX = (-59, -33, 0, 35, 58, 103)      # round buttons under a selected building
BTN_DY = 59


def glowing_button(g, img=None):
    """The highlighted (orange ring) round button under the selected building -> (x, y) relative, or None."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    ring = cv2.inRange(hsv, (8, 110, 190), (34, 255, 255))
    best, score = None, 0.0
    k = w / 941.0
    r = int(34 * k)
    for dx in BTN_DX:
        x, y = rel(g, dx, BTN_DY, img)
        cx, cy = int(x * w), int(y * h)
        box = ring[max(0, cy - r):cy + r, max(0, cx - r):cx + r]
        if box.size == 0:
            continue
        sc = float(box.mean()) / 255.0
        if sc > score:
            best, score = (x, y), sc
    return best if score > 0.06 else None


def menu_buttons(g, img=None):
    """v444: the white six-sided buttons under a selected building (Info, Upgrade, Train...) -> [(x, y)] left to right."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    k = w / 941.0
    _x, yr = rel(g, 0, BTN_DY, img)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, 200), (180, 60, 255))
    n, _lab, st, ce = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        bw, bh = st[i][2], st[i][3]
        if 40 * k <= bw <= 70 * k and 44 * k <= bh <= 74 * k and abs(ce[i][1] / h - yr) < 0.07 and 0.25 < ce[i][0] / w < 0.80:
            out.append((float(ce[i][0]) / w, float(ce[i][1]) / h))
    return sorted(out)


def big_menu_row(img):
    """v667/v670: a selected building's six-sided buttons when the city camera is close - white-rimmed, 80-190 px
    wide, two or more side by side at even steps in the lower half -> their centres left to right, or None.
    The row counts only when one of its buttons is the green Upgrade: the menu of a road or a decoration
    (Info / Move / Store) has none and is never pressed."""
    import cv2
    h, w = img.shape[:2]
    k = w / 941.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, 200), (180, 60, 255))
    n, _lab, st, _ce = cv2.connectedComponentsWithStats(m)
    c = []
    for i in range(1, n):
        x, y, bw, bh, ar = st[i]
        if 78 * k <= bw <= 190 * k and 60 * k <= bh <= 190 * k and 0.19 < (x + bw / 2) / w < 0.88 and (y + bh / 2) / h > 0.52:
            c.append((int(x), int(y), int(bw), int(bh)))
    best = []
    for a in c:
        row = sorted(b for b in c if abs((b[1] + b[3]) - (a[1] + a[3])) < 0.05 * h and 0.74 < b[2] / a[2] < 1.36)
        while len(row) >= 2:                         # neighbours stand 1.0 - 1.7 button widths apart
            gaps = [(row[i + 1][0] + row[i + 1][2] / 2) - (row[i][0] + row[i][2] / 2) for i in range(len(row) - 1)]
            bad = next((i for i, d in enumerate(gaps) if not 1.0 * a[2] <= d <= 1.7 * a[2]), None)
            if bad is None:
                break
            row = row[:bad + 1] if bad + 1 >= len(row) - bad - 1 else row[bad + 1:]
        if len(row) > len(best):
            best = row
    if len(best) < 2:
        return None
    side = sorted(b[2] for b in best)[len(best) // 2]   # a bubble above a button makes its box taller: the buttons
    bots = sorted(b[1] + b[3] for b in best)            # share their lower edge (also when the screen cuts them)
    bot = bots[len(bots) // 2]
    green = cv2.inRange(hsv, (48, 100, 100), (75, 255, 255))
    if not any(green[b[1]:b[1] + b[3], b[0]:b[0] + b[2]].mean() / 255 > 0.12 for b in best):
        return None                                  # no green Upgrade in the row: not a building's menu
    cy = min((bot - side / 2) / h, 0.975)
    return [((b[0] + b[2] / 2) / w, cy) for b in best]


def press_row_action(g, sleep, section, match=None, words=None):
    """Queue Overview row -> the building -> its glowing action button. True when a window opened."""
    if not tap_row(g, sleep, section, words=words, match=match):
        return False
    spot = None
    selected = False
    for _w in range(5):                      # v246: wait for the slow camera; the glowing button appears when it stops
        sleep(1.5)
        img = g.screenshot()
        if _w == 2 and not selected and not big_menu_row(img) and not menu_buttons(g, img):
            # v684 (Crownss, 7 Dec): the row tap only moved the camera - the building was not selected, no buttons.
            # The old blind tap below then hit the building (or the kingdom-history scroll beside it) and the window
            # never opened: 2-3 full tries (panel, drags, tap) per troop. Select the building in the centre once.
            selected = True
            g.click_rel(0.50, 0.46)
            log("    queue_manager: no menu under the building - tapping the building to select it")
            continue
        big = big_menu_row(img) if _w >= 1 else None
        if big:
            # v667 (Crownss, 7 Dec): with the city camera close, a selected building's buttons are about twice their
            # size and sit lower (even half below the screen): the fixed places missed them, a resource bubble was
            # taken for a button and no training window opened in any building. The big row is read by itself -
            # the action is its right-most button.
            spot = big[-1]
            log(f"    queue_manager: the city camera is close - {len(big)} large menu button(s), pressing the right-most "
                f"at {spot[0]:.3f},{spot[1]:.3f}")
            break
        spot = glowing_button(g, img)
        if spot and not (selected or menu_buttons(g, img)):   # v684: an orange glow with no menu under the building is
            spot = None                                         # its wood / a bubble, not a lit button
        if spot:
            break
    if not spot:                             # v444: no glowing ring (HJDF: Info / Upgrade / Train, none lit) - the old
        btns = menu_buttons(g, img)          # fixed spot fell BETWEEN two buttons. The action is the right-most one.
        if btns:
            spot = btns[-1]
            log(f"    queue_manager: no glowing button - pressing the right-most of {len(btns)} menu button(s)")
    if not spot and not selected:            # v684: no menu and the building was never selected - no blind tap
        log("    queue_manager: no menu under the building - nothing pressed")
        return False
    spot = spot or rel(g, 35, BTN_DY, img)
    g.click_rel(*spot)
    sleep(2.5)
    return True


def window_title(g, img=None):
    """Text of the title bar of an open game window ('ARCHER TRAINING', 'UNIT HEALING', 'MATERIAL PRODUCTION')."""
    import smart
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    x0, y0 = rel(g, -170, -155, img)
    x1, y1 = rel(g, 170, -125, img)
    crop = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    return " ".join(smart._ocr_lines(crop, "qm_title.png", scale=2.5)).lower()


def window_open(g, words, img=None):
    """A game window is open: its title has one of `words`, or (title unreadable) the city behind it is dimmed."""
    import numpy as np
    img = g.screenshot() if img is None else img
    t = window_title(g, img)
    if any(w_ in t for w_ in words):
        return True
    if t.strip():
        return False
    h, w = img.shape[:2]
    corners = [img[int(.80 * h):int(.95 * h), int(.02 * w):int(.12 * w)], img[int(.80 * h):int(.95 * h), int(.88 * w):int(.98 * w)]]
    dark = float(np.mean([c.mean() for c in corners]))
    return dark < 45


def close_window(g, sleep):
    g.click_rel(*rel(g, 231, -142)); sleep(1.5)


TIER_DX = {1: -6, 2: 46, 3: 98, 4: 150, 5: 200}
TRAIN_NORES = {"at": 0, "until": 0}      # v314: when training failed for lack of resources
TRAIN_NORES_WAIT = 60 * 60


def _shot(g, name):
    try:
        import cv2, os
        from common import BASE
        cv2.imwrite(os.path.join(BASE, "claude_out", name), g.screenshot())
    except Exception:
        pass


def train_unit(g, sleep, unit, tier=4):
    """Unit Training row (infantry / archer / cavalry / siege) -> Train -> tier -> TRAIN (never INSTANT)."""
    from common import close_gem_dialogs
    import smart
    for attempt in range(2):                 # the first tap after the camera moved is sometimes swallowed
        if not press_row_action(g, sleep, "train", match=lambda r: unit_of(r["name"]) == unit):
            log(f"    train: the {unit} row was not found")
            return False
        if window_open(g, ("training", "train")):
            break
        _shot(g, f"qm_train_fail_{unit}.png")                 # v385: what the tap really opened
        log(f"    ! train: {unit}: the training window did not open (title '{window_title(g)[:40]}')"
            + (" - trying once more" if attempt == 0 else ""))
        smart.recover_screen(g)
    else:
        return False
    try:
        tier = max(1, min(5, int(tier)))
    except Exception:
        tier = 4
    try:                                     # v386: a tier not researched yet has a gray portrait (W85: tier IV
        import cv2                           # Chu-Ko-Nu locked -> "You must first research" -> nothing trained)
        img = g.screenshot(); hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV); H, W = img.shape[:2]
        def _open(t):
            x, y = rel(g, TIER_DX[t], -94, img); x, y = int(x * W), int(y * H)
            return hsv[max(0, y - 12):y + 12, max(0, x - 12):x + 12, 1].mean() > 40
        best = next((t for t in range(tier, 0, -1) if _open(t)), None)
        if best is None:
            log(f"    ! train: {unit}: no unlocked tier seen - closing"); _shot(g, f"qm_train_tiers_{unit}.png")
            close_window(g, sleep); return False
        if best != tier:
            log(f"    train: {unit}: tier {tier} is not researched yet - training tier {best}")
        tier = best
    except Exception as e:
        log(f"    train: tier check failed ({e})")
    g.click_rel(*rel(g, TIER_DX[tier], -94)); sleep(1.5)
    g.click_rel(*rel(g, 175, 118)); sleep(3)               # TRAIN (the blue button on the right)
    if close_gem_dialogs(g):
        log(f"    ! train: {unit}: the game asked for gems - answered NO")
        close_window(g, sleep)
        return "no_res"                                      # v314: gems asked = not enough resources
    t2 = window_title(g)
    if "training" in t2:
        _shot(g, f"qm_train_nores_{unit}.png")
        log(f"    ! train: {unit}: the window is still open (not enough resources?) - closing")
        close_window(g, sleep)
        return "no_res"
    log(f"  train: {unit} tier {tier} started")
    return True


def heal_now(g, sleep):
    """Unit Healing row -> hospital -> Heal -> HEAL with resources (never INSTANT)."""
    from common import close_gem_dialogs
    if not press_row_action(g, sleep, "heal"):
        return False
    if not window_open(g, ("heal",)):
        log(f"    ! heal: the healing window did not open (title '{window_title(g)[:40]}')")
        import smart
        smart.recover_screen(g)
        return False
    g.click_rel(*rel(g, 159, 113)); sleep(3)               # HEAL (blue, right)
    if close_gem_dialogs(g):
        log("    ! heal: the game asked for gems - answered NO")
        close_window(g, sleep)
        return False
    if "heal" in window_title(g):
        log("    - heal: nothing to heal or not enough resources - closing")
        close_window(g, sleep)
        return False
    log("  heal: healing started with resources")
    return True


MAT_DX = {"leather": 64, "ore": 111, "ebony": 158, "bone": 205}


def produce_materials(g, sleep, kinds=("leather", "ore", "ebony", "bone"), slots=5):
    """Material Production row -> blacksmith -> Material Production -> add materials to the free slots."""
    from common import close_gem_dialogs
    kinds = [k for k in (kinds or ()) if k in MAT_DX] or list(MAT_DX)
    import smart
    opened = press_row_action(g, sleep, "materials") and window_open(g, ("material", "production"))
    if not opened:                                           # v359: the Blacksmith by its picture - it looks the
        log(f"    materials: queue card did not open production (title '{window_title(g)[:40]}') - "   # same in every
            "finding the Blacksmith by its picture")                                                 # civilization
        smart.recover_screen(g)
        try:
            smart._city_reset(g, sleep)
            smart.building_by_picture(g, sleep, "blacksmith",
                                      verify=lambda x, y: smart._mat_try(g, sleep, x, y, need_name=False))
        except Exception as e:
            log(f"    (blacksmith by picture failed: {e!r})")
        opened = window_open(g, ("material", "production"))
    if not opened:
        log(f"    ! materials: the production window did not open (title '{window_title(g)[:40]}')")
        smart.recover_screen(g)
        return 0
    added = 0
    for i in range(max(0, min(5, int(slots or 0)))):
        g.click_rel(*rel(g, MAT_DX[kinds[i % len(kinds)]], -66)); sleep(1.6)
        if close_gem_dialogs(g):
            log("    ! materials: the game asked for gems - answered NO")
            break
        added += 1
    close_window(g, sleep)
    log(f"  materials: {added} production(s) queued ({', '.join(kinds[j % len(kinds)] for j in range(added)) or '-'})")
    return added
