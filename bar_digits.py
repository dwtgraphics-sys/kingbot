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


def _prep(bar):
    import cv2
    big = cv2.resize(bar, (bar.shape[1] * S, bar.shape[0] * S), interpolation=cv2.INTER_CUBIC)
    mn = big.min(axis=2)
    m = (mn > 170).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    H, W = m.shape
    for i in range(1, n):                       # the light panel around the bar touches the edge - text never does
        x, y, w, h, _a = st[i]
        if x == 0 or y == 0 or x + w >= W or y + h >= H:
            m[lab == i] = 0
    return m, mn.astype(np.float32)


def _colons(m):
    import cv2
    n, lab, st, ce = cv2.connectedComponentsWithStats(m, connectivity=8)
    xs = sorted((x + w / 2) for x, y, w, h, a in st[1:] if 3 <= w <= 9 and 3 <= h <= 9 and 8 <= a <= 70
                and x > m.shape[1] * 0.35)
    g = []
    for x in xs:
        if g and x - g[-1][-1] < 5:
            g[-1].append(x)
        else:
            g.append([x])
    return [float(np.mean(v)) for v in g]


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


def read_seconds(bar):
    """bar: BGR picture of one timer bar at the game's own size. -> (seconds, text, worst_score) or None."""
    try:
        m, gray = _prep(bar)
        cs = _colons(m)
        if len(cs) < 2:
            return None
        c1, c2 = cs[-2], cs[-1]
        if not 38 <= c2 - c1 <= 54:
            return None
        got = []
        for xa, xb in ((c1 - 44, c1 - 4), (c1 + 4, c2 - 4), (c2 + 4, min(m.shape[1], c2 + 50))):
            p = _pair(m, gray, xa, xb)
            if p is None:
                return None
            got += p
        t = "".join(d for d, _ in got)
        worst = min(sc for _, sc in got)
        hh, mm, ss = int(t[:2]), int(t[2:4]), int(t[4:])
        if mm > 59 or ss > 59 or hh > 23 and False:
            return None
        days = _days(m, gray, c1 - 44)
        return days * 86400 + hh * 3600 + mm * 60 + ss, (f"{days} d " if days else "") + f"{t[:2]}:{t[2:4]}:{t[4:]}", worst
    except Exception:
        return None
