"""v697 (owner, 7 Dec: 'start with the Leader command whose idea is clear'): Leader - Members, step 1 (read only).

Opens the Alliance window (O), finds the Members page and reads what it shows: the rank groups (R5 ... R1) with
their counts and any pending applications. Nothing is pressed except opening pages (no Accept / Reject / Kick).
Every page goes to the outbox as a picture (lm_*.jpg) so the next step - the Accept / Blocked lists - is built on
what the game really shows. The reading is kept in state/leader_members.json per character.
"""
import re
import time

from common import log, load_json, save_json, BASE
import os

STATE = os.path.join(BASE, "state", "leader_members.json")


def _words(g, img, name):
    import smart
    try:
        return smart._ocr_boxes(img, name, 1.5)
    except Exception:
        return []


def _press_word(g, sleep, bx, img, *keys):
    hh, ww = img.shape[:2]
    for b in bx:
        t = str(b[4]).strip().lower()
        if any(k == t or (len(k) > 5 and k in t) for k in keys):
            x, y = ((b[0] + b[2]) / 2) / ww, ((b[1] + b[3]) / 2) / hh
            g.click_rel(x, y); sleep(2.5)
            return (x, y)
    return None


def run(g, sleep, only_char="", **_):
    import smart
    try:
        import health_link
        who = health_link.char() or "default"
    except Exception:
        who = "default"
    if only_char and str(only_char).lower() not in str(who).lower():
        log(f"  - leader_members: meant for {only_char}, the game is on {who} - nothing done")
        return True
    smart.recover_screen(g)
    if not smart._ally_open(g, sleep):
        return "retry"
    img = g.screenshot()
    smart.send_debug_frame("lm_ally", img, gap=0)
    bx = _words(g, img, "lm_ally.png")
    log("  leader_members: Alliance window reads: " + " | ".join(str(b[4]) for b in bx)[:300])
    # The Members page is the second tab on the window's left edge (the people icon, under the alliance shield);
    # 'Members: 56/63' on the banner is only a label (7 Dec: tapping it opened nothing).
    hh, ww = img.shape[:2]
    tab = (0.5 - 0.303 * (hh / ww) / (710 / 946), 0.428)  # 0.197, 0.428 on the 946x710 window
    g.click_rel(*tab); sleep(3)
    page = g.screenshot()
    smart.send_debug_frame("lm_members", page, gap=0)
    pb = _words(g, page, "lm_members.png")
    text = " | ".join(str(b[4]) for b in pb)
    log("  leader_members: Members page reads: " + text[:400])
    # 7 Dec (Crownss): rows 'Rank 4 (Officer) 0/12', 'Rank 3 1', 'Rank 2 3', 'Rank 1 51' - the count stands at the
    # right end of the same row. The leader (R5) is the gold banner above them.
    H, W = page.shape[:2]
    ranks = {}
    for b in pb:
        m = re.search(r"rank\s*([1-4])", str(b[4]), re.I)
        if not m:
            continue
        cy = (b[1] + b[3]) / 2
        nums = [x for x in pb if abs((x[1] + x[3]) / 2 - cy) < 0.025 * H and x[0] > 0.60 * W
                and re.fullmatch(r"\d{1,3}(\s*/\s*\d{1,3})?", str(x[4]).strip())]
        if nums:
            ranks["R" + m.group(1)] = str(nums[0][4]).replace(" ", "")
    total = None
    try:
        total = sum(int(v.split("/")[0]) for v in ranks.values()) + 1    # + the leader
    except Exception:
        pass
    members, my_rank = [], ""
    try:                                                     # v719 Phase 4 step 2: the member table
        members = read_table(g, sleep, pb, page)
        my_rank = _my_rank(members)
    except Exception as e:
        log(f"  ! leader_members: member table not read: {e!r}")
    apps = None
    # the blue list button at the right end of the leader's banner (a tick on a list) - the applications page
    btn = (0.5 + 0.252 * (H / W) / (710 / 946), 0.352)
    g.click_rel(*btn); sleep(2.5)
    if True:
        ap = g.screenshot()
        smart.send_debug_frame("lm_apps", ap, gap=0)
        at = " | ".join(str(b[4]) for b in _words(g, ap, "lm_apps.png"))
        log("  leader_members: Applications page reads: " + at[:400])
        apps = at[:600]
    st = load_json(STATE, {}) or {}
    lists = _lists()
    st[who] = {"at": time.strftime("%Y-%m-%d %H:%M"), "ranks": ranks,
               "total": total, "page": text[:800], "applications": apps,
               "table": members[:120], "my_rank": my_rank, "can_manage": my_rank in ("R4", "R5"),
               "app_marks": _mark_apps(apps, lists)}
    save_json(STATE, st)
    try:                                                     # v711 Phase 2: the dashboard's Members card
        import control
        control.CITY["members"] = dict(st[who], char=who)
    except Exception:
        pass
    log(f"  leader_members: read - members {total or '?'} (leader + ranks), ranks {ranks or '?'}"
        + (", applications page read" if apps else ", no applications page found"))
    smart._ally_close(g, sleep)
    return True


# ---------------- v719 Phase 4: step 2 - member table, accept / blocked lists (read and mark only) ----------------
# The table: each rank group is opened by its own 'Rank N' words (read on the page, never a fixed spot), the member
# cards under it are read (name, power, last seen), and the list is moved with the mouse wheel - at most
# WHEEL_MAX turns per group, stopped as soon as the page does not change - then turned back and the group closed
# by the same words. The player ID is on each member's own profile and is not read (one tap per member).
# Rank change / kick / answering applications are NOT done: they wait for the owner to confirm the design, and
# then only for an account that is R4 / R5 (my_rank).
WHEEL_MAX = 6
LISTS = {"accept": [], "blocked": []}      # filled by bot.py from the leader_members task (accept_list / blocked_list)
SEEN_RX = re.compile(r"(online|\d+\s*(?:m|min|mins|minutes?|h|hrs?|hours?|d|days?)\s*ago|offline)", re.I)
POWER_RX = re.compile(r"(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?\s*[mk]\b)", re.I)
SKIP_WORDS = ("rank", "officer", "member", "power", "online", "ago", "leader", "alliance", "kill", "apply", "manage")


def _num(t):
    t = str(t).strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mk])", t)
    if m:
        return int(float(m.group(1)) * (1e6 if m.group(2) == "m" else 1e3))
    d = re.sub(r"\D", "", t)
    return int(d) if d else None


def _cards(bx, H, W, rank):
    """Member cards on one screen: words grouped in rows; a card = a name with a power number near it."""
    rows = []
    for b in sorted(bx, key=lambda b: (b[1] + b[3]) / 2):
        cy = (b[1] + b[3]) / 2
        if rows and abs(rows[-1]["y"] - cy) < 0.045 * H:
            rows[-1]["w"].append(b)
        else:
            rows.append({"y": cy, "w": [b]})
    out = []
    for r in rows:
        texts = [str(b[4]).strip() for b in r["w"] if str(b[4]).strip()]
        joined = " ".join(texts)
        pw = POWER_RX.search(joined)
        names = [t for t in texts if re.search(r"[A-Za-z\u0600-\u06FF\u4e00-\u9fff]{2,}", t)
                 and not any(k in t.lower() for k in SKIP_WORDS) and not POWER_RX.fullmatch(t)]
        if not pw or not names:
            continue
        seen = SEEN_RX.search(joined)
        out.append({"name": max(names, key=len)[:24], "rank": rank, "power": _num(pw.group(1)),
                    "seen": seen.group(1) if seen else "", "id": ""})
    return out


def _wheel(g, sleep, down=True):
    import pyautogui
    sx, sy = g.to_screen(0.55, 0.62)
    pyautogui.moveTo(sx, sy)
    pyautogui.scroll((-3 if down else 3) * 120)
    sleep(1.2)


def _rank_box(bx, n):
    for b in bx:
        if re.search(r"rank\s*%d\b" % n, str(b[4]), re.I):
            return b
    return None


def read_table(g, sleep, pb, page):
    """Open each rank group by its words, read its member cards, close it again. Returns the rows."""
    H, W = page.shape[:2]
    table, seen = [], set()
    for n in (4, 3, 2, 1):
        cur = g.screenshot()
        bx = _words(g, cur, "lm_tab.png")
        hb = _rank_box(bx, n)
        if not hb:
            continue
        hx, hy = ((hb[0] + hb[2]) / 2) / W, ((hb[1] + hb[3]) / 2) / H
        g.click_rel(hx, hy); sleep(2.5)
        turns, last = 0, None
        while True:
            img = g.screenshot()
            words = _words(g, img, f"lm_r{n}.png")
            sig = " ".join(str(b[4]) for b in words)
            if sig == last:
                break
            last = sig
            for c in _cards(words, H, W, "R%d" % n):
                key = (c["name"].lower(), c["power"])
                if key not in seen:
                    seen.add(key)
                    table.append(c)
            if turns >= WHEEL_MAX:
                break
            _wheel(g, sleep, True)
            turns += 1
        for _ in range(turns):
            _wheel(g, sleep, False)
        again = _rank_box(_words(g, g.screenshot(), "lm_tab2.png"), n)
        if again:                                           # close the group by its own words
            g.click_rel(((again[0] + again[2]) / 2) / W, ((again[1] + again[3]) / 2) / H); sleep(2)
        log(f"  leader_members: R{n} - {sum(1 for t in table if t['rank'] == 'R%d' % n)} member(s) read"
            + (f" ({turns} wheel turn(s))" if turns else ""))
    return table


def _my_rank(table):
    """This account's rank, when its governor name is in the table (R5 = the leader banner, not a group)."""
    try:
        import control
        me = str(((control.CITY.get("profile") or {}).get("name")) or "").strip().lower()
    except Exception:
        me = ""
    if not me:
        return ""
    for r in table:
        if r["name"].strip().lower() == me:
            return r["rank"]
    return "R5?"   # not in R1-R4: most likely the leader (the banner) - shown with a question mark


def _lists():
    return {k: [str(x).strip().lower() for x in (LISTS.get(k) or []) if str(x).strip()] for k in ("accept", "blocked")}


def _mark_apps(apps, lists):
    """Applicants found in the applications text, marked by the owner's lists (nothing is pressed)."""
    out = []
    low = str(apps or "").lower()
    for k in ("accept", "blocked"):
        for nm in lists.get(k) or []:
            if nm and nm in low:
                out.append({"name": nm, "list": k})
    return out
