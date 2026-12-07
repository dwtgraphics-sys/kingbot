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
    st[who] = {"at": time.strftime("%Y-%m-%d %H:%M"), "ranks": ranks,
               "total": total, "page": text[:800], "applications": apps}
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
