# -*- coding: utf-8 -*-
"""v719 Phase 4 (from FanBot): reward activities, each its own routine in smart.SMART.

    quest_rewards       - main / side quest CLAIMs only (daily_objectives without the daily chests)
    vip_gem_supply      - the VIP window's free daily chest (vip_chests; the gem supply comes in it)
    lucerne_scrolls     - Lucerne Scrolls (season pass) rewards that are ready
    expedition_rewards  - Daily Expedition rewards (claim only; the medal store is not bought from)
    travelers_tales     - Traveler's Tales rewards / free tries
    chat_with_hero      - Chat With Hero (the daily chat and its reward)
    dispatch            - Dispatch: finished missions + Commendation chest; new missions only when switched on,
                          the rarities chosen in the dashboard

Rules (owner): only what is found on the screen is pressed - the way in is a picture the bot has
(templates/<name>_entry.png, recorded on this server) or the activity's own words read on the screen; inside the
window only buttons whose whole text is a claim word (CLAIM, CLAIM ALL, COLLECT, RECEIVE ...) and that carry no
number (a price). No list drags, no fixed spots, no ESC on a clear view, a 'spend gems' window is always NO
(Game.click_rel). No random timing. When the way in is not found the screen is sent once a day
(<name>_hud.jpg in the outbox) and the activity rests 12 hours.
Not urgent: v719 installs after the test server (vps-01-main) has run it for 20 minutes.
"""
import os
import re
import time

from common import BASE, BUILTIN_DIR, TEMPL_DIR, log, recover_screen, screen_is_clear, load_json, save_json

STATE_FILE = os.path.join(BASE, "state", "rewards_state.json")   # per character: {char: {routine: {...}}}
NEXT_AT = {}               # routine -> earliest next run (bot.py follows it)

CLAIM_WORDS = ("claim", "claim all", "collect", "collect all", "receive", "receive all", "get", "get all",
               "obtain", "free")
CLOSE_WORDS = ("tap to close", "tap anywhere", "tap to continue", "tap the screen", "click to close",
               "click anywhere", "continue")
NEVER = ("buy", "purchase", "recharge", "top up", "refresh", "upgrade", "speed", "gem", "delete", "unbind",
         "remove", "quit", "exit", "sign out", "log out", "decorat")

ACTS = {
    "lucerne_scrolls": {
        "label": "Lucerne Scrolls", "words": ("lucerne",), "title": ("lucerne", "scroll", "season", "challenge"),
        "tabs": ("rewards", "reward"), "extra": (),
    },
    "expedition_rewards": {
        "label": "Daily Expedition rewards", "words": ("expedition",), "title": ("expedition", "stage", "medal", "chapter"),
        "tabs": ("daily", "rewards"), "extra": (),
    },
    "travelers_tales": {
        "label": "Traveler's Tales", "words": ("traveler", "traveller", "tales"), "title": ("traveler", "traveller", "tales"),
        "tabs": (), "extra": (),
    },
    "chat_with_hero": {
        "label": "Chat With Hero", "words": ("chat with", "hero chat"), "title": ("chat", "hero", "favor", "affinity"),
        "tabs": (), "extra": ("chat",),
    },
    "dispatch": {
        "label": "Dispatch", "words": ("dispatch",), "title": ("dispatch", "mission", "commendation"),
        "tabs": (), "extra": (),
    },
}
RARITY_WORDS = {"common": ("common",), "elite": ("elite", "rare"), "epic": ("epic",), "legendary": ("legendary",)}


def _who():
    try:
        import daily_counts
        return daily_counts._who()
    except Exception:
        return "default"


def _st():
    d = load_json(STATE_FILE, {}) or {}
    e = d.get(_who())
    return e if isinstance(e, dict) else {}


def _note(name, **kw):
    """Last result per activity of this character, shown on the dashboard card (city.rewards)."""
    d = load_json(STATE_FILE, {}) or {}
    me = d.get(_who()) if isinstance(d.get(_who()), dict) else {}
    e = me.get(name) or {}
    e.update(kw)
    e["at"] = int(time.time())
    me[name] = e
    d[_who()] = me
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    except Exception:
        pass
    save_json(STATE_FILE, d)
    try:
        import control
        control.CITY.setdefault("rewards", {})[name] = e
    except Exception:
        pass


def _boxes(g, area=(0.0, 0.0, 1.0, 1.0), name="rw.png", img=None):
    """OCR word boxes in area, as (cx, cy, text) relative to the whole picture."""
    import smart
    img = g.screenshot() if img is None else img
    if img is None or getattr(img, "size", 0) == 0:
        return []
    h, w = img.shape[:2]
    x0, y0, x1, y1 = area
    sub = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    out = []
    for bx1, by1, bx2, by2, t in smart._ocr_boxes(sub, name, 1.8):
        out.append(((x0 * w + (bx1 + bx2) / 2) / w, (y0 * h + (by1 + by2) / 2) / h, str(t).strip()))
    return out


def _clean(t):
    return re.sub(r"[^a-z ]", "", t.lower()).strip()


def _is_word(t, words):
    """The box's whole text is one of words (no price digits, nothing on the never-list)."""
    low = t.lower()
    if re.search(r"\d", low) or any(n in low for n in NEVER):
        return False
    return _clean(t) in words


def _find_entry(g, name, cfg):
    """(x, y) of the way in: a recorded picture first, then the activity's words on the screen."""
    import smart
    for tpl in (name + "_entry", name + "_icon"):
        if not any(os.path.isfile(os.path.join(d, tpl + ".png")) for d in (TEMPL_DIR, BUILTIN_DIR)):
            continue
        try:
            hit = smart.find_icon(g, tpl, min_scale=0.3, max_scale=1.8, steps=16, threshold=0.78)
        except Exception:
            hit = None
        if hit:
            log(f"    {name}: way in found by its picture {tpl} at {hit[0]:.3f},{hit[1]:.3f}")
            return hit[0], hit[1]
    for x, y, t in _boxes(g, (0.0, 0.0, 1.0, 0.84), name=f"{name}_hud.png"):   # not the chat lines at the bottom
        low = t.lower()
        if any(wd in low for wd in cfg["words"]) and not any(n in low for n in NEVER):
            log(f"    {name}: way in found by its words '{t}' at {x:.3f},{y:.3f}")
            return x, y
    return None


def _window_open(g, cfg):
    if screen_is_clear(g):
        return False
    words = " ".join(t for *_p, t in _boxes(g, (0.05, 0.0, 0.95, 0.45), "rw_title.png")).lower()
    return any(wd in words for wd in cfg["title"])


def _changed(a, b):
    import cv2
    try:
        h, w = a.shape[:2]
        a1 = a[int(0.1 * h):int(0.95 * h), int(0.05 * w):int(0.95 * w)]
        b1 = b[int(0.1 * h):int(0.95 * h), int(0.05 * w):int(0.95 * w)]
        return float((cv2.absdiff(a1, b1).max(axis=2) > 40).mean()) > 0.0006
    except Exception:
        return True


def _close_card(g, sleep):
    """A reward card after a claim: press its own 'tap to close / continue' words if they are there."""
    for x, y, t in _boxes(g, (0.1, 0.5, 0.9, 1.0), "rw_card.png"):
        if any(cw in t.lower() for cw in CLOSE_WORDS):
            g.click_rel(x, y); sleep(1.2)
            return True
    return False


def _claim_loop(g, sleep, name, words, limit):
    """Press claim buttons found by their words, top to bottom, while the window keeps changing."""
    done, stuck, tried = 0, 0, set()
    for _ in range(int(limit)):
        before = g.screenshot()
        hits = [(x, y, t) for x, y, t in _boxes(g, (0.05, 0.08, 0.97, 0.97), "rw_btns.png", img=before)
                if _is_word(t, words)]
        hits = [hp for hp in hits if (round(hp[0], 2), round(hp[1], 2)) not in tried]
        if not hits:
            break
        x, y, t = sorted(hits, key=lambda p: (p[1], p[0]))[0]
        g.click_rel(x, y); sleep(2.0)
        after = g.screenshot()
        if not _changed(before, after):
            tried.add((round(x, 2), round(y, 2)))           # that word did nothing - not pressed again this run
            stuck += 1
            if stuck >= 3:
                break
            continue
        stuck = 0
        done += 1
        log(f"    {name}: pressed '{t}' at {x:.3f},{y:.3f}")
        _close_card(g, sleep)
    return done


def _tab(g, sleep, words):
    for x, y, t in _boxes(g, (0.0, 0.08, 1.0, 0.40), "rw_tabs.png"):
        if _clean(t) in words:
            g.click_rel(x, y); sleep(2.0)
            return t
    return ""


def _run(g, sleep, name, max_claims=20, extra=None, **_kw):
    """Open the activity by what is on the screen, claim what is ready, close it again."""
    import smart
    cfg = ACTS[name]
    recover_screen(g)
    try:
        import queue_manager as _qm                              # the Queue Overview panel can lie over the HUD
        _qm.close_panel(g, sleep)
    except Exception:
        pass
    spot = _find_entry(g, name, cfg)
    if not spot:
        log(f"  {name}: the way into {cfg['label']} was not found on the screen - nothing pressed; resting 12 h "
            f"(record templates/{name}_entry.png on this server to show the bot the button)")
        try:
            smart.send_debug_frame(f"{name}_hud", g.screenshot(), gap=86400)
        except Exception:
            pass
        _note(name, state="no_entry", n=0)
        NEXT_AT[name] = time.time() + 12 * 3600
        return True
    g.click_rel(*spot); sleep(3)
    if not _window_open(g, cfg):
        log(f"  {name}: pressed the way in but the {cfg['label']} window was not recognised - closed, resting 6 h")
        try:
            smart.send_debug_frame(f"{name}_win", g.screenshot(), gap=86400)
        except Exception:
            pass
        recover_screen(g)
        _note(name, state="no_window", n=0)
        NEXT_AT[name] = time.time() + 6 * 3600
        return True
    try:
        smart.send_debug_frame(f"{name}_win", g.screenshot(), gap=7 * 86400)   # the real window, once a week
    except Exception:
        pass
    words = set(CLAIM_WORDS) | set(cfg.get("extra") or ()) | set(extra or ())
    n = _claim_loop(g, sleep, name, words, max_claims)
    for tw in cfg.get("tabs") or ():
        t = _tab(g, sleep, (tw,))
        if t:
            n += _claim_loop(g, sleep, name, words, max_claims)
            break
    recover_screen(g)
    log(f"  {name}: {n} reward(s) claimed" if n else f"  {name}: window opened - nothing ready to claim")
    _note(name, state="ok", n=n)
    return True


def lucerne_scrolls(g, sleep, max_claims=20, **kw):
    return _run(g, sleep, "lucerne_scrolls", max_claims)


def expedition_rewards(g, sleep, max_claims=10, **kw):
    return _run(g, sleep, "expedition_rewards", max_claims)


def travelers_tales(g, sleep, max_claims=10, **kw):
    return _run(g, sleep, "travelers_tales", max_claims)


def chat_with_hero(g, sleep, max_claims=6, **kw):
    return _run(g, sleep, "chat_with_hero", max_claims)


def dispatch(g, sleep, max_claims=10, start_new=False, rarities=None, **kw):
    """Finished missions and the Commendation chest are claimed. New missions (start_new) are started only
    from a mission row whose rarity word is one of `rarities`, by that row's own DISPATCH word; not yet seen
    live, so it is off unless switched on in the dashboard."""
    res = _run(g, sleep, "dispatch", max_claims)
    st = (_st().get("dispatch") or {}).get("state")
    if not start_new or st != "ok":
        return res
    want = [r for r in (rarities or ["legendary", "epic"]) if r in RARITY_WORDS]
    if not want:
        return res
    cfg = ACTS["dispatch"]
    spot = _find_entry(g, "dispatch", cfg)
    if not spot:
        return res
    g.click_rel(*spot); sleep(3)
    if not _window_open(g, cfg):
        recover_screen(g)
        return res
    started = 0
    for _ in range(5):
        bx = _boxes(g, (0.05, 0.08, 0.97, 0.97), "rw_disp.png")
        rows = [(x, y, t) for x, y, t in bx if any(w in t.lower() for r in want for w in RARITY_WORDS[r])]
        btns = [(x, y, t) for x, y, t in bx if _clean(t) == "dispatch"]
        pick = None
        for rx, ry, rt in rows:
            near = [b for b in btns if abs(b[1] - ry) < 0.06]
            if near:
                pick = (near[0], rt)
                break
        if not pick:
            break
        (x, y, _t), rt = pick
        before = g.screenshot()
        g.click_rel(x, y); sleep(2.5)
        if not _changed(before, g.screenshot()):
            break
        started += 1
        log(f"    dispatch: started the '{rt}' mission")
        _close_card(g, sleep)
    recover_screen(g)
    if started:
        _note("dispatch", started=started)
    return res


def quest_rewards(g, sleep, **kw):
    import smart
    r = smart.daily_objectives(g, sleep, only_quests=True)
    _note("quest_rewards", state="ok" if r is True else "retry")
    return r


def vip_gem_supply(g, sleep, **kw):
    import smart
    r = smart.vip_chests(g, sleep)
    _note("vip_gem_supply", state="ok" if r is True else "retry")
    return r


def routines():
    return {"lucerne_scrolls": lucerne_scrolls, "expedition_rewards": expedition_rewards,
            "travelers_tales": travelers_tales, "chat_with_hero": chat_with_hero, "dispatch": dispatch,
            "quest_rewards": quest_rewards, "vip_gem_supply": vip_gem_supply}


def publish():
    """Last results into control.CITY['rewards'] at start (kept across restarts)."""
    try:
        import control
        control.CITY["rewards"] = {k: v for k, v in _st().items() if isinstance(v, dict)}
    except Exception:
        pass
