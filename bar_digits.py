# -*- coding: utf-8 -*-
"""v429: the bot's own reader for the tiny timers on the Queue Overview bars ("Training 06:25:05",
"Training 1 d 02:45:52"). Windows OCR read only 2 of 30 such bars; this one compares every digit with labelled
samples of the game's own font (bar_digits.npz) - 137 of 138 digits right on bars it had never seen."""
import os
import numpy as np

S, GW, GH = 4, 14, 22
_DATA = {"X": None, "y": None}


def _load():
    if _DATA["X"] is None:
        d = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_templates", "bar_digits.npz"))
        X = d["X"].astype(np.float32)
        X = X - X.mean(axis=(1, 2), keepdims=True)
        X /= (np.sqrt((X * X).sum(axis=(1, 2), keepdims=True)) + 1e-6)
        _DATA["X"], _DATA["y"] = X, d["y"]
    return _DATA["X"], _DATA["y"]


def _prep(bar, thr=170):
    import cv2
    big = cv2.resize(bar, (bar.shape[1] * S, bar.shape[0] * S), interpolation=cv2.INTER_CUBIC)
    mn = big.min(axis=2)
    m = (mn > thr).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    H, W = m.shape
    for i in range(1, n):                       # the light panel around the bar touches the edge - text never does
        x, y, w, h, _a = st[i]
        if x == 0 or y == 0 or x + w >= W or y + h >= H:
            m[lab == i] = 0
    return m, mn.astype(np.float32)


def _colons(m):
    """x of every colon: two small dots one above the other (stray specks of grey words are single dots)."""
    import cv2
    n, lab, st, ce = cv2.connectedComponentsWithStats(m, connectivity=8)
    dots = sorted((x + w / 2, y + h / 2) for x, y, w, h, a in st[1:] if 2 <= w <= 14 and 2 <= h <= 14 and 4 <= a <= 160)
    g = []
    for x, y in dots:
        if g and x - g[-1][-1][0] < 5:
            g[-1].append((x, y))
        else:
            g.append([(x, y)])
    strict = [float(np.mean([p[0] for p in v])) for v in g
              if len(v) >= 2 and max(p[1] for p in v) - min(p[1] for p in v) >= 6]
    loose = [float(np.mean([p[0] for p in v])) for v in g if v[0][0] > m.shape[1] * 0.35 and len(v) <= 3]
    return strict, loose


def _glyph(mask, gray):
    import cv2
    ys, xs = np.where(mask > 0)
    if len(xs) < 6:
        return None
    gg = gray[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    gg = cv2.resize(gg, (GW, GH), interpolation=cv2.INTER_AREA)
    return (gg - gg.min()) / (gg.max() - gg.min() + 1e-6)


def _classify(g):
    X, y = _load()
    a = g - g.mean()
    a = a / (np.sqrt((a * a).sum()) + 1e-6)
    sc = (X * a).sum(axis=(1, 2))
    i = int(np.argmax(sc))
    return str(y[i]), float(sc[i])


def _pair(m, gray, xa, xb):
    xa, xb = int(round(xa)), int(round(xb))
    if xa < 0 or xb > m.shape[1]:
        return None
    reg, gr = m[:, xa:xb], gray[:, xa:xb]
    col = reg.sum(axis=0)
    xs = np.where(col > 0)[0]
    if len(xs) < 8:
        return None
    l, r = int(xs.min()), int(xs.max()) + 1
    w = r - l
    if w < 16:
        return None
    lo, hi = l + int(w * 0.35), l + int(w * 0.65)
    cut = lo + int(np.argmin(col[lo:hi + 1]))
    out = []
    for a, b in ((l, cut), (cut, r)):
        g = _glyph(reg[:, a:b], gr[:, a:b])
        if g is None:
            return None
        out.append(_classify(g))
    return out


def _days(m, gray, hh_left):
    """'1 d' before the hours: a short group of glyphs between two gaps. -> days (0 when there is none)."""
    col = m.sum(axis=0)
    x = int(hh_left)
    while x > 0 and col[x] == 0:                # the gap before the hours
        x -= 1
    end = x + 1
    gaps, run = 0, 0
    start = end
    while x > 0:                                # walk left over one group (inner gaps < 14 columns)
        if col[x] == 0:
            run += 1
            if run >= 14:
                break
        else:
            run = 0
            start = x
        x -= 1
    if not (10 <= end - start <= 52) or x <= 0:
        return 0                                # "Training" itself (long) or nothing
    reg, gr = m[:, start:end], gray[:, start:end]
    c2 = reg.sum(axis=0)
    parts, a = [], None
    for i, v in enumerate(list(c2) + [0]):
        if v and a is None:
            a = i
        elif not v and a is not None:
            parts.append((a, i)); a = None
    if len(parts) < 2:
        return 0
    digs = ""
    for a, b in parts[:-1]:                     # the last glyph is the letter d
        g = _glyph(reg[:, a:b], gr[:, a:b])
        if g is None:
            return 0
        d, sc = _classify(g)
        digs += d
    try:
        return int(digs)
    except Exception:
        return 0


def read_seconds(bar, thr=170, days=True):
    """bar: BGR picture of one timer bar at the game's own size. -> (seconds, text, worst_score) or None.
    v436: thr = brightness of the text (dim grey timers need a lower one); days=False for timers that never show days."""
    try:
        m, gray = _prep(bar, thr)
        cs = _colons(m)
        strict, loose = cs
        pairs = [(a, b) for a in strict for b in strict if 36 <= b - a <= 64]
        if not pairs:                             # a dot merged with a digit: one strict colon + one loose, or two loose
            pairs = [(a, b) for a in sorted(set(strict + loose)) for b in sorted(set(strict + loose))
                     if 36 <= b - a <= 64 and (a in strict or b in strict)]
        if not pairs:
            pairs = [(loose[i], loose[i + 1]) for i in range(len(loose) - 1) if 36 <= loose[i + 1] - loose[i] <= 64][-1:]
        if not pairs:
            return None
        c1, c2 = pairs[-1]
        d = c2 - c1                               # v430: windows follow the colon distance (other bar sizes too)
        got = []
        for xa, xb in ((c1 - d + 2, c1 - 3), (c1 + 3, c2 - 3), (c2 + 3, min(m.shape[1], c2 + d + 4))):
            p = _pair(m, gray, xa, xb)
            if p is None:
                return None
            got += p
        t = "".join(d for d, _ in got)
        worst = min(sc for _, sc in got)
        hh, mm, ss = int(t[:2]), int(t[2:4]), int(t[4:])
        if mm > 59 or ss > 59 or hh > 23 and False:
            return None
        days = _days(m, gray, c1 - d + 2) if days else 0
        return days * 86400 + hh * 3600 + mm * 60 + ss, (f"{days} d " if days else "") + f"{t[:2]}:{t[2:4]}:{t[4:]}", worst
    except Exception:
        return None


def read_text(crop, min_score=0.70, thr=170):
    """v430: a short white number text such as '1,500/1,500' or '12,726' -> '1500/1500' / '12726' (digits by the
    game-font samples; small marks low on the line are commas, other thin marks are the slash). None if unsure."""
    try:
        import cv2
        m, gray = _prep(crop, thr)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        comps = sorted((int(st[i][0]), int(st[i][1]), int(st[i][2]), int(st[i][3]), int(st[i][4]), i) for i in range(1, n)
                       if st[i][4] >= 5)
        if not comps:
            return None
        hmax = max(c[3] for c in comps)
        out, worst = "", 1.0
        for x, y, w, h, a, i in comps:
            slash = h >= 0.6 * hmax and w <= 0.45 * hmax and a <= 0.44 * w * h     # v433: thin slanted stroke
            if slash:
                if not out.endswith("/"):
                    out += "/"
            elif h >= 0.78 * hmax and w >= 0.25 * hmax:
                g = _glyph((lab[:, x:x + w] == i).astype(np.uint8), gray[:, x:x + w])
                if g is None:
                    return None
                dch, sc = _classify(g)
                worst = min(worst, sc)
                out += dch
            elif h <= 0.55 * hmax and y + h >= max(c[1] + c[3] for c in comps) - 0.2 * hmax and y > min(c[1] for c in comps) + 0.5 * hmax:
                continue                                 # comma / full stop
            elif not out.endswith("/"):
                out += "/"                               # the slash (often broken into thin pieces)
        out = out.strip("/")
        return (out, worst) if out and worst >= min_score else None
    except Exception:
        return None


def read_xy(crop, min_score=0.60, thr=None):
    """v435: the small grey map coordinates 'X:89 Y:87' under an army's target -> (89, 87) or None.
    The text is too dim for the fixed threshold, so Otsu splits it from the panel; digits are the tall marks
    after each colon (the tall mark right before the second colon is the letter Y)."""
    try:
        import cv2
        big = cv2.resize(crop, (crop.shape[1] * S, crop.shape[0] * S), interpolation=cv2.INTER_CUBIC)
        mn = big.min(axis=2)
        t, _ = cv2.threshold(mn, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        for th in ((t,) if thr is None else (thr,)):
            pass
        m = (mn > th).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        H, W = m.shape
        cs = [(int(st[i][0]), int(st[i][1]), int(st[i][2]), int(st[i][3]), i) for i in range(1, n)
              if st[i][4] >= 8 and st[i][0] > 0 and st[i][1] > 0 and st[i][0] + st[i][2] < W and st[i][1] + st[i][3] < H
              and st[i][2] < 0.4 * W]
        if not cs:
            return None
        hmax = max(c[3] for c in cs)
        tall = sorted(c for c in cs if c[3] >= 0.7 * hmax)
        dots = sorted(c for c in cs if c[3] <= 0.4 * hmax and c[2] <= 0.4 * hmax)
        cols = []
        for a in dots:
            for b in dots:
                if b[1] > a[1] + a[3] and abs((a[0] + a[2] / 2) - (b[0] + b[2] / 2)) <= 5:
                    cx = (a[0] + a[2] / 2 + b[0] + b[2] / 2) / 2
                    if not cols or cx - cols[-1] > 12:
                        cols.append(cx)
        if len(cols) != 2:
            return None
        before2 = [c for c in tall if c[0] + c[2] <= cols[1]]
        if not before2:
            return None
        ylet = before2[-1]
        gx = [c for c in tall if cols[0] < c[0] and c[0] + c[2] <= ylet[0]]
        gy = [c for c in tall if c[0] > cols[1]]
        if not (1 <= len(gx) <= 4 and 1 <= len(gy) <= 4):
            return None
        vals = []
        for grp in (gx, gy):
            sdig = ""
            for x, y, w, h, i in grp:
                g = _glyph((lab[:, x:x + w] == i).astype(np.uint8), mn[:, x:x + w].astype(np.float32))
                if g is None:
                    return None
                d, sc = _classify(g)
                if sc < min_score:
                    return None
                sdig += d
            vals.append(int(sdig))
        return vals[0], vals[1]
    except Exception:
        return None


def read_xy_any(crop):
    """v436: read_xy with Otsu first, then fixed thresholds (coordinates drawn over a light picture)."""
    for th in (None, 200, 180, 160, 220):
        r = read_xy(crop, thr=th)
        if r:
            return r
    return None
