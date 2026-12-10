# -*- coding: utf-8 -*-
"""
Smart activities: Kingbot finds the buttons on screen by itself (no recording needed).
A recorded routine with the same name always takes priority over the smart one.
"""
import os, re, time, tempfile
from common import log, pyautogui, click_mode, set_click_mode, CLICK_MODES, press_key, recover_screen, BASE, load_json, save_json

RESOURCE_BUBBLES = ["res_food", "res_wood", "res_stone", "res_gold"]


def _bubbles(g):
    img = g.screenshot()
    found = []
    for name in RESOURCE_BUBBLES:
        found += [(name, p) for p in g.find_image(name, 0.75, True, img=img)]
    return found


def _near(p, found, tol=0.02):
    return any(abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol for _, q in found)


def _click_landing(g, rx, ry, sleep, waits=4):
    """Click; if the pointer is held by something else (RDP / iPad mouse), wait and retry."""
    for i in range(waits):
        if g.click_rel(rx, ry):
            return True
        if click_mode() != "absolute":
            return False
        log("  ! pointer is held by another mouse (RDP / iPad?). Waiting 15 s ...")
        sleep(15)
    return False


def collect_city(g, sleep):
    """Click every resource bubble above farms, sawmills, quarries and gold mines.
    A method only counts as working when the clicked bubble is really gone (checked twice)."""
    if ensure_screen(g, sleep, "city", tries=2) != "city":     # v181: never collect on the map
        log("  ! collect_city: the city is not showing - skipped")
        return True
    saved = click_mode()
    log(f"  collect_city: {g.describe()}, click method: {saved}")
    found = _bubbles(g)
    if not found:
        log("  collect_city: no bubbles to collect")
        return True
    first = len(found)
    log(f"  collect_city: found {first} bubbles")
    order = ["absolute", "message"]          # the only methods that can work without the driver
    if saved in order:
        order.remove(saved)
        order.insert(0, saved)
    for mode in order:
        if mode != click_mode():
            set_click_mode(mode)
        name, (rx, ry) = found[0]
        if not _click_landing(g, rx, ry, sleep):
            log(f"  ! method '{mode}': click could not be delivered")
            continue
        sleep(2)
        gone = not _near((rx, ry), _bubbles(g))
        if gone:
            sleep(1)
            gone = not _near((rx, ry), _bubbles(g))      # confirm: detection can flicker
        if not gone:
            log(f"  ! method '{mode}' had no effect")
            continue
        log(f"  collect_city: method '{mode}' works")
        # click one bubble at a time, looking again after each click, so a click never lands
        # on a building whose bubble is already gone (that opens its Upgrade panel)
        for _ in range(first * 2 + 4):
            after = _bubbles(g)
            if not after:
                break
            name, (bx, by) = after[0]
            _click_landing(g, bx, by, sleep, waits=2)
            sleep(0.9)
        sleep(1)
        after = _bubbles(g)
        got = sum(1 for _, p in found if not _near(p, after))
        log(f"  collect_city: collected {got} of {first} bubbles")
        return True
    set_click_mode("absolute")
    log("  ! collect_city: nothing collected. If you are connected to the server by RDP, "
        "disconnect (or do not touch the screen) while Kingbot works.")
    return True


def _alliance_help_clicks(g, sleep, limit):
    """v186: press the handshake while it is showing. Returns how many presses landed."""
    pressed = 0
    for _ in range(max(0, limit)):
        spot = find_element(g, "alliance_help_button")
        if not spot:
            break
        if not click_verified(g, spot, sleep, wait=1.6, tries=1, label="alliance_help"):
            break
        pressed += 1
        sleep(0.8)
    return pressed


ALLY_WIN_AT = [0.0]


def alliance_help(g, sleep, max_helps=6):
    """v186: press the alliance Help (handshake) button.

    Looks on the current screen first (the city HUD shows it while members need help), then
    inside the alliance window, which it opens with O and closes again.
    v492: the bubble the help watch sees ('alliance_help' picture) was never pressed - only the 'alliance_help_button'
    element was looked for and not found, 300 times a day. Now the bubble itself is pressed; in the alliance window
    the Help tile is opened (word 'Help', red number on it) and the HELP ALL button there is pressed."""
    import control
    import daily_counts
    if daily_counts.reached("alliance_help", "helps"):         # v706 (owner, 8 Dec): 100 helps a day per character
        return True
    pressed = _alliance_help_clicks(g, sleep, max_helps)
    if not pressed:
        try:
            for _ in range(2):
                hit = g.find_image("alliance_help", 0.75)
                if not hit:
                    break
                g.click_rel(*hit[0]); sleep(1.5)
                pressed += 1
        except Exception as e:
            log(f"    (help bubble press failed: {e!r})")
    if pressed:
        log(f"  alliance_help: helped {pressed} request(s) (today {daily_counts.bump('alliance_help', pressed)})")
        return True

    import time as _t
    if _t.time() - ALLY_WIN_AT[0] < 3600:
        # v689 (owner, 7 Dec): the alliance window was opened (O, then its X) in every round to find no request -
        # the help bubble on the screen is what shows a request. The window is looked into once an hour at most.
        log("  - alliance_help: no help bubble on the screen - the alliance window is checked once an hour")
        return True
    ALLY_WIN_AT[0] = _t.time()
    log("  alliance_help: nothing on the city screen - opening the alliance window")
    press_key("o"); sleep(3)
    pressed = _alliance_help_clicks(g, sleep, max_helps)
    if not pressed:
        try:
            import cv2
            from common import BASE
            img = g.screenshot(); h, w = img.shape[:2]
            tile = None
            for bx in _ocr_boxes(img, "ally_win.png"):
                if re.fullmatch(r"\W*help\W*", bx[4].strip(), re.I) and 0.30 < (bx[1] + bx[3]) / 2 / h < 0.80:
                    tile = ((bx[0] + bx[2]) / 2 / w, (bx[1] + bx[3]) / 2 / h - 0.06)      # the icon above its label
                    break
            if tile and _red_badges(img, tile[0] - 0.01, tile[0] + 0.06, tile[1] - 0.10, tile[1] + 0.02):
                g.click_rel(*tile); sleep(2.5)
                img2 = g.screenshot(); h, w = img2.shape[:2]
                cv2.imwrite(os.path.join(BASE, "claude_out", "ally_help_page.png"), img2)
                btn = None
                for bx in _ocr_boxes(img2, "ally_help.png"):
                    if re.search(r"help\s*all", bx[4], re.I) or (re.fullmatch(r"\W*help\W*", bx[4].strip(), re.I) and (bx[1] + bx[3]) / 2 / h > 0.70):
                        btn = ((bx[0] + bx[2]) / 2 / w, (bx[1] + bx[3]) / 2 / h)
                        break
                if btn:
                    g.click_rel(*btn); sleep(2)
                    pressed = 1
                else:
                    log("    alliance_help: the Help page opened but no HELP ALL button was read (picture: ally_help_page.png)")
            elif tile:
                log("    alliance_help: no red number on the Help tile")
        except Exception as e:
            log(f"    (alliance window help failed: {e!r})")
    if pressed:
        log(f"  alliance_help: helped {pressed} request(s) from the alliance window (today {daily_counts.bump('alliance_help', pressed)})")
    else:
        log("  alliance_help: no help request right now")
    try:
        recover_screen(g)
    except Exception:
        pass
    try:
        control.CITY["alliance_help"] = {"at": _now_hhmm(), "count": pressed}
    except Exception:
        pass
    return True


def _now_hhmm():
    import datetime as _dt
    return _dt.datetime.now().strftime("%H:%M")


SMART = {"collect_city": collect_city, "alliance_help": alliance_help}


# ---------------- gather: send armies to resource points on the map ----------------
GATHER_KINDS = ["food", "wood", "stone", "gold"]
GATHER_NEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gather_next.txt")


def _next_kind(kinds=None):
    kinds = [k for k in (kinds or GATHER_KINDS) if k in GATHER_KINDS] or GATHER_KINDS
    try:
        i = int(open(GATHER_NEXT).read().strip())
    except Exception:
        i = 0
    try:
        open(GATHER_NEXT, "w").write(str(i + 1))
    except Exception:
        pass
    return kinds[i % len(kinds)]


def _in_city(g, img=None):
    """v188: the city HUD is proven by the three-line queue button."""
    img = img if img is not None else g.screenshot()
    return bool(g.find_image("queue_btn", 0.55, img=img) or g.find_image("city_build_icon", 0.8, img=img))


def _on_map(g, img=None):
    """v188: the map is the view where the city HUD button is gone."""
    img = img if img is not None else g.screenshot()
    if _in_city(g, img=img):
        return False
    return bool(g.find_image("space_on_city", 0.75, img=img) or g.find_image("map_search_icon", 0.8, img=img))


def _click_tpl(g, name, sleep, threshold=0.78, wait=2.0, tries=3):
    # v315: a second picture of the same button (<name>_b, the owner's newer screenshot) is tried too
    if not name.endswith("_b") and os.path.isfile(os.path.join(BASE, "builtin_templates", name + "_b.png")):
        if g.find_image(name, threshold) or not g.find_image(name + "_b", threshold):
            pass
        else:
            name = name + "_b"
    for _ in range(tries):
        hits = g.find_image(name, threshold)
        if hits:
            _click_landing(g, *hits[0], sleep, waits=2)
            sleep(wait)
            return True
        sleep(1.5)
    try:                                                  # v249: recorded at another window size - any scale
        hit = find_icon(g, name, min_scale=0.5, max_scale=1.6, steps=12, threshold=max(0.72, threshold - 0.05))
        if hit:
            log(f"    {name}: found at scale {hit[3]:.2f} (score {hit[2]:.2f})")
            if hit[2] >= 0.80:
                _relearn_tpl(g, name, hit)
            _click_landing(g, hit[0], hit[1], sleep, waits=2)
            sleep(wait)
            return True
    except Exception as e:
        log(f"    {name}: any-scale search failed: {e!r}")
    import time as _t
    if _t.time() - _TPL_FAIL.get(name, 0) > 3600:          # one picture per button per hour
        _TPL_FAIL[name] = _t.time()
        note = "picture not found at any scale"
        try:                                              # v396: how close was it? (full colour search, all sizes)
            import common as _cm
            rep = _cm.match_report(g, name)
            note += " - " + rep[4]
            log(f"    {name}: {rep[4]}")
            if rep[0] >= max(threshold, 0.80) and _cm.VISION["fast"] and name not in _cm._FAST_OFF:
                _cm._fast_wrong(name, f"the full colour search finds it ({rep[0]:.2f}) right after the task could not")
        except Exception:
            pass
        _save_failure(g, "tpl_" + name, note=note)
    return False


_TPL_FAIL = {}


def _open_search_and_pick(g, sleep, icon):
    """v251: F opens the map search; when the game swallowed the key, tap the magnifier next to the coordinates."""
    if _click_tpl(g, icon, sleep, 0.75, tries=2):
        return True
    spot = None
    try:                                                  # v308: the round magnifier button (owner's picture)
        hit = find_icon(g, "map_search_btn", min_scale=0.3, max_scale=1.6, steps=14, threshold=0.70)
        spot = hit[:2] if hit else None
    except Exception:
        spot = None
    try:
        if not spot:
            hit = find_icon(g, "map_search_icon", min_scale=0.5, max_scale=1.6, steps=10, threshold=0.72)
            spot = hit[:2] if hit and hit[1] < 0.1 else None
    except Exception:
        spot = None
    if not spot:                                          # the magnifier sits right after "#kingdom X:… Y:…"
        try:
            img = g.screenshot(); h, w = img.shape[:2]
            for x1, y1, x2, y2, t in _ocr_boxes(img[:int(0.06 * h), :int(0.35 * w)], "map_coords.png", 2.0):
                if "y:" in t.lower() or "y :" in t.lower():
                    spot = ((x2 + 0.012 * w) / w, ((y1 + y2) / 2) / h)
                    break
        except Exception:
            spot = None
    if not spot:
        return False
    log("    search: F did nothing - tapping the magnifier")
    g.click_rel(*spot); sleep(3)
    return _click_tpl(g, icon, sleep, 0.75, tries=2)


def _relearn_tpl(g, name, hit):
    """v250: save the button as it looks at today's window size, so the next search is exact and fast.
    The owner's original recording is kept in templates/_old_size/."""
    try:
        import cv2, shutil
        from common import TEMPL_DIR
        src = os.path.join(TEMPL_DIR, name + ".png")
        if not os.path.isfile(src):
            src = os.path.join(BASE, "builtin_templates", name + ".png")
        t0 = cv2.imread(src)
        if t0 is None:
            return
        img = g.screenshot(); h, w = img.shape[:2]
        th, tw = int(round(t0.shape[0] * hit[3])), int(round(t0.shape[1] * hit[3]))
        x0, y0 = int(hit[0] * w - tw / 2), int(hit[1] * h - th / 2)
        if x0 < 0 or y0 < 0 or x0 + tw > w or y0 + th > h:
            return
        old_dir = os.path.join(TEMPL_DIR, "_old_size")
        os.makedirs(old_dir, exist_ok=True)
        own = os.path.join(TEMPL_DIR, name + ".png")
        if os.path.isfile(own) and not os.path.isfile(os.path.join(old_dir, name + ".png")):
            shutil.copy2(own, os.path.join(old_dir, name + ".png"))
        cv2.imwrite(own, img[y0:y0 + th, x0:x0 + tw])
        from common import load_json, save_json
        mp = os.path.join(TEMPL_DIR, "meta.json")
        meta = load_json(mp, {})
        if name in meta and not os.path.isfile(os.path.join(old_dir, "meta_" + name + ".json")):
            save_json(os.path.join(old_dir, "meta_" + name + ".json"), meta[name])
        meta[name] = {"width": g.w}                       # find_image scales by this width
        save_json(mp, meta)
        log(f"    {name}: re-learned at this window size (original kept in templates/_old_size)")
    except Exception as e:
        log(f"    {name}: re-learn failed: {e!r}")


def _queue_full(g):
    """True when every march slot is already out (the army counter at the top right shows 5/5)."""
    return bool(g.find_image("queue_full", 0.92))


def march_slots(ch_level=None, kvk_bonus=0):
    """v423 (owner + guides): how many marches a city has. City Hall 1-4: 1, 5-10: 2, 11-16: 3, 17-21: 4,
    22-25: 5. In a Kingdom-vs-Kingdom season the crystal technology can add up to 2 more (max 7). The counter
    in the game (X/Y on the armies list) always wins when it is readable; this is the fallback."""
    try:
        ch = int(ch_level if ch_level is not None else (city_hall_level() or 0))
    except Exception:
        ch = 0
    base = 5 if ch >= 22 or ch <= 0 else 4 if ch >= 17 else 3 if ch >= 11 else 2 if ch >= 5 else 1
    return max(1, min(7, base + max(0, min(2, int(kvk_bonus or 0)))))


def march_total(mx=None):
    """v514 (owner): the total shown beside "marches out". The game's own counter wins when it fits the City Hall
    level; without a counter the City Hall table decides (CH 1-4: 1, 5-10: 2, 11-16: 3, 17-21: 4, 22+: 5); with no
    City Hall level read yet the total is not known (None - the dashboard shows "?"), never a made-up 5."""
    ch = city_hall_level()
    table = march_slots(ch) if ch else None
    try:
        mx = int(mx) if mx else None
    except Exception:
        mx = None
    if mx and table and not (table <= mx <= table + 2):       # a misread counter (5 on a level-3 city)
        mx = None
    return mx or table


UNLOCK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "unlock_learned.json")


def unlock_levels(learn=None):
    """v520: the City Hall level that opens the Quarry (stone) and the Goldmine (gold). The guides said 4 and 10; the
    game's own Build menu said 'Upgrade City Hall to Level 6 to unlock!' on the Quarry card (3 Dec) - what the
    game writes on the card wins and is remembered (game knowledge, not account data)."""
    d = load_json(UNLOCK_FILE, {})
    if learn:
        ch = False
        for k, v in learn.items():
            if k in ("stone_from", "gold_from") and isinstance(v, int) and 2 <= v <= 25 and d.get(k) != v:
                d[k] = v; ch = True
        if ch:
            save_json(UNLOCK_FILE, d)
            log(f"  brain: learned from the Build menu - Quarry from City Hall {d.get('stone_from', 4)}, Goldmine from City Hall {d.get('gold_from', 10)}")
    return int(d.get("stone_from") or 4), int(d.get("gold_from") or 10)


def ch_facts():
    """v514 (owner): what the City Hall level opens - kept in one place and sent to the dashboard.
    Sources: the city hall guides (march queues CH 5 / 11 / 17 / 22; Quarry from CH 4, Goldmine from CH 10) and
    city_buildings.json. The resource bar of the game shows stone only once there is a Quarry and gold only once
    there is a Goldmine, so a 3-value bar is food, wood, gems and a 4-value bar is food, wood, stone, gems."""
    import control
    ch = city_hall_level()
    sf, gf = unlock_levels()
    f = {"ch": ch, "marches": march_slots(ch) if ch else None, "stone_from": sf, "gold_from": gf,
         "stone": (ch >= sf) if ch else None, "gold": (ch >= gf) if ch else None, "build_from": 2}
    control.CITY["ch_facts"] = f
    return f


def _marches_out(g):
    """v136: (armies out, march slots) from the counter at the top right of the map; status icons as fallback."""
    img = g.screenshot()
    n, mx = _march_count(img)
    if n is None:
        n = 0
        while n < 5 and _march_status(img, n) != "march":
            n += 1
    return int(n), int(mx or march_slots())


def _balanced_kinds(kinds, target_ratios, n):
    """TASK-02: order of resource types for the next n marches - the type whose share of the city stock is the
    furthest below its target share goes first (each march sent lowers that gap a little). Uses the last
    resource-bar reading (control.RESOURCES); None if there is no reading yet."""
    import control
    stock = {k: float(control.RESOURCES.get(k) or 0) for k in GATHER_KINDS}
    kinds = [k for k in (kinds or GATHER_KINDS) if k in GATHER_KINDS] or list(GATHER_KINDS)
    tot = sum(stock[k] for k in kinds)
    if tot <= 0:
        return None
    tr = {}
    for k in kinds:
        try:
            tr[k] = max(0.0, float((target_ratios or {}).get(k, 25)))
        except Exception:
            tr[k] = 25.0
    ts = sum(tr.values()) or 1.0
    want = {k: tr[k] / ts for k in kinds}
    share = {k: stock[k] / tot for k in kinds}
    plan, bump = [], {k: 0.0 for k in kinds}
    for _ in range(max(1, int(n))):
        k = max(kinds, key=lambda x: want[x] - share[x] - bump[x])
        plan.append(k)
        bump[k] += 0.05                          # one march ≈ a small step; spreads a big gap over 2-3 types
    log("    balanced gather: stock " + ", ".join(f"{k} {share[k]:.0%}/{want[k]:.0%}" for k in kinds) +
        " -> " + " > ".join(plan))
    return plan


MARCH_CONTROL = {}      # TASK-06: dashboard march_control (set by bot.py every round)


def _march_cap_reached(g, label):
    """TASK-06: True when max_concurrent_marches armies are already out (0 / missing = no own limit)."""
    try:
        cap = int(MARCH_CONTROL.get("max_concurrent_marches") or 0)
    except Exception:
        cap = 0
    if cap <= 0:
        return False
    n_out, _ = _marches_out(g)
    if n_out is not None and n_out >= cap:
        log(f"  {label}: {n_out} armies out - the dashboard limit is {cap} at the same time")
        return True
    return False


def _search_deadline():
    """TASK-06: seconds one map search / march-list read may take before it is abandoned (default 15)."""
    try:
        return max(5, min(120, int(MARCH_CONTROL.get("search_timeout_seconds") or 30)))
    except Exception:
        return 30


COMMANDER_PRESETS = {}  # TASK-07: dashboard commander_presets {task: {primary, secondary}} (set by bot.py every round)


def _preset(task):
    """TASK-07: (primary, secondary) commander names chosen in the dashboard for <task> ("" when none)."""
    p = COMMANDER_PRESETS.get(task) if isinstance(COMMANDER_PRESETS, dict) else None
    if not isinstance(p, dict):
        return "", ""
    return str(p.get("primary") or "").strip(), str(p.get("secondary") or "").strip()


def _apply_preset(g, sleep, task):
    """TASK-07: the New Troop window is open - swap in the task's preset commanders. Without a preset (or when
    the swap fails) the loadout the game already put in is kept. Returns True when the preset was applied."""
    c1, c2 = _preset(task)
    if not c1:
        return False
    try:
        ok = _rally_swap_commanders(g, sleep, c1, c2)
    except Exception as e:
        log(f"  ! {task}: commander preset failed: {e!r}")
        ok = False
    if not g.find_image("btn_march", 0.78):
        recover_screen(g)
        return False
    log(f"    {task}: commanders {c1}{(' + ' + c2) if c2 else ''}" if ok else f"  ! {task}: preset commander {c1} not available - keeping the loadout")
    return ok


def _smart_ratios():
    """v421 (owner's idea 4): the shares a growing city spends. Below City Hall 16 most upgrades cost food and wood,
    later stone and gold count as much."""
    try:
        import control
        lvl = int(control.CITY.get("city_hall_level") or 0)
    except Exception:
        lvl = 0
    if lvl and lvl < 16:
        return {"food": 35, "wood": 35, "stone": 15, "gold": 15}
    return {"food": 28, "wood": 28, "stone": 22, "gold": 22}


def _gather_level_search(g, sleep, kind, want):
    """v540: the resource search panel is open on <kind>. Search from the richest level down: first the levels at or
    above <want>, then - when none of those is near - the best lower one. True when a deposit popup (GATHER) is up.
    None when the panel's buttons were not found (the caller then presses SEARCH as before)."""
    P = _search_panel(g)
    if not P:
        return None
    for _ in range(12):
        g._click_absolute(*P["plus"]); sleep(0.08)           # to the top level
    for step in range(10):
        g.click_rel(*P["search"]); sleep(3.5)
        if g.find_image("btn_gather", 0.78):
            if step:
                log(f"    gather: {kind} deposit found {step} level(s) below the richest")
            return True
        if not _search_panel(g):                             # the panel closed without a deposit popup
            return False
        g._click_absolute(*P["minus"]); sleep(0.3)
    return False


LEAST_WEIGHTS = {"food": 2.0, "wood": 2.0, "stone": 1.5, "gold": 1.0}   # v719: FanBot's "least first" weights


def _stock():
    """v719: the last resource-bar reading {food, wood, stone, gold} (ints), {} when there is none."""
    import control
    r = control.RESOURCES or {}
    out = {}
    for k in GATHER_KINDS:
        try:
            if r.get(k) is not None:
                out[k] = int(r.get(k))
        except Exception:
            pass
    return out if len(out) == len(GATHER_KINDS) else {}


def _least_weights(w=None):
    out = dict(LEAST_WEIGHTS)
    for k in GATHER_KINDS:
        try:
            v = float((w or {}).get(k, out[k]))
            if v > 0:
                out[k] = v
        except Exception:
            pass
    return out


def _stop_limits(stop_at_m):
    """v719: {kind: amount} from the dashboard's millions (0 / empty = no limit)."""
    out = {}
    for k in GATHER_KINDS:
        try:
            v = float((stop_at_m or {}).get(k) or 0)
            if v > 0:
                out[k] = int(v * 1e6)
        except Exception:
            pass
    return out


def _kinds_full(stop_lim):
    """v719: the resources whose stock has reached the customer's stop amount."""
    st = _stock()
    return {k for k, lim in (stop_lim or {}).items() if st and st.get(k, 0) >= lim}


def _least_kind(kinds, weights, sent_now):
    """v719: the resource the city has least of, counted with FanBot's weights (stock / weight: 2 food = 2 wood
    = 1.5 stone = 1 gold). Each army already sent this round adds a tenth of the average to its resource, so a
    big gap still takes several armies but two equal resources share them. Same reading -> same choice."""
    st = _stock()
    ks = [k for k in kinds if k in GATHER_KINDS] or list(GATHER_KINDS)
    if not st:
        return _next_kind(ks)
    val = {k: st.get(k, 0) / weights.get(k, 1.0) for k in ks}
    step = (sum(val.values()) / len(val)) * 0.10 or 1.0
    k = min(ks, key=lambda x: (val[x] + step * sent_now.get(x, 0), GATHER_KINDS.index(x)))
    log(f"    gather: least-first -> {k}")
    return k


TERRITORY_SEEN = [0.0]


def _foreign_territory(g):
    """v719: the deposit popup is open after SEARCH. Read its text; an alliance tag [ABC] that is not ours (or a
    'territory' line naming another alliance) means the deposit is on another alliance's land -> the tag, else "".
    Reads only - nothing is pressed. Not yet seen live: the popup is sent once a day as gather_popup.jpg so the
    reading can be checked on the real picture."""
    import re
    import control
    try:
        img = g.screenshot()
    except Exception:
        return ""
    if img is None or getattr(img, "size", 0) == 0:
        return ""
    h, w = img.shape[:2]
    sub = img[int(0.12 * h):int(0.88 * h), int(0.20 * w):int(0.80 * w)]
    try:
        words = [t for *_b, t in _ocr_boxes(sub, "gather_popup.png", 1.8)]
    except Exception:
        words = []
    text = " ".join(words)
    if time.time() - TERRITORY_SEEN[0] > 86400:
        TERRITORY_SEEN[0] = time.time()
        log(f"    gather: deposit popup reads: {text[:160]}")
        send_debug_frame("gather_popup", img, gap=86400)
    own = str(((control.CITY.get("profile") or {}).get("tag")) or "").strip().lower()
    tags = [m.group(1) for m in re.finditer(r"\[\s*([0-9A-Za-z]{2,4})\s*\]", text)]
    if not own:                                          # our own tag unknown (profile not read) -> never skip
        return ""
    for t in tags:
        if t.lower() != own:
            return t
    return ""


def gather(g, sleep, max_armies=5, kinds=None, reserve=0, balanced_mode=False, target_ratios=None, smart_gather=False, send_marches=0,
           queues=None, attack_return_on=False, attack_wait_min=30, radius_km=50, use_boost=False, own_territory=False,
           stop_hospital_full=False, least_first=False, least_weights=None, stop_at_on=False, stop_at_m=None, **_kw):
    """Map > search (F) > resource type > SEARCH > GATHER > New Troop > MARCH, for each free march slot.
    Resource types rotate food > wood > stone > gold.
    v136: reserve = march slots kept free (e.g. 1 for a barbarian fort rally).
    TASK-02: balanced_mode = instead of rotating, send each march to the type that is most below its target share
    (target_ratios {"food": 40, "wood": 30, ...} in percent) of the city stock."""
    # v719 Phase 4 (from FanBot): least-first (2 food = 2 wood = 1.5 stone = 1 gold), stop a resource at the
    # customer's amount, skip deposits on other alliances' territory.
    lw = _least_weights(least_weights) if least_first else None
    stop_lim = _stop_limits(stop_at_m) if stop_at_on else {}
    sent_kind = {k: 0 for k in GATHER_KINDS}
    if lw or stop_lim:
        try:
            if _in_city(g) or _on_map(g):
                read_resources(g, sleep, force=False)        # the bar is on the city and the map view
        except Exception as e:
            log(f"    (gather: resources not read: {e!r})")
        if not _stock():
            log("    gather: no resource reading yet - least-first / stop-at amount are not used this time")
            lw, stop_lim = None, {}
    if lw:
        smart_gather = balanced_mode = False                 # least-first replaces the smart shares
        log("    gather: least-first - " + ", ".join(f"{k} {_stock().get(k, 0):,} /{lw[k]:g}" for k in GATHER_KINDS))
    full = _kinds_full(stop_lim)
    if stop_lim:
        log("    gather: stop at - " + ", ".join(f"{k} {stop_lim[k] / 1e6:g}M" for k in stop_lim) +
            (f"; reached: {', '.join(sorted(full))}" if full else "; none reached"))
    if smart_gather:                                         # v421: the most-needed resource first, shares by City Hall level
        balanced_mode, target_ratios = True, _smart_ratios()
        log("    smart gathering: the resource the city is shortest of goes first (" +
            ", ".join(f"{k} {v}%" for k, v in target_ratios.items()) + ")")
    # v540 (owner, 4 Dec): troop queues. Every queue that is on is one gathering army with its own commanders,
    # resources and lowest deposit level. Not followed yet: the alliance resource centre, the search radius, the
    # Enhanced Gathering boost, other alliances' territory, the hospital.
    qlist = None
    if isinstance(queues, list):
        qlist = [q for q in queues if isinstance(q, dict) and q.get("on")]
        if not qlist:
            log("  gather: no troop queue is switched on in the dashboard - nothing sent")
            return True
        send_marches, reserve, max_armies = len(qlist), 0, len(qlist)
        if attack_return_on:
            try:
                left = max(1, int(attack_wait_min or 30)) * 60 - (time.time() - RECALL_STATE["done"])
                if RECALL_STATE["done"] and left > 0:
                    log(f"  gather: the armies came home from an attack - waiting {int(left // 60) + 1} more minute(s) before going out")
                    return True
            except Exception:
                pass
    plan = _balanced_kinds(kinds, target_ratios, max_armies) if (balanced_mode and not qlist) else None
    try:
        reserve = max(0, min(4, int(reserve or 0)))
    except Exception:
        reserve = 0
    if full:                                                 # v719: nothing left to gather -> no map trip
        want_k = set()
        for q0 in (qlist or []):
            want_k |= set(k for k in ((q0.get("resources") or []) or GATHER_KINDS) if k in GATHER_KINDS)
        if not qlist:
            want_k = set(k for k in (kinds or GATHER_KINDS) if k in GATHER_KINDS)
        if want_k and want_k <= set(full):
            log("  gather: every resource set to gather has reached its stop amount - nothing sent")
            return True
    if _queue_full(g):
        log("  gather: all armies are already out gathering (5/5) - nothing sent")
        return True
    if not goto_map(g, sleep, "gather"):
        return True
    sent = 0
    for _ in range(int(max_armies)):
        if _queue_full(g):
            log("  gather: all march slots are now busy (5/5)")
            break
        if reserve:
            n_out, n_max = _marches_out(g)
            if n_out >= n_max - reserve:
                log(f"  gather: {n_out}/{n_max} armies out - keeping {reserve} march slot(s) free as set in the dashboard")
                break
        if _march_cap_reached(g, "gather"):
            break
        try:                                                 # v423 (owner): "number of marches for gathering"
            lim = int(send_marches or 0)
            if lim > 0:
                n_out, n_max = _marches_out(g)
                if n_out >= lim:
                    log(f"  gather: {n_out} armies are out - the dashboard allows {lim} march(es) for gathering; "
                        f"{max(0, n_max - n_out)} stay free")
                    break
        except Exception:
            pass
        q = None
        if qlist:
            try:
                qi = min(len(qlist) - 1, max(0, int(_marches_out(g)[0])))
            except Exception:
                qi = min(len(qlist) - 1, sent)
            qk = []
            for j in list(range(qi, len(qlist))) + list(range(0, qi)):   # v719: a queue whose resources all
                q = qlist[j]                                              # reached the stop amount is passed over
                qk = [k for k in ((q.get("resources") or []) or GATHER_KINDS) if k in GATHER_KINDS and k not in full]
                if qk:
                    break
            if not qk:
                log("  gather: every resource the troop queues gather has reached its stop amount - nothing sent")
                break
            if lw:
                kind = _least_kind(qk, lw, sent_kind)
            else:
                bk = _balanced_kinds(qk, target_ratios, 1) if balanced_mode else None
                kind = bk[0] if bk else _next_kind(qk)
        else:
            ks = [k for k in (kinds or GATHER_KINDS) if k in GATHER_KINDS and k not in full]
            if not ks:
                log("  gather: every resource has reached its stop amount - nothing sent")
                break
            if lw:
                kind = _least_kind(ks, lw, sent_kind)
            else:
                kind = plan.pop(0) if plan else None
                if kind is None or kind in full:
                    kind = _next_kind(ks)
        t_search = time.time()
        press_key("f"); sleep(3)
        ok_panel = _open_search_and_pick(g, sleep, "icon_" + kind)
        if not ok_panel:                                     # v408: F did nothing far from the city (after the gem
            log("    gather: the search did not open - back to the city and the map, then once more")   # search walked the
            try:                                             # map; every gather of 30 Nov morning failed here)
                recover_screen(g)
                press_key("space"); sleep(5)                 # city
                if goto_map(g, sleep, "gather"):
                    sleep(1.5)
                    hit = None
                    try:
                        hit = find_icon(g, "map_search_btn", min_scale=0.3, max_scale=1.6, steps=14, threshold=0.70)
                    except Exception:
                        pass
                    if hit:
                        g.click_rel(hit[0], hit[1]); sleep(3)
                    else:
                        press_key("f"); sleep(3)
                    ok_panel = _open_search_and_pick(g, sleep, "icon_" + kind)
                    t_search = time.time()                   # v414: the 30 s search limit starts after the retry
            except Exception as e:
                log(f"    (gather retry failed: {e!r})")
        if not ok_panel:
            log("  ! gather: search panel did not open")
            press_key("esc"); sleep(1)
            break
        lv_done = None
        try:
            want = int((q or {}).get("level") or 1)
            if q and want > 1:                               # deposit level: the richest first, <want> as the wish
                lv_done = _gather_level_search(g, sleep, kind, want)
                t_search = time.time()
        except Exception as e:
            log(f"    (gather: the deposit level was not set: {e!r})")
        if lv_done is None and not _click_tpl(g, "btn_search", sleep, wait=4):
            log("  ! gather: SEARCH button not found")
            press_key("esc"); sleep(1)
            break
        if time.time() - t_search > _search_deadline():
            log(f"  ! gather: the {kind} search took longer than {_search_deadline()} s - stopped, back to the city")
            press_key("esc"); sleep(1)
            recover_screen(g)
            break
        if own_territory and g.find_image("btn_gather", 0.78):     # v719: the deposit popup is up - whose land?
            tag = _foreign_territory(g)
            if tag:
                log(f"  - gather: this {kind} deposit is on another alliance's land [{tag}] - not gathered, next type")
                press_key("esc"); sleep(1)                    # closes the popup (press_key never sends ESC on a clear view)
                full = set(full) | {kind}                     # this round only
                continue
        if not _click_tpl(g, "btn_gather", sleep, wait=3):
            log(f"  - gather: no free {kind} point found, trying the next type")
            press_key("esc"); sleep(1)
            continue
        if not _click_tpl(g, "btn_new_troop", sleep, wait=3):
            log("  gather: all march slots are busy")
            press_key("esc"); sleep(1)
            break
        if q and str(q.get("commander1") or "").strip():     # v540: this queue's commanders
            try:
                _build_army(g, sleep, 0, str(q.get("commander1") or ""), str(q.get("commander2") or ""), "", 0)
            except Exception as e:
                log(f"    (gather: the queue's commanders were not set: {e!r})")
            if not g.find_image("btn_march", 0.78):
                break
        elif _preset("gathering_" + kind)[0] and not _apply_preset(g, sleep, "gathering_" + kind) \
                and not g.find_image("btn_march", 0.78):
            break                                                     # TASK-07: screen was reset
        if not _click_tpl(g, "btn_march", sleep, wait=3):
            log("  ! gather: MARCH button not found")
            press_key("esc"); sleep(1)
            break
        if g.find_image("btn_march", 0.78):
            log("  gather: no troops left to send")
            press_key("esc"); sleep(1)
            break
        sent += 1
        sent_kind[kind] = sent_kind.get(kind, 0) + 1
        log(f"  gather: army sent to {kind}" + (f" (troop queue {next((i for i, x in enumerate(queues) if x is q), 0) + 1})" if q else ""))
    if _on_map(g):
        press_key("space"); sleep(4)      # back to the city
    log(f"  gather: {sent} armies sent")
    return True


SMART["gather"] = gather


# ---------------- gather gems: scan the map around the city for gem deposits ----------------
GEM_PANS = [(0.8, 0.5, 0.2, 0.5), (0.5, 0.8, 0.5, 0.2), (0.2, 0.5, 0.8, 0.5), (0.2, 0.5, 0.8, 0.5),
            (0.5, 0.2, 0.5, 0.8), (0.5, 0.2, 0.5, 0.8), (0.8, 0.5, 0.2, 0.5), (0.8, 0.5, 0.2, 0.5)]   # ring around the city
_E, _S, _W, _N = (0.8, 0.5, 0.2, 0.5), (0.5, 0.8, 0.5, 0.2), (0.2, 0.5, 0.8, 0.5), (0.5, 0.2, 0.5, 0.8)
GEM_PANS += [_E] + [_S] * 3 + [_W] * 4 + [_N] * 4 + [_E] * 4      # v389: second ring (29 Nov: 8 screens around the
#                                                                    city had no free deposit all day -> 50 gems of 1,200)


def _white_mask(img):
    import cv2
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (0, 0, 215), (180, 60, 255))


GEM_DBG = {}


def _find_gem_icons(g, threshold=0.72):
    """Gem deposit icons (white hexagon) on the zoomed-out map, as relative points (UI areas ignored).
    v569 (4 Dec, ArchLord): the map of this account zooms out further - the icon is a fifth smaller and scored 0.53,
    so 25 screens were scanned with deposits on them and nothing was sent. The icon is now looked for at three
    sizes, with a wider 'white' (the small icon is greyer)."""
    import cv2, numpy as np
    from common import BUILTIN_DIR
    tpl0 = cv2.imread(os.path.join(BUILTIN_DIR, "gem_icon.png"))
    if tpl0 is None:
        return []
    img = g.screenshot()

    def wm(im):
        return cv2.inRange(cv2.cvtColor(im, cv2.COLOR_BGR2HSV), (0, 0, 185), (180, 90, 255)).astype(np.float32)
    m = wm(img)
    cand, bs, bpos, bsz = [], 0.0, None, (0, 0)
    for k in (0.8, 0.9, 1.0):
        sc = k * g.w / 1897.0
        t = wm(cv2.resize(tpl0, None, fx=sc, fy=sc))
        th, tw = t.shape
        res = cv2.matchTemplate(m, t, cv2.TM_CCOEFF_NORMED)
        if float(res.max()) > bs:
            bs = float(res.max())
            by_, bx_ = np.unravel_index(int(res.argmax()), res.shape)
            bpos, bsz = (int(bx_), int(by_)), (tw, th)
        ys, xs = np.where(res >= threshold)
        for x, y in zip(xs, ys):
            cand.append((float(res[y, x]), (x + tw / 2) / g.w, (y + th / 2) / g.h))
    try:                                                     # v570: the best look-alike of the whole scan is kept
        GEM_DBG["n"] = GEM_DBG.get("n", 0) + 1
        GEM_DBG.setdefault("scores", []).append(round(bs, 2))
        if bs > GEM_DBG.get("best", 0) and bpos:
            GEM_DBG["best"] = bs
            im2 = img.copy()
            cv2.rectangle(im2, (bpos[0] - 4, bpos[1] - 4), (bpos[0] + bsz[0] + 4, bpos[1] + bsz[1] + 4), (0, 0, 255), 1)
            cv2.imwrite(os.path.join(BASE, "claude_out", "gem_best.png"), im2)
    except Exception:
        pass
    hits = []
    for scv, rx, ry in sorted(cand, reverse=True):
        if rx > 0.93 or ry > 0.85 or ry < 0.08 or (rx < 0.13 and ry < 0.46):
            continue
        if all(abs(rx - hx) > 0.03 or abs(ry - hy) > 0.03 for hx, hy in hits):
            hits.append((rx, ry))
    return hits


def _send_army_queue(g, sleep, q):
    """v564: like _send_army, with the queue's commanders, troop type and a random number of soldiers between its
    two values (the number needs exactly one troop type ticked)."""
    import random
    if not _click_tpl(g, "btn_gather", sleep, wait=3):
        return "fail"
    if not _click_tpl(g, "btn_new_troop", sleep, wait=3):
        press_key("esc"); sleep(1)
        return "busy"
    try:
        ty = [str(x) for x in (q.get("types") or []) if str(x) in ("infantry", "cavalry", "archer", "siege")]
        lo, hi = int(q.get("count_min") or 0), int(q.get("count_max") or 0)
        n = max(lo, hi)                                      # v646 (owner rules 5 Dec: no random patterns) - the upper count
        c1, c2 = str(q.get("commander1") or ""), str(q.get("commander2") or "")
        if c1 or len(ty) == 1:
            _build_army(g, sleep, 0, c1, c2, ty[0] if len(ty) == 1 else "", n if len(ty) == 1 else 0)
            if n and len(ty) == 1:
                log(f"    gather_gems: this trip - {n:,} {ty[0]}")
    except Exception as e:
        log(f"    (gather_gems: the queue's army was not set: {e!r})")
    if not g.find_image("btn_march", 0.78):
        recover_screen(g)
        return "fail"
    if not _click_tpl(g, "btn_march", sleep, wait=3) or g.find_image("btn_march", 0.78):
        press_key("esc"); sleep(1)
        return "fail"
    return "sent"


def _send_army(g, sleep):
    """After a resource popup is open: GATHER > New Troop > MARCH. Returns 'sent', 'busy' or 'fail'."""
    if not _click_tpl(g, "btn_gather", sleep, wait=3):
        return "fail"
    if not _click_tpl(g, "btn_new_troop", sleep, wait=3):
        press_key("esc"); sleep(1)
        return "busy"
    if not _click_tpl(g, "btn_march", sleep, wait=3) or g.find_image("btn_march", 0.78):
        press_key("esc"); sleep(1)
        return "fail"
    return "sent"


GEM_PER_LEVEL = {1: 10, 2: 20}


def _gem_day(gems_now=None, sent_level=None):
    """v88: gems collected today (UTC game day). Two ways: top-bar gem count minus the day's first reading
    (spent gems never happen), and an estimate from armies sent to gem mines (Lv1 = 10, Lv2 = 20 per send)."""
    import json, datetime, control
    from common import BASE
    path = os.path.join(BASE, "gems_day.json")
    day = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    try:
        d = json.load(open(path))
    except Exception:
        d = {}
    if d.get("day") != day:
        d = {"day": day, "sends": 0, "est": 0, "start": None, "last": None}
    if gems_now is not None and gems_now >= 0:
        if d.get("start") is None or (d.get("last") is not None and abs(gems_now - d["last"]) > 5000):
            d["start"] = gems_now if d.get("start") is None else d["start"]
        if d.get("last") is None or abs(gems_now - d["last"]) <= 5000:   # ignore OCR jumps
            d["last"] = gems_now
    if sent_level:
        d["sends"] += 1
        d["est"] += GEM_PER_LEVEL.get(int(sent_level), 10 * int(sent_level))
    json.dump(d, open(path, "w"))
    control.CITY["gem_sends"] = d["sends"]
    control.CITY["gems_est"] = d["est"]
    if d.get("start") is not None and d.get("last") is not None:
        control.CITY["gems_today"] = max(0, d["last"] - d["start"])
    return d


def _gem_level(g):
    """Read 'Lv. N' of the gem deposit popup (OCR); 1 if not readable."""
    import re
    img = g.screenshot()
    h, w = img.shape[:2]
    t = " ".join(_ocr_lines(img[int(0.12 * h):int(0.70 * h), int(0.15 * w):int(0.85 * w)], "gem_lv.png", scale=1.5))
    m = re.search(r"(?:Lv|Level)\.?\s*(\d)", t, re.I)
    return int(m.group(1)) if m else 1


def _gems_collected_today():
    """Gems gathered today (UTC): the larger of the send estimate and the gem-balance increase."""
    d = _gem_day()
    est = int(d.get("est") or 0)
    bar = max(0, int(d["last"]) - int(d["start"])) if d.get("start") is not None and d.get("last") is not None else 0
    return max(est, bar)


def _combat_near(img, rx, ry, r=0.10):
    """TASK-01: True if bright red march / attack lines or a fight are seen around (rx, ry) on the map.
    Counts strongly saturated red pixels in a box around the spot (the map itself has almost none)."""
    import cv2
    h, w = img.shape[:2]
    x0, x1 = max(0, int((rx - r) * w)), min(w, int((rx + r) * w))
    y0, y1 = max(0, int((ry - r * 1.6) * h)), min(h, int((ry + r * 1.6) * h))
    box = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    if box.size == 0:
        return False
    red = cv2.countNonZero(cv2.inRange(box, (0, 170, 150), (6, 255, 255))) + \
        cv2.countNonZero(cv2.inRange(box, (174, 170, 150), (180, 255, 255)))
    share = red / float(box.shape[0] * box.shape[1])
    if share > 0.012:
        log(f"    gems: red lines / fight near the deposit ({share:.1%} red) - skipped")
        return True
    return False


def _hour_in(rng, hour):
    """TASK-01: rng = [from, to] in UTC hours (to may pass midnight: [22, 6])."""
    try:
        a, b = int(rng[0]) % 24, int(rng[1]) % 24
    except Exception:
        return True
    if a == b:
        return True
    return a <= hour < b if a < b else (hour >= a or hour < b)


GEM_SCHED_FILE = os.path.join(BASE, "gem_sched_state.json")


def _gem_sched(run_max_h=4, rest_min_h=1, offset_max_min=15, day_cap_h=18):
    """GUIDE-13: gem farming runs of at most run_max_h hours, then at least rest_min_h hours of rest plus a random
    0-offset_max_min minute start offset, and at most day_cap_h hours of gem gathering per character per UTC day.
    Returns (allowed, reason)."""
    import random, time as _t
    st = load_json(GEM_SCHED_FILE, {}) or {}
    key = (_char_key() or "main") if "_char_key" in globals() else "main"
    day = _t.strftime("%Y-%m-%d", _t.gmtime())
    c = st.get(key) or {}
    if c.get("day") != day:
        c = {"day": day, "used": 0.0, "run_start": c.get("run_start") if c.get("day") == day else None, "rest_until": c.get("rest_until", 0)}
    now = _t.time()
    if now < (c.get("rest_until") or 0):
        return False, f"resting until {_t.strftime('%H:%M', _t.gmtime(c['rest_until']))} UTC"
    if c.get("run_start"):
        run = now - c["run_start"]
        if run >= float(run_max_h) * 3600:
            c["used"] = c.get("used", 0) + run
            c["run_start"] = None
            c["rest_until"] = now + float(rest_min_h) * 3600          # v703: no random offset
            st[key] = c; save_json(GEM_SCHED_FILE, st)
            return False, f"run of {run_max_h} h finished - resting at least {rest_min_h} h"
    if c.get("used", 0) + ((now - c["run_start"]) if c.get("run_start") else 0) >= float(day_cap_h) * 3600:
        st[key] = c; save_json(GEM_SCHED_FILE, st)
        return False, f"{day_cap_h} h of gem gathering reached today"
    if not c.get("run_start"):
        c["run_start"] = now
    st[key] = c; save_json(GEM_SCHED_FILE, st)
    return True, ""


# v420 (owner's idea 10): gem gathering always runs in one of three modes, chosen in the dashboard.
# Each mode sets the daily gem limit and a human-looking day: a sleep block at night that starts a little
# differently every day (and per server), sessions of limited length with rests between them.
GEM_MODES = {
    "simple":    {"day_limit": 600,  "sleep_h": 8, "run_max_hours": 2, "rest_min_hours": 2,   "day_cap_hours": 10, "offset": 30},
    "intensive": {"day_limit": 1200, "sleep_h": 6, "run_max_hours": 4, "rest_min_hours": 1,   "day_cap_hours": 16, "offset": 20},
    "danger":    {"day_limit": 2000, "sleep_h": 3, "run_max_hours": 6, "rest_min_hours": 0.5, "day_cap_hours": 20, "offset": 10},
}
GEM_MODE_NAMES = {"simple": "بسيط", "intensive": "مكثف (1200 جوهرة/يوم)", "danger": "خطير (2000 جوهرة/يوم)"}


def gem_sleep_window(mode, day=None):
    """(start_hour, length_hours) of today's night sleep for this mode, in the server's local time. The start moves
    between 23:00 and 02:00 from day to day (fixed for a given day and server, so a restart does not change it)."""
    import hashlib, time as _t
    cfg = GEM_MODES.get(mode) or GEM_MODES["intensive"]
    day = day or _t.strftime("%Y-%m-%d")
    try:
        import server_config
        sid = server_config.server_id()
    except Exception:
        sid = "x"
    h = int(hashlib.sha1(f"{sid}|{day}|gem-sleep".encode()).hexdigest()[:6], 16)
    start = (23 + (h % 180) / 60.0) % 24                  # 23:00 .. 02:00
    return start, cfg["sleep_h"]


def gem_asleep(mode):
    """True (and the wake-up text) while this mode's night sleep is on."""
    import time as _t
    lt = _t.localtime()
    now_h = lt.tm_hour + lt.tm_min / 60.0
    for back in (0, 1):                                   # the block may have started yesterday evening
        day = _t.strftime("%Y-%m-%d", _t.localtime(_t.time() - back * 86400))
        start, length = gem_sleep_window(mode, day)
        rel = (now_h - start) % 24 if back == 0 else (now_h + 24 - start)
        if 0 <= rel < length:
            end = (start + length) % 24
            return True, f"{int(end):02d}:{int(round((end % 1) * 60)) % 60:02d}"
    return False, ""


def gather_gems(g, sleep, max_armies=4, day_limit=1200, max_level=0, search_radius=2, avoid_combat_zones=True,
                quiet_hours_only=False, quiet_hours=(22, 6), commander_preset=0,
                gem_scheduler=True, run_max_hours=4, rest_min_hours=1, start_offset_max_min=15, day_cap_hours=18,
                gem_mode="", queues=None, radius_km=60, attack_return_on=False, attack_wait_min=5, count_on=False,
                turn_on=False, turn_min=100, turn_max=200, day_on=False, day_min=1000, day_max=1200,
                zone_on=False, zone_km=100, use_boost=False, hold_outside=False, steal=False, stop_hospital_full=False):
    """Look for gem deposits around the city (zoomed-out map) and send free armies to them.
    v115: stops once today's gems reach day_limit (0 = no limit).
    TASK-01 (Smart Gem Farming): max_level (2 = only level 1-2 deposits, 0 = any), search_radius 1-3 (how far the
    camera pans around the city), avoid_combat_zones (skip deposits with red lines / fights nearby),
    quiet_hours_only + quiet_hours (UTC range), random pauses between sends. commander_preset is kept for the
    task-presets feature (TASK-07): the march uses the game's default troop until then."""
    import random
    # v564 (owner, 4 Dec): troop queues. Every queue that is on is one army with its own commanders, troop type and
    # number of soldiers (a random number between the two values each trip). The gems wanted per turn and per day
    # are a random number between two values too. No modes / night rest / gem scheduler in this way of working.
    # Not followed yet: troop tier, gathering zone, Enhanced Gathering boost, gem to gem, stealing, the hospital.
    qlist, turn_target, run_est = None, 0, 0
    if isinstance(queues, list):
        qlist = [q for q in queues if isinstance(q, dict) and q.get("on")]
        if not qlist:
            log("  gather_gems: no troop queue is switched on in the dashboard - nothing sent")
            return True
        max_armies, max_level, quiet_hours_only, gem_scheduler = len(qlist), 0, False, False
        try:
            search_radius = 1 if int(radius_km or 60) <= 30 else 2 if int(radius_km or 60) <= 60 else 3
        except Exception:
            search_radius = 2
        day_limit = 0
        if count_on and day_on:
            dd = _gem_day()
            if not dd.get("target") or not (int(day_min) <= int(dd["target"]) <= int(day_max)):
                import json as _j
                dd["target"] = int(max(day_min, day_max))     # v646: the day's cap is the upper value, no random pick
                try:
                    _j.dump(dd, open(os.path.join(BASE, "gems_day.json"), "w"))
                except Exception:
                    pass
            day_limit = int(dd["target"])
        if count_on and turn_on:
            turn_target = int(max(turn_min, turn_max))       # v646: upper value, no random pick
        if attack_return_on:
            try:
                left = max(1, int(attack_wait_min or 5)) * 60 - (time.time() - RECALL_STATE["done"])
                if RECALL_STATE["done"] and left > 0:
                    log(f"  gather_gems: the armies came home from an attack - waiting {int(left // 60) + 1} more minute(s)")
                    return True
            except Exception:
                pass
        log(f"    gather_gems: {len(qlist)} troop queue(s) on, search radius {radius_km} km"
            + (f", today's goal {day_limit:,} gems" if day_limit else "") + (f", this turn {turn_target:,} gems" if turn_target else ""))
    mode = gem_mode if gem_mode in GEM_MODES else "intensive"    # v420: no mode chosen yet = intensive (the old 1200)
    m = GEM_MODES[mode]
    if qlist is None:
        day_limit, run_max_hours, rest_min_hours, day_cap_hours = m["day_limit"], m["run_max_hours"], m["rest_min_hours"], m["day_cap_hours"]
        start_offset_max_min, gem_scheduler = m["offset"], True
    asleep, wake = gem_asleep(mode) if qlist is None else (False, "")
    if asleep:
        log(f"  - gather_gems: mode '{mode}' - night rest until about {wake} (server time)")
        return True
    if quiet_hours_only and not _hour_in(quiet_hours, time.gmtime().tm_hour):
        log(f"  - gather_gems: only in quiet hours {quiet_hours} UTC - not now")
        return True
    if gem_scheduler:                                       # GUIDE-13: 4 h runs, 1 h rest, 18 h/day per character
        ok, why = _gem_sched(run_max_hours, rest_min_hours, start_offset_max_min, day_cap_hours)
        if not ok:
            log(f"  - gather_gems: gem scheduler - {why}")
            return True
    try:
        pan_max = {1: 0, 2: 4, 3: len(GEM_PANS)}.get(int(search_radius or 2), 4)
    except Exception:
        pan_max = 4
    max_level = int(max_level or 0)
    limit = int(day_limit or 0)
    if limit > 0:
        got = _gems_collected_today()
        if got >= limit:
            log(f"  - gather_gems: daily limit reached ({got:,}/{limit:,} gems today) - no armies to gems until 00:00 UTC")
            return True
        log(f"    gems today: {got:,}/{limit:,}")
    if _queue_full(g):
        log("  gather_gems: all armies are already out (5/5) - nothing sent")
        return True
    if _on_map(g):                      # re-enter the map so the zoom is always the same
        press_key("space"); sleep(4)
    if not goto_map(g, sleep, "gather_gems"):
        return True
    import pyautogui
    cx, cy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(cx, cy)
    for _ in range(2):
        pyautogui.scroll(-5 * 120); sleep(2)
    sent, pans, tried = 0, 0, []
    steps = 0
    t_start = time.time()
    while sent < int(max_armies) and pans <= pan_max and steps < 45:
        steps += 1
        if _march_cap_reached(g, "gather_gems"):
            break
        if time.time() - t_start > max(150, _search_deadline() * (sent + 2) * 2):      # TASK-06: never hang on the map
            log(f"  ! gather_gems: the gem search is taking too long - stopped, back to the city")
            break
        if _queue_full(g):
            break
        if limit > 0 and _gems_collected_today() >= limit:
            log(f"  gather_gems: daily limit of {limit:,} gems reached - stopping")
            break
        if pans in (0, 1) and steps <= 3:                    # v565: what the zoomed-out map looks like (no deposit was
            try:                                             # seen on 25 screens while one stood next to the city)
                import cv2
                cv2.imwrite(os.path.join(BASE, "claude_out", "gem_scan%d.png" % pans), g.screenshot())
            except Exception:
                pass
        hits = [h for h in _find_gem_icons(g)
                if all(abs(h[0] - t[0]) > 0.04 or abs(h[1] - t[1]) > 0.04 for t in tried)]
        if hits:
            rx, ry = hits[0]
            tried.append((rx, ry))
            log(f"  gather_gems: gem deposit seen at {rx:.2f},{ry:.2f}")
            if avoid_combat_zones and _combat_near(g.screenshot(), rx, ry):
                continue
            sleep(1.0)                                           # v646: fixed wait (owner rules 5 Dec: no jitter)
            _click_landing(g, rx, ry, sleep, waits=2); sleep(3)       # zooms in on that spot
            mine = g.find_image("gem_mine_core", 0.7)
            if mine:
                _click_landing(g, *mine[0], sleep, waits=2); sleep(2)
                lv = _gem_level(g)
                if max_level and lv > max_level:
                    log(f"  - gather_gems: level {lv} deposit skipped (only level 1-{max_level})")
                    press_key("esc"); sleep(1)
                    r = "skip"
                elif qlist:
                    r = _send_army_queue(g, sleep, qlist[min(sent, len(qlist) - 1)])
                else:
                    r = _send_army(g, sleep)
                if r == "sent":
                    sent += 1
                    run_est += GEM_PER_LEVEL.get(int(lv), 10 * int(lv))
                    d = _gem_day(sent_level=lv)
                    try:
                        stat("gem_mines")                    # UX-04: 'gem mines gathered' card
                    except Exception:
                        pass
                    log(f"  gather_gems: army sent to a level {lv} gem deposit" + (f" (troop queue {next((i for i, x in enumerate(queues) if x is qlist[sent - 1]), 0) + 1})" if qlist else "")
                        + f" (today: {d['sends']} sends ≈ {d['est']} gems)")
                    if turn_target and run_est >= turn_target:
                        log(f"  gather_gems: this turn's goal of {turn_target:,} gems is covered (≈ {run_est:,}) - stopping")
                        break
                elif r == "busy":
                    break
                elif r == "skip":
                    pass
                else:
                    log("  - gather_gems: this deposit cannot be gathered (taken?)")
                    press_key("esc"); sleep(1)
            else:
                log("  - gather_gems: deposit not found after zooming in")
                try:
                    import cv2
                    cv2.imwrite(os.path.join(BASE, "claude_out", "gem_zoomfail.png"), g.screenshot())
                except Exception:
                    pass
            # back to the zoomed-out view at the same place
            pyautogui.moveTo(cx, cy)
            for _ in range(2):
                pyautogui.scroll(-5 * 120); sleep(2)
            continue
        if pans >= pan_max:
            break
        x1, y1, x2, y2 = GEM_PANS[pans]
        sx, sy = g.to_screen(x1, y1); ex, ey = g.to_screen(x2, y2)
        pyautogui.moveTo(sx, sy); pyautogui.mouseDown()
        pyautogui.moveTo(ex, ey, duration=0.6); pyautogui.mouseUp()
        sleep(2)
        pans += 1
        tried = []
    if _on_map(g):
        press_key("space"); sleep(4)
    if not sent:
        log(f"  gather_gems: no free gem deposit seen on {pans + 1} map screens around the city")
    try:
        log(f"    gem scan: {GEM_DBG.get('n', 0)} look(s), best look-alike {GEM_DBG.get('best', 0):.2f} (0.72 is a deposit); per look: {GEM_DBG.get('scores', [])[:40]}")
        GEM_DBG.clear()
    except Exception:
        pass
    log(f"  gather_gems: {sent} armies sent to gems")
    return True


SMART["gather_gems"] = gather_gems


# ---------------- auto shield ----------------
ATTACK_STATE = {"hits": 0, "last": 0.0, "shielded_at": 0.0}


def _red_border_ratio(img):
    """Share of strongly red pixels in a thin band around the game screen (the game flashes red when attacked)."""
    import numpy as np
    h, w = img.shape[:2]
    b = max(4, int(min(h, w) * 0.025))
    bands = [img[:b, :], img[-b:, :], img[:, :b], img[:, -b:]]
    tot = red = 0
    for band in bands:
        bb, gg, rr = band[..., 0].astype(int), band[..., 1].astype(int), band[..., 2].astype(int)
        m = (rr > 160) & (gg < 90) & (bb < 90)
        red += int(m.sum()); tot += m.size
    return red / max(tot, 1)


def use_peace_shield(g, sleep, hours=8):
    """Items (I) > Boosts > the shortest Peace Shield in the bag > USE. Returns True when USE was pressed.
    v611: the tabs and the X sit at y 0.147 (the old 0.235 tapped an item). Each Boosts item is tapped and its name
    read on the right ('8-Hour Peace Shield'); only an item with 'Owned: N' and the blue USE is used - never gems."""
    import cv2
    import re as _re
    from common import BASE, close_gem_dialogs
    press_key("i"); sleep(3)
    g.click_rel(0.433, 0.147); sleep(2)                      # BOOSTS tab
    img = g.screenshot()
    cv2.imwrite(os.path.join(BASE, "claude_out", "shield_boosts.png"), img)
    H, W = img.shape[:2]
    xs = [0.176, 0.262, 0.349, 0.435, 0.522, 0.609]
    ys = [0.276, 0.414, 0.551, 0.688]
    found = []
    for r_, y in enumerate(ys):
        for c_, x in enumerate(xs):
            g.click_rel(x, y); sleep(0.9)
            im = g.screenshot()
            t = " ".join(_ocr_lines(im[int(0.41 * H):int(0.47 * H), int(0.68 * W):int(0.875 * W)], "shield_title.png", scale=2.0))
            o = " ".join(_ocr_lines(im[int(0.70 * H):int(0.75 * H), int(0.68 * W):int(0.875 * W)], "shield_owned.png", scale=2.0))
            if "shield" in t.lower() and "peace" in t.lower():
                m = _re.search(r"(\d+)\s*-?\s*(hour|day)", t, _re.I)
                hrs = (int(m.group(1)) * (24 if m.group(2).lower() == "day" else 1)) if m else 999
                own = int(_re.sub(r"\D", "", o) or 0) if "own" in o.lower() else 0
                found.append((hrs, x, y, t.strip(), own))
                log(f"    shield: '{t.strip()}' in the bag ({o.strip()})")
    done = False
    usable = sorted(f for f in found if f[4] > 0)
    if usable:
        hrs, x, y, t, own = usable[0]
        g.click_rel(x, y); sleep(1.2)
        im = g.screenshot()
        cv2.imwrite(os.path.join(BASE, "claude_out", "shield_pick.png"), im)
        use = g.find_image("btn_use", 0.8, img=im)
        if use and use[0][0] > 0.68:
            g.click_rel(*use[0][:2]); sleep(2.5)
            if close_gem_dialogs(g):
                log("  ! auto_shield: a 'spend gems' window appeared - answered NO")
            else:
                done = True
                cv2.imwrite(os.path.join(BASE, "claude_out", "shield_after.png"), g.screenshot())
                log(f"  auto_shield: '{t}' used (had {own})")
    g.click_rel(0.863, 0.148); sleep(1.5)                   # close the items window
    if not done:
        log("  ! auto_shield: no peace shield found in the bag" + (f" (seen: {[f[3] for f in found]})" if found else ""))
    return done


SHIELD_STATE = {"active_until": 0.0, "sched_done": {}}


def _shield_used(g, sleep, hours, why):
    """TASK-04: shield on + urgent dashboard / Telegram alert + shield status for the dashboard card."""
    import time as _t, control
    if not use_peace_shield(g, sleep, hours):
        notify("attack", "⚠️ الدرع التلقائي: لم أجد درع سلام في الحقيبة (" + why + "). " + _t.strftime("%H:%M", _t.gmtime()) + " UTC")
        control.CITY["shield"] = {"state": "missing", "why": why, "t": _t.strftime("%Y-%m-%d %H:%M", _t.gmtime())}
        return False
    SHIELD_STATE["active_until"] = _t.time() + int(hours or 8) * 3600
    control.CITY["shield"] = {"state": "on", "why": why, "hours": int(hours or 8), "t": _t.strftime("%Y-%m-%d %H:%M", _t.gmtime()),
                              "until": _t.strftime("%Y-%m-%d %H:%M", _t.gmtime(SHIELD_STATE["active_until"]))}
    notify("attack", "🛡️ الدرع التلقائي: تم تفعيل درع السلام (" + why + ") — حتى " + control.CITY["shield"]["until"] + " UTC")
    return True


def _hospital_free_pct(g, sleep):
    """v609: free hospital space in % from the Queue Overview's 'Unit Healing' row (wounded / capacity), read now."""
    try:
        import queue_manager as _qm
        q = _qm.scan(g, sleep, force=True, sections=("heal",))
        recover_screen(g)
        h = (q or {}).get("heal") or {}
        w, c = h.get("wounded"), h.get("capacity")
        if c:
            return max(0.0, 100.0 * (float(c) - float(w or 0)) / float(c))
    except Exception as e:
        log(f"    (hospital not read: {e!r})")
    return None


def auto_shield(g, sleep, mode="on_attack", pct=20, react_scout=False, trigger_on_attack=True, trigger_on_scout=None,
                shield_duration_hours=8, scheduled_shield_times=None, test_shield=False):
    """Check for an attack on the city and turn on a peace shield.
    Detection: red flashing border (needs two hits in a row). Hospital % mode is not built yet.
    TASK-04: trigger_on_attack / trigger_on_scout (a single red flash is enough - scouting flashes only briefly),
    shield_duration_hours 8 or 24, scheduled_shield_times ["HH:MM", ...] UTC (each at most once a day, within
    10 minutes after the time). Uses only shields in the bag; an urgent alert goes to the dashboard + Telegram."""
    import time as _t, cv2, datetime
    if test_shield:                                          # v609: the owner allowed ONE test shield from the bag
        log("  auto_shield: test - one peace shield from the bag (owner's permission, 5 Dec)")
        _shield_used(g, sleep, 8, "تجربة بإذن المالك")
        return True
    if trigger_on_scout is None:
        trigger_on_scout = bool(react_scout)
    hours = 24 if str(shield_duration_hours) == "24" else 8
    now_dt = datetime.datetime.utcnow()
    if isinstance(scheduled_shield_times, str):
        import re as _re
        scheduled_shield_times = _re.findall(r"\d{1,2}:\d{2}", scheduled_shield_times)
    for hm in (scheduled_shield_times or []):
        try:
            hh, mm = [int(x) for x in str(hm).strip().split(":")[:2]]
        except Exception:
            continue
        at = now_dt.replace(hour=hh % 24, minute=mm % 60, second=0, microsecond=0)
        key = f"{now_dt:%Y-%m-%d} {hh:02d}:{mm:02d}"
        if 0 <= (now_dt - at).total_seconds() <= 600 and key not in SHIELD_STATE["sched_done"]:
            SHIELD_STATE["sched_done"][key] = 1
            if _t.time() < SHIELD_STATE["active_until"] - 600:
                log(f"  auto_shield: scheduled shield {hm} UTC - a shield is still active, skipped")
            else:
                log(f"  auto_shield: scheduled shield time {hm} UTC")
                _shield_used(g, sleep, hours, "موعد مجدول " + str(hm))
    if not (trigger_on_attack or trigger_on_scout):
        return True
    img = g.screenshot()
    r = _red_border_ratio(img)
    now = _t.time()
    if r > 0.12:
        try:
            from common import BASE
            out = os.path.join(BASE, "claude_out"); os.makedirs(out, exist_ok=True)
            cv2.imwrite(os.path.join(out, f"attack_check_{int(now)}.png"), img)
        except Exception:
            pass
    if r > 0.30:
        ATTACK_STATE["hits"] = ATTACK_STATE["hits"] + 1 if now - ATTACK_STATE["last"] < 120 else 1
        ATTACK_STATE["last"] = now
        log(f"! auto_shield: red warning on screen ({r:.0%}), check {ATTACK_STATE['hits']}/2")
        need = 2 if trigger_on_attack else 1
        if trigger_on_scout:
            need = 1
        if ATTACK_STATE["hits"] >= need and now - ATTACK_STATE["shielded_at"] > 1800 and now > SHIELD_STATE["active_until"] - 600:
            if mode == "hospital_pct" and not (trigger_on_scout and need == 1 and ATTACK_STATE["hits"] < 2):
                free = _hospital_free_pct(g, sleep)
                if free is not None and free > float(pct or 20):
                    log(f"  auto_shield: attack seen, the hospital still has {free:.0f}% free (shield at {pct}% or less) - no shield yet")
                    ATTACK_STATE["hits"] = 0
                    return True
                log("  auto_shield: " + (f"the hospital has only {free:.0f}% free" if free is not None
                                         else "the hospital could not be read") + " - shield")
            if _shield_used(g, sleep, hours, "تحذير أحمر: هجوم أو تجسس" if need == 1 else "هجوم على المدينة"):
                ATTACK_STATE["shielded_at"] = now
            ATTACK_STATE["hits"] = 0
    else:
        ATTACK_STATE["hits"] = 0
    return True


SMART["auto_shield"] = auto_shield

ATTACK_NOTE = {"hits": 0, "last": 0.0, "sent": 0.0}


def attack_watch(g):
    """v105: red flashing warning border = something of ours is attacked (city, gathering army, troops on the
    map, alliance building). Two hits in a row -> dashboard + Telegram notification (at most every 10 minutes)."""
    import time as _t
    r = _red_border_ratio(g.screenshot())
    now = _t.time()
    if r > 0.30:
        ATTACK_NOTE["hits"] = ATTACK_NOTE["hits"] + 1 if now - ATTACK_NOTE["last"] < 120 else 1
        ATTACK_NOTE["last"] = now
        if ATTACK_NOTE["hits"] >= 2 and now - ATTACK_NOTE["sent"] > 600:
            ATTACK_NOTE["sent"] = now
            notify("attack", "تحذير: هجوم! ظهر التحذير الأحمر في اللعبة (هجوم على المدينة أو على جيوشك أو مبنى التحالف). " +
                   _t.strftime("%H:%M", _t.gmtime()) + " UTC")
    else:
        ATTACK_NOTE["hits"] = 0


# ---------------- TASK-05: auto-return & recall ----------------
RECALL_STATE = {"hits": 0, "last": 0.0, "done": 0.0, "no_tpl": 0.0}


def auto_recall(g, sleep, recall_on_threat=True, cooldown_minutes=10):
    """TASK-05: when the red warning border shows twice in a row (an attack on our troops / city) while armies
    are out gathering, call the gathering armies back to the city and log it (counter "recall" in Daily gains).
    Recall = tap the army card in the right column (map view) -> the Return button (template btn_recall,
    captured from the game with record.py). Without that template it only warns. Never uses gems / items."""
    import time as _t
    if not recall_on_threat:
        return True
    now = _t.time()
    if now - RECALL_STATE["done"] < max(1, int(cooldown_minutes or 10)) * 60:
        return True
    r = _red_border_ratio(g.screenshot())
    if r <= 0.30:
        RECALL_STATE["hits"] = 0
        return True
    RECALL_STATE["hits"] = RECALL_STATE["hits"] + 1 if now - RECALL_STATE["last"] < 120 else 1
    RECALL_STATE["last"] = now
    if RECALL_STATE["hits"] < 2:
        return True
    RECALL_STATE["hits"] = 0
    tpl = os.path.join(BASE, "builtin_templates", "btn_recall.png")
    if not os.path.exists(tpl) and not os.path.exists(os.path.join(BASE, "templates", "btn_recall.png")):
        if now - RECALL_STATE["no_tpl"] > 3600:
            RECALL_STATE["no_tpl"] = now
            log("! auto_recall: threat seen but the Return button picture (btn_recall) is not recorded yet - cannot recall")
            notify("attack", "⚠️ الاستدعاء التلقائي: تهديد على جيوشك، لكن صورة زر «العودة» غير مسجلة بعد — استدعِ الجيوش يدوياً.")
        return True
    if not goto_map(g, sleep, "auto_recall"):
        return True
    img = g.screenshot()
    called = 0
    for k in range(5):
        try:
            st = _march_status(img, k)
        except Exception:
            break
        if st != "gather":
            continue
        g.click_rel(0.983, MARCH_Y0 + MARCH_DY * k + 0.02); sleep(2)
        hit = g.find_image("btn_recall", 0.8)
        if hit:
            g.click_rel(*hit[0]); sleep(1.5)
            called += 1
        else:
            press_key("esc"); sleep(1)
    RECALL_STATE["done"] = now
    if called:
        try:
            stat("recall", called)
        except Exception:
            pass
        log(f"  auto_recall: {called} gathering army(ies) called back to the city (threat seen)")
        notify("attack", f"🏃 الاستدعاء التلقائي: أُعيد {called} جيش جمع إلى المدينة بسبب تهديد. " + _t.strftime("%H:%M", _t.gmtime()) + " UTC")
    else:
        log("  auto_recall: threat seen but no gathering army could be called back")
    return True


SMART["auto_recall"] = auto_recall


# ---------------- alliance center: gifts + territory resources ----------------
def _confirm_popup(g, sleep):
    c = g.find_image("btn_confirm_blue", 0.8)
    if c:
        g.click_rel(*c[0]); sleep(2)


def _ally_btn(g, name, fallback):
    """v374: the buttons of the Alliance window by their pictures (owner's screenshots, 29 Nov)."""
    hit = find_icon(g, name, 0.6, 1.8, 13, 0.70)
    if hit:
        log(f"    alliance: '{name[9:]}' found by picture at {hit[0]:.3f},{hit[1]:.3f} (match {hit[2]:.2f})")
        return hit[0], hit[1]
    log(f"    alliance: '{name[9:]}' picture not seen - using the usual spot")
    return fallback


def _ally_window_open(g):
    img = g.screenshot()
    return any(find_icon(g, n, 0.6, 1.8, 11, 0.70, img=img) for n in ("ally_btn_gifts", "ally_btn_territory", "ally_btn_tech"))


def _ally_open(g, sleep):
    for _ in range(2):
        press_key("o"); sleep(3)                             # keyboard O = Alliance window
        if _ally_window_open(g):
            return True
        recover_screen(g)
    log("  ! alliance_center: the Alliance window (O) did not open")
    return False


def _ally_close(g, sleep):
    """Close the window on top (its X), then whatever else is left."""
    # v714 (vps-04, 7-8 Dec): gifts / technology open a page ON the alliance window - one X left the alliance window
    # for the general recovery ("a window was left open - pressing X" 21+8 times). Each layer's own X, up to 3.
    for _ in range(3):
        x = g.find_image("btn_x", 0.8) or g.find_image("btn_x2", 0.8)
        if not x:
            break
        g.click_rel(*x[0]); sleep(1.5)
    recover_screen(g)


def _blue_in(img, x0, x1, y0, y1, min_area=250):
    import cv2
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (95, 120, 170), (110, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    ok = [k for k in range(1, n) if st[k][4] >= min_area and st[k][2] >= 2.2 * st[k][3]
          and st[k][4] >= 0.6 * st[k][2] * st[k][3]]       # a button: wide, solid rectangle (not a glow)
    best = max(ok, key=lambda k: st[k][4], default=None)
    if best is None:
        return None
    return x0 + cen[best][0] / w, y0 + cen[best][1] / h


def alliance_center(g, sleep, gifts=True, territory=True, tech=True):
    """v380 (owner's order, 29 Nov): keyboard O opens the Alliance window, then
    1) Gifts: Normal + Rare tabs > CLAIM ALL, and the big chest (Treasure) when it can be opened;
    2) Technology: the officer-recommended skill > blue DONATE with resources (never gems, never RESEARCH);
    3) Territory: CLAIM the territory resource earnings at the top."""
    import cv2
    from common import BASE
    if not _ally_open(g, sleep):
        return "retry"
    img0 = g.screenshot()
    p_gift = _ally_btn(g, "ally_btn_gifts", (0.724, 0.530))
    if gifts and not has_badge(img0, *p_gift):               # v389 owner rule: red dot on the button = gifts wait
        log("  - alliance_center: no red dot on Gifts - nothing to claim")
        gifts = False
        _ally_close(g, sleep)
    if gifts:
        g.click_rel(*p_gift); sleep(3)
        for name, tab in (("Normal", (0.515, 0.350)), ("Rare", (0.655, 0.350))):
            g.click_rel(*tab); sleep(1.5)
            g.click_rel(0.755, 0.357); sleep(3)             # CLAIM ALL (top right of the list)
            more = 0
            for _ in range(20):                              # "GIFTS RECEIVED ... OPEN 10 MORE" until none are left
                b = _blue_in(g.screenshot(), 0.40, 0.60, 0.72, 0.84, 400)
                if not b:
                    break
                g.click_rel(*b); sleep(2.5); more += 1
            _confirm_popup(g, sleep)
            log(f"    alliance gifts: {name} - CLAIM ALL pressed" + (f", OPEN 10 MORE x{more}" if more else ""))
        img = g.screenshot()
        chest = _blue_in(img, 0.26, 0.42, 0.62, 0.82)       # the big chest's button shows once it can be opened
        if chest:
            g.click_rel(*chest); sleep(3)
            _confirm_popup(g, sleep)
            log("  alliance_center: the big alliance chest opened")
        try:
            cv2.imwrite(os.path.join(BASE, "claude_out", "ally_gifts_page.png"), g.screenshot())
        except Exception:
            pass
        log("  alliance_center: alliance gifts claimed")
        _ally_close(g, sleep)
    if tech:
        try:
            r = alliance_tech(g, sleep)
            log(f"  alliance_center: technology donation done ({r})")
        except Exception as e:
            log(f"  ! alliance_center: technology donation failed: {e!r}")
        _ally_close(g, sleep)                               # v714: its own X marks first (was the general recovery)
    if territory:
        if _ally_open(g, sleep):
            p_ter = _ally_btn(g, "ally_btn_territory", (0.596, 0.530))
            if not has_badge(g.screenshot(), *p_ter):
                log("  - alliance_center: no red dot on Territory - nothing to claim")
                _ally_close(g, sleep)
                return True
            g.click_rel(*p_ter); sleep(3)
            img = g.screenshot()
            try:
                cv2.imwrite(os.path.join(BASE, "claude_out", "ally_territory_page.png"), img)
            except Exception:
                pass
            c = find_icon(g, "ally_claim", 0.6, 1.8, 13, 0.72, img=img)
            c = (c[0], c[1]) if c else _blue_in(img, 0.60, 0.85, 0.12, 0.30, 400)   # CLAIM at the top right (BUILD buttons are lower - never)
            if c:
                g.click_rel(*c); sleep(2.5)
                _confirm_popup(g, sleep)
                log("  alliance_center: territory resources claimed")
            else:
                log("  - alliance_center: no territory CLAIM button (nothing to claim now)")
            _ally_close(g, sleep)
    recover_screen(g)
    return True


SMART["alliance_center"] = alliance_center
SMART["alliance_gifts"] = alliance_center


# ---------------- train troops ----------------
# bottom to top: a selected building shows its buttons BELOW it, so the next (higher) building is never covered
BUILDINGS = {"siege": (0.390, 0.787), "archery": (0.300, 0.668), "stable": (0.206, 0.597), "barracks": (0.137, 0.520)}
TIER_X = {1: 0.493, 2: 0.548, 3: 0.604, 4: 0.659, 5: 0.714}   # tier icons in the training window (y 0.368)


def _go_city(g, sleep):
    if _in_city(g):
        return True
    if _on_map(g):
        press_key("space"); sleep(5)
    return _in_city(g)


CITY_EMPTY = (0.445, 0.500)   # paved road in the middle of the city: clicking it only unselects


def _close_training_window(g, sleep):
    img = g.screenshot()
    if g.find_image("btn_train", 0.8, img=img) or g.find_image("btn_speedup_big", 0.8, img=img):
        g.click_rel(0.748, 0.298); sleep(1.5)


def _unselect(g, sleep):
    g.click_rel(*CITY_EMPTY); sleep(1.2)


# ---------------- v149: buildings by NAME, not by position ----------------
# Every character's city looks different (other buildings, other levels, other spots), so a
# fixed coordinate or a picture of the building only works on the character it was recorded
# on. These helpers read the NAME off the screen instead and remember, per character, where
# the building was found.

BUILDING_WORDS = {
    "barracks": ("barracks", "ثكنات", "الثكنات", "ثكنة"),
    "archery": ("archery range", "archery", "ميدان الرماية", "الرماية", "رماية"),
    "stable": ("stable", "إسطبل", "اسطبل", "الإسطبل"),
    "siege": ("siege workshop", "siege", "ورشة الحصار", "الحصار"),
    "hospital": ("hospital", "المستشفى", "مستشفى"),
    "tavern": ("tavern", "الحانة", "حانة"),
    "market": ("market", "السوق", "سوق"),
    "blacksmith": ("blacksmith", "الحداد", "حداد"),
    "embassy": ("embassy", "السفارة", "سفارة"),
    "alliance_center": ("alliance center", "مركز التحالف"),
    "city_hall": ("city hall", "قاعة المدينة"),
    "watchtower": ("watchtower", "برج المراقبة"),
    "scout_camp": ("scout camp", "scouts camp", "معسكر الكشافة", "الكشافة"),
    "wall": ("city wall", "wall", "سور المدينة", "السور"),                          # v616: City Tasks
}

# v159: the game's command list names the TROOP being trained, not the building.
TROOP_TYPE_WORDS = {
    "stable": ("cavalry", "الفرسان", "فرسان"),
    "barracks": ("infantry", "المشاة", "مشاة"),
    "archery": ("archers", "archer", "الرماة", "رماة", "الرماية"),
    "siege": ("siege", "الحصار", "المجانيق"),
}

BUTTON_WORDS = {
    "train": ("train", "تدريب"),
    "upgrade": ("upgrade", "ترقية"),
    "info": ("info", "معلومات"),
    "speedup": ("speedup", "speed up", "تسريع"),
}


def _norm_text(s):
    import re
    return re.sub(r"[^0-9a-z\u0600-\u06ff]+", " ", (s or "").lower()).strip()


UI_REGISTRY_FILE = os.path.join(BASE, "ui_registry.json")
_UI_CACHE = [0.0, {}]


def load_ui_registry():
    """v175: read ui_registry.json (cached until the file changes)."""
    try:
        mtime = os.path.getmtime(UI_REGISTRY_FILE)
    except Exception:
        return {}
    if _UI_CACHE[0] != mtime:
        _UI_CACHE[0] = mtime
        data = load_json(UI_REGISTRY_FILE, {}) or {}
        _UI_CACHE[1] = data.get("elements", {}) or {}
    return _UI_CACHE[1]


def find_icon(g, name, min_scale=0.4, max_scale=2.2, steps=12, threshold=0.70, img=None):
    """v187: find a small icon at any scale (the HUD grows with the game window).

    Returns (x, y, score, scale) in relative coordinates, or None.
    """
    try:
        import cv2
    except Exception:
        return None
    path = os.path.join(BASE, "builtin_templates", name + ".png")
    try:                                                  # v249: the owner's own recordings first (templates/)
        from common import TEMPL_DIR
        if os.path.isfile(os.path.join(TEMPL_DIR, name + ".png")):
            path = os.path.join(TEMPL_DIR, name + ".png")
    except Exception:
        pass
    tpl0 = cv2.imread(path)
    if tpl0 is None:
        log(f"  ! icon template missing: {name}")
        return None
    picture = img if img is not None else g.screenshot()
    h, w = picture.shape[:2]
    best = None
    for i in range(max(2, int(steps))):
        sc = min_scale + (max_scale - min_scale) * i / (max(2, int(steps)) - 1)
        tpl = cv2.resize(tpl0, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
        if tpl.shape[0] < 10 or tpl.shape[1] < 10 or tpl.shape[0] >= h or tpl.shape[1] >= w:
            continue
        try:                                                  # v396: grey search first, colour where it may be
            from common import match_best
            mx, loc = match_best(picture, tpl, threshold)
        except Exception:
            res = cv2.matchTemplate(picture, tpl, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
        if best is None or mx > best[0]:
            best = (float(mx), loc[0] + tpl.shape[1] / 2, loc[1] + tpl.shape[0] / 2, sc)
    if not best or best[0] < threshold:
        return None
    return (best[1] / w, best[2] / h, best[0], best[3])


def find_element(g, name, img=None, threshold=None, allow_fallback=True):
    """v175: locate a button by name using the registry.

    Order: picture template -> OCR label -> relative to another element -> remembered position.
    Returns a relative (x, y) point or None.
    """
    element = load_ui_registry().get(name)
    if not element:
        log(f"  ! ui: '{name}' is not in ui_registry.json")
        return None
    thr = float(threshold if threshold is not None else element.get("threshold", 0.75))

    tpl = element.get("template")
    if tpl and element.get("multiscale"):
        try:
            hit = find_icon(g, tpl, threshold=thr, img=img,
                            min_scale=float(element.get("min_scale", 0.4)), max_scale=float(element.get("max_scale", 2.2)))
            if hit:
                log(f"  ui: {name} found by icon search at {hit[0]:.3f},{hit[1]:.3f} "
                    f"(score {hit[2]:.2f}, scale {hit[3]:.2f})")
                return (hit[0], hit[1])
        except Exception as e:
            log(f"  ui: {name} icon search failed: {e!r}")
    if tpl and not element.get("multiscale"):
        try:
            picture = img if img is not None else g.screenshot()
            hits = g.find_image(tpl, thr, img=picture)
            reg = element.get("region")                  # v234: [x0, y0, x1, y1] relative - drop look-alikes elsewhere
            if hits and reg:
                bad = [p for p in hits if not (reg[0] <= p[0] <= reg[2] and reg[1] <= p[1] <= reg[3])]
                hits = [p for p in hits if reg[0] <= p[0] <= reg[2] and reg[1] <= p[1] <= reg[3]]
                if bad and not hits:
                    log(f"  ui: {name} look-alike ignored at {bad[0][0]:.3f},{bad[0][1]:.3f} (outside its area)")
            if hits:
                hits = sorted(hits, key=lambda p: (p[1], p[0]))
                log(f"  ui: {name} found by picture at {hits[0][0]:.3f},{hits[0][1]:.3f}")
                return (float(hits[0][0]), float(hits[0][1]))
        except Exception as e:
            log(f"  ui: {name} picture lookup failed: {e!r}")

    labels = element.get("ocr_labels") or []
    if labels:
        try:
            picture = img if img is not None else g.screenshot()
            h, w = picture.shape[:2]
            boxes = _ocr_boxes(picture, "ui_%s.png" % name, 1.8)
            hits = _text_hits(boxes, labels)
            if hits:
                x, y, txt = sorted(hits, key=lambda t: (t[1], t[0]))[0]
                log(f"  ui: {name} found by text '{txt}' at {x / w:.3f},{y / h:.3f}")
                return (x / w, y / h)
        except Exception as e:
            log(f"  ui: {name} text lookup failed: {e!r}")

    rel = element.get("relative_to")
    if rel:
        base = find_element(g, rel, img=img, allow_fallback=allow_fallback)
        if base:
            dx, dy = element.get("offset", [0, 0])
            point = (base[0] + float(dx), base[1] + float(dy))
            log(f"  ui: {name} placed next to {rel} at {point[0]:.3f},{point[1]:.3f}")
            return point

    if False and allow_fallback and element.get("fallback"):   # v717 (owner rule: no blind taps) - never a remembered spot
        fb = element["fallback"]
        log(f"  ui: {name} using the remembered position {fb[0]:.3f},{fb[1]:.3f}")
        return (float(fb[0]), float(fb[1]))

    if name not in UI_QUIET_MISS:                            # v714: an absent help button is the normal state
        log(f"  ui: {name} not found")
    return None


UI_QUIET_MISS = {"alliance_help_button"}   # v714 (vps-04: 35 lines in 6 h) - no help to give is not a fault


def _text_hits(boxes, vocab, x_off=0, y_off=0):
    """Centre points of the OCR lines that contain one of these words."""
    out = []
    for x1, y1, x2, y2, txt in boxes:
        t = _norm_text(txt)
        if not t:
            continue
        for w in vocab:
            nw = _norm_text(w)
            if nw and nw in t:
                out.append(((x1 + x2) / 2 + x_off, (y1 + y2) / 2 + y_off, txt))
                break
    return out


def find_button(g, action, img=None):
    """v149: locate a button by its TEXT instead of a fixed offset. Returns a relative point.
    Buttons live in the lower part of a panel, so only that band is read."""
    if img is None:
        img = g.screenshot()
    h, w = img.shape[:2]
    y0 = int(0.30 * h)
    boxes = _ocr_boxes(img[y0:h, :], "btn_%s.png" % action, 3.0)
    hits = _text_hits(boxes, BUTTON_WORDS.get(action, (action,)), 0, y0)
    if not hits:
        return None
    x, y, _txt = sorted(hits, key=lambda t: (t[1], t[0]))[0]
    return (x / w, y / h)


def _building_name_at(g, img, x, y, kinds):
    """v150: read the name written above the point and return which of `kinds` it is (or None).
    One OCR pass can identify any building, which is what learn_city() uses to map a whole city."""
    h, w = img.shape[:2]
    # v150: the name plate is not always tight above the building - read a wider band
    crop = img[max(0, int((y - 0.30) * h)):int((y + 0.12) * h),
               max(0, int((x - 0.30) * w)):min(w, int((x + 0.30) * w))]
    if crop is None or getattr(crop, "size", 0) == 0:
        return None
    # v150: the game window changes size (RDP resolution); aim the OCR at ~1000 px wide
    scale = max(1.2, min(4.0, 1000.0 / max(1, crop.shape[1])))
    txt = " ".join(_ocr_lines(crop, "name_scan.png", scale=round(scale, 1)))
    if not txt.strip():
        return None
    norm = _norm_text(txt)
    for kind in kinds:
        for wd in BUILDING_WORDS.get(kind, (kind,)):
            if _norm_text(wd) and _norm_text(wd) in norm:
                return kind
    return None


def _name_above(g, kind, x, y):
    """True when the label above the spot reads this building. Independent of shape/level/position."""
    return _building_name_at(g, g.screenshot(), x, y, [kind]) == kind


def learn_city(g, sleep, kinds=None):
    """v150: scan the city once and remember EVERY recognised building for this character.

    One pass maps the whole city (name -> spot) instead of one slow scan per building, so the
    next rounds click straight to the right place. Returns {kind: (x, y)}.
    """
    kinds = list(kinds or BUILDING_WORDS)
    found = {}
    log(f"  learning this city: {len(CITY_GRID)} spots, character {_char_key()}")
    for (x, y) in CITY_GRID:
        if not _in_city(g):
            recover_screen(g)
            if not _city_reset(g, sleep):
                break
        g.click_rel(x, y); sleep(1.6)
        try:
            kind = _building_name_at(g, g.screenshot(), x, y, kinds)
        except Exception as e:
            kind = None
            log(f"    (name read failed at {x:.2f},{y:.2f}: {e!r})")
        if kind:
            _bpos(kind, (x, y))
            found[kind] = (x, y)
            log(f"    {kind} -> {x:.2f},{y:.2f}")
        g.click_rel(*CITY_EMPTY); sleep(0.5)
    log(f"  learned {len(found)} building(s) for {_char_key()}: {', '.join(sorted(found)) or '-'}")
    return found


# ---------------- v455 (owner): city survey - every building, its level and its place, per character ----------------
SURVEY_GRID = [(x / 1000.0, y / 1000.0) for y in range(215, 840, 70) for x in range(160, 925, 70)]
SURVEY_DAYS = 30                                             # v481 (owner): a reading is kept for 30 days


# v481 (owner): the bot's "brain" of ONE server. What it reads about the characters (buildings, technologies, card
# names) is kept in this server's own folder inside the bot's files - state/brain/<server id>/ - which an update never
# touches and which is never sent to GitHub or to another server. Every file carries the server's name; a file that
# was copied from another server is not used.
def _brain_file(name):
    import server_config
    from common import BASE
    sid = server_config.server_id() or "server"
    d = os.path.join(BASE, "state", "brain", sid)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name), sid


def _brain_load(name, legacy=None):
    import json
    from common import BASE
    f, sid = _brain_file(name)
    try:
        d = json.load(open(f, encoding="utf-8"))
        if d.get("server") != sid:
            log(f"  ! brain: {name} belongs to server '{d.get('server')}', not to this one ({sid}) - not used")
            return {}
        return d.get("chars") or {}
    except Exception:
        pass
    if legacy:                                               # the first files lay loose in the bot's folder
        try:
            return json.load(open(os.path.join(BASE, legacy), encoding="utf-8"))
        except Exception:
            pass
    return {}


def _brain_save(name, chars):
    import json, time as _t
    f, sid = _brain_file(name)
    json.dump({"server": sid, "saved": _t.strftime("%Y-%m-%d %H:%M"), "keep_days": SURVEY_DAYS, "chars": chars},
              open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _survey_file():
    return _brain_file("buildings.json")[0]


def _survey_load():
    return _brain_load("buildings.json", "city_survey_v2.json")


def _ribbons(img):
    """The blue name ribbon of a selected building ("Siege Workshop" + "Level 13" under it) -> [(x0, y0, x1, y1)] px."""
    import cv2
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (98, 140, 110), (114, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 3)))
    n, _lab, st, _ce = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, bw, bh, a = [int(v) for v in st[i]]
        if 0.085 * w <= bw <= 0.30 * w and 0.030 * h <= bh <= 0.070 * h and a > 0.55 * bw * bh:
            cy = (y + bh / 2) / h
            if 0.10 < cy < 0.88 and not (x / w < 0.19 and cy > 0.10 and cy < 0.92 and bw < 0.12 * w):
                out.append((x, y, x + bw, y + bh))
    return out


def _city_strict(g, img):
    """Both city HUD pictures at a strict score: the three-line queue button AND the build hammer."""
    try:                                                     # v462: + the row of round blue buttons at the bottom right
        import cv2                                           # (gone in every window; the pictures alone were too strict)
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img[int(.92 * h):int(.99 * h), int(.69 * w):int(.93 * w)], cv2.COLOR_BGR2HSV)
        blue = cv2.inRange(hsv, (95, 90, 150), (120, 255, 255)).mean() / 255.0
        return 0.10 <= blue <= 0.40 and _in_city(g, img=img)
    except Exception:
        return False


def _on_bubble(img, x, y):
    """True when the spot lies on a white speech bubble (chest, help, finished troops, resources) - not tapped."""
    try:
        import cv2
        h, w = img.shape[:2]
        px, py = int(x * w), int(y * h)
        r = int(0.03 * w)
        c = cv2.cvtColor(img[max(0, py - r):py + r, max(0, px - r):px + r], cv2.COLOR_BGR2HSV)
        wh = cv2.inRange(c, (0, 0, 205), (180, 45, 255))
        n, _lab, st, _ce = cv2.connectedComponentsWithStats(wh, connectivity=8)
        return any(0.022 * w <= st[i][2] <= 0.05 * w and 0.022 * w <= st[i][3] <= 0.05 * w for i in range(1, n))
    except Exception:
        return False


SURVEY_NAMES = ("City Hall", "Castle", "Academy", "Alliance Center", "Archery Range", "Barracks", "Stable", "Siege Workshop",
                "Hospital", "Tavern", "Blacksmith", "Scout Camp", "Storehouse", "Trading Post", "Builder's Hut", "Shop",
                "Courier Station", "Lyceum of Wisdom", "Monument", "Farm", "Lumber Mill", "Quarry", "Goldmine", "Wall",
                "Watchtower", "Embassy", "Market", "Bulletin Board", "Road")


def _survey_level(g, sleep, img, r, txt=""):
    """The "Level 13" line on the ribbon's lower edge, read several ways on two frames -> the value most reads agree
    on (at least two), else None."""
    import cv2
    pat = r"(?:level|lvl|lv|evel|eve[il1]|leve)\W{0,3}(\d{1,2})\b"
    votes = {}

    def add(t):
        m = re.search(pat, t, re.I) or re.search(r"[A-Za-z]{3,}\W{0,3}(\d{1,2})\s*$", t.strip())
        if m and 1 <= int(m.group(1)) <= 25:
            votes[int(m.group(1))] = votes.get(int(m.group(1)), 0) + 1

    add(txt)
    frames = [img]
    for fi in range(2):
        im = frames[-1]
        h, w = im.shape[:2]
        cxr = (r[0] + r[2]) // 2
        for pad in (0, 2):
            ln = im[max(0, r[3] - 5 - pad):min(h, r[3] + 12 + pad), max(0, cxr - 58):min(w, cxr + 58)]
            g2 = cv2.cvtColor(ln, cv2.COLOR_BGR2GRAY)
            cl = cv2.cvtColor(255 - cv2.createCLAHE(clipLimit=3.0, tileGridSize=(2, 4)).apply(g2), cv2.COLOR_GRAY2BGR)
            for vi, (tim, sc) in enumerate(((ln, 6.0), (ln, 8.0), (cl, 6.0))):
                try:
                    add(" ".join(_ocr_lines(tim, "survey_lvl.png", scale=sc)))
                except Exception:
                    pass
        best = max(votes.items(), key=lambda kv: kv[1]) if votes else None
        if best and best[1] >= 3 and best[1] >= 0.6 * sum(votes.values()):
            return best[0]
        if fi == 0:
            sleep(0.6)
            frames.append(g.screenshot())
    best = max(votes.items(), key=lambda kv: kv[1]) if votes else None
    return best[0] if best and best[1] >= 2 and best[1] > 0.5 * sum(votes.values()) else None


SURVEY_NO_LEVEL = ("Builder's Hut", "Shop", "Courier Station", "Lyceum of Wisdom", "Monument", "Road", "Bulletin Board")


SURVEY_SKIP = ("elm", "maple", "oak", "pine", "tree", "bush", "willow", "birch", "palm", "cypress", "bamboo", "flower", "lamp")


def _survey_name(name):
    """OCR slips ("City Hau", "Lumber Mitt") -> the nearest known building name."""
    import difflib
    if name.strip().lower() in ("watt", "wail", "wali", "walt"):
        return "Wall"
    m = difflib.get_close_matches(name.strip(), SURVEY_NAMES, n=1, cutoff=0.72)
    return m[0] if m else name.strip()


def _survey_kind(name):
    n = _norm_text(name)
    for kind, words in BUILDING_WORDS.items():
        if any(_norm_text(wd) and _norm_text(wd) in n for wd in words):
            return kind
    return re.sub(r"[^a-z0-9]+", "_", n).strip("_")[:30]


def survey_restore():
    """v464: after a bot restart the dashboard still shows the saved buildings of the character the bot is on."""
    try:
        import control
        ck = _char_key()
        old = _survey_load().get(ck) or {}
        cur = control.CITY.get("buildings") or {}
        if old.get("list") and (cur.get("char") != ck or cur.get("at") != old.get("at")):
            control.CITY["buildings"] = {"char": ck, "at": old.get("at", ""), "list": old["list"]}
        elif not old.get("list") and cur.get("char") not in (None, ck):
            control.CITY.pop("buildings", None)              # never the previous character's city
        import json
        try:
            ro = _brain_load("research.json", "research_survey.json").get(ck) or {}
        except Exception:
            ro = {}
        if ro.get("economy") or ro.get("military"):
            control.CITY["research_levels"] = {"char": ck, "at": ro.get("at", ""), "economy": ro.get("economy", []),
                                               "military": ro.get("military", [])}
        elif (control.CITY.get("research_levels") or {}).get("char") not in (None, ck):
            control.CITY.pop("research_levels", None)
    except Exception:
        pass


def survey_city(g, sleep, force=False):
    """Tap a grid over the city; every tap that selects a building shows its blue ribbon with the NAME and the
    LEVEL under it. The list (name, level, place) is kept per character, sent to the dashboard, and the places of
    known buildings are remembered for the other tasks. Nothing is pressed but the buildings themselves; a window
    that opens is closed. Runs once per character, then again after SURVEY_DAYS days."""
    import control, json, time as _t, cv2
    from common import BASE
    ck = _char_key()
    store = _survey_load()
    old = store.get(ck) or {}
    if not force and old.get("ts") and _t.time() - old["ts"] < SURVEY_DAYS * 86400 and old.get("list"):
        control.CITY["buildings"] = {"char": ck, "at": old.get("at", ""), "list": old["list"]}
        log(f"  - city survey: {len(old['list'])} building(s) of {ck} known since {old.get('at')}")
        return True
    if not _city_reset(g, sleep):
        log("  ! city survey: the city view did not open"); return False
    log(f"  city survey: {len(SURVEY_GRID)} spots, character {ck}")
    found, dbg = [], os.path.join(BASE, "claude_out", "survey")
    os.makedirs(dbg, exist_ok=True)
    for k, (x, y) in enumerate(SURVEY_GRID):
        if (x < 0.14 and 0.26 < y < 0.64) or (x > 0.925 and y < 0.46):       # quest list / armies list
            continue
        # v461 SAFETY: a tap is made only on the plain city. The first survey tapped the tavern's chest bubble, the
        # tavern opened, the loose city check still said "city" and the grid went on tapping INSIDE the tavern (a
        # free silver chest was opened). Now both city HUD pictures must match strictly before every tap, bubbles
        # are not tapped, and anything that opens is closed at once - else the survey stops.
        pre = g.screenshot()
        if not _city_strict(g, pre):
            recover_screen(g); sleep(1.5)
            pre = g.screenshot()
            if not _city_strict(g, pre):
                log("  ! city survey: the plain city is not showing - stopped here (what was read is kept)")
                break
        if _on_bubble(pre, x, y):                            # v465 (owner: the Tavern and a Hospital were missed) - a
            y2 = y + 0.085                                   # bubble hangs over its building: tap the building under it
            if y2 > 0.86 or _on_bubble(pre, x, y2):
                continue
            y = y2
        g.click_rel(x, y); sleep(1.5)
        img = g.screenshot()
        if not _city_strict(g, img):                         # the tap opened a window - close it, read nothing
            recover_screen(g); sleep(1.0)
            continue
        h, w = img.shape[:2]
        rb = [r for r in _ribbons(img) if abs((r[0] + r[2]) / 2 / w - x) < 0.20 and -0.30 < (r[1] + r[3]) / 2 / h - y < 0.08]
        if k % 6 == 0:
            try:
                cv2.imwrite(os.path.join(dbg, f"frame_{k}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            except Exception:
                pass
        if not rb:
            continue
        r = min(rb, key=lambda r: abs((r[0] + r[2]) / 2 / w - x) + abs((r[1] + r[3]) / 2 / h - y))
        crop = img[max(0, r[1] - 4):min(h, r[3] + int(0.045 * h)), max(0, r[0] - 12):min(w, r[2] + 12)]
        lines = _ocr_lines(crop, "survey_ocr.png", scale=3.0)
        txt = " | ".join(lines)
        name = next((l.strip() for l in lines if re.search(r"[A-Za-z\u0600-\u06ff]{3,}", l)
                     and not re.match(r"\W*(level|lvl|lv)\b", l.strip(), re.I)), "")
        name = re.sub(r"\s*(level|lvl)\W*\d*\s*$", "", name, flags=re.I).strip(" |-")
        if not name:
            try:
                if len(os.listdir(dbg)) < 80:
                    cv2.imwrite(os.path.join(dbg, f"noname_{k}.png"), crop)
            except Exception:
                pass
            continue
        name = _survey_name(name)
        if name.strip().lower() in SURVEY_SKIP or name not in SURVEY_NAMES:
            if name not in SURVEY_NAMES and name.strip().lower() not in SURVEY_SKIP:
                log(f"    city survey: '{name}' is not a known building (tree, statue, commander) - left out")
            continue                                         # v480: trees, statues and commanders are not buildings
        if any(abs(b["rx"] - (r[0] + r[2]) / 2 / w) < 0.035 and abs(b["ry"] - (r[1] + r[3]) / 2 / h) < 0.035
               and (b.get("level") is not None or b["name"] in SURVEY_NO_LEVEL) for b in found):
            continue                                         # this building is already read
        lvl = None
        if name not in SURVEY_NO_LEVEL:                      # v469: one OCR read was a coin toss (13 / 15, 17 / 18, or
            lvl = _survey_level(g, sleep, img, r, txt)       # nothing) - several reads of the level line, majority wins
        if lvl is None:
            try:
                if len(os.listdir(dbg)) < 80:
                    cv2.imwrite(os.path.join(dbg, f"nolevel_{k}.png"), crop)
            except Exception:
                pass
        rx, ry = (r[0] + r[2]) / 2 / w, (r[1] + r[3]) / 2 / h
        dup = next((b for b in found if abs(b["rx"] - rx) < 0.035 and abs(b["ry"] - ry) < 0.035), None)
        if dup:
            if dup.get("level") is None and lvl is not None:
                dup["level"] = lvl
            continue
        found.append({"name": name[:40], "kind": _survey_kind(name), "level": lvl,
                      "x": round(x, 3), "y": round(y, 3), "rx": rx, "ry": ry})
        log(f"    city survey: {name} level {lvl if lvl is not None else '?'} at {x:.2f},{y:.2f}")
    try:
        recover_screen(g)
        g.click_rel(*CITY_EMPTY); sleep(0.8)
    except Exception:
        pass
    lst = [{k2: v for k2, v in b.items() if k2 not in ("rx", "ry")} for b in found]
    for b in lst:                                            # v469: a level not read this time is kept from the last
        if b.get("level") is None:                           # survey (same building at the same place)
            pb = next((o for o in (old.get("list") or []) if o.get("name") == b["name"] and o.get("level")
                       and abs(o.get("x", 9) - b["x"]) < 0.09 and abs(o.get("y", 9) - b["y"]) < 0.10), None)
            if pb:
                b["level"] = pb["level"]
    for o in (old.get("list") or []):                        # v472: a building seen last time and missed now (a bubble
        if not any(b["name"] == o.get("name") and abs(b["x"] - o.get("x", 9)) < 0.09 and abs(b["y"] - o.get("y", 9)) < 0.10
                   for b in lst) and o.get("name") and o.get("seen", 0) < 3:      # was over it) stays for three surveys
            lst.append(dict(o, seen=o.get("seen", 0) + 1))
    lst.sort(key=lambda b: (b["kind"], -(b["level"] or 0)))
    if not lst:
        log("  ! city survey: no building name was read"); return False
    at = _t.strftime("%Y-%m-%d %H:%M")
    store[ck] = {"ts": _t.time(), "at": at, "list": lst}
    try:
        _brain_save("buildings.json", store)
    except Exception as e:
        log(f"  ! city survey: not saved ({e!r})")
    control.CITY["buildings"] = {"char": ck, "at": at, "list": lst}
    for b in lst:                                            # the other tasks find these buildings at once
        if b["kind"] in BUILDING_WORDS:
            try:
                _bpos(b["kind"], (b["x"], b["y"]))
            except Exception:
                pass
    ch = next((b for b in lst if b["kind"] == "city_hall" and b.get("level")), None)
    if ch:
        control.CITY["city_hall_level"] = ch["level"]
        try:
            ch_locks()
        except Exception:
            pass
    log(f"  city survey: kept for {SURVEY_DAYS} days in this server's own file {os.path.relpath(_survey_file(), os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(_survey_file())))))}")
    log(f"  city survey: {len(lst)} building(s) of {ck}: " + ", ".join(f"{b['name']} {b['level'] or '?'}" for b in lst)[:900])
    return True


# ---------------- v465 (owner): research survey - every technology and its level, per character ----------------
def _research_file():
    return _brain_file("research.json")[0]


TECH_NAMES = (
    "Quarrying", "Irrigation", "Handcart", "Masonry", "Handsaw", "Sickle", "Chisel", "Metallurgy", "Writing", "Wheel", "Jewelry",
    "Placer Mining", "Multilayer Structure", "Metalworking", "Plow", "Sawmill", "Scythe", "Engineering", "Mathematics", "Whipsaw",
    "Stone Saw", "Open-pit Quarry", "Carriage", "Machinery", "Coinage", "Shaft Mining", "Cutting & Polishing",
    "Military Discipline", "Swordsman", "Bowman", "Light Cavalry", "Arcuballista", "Iron Working", "Improved Fletching",
    "Horsemanship", "Flaming Projectile", "Buckler", "Spearman", "Tracking", "Leather Armor", "Composite Bowman", "Scale Armor",
    "Heavy Cavalry", "Pathfinding", "Enhanced Axle", "Combat Tactics", "Camouflage", "Defensive Formation", "Herbal Medicine",
    "Mangonel", "Long Swordsman", "Chu-Ko-Nu", "Cartography", "Knight", "Ballista", "Wootz Steel", "Scutum", "Bodkin Arrows",
    "Pavise", "Medical Corps", "Stirrups", "Plate Armor", "Ballistics", "Heavy Frame", "Encampment", "Trebuchet")


def _tech_name(nm, tab=None):
    """OCR slips ("Ptow", "M%hinery", "Heavy Cav airy", "tilayer") -> the known technology name (v480: of this tab)."""
    import difflib
    k = re.sub(r"[^a-z]", "", nm.lower())
    pool = TECH_NAMES[:27] if tab == "economy" else TECH_NAMES[27:] if tab == "military" else TECH_NAMES
    keys = {re.sub(r"[^a-z]", "", t.lower()): t for t in pool}
    if k in keys:
        return keys[k]
    m = difflib.get_close_matches(k, list(keys), n=1, cutoff=0.62)
    if m:
        return keys[m[0]]
    if len(k) >= 5:
        sub = [t for kk, t in keys.items() if k in kk]
        if len(sub) == 1:
            return sub[0]
    return nm


def survey_research(g, sleep, force=False):
    """Open the Academy's technology tree (Queue Overview -> Tech Research -> the flask button), walk both tabs page
    by page and read every technology's NAME and LEVEL ("4/10" on its bar). Nothing is researched: no node is
    pressed. Kept per character; again after SURVEY_DAYS days."""
    import control, json, time as _t, cv2, numpy as _np
    import queue_manager as _qm, bar_digits
    from common import BASE
    ck = _char_key()
    store = _brain_load("research.json", "research_survey.json")
    old = store.get(ck) or {}
    if not force and old.get("ts") and _t.time() - old["ts"] < SURVEY_DAYS * 86400 and (old.get("economy") or old.get("military")):
        control.CITY["research_levels"] = {"char": ck, "at": old.get("at", ""), "economy": old.get("economy", []),
                                           "military": old.get("military", [])}
        log(f"  - research survey: {len(old.get('economy', []))} economic + {len(old.get('military', []))} military "
            f"technologies of {ck} known since {old.get('at')}")
        return True
    if _qm.open_panel(g, sleep) is None or not _qm.tap_row(g, sleep, "research"):
        log("  ! research survey: the Tech Research row was not found"); recover_screen(g); return False
    sleep(2.5)
    btns = _qm.menu_buttons(g)
    if btns:
        g.click_rel(*btns[-1]); sleep(3.0)                   # the flask is the right-most button (busy or idle)
    else:                                                    # v479: an idle Academy shows its Research button glowing
        try:
            cv2.imwrite(os.path.join(BASE, "claude_out", "rs_after_tap.png"), g.screenshot())
        except Exception:
            pass
        glow = _qm.glowing_button(g)
        if glow:
            g.click_rel(*glow); sleep(3.0)
        else:
            log("    research survey: no Academy button seen - going on in case its window is already open")
    img = g.screenshot()
    h, w = img.shape[:2]
    x = g.find_image("btn_x", 0.8, img=img)
    reg = cv2.cvtColor(img[int(0.60 * h):int(0.74 * h), int(0.58 * w):int(0.78 * w)], cv2.COLOR_BGR2HSV)
    if cv2.inRange(reg, (88, 150, 180), (105, 255, 255)).mean() / 255.0 > 0.30 and x:
        g.click_rel(*x[0]); sleep(2.0)                       # the suggested technology's window lies over the tree
    dbg = os.path.join(BASE, "claude_out", "survey")
    os.makedirs(dbg, exist_ok=True)
    out = {}
    for tab, ty in (("economy", 0.37), ("military", 0.461)):
        g.click_rel(0.19, ty); sleep(2.5)
        for _ in range(7):                                   # to the start of the tree
            _drag(g, 0.30, 0.52, 0.72, 0.52, 0.4); sleep(0.7)
        techs, stale = [], 0
        for page in range(14):
            img = g.screenshot()
            x0, y0 = int(0.225 * w), int(0.26 * h)
            crop = img[y0:int(0.80 * h), x0:int(0.775 * w)]
            if page < 3:
                try:
                    cv2.imwrite(os.path.join(dbg, f"research_{tab}_{page}.png"), img)
                except Exception:
                    pass
            bb, gg, rr = [crop[:, :, i].astype(int) for i in range(3)]
            bm = ((bb > 110) & (rr < 80) & (gg < 150) & (gg > 40)).astype(_np.uint8) * 255
            n_, _l, st_, _c = cv2.connectedComponentsWithStats(bm)
            bars = [tuple(int(v) for v in st_[i][:4]) for i in range(1, n_) if st_[i][2] > 30 and 4 <= st_[i][3] <= 20]
            boxes = _ocr_boxes(crop, "rs_page.png", 2.0) if bars else []
            new = 0
            for (bx, by, bw, bh) in bars:
                nm = " ".join(b[4] for b in sorted(boxes, key=lambda b: b[0])
                              if by - 26 <= (b[1] + b[3]) / 2 <= by - 2 and b[2] > bx - 6 and b[0] < bx + bw + 40).strip()
                nm = re.sub(r"\s+", " ", nm)[:40]
                if len(re.sub(r"[^A-Za-z]", "", nm)) < 3:
                    continue
                nm = _tech_name(nm, tab)
                lv = mx = None
                for th in (170, 140, 120):
                    rd = bar_digits.read_text(crop[max(0, by - 3):by + bh + 3, max(0, bx - 4):bx + bw + 4], 0.60, th)
                    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", rd[0]) if rd else None
                    if m and int(m.group(1)) <= int(m.group(2)):
                        lv, mx = int(m.group(1)), int(m.group(2)); break
                key = re.sub(r"[^a-z]", "", nm.lower())
                cur = next((t for t in techs if t["key"] == key), None)
                if cur:
                    if cur["level"] is None and lv is not None:
                        cur["level"], cur["max"] = lv, mx
                    continue
                techs.append({"key": key, "name": nm, "level": lv, "max": mx}); new += 1
            stale = stale + 1 if not new else 0
            if stale >= 2:
                break
            _drag(g, 0.70, 0.52, 0.40, 0.52, 0.5); sleep(1.2)
        out[tab] = [{k2: v for k2, v in t.items() if k2 != "key"} for t in techs]
        log(f"  research survey: {tab}: {len(techs)} technologies: " + ", ".join(
            f"{t['name']} {t['level'] if t['level'] is not None else '?'}/{t['max'] or '?'}" for t in techs)[:700])
    recover_screen(g); sleep(1); recover_screen(g)
    if not (out.get("economy") or out.get("military")):
        log("  ! research survey: no technology was read"); return False
    at = _t.strftime("%Y-%m-%d %H:%M")
    store[ck] = {"ts": _t.time(), "at": at, "economy": out.get("economy", []), "military": out.get("military", [])}
    try:
        _brain_save("research.json", store)
    except Exception as e:
        log(f"  ! research survey: not saved ({e!r})")
    control.CITY["research_levels"] = {"char": ck, "at": at, "economy": out.get("economy", []), "military": out.get("military", [])}
    return True


def _building_probe(g, sleep, kind):
    """probe(x, y) for _scan_building: the label above the clicked spot must read this building."""
    def probe(x, y):
        g.click_rel(x, y); sleep(2)
        if _name_above(g, kind, x, y):
            return True
        recover_screen(g)
        return False
    return probe



# ---------------- v312: recognise buildings by their PICTURE (no saved click coordinates) ----------------
# builtin_templates/buildings/<kind>*.png - pictures of each building (the owner's screenshots, cropped to the
# building body, without the ready-bubble). Cities differ per character and the camera moves, so the bot looks
# for the building itself on the screen at several sizes and clicks its centre.
BUILDING_PIC_KINDS = ("tavern", "hospital", "blacksmith", "scout_camp", "builders_hut", "merchant", "vip_shop", "farm")
_BPIC = {"tpl": {}, "scale": {}}
BPIC_MIN = {"merchant": 0.75, "vip_shop": 0.75, "hospital": 0.70}   # stricter where look-alikes exist
# v313: the small bubble above a building (tavern chest, merchant "A", scout telescope, forge...) looks the SAME
# in every civilization, while the buildings themselves change (a Chinese city looks nothing like a French one).
BUBBLE_MIN = {"tavern": 0.80, "merchant": 0.80, "scout_camp": 0.80, "blacksmith": 0.80, "vip_shop": 0.85,
              "hospital": 0.85, "builders_hut": 0.62}


def _building_pics(kind):
    """Building-body pictures: buildings/<kind>*.png (own recordings in templates/buildings first)."""
    import glob, cv2
    from common import BUILTIN_DIR, TEMPL_DIR
    if kind not in _BPIC["tpl"]:
        files = []
        for d in (os.path.join(TEMPL_DIR, "buildings"), os.path.join(BUILTIN_DIR, "buildings")):
            files += sorted(glob.glob(os.path.join(d, kind + "*.png")))
        _BPIC["tpl"][kind] = [t for t in (cv2.imread(f) for f in files) if t is not None]
    return _BPIC["tpl"][kind]


def _bubble_pics(kind):
    return _building_pics("bubble_" + kind)


def find_building_pics(g, kind, img=None, min_score=None, many=False, bubble=False):
    """Where is <kind> on the city screen? Multi-scale picture match (building width 55-180 px on a 946 px wide
    game, scaled to the real game size). Returns [(rel_x, rel_y, score)] best first ([] when not seen)."""
    import cv2, numpy as np
    tpls = _bubble_pics(kind) if bubble else _building_pics(kind)
    if not tpls:
        return []
    if min_score is None:
        min_score = BUBBLE_MIN.get(kind, 0.80) if bubble else BPIC_MIN.get(kind, 0.62)
    px_lo, px_hi = (22, 60) if bubble else (55, 180)
    if img is None:
        img = g.screenshot()
    H0, W0 = img.shape[:2]
    if W0 > 700:                                              # half size: 4x faster, buildings stay 30-90 px wide
        img = cv2.resize(img, (W0 // 2, H0 // 2), interpolation=cv2.INTER_AREA)
    H, W = img.shape[:2]
    gw = W / 946.0
    hits = []
    for t in tpls:
        th, tw = t.shape[:2]
        known = _BPIC["scale"].get((kind, bubble, tw))
        lo, hi = px_lo * gw / tw, px_hi * gw / tw
        scales = (np.arange(max(lo, known * 0.9), min(hi, known * 1.1) + 1e-9, 0.01 * (known / 0.15))
                  if known else np.geomspace(lo, hi, 24))
        best = None
        for sc in scales:
            tt = cv2.resize(t, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
            if tt.shape[0] < 10 or tt.shape[0] >= H or tt.shape[1] >= W:
                continue
            r = cv2.matchTemplate(img, tt, cv2.TM_CCOEFF_NORMED)
            if many:
                ys, xs = np.where(r >= min_score)
                for y, x in zip(ys, xs):
                    hits.append(((x + tt.shape[1] / 2) / W, (y + tt.shape[0] / 2) / H, float(r[y, x])))
            _, mv, _, ml = cv2.minMaxLoc(r)
            if best is None or mv > best[0]:
                best = (mv, sc, ml, tt.shape[:2])
        if best and best[0] >= min_score:
            mv, sc, (x, y), (h, w) = best
            _BPIC["scale"][(kind, bubble, tw)] = sc                   # the same server keeps the same zoom
            if not many:
                hits.append(((x + w / 2) / W, (y + h / 2) / H, float(mv)))
    hits.sort(key=lambda h: -h[2])
    out = []                                                  # one hit per building (drop near-duplicates)
    for h in hits:
        if all(abs(h[0] - o[0]) > 0.04 or abs(h[1] - o[1]) > 0.06 for o in out):
            out.append(h)
    return out


def building_by_picture(g, sleep, kind, verify=None, tries=2):
    """Click <kind> where its picture is seen. verify(x, y) -> True when the right window/name appeared
    (default: the building name above the spot). Returns (x, y) or None. Nothing is saved."""
    for attempt in range(tries):
        if attempt:
            _city_reset(g, sleep)
        img = g.screenshot()
        # v313: the bubble first (same in every civilization) - the building sits just under it
        pts = [(x, min(0.92, y + 0.07), sc) for (x, y, sc) in find_building_pics(g, kind, img=img, bubble=True)]
        pts += find_building_pics(g, kind, img=img)
        if not pts:
            continue
        for (x, y, sc) in pts[:3]:
            if not (0.03 < x < 0.97 and 0.10 < y < 0.86) or (x > 0.86 and y > 0.70):
                continue                                     # bottom bar / map-and-build buttons: not the building
            log(f"  {kind}: seen by picture at {x:.3f},{y:.3f} (match {sc:.2f})")
            if verify is not None:
                if verify(x, y):
                    return (x, y)
            else:
                g.click_rel(x, y); sleep(2)
                if kind not in BUILDING_WORDS or _name_above(g, kind, x, y):
                    return (x, y)
            recover_screen(g)
    return None

# ---------------- v337: which buildings exist at the account's City Hall level (owner's knowledge) ----------------
# city_buildings.json: {"2": {"storehouse": 1, "city_hall": 1, "tavern": 1, "barracks": 1, "farm": 1, "hospital": 1,
# "builders_hut": 1}}. With a known City Hall level the bot never looks for a building that cannot exist yet.
ROUTINE_NEEDS = {"research": "academy", "materials": "blacksmith", "scout": "scout_camp", "vip_shop": "shop",
                 "alliance_help": "alliance_center", "alliance_tech": "alliance_center", "alliance_gifts": "alliance_center",
                 "rally_fort": "alliance_center", "join_rally": "alliance_center", "merchant": "merchant",
                 "sunset_canyon": "sunset_canyon", "tavern": "tavern", "heal": "hospital"}
# v521 (owner): activities the game opens at a City Hall level, whatever is built - gem gathering from 16,
# alliance help from 4. Locked in the dashboard with the reason and never started by the bot below that level.
ROUTINE_MIN_CH = {"gather_gems": 16, "alliance_help": 4, "tavern_legendary": 8,    # v522: legendary chest from 8
                  "read_marches": 3}   # v531 (owner): the armies button on the right is not there at City Hall 2
LOCK_NAMES = {"gather_gems": "جمع الجواهر", "alliance_help": "مساعدة التحالف", "tavern_legendary": "صندوق الحانة الأسطوري",
              "read_marches": "الجيوش المرسلة", "research": "البحث العلمي", "materials": "إنتاج المواد", "scout": "الكشافة",
              "vip_shop": "متجر VIP", "alliance_tech": "تبرعات التحالف", "alliance_gifts": "هدايا التحالف",
              "rally_fort": "حشد الحصون", "join_rally": "الانضمام للحشود", "merchant": "التاجر الغامض",
              "sunset_canyon": "وادي الغروب", "tavern": "صناديق الحانة", "heal": "علاج الجرحى",
              "stone": "الحجر", "gold": "الذهب", "queue_overview": "مراقب الطوابير"}


def ch_blocked(name):
    """The City Hall level <name> needs when the known level is below it, else None."""
    need = ROUTINE_MIN_CH.get(name)
    lv = city_hall_level()
    return need if (need and lv and lv < need) else None


UNIT_NEEDS = {"infantry": "barracks", "archer": "archery_range", "cavalry": "stable", "siege": "siege_workshop"}


def city_hall_level():
    """The City Hall level the bot read in the game (per character), else the one set for the server."""
    import control as _c
    for v in (_c.CITY.get("city_hall_level"), (getattr(_c, "data", None) or {}).get("city_hall_level")):
        try:
            if int(v or 0) > 0:
                return int(v)
        except Exception:
            pass
    return 0


CH_LOCK_NAMES = {"academy": "البحث العلمي (الأكاديمية)", "blacksmith": "إنتاج المواد (الحداد)", "scout_camp": "الكشافة",
                 "shop": "متجر VIP", "alliance_center": "مركز التحالف", "archery_range": "الرماة",
                 "stable": "الفرسان", "siege_workshop": "الحصار", "merchant": "التاجر الغامض",
                 "sunset_canyon": "وادي الغروب", "tavern": "الحانة", "hospital": "المستشفى"}


def ch_locks():
    """v343: what the dashboard locks for the current City Hall level - {routine: building} + units."""
    import control as _c
    try:                                                     # v669: a level below what this city can have is dropped
        fl, why = _ch_floor()
        cur = int(_c.CITY.get("city_hall_level") or 0)
        if cur and cur < fl:
            log(f"  ! City Hall level {cur} is not believed - at least level {fl} ({why}); the locks of level {cur} are lifted")
            _c.CITY["city_hall_level"] = None
    except Exception:
        pass
    lv = city_hall_level()
    out = {"level": lv, "routines": {}, "units": []}
    if lv:
        out["routines"] = {r: b for r, b in ROUTINE_NEEDS.items() if not has_building(b)}
        for r, need in ROUTINE_MIN_CH.items():
            if lv < need:
                out["routines"][r] = f"ch:{need}"
            elif r == "alliance_help":
                out["routines"].pop(r, None)                  # the owner's rule: open from level 4
        out["units"] = [u for u, b in UNIT_NEEDS.items() if not has_building(b)]
        if "read_marches" in out["routines"]:               # v531: nothing to read below that level - no invented armies
            _c.CITY["marches"] = []
            _c.CITY["deployed_marches_summary"] = {"active": 0, "total": march_total(_c.CITY.get("marches_max")), "locked": True}
    _c.CITY["ch_locks"] = out
    try:
        _locks_opened(out)
    except Exception as e:
        log(f"    (lock notice failed: {e!r})")
    return out


def _locks_opened(out):
    """v531 (owner): when something that was locked for this character opens (the City Hall went up, a building was
    built), the customer gets a notification that says what opened and why."""
    import control as _c
    lv = out.get("level")
    if not lv:
        return
    p = os.path.join(BASE, "locks_seen.json")
    d = load_json(p, {}) if os.path.isfile(p) else {}
    ck = _char_key()
    now = dict(out.get("routines") or {})
    f = _c.CITY.get("ch_facts") or {}
    if f.get("stone") is False:
        now["stone"] = f"ch:{f.get('stone_from')}"
    if f.get("gold") is False:
        now["gold"] = f"ch:{f.get('gold_from')}"
    q = _c.CITY.get("queue_overview") or {}
    if q.get("available") is False:
        now["queue_overview"] = "game"
    old = (d.get(ck) or {}).get("locks")
    if isinstance(old, dict):
        # v537: stone / gold / queue monitor are known only after their own reading. On 4 Dec the locks were
        # compared right after a restart, before those facts existed, and three false "opened" notices went out.
        # Not known now = unchanged.
        if f.get("ch") != lv or f.get("stone") is None:
            for k in ("stone", "gold"):
                if k in old:
                    now[k] = old[k]
        if q.get("available") is None and "queue_overview" in old:
            now["queue_overview"] = old["queue_overview"]
        for k, why in old.items():
            if k in now:
                continue
            nm = LOCK_NAMES.get(k, k)
            m = re.match(r"ch:(\d+)$", str(why))
            if m:
                txt = f"🔓 تم فتح «{nm}»: قاعة المدينة وصلت المستوى {lv} (كان يحتاج المستوى {m.group(1)})."
            elif why == "game":
                txt = f"🔓 تم فتح «{nm}»: ظهر الزر في اللعبة عند قاعة المدينة مستوى {lv}."
            else:
                txt = f"🔓 تم فتح «{nm}»: المبنى المطلوب صار موجوداً في المدينة (قاعة المدينة مستوى {lv})."
            notify("info", txt)
    if old != now:
        d[ck] = {"locks": now, "level": lv, "at": time.time()}
        save_json(p, d)


def read_city_hall(g, sleep):
    """v343 (owner): read the City Hall level - tap the City Hall (found by its name plate) and read 'Lv. N'."""
    import control as _c
    try:
        # v664: a City Hall that was not found is not looked for again for 6 hours. The grid scan already waited,
        # but the dozen candidate spots were tapped at the start of EVERY round - on Crownss one of them opens the
        # kingdom's history page, which BACK does not close: ten minutes lost per round (7 Dec).
        if time.time() - float(_bpos("city_hall_fail2") or 0) < 6 * 3600:
            ch_from_survey()
            return True
        # v689 (Crownss, 7 Dec 19:43-19:49): after the 6 hours the whole city grid was tapped again for 6 minutes
        # (dozens of taps on buildings) although the survey already knows the level. Known level -> no search.
        if not _bpos("city_hall") and (ch_from_survey() or city_hall_level()):
            # v700: a level already known (survey, profile, ch_levels.json) is enough - W85's city was searched
            # tap by tap for 6 minutes although its level 21 is known
            log(f"  - read_city_hall: level {city_hall_level()} known, its building not found before - the city is not searched")
            return True
    except Exception:
        pass
    _city_reset(g, sleep)
    spot = find_building(g, sleep, "city_hall")
    if not spot:
        # v714 (vps-04, 7-8 Dec: "City Hall was not found" 38 times in 6 h): the 6-hour rest above was written only by
        # the grid search, which is off since v702 - so the City Hall was looked for again in every round. Written here.
        try:
            _bpos("city_hall", fail=time.time())
        except Exception:
            pass
        if not ch_from_survey():                             # v517: a young city - the survey's ribbon has the level
            log("  ! read_city_hall: the City Hall was not found - next look in 6 hours")
        return True
    x, y = spot
    lv = None
    for attempt in range(2):
        img = g.screenshot(); h, w = img.shape[:2]
        crop = img[max(0, int((y - 0.32) * h)):int((y + 0.14) * h), max(0, int((x - 0.32) * w)):min(w, int((x + 0.32) * w))]
        lines = _ocr_lines(crop, "city_hall_lv.png", scale=round(max(1.2, min(4.0, 1000.0 / max(1, crop.shape[1]))), 1))
        txt = " | ".join(lines)
        m = (re.search(r"\bl\s*v\s*l?\s*\.?\s*:?\s*(\d{1,2})\b", txt, re.I) or re.search(r"level\s*:?\s*(\d{1,2})\b", txt, re.I)
             or re.search(r"city\s*hall\D{0,6}(\d{1,2})\b", txt, re.I))
        if m and 1 <= int(m.group(1)) <= 25:
            lv = int(m.group(1))
            break
        log(f"    read_city_hall: no level in {txt[:120]!r}")
        g.click_rel(x, y); sleep(1.6)
    recover_screen(g)
    if lv:
        _ch_set(lv)
    elif not ch_from_survey():
        log("  ! read_city_hall: could not read the level")
    return True


def _ch_floor():
    """v669: the lowest City Hall level this character can have -> (level, why). Its highest level ever read (a City
    Hall never goes down), the level its armies need (2 from 5, 3 from 11, 4 from 17, 5 from 22) and the level that
    puts gold / stone in the resource bar (the bar shows them only once the Goldmine / Quarry can be built)."""
    import control as _c
    fl, why = 0, ""
    try:
        m = int((_brain_load("ch_levels.json").get(_char_key()) or {}).get("max") or 0)
        if m > fl:
            fl, why = m, f"it was read as {m} before"
    except Exception:
        pass
    try:
        n = max(len(_c.CITY.get("marches") or []), len(_c.CITY.get("deployed_marches") or []))
        need = {2: 5, 3: 11, 4: 17}.get(n, 22 if n >= 5 else 0)
        if need > fl:
            fl, why = need, f"{n} armies are out"
    except Exception:
        pass
    try:
        sf, gf = unlock_levels()
        r = _c.RESOURCES or {}
        for k, lvl in (("gold", gf), ("stone", sf)):
            if int(r.get(k) or 0) > 0 and int(lvl or 0) > fl:
                fl, why = int(lvl), f"the city holds {k}"
    except Exception:
        pass
    return fl, why


def _ch_set(lv, src=""):
    """The City Hall level is known: publish it and everything that follows from it."""
    import control as _c
    fl, why = _ch_floor()
    if lv < fl:
        # v669 (W85, 7 Dec): a survey spot gave 'City Hall level 2' for a city that holds 82M gold - every lock
        # followed it (1 march, no stone / gold, legendary chest 'opens at level 8', new-building run).
        log(f"  ! read_city_hall: level {lv}" + (f" ({src})" if src else "") + f" is not believed - this City Hall is at "
            f"least level {fl} ({why}); the level stays {_c.CITY.get('city_hall_level') or 'not read'}")
        if (_c.CITY.get("city_hall_level") or 0) and int(_c.CITY.get("city_hall_level") or 0) < fl:
            _c.CITY["city_hall_level"] = None
        return
    try:
        d = _brain_load("ch_levels.json")
        if lv > int((d.get(_char_key()) or {}).get("max") or 0):
            d[_char_key()] = {"max": lv, "at": time.strftime("%Y-%m-%d %H:%M")}
            _brain_save("ch_levels.json", d)
    except Exception:
        pass
    old = _c.CITY.get("city_hall_level")
    _c.CITY["city_hall_level"] = lv
    _c.CITY["city_hall_read"] = time.strftime("%Y-%m-%d %H:%M")
    log(f"  read_city_hall: City Hall level {lv}" + (f" ({src})" if src else "") + (f" (was {old})" if old and old != lv else ""))
    ch_locks()
    try:
        qo_publish()                                      # v513: the dashboard learns whether the Queue monitor is open at this level
        f = ch_facts()                                    # v514: march total, stone / gold by this level
        s_ = _c.CITY.get("deployed_marches_summary")
        if isinstance(s_, dict):
            s_["total"] = march_total(_c.CITY.get("marches_max"))
        log(f"  brain: City Hall {lv} -> {f['marches']} march slot(s); stone {'open' if f['stone'] else 'from level %s' % f['stone_from']}, gold {'open' if f['gold'] else 'from level %s' % f['gold_from']}")
    except Exception:
        pass


def _survey_spots(kind):
    """Places of <kind> in this character's last city survey, read this time (not carried over)."""
    try:
        lst = (_survey_load().get(_char_key()) or {}).get("list") or []
        return [b for b in lst if b.get("kind") == kind and not b.get("seen")]
    except Exception:
        return []


def ch_from_survey(max_age=24 * 3600):
    """v517 (3 Dec, a new account at City Hall 2): the City Hall of a young city is a hut no saved picture or place
    matches, so read_city_hall found nothing and every lock stayed 'unknown'. The city survey taps it anyway and
    reads 'Level N' from its ribbon - that level is used. True when a level was set."""
    try:
        ent = _survey_load().get(_char_key()) or {}
        if not ent.get("ts") or time.time() - float(ent["ts"]) > max_age:
            return False
        b = next((b for b in _survey_spots("city_hall") if b.get("level")), None)
        if not b or not 1 <= int(b["level"]) <= 25:
            return False
        _ch_set(int(b["level"]), "from the city survey")
        return True
    except Exception:
        return False


SMART["read_city_hall"] = read_city_hall


def own_chars():
    """The names this account's characters are filed under (card name and dashboard name), or None when the
    character list has not been read yet. v522: 'today's rewards' and 'my gains' showed a column for the previous
    customer's character and one called 'default' (3 Dec)."""
    import control
    names = [str(c.get("name")) for c in (control.CITY.get("characters") or []) if isinstance(c, dict) and c.get("name")]
    if not names:
        return None
    al = {}
    try:
        al = _char_alias() or {}
    except Exception:
        pass
    return set(names) | {str(al[n]) for n in names if al.get(n)}


def scrub_foreign_chars():
    """v522, once per server that changed account before v522: per-character records filed under a name that is not
    one of this account's characters (the old character's name, 'default') are removed from the bot's files."""
    import json
    mark = os.path.join(BASE, "account_scrub_v522.json")
    if os.path.exists(mark):
        return
    if not os.path.isdir(os.path.join(BASE, "old_account")):
        save_json(mark, {"at": time.time(), "n": 0}); return
    own = own_chars()
    if own is None:
        return                                               # characters not read yet - try at the next start
    n = 0
    try:
        p = os.path.join(BASE, "daycheck.json")
        if os.path.isfile(p):
            d = load_json(p, {})
            for k in [k for k in (d.get("chars") or {}) if k not in own]:
                d["chars"].pop(k); n += 1
            save_json(p, d)
        d = _stats_load()
        for k in [k for k in (d.get("by_char") or {}) if k not in own]:
            d["by_char"].pop(k); n += 1
        _stats_save(d)
    except Exception as e:
        log(f"  ! privacy: scrub: {e!r}")
    if n:
        log(f"  privacy: {n} per-character record(s) filed under a name that is not this account's were removed")
    save_json(mark, {"at": time.time(), "n": n})


def purge_old_rotation_notes():
    """v521, once: the notification 'character rotation: now on <old character>' written right after the new account
    signed in (v511 still used the old list) stayed in the dashboard."""
    mark = os.path.join(BASE, "account_notes_v521.json")
    if os.path.exists(mark):
        return
    try:
        if os.path.isdir(os.path.join(BASE, "old_account")):
            d = _stats_load()
            keep = [x for x in (d.get("notes") or []) if "تبديل الشخصيات" not in str(x.get("text"))]
            if len(keep) != len(d.get("notes") or []):
                d["notes"] = keep
                _stats_save(d)
                log("  privacy: rotation notices that named the previous account's character were removed")
    except Exception as e:
        log(f"  ! privacy: notes not cleaned: {e!r}")
    save_json(mark, {"at": time.time()})

# ---------- v514 BUILD-01 (owner): build the NEW buildings a City Hall level opens ----------
# The Build menu (key B, the hammer button) lists every building as a card: a coloured card with "Built x/y" can be
# built while x < y; a grey card says "Upgrade City Hall to Level N to unlock!". Pressing a coloured card moves to
# the city with the building on a free place and two round buttons - green ✔ and red ✖. The bot presses ✔.
# Before every press it reads the card (name, x/y) and writes it down, so a building that is already there is
# crossed off and never pressed twice. Only the ECONOMIC and MILITARY tabs are opened (DECORATIVE can cost gems).
BUILT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "built_new.json")


def _build_words(img):
    h, w = img.shape[:2]
    y0 = int(0.62 * h)
    boxes = _ocr_boxes(img[y0:, :], "build_menu.png", 2.0)
    return [((b[0] + b[2]) / 2 / w, (y0 + (b[1] + b[3]) / 2) / h, str(b[4]).strip()) for b in boxes]


def _build_menu_open(words):
    """v520: the Build menu is on screen - its tab names, a coloured card ('Built x/y') or a grey one."""
    return any(re.search(r"built|building time|upgrade\s*city\s*hall|^(economic|military|decorative)$", t, re.I)
               for _x, _y, t in words)


def _build_cards(img):
    """The cards of the open Build menu -> [{x, name, built, total, locked, need, more}] left to right ([] = menu not
    seen). A coloured card says 'Built x/y'. A grey card says 'Upgrade City Hall to Level N to unlock!' (not there
    yet) or '... to build more!' (all that this level allows are built) - seen on 3 Dec on a City Hall 2 account,
    where every card was grey and the first version took the menu for 'not opened'."""
    words = _build_words(img)
    if not _build_menu_open(words):
        log(f"    build menu: not recognised among {len(words)} word(s): {[t for _x, _y, t in words][:14]}")
        return []
    cards = {}
    for x, y, t in words:
        m = re.match(r"^(\d{1,2})\s*/\s*(\d{1,2})$", t.replace(" ", ""))
        if m and y > 0.90 and int(m.group(2)) >= 1 and int(m.group(1)) <= int(m.group(2)):
            cards[round(x, 2)] = {"x": x - 0.045, "built": int(m.group(1)), "total": int(m.group(2)), "name": "",
                                  "locked": False, "need": None, "more": False}
            continue
        m = re.search(r"upgrade\s*city\s*hall\s*to\s*level\s*([0-9SsOoIlB]{1,2})", t, re.I)
        if m and y > 0.86:
            raw = m.group(1).translate(str.maketrans("SsOoIlB", "5500118"))
            need = int(raw) if raw.isdigit() and 2 <= int(raw) <= 25 else None
            cards[round(x, 2)] = {"x": x, "built": 0, "total": 0, "name": "", "locked": True, "need": need, "more": False}
    for cx, c in cards.items():
        near = [(abs(x - c["x"]), y, t) for x, y, t in words if abs(x - c["x"]) < 0.075]
        names = sorted((y, t) for d, y, t in near if 0.78 <= y <= 0.84 and re.search(r"[A-Za-z]{3,}", t))
        c["name"] = " ".join(t for _y, t in names)[:40]
        if c["locked"]:
            c["more"] = any(re.search(r"build\s*more", t, re.I) for d, y, t in near)
        else:
            c["locked"] = any(re.search(r"upgrade|unlock|city hall", t, re.I) for d, y, t in near)
    return [cards[k] for k in sorted(cards)]


def _build_close(g, sleep):
    """v520: the Build menu has no X and no BACK, so the usual screen recovery could not close it and the bot stood
    in front of it for minutes. A tap on the dimmed city above the cards closes it; the key B is the second try.
    ESC is never used."""
    from common import press_key
    for how in ("tap", "key", "tap"):
        try:
            if not _build_menu_open(_build_words(g.screenshot())):
                return True
            if how == "tap":
                g.click_rel(0.50, 0.30)
            else:
                press_key("b")
            sleep(1.6)
        except Exception:
            break
    try:
        return not _build_menu_open(_build_words(g.screenshot()))
    except Exception:
        return False


def _build_confirm(g, sleep):
    """After a card was pressed: the green ✔ beside the red ✖. True = ✔ pressed and the pair is gone."""
    import cv2

    def pair(img):
        hh, ww = img.shape[:2]
        c = img.astype("int16")
        bl, gr, rd = c[:, :, 0], c[:, :, 1], c[:, :, 2]

        def blobs(mask):
            n_, _l, st, cen = cv2.connectedComponentsWithStats(mask.astype("uint8") * 255)
            out = []
            for i in range(1, n_):
                bw, bh = st[i][2] / ww, st[i][3] / hh
                if 0.02 <= bw <= 0.075 and 0.035 <= bh <= 0.13 and 0.6 <= (st[i][2] / max(1, st[i][3])) <= 1.6 \
                        and st[i][4] > 0.45 * st[i][2] * st[i][3]:
                    out.append((cen[i][0] / ww, cen[i][1] / hh))
            return out
        greens = blobs((gr > 140) & (gr > rd + 45) & (gr > bl + 45))
        reds = blobs((rd > 165) & (rd > gr + 70) & (rd > bl + 70))
        for gx, gy in greens:
            for rx, ry in reds:
                if abs(gy - ry) < 0.04 and 0.04 <= abs(gx - rx) <= 0.22 and 0.15 < gy < 0.92:
                    return (gx, gy), (rx, ry)
        return None, (reds[0] if len(reds) == 1 and 0.15 < reds[0][1] < 0.92 else None)

    img = g.screenshot()
    ok, no = pair(img)
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", "build_place.png"), img)
    except Exception:
        pass
    if not ok:
        if no:                                                # only the ✖ is there (no free place / not enough): cancel
            g.click_rel(no[0], no[1]); sleep(1.2)
        return False
    g.click_rel(ok[0], ok[1]); sleep(2.2)
    again, _n = pair(g.screenshot())
    return again is None


def build_new(g, sleep, max_builds=3):
    """Build what the current City Hall level opened and is not built yet. Returns True / "retry"."""
    import control, cv2
    from common import hotkey_open
    ch = city_hall_level()
    if not ch or ch < 2:
        log(f"  - build_new: City Hall level {ch or 'not read'} - new buildings are built from level 2")
        return True
    if not _city_reset(g, sleep):
        log("  ! build_new: the city view did not open")
        return "retry"
    ck = str(_char_key() or "")
    store = load_json(BUILT_FILE, {})
    rec = {"ch": ch, "at": time.strftime("%Y-%m-%d %H:%M"), "cards": {}, "built": []}

    def menu():
        img = g.screenshot()
        try:                                                  # v519: what the key B really opened is always kept
            cv2.imwrite(os.path.join(BASE, "claude_out", "build_menu_raw.png"), img)
        except Exception:
            pass
        return bool(_build_cards(img))

    def open_menu():
        return hotkey_open(g, "b", menu, 2.5, "the Build menu")

    if not open_menu():
        log("  ! build_new: the Build menu did not open with the key B")
        _build_close(g, sleep)
        recover_screen(g)
        return "retry"
    done = 0
    for tab, spot in (("economic", None), ("military", (0.032, 0.800))):
        stop = False
        for _round in range(max_builds + 1):
            if spot:
                g.click_rel(spot[0], spot[1]); sleep(1.3)
            img = g.screenshot()
            try:
                cv2.imwrite(os.path.join(BASE, "claude_out", f"build_menu_{tab}.png"), img)
            except Exception:
                pass
            cards = _build_cards(img)
            for c in cards:
                rec["cards"][(c["name"] or f"{tab} card at {c['x']:.2f}")] = {"built": c["built"], "total": c["total"], "locked": c["locked"], "tab": tab,
                                                                              "need": c.get("need"), "more": bool(c.get("more"))}
            try:                                              # v520: the cards say where stone and gold open
                lr = {}
                for c in cards:
                    if c.get("need") and not c.get("more"):
                        if re.search(r"quarry", c["name"], re.I):
                            lr["stone_from"] = c["need"]
                        elif re.search(r"gold\s*mine", c["name"], re.I):
                            lr["gold_from"] = c["need"]
                if lr:
                    unlock_levels(lr); ch_facts()
            except Exception:
                pass
            todo = [c for c in cards if c["built"] < c["total"] and not c["locked"]]
            log(f"  build_new [{tab}]: " + (", ".join(f"{c['name'] or '?'} " + (f"{c['built']}/{c['total']}" if c["total"] else ("more" if c.get("more") else "opens")
                                                                         + f" at City Hall {c.get('need') or '?'}") for c in cards) or "no card read"))
            if not todo or done >= max_builds:
                break
            c = todo[0]
            log(f"  build_new: placing {c['name'] or 'a building'} ({c['built']}/{c['total']} built)")
            g.click_rel(c["x"], 0.74); sleep(2.6)
            if not _build_confirm(g, sleep):
                log("  ! build_new: the ✔ button did not appear (no free place, not enough resources, or the builder is busy) - stopped")
                stop = True
                break
            done += 1
            rec["built"].append(c["name"] or tab)
            log(f"  build_new: ✔ pressed - {c['name'] or 'building'} is being built")
            sleep(2.0)
            recover_screen(g)
            if not open_menu():
                stop = True
                break
        if stop:
            break
    _build_close(g, sleep)
    recover_screen(g)
    store[ck] = rec
    save_json(BUILT_FILE, store)
    control.CITY["build_new"] = {"char": ck, "ch": ch, "at": rec["at"], "built": rec["built"],
                                 "cards": [dict(v, name=k) for k, v in rec["cards"].items()]}
    log(f"  build_new: {done} new building(s) started; {sum(1 for v in rec['cards'].values() if v['total'] and v['built'] >= v['total']) + sum(1 for v in rec['cards'].values() if v.get('more'))} already complete, "
        f"{sum(1 for v in rec['cards'].values() if v['locked'])} wait for a higher City Hall"
        + (f" (next at level {min(v['need'] for v in rec['cards'].values() if v.get('need'))})" if any(v.get('need') for v in rec['cards'].values()) else ""))
    return True


SMART["build_new"] = build_new


def has_building(kind):
    """False only when the City Hall level is known and that level has no such building."""
    if not kind:
        return True
    lv = city_hall_level()
    if not lv:
        return True
    table = load_json(os.path.join(BASE, "city_buildings.json"), {})
    known = [int(k) for k in table if str(k).isdigit()]
    if not known:
        return True
    row = table.get(str(lv))
    if row is None:                                           # a level the owner has not described yet: no limits
        return True
    return int(row.get(kind, 0) or 0) > 0


def find_building(g, sleep, kind, extra=()):
    """v149: click a building by its NAME, because every character's city is laid out differently.

    Order: the spot remembered for THIS character (building_pos.json), the first character's
    layout, `extra`, then one grid scan (rate-limited to once per 6 h by _scan_building).
    Every candidate is verified by reading the name above the building, and a verified spot
    is remembered for this character. Returns (x, y) or None.
    """
    kind = (kind or "").lower()
    if kind in BUILDING_PIC_KINDS:                           # v312: by picture first - no saved coordinates
        p = building_by_picture(g, sleep, kind)
        if p:
            return p
    spots = []
    mem = _bpos(kind)
    if mem:
        spots.append(tuple(mem))
    # v702 (owner, 8 Dec: 'delete the random taps'): no more taps at another character's layout (BUILDINGS) or at
    # seven guessed places around the middle for the City Hall (one of them opened the kingdom history). Only a
    # spot this character's own building was verified at, the caller's own spots and the city survey (names read
    # on this city's own picture) are tapped.
    spots += [tuple(p) for p in extra if p]
    spots += [(b["x"], b["y"]) for b in _survey_spots(kind) if b.get("x") and b.get("y")]      # v517
    seen = set()
    for (x, y) in spots:
        key = (round(x, 3), round(y, 3))
        if key in seen:
            continue
        seen.add(key)
        g.click_rel(key[0], key[1]); sleep(2)
        if _name_above(g, kind, key[0], key[1]):
            _bpos(kind, key)
            log(f"  {kind}: recognised by name at {key[0]:.3f},{key[1]:.3f} (character {_char_key()})")
            return key
        recover_screen(g)
    log(f"  - {kind}: not at a remembered spot - scanning the city by name")
    return _scan_building(g, sleep, kind, _building_probe(g, sleep, kind))


def _training_speedup(g, sleep, name, max_items=1):
    """v147: fast training - finish a running training with speedup ITEMS.

    Only speedup items are used, never gems: every 'spend gems' window is refused, and
    when the speedup window is not recognised nothing else is clicked - a screenshot is
    saved to claude_out and the caller carries on. Returns the number of items used.
    """
    from common import BASE, close_gem_dialogs
    img = g.screenshot()
    hexb = g.find_image("btn_speedup_hex", 0.8, img=img)
    if not hexb:
        return 0
    g.click_rel(*hexb[0])
    sleep(2)
    used = 0
    for _ in range(max(0, int(max_items))):
        if close_gem_dialogs(g):
            log("  ! fast training: a 'spend gems' window appeared - pressed NO and stopped")
            break
        img = g.screenshot()
        use = g.find_image("btn_use", 0.82, img=img)
        try:                                                 # v447: the window is always kept (which item is first?)
            import cv2
            cv2.imwrite(os.path.join(BASE, "claude_out", "speed_window_%s.png" % name), img)
        except Exception:
            pass
        # v450 (owner: "the task's own speedups only, never the general ones"): USE is pressed only on a row whose
        # name has the word of this queue (Research / Building / Training / Healing Speedup), and the lowest such
        # row that is fully on screen (the bigger item) - the first row is the 1-minute one.
        if use:
            try:
                word = {"research": "research", "building": "build", "build": "build", "healing": "heal",
                        "heal": "heal"}.get(str(name).lower(), "train")
                h_, w_ = img.shape[:2]
                bx = _ocr_boxes(img[int(0.30 * h_):int(0.80 * h_), int(0.30 * w_):int(0.62 * w_)], "speed_rows.png", 2.0)
                ys = [0.30 + ((b[1] + b[3]) / 2) / h_ for b in bx
                      if word in b[4].lower() and "speedup" in b[4].lower().replace(" ", "")]
                use_all = g.find_image("btn_use", 0.82, find_all=True, img=img) or use
                ok_use = [u for u in use_all if any(abs(u[1] - y) < 0.045 for y in ys) and u[1] < 0.74]
                if not ok_use:
                    log(f"    speedups: {name}: no '{word}' speedup row seen in the window - nothing used "
                        f"(rows read: {[b[4][:28] for b in bx][:6]})")
                    break
                use = [max(ok_use, key=lambda u: u[1])]
            except Exception as e:
                log(f"    ! speedups: {name}: rows not read ({e!r}) - nothing used")
                break
        _dry = False
        try:
            _dry = open(os.path.join(BASE, "claude_out", "speedup_dry.flag")).read().strip() == "dry"
        except Exception:
            pass
        if use and _dry:
            log(f"    speedups: {name}: test mode - the window was photographed, nothing used (USE seen at {use[0][0]:.3f},{use[0][1]:.3f})")
            break
        if not use:
            log(f"  ! fast training: {name}: the speedup window was not recognised "
                f"(nothing clicked, screenshot saved to claude_out)")
            break
        g.click_rel(*use[0])
        sleep(2)
        used += 1
        try:
            import cv2
            cv2.imwrite(os.path.join(BASE, "claude_out", "speed_after_%s.png" % name), g.screenshot())
        except Exception:
            pass
    img = g.screenshot()
    x = g.find_image("btn_x", 0.8, img=img)
    if x:
        g.click_rel(*x[0])
        sleep(1.5)
    if close_gem_dialogs(g):
        log("  ! fast training: a 'spend gems' window appeared - pressed NO (nothing was spent)")
    return used


def train_troops(g, sleep, tier=4, fast=False, buildings=None, use_bag=False,
                 inf_tier=None, arch_tier=None, cav_tier=None, siege_tier=None):
    """Train troops in every IDLE military building (never INSTANT, never gems).
    v137: each troop type has its own level (infantry / archers / cavalry / siege); 'tier' is the fallback.
    v147: 'fast' (the dashboard's fast-training switch) uses speedup items on a training that is
    already running - one item per building per round, and gems are still never touched."""
    import queue_manager as _qm
    if time.time() < _qm.TRAIN_NORES["until"]:               # v314: owner rule - few resources -> next task
        log("  - train_troops: skipped - not enough resources last time, next try after "
            + time.strftime("%H:%M", time.localtime(_qm.TRAIN_NORES["until"])))
        return True
    if not _go_city(g, sleep):
        log("  ! train_troops: not in the city view")
        return True
    def _t(v, d):
        return int(v) if str(v).strip().isdigit() and 1 <= int(v) <= 5 else d
    base_tier = _t(tier, 4)
    TIERS_BY = {"barracks": _t(inf_tier, base_tier), "archery": _t(arch_tier, base_tier),
                "stable": _t(cav_tier, base_tier), "siege": _t(siege_tier, base_tier)}
    trained = []
    _bmap = {"barracks": "barracks", "archery": "archery_range", "stable": "stable", "siege": "siege_workshop"}
    for name in [b for b in BUILDINGS if b in (buildings or list(BUILDINGS))]:
        if not has_building(_bmap.get(name)):                # v337: not built at this City Hall level
            log(f"  - train_troops: {name} skipped - not built at City Hall level {city_hall_level()}")
            continue
        if name not in BUILDINGS:
            continue
        _close_training_window(g, sleep)
        # v159: the user's own route - the game's command list, never a city search.
        # Tap "train cavalry" in the list; the game jumps to that building by itself.
        troop_key = QUEUE_ROWS_KEY.get(name, name)
        jumped = queue_goto_unit(g, sleep, troop_key)
        if not jumped:
            # v174: the Queue Overview always lists the four military units, idle or training, so a
            # missing row means the panel was not read - the city scan only made the task slow
            # enough for the 15-minute watchdog to abort it. Skip and let the next round retry.
            log(f"  - train_troops: {name}: the {troop_key} row could not be read - skipped this round")
            continue
        img = g.screenshot()
        if g.find_image("btn_speedup_hex", 0.8, img=img):
            if fast:
                n = _training_speedup(g, sleep, name)
                if n:
                    log(f"  - train_troops: {name} is training - used {n} speedup item(s)")
                else:
                    log(f"  - train_troops: {name} is training - no speedup used")
            else:
                log(f"  - train_troops: {name} is still training, no speedup")
            continue

        # the list sometimes opens the training window itself; otherwise press the train button
        opened = bool(g.find_image("btn_train", 0.8, img=img))
        if not opened:
            tp = find_element(g, "train_button", img=img)
            if tp:
                opened = click_verified(g, tp, sleep, expect="training_window", wait=2.5,
                                        label=f"train_button ({name})")
                log(f"  - train_troops: {name}: pressed the TRAIN button" if opened
                    else f"  - train_troops: {name}: TRAIN was pressed but the window did not open")

        if not opened:
            log(f"  ! train_troops: {name}: the training window did not open from the command list")
            g.click_rel(0.749, 0.299); sleep(1.5)            # close (X) just in case
            continue
        tier = TIERS_BY.get(name, base_tier)
        g.click_rel(TIER_X.get(tier, 0.659), 0.368); sleep(1.5)
        b = g.find_image("btn_train", 0.8)
        if b:
            g.click_rel(*b[0]); sleep(3)
            trained.append(name)
            log(f"  train_troops: {name}: training tier {tier} started")
        if g.find_image("btn_train", 0.8) or not b:          # window still open (e.g. not enough resources)
            try:
                import cv2
                from common import BASE, close_gem_dialogs
                cv2.imwrite(os.path.join(BASE, "claude_out", "train_need_%s.png" % name), g.screenshot())
                close_gem_dialogs(g)
            except Exception:
                pass
            log(f"  ! train_troops: {name}: could not train (resources?) - closing"
                + (" (using bag resources is not learned yet)" if use_bag else ""))
            g.click_rel(0.749, 0.299); sleep(1.5)
            _qm.TRAIN_NORES["at"] = time.time()
            _qm.TRAIN_NORES["until"] = time.time() + _qm.TRAIN_NORES_WAIT
            log(f"  train_troops: not enough resources - the other buildings are skipped, moving to the next task")
            break
    _close_training_window(g, sleep)
    log(f"  train_troops: started in {len(trained)} building(s): {', '.join(trained) or '-'}")
    return True


def train_troops_new(g, sleep, explore=False, mode="default",
                     inf_on=True, inf_units=1000, inf_upgrade=False, inf_tier=1,
                     cav_on=True, cav_units=1000, cav_upgrade=False, cav_tier=1,
                     arch_on=True, arch_units=1000, arch_upgrade=False, arch_tier=1,
                     siege_on=True, siege_units=1000, siege_upgrade=False, siege_tier=1,
                     use_res_items=False, use_speedups=False, universal_speedups=False, only=None, test=None):
    """v574: the Train Troops task (training.py) - every troop type has its own switch, batch size and tier."""
    import training
    if explore:
        return training.explore(g, sleep)
    return training.run(g, sleep, mode=mode,
                        inf_on=inf_on, inf_units=inf_units, inf_upgrade=inf_upgrade, inf_tier=inf_tier,
                        cav_on=cav_on, cav_units=cav_units, cav_upgrade=cav_upgrade, cav_tier=cav_tier,
                        arch_on=arch_on, arch_units=arch_units, arch_upgrade=arch_upgrade, arch_tier=arch_tier,
                        siege_on=siege_on, siege_units=siege_units, siege_upgrade=siege_upgrade, siege_tier=siege_tier,
                        use_res_items=use_res_items, use_speedups=use_speedups,
                        universal_speedups=universal_speedups, only=only, test=test)


SMART["train_troops"] = train_troops_new
SMART["train"] = train_troops_new


# ---------------- rally on a barbarian fort ----------------
RALLY_STATE = {"stop_until": 0.0}
RALLY_TIME = {5: (0.743, 0.337), 10: (0.876, 0.337), 30: (0.743, 0.373), 480: (0.876, 0.373)}


def _close_panel(g, sleep):
    g.click_rel(0.758, 0.270); sleep(1.5)                   # X of the New Troop / alliance-size windows


def _rally_swap_commanders(g, sleep, primary_commander, secondary_commander=""):
    """v189: pick the rally commanders by name in the troop window. True when the primary was set."""
    if not g.find_image("btn_march", 0.78):
        return False
    g.click_rel(0.33, 0.37); sleep(2.5)                      # primary commander portrait
    if not _pick_commander_in_list(g, sleep, primary_commander, "rp"):
        return False
    if (secondary_commander or "").strip() and g.find_image("btn_march", 0.78):
        g.click_rel(0.405, 0.50); sleep(2.5)                 # secondary commander portrait
        _pick_commander_in_list(g, sleep, secondary_commander, "rs")
    return True


def rally_fort(g, sleep, level=10, preset=1, minutes=5, archers_only=True,
               primary_commander="", secondary_commander="", troop_type="", troops=0, need_qin=True):
    """Launch a rally on a Barbarian Fort.

    v189: the dashboard can name the primary and secondary commander, the troop type and the troop
    count (0 = the maximum the commander can lead). Without a commander name the saved loadout
    <preset> is used as before. Never uses AP items or gems."""
    import time as _t
    import daily_counts
    if daily_counts.reached("rally_fort", "fort rallies"):  # v645 (owner): 15 a day by default
        return True
    if not (primary_commander or "").strip():                       # TASK-07: per-task commander preset
        primary_commander, secondary_commander = _preset("rallies")
    apv = read_action_points(g, sleep, "the fort rally")       # v422 (owner): read before every rally
    if apv:
        if apv[0] < 150:
            log(f"  - rally_fort: {apv[0]} action points - a fort rally needs 150; waiting (no AP items used)")
            return True
        RALLY_STATE["stop_until"] = 0                        # enough points: an earlier 'paused' no longer holds
    if _t.time() < RALLY_STATE["stop_until"]:
        log("  - rally_fort: paused (no action points earlier) - will try again later")
        return True
    if g.find_image("qin_army_icon", 0.75):
        log("  - rally_fort: Qin Shi Huang's army is still out, waiting for it to come back")
        return True
    if _queue_full(g):
        log("  - rally_fort: no free march slot")
        return True
    if not goto_map(g, sleep, "rally_fort"):
        return True
    press_key("f"); sleep(3)
    g.click_rel(0.285, 0.935); sleep(2)                      # Barbarians
    P = _search_panel(g)                                     # v325: the panel's real position
    if not P:
        try:
            hit = find_icon(g, "map_search_btn", min_scale=0.3, max_scale=1.6, steps=14, threshold=0.70)
            if hit:
                log("    rally_fort: F did nothing - tapping the search (magnifier) button")
                g.click_rel(hit[0], hit[1]); sleep(3)
                g.click_rel(0.285, 0.935); sleep(2)
                P = _search_panel(g)
        except Exception:
            pass
    if not P:
        log("  ! rally_fort: the barbarian search panel did not open")
        try:
            import brain
            brain.record("fail", "fort search panel did not open", task="rally_fort")
        except Exception:
            pass
        recover_screen(g)
        return True
    # v334: vps-04-c001 28 Nov - the panel stayed on the 'Barbarians' tab at level 6 and SEARCH did nothing, so
    # "RALLY not found" was reported although no fort search had run. Every step is now checked and repeated.
    for t in range(3):                                       # Barbarian Fort tab - check that it is selected
        g._click_absolute(*P["tab_fort"]); sleep(1.5)
        P = _search_panel(g) or P
        if _fort_tab_on(g, P):
            break
        log(f"    rally_fort: the Barbarian Fort tab is not selected yet (try {t + 1})")
    else:
        log("  ! rally_fort: could not select the Barbarian Fort tab - no rally this time")
        recover_screen(g)
        return True
    for _ in range(25):
        g._click_absolute(*P["minus"]); sleep(0.12)          # level down to 1 (extra clicks are harmless)
    for _ in range(max(0, int(level) - 1)):
        g._click_absolute(*P["plus"]); sleep(0.2)            # level up
    sleep(0.8)
    for t in range(2):                                       # SEARCH - the panel closes when a fort was found
        g._click_absolute(*P["search"]); sleep(4)
        if not _search_panel(g):
            break
        log(f"    rally_fort: the search panel is still open after SEARCH (try {t + 1})")
    else:
        log(f"  - rally_fort: no level {level} fort nearby (the game found none) - trying again next round")
        recover_screen(g)
        return True
    r = g.find_image("btn_rally", 0.8)
    if not r:                                                # v317: the button at another size / by its word
        try:
            hit = find_icon(g, "btn_rally", min_scale=0.5, max_scale=1.8, steps=14, threshold=0.74)
            if hit:
                log(f"    rally_fort: RALLY found at scale {hit[3]:.2f} (score {hit[2]:.2f})")
                r = [hit[:2]]
        except Exception:
            pass
    if not r:
        try:
            img = g.screenshot(); h, w = img.shape[:2]
            for x1, y1, x2, y2, t in _ocr_boxes(img, "rally_btn.png", 1.5):
                if re.fullmatch(r"\W*rally\W*", t.strip(), re.I):
                    r = [(((x1 + x2) / 2) / w, ((y1 + y2) / 2) / h)]
                    log("    rally_fort: RALLY found by its word")
                    break
        except Exception:
            pass
    if not r:
        log("  ! rally_fort: no level %s fort found right now (RALLY button missing)" % level)
        try:                                                 # v317: picture for the admin panel (brain)
            import brain
            brain.record("fail", "RALLY button not found after the fort search (level %s)" % level, task="rally_fort")
        except Exception:
            pass
        back = g.find_image("btn_back", 0.8)
        if back:
            g.click_rel(*back[0]); sleep(2)
        return True
    g.click_rel(*r[0]); sleep(3)
    g.click_rel(*RALLY_TIME.get(int(minutes), RALLY_TIME[5])); sleep(1)
    g.click_rel(0.815, 0.419); sleep(3)                      # RALLY (prep time chosen)
    if not g.find_image("btn_march", 0.78):
        log("  ! rally_fort: troop window did not open (out of action points?) - stopping rallies for 1 hour, no AP items used")
        RALLY_STATE["stop_until"] = _t.time() + 3600
        press_key("esc"); sleep(1.5)
        return True
    try:
        preset = int(preset)
    except Exception:
        preset = 1
    if preset >= 1:
        g.click_rel(0.752, 0.468 + (preset - 1) * 0.0396); sleep(2)   # loadout <preset>
    else:
        log("    rally_fort: loadout 0 - no saved loadout is used")   # v399 (owner): 0 = there is no saved loadout
    if (primary_commander or "").strip():
        # v189: the user chose the commanders - swap them in instead of checking for Qin Shi Huang
        if not _rally_swap_commanders(g, sleep, primary_commander, secondary_commander):
            log("  ! rally_fort: could not change the commanders - keeping loadout %s" % preset)
    elif need_qin and not g.find_image("qin_face", 0.72):
        log("  ! rally_fort: the commander is not Qin Shi Huang - rally cancelled")
        try:
            import cv2
            from common import BASE
            cv2.imwrite(os.path.join(BASE, "claude_out", "rf_not_qin.png"), g.screenshot())
        except Exception:
            pass
        _close_panel(g, sleep)
        press_key("space"); sleep(4)
        return True
    tt = (troop_type or "").strip().lower()                  # v399 (owner): archer / infantry / cavalry from the dashboard
    if tt in ("archer", "archers"):
        archers_only, tt = True, ""
    elif tt in ("infantry", "cavalry"):
        archers_only = False
    keep = tt == "loadout"                                   # "as in the loadout": nothing is touched
    if keep:
        tt = ""
    chk_on = bool(g.find_image("archer_check_on", 0.85))
    if archers_only != chk_on and not keep:
        g.click_rel(0.652, 0.317); sleep(1.5)                # the 'archers only' tick: on for archers, off otherwise
        chk_on = bool(g.find_image("archer_check_on", 0.85))
    log(f"    rally_fort: troops wanted: {'as in the loadout' if keep else 'archers only' if archers_only else (tt or 'as in the loadout')}"
        f" - 'archers only' tick is {'on' if chk_on else 'off'}")
    if tt and g.find_image("btn_march", 0.78):
        if not _set_troop_type(g, sleep, tt, troops):
            log(f"  ! rally_fort: could not set {tt} - the rally goes with the troops shown")
    m = g.find_image("btn_march", 0.78)
    g.click_rel(*(m[0] if m else (0.656, 0.696))); sleep(3)
    if g.find_image("btn_march", 0.78):
        log("  ! rally_fort: MARCH did not go (action points?) - stopping rallies for 1 hour, no AP items used")
        RALLY_STATE["stop_until"] = _t.time() + 3600
        _close_panel(g, sleep)
    else:
        try:
            stat("rally")
        except Exception:
            pass
        import daily_counts
        daily_counts.bump("rally_fort")
        log(f"  rally_fort: rally launched on a level {level} fort with loadout {preset}"
            + (" (archers)" if archers_only else "") + f", {minutes} min")
    if _on_map(g):
        press_key("space"); sleep(4)
    return True


SMART["rally_fort"] = rally_fort


# ---------------- read resources + gems from the top bar ----------------
RES_NAMES = ["food", "wood", "stone", "gold", "gems"]


def _parse_amount(tok):
    import re
    m = re.match(r"^(\d+(?:[.,]\d+)?)([KMBkmb]?)$", tok)
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return int(v * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2).upper()])


def _bar_image(img):
    """The 5 values of the resource bar, each cut out (icons removed), enlarged and stacked as text lines."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    if w != 946:
        img = cv2.resize(img, (946, int(h * 946 / w)), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
    bar = cv2.cvtColor(img[0:int(h * 0.035), int(w * 0.655):int(w * 0.985)], cv2.COLOR_BGR2GRAY)
    lines = []
    for k in range(5):
        seg = bar[:, k * 63 + 24:k * 63 + 64]
        if seg.shape[1] < 40:
            seg = cv2.copyMakeBorder(seg, 0, 0, 0, 40 - seg.shape[1], cv2.BORDER_REPLICATE)
        seg = cv2.resize(seg, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)
        seg = 255 - cv2.normalize(seg, None, 0, 255, cv2.NORM_MINMAX)
        lines.append(cv2.copyMakeBorder(seg, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255))
    return np.vstack(lines)


def _clean_amount(line, plain=False):
    """'284.4M' -> 284400000. plain=True (gems): digits only, no unit."""
    import re
    t = line.replace(" ", "").replace("O", "0").replace("o", "0")
    if plain:
        d = re.sub(r"[^0-9]", "", t)
        return int(d) if d else None
    for _ in range(4):
        t = re.sub(r"(?<=[\d.,S$])[S$]|[S$](?=[\d.,S$])", "8", t)   # 'S' is a misread 8 here
    if re.search(r"\d{1,3}(?:,\d{3})+(?![\d.,]*[KMB])", t):        # v502: '41,728' is forty-one thousand (it was read
        t = t.replace(",", "")                                      # as 41: the comma became a decimal point)
    else:
        t = t.replace(",", ".")
    t = re.sub(r"(?<=[\d.])[Il|]", "1", t)
    t = re.sub(r"(\d\.\d)(14|1A|IVI|lVl|N1|H)$", r"\1M", t)    # common misreads of M
    m = re.search(r"(\d+(?:\.\d+)?)([KMB])?", t)
    if not m:
        return None
    num, unit = m.group(1), m.group(2)
    if unit and "." not in num and len(num) == 4:
        num = num[:3] + "." + num[3:]                               # '8544M' -> '854.4M' (dot not read)
    elif unit and "." not in num and len(num) in (2, 3):
        # v686 (Crownss, 7 Dec): the game always writes one decimal ('3.0M', '461.6K'), so '32M' is 3.2M with its dot
        # lost - wood flipped 3.2M <-> 32M all day (90+ "OCR slip" lines, the wrong value taken 3 times in a row)
        num = num[:-1] + "." + num[-1]
    return int(float(num) * {None: 1, "K": 1e3, "M": 1e6, "B": 1e9}[unit])


_RES_SLIP = {}


def parse_resources(img, prev=None, tag="res_bar"):
    """v483: OCR the resource bar of ONE picture -> (resources dict or {}, ocr lines, error text).
    No side effects on control, so the observer process can use it while the main bot works.
    prev = the last good reading (one misread digit must not swing a value)."""
    import cv2
    from common import BASE
    path = os.path.join(BASE, "claude_out", tag + ".png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stack = _bar_image(img)
    cv2.imwrite(path, stack)
    try:                                                     # v502: read with positions first - each value is known by
        got = _bar_rows(stack, tag)                          # its row, and a row that is missing or doubtful is read
        if got:                                              # again alone (one lost line made the whole bar unreadable)
            res = dict(zip(RES_NAMES, got[0]))
            return _res_guard(res, prev), got[1], ""
    except Exception as e:
        log(f"    (resource rows failed: {e!r})")
    try:
        r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(BASE, "ocr.ps1"), path],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=40, creationflags=0x08000000)
        out, err = r.stdout, r.stderr
    except Exception as e:
        return {}, [], f"OCR failed: {e!r}"
    if "NO_OCR_ENGINE" in out:
        return {}, [], "NO_OCR_ENGINE"
    lines = [l.strip() for l in out.splitlines() if l.strip() and any(c.isdigit() for c in l)]
    vals = [_clean_amount(l if i != 4 else (l.split() or [l])[0], plain=(i == 4)) for i, l in enumerate(lines)]   # gems: first number only
    vals = [v for v in vals if v is not None]
    _ch = city_hall_level()
    if len(vals) == 3 and (not _ch or _ch < 4):               # v514: food, wood, gems (no Quarry, no Goldmine yet)
        vals = [vals[0], vals[1], 0, 0, _clean_amount((lines[2].split() or [lines[2]])[0], plain=True) or vals[2]]
    elif len(vals) == 4 and (not _ch or _ch < 10):            # food, wood, stone, gems (no Goldmine yet)
        vals = [vals[0], vals[1], vals[2], 0, _clean_amount((lines[3].split() or [lines[3]])[0], plain=True) or vals[3]]
    if len(vals) != 5:
        return {}, lines, (err or "").strip()[:120]
    big = [v for v in vals[:4] if v >= 1000]
    unit = 1e6 if big and min(big) >= 1e6 else 1e3 if big else 1e6
    vals = [int(v * unit) if i < 4 and v < 1000 else v for i, v in enumerate(vals)]   # unit lost by OCR
    res = dict(zip(RES_NAMES, vals))
    return _res_guard(res, prev), lines, ""


def _bar_rows(stack, tag):
    """The stacked resource picture read row by row -> ([5 values], [5 texts]) or None when a row stays unreadable."""
    rh = stack.shape[0] / 5.0
    rows = [[] for _ in range(5)]
    for b in _ocr_boxes(stack, tag + "_rows.png", 1.0):
        k = int(((b[1] + b[3]) / 2) // rh)
        if 0 <= k < 5 and any(c.isdigit() for c in b[4]):
            rows[k].append((b[0], b[4]))
    texts = ["".join(t for _x, t in sorted(r)) for r in rows]

    def val(k, t):
        if not t:
            return None
        t = (t.split() or [t])[0] if k == 4 else t
        v = _clean_amount(t, plain=(k == 4))
        if v is None:
            return None
        if k < 4 and re.search(r"\d[KMB]", t.replace(" ", ""), re.I) and "." not in t and "," not in t:
            return None                                      # '13M' for 1.5M: the game always writes one decimal
        if k < 4 and v < 1000 and "." in t:
            return None                                      # '1.5' without its M
        return v

    vals = [val(k, texts[k]) for k in range(5)]
    for k in range(5):
        if vals[k] is not None:
            continue
        row = stack[int(k * rh):int((k + 1) * rh)]
        for sc in (1.0, 1.6, 0.7):                           # the doubtful row alone, at other sizes
            t = " ".join(b[4] for b in sorted(_ocr_boxes(row, tag + "_row.png", sc)) if any(c.isdigit() for c in b[4]))
            v = val(k, t)
            if v is not None:
                vals[k], texts[k] = v, t
                break
    if any(v is None for v in vals):
        # v514 (owner): a young city has a shorter bar - no stone before the Quarry (City Hall 4), no gold before
        # the Goldmine (City Hall 10). 3 values = food, wood, gems; 4 values = food, wood, stone, gems. Accepted only
        # when the City Hall level allows it (or is not read yet) and the empty places are where a short bar has them.
        miss = tuple(k for k in range(5) if vals[k] is None)
        ch = city_hall_level()
        if miss in ((0, 1), (2, 3)) and (not ch or ch < 4):
            keep = [vals[k] for k in range(5) if k not in miss]
            return [keep[0], keep[1], 0, 0, keep[2]], texts
        if miss in ((0,), (3,)) and (not ch or ch < 10):
            keep = [vals[k] for k in range(5) if k not in miss]
            return [keep[0], keep[1], keep[2], 0, keep[3]], texts
        return None
    return vals, texts


def _res_guard(res, prev):
    prev = prev or {}
    for k in RES_NAMES:                                      # v295: one misread digit ('020.8M' for 320.8M)
        pv, nv = prev.get(k), res.get(k)                     # dropped food by 300M in the stats
        if isinstance(pv, (int, float)) and pv > 1_000_000 and isinstance(nv, (int, float)) \
                and (nv < pv * 0.4 or nv > pv * 2.5):
            rep = _RES_SLIP.setdefault(k, [None, 0])           # v495: the same "slip" 3 times in a row is the truth
            same = rep[0] is not None and (nv == rep[0] or (rep[0] and 0.85 < nv / max(rep[0], 1) < 1.18))   # v718: 0 three
            rep[1] = rep[1] + 1 if same else 1                   # times counts too (new Stone Age account: no gold yet)  (another character's city:
            rep[0] = nv                                          # W85's 89M was kept for IJ21's 1.5M all day, 2 Dec)
            if rep[1] >= 3:
                log(f"  resources: {k} read as {nv:,} three times (was {pv:,}) - taking the new value")
                rep[1] = 0
                continue
            log(f"  ? resources: {k} read as {nv:,} (was {pv:,}) - looks like an OCR slip, keeping {pv:,}")
            res[k] = pv
        elif k in _RES_SLIP:
            _RES_SLIP[k][1] = 0
    return res


def read_resources(g, sleep=None, force=True):
    """OCR the resource bar (Windows built-in OCR). Updates control.RESOURCES and returns the dict.
    v483: force=False -> when the observer process read the bar less than 40 s ago, take its reading (no OCR here)."""
    import time as _t
    import control
    if not force:
        try:
            ob = _observer_resources(40)
            if ob:
                control.RESOURCES.clear(); control.RESOURCES.update(ob)
                try:
                    _gem_day(gems_now=ob.get("gems"))
                    _stats_resources(ob)
                except Exception as e:
                    log(f"  ! stats: {e!r}")
                log("  resources (from the observer): " + ", ".join(f"{k} {ob[k]:,}" for k in RES_NAMES))
                return ob
        except Exception:
            pass
    img = g.screenshot()
    res, lines, err = parse_resources(img, dict(control.RESOURCES))
    if err == "NO_OCR_ENGINE":
        log("  ! read_resources: Windows OCR is not available on this server")
        return {}
    if res:
        res["read_at"] = _t.strftime("%Y-%m-%d %H:%M")
        res["ocr"] = " | ".join(lines)[:120]
        control.RESOURCES.clear(); control.RESOURCES.update(res)
        try:
            _gem_day(gems_now=res.get("gems"))
        except Exception:
            pass
        try:
            _stats_resources(res)
        except Exception as e:
            log(f"  ! stats: {e!r}")
        log("  resources: " + ", ".join(f"{k} {res[k]:,}" for k in RES_NAMES) + f"   (OCR: {res['ocr']})")
        try:
            ch_facts()
        except Exception:
            pass
        return res
    log(f"  ! read_resources: could not read the bar (OCR lines: {lines[:6]} {err})")
    return {}


def _observer_resources(max_age_s):
    """v483: the observer's latest resource reading when it is fresh enough, else None."""
    import json, time as _t
    from common import BASE
    f = os.path.join(BASE, "observer_state.json")
    if not os.path.isfile(f):
        return None
    d = json.load(open(f, encoding="utf-8"))
    r = d.get("resources") or {}
    if not r or _t.time() - float(d.get("resources_ts") or 0) > max_age_s or d.get("screen") not in ("ok",):
        return None
    return dict(r)


# ---------------- v105: day stats (30-day history), notifications, Telegram push ----------------
STAT_KEYS = ("food", "wood", "stone", "gold", "gems", "barb", "rally", "rally_join", "mail", "recall", "merchant", "tavern", "events_claim", "gem_mines")


def _stats_load():
    import json
    from common import BASE
    try:
        return json.load(open(os.path.join(BASE, "stats_days.json"), encoding="utf-8"))
    except Exception:
        return {"days": {}, "last_res": {}, "notes": []}


def _stats_save(d):
    import json, control
    from common import BASE
    days = d.setdefault("days", {})
    for k in sorted(days)[:-30]:
        days.pop(k, None)
    d["notes"] = d.get("notes", [])[-60:]
    json.dump(d, open(os.path.join(BASE, "stats_days.json"), "w", encoding="utf-8"), ensure_ascii=False)
    control.CITY["history"] = [dict(day=k, **days[k]) for k in sorted(days)]
    try:                                                     # UX-04: per-character history (last 30 days, 12 characters)
        bc = d.get("by_char") or {}
        keep = set(sorted(days)[-30:])
        for who in list(bc):
            for k in [k for k in bc[who] if k not in keep]:
                bc[who].pop(k, None)
            if not bc[who]:
                bc.pop(who, None)
        for who in sorted(bc, key=lambda w: max(bc[w]) if bc[w] else "")[:-12]:
            bc.pop(who, None)
        own = own_chars()                                    # v522: only this account's characters go to the dashboard
        control.CITY["history_by_char"] = {w: [dict(day=k, **bc[w][k]) for k in sorted(bc[w])] for w in bc if own is None or w in own}
    except Exception:
        pass
    control.CITY["notes"] = d["notes"][-40:]


def _today():
    import datetime
    return datetime.datetime.utcnow().strftime("%Y-%m-%d")


NETDROP = [0, ""]             # TASK-20: time + text of a disconnect / maintenance dialog
RELOGIN = [0]                 # GUIDE-13: time the "logged in on another device" dialog was seen
CAPTCHA_SCAN = [0.0, 0.0]     # TASK-09: last template check, last OCR check


def captcha_visible(g, force=False):
    """TASK-09: True when the game shows a verification (captcha) window. Templates named captcha*.png
    (templates/ or builtin_templates/) are checked every 10 s; the centre of the screen is read by OCR every 2 min
    (or at once with force=True). Never clicks."""
    import time as _t, re as _re, glob
    now = _t.time()
    if not force and now - CAPTCHA_SCAN[0] < 10:
        return False
    CAPTCHA_SCAN[0] = now
    try:                                                     # v263: the game's Log In window says "verification code"
        import game_login                                    # - it is a login (LOGIN-01), not a captcha
        if game_login.find_login_window():
            return False
    except Exception:
        pass
    try:
        img = g.screenshot()
    except Exception:
        return False
    from common import TEMPL_DIR, BUILTIN_DIR
    names = {os.path.splitext(os.path.basename(f))[0] for d in (TEMPL_DIR, BUILTIN_DIR) for f in glob.glob(os.path.join(d, "captcha*.png"))}
    for n in sorted(names):
        try:
            if g.find_image(n, 0.82, img=img):
                log(f"  captcha: template {n} found")
                return True
        except Exception:
            pass
    if not force and now - CAPTCHA_SCAN[1] < 120:
        return False
    CAPTCHA_SCAN[1] = now
    try:
        h, w = img.shape[:2]
        txt = " ".join(_ocr_lines(img[int(0.12 * h):int(0.72 * h), int(0.25 * w):int(0.75 * w)], "captcha_ocr.png", scale=1.6))
        # v469: down to 0.72 - the maintenance announcement's "Time remaining" line sits at 0.61
    except Exception:
        return False
    if _re.search(r"another device|other device|logged in elsewhere|account.{0,20}(?:logged|signed) in", txt, _re.I):
        log(f"  relogin: 'another device' on screen {txt[:100]!r}")
        RELOGIN[0] = now                                     # GUIDE-13: handled by bot.relogin_wait
        return False
    if _re.search(r"network|connection|reconnect|disconnect|maintenance|unable to connect|server is busy|time.?out|"
                  r"shutting down the servers|servers are offline", txt, _re.I):
        log(f"  network: disconnect / maintenance dialog {txt[:100]!r}")
        NETDROP[0], NETDROP[1] = now, txt[:600]             # TASK-20: handled by bot.netdrop_wait (backoff)
        return False
    hits = _re.findall(r"verif\w*|captcha|human|robot|puzzle|slide to|security check", txt, _re.I)
    if len(set(x.lower()[:6] for x in hits)) >= 2 or _re.search(r"verification|captcha", txt, _re.I):
        log(f"  captcha: text on screen {txt[:120]!r}")
        return True
    return False


def notify(kind, text, d=None):
    """Dashboard notification (+ Telegram). kind: attack / mail / day / barb / rally / info."""
    import time as _t
    own = d is None
    d = _stats_load() if own else d
    d.setdefault("notes", []).append({"t": _t.strftime("%Y-%m-%d %H:%M"), "utc": _t.strftime("%H:%M", _t.gmtime()),
                                      "kind": kind, "text": text})
    if own:
        _stats_save(d)
    log(f"  NOTIFY [{kind}] {text}")
    try:                                                    # TASK-18: critical events go out as smart alerts (with a picture)
        import alerts
        ev = {"attack": "on_attack", "captcha": "on_captcha"}.get(kind)
        if ev and alerts.fire(ev, text):
            return
    except Exception:
        pass
    try:
        import telegram_link
        telegram_link.notify(("🚨 " if kind == "attack" else "✉️ " if kind == "mail" else "📊 " if kind == "day" else "🔔 ") + text)
    except Exception:
        pass


def _day_summary(day, rec):
    names = {"food": "طعام", "wood": "خشب", "stone": "حجر", "gold": "ذهب", "gems": "جواهر"}
    parts = [f"{names[k]} {int(rec.get(k, 0)):,}" for k in names]
    return (f"ملخص يوم {day}: " + " · ".join(parts) +
            f" | برابرة: {int(rec.get('barb', 0))} · حصون: {int(rec.get('rally', 0))} + انضمام {int(rec.get('rally_join', 0))}")


def stat_set(key, value):
    """v410: today's value of a key that is not a counter (the last Conduct score) - for the daily report."""
    try:
        d = _stats_load()
        day = _today()
        d.setdefault("days", {}).setdefault(day, {k: 0 for k in STAT_KEYS})[key] = value
        _stats_save(d)
    except Exception:
        pass


def stat(key, n=1, d=None):
    """Add n to today's counter (UTC game day). Sends yesterday's summary when a new day starts."""
    own = d is None
    d = _stats_load() if own else d
    days = d.setdefault("days", {})
    day = _today()
    if day not in days:
        prev = sorted(days)[-1] if days else None
        days[day] = {k: 0 for k in STAT_KEYS}
        if prev:
            notify("day", _day_summary(prev, days[prev]), d)
    days[day][key] = days[day].get(key, 0) + n
    try:                                                     # UX-04: the same counters per character
        import control
        who = str((control.CITY.get("rotation") or {}).get("char") or _char_key() or "default")[:40]
        bc = d.setdefault("by_char", {}).setdefault(who, {})
        bc.setdefault(day, {})
        bc[day][key] = bc[day].get(key, 0) + n
    except Exception:
        pass
    if own:
        _stats_save(d)
    return d


def _stats_resources(res):
    """Gains = positive steps between two readings of the resource bar (gathering, collecting, rewards).
    Spending is not counted. Odd OCR jumps (more than +60% at once) are ignored."""
    d = _stats_load()
    last = d.get("last_res", {})
    for k in ("food", "wood", "stone", "gold"):
        v, old = res.get(k), last.get(k)
        if v is None:
            continue
        if old and v > old and v - old <= 0.6 * old:
            stat(k, v - old, d)
        last[k] = v
    d["last_res"] = last
    stat("gems", 0, d)
    try:
        import control
        gt = control.CITY.get("gems_today")
        if gt is not None:
            d["days"][_today()]["gems"] = int(gt)
    except Exception:
        pass
    _stats_save(d)


SMART["read_resources"] = read_resources


# ---------------- alliance rallies page (two blue flags) - probe for learning ----------------
def _open_war_page(g, sleep, quiet=False):
    """Click the TWO-FLAGS icon (alliance war / rallies). It only shows while rallies exist,
    and its place moves when other icons appear."""
    w = g.find_image("icon_war", 0.75)
    if not w:
        if not quiet:
            log("  - join_rally: no alliance rally right now (two-flags icon not shown)")
        return False
    g.click_rel(*w[0]); sleep(2.5)
    return True


def rally_probe(g, sleep):
    """Open the alliance war/rallies page, save a picture of it (claude_out/rp_*.png, last 30), close it."""
    import cv2, glob, time as _t
    from common import BASE
    if not (g.find_image("space_on_city", 0.75) or g.find_image("space_on_map", 0.75)):
        return True
    if not _open_war_page(g, sleep):
        return True
    img = g.screenshot()
    out = os.path.join(BASE, "claude_out"); os.makedirs(out, exist_ok=True)
    cv2.imwrite(os.path.join(out, f"rp_{_t.strftime('%m%d_%H%M%S')}.png"), img)
    for f in sorted(glob.glob(os.path.join(out, "rp_*.png")))[:-30]:
        try: os.remove(f)
        except Exception: pass
    x = g.find_image("btn_x", 0.85, img=img)
    g.click_rel(*(x[0] if x else (0.757, 0.269))); sleep(1.5)        # X
    return True


SMART["rally_probe"] = rally_probe


# ---------------- join alliance rallies on barbarian forts ----------------
def _ocr_image(img_bgr, name="ocr_tmp.png", variants=("bin", "plain", "bin2")):
    """Windows OCR on a small text crop. Tries a few clean-ups; returns the first non-empty text."""
    import cv2, subprocess
    from common import BASE
    g0 = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    for v in variants:
        if v == "raw":
            g = g0
            path = os.path.join(BASE, "claude_out", name)
            cv2.imwrite(path, g)
            try:
                r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                    os.path.join(BASE, "ocr.ps1"), path],
                                   capture_output=True, encoding="utf-8", errors="replace", timeout=40, creationflags=0x08000000)
                txt = r.stdout.strip()
            except Exception:
                txt = ""
            if any(c.isdigit() for c in txt):
                return txt
            continue
        g = cv2.resize(g0, None, fx=3 if v != "bin2" else 5, fy=3 if v != "bin2" else 5, interpolation=cv2.INTER_CUBIC)
        g = 255 - cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
        if v.startswith("bin"):
            _, g = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        g = cv2.copyMakeBorder(g, 40, 40, 60, 60, cv2.BORDER_CONSTANT, value=255)
        path = os.path.join(BASE, "claude_out", name)
        cv2.imwrite(path, g)
        try:
            r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                os.path.join(BASE, "ocr.ps1"), path],
                               capture_output=True, encoding="utf-8", errors="replace", timeout=40, creationflags=0x08000000)
            txt = " ".join(r.stdout.split())
        except Exception:
            txt = ""
        if any(c.isdigit() for c in txt):
            return txt
    return ""


def _rally_amount(text):
    """'Rallied Army Capacity: 210,682/2,000,000' -> 210682 (None if not readable)."""
    import re
    t = text.replace(" ", "").replace(".", ",").replace("O", "0").replace("o", "0").replace("I", "/").replace("|", "/")
    m = re.search(r"(\d[\d,]*)/(\d[\d,]*)", t) or re.search(r"(\d[\d,]{2,})()", t)
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


DIGIT_T = {"0": [[15.9, 187.2, 255.0, 183.2, 0.0], [183.3, 243.1, 135.5, 255.0, 159.4], [207.2, 167.4, 0.0, 151.5, 255.0], [255.0, 159.5, 0.0, 135.6, 255.0], [207.2, 175.4, 8.0, 179.4, 239.1], [183.3, 237.1, 195.3, 255.0, 151.4], [0.0, 135.4, 255.0, 167.2, 0.0]], "1": [[85.0, 212.3, 212.7, 127.3, 0.0], [170.0, 233.7, 255.0, 191.0, 0.0], [0.0, 127.3, 212.7, 191.0, 0.0], [0.0, 127.3, 212.7, 191.0, 0.0], [0.0, 127.3, 212.7, 191.0, 0.0], [170.0, 233.7, 255.0, 233.7, 170.0], [255.0, 255.0, 255.0, 233.7, 170.0]], "2": [[218.6, 245.9, 255.0, 200.1, 36.4], [255.0, 91.3, 146.1, 255.0, 255.0], [0.0, 0.0, 109.7, 227.7, 255.0], [0.0, 0.0, 128.0, 209.3, 72.9], [0.0, 191.0, 255.0, 191.0, 0.0], [255.0, 255.0, 236.9, 218.6, 218.6], [255.0, 255.0, 255.0, 255.0, 255.0]], "3": [[255.0, 255.0, 255.0, 255.0, 255.0], [0.0, 0.0, 128.0, 255.0, 255.0], [0.0, 0.0, 128.0, 255.0, 255.0], [0.0, 191.0, 255.0, 255.0, 255.0], [0.0, 0.0, 128.0, 255.0, 255.0], [255.0, 255.0, 255.0, 255.0, 255.0], [0.0, 191.0, 255.0, 191.0, 0.0]], "4": [[0.0, 0.0, 255.0, 255.0, 255.0], [0.0, 0.0, 255.0, 255.0, 255.0], [0.0, 255.0, 255.0, 255.0, 255.0], [0.0, 255.0, 0.0, 255.0, 255.0], [255.0, 255.0, 255.0, 255.0, 255.0], [0.0, 0.0, 0.0, 255.0, 255.0], [0.0, 0.0, 0.0, 0.0, 255.0]], "5": [[127.5, 223.0, 255.0, 255.0, 255.0], [255.0, 255.0, 191.5, 127.5, 127.5], [255.0, 255.0, 191.5, 95.5, 0.0], [127.5, 127.5, 191.5, 255.0, 255.0], [0.0, 0.0, 0.0, 64.0, 255.0], [255.0, 159.5, 127.5, 159.5, 255.0], [127.5, 223.0, 255.0, 223.0, 127.5]], "6": [[0.0, 229.4, 255.0, 242.2, 153.0], [153.0, 255.0, 76.6, 51.0, 51.0], [255.0, 178.6, 76.6, 140.2, 0.0], [255.0, 255.0, 255.0, 255.0, 204.0], [204.0, 178.6, 0.0, 178.6, 255.0], [153.0, 255.0, 229.6, 216.8, 204.0], [0.0, 76.4, 255.0, 191.2, 51.0]], "8": [[0.0, 255.0, 255.0, 255.0, 0.0], [0.0, 255.0, 0.0, 255.0, 255.0], [0.0, 255.0, 255.0, 255.0, 0.0], [0.0, 255.0, 255.0, 255.0, 0.0], [255.0, 255.0, 0.0, 255.0, 255.0], [0.0, 255.0, 255.0, 255.0, 255.0], [0.0, 0.0, 255.0, 255.0, 0.0]]}


def _rally_count(img, fx, fy):
    """Troops already in a rally row: digits before the '/' of 'Rallied Army Capacity: N/M'.
    Rebuilds the digits without commas and reads them with Windows OCR (template fallback)."""
    import cv2, numpy as np, re
    h, w = img.shape[:2]
    x1, x2 = int((fx - 0.130) * w), int((fx - 0.018) * w)
    y1, y2 = int((fy + 0.022) * h), int((fy + 0.046) * h)
    crop = img[max(0, y1):y2, max(0, x1):x2]
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    sc = 946.0 / w
    _, b = cv2.threshold(g, 170, 255, cv2.THRESH_BINARY)
    n, lab, st, cen = cv2.connectedComponentsWithStats(b)
    comps = []
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        hh2 = hh * sc
        if hh2 >= 8:
            comps.append((x, "/", None))
        elif hh2 >= 6:
            comps.append((x, "d", (x, y, ww, hh)))
    comps.sort(key=lambda t: t[0])
    digits = []
    for x, k, box in comps:
        if k == "/":
            break
        digits.append(box)
    if not digits or len(digits) > 8:
        return None
    # template guess
    guess = ""
    for (x, y, ww, hh) in digits:
        gl = cv2.resize(b[y:y + hh, x:x + ww], (5, 7), interpolation=cv2.INTER_AREA).astype(float)
        guess += min(DIGIT_T, key=lambda d: np.abs(np.array(DIGIT_T[d]) - gl).sum())
    # OCR on the rebuilt digits (no commas)
    ch = max(bb[3] for bb in digits)
    canvas = np.full((ch + 4, sum(bb[2] + 2 for bb in digits) + 4), int(np.median(g)), np.uint8)
    cx = 2
    for (x, y, ww, hh) in digits:
        canvas[2:2 + hh, cx:cx + ww] = g[y:y + hh, x:x + ww]
        cx += ww + 2
    big = cv2.resize(canvas, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)
    big = 255 - cv2.normalize(big, None, 0, 255, cv2.NORM_MINMAX)
    line = cv2.copyMakeBorder(big, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255)
    txt = _ocr_image(cv2.cvtColor(np.vstack([line, line]), cv2.COLOR_GRAY2BGR), "jr_cap.png", variants=("raw",))
    d = re.sub(r"[^0-9]", "", (txt.split() or [""])[0].replace("O", "0").replace("S", "8"))
    if len(d) != len(digits):
        log(f"    (rally count: OCR '{txt[:20]}' not usable, template guess {guess})")
        d = guess
    else:
        log(f"    (rally count read by OCR: {d})")
    try:
        return int(d)
    except ValueError:
        return None


JOINED = {}     # fort row key -> time, to avoid joining the same rally twice


def _march_minutes(g, mx, my):
    """TASK-03: the march time shown next to MARCH (h:mm:ss / mm:ss) in minutes, or None if not readable."""
    import re
    img = g.screenshot()
    h, w = img.shape[:2]
    crop = img[max(0, int((my - 0.09) * h)):min(h, int((my + 0.03) * h)), max(0, int((mx - 0.30) * w)):min(w, int((mx + 0.08) * w))]
    try:
        t = " ".join(b[4] for b in _ocr_boxes(crop, "jr_time.png", scale=2.0))
    except Exception:
        return None
    m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", t) or re.search(r"(?<!\d)()(\d{1,2}):(\d{2})(?!\d)", t)
    if not m:
        return None
    hh = int(m.group(1) or 0)
    return hh * 60 + int(m.group(2)) + int(m.group(3)) / 60.0


RALLY_KINDS = {"fort": r"fort|barbar", "lohar_junior": r"junior\s*lohar", "lohar_dauntless": r"dauntless\s*lohar",
               "lohar_invincible": r"invincible\s*lohar", "karuak": r"karuak", "marauder": r"marauder|encampment"}


def _rally_kind(text, kinds):
    """Which of the wanted rally kinds this row is ('any' takes every row), or ''. A plain 'lohar' row counts for
    any Lohar kind that is wanted when its prefix was not read."""
    kinds = [k for k in (kinds or ["fort"])]
    for k in kinds:
        if k in RALLY_KINDS and re.search(RALLY_KINDS[k], text, re.I):
            return k
    if "lohar" in text and any(k.startswith("lohar") for k in kinds) and not re.search(r"junior|dauntless|invincible", text):
        return next(k for k in kinds if k.startswith("lohar"))
    return "any" if "any" in kinds else ""


def _join_by_plus(g, img, max_troops, wanted, quiet, kinds=None, levels=None):
    """War page rows by their green JOIN '+' button; the row text is read: it must be a Barbarian Fort and its
    'Rallied Army Capacity a/b' must be below max_troops. -> (fx, fy, amount, key) for join_rally, or None."""
    import cv2, re as _re, time as _t
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (50, 170, 150), (70, 255, 255))
    n, _, st, ce = cv2.connectedComponentsWithStats(m)
    rows = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 0.010 * W <= w <= 0.022 * W and 0.7 <= h / w <= 1.4 and a > 0.5 * w * h and 0.55 < ce[i][0] / W < 0.72:
            rows.append((ce[i][1] / H, ce[i][0] / W))
    if not rows:
        return None
    for by, bx in sorted(rows):
        x0, x1 = int((bx - 0.36) * W), int((bx + 0.06) * W)
        y0, y1 = int((by - 0.10) * H), int((by + 0.03) * H)
        strip = img[max(0, y0):y1, max(0, x0):x1]
        text = " ".join(t for *_, t in _ocr_boxes_uncached(strip, "jr_row.png", 2.5)).lower()
        mm = _re.search(r"(\d[\d,. ]{2,})\s*/\s*(\d[\d,. ]{4,})", text)
        amount = int(_re.sub(r"\D", "", mm.group(1))) if mm else None
        if amount is None:                                   # v544: the small 'Rallied Army Capacity a/b' line alone, 4x
            try:                                             # (4 Dec: three fort rallies were skipped as 'not readable')
                c2 = img[max(0, int((by - 0.050) * H)):int((by - 0.008) * H), max(0, int((bx - 0.27) * W)):int((bx - 0.015) * W)]
                t2 = " ".join(t for *_, t in _ocr_boxes_uncached(c2, "jr_cap.png", 4)).lower()
                m2 = _re.search(r"(\d[\d,. ]{2,}?)\s*[/|\\]\s*(\d[\d,. ]{4,})", t2) or \
                    _re.search(r"capac\w*\W*(\d{1,3}(?:[,.]\d{3})+)[1l|/ ]{0,3}(\d[,.]\d{3}[,.]\d{3})\b", t2)
                if m2:
                    amount = int(_re.sub(r"\D", "", m2.group(1)))
                else:                                        # v547: the OCR drops the white numbers of that line -
                    amount = _rally_count(img, bx - 0.002, by - 0.062)   # the digit reader of the fort rows reads them
                    if amount is None:
                        log(f"    join_rally: capacity line read as {t2[:70]!r}; row {text[:140]!r}")
            except Exception as e:
                log(f"    (join_rally: capacity line not read: {e!r})")
        kind = _rally_kind(text, kinds)                      # v539: the troop queue says which rallies it may join
        if not kind:
            if not quiet:
                log(f"  - join_rally: a rally this queue does not join - skipped ('{text[:50]}')")
            continue
        if kind == "fort" and levels:
            ml = _re.search(r"l\s*v\s*[.li1]?\s*([0-9io]{1,2})\s*barb|level\s*([0-9io]{1,2})", text)   # 'lvi io barbarian' = Lvl 10
            lvl = int((ml.group(1) or ml.group(2)).replace("i", "1").replace("o", "0")) if ml else None
            if lvl is not None and not (int(levels[0]) <= lvl <= int(levels[1])):
                if not quiet:
                    log(f"  - join_rally: fort level {lvl} is outside {levels[0]}-{levels[1]} - skipped")
                continue
        key = f"p{bx:.2f},{by:.2f}{amount}"
        if amount is None:
            log(f"  - join_rally: fort rally found but troop count not readable ('{text[:60]}') - skipped")
            continue
        if amount >= max_troops:
            log(f"  - join_rally: fort rally already has {amount:,} troops (limit {max_troops:,}) - skipped")
            continue
        if _t.time() - JOINED.get(key, 0) < 300:
            continue
        if wanted and not any(wn in text for wn in wanted):
            JOINED[key] = _t.time()
            continue
        log(f"    join_rally: fort rally with {amount:,} troops found by its JOIN button")
        return bx - 0.002, by - 0.055, amount, key
    return None


def join_rally(g, sleep, max_troops=600000, max_armies=2, quiet=False, min_ap_reserve=0, max_march_time_minutes=0,
               target_types="forts", commander_preset=0, daily_cap=0, only_players="",
               queues=None, skip_troops_on=True, daily_cap_on=None, use_ap_items=False,
               skip_part_on=False, max_participants=3, recall_gather=False):
    """War page (two blue flags) -> rallies on 'Barbarian Fort' only -> skip if the rally already has
    max_troops or more -> JOIN -> MARCH with the troops the game selects. Never uses AP items or gems.
    TASK-03: min_ap_reserve = do not join when the last action-points reading (governor profile) is at or below it
    (AP items are never used); max_march_time_minutes = back out when the march would take longer (0 = any);
    target_types: "forts" (barbarian forts - the only type the bot can recognise for now); commander_preset is
    kept for the task-presets feature (TASK-07).
    GUIDE-14: daily_cap = stop joining after this many joins in the UTC game day (0 = no cap);
    only_players = comma/line separated player names (or IDs) - join only rallies whose row text shows one of them
    (the rally list shows names, so an ID matches only when the row shows it)."""
    import cv2, time as _t
    import control
    from common import BASE
    # v539 (owner, 4 Dec): troop queues. Every queue that is on is one army with its own rally kinds, players,
    # commanders, troop type and unit limit. Not followed yet: troop tier, 'join within km', 'troops below %',
    # 'camp outside the city', 'skip if participants exceed', 'recall a gathering army'.
    qlist = [q for q in (queues or []) if isinstance(q, dict) and q.get("on")] if isinstance(queues, list) else None
    if isinstance(queues, list):
        if not qlist:
            if not quiet:
                log("  - join_rally: no troop queue is switched on in the dashboard")
            return True
        max_armies = len(qlist)
        if not skip_troops_on:
            max_troops = 10 ** 9
        if daily_cap_on is False:
            daily_cap = 0
    if daily_cap_on is None and not daily_cap:
        daily_cap = 10                                   # v712 Phase 3 (FanBot default): 10 rallies joined a day
    try:
        cap = int(daily_cap or 0)
        if cap > 0:
            done = int(((_stats_load().get("days") or {}).get(_today()) or {}).get("rally_join", 0))
            if done >= cap:
                if not quiet:
                    log(f"  - join_rally: daily cap reached ({done}/{cap} joins today, UTC) - waiting for the reset")
                return True
    except Exception:
        pass
    wanted = _rally_players(only_players)
    try:
        res_ap, ap = int(min_ap_reserve or 0), control.CITY.get("ap") or {}
        if res_ap and ap.get("max") and int(ap.get("cur", 0)) <= res_ap:
            if not quiet:
                log(f"  - join_rally: action points {ap.get('cur')}/{ap.get('max')} at or below the reserve {res_ap} - not joining")
            return True
    except Exception:
        pass
    if not g.find_image("icon_war", 0.75):
        if not quiet:
            log("  - join_rally: no alliance rally right now (two-flags icon not shown)")
        return True
    if _queue_full(g):
        if not quiet:
            log("  - join_rally: no free march slot")
        return True
    if not (g.find_image("space_on_city", 0.75) or g.find_image("space_on_map", 0.75)):
        recover_screen(g)
    joined = 0
    for qi in range(int(max_armies)):
        if not _open_war_page(g, sleep, quiet=True):
            break
        img = g.screenshot()
        h, w = img.shape[:2]
        cv2.imwrite(os.path.join(BASE, "claude_out", "jr_page.png"), img)
        q = qlist[qi] if qlist else None
        kinds = [str(k) for k in (q.get("rally") or ["fort"])] if q else ["fort"]
        levels = (q.get("fort_min", 1), q.get("fort_max", 15)) if q else None
        if q:
            wanted = _rally_players(q.get("players") or "") if q.get("players_on") else []
        forts = g.find_image("txt_barb_fort", 0.85, img=img) if (kinds == ["fort"] and not q) else []
        target = None
        if q:
            try:
                target = _join_by_plus(g, img, int(max_troops), wanted, quiet, kinds, levels)
            except Exception as e:
                log(f"    (join_rally: reading the rows failed: {e!r})")
        elif not forts:                                        # v408: the text picture did not match on this window size
            try:                                             # (30 Nov: three joinable fort rallies on the page, 0 joined) -
                target = _join_by_plus(g, img, int(max_troops), wanted, quiet)   # the green JOIN "+" buttons + reading
            except Exception as e:
                log(f"    (join_rally: reading the rows failed: {e!r})")
        for fx, fy in sorted(forts, key=lambda p: p[1]):
            x1, x2 = int((fx - 0.130) * w), int((fx - 0.018) * w)          # numbers only
            y1, y2 = int((fy + 0.027) * h), int((fy + 0.045) * h)
            # progress bar colour: green = preparing (can join), orange = already marching
            bx, by = int((fx - 0.200) * w), int((fy + 0.054) * h)
            b, gg, r = [int(v) for v in img[min(by, h - 1), max(bx, 0)]]
            if not (gg > r + 20 and gg > b):
                continue
            amount = _rally_count(img, fx, fy)
            txt = str(amount)
            key = f"{fx:.2f},{fy:.2f}"
            if amount is None:
                log(f"  - join_rally: fort rally found but troop count not readable ('{txt[:40]}') - skipped")
                continue
            if amount >= int(max_troops):
                if not quiet or True:
                    log(f"  - join_rally: fort rally already has {amount:,} troops (limit {int(max_troops):,}) - skipped")
                continue
            if _t.time() - JOINED.get(key + txt[:12], 0) < 300:
                continue
            if wanted and not _rally_from_wanted(img, fx, fy, wanted):
                JOINED[key + txt[:12]] = _t.time()
                if not quiet:
                    log("  - join_rally: rally leader is not in 'join only the rallies of these players' - skipped")
                continue
            target = (fx, fy, amount, key + txt[:12])
            break
        if not target:
            if not forts and not quiet:
                log("  - join_rally: rallies exist but none on a barbarian fort")
            x = g.find_image("btn_x", 0.85, img=img)
            g.click_rel(*(x[0] if x else (0.757, 0.269))); sleep(1.5)   # X of the war page
            break
        fx, fy, amount, key = target
        g.click_rel(fx + 0.002, fy + 0.055); sleep(3)            # JOIN (+)
        cv2.imwrite(os.path.join(BASE, "claude_out", "jr_after_join.png"), g.screenshot())
        tj = g.find_image("btn_tap_join", 0.8)               # War Details: "Tap to Join"
        if tj:
            g.click_rel(*tj[0]); sleep(3)
            cv2.imwrite(os.path.join(BASE, "claude_out", "jr_after_tap.png"), g.screenshot())
        nt = g.find_image("btn_new_troop", 0.8)
        if nt:
            g.click_rel(*nt[0]); sleep(2.5)
            if q:                                            # v539: this queue's commanders / troop type / limit
                ty = [str(x) for x in (q.get("types") or []) if str(x) in ("infantry", "cavalry", "archer", "siege")]
                try:
                    _build_army(g, sleep, 0, str(q.get("commander1") or ""), str(q.get("commander2") or ""),
                                ty[0] if len(ty) == 1 else "", int(q.get("use_troops") or 0))
                except Exception as e:
                    log(f"    (join_rally: the queue's army was not set: {e!r})")
            else:
                _apply_preset(g, sleep, "rallies")                       # TASK-07
        m = g.find_image("btn_march", 0.78)
        if m and int(max_march_time_minutes or 0) > 0:
            mins = _march_minutes(g, *m[0])
            if mins is not None and mins > int(max_march_time_minutes):
                log(f"  - join_rally: march would take {mins:.1f} min (limit {int(max_march_time_minutes)}) - not joining")
                JOINED[key] = _t.time()
                recover_screen(g)
                break
            if mins is not None:
                log(f"    join_rally: march time {mins:.1f} min")
        m = g.find_image("btn_march", 0.78)
        if not m:
            log("  ! join_rally: could not join this rally (own rally, already marching, full or no AP) - skipping it")
            JOINED[key] = _t.time()
            cv2.imwrite(os.path.join(BASE, "claude_out", "jr_fail.png"), g.screenshot())
            recover_screen(g)
            break
        g.click_rel(*m[0]); sleep(3)
        if use_ap_items and g.find_image("btn_use", 0.85):   # v539: out of action points - a reserve item, never gems
            try:
                if _ap_refill(g, sleep):
                    m2 = g.find_image("btn_march", 0.78)
                    if m2:
                        g.click_rel(*m2[0]); sleep(3)
            except Exception as e:
                log(f"    (join_rally: action-point item not used: {e!r})")
        if g.find_image("btn_march", 0.78):
            log("  ! join_rally: MARCH did not go - stopping")
            cv2.imwrite(os.path.join(BASE, "claude_out", "jr_fail.png"), g.screenshot())
            recover_screen(g)
            break
        JOINED[key] = _t.time()
        joined += 1
        try:
            stat("rally_join")
        except Exception:
            pass
        log(f"  join_rally: joined a rally" + (f" with troop queue {next((i for i, x in enumerate(queues) if x is q), 0) + 1}" if q else " on a barbarian fort") + f" (it had {amount:,} troops)")
        recover_screen(g)
        if _queue_full(g):
            break
    if joined or not quiet:
        log(f"  join_rally: {joined} army(ies) joined fort rallies")
    return True


SMART["join_rally"] = join_rally


def _rally_players(only_players):
    """GUIDE-14: 'Join only the rallies of these players' -> list of lower-case names/IDs (empty = everyone)."""
    if isinstance(only_players, (list, tuple)):
        items = only_players
    else:
        items = re.split(r"[,\n;\u060c]+", str(only_players or ""))
    return [re.sub(r"\s+", " ", str(x)).strip().lower() for x in items if str(x).strip()]


def _rally_from_wanted(img, fx, fy, wanted):
    """Read the text of one rally row on the War page and look for any wanted leader name / ID."""
    try:
        h, w = img.shape[:2]
        y1, y2 = max(0, int((fy - 0.06) * h)), min(h, int((fy + 0.09) * h))
        x1, x2 = max(0, int((fx - 0.45) * w)), min(w, int((fx + 0.30) * w))
        row = " ".join(b[4] for b in _ocr_boxes(img[y1:y2, x1:x2], "jr_leader.png", 2.0))
        flat = re.sub(r"[^0-9a-z\u0600-\u06ff]+", "", row.lower())
        for name in wanted:
            n = re.sub(r"[^0-9a-z\u0600-\u06ff]+", "", name)
            if n and n in flat:
                return True
        log(f"    join_rally: rally row read as '{row[:60]}' - no wanted player")
    except Exception as e:
        log(f"    join_rally: leader check failed ({e!r}) - skipped")
    return False


# ---------------- VIP chests + daily objectives ----------------
def vip_chests(g, sleep):
    """VIP window: the daily VIP-points chest (top right) + the 'FREE EVERY DAY' chest. Never the paid offer.
    v330: every button found by the owner's pictures (vip_badge2 / vip_title / vip_daily_claim / vip_free_claim);
    the day only counts as done when the VIP window really opened."""
    def _icon(name, thr=0.78, lo=0.3, hi=2.0):
        try:
            return find_icon(g, name, min_scale=lo, max_scale=hi, steps=18, threshold=thr)
        except Exception:
            return None

    def _vip_open():
        if _icon("vip_title", 0.80):
            return True
        try:
            img = g.screenshot(); h, w = img.shape[:2]
            words = " ".join(b[4] for b in _ocr_boxes(img[0:int(0.30 * h), int(0.15 * w):int(0.85 * w)], "vip_win.png"))
            return bool(re.search(r"\bvip\b|today.?s points|consecutive", words, re.I))
        except Exception:
            return False

    from common import hotkey_open
    for attempt in range(2):
        if attempt == 0 and hotkey_open(g, "v", _vip_open, 3, "the VIP window"):   # v358: V = VIP
            break
        hit = _icon("vip_badge2", 0.75, 0.2, 1.6)
        if hit and hit[0] < 0.35 and hit[1] < 0.20:
            g.click_rel(hit[0], hit[1])
        else:
            g.click_rel(0.075, 0.046)                         # VIP badge (top-left HUD)
        sleep(3)
        if _vip_open():
            break
        recover_screen(g)
    else:
        log("  ! vip_chests: the VIP window did not open - trying again later")
        return "retry"
    got, missed = [], []
    try:                                                      # v492: the whole window, to see where its buttons are
        import cv2 as _cv
        from common import BASE as _B
        _cv.imwrite(os.path.join(_B, "claude_out", "vip_window.png"), g.screenshot())
    except Exception:
        pass

    def _find_btn(names, box):
        """Best match of the button pictures inside box (x0, y0, x1, y1), else the OCR word CLAIM there."""
        best = None
        for nm in names:
            c = _icon(nm, 0.74, 0.25, 2.4)
            if c and box[0] <= c[0] <= box[2] and box[1] <= c[1] <= box[3]:
                best = c                                      # first picture in the list wins (the exact button)
                break
        if best:
            return best[0], best[1]
        try:
            img = g.screenshot(); h, w = img.shape[:2]
            X0, Y0 = int(box[0] * w), int(box[1] * h)
            for b in _ocr_boxes(img[Y0:int(box[3] * h), X0:int(box[2] * w)], "vip_claim.png", 2.0):
                if re.fullmatch(r"\W*claim\W*", b[4].strip(), re.I):
                    return (X0 + (b[0] + b[2]) / 2) / w, (Y0 + (b[1] + b[3]) / 2) / h
        except Exception:
            pass
        return None

    # (the old vip_free_claim picture is centred ~3% above the button - it pressed the button's top edge and missed)
    # v372 (owner's pictures): the FREE EVERY DAY chest first (green CLAIM, right panel), then the VIP-points chest
    # (top right, chest with a red dot over a white CLAIM). A chest counts as ready only by its colour - the green
    # button / the red dot - and after pressing it that colour must be gone, otherwise it is retried later.
    def _ready(kind, x, y):
        import numpy as _np
        img = g.screenshot(); h, w = img.shape[:2]
        if kind == "free":
            a = img[max(0, int((y - 0.02) * h)):int((y + 0.02) * h), max(0, int((x - 0.04) * w)):int((x + 0.04) * w)]
            if a.size == 0:
                return False
            b_, g_, r_ = [float(a[:, :, k].mean()) for k in range(3)]
            return g_ > r_ + 35 and g_ > b_ + 35
        if y > 0.42:                                         # v504: the points chest is above the two panels
            return False
        return bool(_red_badges(img, max(0.0, x - 0.08), min(1.0, x + 0.08), max(0.0, y - 0.09), y + 0.01))   # a round red dot

    for kind, names, box, label in (("free", ("vip_free_claim2", "vip_free_claim"), (0.55, 0.33, 0.90, 0.62), "FREE EVERY DAY chest"),
                                    ("daily", ("vip_daily_claim", "vip_daily_chest2"), (0.58, 0.08, 0.95, 0.42), "daily points chest")):
        spot = _find_btn(names, box)
        if not spot and kind == "daily":                      # v492: no picture / word matched (another window size):
            try:                                              # the chest that is ready carries a red dot in the top
                # v504: the header row of the window (Today's Points / Consecutive Login Days / chest). On the small
                # window it lies at y 0.26-0.37 (W85's picture, 2 Dec) - the v503 strip 0.09-0.21 was above the window,
                # and before it the press went 0.03 under the dot = under the CLAIM label, so nothing was taken.
                # The paid SPECIAL offer starts at y 0.55 and is never reached. The chest itself is pressed.
                dots = _red_badges(g.screenshot(), 0.58, 0.85, 0.08, 0.42)
                if dots:
                    spot = (dots[0][0] - 0.015, dots[0][1] + 0.012)
                    log(f"    vip_chests: daily points chest found by its red dot at {spot[0]:.3f},{spot[1]:.3f}")
            except Exception:
                pass
        if not spot:
            log(f"    vip_chests: {label} not found in the window (picture: vip_window.png)")
            continue
        if not _ready(kind, *spot):
            log(f"    vip_chests: {label} already taken")
            continue
        ok = False
        for tryno in range(2):
            g.click_rel(*spot); sleep(3)
            g.click_rel(0.5, 0.06); sleep(1.5)                # close the reward card (tap the window title bar)
            if not _vip_open():
                g.click_rel(0.5, 0.06); sleep(1.5)
            if not _ready(kind, *spot):
                ok = True
                break
        (got if ok else missed).append(label)
        if not ok:
            log(f"  ! vip_chests: pressed the {label} at {spot[0]:.3f},{spot[1]:.3f} but it is still ready")
            _save_failure(g, "vip_claim", note=label, point=spot)
    recover_screen(g)
    if got:
        log("  vip_chests: claimed " + ", ".join(got))
    if missed:
        return "retry"
    if not got:
        log("  vip_chests: VIP window opened - nothing to claim (both chests already taken today)")
    return True


OBJ_MORE = [False]


def daily_objectives(g, sleep, only_quests=False):
    """Daily Objectives: CLAIM every finished objective, then open the activity chests (20..100).
    v492: the quests button (scroll with a quill) is found by its picture - one fixed spot was pressed before and on
    a HUD with one more button above it that spot is the list toggle, so nothing opened and '0 claimed' was written
    every 8 hours. The window is checked, the 'Daily Objectives' tab is chosen by its words and CLAIM is also read
    by its word. A picture of the window is kept (claude_out/objectives_win.png)."""
    import cv2
    from common import BASE, screen_is_clear
    recover_screen(g)
    try:                                                      # v497: the Queue Overview panel lies over the quests button
        import queue_manager as _qm                           # (the taps went into the panel and a building, 2 Dec 19:41)
        _qm.close_panel(g, sleep)
    except Exception as e:
        log(f"    (queue panel close failed: {e!r})")
    spots = []
    try:
        hit = find_icon(g, "icon_quests", min_scale=0.15, max_scale=1.2, steps=22, threshold=0.62)
        if hit and hit[0] < 0.08 and 0.10 < hit[1] < 0.45:
            spots.append((hit[0], hit[1]))
    except Exception as e:
        log(f"    (quests icon search failed: {e!r})")
    spots += [(0.017, 0.254), (0.017, 0.195)]
    opened = False
    for sx, sy in spots:
        g.click_rel(sx, sy); sleep(3)
        if not screen_is_clear(g):
            img = g.screenshot(); h, w = img.shape[:2]
            words = " ".join(bx[4] for bx in _ocr_boxes(img[0:int(0.5 * h)], "obj_title.png"))
            if re.search(r"objective|quest|chapter|daily", words, re.I):
                opened = True
                break
            recover_screen(g)
    if not opened:
        log("  ! daily_objectives: the quests window did not open - trying again later")
        _save_failure(g, "daily_objectives", note="quests window")
        return "retry"
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", "objectives_win.png"), g.screenshot())
    except Exception:
        pass

    def _greens(img=None, box=(0.55, 0.82, 0.22, 0.88)):
        """Green CLAIM buttons inside box (x1, x2, y1, y2; default: the right side of the list), top to bottom."""
        import numpy as np
        im = g.screenshot() if img is None else img
        hh, ww = im.shape[:2]
        X1, X2, Y1, Y2 = int(box[0] * ww), int(box[1] * ww), int(box[2] * hh), int(box[3] * hh)
        c = im[Y1:Y2, X1:X2].astype("int16")
        bl, gr, rd = c[:, :, 0], c[:, :, 1], c[:, :, 2]
        mask = ((gr > 130) & (gr > rd + 60) & (gr > bl + 60)).astype("uint8") * 255
        n_, _l, st, cen = cv2.connectedComponentsWithStats(mask)
        out = []
        for i in range(1, n_):
            bw, bh = st[i][2] / ww, st[i][3] / hh
            if 0.035 <= bw <= 0.12 and 0.02 <= bh <= 0.07 and st[i][4] > 0.5 * st[i][2] * st[i][3]:
                out.append(((X1 + cen[i][0]) / ww, (Y1 + cen[i][1]) / hh))
        return sorted(out, key=lambda q: q[1])

    def _claim_page(limit):
        """Press green CLAIM buttons while the list keeps changing."""
        done, stuck = 0, 0
        for _ in range(limit):
            gs, before = [], None
            for attempt in range(3):                             # a reward card / animation hides the list for a moment
                before = g.screenshot()
                gs = _greens(before)
                if gs:
                    break
                c = g.find_image("btn_claim_obj", 0.8, img=before)
                if c:
                    gs = [c[0]]
                    break
                sleep(1.5)
                if attempt == 1:
                    g.click_rel(0.47, 0.215); sleep(1.0)         # tap the window title: closes a reward card
            if not gs:
                break
            g.click_rel(*gs[0]); sleep(1.4)
            after = g.screenshot()
            hh, ww = after.shape[:2]
            a1 = before[int(0.2 * hh):int(0.9 * hh), int(0.2 * ww):int(0.8 * ww)]
            a2 = after[int(0.2 * hh):int(0.9 * hh), int(0.2 * ww):int(0.8 * ww)]
            # v521: a young account has dozens of quests with the SAME title in a row ("A Friend of the Tribe"
            # 75/75, 100/100, 110/110 ...). After a claim only a few digits change, the average over the window
            # stayed under the old limit, the claim was taken for "nothing moved" and the task stopped after 2-6
            # rewards (3 Dec, 109 waiting). Now: the share of pixels that really changed.
            if float((cv2.absdiff(a1, a2).max(axis=2) > 40).mean()) < 0.0006:   # nothing moved: not a button we can use
                stuck += 1
                if stuck >= 3:
                    break
                sleep(1.2)
                continue
            stuck = 0
            done += 1
            if not _greens(after) and screen_is_clear(g) is False:
                g.click_rel(0.47, 0.215); sleep(1.0)             # a reward card: tap the window title to close it
        return done

    def _tabs():
        """The flags on the left edge of the window that carry a red number -> their centres, top to bottom."""
        return [(x + 0.022, y + 0.05) for x, y in _red_badges(g.screenshot(), 0.14, 0.26, 0.18, 0.70)]

    n = _claim_page(60)                                          # the page the window opens on (quests)
    try:
        OBJ_MORE[0] = bool(n >= 60 or (n and _greens()))         # v521: more rewards wait - come back in minutes
    except Exception:
        OBJ_MORE[0] = False
    chests = 0
    if only_quests:                                              # v719 Phase 4: Quest Rewards as its own routine
        log(f"  quest_rewards: {n} quest reward(s) claimed (the daily objectives and chests are left to daily_objectives)")
        recover_screen(g)
        return True
    # the second flag on the window's left edge is Daily Objectives. Its place is fixed (the window is centred); the
    # red numbers are not a safe guide - a 3-digit one ("418") is too wide to count as a dot and the flag was skipped.
    tb = [t for t in _tabs() if t[1] > 0.40][:1] or [(0.205, 0.458)]
    for tx, ty in tb:
        g.click_rel(tx, ty); sleep(2.5)
        try:
            cv2.imwrite(os.path.join(BASE, "claude_out", "objectives_tab.png"), g.screenshot())
        except Exception:
            pass
        n += _claim_page(30)
        # the activity chests 20 / 40 / 60 / 80 / 100 on the bar (a ready one glows; it has no red dot).
        # v702 (owner, 8 Dec: 'no random taps'): all five were tapped in every round - a closed chest only shows
        # what is inside and its card had to be closed again (10 taps for nothing). Only a glowing chest is tapped.
        bar = g.screenshot()
        send_debug_frame("objectives_chests", bar, gap=6 * 3600)
        glow = []
        try:
            hh_, ww_ = bar.shape[:2]
            hsv_ = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
            for cx in (0.349, 0.438, 0.538, 0.632, 0.724):
                x0, x1 = int((cx - 0.045) * ww_), int((cx + 0.045) * ww_)
                y0, y1 = int(0.270 * hh_), int(0.420 * hh_)
                m_ = cv2.inRange(hsv_[y0:y1, x0:x1], (15, 90, 215), (38, 255, 255))
                glow.append(round(float(m_.mean()) / 255, 3))
        except Exception:
            glow = []
        if glow:
            base = sorted(glow)[len(glow) // 2]
            ready = [i for i, v in enumerate(glow) if v > max(0.06, base * 2.2)]
        else:
            ready = []
        log(f"    daily_objectives: chest glow {glow} -> ready {[(i + 1) * 20 for i in ready] or 'none'}")
        for i, cx in enumerate((0.349, 0.438, 0.538, 0.632, 0.724)):
            if i not in ready:
                continue
            g.click_rel(cx, 0.345); sleep(1.8)
            shot = g.screenshot()
            if i == 0:
                try:
                    cv2.imwrite(os.path.join(BASE, "claude_out", "objectives_chest.png"), shot)
                except Exception:
                    pass
            gs = _greens(shot, (0.30, 0.70, 0.40, 0.85))         # the chest card's CLAIM is in the middle of the screen
            if gs:
                g.click_rel(*gs[-1]); sleep(2.2)
                chests += 1
            g.click_rel(0.47, 0.215); sleep(1.0)                 # close whatever card is open (window title)
    log(f"  daily_objectives: {n} reward(s) claimed, {len(ready) if 'ready' in dir() else 0} glowing chest(s) tapped"
        + (f"; {chests} asked for CLAIM" if chests else ""))
    recover_screen(g)
    return True


# ---------------- TASK-12: Event Milestone Claimer ----------------
EVENTS_STATE = {"warned": 0.0}


def _red_badges(img, x1=0.0, x2=1.0, y1=0.0, y2=1.0):
    """Small bright-red notification dots inside the box (relative coords) -> [(x, y)] relative, top to bottom."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    X1, X2, Y1, Y2 = int(x1 * w), int(x2 * w), int(y1 * h), int(y2 * h)
    crop = img[Y1:Y2, X1:X2]
    b, g_, r = cv2.split(crop.astype("int16"))
    mask = ((r > 190) & (g_ < 70) & (b < 70)).astype("uint8") * 255
    n, _l, st, cen = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        bw, bh, area = st[i][2], st[i][3], st[i][4]
        if 5 <= bw <= 28 and 5 <= bh <= 28 and area >= 18 and 0.6 < bw / max(bh, 1) < 1.6:
            out.append(((X1 + cen[i][0]) / w, (Y1 + cen[i][1]) / h))
    return sorted(out, key=lambda p: p[1])


def events(g, sleep, max_tabs=8, max_claims=40):
    """TASK-12: open the Events hub (picture 'icon_events', recorded once with record.py), go through the event tabs
    that show a red notification dot and press CLAIM on finished milestones. Only CLAIM buttons are pressed - never
    GO / BUY / gems; a gem window is answered NO."""
    import glob, cv2, time as _t
    from common import TEMPL_DIR, BUILTIN_DIR, BASE, close_gem_dialogs
    icons = sorted({os.path.splitext(os.path.basename(f))[0] for d in (TEMPL_DIR, BUILTIN_DIR)
                    for f in glob.glob(os.path.join(d, "icon_events*.png"))})
    recover_screen(g)
    from common import hotkey_open, screen_is_clear
    # v358: H = Events. Opened when the plain view is gone and the hub's tab list shows on the left.
    if not hotkey_open(g, "h", lambda: not screen_is_clear(g) and not g.find_image("btn_vipshop_hex", 0.8),
                       3, "the Events hub"):
        pos = None
        for n in icons:
            p = g.find_image(n, 0.8)
            if p:
                pos = p[0]
                break
        if not pos:
            if not icons and _t.time() - EVENTS_STATE["warned"] > 24 * 3600:
                EVENTS_STATE["warned"] = _t.time()
                log("  - events: H did not open the Events hub and there is no picture of its icon yet "
                    "(record 'icon_events' once with record.py)")
            elif icons:
                log("  - events: the Events icon is not on the screen")
            return True
        g.click_rel(*pos); sleep(3)
    # v661 (owner, 7 Dec): every event tab with a red dot is opened - the list on the left is rolled to its end
    # (Regular Events: Fill The Storehouse, Victorious Heart ... stand under the fold) - and every ready CLAIM of
    # its reward list is pressed, the list rolled down too. A button is pressed only when it is green AND reads
    # CLAIM (or matches the CLAIM picture): GO / BUY / anything else is never pressed.
    import numpy as np

    def _win(img):
        """The hub window (the bright sheet on the dimmed game) -> (x1, y1, x2, y2) relative."""
        hh, ww = img.shape[:2]
        try:
            v = cv2.cvtColor(cv2.GaussianBlur(img, (9, 9), 0), cv2.COLOR_BGR2HSV)[:, :, 2]
            m = cv2.morphologyEx((v > 150).astype("uint8") * 255, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
            n_, _l, st, _c = cv2.connectedComponentsWithStats(m)
            best = max(range(1, n_), key=lambda k: st[k][4]) if n_ > 1 else 0
            if best:
                x, y, bw, bh = st[best][:4]
                r = (x / ww, y / hh, (x + bw) / ww, (y + bh) / hh)
                if 0.40 <= r[2] - r[0] <= 0.97 and 0.40 <= r[3] - r[1] <= 1.0 and abs((r[0] + r[2]) / 2 - 0.5) < 0.08:
                    return r
        except Exception:
            pass
        return (0.222, 0.250, 0.778, 0.745) if ww / max(hh, 1) < 1.5 else (0.172, 0.02, 0.828, 0.98)

    def _at(r, u, v):
        return r[0] + u * (r[2] - r[0]), r[1] + v * (r[3] - r[1])

    def _crop(img, r, u1, v1, u2, v2):
        hh, ww = img.shape[:2]
        (x1, y1), (x2, y2) = _at(r, u1, v1), _at(r, u2, v2)
        return img[int(y1 * hh):int(y2 * hh), int(x1 * ww):int(x2 * ww)]

    def _same(a, b):
        try:
            return a.shape == b.shape and float((cv2.absdiff(a, b).max(axis=2) > 40).mean()) < 0.004
        except Exception:
            return False

    def _ready(img, r):
        """Green buttons in the reward list's button column that read CLAIM -> [(x, y)] top to bottom."""
        hh, ww = img.shape[:2]
        (x1, y1), (x2, y2) = _at(r, 0.70, 0.30), _at(r, 0.99, 0.97)
        X1, Y1 = int(x1 * ww), int(y1 * hh)
        c = img[Y1:int(y2 * hh), X1:int(x2 * ww)].astype("int16")
        bl, gr, rd = c[:, :, 0], c[:, :, 1], c[:, :, 2]
        mask = ((gr > 130) & (gr > rd + 50) & (gr > bl + 50)).astype("uint8") * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n_, _l, st, _c = cv2.connectedComponentsWithStats(mask)
        tpl = [q for nm in ("btn_claim_green", "btn_claim_obj") for q in (g.find_image(nm, 0.8, img=img) or [])]
        out = []
        for k in range(1, n_):
            x, y, bw, bh, ar = st[k]
            if not (bw >= 0.035 * ww and bh >= 0.018 * hh and bw >= 1.8 * bh and ar > 0.55 * bw * bh):
                continue
            cx, cy = (X1 + x + bw / 2) / ww, (Y1 + y + bh / 2) / hh
            ok = any(abs(q[0] - cx) < 0.04 and abs(q[1] - cy) < 0.03 for q in tpl)
            word = ""
            if not ok:
                try:
                    word = " ".join(_ocr_lines(img[Y1 + y:Y1 + y + bh, X1 + x:X1 + x + bw], "events_btn.png", scale=3)).lower()
                except Exception:
                    word = ""
                ok = "clai" in word or "laim" in word
            if ok:
                out.append((cx, cy))
            else:
                log(f"    events: a green button at {cx:.3f},{cy:.3f} does not read CLAIM ('{word[:20]}') - not pressed")
        return sorted(out, key=lambda q: q[1])

    def _title(img, r):
        try:
            t = [x.strip() for x in _ocr_lines(_crop(img, r, 0.31, 0.06, 0.90, 0.26), "events_title.png", scale=2) if x.strip()]
            t = [x for x in t if not any(ch.isdigit() for ch in x)]
            return max(t, key=len)[:40] if t else "?"
        except Exception:
            return "?"

    def _glow_cards(img, r):
        """Daily login cards with the bright yellow 'take me' frame (Claim Commanders: one card per login day) ->
        their centres left to right. Two lit cards side by side read as one frame and are split by the card step."""
        hh, ww = img.shape[:2]
        ww_, wh_ = (r[2] - r[0]) * ww, (r[3] - r[1]) * hh
        m = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (22, 120, 220), (36, 255, 255))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n_, _l, st, _c = cv2.connectedComponentsWithStats(m)
        out = []
        for k in range(1, n_):
            x, y, bw, bh, ar = st[k]
            cx, cy = (x + bw / 2) / ww, (y + bh / 2) / hh
            if not (_at(r, 0.31, 0)[0] < cx < r[2] and _at(r, 0, 0.42)[1] < cy < r[3]):
                continue
            if bh < 0.25 * wh_ or bh > 0.60 * wh_ or bw < 0.09 * ww_ or ar > 0.5 * bw * bh:
                continue
            parts = max(1, int(round(bw / (0.148 * ww_))))
            out += [((x + (i + 0.5) * bw / parts) / ww, cy) for i in range(parts)]
        return sorted(out)

    def _cards(r):
        """A daily login page ('log in daily to claim'): each lit card is tapped once. -> cards taken."""
        page = g.screenshot()
        try:
            txt = " ".join(_ocr_lines(_crop(page, r, 0.0, 0.0, 1.0, 1.0), "events_page.png", scale=2)).lower()
        except Exception:
            txt = ""
        if not ("claim" in txt and ("daily" in txt or "login" in txt or "log in" in txt)):
            return 0
        took = 0
        for _ in range(4):
            page = g.screenshot()
            cs = _glow_cards(page, r)
            if not cs:
                break
            g.click_rel(*cs[0]); sleep(2.5)
            g.click_rel(*_at(r, 0.62, 0.12)); sleep(1.2)         # the title: closes the reward card, opens nothing
            if _same(_crop(page, r, 0.31, 0.30, 0.99, 0.97), _crop(g.screenshot(), r, 0.31, 0.30, 0.99, 0.97)):
                break
            took += 1
        return took

    claimed, opened, quiet, shots, visited = 0, 0, [], 0, set()
    r = _win(g.screenshot())
    for _roll in range(9):                                       # the tab list, one screen of it at a time
        seen = set()
        for _tab in range(int(max_tabs)):
            img = g.screenshot()
            if _roll == 0 and _tab == 0:
                cv2.imwrite(os.path.join(BASE, "claude_out", "events_hub.png"), img)
            (lx1, ly1), (lx2, ly2) = _at(r, 0.17, 0.03), _at(r, 0.33, 0.97)   # v679: a tab's dot sits at its right
            # corner; the red top of the calendar icon (left) was taken for one and the calendar page gone through
            dots = [d for d in _red_badges(img, lx1, lx2, ly1, ly2) if round(d[1], 2) not in seen]
            if not dots:
                break
            dx, dy = dots[0]
            seen.add(round(dy, 2))
            g.click_rel(_at(r, 0.16, 0)[0], min(dy + 0.03, _at(r, 0, 0.95)[1])); sleep(2.5)   # the tab under the dot
            got, name = 0, _title(g.screenshot(), r)
            if name != "?" and name in visited:                  # v673: the same tab again after the list was rolled
                continue
            visited.add(name)
            opened += 1
            for _down in range(4):                               # the reward list, rolled down three times at most
                stuck = 0
                for _ in range(int(max_claims)):
                    if close_gem_dialogs(g):
                        log("  ! events: a gem window opened - answered NO, stopping")
                        recover_screen(g)
                        return True
                    page = g.screenshot()
                    if name is None:
                        name = _title(page, r)
                    cs = _ready(page, r)
                    if not cs:
                        break
                    g.click_rel(*cs[0]); sleep(2.2)
                    g.click_rel(*_at(r, 0.62, 0.12)); sleep(1.0)   # the banner: closes a reward card, opens nothing
                    after = g.screenshot()
                    if _same(_crop(page, r, 0.31, 0.30, 0.99, 0.97), _crop(after, r, 0.31, 0.30, 0.99, 0.97)):
                        stuck += 1
                        if stuck >= 2:
                            break
                        continue
                    stuck = 0
                    got += 1
                    if claimed + got >= int(max_claims):
                        break
                before = _crop(g.screenshot(), r, 0.31, 0.30, 0.99, 0.97)
                _drag(g, *_at(r, 0.55, 0.86), *_at(r, 0.55, 0.50), 0.7); sleep(1.5)
                if _same(before, _crop(g.screenshot(), r, 0.31, 0.30, 0.99, 0.97)):
                    break                                        # the end of the list (or a page without a list)
            if not got:
                got = _cards(r)                                  # v672: a daily login page has cards, not buttons
            claimed += got
            if got:
                log(f"  events: '{name}' - {got} reward(s) claimed")
            else:
                quiet.append(name or "?")
                if shots < 3:                                    # a red dot and nothing to claim: its picture for the reader
                    shots += 1
                    send_debug_frame("events_tab%d" % shots, g.screenshot(), gap=3600)
            if claimed >= int(max_claims):
                break
        if claimed >= int(max_claims):
            break
        before = _crop(g.screenshot(), r, 0.0, 0.03, 0.30, 0.97)
        _drag(g, *_at(r, 0.16, 0.86), *_at(r, 0.16, 0.36), 0.8); sleep(1.5)
        if _same(before, _crop(g.screenshot(), r, 0.0, 0.03, 0.30, 0.97)):
            break                                                # the end of the tab list
    try:
        if claimed:
            stat("events_claim", claimed)
    except Exception:
        pass
    log(f"  events: {claimed} reward(s) claimed, {opened} tab(s) with a red dot opened"
        + (f"; nothing to claim on: {', '.join(quiet[:6])} (GO / BUY are never pressed)" if quiet else ""))
    # v714 (vps-04, 7-8 Dec): the hub was left for the general recovery, which pressed X, then BACK, then the hub's
    # X corner (3 steps, 15 times in 6 h). Its X corner (same spot as common.recover_screen, v558) is pressed here.
    try:
        from common import screen_is_clear
        if not screen_is_clear(g):
            g._click_absolute(0.755, 0.192); sleep(2.5)
            if screen_is_clear(g):
                log("  events: Events hub closed (its X)")
    except Exception:
        pass
    recover_screen(g)
    return True


SMART["events"] = events
SMART["event_claims"] = events
SMART["vip_chests"] = vip_chests
SMART["daily_objectives"] = daily_objectives
SMART["daily_rewards"] = daily_objectives


def probe_screens(g, sleep, save):
    """Take screenshots of the screens Claude needs to build the next smart activity (gather).
    save(name, path) uploads each picture. Only presses Space (map/city) and F (search)."""
    tmp = tempfile.gettempdir()
    from control import take_screenshot

    def shot(name):
        p = take_screenshot(os.path.join(tmp, f"kingbot_{name}.jpg"))
        if p:
            save(name, p)

    g.focus()
    shot("probe_1_city")
    press_key("space"); sleep(5)
    shot("probe_2_map")
    press_key("f"); sleep(3)
    shot("probe_3_search")
    press_key("esc"); sleep(2)
    shot("probe_4_after_esc")
    press_key("space"); sleep(5)
    shot("probe_5_back")
    log("Probe screenshots sent.")


# ---------------- alliance technology donation (v57) ----------------
def alliance_tech(g, sleep, max_donations=20):
    """Alliance (O) > Technology > officer-recommended skill > blue DONATE (resources) until chances run out.
    The orange DONATE button costs gems and is never pressed."""
    from common import close_gem_dialogs
    import queue_manager
    rec = None
    if queue_manager.tap_row(g, sleep, "donate"):           # v197: Queue Overview > Alliance Donations
        rec = g.find_image("officer_rec", 0.8)
        if not rec and not [p for p in g.find_image("btn_donate_res", 0.85) if p[0] > 0.6]:
            recover_screen(g)
    if not rec and not [p for p in g.find_image("btn_donate_res", 0.85) if p[0] > 0.6]:
        press_key("o"); sleep(3)
        g.click_rel(0.532, 0.645); sleep(3)                  # Technology
        rec = g.find_image("officer_rec", 0.8)
    if not rec:                                          # v242: the red "Officer's Recommendation" ribbon by colour
        try:
            import cv2
            img0 = g.screenshot(); h0, w0 = img0.shape[:2]
            hsv = cv2.cvtColor(img0, cv2.COLOR_BGR2HSV)
            m = cv2.inRange(hsv, (0, 150, 140), (8, 255, 255)) | cv2.inRange(hsv, (172, 150, 140), (180, 255, 255))
            m[:int(0.2 * h0)] = 0; m[int(0.85 * h0):] = 0; m[:, :int(0.22 * w0)] = 0; m[:, int(0.78 * w0):] = 0
            n_, _l, st_, _c = cv2.connectedComponentsWithStats(m)
            rib = [st_[i] for i in range(1, n_) if st_[i][2] > 0.05 * w0 and st_[i][2] > 4 * st_[i][3]]
            if rib:
                x_, y_, bw_, bh_, _a = max(rib, key=lambda r: r[2])
                rec = [((x_ + bw_ / 2) / w0, (y_ + bh_) / h0 + 0.02)]
                log("    alliance_tech: officer's recommendation found by its red ribbon")
        except Exception:
            pass
    if not rec:                                          # v234: the ribbon by its text (templates were made at 4:3)
        try:
            img0 = g.screenshot(); h0, w0 = img0.shape[:2]
            for x1, y1, x2, y2, t in _ocr_boxes(img0, "at_rec.png", 1.6):
                if "recommend" in t.lower():
                    rec = [((x1 + x2) / 2 / w0, (y2 / h0) + 0.02)]
                    log("    alliance_tech: officer's recommendation found by text")
                    break
        except Exception:
            pass
    if rec:
        g.click_rel(rec[0][0], rec[0][1] + 0.03); sleep(3)   # recommended skill card
    else:
        g.click_rel(0.29, 0.44); sleep(3)                    # first skill card
    done = 0
    for _ in range(int(max_donations)):
        img = g.screenshot()
        b = g.find_image("btn_donate_res", 0.85, img=img)
        b = [p for p in b if p[0] > 0.6]
        if not b:                                         # v234: blue DONATE by its text; the orange one (gems) is skipped
            h, w = img.shape[:2]
            for x1, y1, x2, y2, t in _ocr_boxes(img[int(0.45 * h):, int(0.45 * w):], "at_btn.png", 1.6):
                if "donate" in t.lower():
                    cx, cy = (int(0.45 * w) + (x1 + x2) / 2) / w, (int(0.45 * h) + (y1 + y2) / 2) / h
                    px = img[min(h - 1, int(cy * h) + 6), int(cx * w)]
                    if int(px[0]) > int(px[2]) + 60:          # blue button (resources)
                        b = [(cx, cy)]
                        break
        if not b:
            break
        h, w = img.shape[:2]
        px = img[int(b[0][1] * h), int(b[0][0] * w)]
        if not (int(px[0]) > int(px[2]) + 60):             # button not blue (greyed - no chances left)
            break
        g.click_rel(*b[0]); sleep(1.3)
        if close_gem_dialogs(g):                            # gems must never be spent
            log("  ! alliance_tech: a gem window appeared - answered NO and stopped")
            break
        done += 1
    if not done:
        try:
            import cv2
            from common import BASE
            cv2.imwrite(os.path.join(BASE, "claude_out", "at_none.png"), g.screenshot())
        except Exception:
            pass
    log(f"  alliance_tech: {done} donation(s) made with resources" if done else
        "  - alliance_tech: no donation chances left right now - will try later")
    recover_screen(g); sleep(1)
    recover_screen(g)
    return True


SMART["alliance_tech"] = alliance_tech


# ---------------- attack barbarians (v59, step 1: search + troop window) ----------------
BARB_STATE = {"stop_until": 0}


def _barb_locked(g):
    """The barbarian popup of a level the account may not attack yet: 'Please defeat Lvl N barbarians first.' with a
    blue SEARCH button instead of ATTACK (3 Dec, a young account: level 5 found, level 2 required).
    Returns (N or 0, (x, y) of that SEARCH button) or None."""
    import cv2
    from common import BASE
    img = g.screenshot(); h, w = img.shape[:2]
    boxes = _ocr_boxes(img, "barb_locked.png")
    need, tx, ty, sp = 0, None, None, None
    for x1, y1, x2, y2, t in boxes:
        m = re.search(r"defeat\s*l\s*v\s*[a-z|!]?\s*(\d{1,2})\b", t, re.I) or \
            re.search(r"defeat\s*l\s*v\s*[a-z|!]?\s*([SsZzOo])\b", t)          # v528: digits first ('Lv l 3' was read as 1)
        if m or re.search(r"please\s*defeat|barbarians\s*first", t, re.I):
            tx, ty = (x1 + x2) / 2 / w, (y1 + y2) / 2 / h
            if m:
                raw = m.group(1).translate(str.maketrans("SsZzOoIl", "55220011"))
                need = int(raw) if raw.isdigit() and 1 <= int(raw) <= 55 else 0
        if re.fullmatch(r"\s*search\s*", t, re.I) and (y1 + y2) / 2 / h > 0.3 and (x1 + x2) / 2 / w > 0.25:
            sp = ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h)
    if tx is None:
        # v529: the sentence is not always read (red level number inside it). The blue SEARCH button of the popup is:
        # the search panel is closed by now, so a SEARCH button right of the panel's place belongs to the popup.
        try:
            hit = find_icon(g, "btn_search", min_scale=0.35, max_scale=1.8, steps=24, threshold=0.78, img=img)
        except Exception:
            hit = None
        if hit and hit[0] > 0.45 and not g.find_image("btn_attack_red", 0.75, img=img):
            return 0, (hit[0], hit[1])
        return None
    if sp is None or not (0 < sp[1] - ty < 0.12):
        sp = (tx, ty + 0.05)                                 # the button sits right under the sentence
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", "ba_locked.png"), img)
    except Exception:
        pass
    return need, sp


def _barb_find_attack(g):
    import cv2
    from common import BASE
    img = g.screenshot()
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", "ba_search.png"), img)
    except Exception:
        pass
    a = g.find_image("btn_attack_red", 0.75, img=img)
    return a[0] if a else None


# v325: the map search panel (Barbarians / Fort / resources) moves up or down with the window and the account -
# measured from the owner's picture and the 2026-11-28 ArchLord screenshot, every part of the panel sits at a fixed
# distance from its SEARCH button, so the bot finds SEARCH first and clicks the rest relative to it.
PANEL_OFFS = {"tab_barb": (-51, -121), "tab_fort": (51, -121), "minus": (-90, -44), "plus": (90, -44), "search": (0, 0)}
PANEL_BASE_SCALE = 0.606                                    # btn_search scale on a 946x532 game


def _search_panel(g, img=None):
    """{'tab_barb': (rx, ry), ...} of the open search panel, or None when its SEARCH button is not seen."""
    try:
        hit = find_icon(g, "btn_search", min_scale=0.35, max_scale=1.8, steps=24, threshold=0.78, img=img)
    except Exception:
        hit = None
    if not hit or hit[1] < 0.35:
        return None
    k = hit[3] / PANEL_BASE_SCALE
    gw, gh = 946.0, 532.0
    return {n: (hit[0] + dx * k / gw, hit[1] + dy * k / gh) for n, (dx, dy) in PANEL_OFFS.items()}


def _fort_tab_on(g, P, img=None):
    """v334: True when the 'Barbarian Fort' tab of the search panel is the selected one. The selected tab is the
    darker brown one (ArchLord screenshot: selected 212,187,160 - other 222,207,188)."""
    try:
        img = g.screenshot() if img is None else img
        h, w = img.shape[:2]

        def lum(pt):
            x, y = int(pt[0] * w), int(pt[1] * h)
            box = img[max(0, y - 5):y + 6, max(0, x - 20):x + 21]
            return float(box.mean()) if box.size else 0.0
        return lum(P["tab_fort"]) + 8 < lum(P["tab_barb"])
    except Exception:
        return True                                          # cannot tell - do not block the rally


_BARB_WARN = {}


def _t_barb_warn():
    """v686: True at most once in 6 hours per character (the 'Max Lvl' line missing is a property of the account)."""
    import time as _t
    k = _char_key()
    if _t.time() - _BARB_WARN.get(k, 0) < 6 * 3600:
        return False
    _BARB_WARN[k] = _t.time()
    return True


def _barb_search(g, sleep, lo, hi):
    """Open the barbarian search at level <hi>; if nothing comes up (level not unlocked / none near),
    step down one level inside the panel and search again, down to <lo>. Returns (attack_pos, level)."""
    P = None
    for attempt in range(2):
        press_key("f"); sleep(3)
        g.click_rel(0.285, 0.935); sleep(2)                  # Barbarians icon
        P = _search_panel(g)                                 # v325: the panel's real position
        g.click_rel(*(P["tab_barb"] if P else (0.245, 0.649))); sleep(1.5)   # Barbarians tab (not Fort)
        if g.find_image("barb_tab_on", 0.85) or (P and _search_panel(g)):
            P = P or _search_panel(g)
            break
        try:                                                 # v308: F did nothing - the magnifier button
            recover_screen(g); sleep(1)
            hit = find_icon(g, "map_search_btn", min_scale=0.3, max_scale=1.6, steps=14, threshold=0.70)
            if hit:
                log("    barbarians: F did nothing - tapping the search (magnifier) button")
                g.click_rel(hit[0], hit[1]); sleep(3)
                g.click_rel(0.285, 0.935); sleep(2)          # Barbarians icon
                g.click_rel(0.245, 0.649); sleep(1.5)        # Barbarians tab
                if g.find_image("barb_tab_on", 0.85):
                    break
        except Exception as e:
            log(f"    (magnifier fallback failed: {e!r})")
        import cv2
        from common import BASE
        cv2.imwrite(os.path.join(BASE, "claude_out", "ba_nopanel%d.png" % attempt), g.screenshot())
        recover_screen(g); sleep(2)
    else:
        log("  ! attack_barbarians: the barbarian search panel did not open")
        return None, int(hi)
    try:                                                     # v315: "Max Lvl 21 Barbarians can be attacked."
        img = g.screenshot(); h, w = img.shape[:2]
        txt = " ".join(_ocr_lines(img[int(0.70 * h):int(0.86 * h), int(0.05 * w):int(0.55 * w)], "barb_max.png", scale=2))
        if P and not re.search(r"max\s*l\s*v", txt, re.I):    # v529: the small line right above SEARCH, read 4x larger
            sx, sy = P["search"]
            c2 = img[max(0, int((sy - 0.064) * h)):int((sy - 0.026) * h), max(0, int((sx - 0.17) * w)):int((sx + 0.17) * w)]
            txt = " ".join(_ocr_lines(c2, "barb_max2.png", scale=4)) or txt
        m = re.search(r"max\s*l\s*v\s*\w?\.?\s*([0-9SsZzOoIl]{1,2})\b", txt, re.I)   # v527: 'Lvi', 'Z' for 2 ...
        if not m:                                            # v530: '... 5 Barbarians can be attacked' with a broken start
            m = re.search(r"\b(\d{1,2})\s*(?:[A-Za-z]+\s*){0,3}be\s*attac", txt, re.I)
        if not m and _t_barb_warn():
            # v686: Crownss's search panel has no 'Max Lvl' line at all ('Level: 11 SEARCH') - said once in 6 hours
            log(f"    barbarians: the 'Max Lvl' line was not read ({txt[:60]!r}) - the dashboard levels are used")
        raw = m.group(1).translate(str.maketrans("SsZzOoIl", "55220011")) if m else ""
        if raw.isdigit() and 1 <= int(raw) <= 55:
            mx = int(raw)
            import control as _c
            _c.CITY["barb_max"] = mx
            if int(hi) > mx:
                log(f"    barbarians: this account can attack up to level {mx} - searching {min(int(lo), mx)}-{mx} "
                    f"instead of {lo}-{hi}")
                hi, lo = mx, min(int(lo), mx)
    except Exception as e:
        log(f"    (max barbarian level not read: {e!r})")
    P = P or _search_panel(g) or {"minus": (0.204, 0.758), "plus": (0.394, 0.758), "search": (0.299, 0.821)}
    for _ in range(60):
        g._click_absolute(*P["minus"]); sleep(0.08)          # level down to 1 (fast clicks inside the panel)
    for _ in range(max(0, int(hi) - 1)):
        g._click_absolute(*P["plus"]); sleep(0.12)           # level up
    lvl = int(hi)
    while True:
        sleep(0.8)
        g.click_rel(*P["search"]); sleep(3.5)                # SEARCH
        pos = _barb_find_attack(g)
        if pos:
            return pos, lvl
        try:                                                 # v526: "Please defeat Lvl N barbarians first" + SEARCH
            lk = _barb_locked(g)
            if lk:
                need, sp = lk
                log(f"    barbarians: level {lvl} is not open on this account yet - the game asks for level "
                    f"{need or '?'} first; searching that one" + (f" (below the dashboard's {lo}-{hi}: it is the only way to open them)" if need and need < int(lo) else ""))
                g.click_rel(*sp); sleep(3.5)
                pos = _barb_find_attack(g)
                if pos:
                    return pos, int(need or lvl)
                P2 = _search_panel(g)                        # v527: that button opens the search panel again,
                if P2:                                       # already set to the level the game allows
                    g.click_rel(*P2["search"]); sleep(3.5)
                    pos = _barb_find_attack(g)
                    if pos:
                        import control as _c
                        if need:
                            _c.CITY["barb_max"] = int(need)
                        return pos, int(need or lvl)
                lk2 = _barb_locked(g)
                if lk2:                                      # still locked: one more step down the chain
                    g.click_rel(*lk2[1]); sleep(3.5)
                    pos = _barb_find_attack(g)
                    if pos:
                        return pos, int(lk2[0] or need or lvl)
                log("  ! barbarians: the game's own SEARCH did not bring an attackable barbarian")
                recover_screen(g)
                return None, lvl
        except Exception as e:
            log(f"    (locked-level check failed: {e!r})")
        if lvl <= int(lo) or not g.find_image("btn_back", 0.8):
            return None, lvl
        log(f"    no level {lvl} barbarian came up, trying {lvl - 1}")
        g._click_absolute(*P["minus"]); lvl -= 1               # one level down, panel still open


def _barb_shot(g, name):
    try:
        import cv2
        from common import BASE
        cv2.imwrite(os.path.join(BASE, "claude_out", name), g.screenshot())
    except Exception:
        pass


def _queue_cards(g, img=None):
    """Armies in the right-hand 'Queue n/5' column that opens after ATTACK.
    Returns [(x, y, gathering)] relative - card centre and whether its status icon is green (gathering)."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    colv = hsv[int(0.26 * h):int(0.75 * h), int(0.935 * w):int(0.995 * w), 2]
    if (colv < 110).mean() < 0.35:                            # the dark queue column is not open
        return []
    out = []
    for k in range(5):
        cy = 0.3155 + 0.0852 * k
        ix, iy = int(0.9767 * w), int((cy + 0.0225) * h)
        box = hsv[iy - 6:iy + 7, ix - 7:ix + 8]
        green = cv2.countNonZero(cv2.inRange(box, (40, 110, 110), (85, 255, 255)))
        blue = cv2.countNonZero(cv2.inRange(box, (92, 120, 120), (128, 255, 255)))
        red = cv2.countNonZero(cv2.inRange(box, (0, 120, 120), (10, 255, 255))) + \
            cv2.countNonZero(cv2.inRange(box, (165, 120, 120), (180, 255, 255)))
        if max(green, blue, red) < 25:                        # no status icon -> no army card (or the + hex)
            continue
        out.append((0.966, cy, green >= max(blue, red)))
    return out


def _queue_open(g, img=None):
    """The dark 'Queue n/m' column of the ATTACK panel is on screen (whatever its cards look like)."""
    import cv2
    img = g.screenshot() if img is None else img
    h, w = img.shape[:2]
    v = cv2.cvtColor(img[int(0.26 * h):int(0.75 * h), int(0.935 * w):int(0.995 * w)], cv2.COLOR_BGR2HSV)[:, :, 2]
    return (v < 110).mean() >= 0.35


def _popup_march(g, sleep):
    """v528: the orange March button of the army popup that is ALREADY open next to the queue column. On an account
    with one march slot ('Queue 1/1') the game opens it by itself for the only army, and that army's card sits
    higher than the 5-slot layout this bot measured - the card was not found and the chain stopped (3 Dec)."""
    import cv2
    img = g.screenshot()
    h, w = img.shape[:2]
    if not _queue_open(g, img):
        return False
    x0, x1, y0, y1 = int(0.76 * w), int(0.93 * w), int(0.12 * h), int(0.80 * h)
    m = cv2.inRange(cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV), (12, 150, 190), (28, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    best = max(range(1, n), key=lambda i: st[i][4], default=None)
    if best is None or st[best][4] < 400 or st[best][2] < 0.05 * w:
        return False
    g.click_rel((x0 + cen[best][0]) / w, (y0 + cen[best][1]) / h); sleep(3)
    return True


def _card_march(g, sleep, card):
    """Click an army card in the queue column, then the orange March in its popup. True if pressed."""
    import cv2
    g.click_rel(card[0], card[1]); sleep(1.5)
    img = g.screenshot()
    h, w = img.shape[:2]
    y0, y1 = int((card[1] - 0.14) * h), int((card[1] + 0.14) * h)
    x0, x1 = int(0.78 * w), int(0.92 * w)
    hsv = cv2.cvtColor(img[max(0, y0):y1, x0:x1], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (12, 150, 190), (28, 255, 255))     # orange March button
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    best = max(range(1, n), key=lambda i: st[i][4], default=None)
    if best is None or st[best][4] < 400:
        return False
    g.click_rel((x0 + cen[best][0]) / w, (max(0, y0) + cen[best][1]) / h); sleep(3)
    return True


def _barb_close(g, sleep):
    """Close the ATTACK queue panel without marching: tap empty map spots until the column is gone."""
    try:                                                     # v683: the column only exists on the map. In the city a dark
        if what_screen(g) == "city":                         # right edge was taken for it and these "empty" taps hit
            return                                           # buildings - one opens the kingdom history (23 min lost)
    except Exception:
        pass
    for spot in ((0.42, 0.82), (0.30, 0.55), (0.60, 0.30)):
        if not (_queue_cards(g) or _queue_open(g)):          # v528: the column counts even when no card was read
            break
        g.click_rel(*spot); sleep(1.5)
        recover_screen(g); sleep(0.5)
    if _queue_cards(g) or _queue_open(g):
        log("  ! attack_barbarians: the army panel did not close")
        _barb_shot(g, "ba_stuck.png")


def _ap_refill(g, sleep):
    """AP window: press the blue USE of an action-point item (never a gem price). True if one was used."""
    from common import close_gem_dialogs
    img = g.screenshot()
    use = g.find_image("btn_use", 0.8, img=img)
    if not use:
        return False
    h, w = img.shape[:2]
    for x, y in use:
        px = img[int(y * h), int(x * w)]
        if int(px[0]) > int(px[2]) + 40:                        # blue USE button only
            g.click_rel(x, y); sleep(2)
            if close_gem_dialogs(g):
                log("  ! attack_barbarians: a gem window appeared - answered NO")
                return False
            log("  attack_barbarians: used one reserve action-point item")
            return True
    return False


def _ap_blocked(g):
    return bool(g.find_image("btn_use", 0.85) or g.find_image("btn_march", 0.78))



# ---------------- v138: army builder (commanders + troop type) and extra marches ----------------
TROOP_WORDS = {
    "infantry": ("axeman", "swordsman", "pikeman", "spearman", "warrior", "legion", "infantry", "samurai", "berserker",
                 "huskarl", "hwarang", "jaguar", "immortal", "throwing", "longswordsman", "hoplite", "guard"),
    "archer": ("crossbow", "bowman", "archer", "longbow", "chu-ko", "chukonu", "yumi", "camel", "hwacha", "slinger", "amazon"),
    "cavalry": ("knight", "cavalry", "horse", "lancer", "mamluk", "conquistador", "cataphract", "rider", "keshik", "elephant", "bear"),
    "siege": ("catapult", "trebuchet", "ballista", "siege", "mangonel", "battering"),
}


def _norm_name(t):
    # v340: accents and ligatures folded ("Æthelflæd" == "Aethelflaed", "Lü Bu" == "Lu Bu")
    import roster
    return roster.fold(t)


def _pick_commander_in_list(g, sleep, name, tag):
    """The commander list is open: find <name> by OCR (scrolling down a few times) and click it.
    Saves a picture of every page to claude_out so a wrong layout can be fixed. True if clicked."""
    import cv2
    from common import BASE
    import roster
    wants = [v for v in roster.variants(name) if len(v) >= 4] or [_norm_name(name)]   # v340: every spelling
    want = wants[0]
    if not want:
        return False
    for page in range(6):
        img = g.screenshot()
        h, w = img.shape[:2]
        cv2.imwrite(os.path.join(BASE, "claude_out", "cmd_%s%d.png" % (tag, page)), img)
        for x1, y1, x2, y2, txt in _ocr_boxes(img, "cmd_ocr.png"):
            t = _norm_name(txt)
            if len(t) >= 4 and any(t in wv or wv in t or (len(wv) > 6 and wv[:7] in t) for wv in wants):
                g.click_rel(((x1 + x2) / 2) / w, ((y1 + y2) / 2) / h); sleep(1.5)
                # a USE / SELECT / CONFIRM button may follow
                for key in ("btn_use", "btn_confirm", "btn_select"):
                    try:
                        b = g.find_image(key, 0.8)
                    except Exception:
                        b = None
                    if b:
                        g.click_rel(*b[0]); sleep(1.5)
                        break
                log(f"    army: {tag} commander -> {name}")
                return True
        _drag(g, 0.50, 0.70, 0.50, 0.38)
        sleep(1.2)
    log(f"  ! army: commander '{name}' not in the free-commander list - busy on another march or not owned "
        f"(pictures saved as cmd_{tag}*.png)")
    try:
        import control as _c
        _c.CITY.setdefault("preset_missing", {})[name] = time.strftime("%Y-%m-%d %H:%M")   # v299: shown in the dashboard
    except Exception:
        pass
    return False


def _set_troop_type(g, sleep, troop_type, troops):
    """New Troop window: CLEAR, then fill the first row of <troop_type>. Rows are matched by unit name (OCR)."""
    import cv2
    from common import BASE
    words = TROOP_WORDS.get(troop_type or "", ())
    if not words:
        return False
    g.click_rel(0.521, 0.697); sleep(1.2)                    # CLEAR
    for page in range(3):
        img = g.screenshot()
        h, w = img.shape[:2]
        crop = img[int(0.31 * h):int(0.59 * h), int(0.47 * w):int(0.74 * w)]
        for x1, y1, x2, y2, txt in _ocr_boxes(crop, "troop_rows.png"):
            if any(k in txt.lower() for k in words):
                ry = (int(0.31 * h) + (y1 + y2) / 2) / h + 0.028    # the slider sits under the unit name
                # drag the knob to the far right (max), the game caps it at the march size
                _drag(g, 0.513, ry, 0.70, ry)
                sleep(1.2)
                cv2.imwrite(os.path.join(BASE, "claude_out", "army_troops.png"), g.screenshot())
                log(f"    army: troops -> {troop_type} ({txt.strip()})")
                if int(troops or 0) > 0:
                    _set_troop_count(g, sleep, ry, int(troops))
                return True
        _drag(g, 0.60, 0.55, 0.60, 0.36); sleep(1.2)
    log(f"  ! army: no {troop_type} row found - the loadout troops are kept")
    return False


def _set_troop_count(g, sleep, ry, troops):
    """v189: after the slider is at max, drag it back to the requested count.

    The maximum is read from the 'current / max' text next to the slider; when that cannot be
    read the maximum is kept and the log says so.
    """
    import re
    try:
        img = g.screenshot()
        h, w = img.shape[:2]
        boxes = _ocr_boxes(img[int((ry - 0.05) * h):int((ry + 0.05) * h), int(0.55 * w):int(0.95 * w)],
                           "troop_count_ocr.png", 2.0)
    except Exception as e:
        log(f"    army: could not read the troop count ({e!r}) - keeping the maximum")
        return False
    text = " ".join(t for *_xy, t in boxes)
    nums = [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", text)]
    capacity = max(nums) if nums else 0
    if capacity <= 0:
        log(f"    army: troop maximum not readable ('{text[:40]}') - keeping the maximum")
        return False
    want = min(int(troops), capacity)
    frac = max(0.02, min(1.0, want / float(capacity)))
    x_from = 0.513 + (0.70 - 0.513) * frac
    _drag(g, 0.70, ry, x_from, ry)
    sleep(1.0)
    log(f"    army: troop count asked {want:,} of a maximum {capacity:,}")
    return True


def _build_army(g, sleep, loadout=1, commander1="", commander2="", troop_type="", troops=0):
    """New Troop window is open. Red loadout <n> first; if a primary commander is set, swap in the chosen
    commanders and troop type. Anything that fails keeps what the loadout already put in."""
    if (troop_type or "").strip().lower() == "commander":    # v522 (owner): "the commander chooses" - troops and
        troop_type = ""                                      # their number stay as the game filled them
    if loadout is not None and str(loadout) in ("0", "0.0"):  # v525: troop queues - no red loadout, the army the game shows
        pass
    else:
        g.click_rel(0.753, 0.428 + (int(loadout or 1) - 1) * 0.0394); sleep(2)   # red loadout <n>
    if not (commander1 or "").strip():
        if troop_type and g.find_image("btn_march", 0.78):
            _set_troop_type(g, sleep, troop_type, troops)
        return
    g.click_rel(0.33, 0.37); sleep(2.5)                      # primary commander portrait -> list
    if not _pick_commander_in_list(g, sleep, commander1, "p"):
        recover_screen(g) if not g.find_image("btn_march", 0.78) else None
        sleep(1)
    if (commander2 or "").strip() and g.find_image("btn_march", 0.78):
        g.click_rel(0.405, 0.50); sleep(2.5)                 # secondary commander
        if not _pick_commander_in_list(g, sleep, commander2, "s"):
            recover_screen(g) if not g.find_image("btn_march", 0.78) else None
            sleep(1)
    if troop_type and g.find_image("btn_march", 0.78):
        _set_troop_type(g, sleep, troop_type, troops)


def _send_extra_march(g, sleep, lvl, m, use_ap_items):
    """Send one more army from the city to a level <lvl> barbarian (the same target: the nearest one)."""
    pos, _ = _barb_search(g, sleep, lvl, lvl)
    if not pos:
        log(f"  ! extra march: level {lvl} barbarian not found again")
        return False
    g.click_rel(*pos); sleep(3)
    nt = g.find_image("btn_new_troop", 0.78)
    if not nt:
        log("  ! extra march: no free march slot (New Troop missing)")
        _barb_close(g, sleep)
        return False
    g.click_rel(*nt[0]); sleep(3)
    _build_army(g, sleep, m.get("loadout") or 1, m.get("commander1") or "", m.get("commander2") or "",
                m.get("troop_type") or "", m.get("troops") or 0)
    b = g.find_image("btn_march", 0.78)
    g.click_rel(*(b[0] if b else (0.656, 0.696))); sleep(3)
    if _ap_blocked(g):
        if not (use_ap_items and g.find_image("btn_use", 0.85) and _ap_refill(g, sleep)):
            log("  extra march: action points finished")
            recover_screen(g); sleep(1); recover_screen(g)
            return False
        b = g.find_image("btn_march", 0.78)
        if b:
            g.click_rel(*b[0]); sleep(3)
    return not _ap_blocked(g)


def _recall_extra_armies(g, sleep, keep):
    """Camped (standby) armies on the map beyond 'keep' are sent home: tap the army card on the right, then the
    gold Return hex (curved arrow, hotkey R) that comes up over the army. 29 Nov: 5/5 armies sat camped while
    the dashboard asked for one barbarian march."""
    img = g.screenshot()
    icons = _march_icons(img)
    standby = [y for y, st in icons if st == "standby"]
    if len(standby) <= keep:
        return 0
    log(f"  attack_barbarians: {len(standby)} armies camped on the map, the dashboard asks for {keep} - "
        f"sending {len(standby) - keep} home")
    sent = 0
    for y in reversed(standby[keep:]):                       # bottom first, so the upper cards keep their place
        g.click_rel(0.965, y - 0.025); sleep(1.8)
        hit = find_icon(g, "btn_army_return", 0.6, 1.6, 11, 0.75)
        if hit:
            g.click_rel(hit[0], hit[1]); sleep(1.5)
            sent += 1
        else:
            log("    ! the Return button did not come up for that army - left as it is")
    log(f"  attack_barbarians: {sent} extra army(ies) sent home")
    return sent


def red_badges(img, box=(0, 1, 0, 1), min_d=0.008, max_d=0.03):
    """v389 (owner rule): a small red circle on a game button = a reward / something to do there (mail count,
    alliance gifts, VIP chest, events). [(x, y, diameter)] relative, inside box (x0, x1, y0, y1)."""
    import cv2, numpy as np
    H, W = img.shape[:2]
    x0, x1, y0, y1 = int(box[0] * W), int(box[1] * W), int(box[2] * H), int(box[3] * H)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 150, 150), (7, 255, 255)) | cv2.inRange(hsv, (172, 150, 150), (180, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        if not (min_d * W <= w <= max_d * W and 0.7 <= h / max(w, 1) <= 1.4):
            continue
        (cx, cy), r = cv2.minEnclosingCircle(c)
        if cv2.contourArea(c) < 0.55 * np.pi * r * r:
            continue
        out.append(((x0 + cx) / W, (y0 + cy) / H, w / W))
    return out


def has_badge(img, bx, by, reach=0.045):
    """A red badge sits on the top-right of the button at (bx, by)."""
    return any(bx - 0.01 <= x <= bx + reach and by - reach * 1.8 <= y <= by + 0.01
               for x, y, _ in red_badges(img, (max(0, bx - 0.03), min(1, bx + 0.06), max(0, by - 0.1), min(1, by + 0.04))))


# v389: city HUD buttons (hotkey row bottom right; events scroll top right) - owner's red-dot list.
# Commanders (P) and settings dots are skipped on purpose (owner: ignore those).
HUD_BADGE_BTNS = {"alliance": (0.802, 0.94), "mail": (0.900, 0.94), "events": (0.935, 0.09), "vip": (0.075, 0.06)}


def hud_badges(img):
    """Which city buttons carry a red badge now -> set of names (alliance / mail / events / vip)."""
    found = set()
    for name, (bx, by) in HUD_BADGE_BTNS.items():
        try:
            if has_badge(img, bx, by):
                found.add(name)
        except Exception:
            pass
    return found


def troop_bubbles(img):
    """Finished troops wait in a white speech bubble with the unit portrait over the training building.
    v408: found by the portrait itself - a purple / blue square with a gold border inside a white bubble (the first
    version took any white blob and also hit event icons and building menus). [(x, y)] relative, best first."""
    import cv2, numpy as np
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    core = cv2.inRange(hsv, (125, 90, 90), (165, 255, 255)) | cv2.inRange(hsv, (100, 140, 120), (121, 255, 255))
    core = cv2.morphologyEx(core, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    gold = cv2.inRange(hsv, (15, 120, 160), (34, 255, 255))
    white = cv2.inRange(hsv, (0, 0, 190), (180, 55, 255))
    cs, _ = cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        if not (0.016 * W <= w <= 0.045 * W and 0.6 <= h / w <= 1.5):
            continue
        cx, cy = (x + w / 2) / W, (y + h / 2) / H
        if (cx < 0.19 and cy < 0.9) or cy < 0.13 or cy > 0.93 or (cx > 0.66 and cy > 0.84):
            continue                                   # Queue Overview panel / top HUD / button row
        p = max(3, int(w * 0.35))
        x0, y0, x1, y1 = max(0, x - p), max(0, y - p), min(W, x + w + p), min(H, y + h + p)
        area = max(1, (x1 - x0) * (y1 - y0) - w * h)
        g_ = (gold[y0:y1, x0:x1].sum() - gold[y:y + h, x:x + w].sum()) / 255 / area
        w_ = (white[y0:y1, x0:x1].sum() - white[y:y + h, x:x + w].sum()) / 255 / area
        if g_ >= 0.10 and w_ >= 0.18:
            out.append((g_ + w_, cx, cy))
    # v444 (owner: finished infantry / archers / siege were never collected): the bubble really holds a small
    # SHIELD with the unit on it - green for low tiers, blue / purple for high ones - and no gold square. Found by
    # the white bubble itself (33x30 px at 946 wide, a third of it white) with a green / blue / purple shield inside.
    try:
        whb = cv2.inRange(hsv, (0, 0, 205), (180, 45, 255))
        shield = cv2.inRange(hsv, (40, 90, 90), (85, 255, 255)) | cv2.inRange(hsv, (98, 110, 90), (165, 255, 255))
        n, _lab, st, _ce = cv2.connectedComponentsWithStats(whb, connectivity=8)
        for i in range(1, n):
            x, y, w, h, a = [int(v) for v in st[i]]
            if not (0.0325 * W <= w <= 0.039 * W and 0.78 <= h / w <= 1.02):
                continue
            cx, cy = (x + w / 2) / W, (y + h / 2) / H
            if (cx < 0.19 and cy < 0.9) or cy < 0.13 or cy > 0.93 or (cx > 0.66 and cy > 0.84):
                continue
            wf = a / float(w * h)
            sf = shield[y:y + h, x:x + w].sum() / 255.0 / (w * h)
            gf = gold[y:y + h, x:x + w].sum() / 255.0 / (w * h)     # v445: the shield has a thin gold edge
            if 0.25 <= wf <= 0.46 and sf >= 0.06 and gf >= 0.05 and not any(abs(cx - ox) < 0.03 and abs(cy - oy) < 0.05 for _, ox, oy in out):
                out.append((sf + wf, cx, cy - 0.012))            # the shield sits a little above the box centre
    except Exception:
        pass
    return [(x, y) for _, x, y in sorted(out, reverse=True)]


def recall_armies(g, sleep):
    """v387 dashboard: every army camped (standing by) on the map goes home, so the bot is free for other tasks."""
    if _in_city(g) or not _on_map(g):
        press_key("space"); sleep(6)
    n = _recall_extra_armies(g, sleep, 0)
    log(f"  recall_armies: {n} army(ies) sent back to the city")
    return n


SMART["recall_armies"] = recall_armies


def _barb_day(add=0):
    """Barbarians attacked today (UTC game day) by this character; add=1 counts one more."""
    import time as _t
    p = os.path.join(BASE, "barb_day.json")
    d = load_json(p, {}) if os.path.isfile(p) else {}
    day, ck = _t.strftime("%Y-%m-%d", _t.gmtime()), _char_key()
    if d.get("day") != day:
        d = {"day": day, "n": {}}
    n = int((d.get("n") or {}).get(ck, 0)) + int(add)
    if add:
        d.setdefault("n", {})[ck] = n
        save_json(p, d)
    return n


def attack_barbarians(g, sleep, min_level=1, max_level=10, hold=True, loadout=1, need_qin=False, dry_run=False,
                      chain=True, use_ap_items=False, max_attacks=30, wait_between=40, commander1="", commander2="",
                      troops=100000, troop_type="archer", marches=1, extra_marches=None,
                      queues=None, per_target=1, strongest_first=False, daily_max_on=True, daily_max=100,
                      min_ap_on=False, min_ap=500, restart_full_ap=True, radius_km=50, min_troops_pct=0):
    """Search a barbarian (max_level down to min_level), tick 'Hold position', attack with loadout <n>.
    v525 (owner): the dashboard's troop queues. Each queue that is switched on is one army: commander /
    supporter ('' = whoever the game puts in), troop types, an optional unit limit. per_target armies go to the
    same barbarian. daily_max, min_ap and restart_full_ap are followed; radius_km and min_troops_pct are accepted
    but not acted on yet (the game's own search picks the nearest barbarian).
    chain: the same army keeps hunting - after each kill it searches the next barbarian near it and attacks it,
    one after another, until action points run out (or max_attacks). use_ap_items: when AP runs out, use reserve
    AP items from the bag (never gems) and carry on."""
    import time as _t
    qmode = isinstance(queues, list) and any(isinstance(q, dict) for q in queues)
    if qmode:
        on = [q for q in queues if isinstance(q, dict) and q.get("on")]
        if not on:
            log("  - attack_barbarians: no troop queue is switched on in the dashboard - nothing to send")
            return True
        if strongest_first:                                  # the biggest army opens the attack
            on.sort(key=lambda q: -(int(q.get("limit") or 0) if q.get("limit_on") else 10 ** 9))
        use = on[:max(1, min(5, int(per_target or 1)))]

        def _q(q):
            ty = [str(x) for x in (q.get("types") or []) if str(x) in ("infantry", "cavalry", "archer", "siege")]
            tt = ty[0] if len(ty) == 1 else "commander"      # one type ticked -> only that type; several -> the game fills
            return {"loadout": 0, "commander1": str(q.get("commander1") or ""), "commander2": str(q.get("commander2") or ""),
                    "troop_type": tt, "troops": int(q.get("limit") or 0) if q.get("limit_on") else 0}
        q0 = _q(use[0])
        loadout, commander1, commander2, troop_type, troops = 0, q0["commander1"], q0["commander2"], q0["troop_type"], q0["troops"]
        extra_marches, marches = [_q(q) for q in use[1:]], len(use)
        log(f"    attack_barbarians: {len(on)} troop queue(s) on, {len(use)} army(ies) per target; first: "
            f"{commander1 or 'any idle commander'} / {troop_type if troop_type != 'commander' else 'troops as the game fills'}"
            + (f", limit {troops:,}" if troops else ""))
    elif not (commander1 or "").strip():                            # TASK-07: per-task commander preset
        commander1, commander2 = _preset("barbarians")
    if daily_max_on and _barb_day() >= int(daily_max or 0):
        log(f"  - attack_barbarians: {_barb_day()} barbarians today - the daily limit of {int(daily_max or 0)} is reached")
        return True
    apv = read_action_points(g, sleep, "the barbarian attack")     # v422 (owner): read before every attack task
    if apv:
        if min_ap_on and apv[0] < int(min_ap or 0):
            log(f"  - attack_barbarians: {apv[0]} action points - starts at {int(min_ap or 0)} (dashboard)")
            return True
        if BARB_STATE.get("need_full") and restart_full_ap and apv[1] and apv[0] < apv[1]:
            log(f"  - attack_barbarians: {apv[0]}/{apv[1]} action points - starts again when they are full (dashboard)")
            return True
        BARB_STATE["need_full"] = False
        if apv[0] < 50 and not use_ap_items:
            log(f"  - attack_barbarians: {apv[0]} action points - an attack needs up to 50; waiting (no AP items used)")
            return True
        BARB_STATE["stop_until"] = 0
    if _t.time() < BARB_STATE["stop_until"]:
        log("  - attack_barbarians: paused (no action points earlier)")
        return True
    if _queue_cards(g):                                       # a queue panel was left open
        _barb_close(g, sleep)
    if _in_city(g) or not _on_map(g):
        press_key("space"); sleep(6)
    if not goto_map(g, sleep, "attack_barbarians"):
        return True
    lo, hi = sorted((int(min_level), int(max_level)))
    # v524 (owner): marches = 0 -> automatic: the first army and then one more for every march slot that is free at
    # that moment (5 at most). Extra marches set in the dashboard are used first, the rest go with red loadout
    # 2, 3 ... and the troops the game fills in. Nothing is recalled in this mode.
    auto_marches = marches is not None and str(marches).strip() in ("0", "0.0")
    if auto_marches:
        extra_marches = [m for m in (extra_marches or []) if isinstance(m, dict)][:4]
        while len(extra_marches) < 4:
            extra_marches.append({"loadout": len(extra_marches) + 2, "commander1": "", "commander2": "", "troop_type": "commander"})
        marches = 5
        log("    attack_barbarians: marches - automatic (every free march slot, 5 at most)")
    allowed = max(1, int(marches or 1)) + len(extra_marches or [])
    try:                                                     # v379 (owner): play with exactly the marches the
        _recall_extra_armies(g, sleep, allowed)               # dashboard asks for - extra camped armies go home
    except Exception as e:
        log(f"    (recall check failed: {e!r})")
    kills, army_out, our_y = 0, False, None
    rounds = int(max_attacks) if chain else 1
    t_start = _t.time()
    for rnd in range(rounds):
        if rnd and _t.time() - t_start > 11 * 60:            # v371: the 15-minute task guard restarted the bot in
            log(f"  attack_barbarians: {kills} attack(s) in 11 min - stopping here, more next round "   # the middle
                "(so the other tasks of the round still run)")                                          # of the chain
            _barb_close(g, sleep)
            break
        pos, lvl = _barb_search(g, sleep, lo, hi)
        if not pos:
            log(f"  ! attack_barbarians: no barbarian level {lo}-{hi} found near")
            break
        try:                                                 # v548 (4 Dec, ArchLord): on a map whose weakest barbarians
            if int(lvl) > int(hi):                           # are level 26+ the search gave level 31 for "1-15" - attacked
                log(f"  ! attack_barbarians: the search gave a level {lvl} barbarian, above the dashboard's {lo}-{hi} - "
                    "not attacked (this map has no weaker ones: raise the levels in the dashboard)")
                try:
                    notify("info", f"مهاجمة البرابرة: أضعف البرابرة حولك مستوى {lvl} وهو أعلى من الحد المحدد ({lo}-{hi}). ارفع مستوى البرابرة من اللوحة ليهاجم البوت.")
                except Exception:
                    pass
                _barb_close(g, sleep)
                break
        except (TypeError, ValueError):
            pass
        if hold:
            hp = [p for p in g.find_image("hold_pos_off", 0.85) if abs(p[1] - pos[1]) < 0.1]
            if hp:
                g.click_rel(*hp[0]); sleep(0.8)
            pos = _barb_find_attack(g) or pos
        else:                                                # v549 (owner, 4 Dec): hold switched off in the dashboard ->
            try:                                             # the game's ticked "Hold position after attack" is unticked
                import cv2
                im = g.screenshot(); H_, W_ = im.shape[:2]
                cx, cy = int((pos[0] - 0.055) * W_), int((pos[1] + 0.057) * H_)
                box = im[max(0, cy - int(0.016 * H_)):cy + int(0.016 * H_), max(0, cx - int(0.010 * W_)):cx + int(0.010 * W_)]
                gr = cv2.inRange(cv2.cvtColor(box, cv2.COLOR_BGR2HSV), (45, 120, 110), (75, 255, 255))
                if box.size and float(gr.mean()) / 255.0 > 0.18:
                    log("    barbarians: 'Hold position after attack' was ticked - unticking it (hold is off in the dashboard)")
                    g.click_rel(pos[0] - 0.055, pos[1] + 0.057); sleep(0.8)
                    pos = _barb_find_attack(g) or pos
            except Exception as e:
                log(f"    (hold box not checked: {e!r})")
        g.click_rel(*pos); sleep(3)                              # ATTACK
        _barb_shot(g, "ba_troops%d.png" % min(rnd, 2))
        if dry_run:
            log(f"  attack_barbarians (test): level {lvl} found, troop window saved - nothing sent")
            break
        sent = False
        cards = _queue_cards(g)
        free = [c for c in cards if not c[2]]
        log(f"    queue column: {len(cards)} army card(s), {len(free)} not gathering")
        if army_out or free:                                 # v374: a camped army on the map is used first -
            # a new army each round left 5/5 armies camped after the bot restarts (hold position)
            pick = None
            if free:
                pick = next((c for c in free if our_y is not None and abs(c[1] - our_y) < 0.02), free[-1])
            if pick and _card_march(g, sleep, pick):
                our_y = pick[1]
                _barb_shot(g, "ba_chain%d.png" % min(rnd, 2))
                for _ in range(2):
                    if not g.find_image("btn_use", 0.85):
                        break
                    if not (use_ap_items and _ap_refill(g, sleep)):
                        log("  attack_barbarians: action points finished" +
                            ("" if use_ap_items else " (reserve AP items are off)") + " - stopping for 1 hour")
                        BARB_STATE["stop_until"] = _t.time() + 3600; BARB_STATE["need_full"] = True; BARB_STATE["go_home"] = bool(BARB_STATE.get("return_no_ap"))
                        _barb_close(g, sleep)
                        return True
                    _card_march(g, sleep, pick)
                sent = not g.find_image("btn_use", 0.85)
                army_out = army_out or sent
        if not sent and not g.find_image("btn_new_troop", 0.78) and _popup_march(g, sleep):   # v528
            log("    the army's March button was already open - pressed")
            for _ in range(2):
                if not g.find_image("btn_use", 0.85):
                    break
                if not (use_ap_items and _ap_refill(g, sleep)):
                    log("  attack_barbarians: action points finished" +
                        ("" if use_ap_items else " (reserve AP items are off)") + " - stopping for 1 hour")
                    BARB_STATE["stop_until"] = _t.time() + 3600; BARB_STATE["need_full"] = True; BARB_STATE["go_home"] = bool(BARB_STATE.get("return_no_ap"))
                    _barb_close(g, sleep)
                    return True
                _popup_march(g, sleep)
            sent = not g.find_image("btn_use", 0.85)
            army_out = army_out or sent
        if not sent and army_out:
            _barb_shot(g, "ba_nomarch.png")
            log("  ! attack_barbarians: the army on the map did not march - stopping the chain")
            _barb_close(g, sleep)
            break
        if not sent:
            nt = g.find_image("btn_new_troop", 0.78)
            if not nt:
                if army_out:
                    log("  ! attack_barbarians: could not pick the army on the map - stopping the chain")
                else:
                    log("  ! attack_barbarians: no free march slot (New Troop missing) and no idle army on the map")
                _barb_close(g, sleep)
                break
            g.click_rel(*nt[0]); sleep(3)
            _build_army(g, sleep, loadout, commander1, commander2, troop_type if (qmode or (commander1 or "").strip()) else "", troops)
            if need_qin and not g.find_image("qin_face", 0.72):
                log("  ! attack_barbarians: Qin Shi Huang is not in this loadout / not in the city - attack cancelled")
                _barb_shot(g, "ba_not_qin.png")
                recover_screen(g)
                break
            m = g.find_image("btn_march", 0.78)
            g.click_rel(*(m[0] if m else (0.656, 0.696))); sleep(3)
            for _ in range(2):
                if not _ap_blocked(g):
                    break
                if not (use_ap_items and g.find_image("btn_use", 0.85) and _ap_refill(g, sleep)):
                    break
                m = g.find_image("btn_march", 0.78)
                if m:
                    g.click_rel(*m[0]); sleep(3)
            if _ap_blocked(g):
                log("  attack_barbarians: action points finished" +
                    ("" if use_ap_items else " (reserve AP items are off)") + " - stopping for 1 hour")
                BARB_STATE["stop_until"] = _t.time() + 3600; BARB_STATE["need_full"] = True; BARB_STATE["go_home"] = bool(BARB_STATE.get("return_no_ap"))
                recover_screen(g); sleep(1); recover_screen(g)
                break
            army_out = True
            extra = [m for m in (extra_marches or []) if isinstance(m, dict)][:max(0, int(marches or 1) - 1)]
            for i, m in enumerate(extra):
                sleep(2)
                ok = _send_extra_march(g, sleep, lvl, m, use_ap_items)
                log(f"  attack_barbarians: extra march {i + 2} -> level {lvl} " + ("sent" if ok else ("no free slot - that is all" if auto_marches else "NOT sent")))
                if not ok:
                    break
        kills += 1
        try:
            stat("barb")
        except Exception:
            pass
        try:
            n_day = _barb_day(1)
            if daily_max_on and n_day >= int(daily_max or 0):
                log(f"  attack_barbarians: {n_day} barbarians today - the daily limit is reached, stopping")
                _barb_close(g, sleep)
                break
        except Exception:
            pass
        log(f"  attack_barbarians: attack {kills} -> level {lvl} barbarian ({'troop queues' if qmode else 'red loadout %s' % loadout}, {max(1, int(marches or 1))} march(es), hold {'on' if hold else 'off'})")
        if not (chain and hold) or rnd == rounds - 1:
            break
        sleep(float(wait_between) + (25 if kills == 1 else 0))     # march + battle
        recover_screen(g)
    log(f"  attack_barbarians: {kills} attack(s) this run")
    return True


SMART["attack_barbarians"] = attack_barbarians


def chain_barbarians(g, sleep, queues=None, min_level=1, max_level=10, daily_max_on=True, daily_max=100,
                     use_ap_items=False, min_ap_on=False, min_ap=500, restart_full_ap=False, return_no_ap=False,
                     strongest_first=False, cluster_km=3, min_chain=2, radius_km=50, aoe_km=1, min_troops_pct=55,
                     recall_gather=False, wait_in_cluster=True):
    """v538 (owner, 4 Dec): 'Chain Barbarians' - the army stays on the map and walks from one barbarian to the next
    instead of going home after each fight. It is the barbarian attack with hold + chain always on and a long run
    (up to 100 attacks, the 11-minute limit of a run still applies; the next round carries on with the same army).
    Followed: troop queues, level range, daily limit, action-point items, start at N points, start again when
    full, return to the city when the points run out. NOT followed yet - the bot takes the nearest barbarian the
    game's own search gives and has no map of all barbarians: cluster_km, min_chain, radius_km, aoe_km,
    min_troops_pct, recall_gather, wait_in_cluster."""
    BARB_STATE["return_no_ap"] = bool(return_no_ap)
    BARB_STATE["go_home"] = False
    try:
        res = attack_barbarians(g, sleep, min_level=min_level, max_level=max_level, hold=True, chain=True, max_attacks=100,
                                use_ap_items=use_ap_items, queues=queues, per_target=1, strongest_first=strongest_first,
                                daily_max_on=daily_max_on, daily_max=daily_max, min_ap_on=min_ap_on, min_ap=min_ap,
                                restart_full_ap=restart_full_ap)
        if BARB_STATE.get("go_home"):
            try:
                n = recall_armies(g, sleep)
                log(f"  chain_barbarians: action points are out - {n} army(ies) sent home (dashboard)")
            except Exception as e:
                log(f"  ! chain_barbarians: the army was not sent home: {e!r}")
        return res
    finally:
        BARB_STATE["return_no_ap"] = False
        BARB_STATE["go_home"] = False


SMART["chain_barbarians"] = chain_barbarians


COMMANDER_NAMES = ["Aethelflaed", "Afonso", "Alexander Nevsky", "Alexander the Great", "Alp Arslan", "Amanitore", "Archimedes", "Artemisia", "Arthur Pendragon", "Ashurbanipal", "Attila", "Babur", "Bai Qi", "Baibars", "Belisarius", "Belisarius Prime", "Bertrand du Guesclin", "Bjorn Ironside", "Boudica", "Boudica Prime", "Cao Cao", "Casimir", "Catherine de' Medici", "Centurion", "Chandragupta", "Charlemagne", "Charles Martel", "Cheok Jun-Gyeong", "Choe Yeong", "City Keeper", "Cleopatra", "Constance", "Constantine", "Cyrus the Great", "Diaochan", "Dido", "Dragon Lancer", "Edward", "El Cid", "Eleanor of Aquitaine", "Elizabeth", "Eulji Mundeok", "Flavius Aetius", "Frederick", "Gaius Marius", "Gajah Mada", "Gang Gamchan", "Genghis Khan", "Gilgamesh", "Gonzalo de Cordoba", "Gorgo", "Guan Yu", "Hannibal Barca", "Harald Sigurdsson", "Hayam Wuruk", "Hector", "Henry", "Heraclius", "Hermann", "Hermann Prime", "Honda Tadakatsu", "Huo Qubing", "Imhotep", "Ishida Mitsunari", "Ivar the Boneless", "Jadwiga", "Jan Zizka", "Joan of Arc", "Joan of Arc Prime", "John Hunyadi", "Julius Caesar", "Justinian", "Keira", "Kusunoki Masashige", "Lancelot", "Lapu-Lapu", "Leonidas", "Liu Che", "Lohar", "Lu Bu", "Margaret", "Markswoman", "Mary", "Matilda of Flanders", "Matthias", "Mehmed", "Minamoto no Yoshitsune", "Moctezuma", "Montezuma", "Mulan", "Narses", "Nebuchadnezzar", "Osman", "Pacal", "Pakal", "Pelagius", "Pepin", "Pericles", "Philip", "Pyrrhus", "Qin Shi Huang", "Ragnar Lodbrok", "Ragnar Lodbrok Prime", "Ramesses", "Richard", "Saladin", "Sargon the Great", "Sarka", "Scipio Aemilianus", "Scipio Africanus", "Seondeok", "Shajar al-Durr", "Shapur", "Siyaj K'ak", "Stephen III", "Subutai", "Suleiman", "Sun Tzu", "Sun Tzu Prime", "Takeda Shingen", "Tariq ibn Ziyad", "Theodora", "Thutmose", "Tokugawa Ieyasu", "Tomoe Gozen", "Tomyris", "Torgny", "Trajan", "Vercingetorix", "Wak Chanil Ajaw", "William I", "William Wallace", "Wu Zetian", "Xiang Yu", "Yahya ibn Khalid", "Yi Seong-Gye", "Yi Sun-Sin", "Zeno", "Zenobia", "Zhuge Liang"]


def _cmd_page_open(g, img=None):
    """v365: the commander page (P): TALENTS / SKILLS buttons and 'Commander Power' at the bottom right."""
    try:
        img = g.screenshot() if img is None else img
        h, w = img.shape[:2]
        words = " ".join(b[4] for b in _ocr_boxes(img[int(0.70 * h):, int(0.35 * w):], "cmdpage.png", 1.5)).lower()
        # v531: a young account shows TALENTS only and the reader gave 'Pcnver' for Power - the page was open
        # but not recognised, so the commanders were never read ("today's rewards" kept its warning)
        return "talent" in words or "commander power" in words or \
            bool(re.search(r"comm\w{3,6}r\s+p\w{2,5}r", words))
    except Exception:
        return False


def _cmd_tiles(img):
    """Portrait tiles of the commander list on the left: [(rel_x, rel_y, (x1, y1, x2, y2))], top to bottom.
    Coloured blobs (rarity frames); joined blobs are split into tile-sized cells (a tile is ~0.14 of the height).
    A wrong point only costs a tap: the name read on the right decides."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    X1, X2, Y1, Y2 = int(0.03 * w), int(0.25 * w), int(0.14 * h), int(0.98 * h)
    hsv = cv2.cvtColor(img[Y1:Y2, X1:X2], cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 1] > 110) & (hsv[..., 2] > 120)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    side = 0.14 * h
    pts = []
    for k in range(1, n):
        x, y, bw, bh, a = st[k]
        if a < 0.3 * side * side:
            continue
        nx, ny = max(1, int(round(bw / side))), max(1, int(round(bh / side)))
        for i in range(nx):
            for j in range(ny):
                cx = X1 + x + (i + 0.5) * bw / nx
                cy = Y1 + y + (j + 0.5) * bh / ny
                if all(abs(cx - px) > 0.6 * side or abs(cy - py) > 0.6 * side for px, py in pts):
                    pts.append((cx, cy))
    clean = [(X1 + cen[k][0], Y1 + cen[k][1]) for k in range(1, n)
             if 0.6 * side < st[k][2] < 1.5 * side and 0.6 * side < st[k][3] < 1.5 * side and st[k][4] > 0.3 * side * side]
    if len(clean) >= 2:                                      # a regular 2-column grid: rebuild it from the clean tiles
        xs = sorted({round(c[0] / (0.5 * side)) for c in clean})
        cols = []
        for c in sorted(clean, key=lambda c: c[0]):
            if not cols or c[0] - cols[-1] > 0.6 * side:
                cols.append(c[0])
        ys = sorted(c[1] for c in clean)
        steps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 0.6 * side]
        if steps and len(cols) >= 2:
            dy = min(steps)
            pts, y = [], ys[0]
            while y < 0.96 * h:
                pts += [(cx, y) for cx in cols[:2]]
                y += dy
    hs = side / 2
    out = [(cx / w, cy / h, (int(max(0, cx - hs)), int(max(0, cy - hs)), int(min(w, cx + hs)), int(min(h, cy + hs))))
           for cx, cy in pts]
    return sorted(out, key=lambda t: (round(t[1] * 8), t[0]))


def _cmd_tiles_small(img):
    """v533 (3 Dec, a new account): the commander list as three columns of small hexagons - the owned ones on top,
    then the line 'Not Yet Recruited'. Points for every cell above that line: [(rel_x, rel_y, box)]."""
    h, w = img.shape[:2]
    lim = 0.60
    try:
        for x1, y1, x2, y2, t in _ocr_boxes(img[int(0.10 * h):int(0.95 * h), 0:int(0.23 * w)], "cmdsmall.png", 2.0):
            if re.search(r"not\s*yet|recruit", t, re.I):
                lim = 0.10 + (y1 + y2) / 2 / h
                break
    except Exception:
        pass
    out, y = [], 0.198
    while y < lim - 0.035 and len(out) < 30:
        for x in (0.041, 0.105, 0.169):
            bx = (int((x - 0.03) * w), int((y - 0.052) * h), int((x + 0.03) * w), int((y + 0.052) * h))
            out.append((x, y, bx))
        y += 0.115
    return out


CMD_DBG = []
CMD_FACES = {"data": None}
CMD_COLS = (0.040, 0.106, 0.171)


def _cmd_faces(save=False):
    """v550: the commander portraits this server has learned: {roster name: [20x20 colour thumbnails]}. A portrait is
    the same picture on every account, so a face learned once is known for every later customer."""
    import json, base64, numpy as np
    path = os.path.join(BASE, "commander_faces.json")
    if save:
        try:
            out = {n: [base64.b64encode(v.tobytes()).decode() for v in vs[-(40 if n == "?" else 3):]] for n, vs in (CMD_FACES["data"] or {}).items()}
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(out, f)
            os.replace(tmp, path)
        except Exception as e:
            log(f"    (commander faces not saved: {e!r})")
        return CMD_FACES["data"]
    if CMD_FACES["data"] is None:
        d = {}
        try:
            if os.path.isfile(path):
                for n, vs in json.load(open(path, encoding="utf-8")).items():
                    d[n] = [np.frombuffer(base64.b64decode(v), np.uint8).reshape(32, 32, 3) for v in vs]
        except Exception:
            d = {}
        CMD_FACES["data"] = d
    return CMD_FACES["data"]


def _face_sim(big, tpl):
    """How well a learned 32x32 portrait sits inside a 40x40 cell picture (it may be a few pixels off)."""
    import cv2
    return float(cv2.matchTemplate(big, tpl, cv2.TM_CCOEFF_NORMED).max())


def _face_match(big):
    """(name, score, runner-up score) of the learned portrait closest to this cell picture."""
    sc = sorted(((max(_face_sim(big, x) for x in vs), n) for n, vs in _cmd_faces().items() if vs), reverse=True)
    if not sc:
        return None, -1.0, -1.0
    if sc[0][1] == "?":                                      # an unnamed picture wins only when no named one is close
        named = [x for x in sc if x[1] != "?"]
        if named and named[0][0] >= 0.85 and named[0][0] >= sc[0][0] - 0.05:
            sc = named
        else:
            return "?", sc[0][0], (sc[1][0] if len(sc) > 1 else -1.0)
    rest = [x for x in sc[1:] if x[1] != "?"]
    return sc[0][1], sc[0][0], (rest[0][0] if rest else -1.0)


def _cmd_levels(img, cells):
    """Level numbers of the owned cells, read in one go: every small white number is cut out, drawn large and black
    after the letters 'Lv' on its own line of a sheet, and the sheet is read once. Fills cell['level']."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    own = [c for c in cells if not c["summon"]]
    if not own:
        return
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    LH, lines = 170, []
    for c in own:
        cx, cy = int(c["x"] * w), int(c["ry"] * h)
        x1, x2, y1, y2 = cx - int(0.016 * w), cx + int(0.016 * w), cy - int(0.017 * h), cy + int(0.017 * h)
        m0 = ((hsv[y1:y2, x1:x2, 1] < 60) & (hsv[y1:y2, x1:x2, 2] > 205)).astype(np.uint8)
        n_, lab_, st_, _c = cv2.connectedComponentsWithStats(m0)
        m = np.zeros_like(m0)
        for q in range(1, n_):                               # digits only: the frame's white lines and sparks go
            bx_, by_, bw_, bh_, ba_ = st_[q]
            if 0.011 * h <= bh_ <= 0.026 * h and 0.003 * w <= bw_ <= 0.012 * w and ba_ >= 0.35 * bw_ * bh_ \
                    and abs(by_ + bh_ / 2 - (y2 - y1) / 2) < 0.009 * h:
                m[lab_ == q] = 255
        big = cv2.resize(m, None, fx=9, fy=9, interpolation=cv2.INTER_CUBIC)
        big = cv2.GaussianBlur(big, (7, 7), 0)
        line = np.full((LH, 520), 255, np.uint8)
        cv2.putText(line, "Lv", (20, 115), cv2.FONT_HERSHEY_SIMPLEX, 2.6, 0, 6, cv2.LINE_AA)
        bh, bw = big.shape[:2]
        y0 = (LH - bh) // 2
        if y0 >= 0 and 170 + bw < 520:
            line[y0:y0 + bh, 170:170 + bw] = 255 - big
        lines.append(line)
    sheet = cv2.cvtColor(np.vstack(lines), cv2.COLOR_GRAY2BGR)
    try:
        boxes = _ocr_boxes_uncached(sheet, "cmdlv_sheet.png", 1.0)
    except Exception:
        return
    tr = str.maketrans("OoQDlI|SsBZzGb", "00001115582266")
    for x1, y1, x2, y2, t in boxes:
        k = int(((y1 + y2) / 2) // LH)
        if not (0 <= k < len(own)):
            continue
        d = re.sub(r"^\s*[Ll1I|]\s*[vVyY]\s*", "", t.strip())
        d = re.sub(r"[^0-9]", "", d.translate(tr))
        if d and 1 <= int(d[:2]) <= 60 and not own[k]["level"]:
            own[k]["level"] = int(d[:2])


def _cmd_cells(img):
    """v552: the visible cells of the 3-column commander list, found by colour (the reader does not see the small
    level numbers or 'Summon'): the row pitch is fixed, the offset is where the white numbers / yellow 'Summon'
    labels line up best. -> [{x, y, ry, box, face, big, level, summon}] (x, y = where to tap; level 0 = not read)."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    yel = ((hsv[..., 0] >= 14) & (hsv[..., 0] <= 32) & (hsv[..., 1] > 120) & (hsv[..., 2] > 200)).astype(np.float32)
    wht = ((hsv[..., 1] < 50) & (hsv[..., 2] > 215)).astype(np.float32)
    pitch, k = 0.1329 * h, np.ones(max(3, int(0.017 * h))) / max(3, int(0.017 * h))
    P = []
    for cx in CMD_COLS:
        xc = int(cx * w)
        P.append((np.convolve(yel[:, xc - int(0.02 * w):xc + int(0.02 * w)].mean(axis=1), k, "same"),
                  np.convolve(wht[:, xc - int(0.011 * w):xc + int(0.011 * w)].mean(axis=1), k, "same")))
    best = (0.0, None)
    for p in range(int(0.20 * h), int(0.20 * h + pitch)):
        sc, y = 0.0, float(p)
        while y < 0.955 * h:
            sc += sum(max(float(a[int(y)]), 2.5 * float(b[int(y)])) for a, b in P)
            y += pitch
        if sc > best[0]:
            best = (sc, p)
    if best[1] is None or best[0] < 1.0:
        return []
    out, y = [], float(best[1])
    while y < 0.955 * h:
        ry = y / h
        for ci, cx in enumerate(CMD_COLS):
            a, b = float(P[ci][0][int(y)]), float(P[ci][1][int(y)])
            sm = a > 0.45
            if not sm and b < 0.09:                          # neither a number nor a label: no tile here
                continue
            fx1, fx2 = int((cx - 0.021) * w), int((cx + 0.021) * w)
            fy1, fy2 = int((ry - 0.088) * h), int((ry - 0.018) * h)
            if fy1 - (fy2 - fy1) // 8 < int(0.128 * h) or ry > 0.915:   # v554: a row half under the list's header or
                continue                                             # its lower edge gives a cut portrait - next screen
            face = img[fy1:fy2, fx1:fx2]
            mx, my = max(1, (fx2 - fx1) // 8), max(1, (fy2 - fy1) // 8)      # the same picture with a margin: 40x40
            big = img[max(0, fy1 - my):fy2 + my, max(0, fx1 - mx):fx2 + mx]
            if face.size == 0 or big.size == 0:
                continue
            out.append({"x": cx, "y": ry - 0.05, "ry": ry, "level": 0, "summon": sm,
                        "face": cv2.resize(face, (32, 32), interpolation=cv2.INTER_AREA),
                        "big": cv2.resize(big, (40, 40), interpolation=cv2.INTER_AREA),
                        "box": (int((cx - 0.03) * w), int((ry - 0.10) * h), int((cx + 0.03) * w), int((ry + 0.015) * h))})
        y += pitch
    try:
        _cmd_levels(img, out)
    except Exception as e:
        log(f"    (commander levels sheet failed: {e!r})")
    return out


def _cmd_fast(g, sleep):
    """v550 (owner, 4 Dec): every commander, fast. Each screen of the list is read once; a portrait the server already
    knows is named by its picture and its level by the number under it - no tap. Only a new portrait (or an unread
    level) is tapped once, and its picture is learned. The list is pulled up until it stops moving.
    -> ({name: avatar}, {name: level}) or None when the list could not be read this way."""
    import cv2, base64, numpy as np
    import control as _cc, time as _tm
    faces = _cmd_faces()
    found, levels, taps, known, prev, learned = {}, {}, 0, 0, None, False
    # v553: what the last read of THIS character found: {name: {"level", "owned", "at"}}. A known portrait whose
    # small number was not read keeps the level of the last 24 hours, and a portrait that was not recruited then is
    # not tapped again for 24 hours (the 0/10 ones at the end of the list were tapped on every read).
    seen_path = os.path.join(BASE, "commanders_seen.json")
    ck = str((_cc.CITY.get("profile") or {}).get("name") or "?")
    seen_all = load_json(seen_path, {}) if os.path.isfile(seen_path) else {}
    seen = seen_all.get(ck) if isinstance(seen_all.get(ck), dict) else {}
    now, skipped, why = _tm.time(), 0, []
    gain, moved, t_start, barren = [1.0], [], _tm.time(), 0
    for page in range(16):
        img = g.screenshot()
        h, w = img.shape[:2]
        strip = cv2.resize(img[int(0.16 * h):int(0.95 * h), :int(0.215 * w)], (60, 120)).astype(np.int16)
        if prev is not None and float(np.abs(strip - prev).mean()) < 2.0:
            break                                            # the list did not move: its end
        prev = strip
        cells = _cmd_cells(img)
        if page == 0:
            log(f"    commander list: {len(cells)} cell(s) on the first screen, {len([c for c in cells if c['summon']])} not recruited, "
                f"{len([c for c in cells if c['level']])} level(s) read from the sheet")
            if len(cells) < 3:
                return None
        n_before = len(found)
        own_here = 0
        for c in cells:
            if c["summon"]:
                continue
            name, sc, sc2 = _face_match(c["big"]) if faces else (None, 0, 0)
            ok = bool(name) and ((sc >= 0.90 and sc - sc2 >= 0.03) or (sc >= 0.80 and sc - sc2 >= 0.05))   # v555
            lvl, sheet_lvl = c["level"], 0
            if ok and (name in found or name == "?"):
                continue
            old = seen.get(name) if ok else None
            fresh = bool(old) and now - float(old.get("at") or 0) < (7 * 86400 if old.get("owned") else 86400)
            from_cache = False
            if ok and fresh and not old.get("owned") and not lvl:
                skipped += 1
                continue
            # v556: the small number is a hint, the level read on the commander's own page is the truth (the sheet gave
            # "46" for a level 60). Same as the confirmed level -> kept. Different -> one tap to check; a misreading the
            # tap disproved is remembered and not checked again.
            if ok and fresh and old.get("owned") and int(old.get("level") or 0):
                if not lvl or lvl == int(old["level"]) or lvl in (old.get("bad") if isinstance(old.get("bad"), list) else [old.get("bad")]):
                    lvl = int(old["level"])
                    from_cache = True
                else:
                    sheet_lvl, lvl = lvl, 0                   # goes to the tap below
            elif ok and lvl:
                sheet_lvl, lvl = lvl, 0                       # never confirmed yet: tap once
            if not ok or not lvl:                            # a new face, or its level was not read: one tap
                g.click_rel(c["x"], c["y"]); sleep(1.0)
                taps += 1
                n2, l2 = _cmd_read_right(g, g.screenshot())
                if n2 and not l2 and (c["level"] or (old and old.get("owned"))):   # the page was still sliding in
                    sleep(0.7)
                    n2b, l2 = _cmd_read_right(g, g.screenshot())
                    n2 = n2b or n2
                why.append(f"p{page} {c['x']:.2f},{c['ry']:.2f} {'face ' + str(name) + ' %.2f/%.2f' % (sc, sc2) if not ok else 'level of ' + str(name)} -> {n2} {l2}")
                if n2:
                    if not ok or n2 != name:
                        faces.setdefault(n2, [])
                        if all(_face_sim(c["big"], v) < 0.95 for v in faces[n2]):
                            faces[n2].append(c["face"]); learned = True
                    name = n2
                elif not ok:                                 # no name on the right: remembered, not tapped again
                    faces.setdefault("?", [])
                    if len(faces["?"]) < 40:
                        faces["?"].append(c["face"]); learned = True
                    continue
                lvl = l2 or lvl or (sheet_lvl if not l2 and c["level"] else 0)
                bad = list((seen.get(name) or {}).get("bad") or []) if isinstance((seen.get(name) or {}).get("bad"), list) else []
                seen[name] = {"level": int(lvl or 0), "owned": bool(lvl), "at": now}
                if l2 and c["level"] and c["level"] != l2 and c["level"] not in bad:
                    bad.append(c["level"])
                if bad:
                    seen[name]["bad"] = bad[-6:]
            else:
                known += 1
            if not name or name in found or not lvl:
                continue
            x1, y1, x2, y2 = c["box"]
            crop, av = img[max(0, y1):y2, max(0, x1):x2], ""
            if crop.size:
                okj, buf = cv2.imencode(".jpg", cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 72])
                if okj:
                    av = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
            found[name], levels[name] = av, int(lvl)
            own_here += 1
        # v554: pulled up slowly and held at the end - a quick drag flings the list and rows are jumped over.
        # v557: the list moves less than the mouse does (12 screens for 27 rows). The move is measured on the picture
        # and a second pull adds what is missing, so every screen brings four new rows.
        def _pull(frac):
            frac = max(0.08, min(0.72, frac))
            sx_, sy_ = g.to_screen(0.106, 0.89)
            ex_, ey_ = g.to_screen(0.106, 0.89 - frac)
            pyautogui.moveTo(sx_, sy_); pyautogui.mouseDown()
            pyautogui.moveTo(ex_, ey_, duration=0.7); sleep(0.3)
            pyautogui.mouseUp(); sleep(0.55)

        def _moved(a, b):
            """Rows of the picture the list went up between two screenshots (0 when it cannot be told)."""
            try:
                ga = cv2.cvtColor(a[int(0.74 * h):int(0.90 * h), int(0.01 * w):int(0.205 * w)], cv2.COLOR_BGR2GRAY)
                gb = cv2.cvtColor(b[int(0.15 * h):int(0.92 * h), int(0.01 * w):int(0.205 * w)], cv2.COLOR_BGR2GRAY)
                r = cv2.matchTemplate(gb, ga, cv2.TM_CCOEFF_NORMED)
                _, mv, _, loc = cv2.minMaxLoc(r)
                return (0.74 * h - (0.15 * h + loc[1])) / h if mv > 0.55 else 0.0
            except Exception:
                return 0.0
        # v561: the recruited commanders come first; two screens in a row with none of them = the rest of the list
        # is the not-recruited ones (a third of the screens, and most of the taps, were spent there)
        if page >= 2 and not any((not c["summon"]) and c["level"] for c in cells) and own_here == 0:
            barren += 1
            if barren >= 5:                                  # v563: two was too early - recruited low-level commanders
                break                                        # come again after two screens of not-recruited ones (63 -> 55)
        else:
            barren = 0
        want = 3.5 * 0.1329                                  # v562: 3.5 rows - the list moved up to 4.4 rows and
        _pull(want)                                          # commanders between two screens were missed (63 -> 57)
        mid = g.screenshot()
        got = _moved(img, mid)
        if 0.05 < got < want - 0.15:                         # clearly short: the rest
            _pull(want - got)
        moved.append(round(got, 2))
    if why:
        log("    commanders (fast) taps: " + " ; ".join(why)[:1800])
    if learned:
        _cmd_faces(save=True)
    try:
        seen_all[ck] = seen
        save_json(seen_path, seen_all)
    except Exception:
        pass
    log(f"    commanders (fast): {len(found)} read in {int(_tm.time() - t_start)} s - {known} by their picture, {taps} tap(s), "
        f"{skipped} not recruited left alone; {len(faces)} portrait(s) known; list moved per screen: {moved}")
    return found, levels


def _cmd_read_right(g, img):
    """Name (roster name) and level from the right side of the commander page, or (None, 0)."""
    import re as _re, roster
    h, w = img.shape[:2]
    # v690: the real page (cmd_page.jpg, 946x710): 'Level 30/30' stands at y 0.42 - just below the old box (0.06-0.42),
    # so every commander had a name but no level and was dropped (7 Dec, 0 commanders in every read)
    boxes = _ocr_boxes(img[int(0.06 * h):int(0.50 * h), int(0.62 * w):int(0.98 * w)], "cmdright.png", 1.5)
    name, lvl = None, 0
    for b in sorted(boxes, key=lambda b: -(b[3] - b[1])):          # biggest text first (the name)
        c = roster.info(b[4])
        if c and not name:
            name = c["name"]
    txt = " ".join(b[4] for b in boxes)
    if not name:                                             # v533: the name line alone, three times larger
        try:
            for ln in _ocr_lines(img[int(0.243 * h):int(0.300 * h), int(0.765 * w):int(0.995 * w)], "cmdname.png", scale=3):
                c = roster.info(ln) or roster.info(_re.sub(r"[^A-Za-z' .-]", "", ln).strip())
                if c:
                    name = c["name"]; break
        except Exception:
            pass
    if not name:                                             # ... or any 1-4 words of what was read that are a commander
        ws = _re.findall(r"[A-Za-z'][A-Za-z'.-]*", txt)
        for n in (4, 3, 2, 1):
            for i in range(0, max(0, len(ws) - n + 1)):
                c = roster.info(" ".join(ws[i:i + n]))
                if c and (n > 1 or len(ws[i]) >= 5):
                    name = c["name"]; break
            if name:
                break
    m = _re.search(r"level\s*(\d{1,2})\s*/\s*\d{1,2}", txt, _re.I)
    if m:
        lvl = int(m.group(1))
    if name and not lvl:
        # v686 (Crownss, 7 Dec): the name was read but 'Level x/y' is not in the top-right box on this account's
        # page (7 rounds of 0 commanders) - the whole right half is read once for 'Level 40', 'Lv. 40' or '40/60'
        try:
            t2 = " ".join(b[4] for b in _ocr_boxes(img[int(0.06 * h):int(0.95 * h), int(0.45 * w):int(0.99 * w)],
                                                     "cmdright2.png", 1.3))
            m2 = (_re.search(r"level\s*[:.]?\s*(\d{1,2})\b", t2, _re.I) or _re.search(r"\blv\.?\s*(\d{1,2})\b", t2, _re.I)
                  or _re.search(r"\b(\d{1,2})\s*/\s*(?:60|50|40|30)\b", t2))
            if m2 and 1 <= int(m2.group(1)) <= 60 and "summon" not in t2.lower():   # 'Summon 3/10' = not recruited
                lvl = int(m2.group(1))
            else:
                txt = txt + " || " + t2[:80]
        except Exception:
            pass
    if not name or not lvl:
        CMD_DBG.append(txt[:90])
    return name, lvl


def read_commanders_page(g, sleep):
    """v365: P opens the commander page; every portrait on the left is tapped and the name + level are read on the
    right. Commanders not owned yet (Summon x/10) have no level and are skipped. None = the page did not open."""
    import cv2, base64, control, time as _t
    from common import hotkey_open
    if not hotkey_open(g, "p", lambda: _cmd_page_open(g), 3, "the commander page"):
        hit = find_icon(g, "btn_commanders", 0.4, 2.0, 14, 0.75)
        if not hit:
            return None
        g.click_rel(hit[0], hit[1]); sleep(3)
        if not _cmd_page_open(g):
            recover_screen(g)
            return None
    found, levels, quiet = {}, {}, 0
    fast = None
    try:
        fast = _cmd_fast(g, sleep)                           # v550: all commanders, by picture
    except Exception as e:
        log(f"    (fast commander read failed: {e!r} - reading the old way)")
    if fast and fast[0]:
        found, levels = fast
    for page in range(40 if not found else 0):
        img = g.screenshot()
        tiles = _cmd_tiles(img)
        if page == 0 and len(tiles) < 2:                     # v533: the small 3-column list of a young account
            small = _cmd_tiles_small(img)
            if len(small) > len(tiles):
                tiles = small
        if page == 0:
            try:                                             # v532: what the page looked like (a young account reads nothing)
                cv2.imwrite(os.path.join(__import__("common").BASE, "claude_out", "cmd_full.png"), img)
                send_debug_frame("cmd_page", img)            # v683: the reader read no level on Crownss - its picture
                log(f"    commander page: {len(tiles)} portrait tile(s) seen")
            except Exception:
                pass
        new = 0
        for (tx, ty, (x1, y1, x2, y2)) in tiles:
            g.click_rel(tx, ty); sleep(1.2)
            im2 = g.screenshot()
            name, lvl = _cmd_read_right(g, im2)
            if not name or name in found or lvl <= 0:
                continue
            crop = img[y1:y2, x1:x2]
            av = ""
            if crop.size:
                ok, buf = cv2.imencode(".jpg", cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA),
                                       [cv2.IMWRITE_JPEG_QUALITY, 72])
                if ok:
                    av = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
            found[name], levels[name] = av, lvl
            new += 1
        quiet = quiet + 1 if new == 0 else 0
        if quiet >= 2 or not tiles:
            break
        lx = sum(t[0] for t in tiles) / len(tiles)
        _drag(g, lx, 0.85, lx, 0.40); sleep(1.5)                # next rows of the list
    recover_screen(g)
    if not found:
        log(f"  read_commanders: the commander page opened but no name was read (right side read: {CMD_DBG[-3:]})")
        del CMD_DBG[:]
        return {}
    control.CITY["commanders"] = [{"name": n, "img": a, "level": levels.get(n, 0)} for n, a in found.items()]
    control.CITY["commanders_at"] = _t.strftime("%Y-%m-%d %H:%M")
    log(f"  read_commanders (P page): {len(found)} commander(s): " +
        ", ".join(f"{n} {levels[n]}" for n in list(found)[:40]))
    return found


def read_commanders(g, sleep):
    """v365: first the commander page (P key / Commander button); the old way below only when it does not open.
    Open New Troop on a barbarian (nothing is sent), open the commander list and read every commander the
    player owns: name (OCR, matched to the known list) + a small portrait. Sent to the dashboard picker."""
    import cv2, base64, control
    from common import BASE
    try:
        got = read_commanders_page(g, sleep)
    except Exception as e:
        log(f"  ! read_commanders: commander page failed: {e!r}")
        recover_screen(g)
        got = None
    if got:
        _persist_save()
        try:                                                 # keep every character's commanders apart (as below)
            from common import load_json, save_json
            who = (control.CITY.get("rotation") or {}).get("char") or control.CITY.get("profile_char") or _char_key()
            import re as _re
            key = _re.sub(r"[^0-9A-Za-z_-]+", "_", str(who)).strip("_")[:30] or "char"
            pf = os.path.join(BASE, "commanders_by_char.json")
            store = load_json(pf, {})
            store[key] = {"list": control.CITY["commanders"], "at": control.CITY["commanders_at"], "ts": time.time()}   # v708: kept 30 days
            save_json(pf, store)
        except Exception as e:
            log(f"  ! read_commanders: could not keep per character: {e!r}")
        return True
    if got == {}:
        # v683: the page opened but its reader saw nothing. The old way below (map, barbarian search, New Troop) then
        # read 0 commanders too, every time (7 Dec: 7 rounds) - only useless clicks. Wait longer instead.
        log("  read_commanders: the page opened but nothing was read - the barbarian way is skipped, retry later")
        return "retry"
    if _in_city(g) or not _on_map(g):
        press_key("space"); sleep(6)
    pos, _ = _barb_search(g, sleep, 1, 10)
    if not pos:
        log("  read_commanders: no barbarian to open the troop window - retry in 30 min"); recover_screen(g); return "retry"
    g.click_rel(*pos); sleep(3)
    nt = g.find_image("btn_new_troop", 0.78)
    if not nt:
        log("  read_commanders: no New Troop (all march slots busy) - retry in 30 min"); _barb_close(g, sleep); return "retry"
    g.click_rel(*nt[0]); sleep(3)
    g.click_rel(0.33, 0.37); sleep(2.5)                      # commander list
    import roster
    known = {_norm_name(n): roster.canonical(n) for n in COMMANDER_NAMES}
    known.update(roster.known())                             # v340: full roster + every alias -> canonical name
    found, levels, last = {}, {}, None
    for page in range(8):
        img = g.screenshot()
        h, w = img.shape[:2]
        cv2.imwrite(os.path.join(BASE, "claude_out", "cmdlist%d.png" % page), img)
        boxes = _ocr_boxes(img, "cmdlist_ocr.png")
        for x1, y1, x2, y2, txt in boxes:
            t = _norm_name(txt)
            if len(t) < 4:
                continue
            name = known.get(t) or next((v for k, v in known.items() if len(k) >= 5 and (k in t or t in k)), None)
            if not name or name in found:
                continue
            cx = (x1 + x2) / 2
            side = int(max(56, min(0.13 * w, (x2 - x1) * 1.5)))
            px0, py1 = int(cx - side / 2), int(y1) - 2
            crop = img[max(0, py1 - side):max(1, py1), max(0, px0):px0 + side]
            av = ""
            if crop.size:
                crop = cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 72])
                if ok:
                    av = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
            lvl = 0
            import re as _re
            cxn = (x1 + x2) / 2
            for bx1, by1, bx2, by2, bt in boxes:                 # level: "Lv. 60" / a number on the same card
                bcx, bcy = (bx1 + bx2) / 2, (by1 + by2) / 2
                if abs(bcx - cxn) > 0.08 * w or not (y1 - 0.20 * h <= bcy <= y2 + 0.06 * h) or (bx1, by1) == (x1, y1):
                    continue
                m = _re.search(r"(?:lv|lvl|level)\.?\s*(\d{1,2})", bt.lower()) or _re.fullmatch(r"\s*(\d{1,2})\s*", bt)
                if m and 1 <= int(m.group(1)) <= 60:
                    lvl = max(lvl, int(m.group(1)))
            found[name] = av
            levels[name] = lvl
        sig = tuple(sorted(found))
        if sig == last:
            break
        last = sig
        _drag(g, 0.50, 0.72, 0.50, 0.36); sleep(1.5)
    control.CITY["commanders"] = [{"name": n, "img": a, "level": levels.get(n, 0)} for n, a in found.items()]
    control.CITY["commanders_at"] = __import__("time").strftime("%Y-%m-%d %H:%M")
    _persist_save()
    try:                                                     # v141: keep every character's commanders apart
        from common import BASE, load_json, save_json
        who = (control.CITY.get("rotation") or {}).get("char") or control.CITY.get("profile_char") or _char_key()
        if who and found:
            import re as _re
            key = _re.sub(r"[^0-9A-Za-z_-]+", "_", str(who)).strip("_")[:30] or "char"
            pf = os.path.join(BASE, "commanders_by_char.json")
            store = load_json(pf, {})
            store[key] = {"list": control.CITY["commanders"], "at": control.CITY["commanders_at"], "ts": time.time()}   # v708: kept 30 days
            save_json(pf, store)
    except Exception as e:
        log(f"  ! read_commanders: could not keep per character: {e!r}")
    if not found:
        log("  read_commanders: nothing read - retry in 30 min (pictures: claude_out/cmdlist*.png)")
    log(f"  read_commanders: {len(found)} commander(s) read: " + ", ".join(list(found)[:12]))
    recover_screen(g); sleep(1); recover_screen(g); sleep(1)
    _barb_close(g, sleep)
    return True if found else "retry"


COMMANDERS_KEEP_DAYS = 30                                    # v708 (owner, 8 Dec): commanders read once, kept 30 days


def commanders_age_days(who=None):
    """Days since this character's commanders were read (None = never read / not kept)."""
    import control, datetime as _dt, re as _re
    from common import load_json
    who = who or (control.CITY.get("rotation") or {}).get("char") or control.CITY.get("profile_char") or _char_key()
    key = _re.sub(r"[^0-9A-Za-z_-]+", "_", str(who)).strip("_")[:30] or "char"
    cs = (load_json(os.path.join(BASE, "commanders_by_char.json"), {}) or {}).get(key) or {}
    if not cs.get("list"):
        return None
    ts = cs.get("ts")
    if not ts:
        try:
            ts = _dt.datetime.strptime(str(cs.get("at", ""))[:16], "%Y-%m-%d %H:%M").timestamp()
        except Exception:
            return 0.0                                   # an old entry without a readable date counts as fresh
    return (time.time() - float(ts)) / 86400


def commanders_due(who=None):
    """v709 (owner, 8 Dec): commanders are kept for the subscription. Read automatically only when this character
    has none kept, or the subscription was renewed after the last read (a new period started); without a
    subscription date, after 30 days. The dashboard button reads at any time and changes nothing of this."""
    age = commanders_age_days(who)
    if age is None:
        return True, "none kept for this character"
    read_at = time.time() - age * 86400
    try:
        import server_config
        sub = server_config.subscription()
    except Exception:
        sub = None
    if sub:
        if read_at < sub["start"] <= time.time():
            return True, "the subscription was renewed after the last read"
        return False, f"kept for the subscription (read {age:.0f} day(s) ago)"
    if age >= COMMANDERS_KEEP_DAYS:
        return True, f"{age:.0f} days old"
    return False, f"kept from {age:.0f} day(s) ago"


def read_commanders_auto(g, sleep):
    """v708/v709: commanders read once and kept for the subscription (commanders_due); button reads any time."""
    due, why = commanders_due()
    if not due:
        log(f"  - read_commanders: {why} - read again only on request from the dashboard")
        return True
    log(f"  read_commanders: {why} - reading them")
    return read_commanders(g, sleep)


def _old_read_commanders_auto(g, sleep):
    age = commanders_age_days()
    if age is not None and age < COMMANDERS_KEEP_DAYS:
        return True
    log("  read_commanders: " + ("none kept for this character" if age is None else f"{age:.0f} days old") + " - reading them")
    return read_commanders(g, sleep)


SMART["read_commanders"] = read_commanders_auto
SMART["attack_barbarians_test"] = lambda g, sleep: attack_barbarians(g, sleep, 8, 12, True, True)
SMART["attack_barbarians_once"] = lambda g, sleep: attack_barbarians(g, sleep, 8, 12, True, 1, True, False, chain=False)
SMART["attack_barbarians_chain3"] = lambda g, sleep: attack_barbarians(g, sleep, 8, 12, True, 1, True, False, chain=True, max_attacks=3)


# ---------------- VIP shop: buy everything priced in resources (v67) ----------------
def _price_buttons(img):
    """Orange price buttons in the shop list: [(x, y, w, h, is_gem)] in pixels."""
    import cv2
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (10, 180, 200), (25, 255, 255))
    m[:int(0.33 * h)] = 0; m[int(0.72 * h):] = 0; m[:, :int(0.25 * w)] = 0; m[:, int(0.6 * w):] = 0
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, bw, bh, ar = st[i]
        if ar < 600 or bw < 0.05 * w or bh < 0.022 * h:
            continue
        icon = img[y:y + bh, x:x + int(bw * 0.4)].astype(int)
        b, g_, r = icon[:, :, 0], icon[:, :, 1], icon[:, :, 2]
        red = int(((r > 150) & (g_ < 90) & (b < 90)).sum())
        out.append((x, y, bw, bh, red > 8))
    return sorted(out, key=lambda t: (t[1], t[0]))


def vip_shop(g, sleep, max_buys=60):
    """City > VIP Shop bubble above the Shop building. Buys every pack priced in RESOURCES (never gems):
    one click buys 1, then the quick 'x N' button buys the rest of the stock. Saves the refresh timer."""
    import cv2, control
    from common import close_gem_dialogs, BASE
    _city_reset(g, sleep)
    g.click_rel(0.518, 0.045); sleep(3)                      # VIP Shop bubble (only shown sometimes)

    def _shop_probe(cx, cy):
        g.click_rel(cx, cy); sleep(2)                        # Shop building
        hx = g.find_image("btn_vipshop_hex", 0.8)
        if hx:
            g.click_rel(*hx[0]); sleep(3)
            return bool(g.find_image("vip_shop_title", 0.8))
        return False

    if not g.find_image("vip_shop_title", 0.8):
        recover_screen(g)
        _city_reset(g, sleep)
        try:                                                 # v308: the winged-shield badge above the Shop building
            hit = find_icon(g, "vip_shop_badge", min_scale=0.3, max_scale=1.6, steps=14, threshold=0.70)
            if hit:
                log("    vip_shop: found the VIP badge above the Shop building")
                g.click_rel(hit[0], hit[1]); sleep(3)
                if not g.find_image("vip_shop_title", 0.8):
                    if not _shop_probe(hit[0], min(0.95, hit[1] + 0.10)):   # the building under the badge
                        recover_screen(g); _city_reset(g, sleep)
        except Exception as e:
            log(f"    (vip badge search failed: {e!r})")
    if not g.find_image("vip_shop_title", 0.8):              # v329: the Shop building / its VIP bubble by picture
        recover_screen(g); _city_reset(g, sleep)
        building_by_picture(g, sleep, "vip_shop", verify=lambda x, y: _shop_probe(x, y))
    if not g.find_image("vip_shop_title", 0.8):
        mem = _bpos("vip_shop")
        ok = False
        if mem:                                              # v137: this character's remembered spot
            ok = _shop_probe(*mem)
            if not ok:
                recover_screen(g); _city_reset(g, sleep)
        if not ok:
            _drag(g, 0.5, 0.30, 0.5, 0.60); sleep(2)         # bring the Shop building into view (main city layout)
            cv2.imwrite(os.path.join(BASE, "claude_out", "vs_drag.png"), g.screenshot())
            for (cx, cy) in ((0.518, 0.40), (0.518, 0.36), (0.518, 0.44), (0.48, 0.40), (0.56, 0.40), (0.518, 0.32)):
                g.click_rel(cx, cy); sleep(2)                # Shop building (camera position varies a little)
                hx = g.find_image("btn_vipshop_hex", 0.8)
                if hx:
                    g.click_rel(*hx[0]); sleep(3)
                    break
            cv2.imwrite(os.path.join(BASE, "claude_out", "vs_click.png"), g.screenshot())
        if not g.find_image("vip_shop_title", 0.8):
            recover_screen(g)
            _city_reset(g, sleep)
            _scan_building(g, sleep, "vip_shop", _shop_probe)    # other city layout: search once, remember it
    if not g.find_image("vip_shop_title", 0.8):
        log("  - vip_shop: the VIP Shop did not open - will try again next round")
        recover_screen(g)
        return "retry"
    img = g.screenshot()
    h, w = img.shape[:2]
    t = " ".join(_ocr_lines(img[int(0.326 * h):int(0.356 * h), int(0.26 * w):int(0.47 * w)], "vipshop_timer.png", scale=3))
    if t:
        import re as _re
        control.CITY["vip_shop_refresh"] = _re.sub(r"(?i)^.*?in\s*:?", "", t).strip() or t
        control.CITY["vip_shop_read"] = time.strftime("%Y-%m-%d %H:%M")
        log(f"  vip_shop: refreshes in {control.CITY['vip_shop_refresh']}")
    bought, seen_pages, tried = 0, 0, set()
    while bought < int(max_buys) and seen_pages < 6:
        img = g.screenshot()
        did = False
        for (x, y, bw, bh, gem) in _price_buttons(img):
            key = (seen_pages, x // 12, y // 12)
            if gem or key in tried:
                continue
            tried.add(key)
            cx, cy = (x + bw / 2) / w, (y + bh / 2) / h
            g.click_rel(cx, cy); sleep(1.5)                  # buys one
            if close_gem_dialogs(g):
                log("  ! vip_shop: a gem window appeared - answered NO and stopped")
                recover_screen(g)
                return True
            img2 = g.screenshot()
            quick = [b for b in _price_buttons(img2) if abs(b[1] - y) < 8 and b[0] + b[2] < x and not b[4]]
            if quick:                                        # 'x N' = the rest of the stock
                qx, qy, qw, qh, _ = max(quick, key=lambda b: b[0])
                g.click_rel((qx + qw / 2) / w, (qy + qh / 2) / h); sleep(1.5)
                close_gem_dialogs(g)
            bought += 1; did = True
            break                                            # re-read the list after each purchase
        if not did:
            sx, sy = g.to_screen(0.42, 0.66); ex, ey = g.to_screen(0.42, 0.40)
            pyautogui.moveTo(sx, sy); pyautogui.mouseDown()
            pyautogui.moveTo(ex, ey, duration=0.6); pyautogui.mouseUp()
            sleep(1.5); seen_pages += 1
    cv2.imwrite(os.path.join(BASE, "claude_out", "vip_shop_last.png"), g.screenshot())
    log(f"  vip_shop: {bought} resource pack(s) bought, gem packs skipped")
    recover_screen(g)
    return True


SMART["vip_shop"] = vip_shop


# ---------------- TASK-11: Mysterious Merchant (resources only, never gems) ----------------
MERCHANT_STATE = {"warned": 0.0}


def merchant(g, sleep, max_buys=8, free_refresh=False):
    """City: when the Mysterious Merchant is visible (template merchant*.png, recorded once with record.py) open it
    and buy every item priced in food / wood / stone / gold. Gem-priced items are skipped; a gem window is answered
    NO and stops the visit. free_refresh: press Refresh only when the free-refresh button (merchant_free_refresh.png)
    is seen - a paid refresh is never pressed."""
    import glob, cv2, time as _t
    from common import TEMPL_DIR, BUILTIN_DIR, close_gem_dialogs
    icons = sorted({os.path.splitext(os.path.basename(f))[0] for d in (TEMPL_DIR, BUILTIN_DIR)
                    for f in glob.glob(os.path.join(d, "merchant_icon*.png"))})
    if not icons and not _building_pics("merchant"):         # v312: the shipped building picture is enough
        if _t.time() - MERCHANT_STATE["warned"] > 24 * 3600:
            MERCHANT_STATE["warned"] = _t.time()
            log("  - merchant: no picture of the merchant yet (record 'merchant_icon' once with record.py)")
        import control as _c
        _c.CITY["merchant_state"] = "no_picture"           # v299: the dashboard shows why the merchant never runs
        return True
    _city_reset(g, sleep)
    pos = None
    for n in icons:
        p = g.find_image(n, 0.8)
        if p:
            pos = p[0]
            break
    if not pos:                                              # v312: the merchant's building by picture
        pp = find_building_pics(g, "merchant", bubble=True) or find_building_pics(g, "merchant")
        if pp:
            pos = (pp[0][0], pp[0][1])
            log(f"  merchant: seen by picture at {pos[0]:.3f},{pos[1]:.3f} (match {pp[0][2]:.2f})")
    if not pos:
        log("  - merchant: the Mysterious Merchant is not in the city now")
        import control as _c
        _c.CITY["merchant_state"] = "not_here"
        return True
    g.click_rel(*pos); sleep(3)
    refreshed, bought = 0, 0
    for _round in range(2):
        img = g.screenshot(); h, w = img.shape[:2]
        tried = set()
        for _ in range(int(max_buys)):
            img = g.screenshot()
            btn = next(((x, y, bw, bh) for (x, y, bw, bh, gem) in _price_buttons(img)
                        if not gem and (x // 12, y // 12) not in tried), None)
            if not btn:
                break
            x, y, bw, bh = btn
            tried.add((x // 12, y // 12))
            g.click_rel((x + bw / 2) / w, (y + bh / 2) / h); sleep(1.8)
            if close_gem_dialogs(g):
                log("  ! merchant: a gem window appeared - answered NO and stopped")
                recover_screen(g)
                return True
            for cname in ("btn_confirm_blue", "btn_confirm_word"):      # "buy with resources?" confirmation
                c = g.find_image(cname, 0.82)
                if c:
                    g.click_rel(*c[0]); sleep(1.5)
                    break
            if close_gem_dialogs(g):
                recover_screen(g)
                return True
            bought += 1
        if not free_refresh or refreshed:
            break
        fr = g.find_image("merchant_free_refresh", 0.85)
        if not fr:
            break
        g.click_rel(*fr[0]); sleep(2.5)
        if close_gem_dialogs(g):
            break
        refreshed += 1
    if bought:
        stat("merchant", bought)
    cv2.imwrite(os.path.join(BASE, "claude_out", "merchant_last.png"), g.screenshot())
    log(f"  merchant: {bought} item(s) bought with resources" + (" (after a free refresh)" if refreshed else "") + ", gem items skipped")
    import control as _c
    _c.CITY["merchant_state"] = f"bought {bought}"
    recover_screen(g)
    return True


SMART["merchant"] = merchant


def _drag(g, x1, y1, x2, y2, dur=0.6):
    sx, sy = g.to_screen(x1, y1); ex, ey = g.to_screen(x2, y2)
    pyautogui.moveTo(sx, sy); pyautogui.mouseDown()
    pyautogui.moveTo(ex, ey, duration=dur); pyautogui.mouseUp()


def shop_probe(g, sleep):
    import cv2
    from common import BASE
    if not _in_city(g):
        press_key("space"); sleep(6)
    _drag(g, 0.5, 0.30, 0.5, 0.60); sleep(2)
    cv2.imwrite(os.path.join(BASE, "claude_out", "sp1.png"), g.screenshot())
    g.click_rel(0.518, 0.40); sleep(2)
    cv2.imwrite(os.path.join(BASE, "claude_out", "sp2.png"), g.screenshot())
    return True


SMART["shop_probe"] = shop_probe


# ---------------- city queues + marches for the dashboard (v69) ----------------


def _ocr_lines(img_bgr, name="ocr_lines.png", scale=2.5, invert=False):
    import cv2, subprocess
    from common import BASE
    g0 = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    g0 = cv2.resize(g0, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if invert:
        g0 = 255 - g0
    path = os.path.join(BASE, "claude_out", name)
    cv2.imwrite(path, g0)
    try:
        r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(BASE, "ocr.ps1"), path],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=60, creationflags=0x08000000)
        return [l.strip() for l in r.stdout.splitlines() if l.strip()]
    except Exception:
        return []


def _secs(t):
    import re
    m = re.search(r"(?:(\d+)\s*d\s*)?(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?", t)
    if not m:
        return None
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def _fmt_left(sec):
    h, r = divmod(int(sec), 3600)
    return (f"{h // 24} d {h % 24} h {r // 60} min" if h >= 24 else f"{h} h {r // 60} min") if h else f"{r // 60} min"


SECTIONS = {"unit training": "train", "unit healing": "heal", "building queues": "build", "tech research": "res",
            "alliance donations": "don", "material production": "mat", "armament": "arm", "scout queues": "scout"}


QWORDS = {"heal": ("capacity", "heal"), "build": ("building", "upgrad"), "res": ("research", "tech"),
          "mat": ("producible", "produc", "material"), "skip": ("travel", "dispatch", "chance", "scout")}


QUEUE_SECTIONS = ("unit training", "unit healing", "building queues", "tech research",
                  "alliance donations", "material production", "armament acquirement",
                  "scout queues", "queue overview")

QUEUE_STATUS_START = ("idle", "training", "time remaining", "chances", "producible",
                      "travels", "remaining", "standing", "donate", "completed")


def read_queues(g, sleep):
    """v197: the Queue Overview is read by queue_manager (all sections, folded ones opened, scrolled to the end)."""
    import queue_manager
    queue_manager.scan(g, sleep)
    return True


SMART["read_queues"] = read_queues


# ---------------- v137: find buildings per character (tavern / shop move between cities) ----------------
def _bpos_file():
    from common import BASE
    return os.path.join(BASE, "building_pos.json")


def _char_alias(card=None, name=None):
    """v475: card name on the characters page -> the name the dashboard knows ("[MTRDllJ21de2105..." -> "IJ21q0210561715").
    v481: kept in this server's brain folder."""
    d = _brain_load("aliases.json", "char_alias.json")
    if card and name and d.get(card) != name:
        d[card] = name
        try:
            _brain_save("aliases.json", d)
        except Exception:
            pass
    return d


def _char_key():
    """The character the game is on now: the one marked current on the characters page (read after every switch),
    under the name the dashboard knows; else the rotation's character."""
    import control
    c = next((c for c in (control.CITY.get("characters") or []) if c.get("current")), None)
    if c and c.get("name"):
        return _char_alias().get(c["name"], c["name"])
    return (control.CITY.get("rotation") or {}).get("char") or "default"


def _bpos(kind=None, xy=None, fail=None):
    import json
    p = _bpos_file()
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        d = {}
    ent = d.setdefault(_char_key(), {})
    if xy is None and fail is None:
        return ent.get(kind)
    if xy is not None:
        ent[kind] = [round(xy[0], 3), round(xy[1], 3)]
        ent.pop(kind + "_fail", None)
    if fail is not None:
        ent[kind + "_fail2"] = fail       # v151: new key, old "_fail" cooldowns are ignored
    try:
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception as e:
        log(f"    ! building_pos save failed: {e!r}")


def _city_reset(g, sleep):
    """Same camera every time: city -> map -> city (the game re-centres the city view)."""
    # v714 (vps-04, 7-8 Dec): a panel left open (alliance, events, profile) still looks like the city, so Space was
    # refused ("SAFETY: a panel is open, Space was not pressed" 9 times), the camera was not reset and the tavern /
    # City Hall pictures were missed. The panel is closed first.
    try:
        from common import screen_is_clear
        if not _in_city(g) or not screen_is_clear(g):
            recover_screen(g)
    except Exception:
        if not _in_city(g):
            recover_screen(g)
    if _in_city(g):
        press_key("space"); sleep(4)
    press_key("space"); sleep(5)
    return _in_city(g)


CITY_GRID = [(x / 100, y / 100) for y in range(30, 79, 8) for x in range(20, 90, 9)]


SCAN_GRID_ON = [False]
NOGRID_SAID = {}


def _scan_building(g, sleep, kind, probe):
    """Click every spot of a grid over the city until probe(x, y) says the building opened.
    Remembers the spot for this character. At most one scan per 6 hours per building."""
    import time as _t
    # v151: "_fail2" - the previous cooldowns were written by the old, narrower name reader and
    # would block a re-scan for 6 hours; a new key lets the improved reader try again now.
    # v702 (owner, 8 Dec: 'the bot presses random places'): the grid search tapped up to 60 places of the city for
    # up to 6 minutes (Crownss 7 Dec 22:00-22:04, tavern) - it is switched off. A building is found by its picture,
    # its name in the city survey or the spot it was seen at before; else the task waits and says so.
    if not SCAN_GRID_ON[0]:
        last = float(NOGRID_SAID.get((_char_key(), kind), 0))
        if _t.time() - last > 6 * 3600:
            NOGRID_SAID[(_char_key(), kind)] = _t.time()
            log(f"    - {kind}: not found by picture or name - the city is not searched by tapping (no grid search)")
        return None
    last = (_bpos(kind + "_fail2") or 0)
    if _t.time() - float(last) < 6 * 3600:
        return None
    log(f"    searching the city for the {kind} (this character's city layout)...")
    t_end = _t.time() + 6 * 60                       # v204: a scan never blocks the bot for more than 6 minutes
    for (x, y) in CITY_GRID:
        if _t.time() > t_end:
            log(f"    ! {kind}: city search stopped after 6 minutes")
            break
        if not _in_city(g):
            recover_screen(g)
            if not _city_reset(g, sleep):
                break
        if probe(x, y):
            _bpos(kind, (x, y))
            log(f"    {kind} found at {x:.2f},{y:.2f} - remembered for {_char_key()}")
            return (x, y)
    _bpos(kind, fail=_t.time())
    log(f"    ! {kind} not found in the city - next search in 6 hours")
    return None


# ---------------- tavern free chests (v75) ----------------
def _blue_buttons(img, y0=0.62, y1=0.78):
    import cv2
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (95, 150, 180), (110, 255, 255))
    m[:int(y0 * h)] = 0; m[int(y1 * h):] = 0
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    return [((x + bw / 2) / w, (y + bh / 2) / h) for x, y, bw, bh, ar in (st[i] for i in range(1, n))
            if ar > 900 and bw > 0.05 * w]


def _tavern_page_open(g, which, img=None):
    img = img if img is not None else g.screenshot()
    if which == "legend":
        if find_icon(g, "legendary_title", 0.7, 1.4, 11, 0.72, img=img):
            return True
        if not g.find_image("hud_space_city", 0.85, img=img) and not g.find_image("tavern_silver_title", 0.8, img=img):
            import cv2 as _cv                                # v369: the page's OPEN buttons (blue or orange) under
            hsv = _cv.cvtColor(img, _cv.COLOR_BGR2HSV)       # the chest, and no city HUD
            h, w = img.shape[:2]
            band = hsv[int(0.68 * h):int(0.80 * h), int(0.2 * w):int(0.8 * w)]
            blue = _cv.inRange(band, (95, 150, 180), (110, 255, 255)).mean() / 255
            orange = _cv.inRange(band, (15, 150, 180), (30, 255, 255)).mean() / 255
            if blue > 0.04 or orange > 0.15:
                return True
        h, w = img.shape[:2]
        t = " ".join(_ocr_lines(img[0:int(0.22 * h), int(0.3 * w):int(0.7 * w)], "legend_title_ocr.png", scale=2)).lower()
        return "legendary" in t
    return bool(g.find_image("tavern_silver_title", 0.8, img=img))


def _tavern_try(g, sleep, x, y, need_name=False, which="chests"):
    """Tap the Tavern, then one of the three hex buttons that come up under it (owner's pictures, 28 Nov):
    left = info, middle (blue, helmet + magnifier) = the tavern chests, right (gold, crowned helmet) = the
    Legendary Chests. v359: the buttons are found by their pictures, not at a fixed offset."""
    g.click_rel(x, y); sleep(2)                              # Tavern building
    img = g.screenshot()
    if need_name:                                            # scanning: only press the button under a building called Tavern
        h, w = img.shape[:2]
        crop = img[max(0, int((y - 0.22) * h)):int((y + 0.04) * h), max(0, int((x - 0.22) * w)):min(w, int((x + 0.22) * w))]
        txt = " ".join(_ocr_lines(crop, "tavern_scan.png", scale=2)).lower()
        if "tavern" not in txt and "taver" not in txt:
            return False
    tpl = "tavern_btn_legend" if which == "legend" else "tavern_btn_chests"
    hit = find_icon(g, tpl, 0.5, 1.7, 13, 0.70, img=img)
    if hit and hit[1] > y - 0.02:                            # the hex buttons sit under the building
        log(f"  tavern: '{which}' button found by picture at {hit[0]:.3f},{hit[1]:.3f} (match {hit[2]:.2f})")
        g.click_rel(hit[0], hit[1]); sleep(3)
        if _tavern_page_open(g, which):
            return True
    elif which == "chests":
        g.click_rel(x, min(0.95, y + 0.115)); sleep(3)       # old: chests button just under the building
        if _tavern_page_open(g, which):
            return True
    import cv2
    from common import BASE, close_gem_dialogs
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", f"tavern_tap_{which}.png"), img)
    except Exception:
        pass
    close_gem_dialogs(g)
    return False


def _tavern_bubble(g, sleep):
    """v357: the tavern shows a chest bubble over it while a free chest waits - tap the bubble (works in every
    city style; W85's Chinese tavern was never found by the tavern picture). None = no bubble on screen."""
    hit = find_icon(g, "tavern_bubble", 0.6, 1.8, 13, 0.78)
    if not hit:
        return None
    log(f"  tavern: free-chest bubble seen at {hit[0]:.3f},{hit[1]:.3f} (match {hit[2]:.2f}) - tapping it")
    g.click_rel(hit[0], hit[1]); sleep(3)
    if g.find_image("tavern_silver_title", 0.8, img=g.screenshot()):
        return True
    g.click_rel(hit[0], hit[1] + 0.06); sleep(3)                # the building under the bubble
    img = g.screenshot()
    if g.find_image("tavern_silver_title", 0.8, img=img):
        return True
    return _tavern_try(g, sleep, hit[0], hit[1] + 0.06)


def _open_tavern(g, sleep, which="chests"):
    """v137: reset the camera, try this character's remembered spot, then the default spot,
    and if both fail search the city once (cities differ between characters)."""
    _city_reset(g, sleep)
    try:
        if which == "chests" and _tavern_bubble(g, sleep):
            return True
        recover_screen(g)
        _city_reset(g, sleep)
    except Exception as e:
        log(f"  (tavern bubble check failed: {e!r})")
    if building_by_picture(g, sleep, "tavern", verify=lambda x, y: _tavern_try(g, sleep, x, y, which=which)):   # v312
        return True
    _city_reset(g, sleep)
    spots = []
    mem = _bpos("tavern")
    if mem:
        spots.append(tuple(mem))
    # v702: the fixed default spot (0.835, 0.505) is no longer tapped - on another city layout it is something else
    for (x, y) in spots:
        if _tavern_try(g, sleep, x, y, which=which):
            if not mem or tuple(mem) != (x, y):
                _bpos("tavern", (x, y))
            return True
        recover_screen(g)
        _city_reset(g, sleep)
    return bool(_scan_building(g, sleep, "tavern", lambda x, y: _tavern_try(g, sleep, x, y, need_name=True, which=which)))


TAVERN_LAST = {"opened_page": False}


def tavern(g, sleep, max_open=12):
    """Tavern: open ONLY free chests (blue OPEN button). Orange OPEN = keys -> never pressed. Never gems."""
    import cv2, control, time as _t
    from common import close_gem_dialogs, BASE
    TAVERN_LAST["opened_page"] = False
    if ensure_screen(g, sleep, "city", tries=2) != "city":     # v181
        log("  ! tavern: the city is not showing - skipped")
        return True
    TAVERN_LAST["opened_page"] = False
    if not _open_tavern(g, sleep):
        log("  ! tavern: the tavern did not open")
        recover_screen(g)
        return "retry"                                       # v683: waits 30, 60, 120 ... min (was every 9 min, 7 times)
    TAVERN_LAST["opened_page"] = True
    opened = 0
    for _ in range(int(max_open)):
        img = g.screenshot()
        if not g.find_image("tavern_silver_title", 0.8, img=img):
            break                                            # not on the chest page any more - stop
        btn = _blue_buttons(img)
        if not btn:
            break
        g.click_rel(*btn[0]); sleep(4)                       # free chest
        if close_gem_dialogs(g):
            log("  ! tavern: a gem window appeared - answered NO and stopped")
            break
        for _k in range(8):                                  # skip the reward animation / commander card
            img2 = g.screenshot()
            if g.find_image("tavern_silver_title", 0.8, img=img2):
                break
            cf = g.find_image("btn_confirm_cmd", 0.8, img=img2)
            _cm = __import__("common")
            if cf and _cm.tavern_result(img2, *cf[0]):                   # v331: chest result (CONFIRM + orange OPEN)
                g.click_rel(*cf[0]); sleep(2.5)
                continue
            if cf and _cm.commander_reveal(g, img2, *cf[0]):          # v424: commander page - CONFIRM closes it
                log("  tavern: commander page after the chest - pressing CONFIRM")
                g.click_rel(*cf[0]); sleep(2.5)
                continue
            if cf and not _cm.confirm_alone(img2, *cf[0]):    # v322: never the CONFIRM of "Exit the game?"
                log("  ! tavern: a two-button CONFIRM dialog is open - not pressing it")
                break
            if cf:
                g.click_rel(*cf[0]); sleep(2.5)
            else:
                g.click_rel(0.5, 0.92); sleep(2)
        opened += 1
    img = g.screenshot()
    h, w = img.shape[:2]
    t = " ".join(_ocr_lines(img[int(0.615 * h):int(0.64 * h), int(0.2 * w):int(0.82 * w)], "tavern_ocr.png", scale=3))
    if not re.search(r"\d\s*/\s*\d", t):                    # v531: the line sits lower on some layouts (0/3 at y 0.67)
        t = " ".join(_ocr_lines(img[int(0.645 * h):int(0.70 * h), int(0.2 * w):int(0.82 * w)], "tavern_ocr.png", scale=3)) or t
    # v531 (owner): the silver chest gives 3 free opens a day at City Hall 2 and 10 at City Hall 25. "Today's Free
    # Chests: 0/N" = all used: nothing more to do until the game day turns (00:00 UTC).
    TAVERN_LAST["until_midnight"] = False
    TAVERN_LAST["none_free"] = (opened == 0)
    mfc = re.search(r"free\s*chests?\D{0,4}(\d{1,2})\s*/\s*(\d{1,2})", t, re.I)
    if mfc and int(mfc.group(1)) == 0 and 1 <= int(mfc.group(2)) <= 10:
        TAVERN_LAST["until_midnight"] = True
        log(f"  brain: tavern - all {mfc.group(2)} free silver chests of today are used "
            f"(City Hall {city_hall_level() or '?'}); next look after 00:00 UTC")
    TAVERN_LAST["gold_min"] = None                           # the golden chest's own free timer, when under a day
    mg = re.search(r"free\s*in\D{0,3}(?:(\d+)\s*d\s*)?(\d{1,2})\s*[:.]\s*(\d{2})", t, re.I)
    if mg and not mg.group(1):
        TAVERN_LAST["gold_min"] = int(mg.group(2)) * 60 + int(mg.group(3)) + 2
    control.CITY["tavern"] = t[:80]
    control.CITY["tavern_read"] = _t.strftime("%H:%M")
    cv2.imwrite(os.path.join(BASE, "claude_out", "tavern_last.png"), img)
    if opened:
        stat("tavern", opened)                               # TASK-11: counter in the dashboard
    log(f"  tavern: {opened} free chest(s) opened   ({t[:80]})")
    g.click_rel(0.021, 0.025); sleep(2)                      # back
    recover_screen(g)
    return True


def tavern_legendary(g, sleep):
    """v359 (owner's pictures): Tavern -> right gold hex button -> Legendary Chests page. Only a FREE open is
    pressed (blue button). The orange OPEN / OPEN 10 / OPEN ALL buttons spend keys - never pressed."""
    from common import close_gem_dialogs, BASE
    import cv2
    if time.time() < LEGEND_NEXT.get(_char_key(), 0):
        return "retry"
    if ensure_screen(g, sleep, "city", tries=2) != "city":
        log("  ! tavern_legendary: the city is not showing - try later")
        return "retry"
    if not _open_tavern(g, sleep, which="legend"):
        log("  ! tavern_legendary: the Legendary Chests page did not open - try later")
        recover_screen(g)
        return "retry"
    img = g.screenshot()
    try:
        cv2.imwrite(os.path.join(BASE, "claude_out", "legendary_last.png"), img)
    except Exception:
        pass
    send_debug_frame("legendary_page", img, gap=0)
    # v668 (owner, 7 Dec): on the 946x710 window the free OPEN stands at y 0.67 - above the old search band
    # (0.70-0.93), so W85's free legendary chest was never opened and the day was marked done.
    btn = _blue_buttons(img, 0.60, 0.93)                     # blue = free; orange = keys (never)
    if btn:
        g.click_rel(*btn[0]); sleep(4)
        if close_gem_dialogs(g):
            log("  ! tavern_legendary: a gem window appeared - answered NO")
        else:
            for _k in range(6):                              # reward animation / commander card
                img2 = g.screenshot()
                if _tavern_page_open(g, "legend", img=img2):
                    break
                cf = g.find_image("btn_confirm_cmd", 0.8, img=img2)
                if cf and __import__("common").tavern_result(img2, *cf[0]):
                    g.click_rel(*cf[0]); sleep(2.5)
                else:
                    g.click_rel(0.5, 0.92); sleep(2)
            log("  tavern_legendary: free legendary chest opened")
            stat("tavern", 1)
    else:
        log("  - tavern_legendary: no free legendary chest now (keys are never used) - looking again in 3 hours")
        LEGEND_NEXT[_char_key()] = time.time() + 3 * 3600    # v668: not 'done for today' - the free one may come later
        g.click_rel(0.021, 0.025); sleep(2)
        recover_screen(g)
        return "retry"
    g.click_rel(0.021, 0.025); sleep(2)                      # back
    recover_screen(g)
    return True


LEGEND_NEXT = {}


SMART["tavern"] = tavern
SMART["tavern_legendary"] = tavern_legendary


def troop_probe(g, sleep):
    """Open a New Troop window on a barbarian (nothing is sent) and take pictures of the loadout buttons."""
    import cv2
    from common import BASE
    if _in_city(g) or not _on_map(g):
        press_key("space"); sleep(6)
    pos, lvl = _barb_search(g, sleep, 8, 12)
    if not pos:
        log("  troop_probe: no barbarian"); recover_screen(g); return True
    pos = _barb_find_attack(g) or pos
    g.click_rel(*pos); sleep(3)
    nt = g.find_image("btn_new_troop", 0.78)
    if not nt:
        log("  troop_probe: no New Troop"); recover_screen(g); return True
    g.click_rel(*nt[0]); sleep(3)
    cv2.imwrite(os.path.join(BASE, "claude_out", "tp1.png"), g.screenshot())
    g.click_rel(0.753, 0.386); sleep(2)                      # switch to the RED loadouts
    for i, (x, y) in enumerate([(0.753, 0.428), (0.753, 0.468), (0.753, 0.507), (0.753, 0.547)]):
        g.click_rel(x, y); sleep(2)
        cv2.imwrite(os.path.join(BASE, "claude_out", "tpr%d.png" % (i + 1)), g.screenshot())
    g.click_rel(0.33, 0.37); sleep(3)                        # primary commander
    cv2.imwrite(os.path.join(BASE, "claude_out", "tp3.png"), g.screenshot())
    recover_screen(g); sleep(1)
    g.click_rel(0.405, 0.50); sleep(3)                       # secondary commander
    cv2.imwrite(os.path.join(BASE, "claude_out", "tp4.png"), g.screenshot())
    recover_screen(g); sleep(1); recover_screen(g)
    return True


SMART["troop_probe"] = troop_probe


# ---------------- v139: material production at the Blacksmith ----------------
MAT_SLOTS = {"leather": 0.567, "ore": 0.618, "ebony": 0.668, "bone": 0.719}   # x of the 4 materials (y 0.408)
MAT_GRID = [(x / 100, y / 100) for y in range(28, 80, 7) for x in range(8, 92, 7)]


def _mat_open_window(g, sleep):
    img = g.screenshot()
    h, w = img.shape[:2]
    txt = " ".join(_ocr_lines(img[int(0.27 * h):int(0.33 * h), int(0.33 * w):int(0.67 * w)], "mat_title.png", scale=2)).lower()
    return "material" in txt or "production" in txt


def _mat_try(g, sleep, x, y, need_name=True):
    """Click the Blacksmith at x,y; read its label to place the 3 buttons; press the right one (Material Production)."""
    g.click_rel(x, y); sleep(2)
    img = g.screenshot()
    h, w = img.shape[:2]
    x0, y0 = max(0, int((x - 0.25) * w)), max(0, int((y - 0.25) * h))
    crop = img[y0:int(min(1, y + 0.08) * h), x0:min(w, int((x + 0.25) * w))]
    lab = None
    for bx1, by1, bx2, by2, t in _ocr_boxes(crop, "mat_scan.png"):
        if "smith" in t.lower():
            lab = ((x0 + (bx1 + bx2) / 2) / w, (y0 + (by1 + by2) / 2) / h)
            break
    if not lab:
        if need_name:
            recover_screen(g)
            return False
        lab = (x + 0.03, y - 0.08)
    for dx in (0.066, 0.075, 0.057):
        g.click_rel(min(0.97, lab[0] + dx), min(0.95, lab[1] + 0.172)); sleep(2.5)
        if _mat_open_window(g, sleep):
            return True
        from common import close_gem_dialogs
        close_gem_dialogs(g)
        if not _in_city(g):
            recover_screen(g); sleep(1)
        g.click_rel(x, y); sleep(2)
    recover_screen(g)
    return False


def _mat_queue_sig(g):
    import cv2
    img = g.screenshot()
    h, w = img.shape[:2]
    q = img[int(0.34 * h):int(0.68 * h), int(0.27 * w):int(0.50 * w)]
    return cv2.resize(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY), (60, 40)).astype("int16")


def materials(g, sleep, kinds=("leather", "ore", "ebony", "bone"), every=None):
    """City > Blacksmith > Material Production: fill the production queue (up to 5) with the chosen materials,
    in turn. Production is paid with resources; gem windows are always answered NO."""
    import numpy as np
    from common import close_gem_dialogs
    kinds = [k for k in (kinds or []) if k in MAT_SLOTS] or ["leather", "ore", "ebony", "bone"]
    import queue_manager
    opened = False
    if queue_manager.tap_row(g, sleep, "materials"):        # v197: Queue Overview > Material Production
        opened = _mat_open_window(g, sleep)
        if not opened:
            log("    materials: the Material Production row did not open the window - using the Blacksmith")
            recover_screen(g)
    if not opened:
        _city_reset(g, sleep)
    if not opened:                                           # v312: the Blacksmith by its picture first
        opened = bool(building_by_picture(g, sleep, "blacksmith", verify=lambda x, y: _mat_try(g, sleep, x, y, need_name=False)))
    mem = None if opened else _bpos("blacksmith")
    if mem and _mat_try(g, sleep, mem[0], mem[1], need_name=False):
        opened = True
    if not opened and mem:                                   # v143: the camera can sit a little off - look near the old spot first
        for dx, dy in ((0, 0.12), (0, -0.12), (0.12, 0), (-0.12, 0), (0, 0.24), (0, -0.24), (0, 0.35), (0, -0.35)):
            x, y = mem[0] + dx, mem[1] + dy
            if 0.06 < x < 0.94 and 0.2 < y < 0.85 and _mat_try(g, sleep, x, y, need_name=True):
                _bpos("blacksmith", (x, y)); opened = True
                log(f"    blacksmith found near the old spot at {x:.2f},{y:.2f}")
                break
    import time as _t
    from common import BASE, load_json, save_json
    cdf = os.path.join(BASE, "mat_scan_cd.json")
    cd = load_json(cdf, {})
    if not opened and _t.time() < cd.get(_char_key(), 0):
        log("  materials: Blacksmith not found recently - next full search later (no clicking around now)")
        recover_screen(g)
        return True
    if not opened:
        cd[_char_key()] = _t.time() + 6 * 3600              # at most one full search per 6 hours per character
        save_json(cdf, cd)
        for (x, y) in MAT_GRID:
            if not _in_city(g):
                recover_screen(g)
                if not _city_reset(g, sleep):
                    break
            if _mat_try(g, sleep, x, y, need_name=True):
                _bpos("blacksmith", (x, y))
                log(f"    blacksmith found at {x:.2f},{y:.2f} - remembered for {_char_key()}")
                opened = True
                break
    if not opened:
        log("  ! materials: could not open Material Production (Blacksmith not found)")
        recover_screen(g)
        return True
    added, i = 0, 0
    for _ in range(6):
        k = kinds[i % len(kinds)]
        before = _mat_queue_sig(g)
        g.click_rel(MAT_SLOTS[k], 0.408); sleep(2)
        if close_gem_dialogs(g):
            log("  ! materials: a gem window appeared - answered NO")
            break
        after = _mat_queue_sig(g)
        if float(np.abs(after - before).mean()) < 4:
            break                                            # queue full (or not enough resources)
        added += 1
        i += 1
    try:
        import cv2
        cv2.imwrite(os.path.join(BASE, "claude_out", "mat_after.png"), g.screenshot())
    except Exception:
        pass
    names = {"leather": "leather", "ore": "iron ore", "ebony": "ebony", "bone": "animal bone"}
    log(f"  materials: {added} production(s) queued" + (" (" + ", ".join(names[kinds[j % len(kinds)]] for j in range(added)) + ")" if added else " - queue already full"))
    try:
        stat("materials", added)
    except Exception:
        pass
    g.click_rel(0.745, 0.299); sleep(1.5)                    # close
    recover_screen(g)
    return True


SMART["materials"] = materials


def sunset_probe(g, sleep):
    import cv2
    from common import BASE
    if not _in_city(g):
        press_key("space"); sleep(6)
    g.click_rel(0.706, 0.962); sleep(3)                      # Campaign
    g.click_rel(0.417, 0.370); sleep(4)                      # Sunset Canyon
    g.click_rel(0.500, 0.709); sleep(4)                      # CHALLENGE
    img = g.screenshot()
    cv2.imwrite(os.path.join(BASE, "claude_out", "sc3.png"), img)
    i = _canyon_weakest(g, img)
    g.click_rel(0.667, CANYON_ROWS[i] - 0.014); sleep(5)     # CHALLENGE on the weakest opponent
    cv2.imwrite(os.path.join(BASE, "claude_out", "sc4.png"), g.screenshot())
    return True


CANYON_ROWS = [0.439, 0.502, 0.564, 0.627, 0.689]            # y of the opponents' power lines


def _canyon_weakest(g, img):
    """Index of the opponent with the lowest power (OCR); 0 if nothing could be read."""
    import re
    h, w = img.shape[:2]
    best, bi = None, 0
    for i, y in enumerate(CANYON_ROWS):
        t = _ocr_image(img[int((y - 0.014) * h):int((y + 0.014) * h), int(0.345 * w):int(0.45 * w)], "canyon_p.png", ("plain", "bin"))
        d = re.sub(r"[^0-9]", "", t or "")
        if len(d) >= 6:
            v = int(d)
            log(f"    canyon opponent {i + 1}: power {v:,}")
            if best is None or v < best:
                best, bi = v, i
    return bi


SMART["sunset_probe"] = sunset_probe


# ---------------- Sunset Canyon (v86): free challenge attempts only ----------------
def _canyon_attempts(g, img):
    import re
    h, w = img.shape[:2]
    t = _ocr_image(img[int(0.305 * h):int(0.33 * h), int(0.48 * w):int(0.63 * w)], "canyon_att.png", ("plain", "bin"))
    m = re.search(r"(\d+)\s*/\s*(\d+)", t or "")
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def sunset_canyon(g, sleep, max_battles=7):
    """Campaign → Sunset Canyon → CHALLENGE → weakest opponent → Skip Battle → OK, while free attempts remain.
    Never REFRESH (costs gems after the free ones), never buys attempts."""
    import cv2, control, time as _t
    from common import close_gem_dialogs, BASE
    if not _in_city(g):
        press_key("space"); sleep(6)
    g.click_rel(0.706, 0.962); sleep(3)                      # Campaign
    g.click_rel(0.417, 0.370); sleep(5)                      # Sunset Canyon
    fought = 0
    for _ in range(int(max_battles)):
        cb = g.find_image("canyon_challenge", 0.8)
        if not cb:
            if fought:      # v299: after the last free battle the game leaves the canyon page - that is the normal end
                log("  sunset_canyon: back from the last battle - finished")
            else:
                log("  ! sunset_canyon: the Sunset Canyon page is not open")
                control.CITY["canyon_state"] = "page_not_open"
            break
        g.click_rel(*cb[0]); sleep(4)                        # opponent list
        img = g.screenshot()
        if not g.find_image("canyon_list_title", 0.8, img=img):
            log("  ! sunset_canyon: the opponent list did not open")
            break
        left, total = _canyon_attempts(g, img)
        if left is not None:
            control.CITY["canyon"] = f"{left}/{total}"
            if left <= 0:
                log("  - sunset_canyon: no free attempts left today")
                break
        i = _canyon_weakest(g, img)
        g.click_rel(0.667, CANYON_ROWS[i] - 0.014); sleep(5)  # CHALLENGE the weakest
        if close_gem_dialogs(g):
            log("  ! sunset_canyon: a gem window appeared - answered NO and stopped")
            break
        sk = g.find_image("canyon_skip_off", 0.85)
        if sk:
            g.click_rel(*sk[0]); sleep(1)                    # tick Skip Battle
        ok = g.find_image("canyon_ok", 0.8)
        for _w in range(3):                                  # v714 (vps-04, 4 times 7-8 Dec): the line-up screen can
            if ok:                                           # take longer than 5 s - look again before giving up
                break
            sleep(2)
            ok = g.find_image("canyon_ok", 0.8) or g.find_image("canyon_ok", 0.72)
        if not ok:
            log("  ! sunset_canyon: the battle OK button was not found")
            _err = g.screenshot()
            cv2.imwrite(os.path.join(BASE, "claude_out", "canyon_err.png"), _err)
            try:                                             # v714: its picture for the reader (every 3 h at most)
                send_debug_frame("canyon_nook", _err, gap=3 * 3600)
            except Exception:
                pass
            break
        g.click_rel(*ok[0]); sleep(8)                        # battle (skipped)
        fought += 1
        for _k in range(8):                                  # result screen → back to the canyon page
            if g.find_image("canyon_challenge", 0.8):
                break
            g.click_rel(0.5, 0.88); sleep(2.5)
        cv2.imwrite(os.path.join(BASE, "claude_out", "canyon_last.png"), g.screenshot())
    control.CITY["canyon_read"] = _t.strftime("%H:%M")
    if fought:
        control.CITY["canyon_state"] = f"fought {fought}"
    log(f"  sunset_canyon: {fought} battle(s) fought (free attempts only)")
    for _k in range(3):
        if _in_city(g) or _on_map(g):
            break
        g.click_rel(0.021, 0.025); sleep(2.5)                # back
    recover_screen(g)
    return True


SMART["sunset_canyon"] = sunset_canyon


# ---------------- TASK-10: Guardians hunter (no AP, no potions; commanders from the "guardians" preset) ----------------
GUARD_STATE = {"warned": 0.0}


def hunt_guardians(g, sleep, max_attacks=2, search_radius=2):
    """Zoomed-out map around the city -> a guardian (template guardian*.png, recorded once with record.py) ->
    ATTACK -> New Troop with the dashboard "guardians" commanders -> MARCH. A window asking for action points or
    items is closed (esc) and the hunt stops: it never uses AP items or gems."""
    import glob, pyautogui, time as _t
    from common import TEMPL_DIR, BUILTIN_DIR, close_gem_dialogs
    names = sorted({os.path.splitext(os.path.basename(f))[0] for d in (TEMPL_DIR, BUILTIN_DIR)
                    for f in glob.glob(os.path.join(d, "guardian*.png"))})
    if not names:
        if _t.time() - GUARD_STATE["warned"] > 24 * 3600:
            GUARD_STATE["warned"] = _t.time()
            log("  - hunt_guardians: no guardian picture yet (record 'guardian' once with record.py on the map)")
            import control as _c
            _c.CITY["guardians_state"] = "no_picture"
            notify("info", "صيد الحراس: سجّل صورة الحارس مرة واحدة (guardian) من الخريطة حتى يتعرّف عليه البوت.")
        return True
    if _queue_full(g) or _march_cap_reached(g, "hunt_guardians"):
        log("  hunt_guardians: no free march slot")
        return True
    if _on_map(g):
        press_key("space"); sleep(4)
    if not goto_map(g, sleep, "hunt_guardians"):
        return True
    cx, cy = g.to_screen(0.5, 0.5)
    pyautogui.moveTo(cx, cy)
    for _ in range(2):
        pyautogui.scroll(-5 * 120); sleep(2)
    pan_max = {1: 0, 2: 4, 3: len(GEM_PANS)}.get(int(search_radius or 2), 4)
    sent, pans, tried, t0 = 0, 0, [], _t.time()
    while sent < int(max_attacks) and pans <= pan_max and _t.time() - t0 < _search_deadline() * 8:
        hits = []
        for n in names:
            try:
                hits += g.find_image(n, 0.8, find_all=True) or []
            except Exception:
                pass
        hits = [h for h in hits if all(abs(h[0] - t[0]) > 0.04 or abs(h[1] - t[1]) > 0.04 for t in tried)]
        if not hits:
            if pans >= pan_max:
                break
            x1, y1, x2, y2 = GEM_PANS[pans]
            _drag(g, x1, y1, x2, y2); sleep(2)
            pans += 1
            continue
        rx, ry = hits[0]
        tried.append((rx, ry))
        g.click_rel(rx, ry); sleep(2.5)
        at = g.find_image("btn_attack_red", 0.78)
        if not at:
            log("  - hunt_guardians: no ATTACK button on this guardian (already attacked?)")
            press_key("esc"); sleep(1)
            continue
        g.click_rel(*at[0]); sleep(3)
        if close_gem_dialogs(g) or g.find_image("btn_use", 0.85):
            log("  ! hunt_guardians: the game asks for action points / items - never used; hunt stopped")
            press_key("esc"); sleep(1)
            break
        nt = g.find_image("btn_new_troop", 0.78)
        if not nt:
            log("  hunt_guardians: all march slots are busy")
            press_key("esc"); sleep(1)
            break
        g.click_rel(*nt[0]); sleep(3)
        _apply_preset(g, sleep, "guardians")
        m = g.find_image("btn_march", 0.78)
        if not m:
            recover_screen(g)
            break
        g.click_rel(*m[0]); sleep(3)
        if g.find_image("btn_march", 0.78):
            log("  hunt_guardians: no troops left to send")
            press_key("esc"); sleep(1)
            break
        sent += 1
        log(f"  hunt_guardians: army sent to a guardian ({sent}/{int(max_attacks)})")
    if _on_map(g):
        press_key("space"); sleep(4)
    log(f"  hunt_guardians: {sent} attack(s) sent")
    return True


SMART["hunt_guardians"] = hunt_guardians


# ---------------- heal / build / research (v91) ----------------
_OCR_CACHE = {}          # fingerprint -> (time, result)


def _ocr_fingerprint(img_bgr):
    """v182: cheap identity of a picture (64x64 thumbnail), used as the OCR cache key."""
    try:
        import cv2, hashlib
        small = cv2.resize(img_bgr, (64, 64), interpolation=cv2.INTER_AREA)
        return hashlib.sha1(small.tobytes()).hexdigest()
    except Exception:
        return None


def _ocr_cached(kind, img_bgr, scale, compute):
    """v182: run `compute` once per picture for a few seconds."""
    import time as _t
    key = (_ocr_fingerprint(img_bgr), kind, round(float(scale), 1))
    now = _t.time()
    hit = _OCR_CACHE.get(key)
    if hit and now - hit[0] < 4.0:
        return hit[1]
    value = compute()
    if key[0] is not None:
        _OCR_CACHE[key] = (now, value)
        if len(_OCR_CACHE) > 12:
            oldest = min(_OCR_CACHE, key=lambda k: _OCR_CACHE[k][0])
            _OCR_CACHE.pop(oldest, None)
    return value


def _ocr_boxes(img_bgr, name="ocr_boxes.png", scale=2.0):
    """v182: cached OCR with positions."""
    return _ocr_cached("boxes", img_bgr, scale,
                       lambda: _ocr_boxes_uncached(img_bgr, name, scale))


EN_OCR_TRY = [0.0]


def _install_en_ocr():
    """v335: the English OCR language is missing on this Windows - add it (Windows capability, no restart needed),
    at most once a day, in the background. Needs the bot to run as administrator (it does)."""
    import time as _t, subprocess, threading
    if _t.time() - EN_OCR_TRY[0] < 86400:
        return
    EN_OCR_TRY[0] = _t.time()
    log("  ! OCR: the English text-reading language is missing on this server - installing it (Windows capability)")

    def run():
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                "Add-WindowsCapability -Online -Name 'Language.OCR~~~en-US~0.0.1.0' | "
                                "Select-Object -ExpandProperty RestartNeeded"],
                               capture_output=True, timeout=1800, creationflags=0x08000000)
            log("  OCR: English text reading installed" if r.returncode == 0 else
                f"  ! OCR: install failed ({(r.stderr or b'').decode('utf-8', 'replace')[:160]})")
        except Exception as e:
            log(f"  ! OCR: install failed: {e!r}")
    threading.Thread(target=run, daemon=True).start()


def _ocr_boxes_uncached(img_bgr, name="ocr_boxes.png", scale=2.0):
    """Windows OCR with positions: [(x1, y1, x2, y2, text)] in the ORIGINAL image pixels."""
    import cv2, subprocess
    from common import BASE
    big = cv2.resize(img_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    path = os.path.join(BASE, "claude_out", name)
    cv2.imwrite(path, big)
    out = []
    try:
        r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(BASE, "ocr_boxes.ps1"), path],
                           capture_output=True, timeout=60, creationflags=0x08000000)
        raw = r.stdout or b""
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("cp1252", errors="replace")
        r.stdout, r.stderr = txt, (r.stderr or b"").decode("utf-8", errors="replace")
        for ln in r.stdout.splitlines():
            p = ln.split("|", 4)
            if len(p) == 5 and p[0].lstrip("-").isdigit():
                out.append((int(p[0]) / scale, int(p[1]) / scale, int(p[2]) / scale, int(p[3]) / scale, p[4].strip()))
        if "NO_EN_OCR" in (r.stderr or ""):
            _install_en_ocr()
        if not out:
            log(f"    (ocr_boxes: nothing - out={r.stdout[:150]!r} err={r.stderr[:200]!r})")
    except Exception as e:
        log(f"    (ocr_boxes failed: {e!r})")
    return out


def _queue_card(g, sleep, y):
    """☰ Queue Overview → tap a card (the game jumps to that building and selects it)."""
    if not _in_city(g):
        press_key("space"); sleep(6)
    g.click_rel(0.019, 0.143); sleep(2.5)
    if not g.find_image("queue_title", 0.8):
        return False
    g.click_rel(0.09, y); sleep(3)
    return True


QUEUE_WORDS = {
    "heal": ("hospital", "healing", "hospital capacity", "مستشفى", "علاج", "المستشفى"),
    "build": ("building", "upgrad", "build", "بناء", "ترقية"),
    "res": ("research", "tech", "بحث", "تكنولوجيا"),
    "train": ("train", "barracks", "archery", "stable", "siege", "تدريب", "ثكنات", "الرماية", "إسطبل", "الحصار"),
}



QUEUE_ROWS_KEY = {"stable": "cavalry", "barracks": "infantry", "archery": "archer", "siege": "siege"}


SCREEN_TEMPLATES = (
    ("map", "hud_space_map", 0.80),       # v248: the Space button shows a castle on the map ...
    ("city", "hud_space_city", 0.80),     # ... and a map pin in the city (the queue button is on BOTH screens)
    ("city", "queue_btn", 0.55),          # v188: the city HUD carries the queue button
    ("start", "click_to_start", 0.80),
    ("training_window", "btn_train", 0.80),
    ("gem_dialog", "notice_title", 0.80),
    ("map", "space_on_city", 0.75),
)

SCREEN_WORDS = (
    ("queue_panel", ("queue overview",)),
    ("profile", ("action points", "civilization", "highest acclaim")),
    ("mail", ("new mail", "bulk editor", "read & claim all")),
    ("alliance", ("technology", "territory", "alliance gifts")),
    ("tavern", ("free chests", "legendary chests")),
    ("training_window", ("unit training", "instant", "train")),
)


CLICK_PROBED = [False]


def probe_click_mode(g, sleep, force=False):
    """v183: find a click method that reaches the game, using a harmless action (the queue panel).

    Runs once per process unless force=True. Returns the mode that worked.
    """
    if CLICK_PROBED[0] and not force:
        return click_mode()
    start = click_mode()
    try:                                                  # v256: only probe from the city/map - from another screen
        recover_screen(g)                                 # (e.g. Campaign after the canyon) every mode "fails"
        scr = what_screen(g)                              # and the working mode was thrown away
    except Exception:
        scr = "unknown"
    if scr not in ("city", "map"):
        log(f"  click mode: not tested now (screen '{scr}') - keeping '{start}'")
        return start
    try:                                                  # v348: a new (Stone Age) city has no queue button yet -
        qb = g.find_image("queue_btn", 0.70)              # the test would "fail" every mode for 20 minutes
    except Exception:
        qb = None
    if not qb:
        CLICK_PROBED[0] = True
        log(f"  click mode: no queue button on this account yet - test skipped, keeping '{start}'")
        return start
    CLICK_PROBED[0] = True
    for mode in ("absolute", "message", "cursor"):
        if mode == "interception":
            continue
        try:
            set_click_mode(mode)
        except Exception:
            continue
        if what_screen(g) not in ("city", "map", "queue_panel"):
            recover_screen(g)
        try:
            boxes, img = queue_panel(g, sleep)
        except Exception:
            boxes, img = [], None
        if img is not None:
            try:
                queue_close(g, sleep)
            except Exception:
                pass
            log(f"  click mode: '{mode}' reaches the game")
            return mode
        log(f"  click mode: '{mode}' did not reach the game")
    log("  ! no click method reached the game - keeping the previous one")
    try:
        set_click_mode(start)
    except Exception:
        pass
    return start


def what_screen(g, img=None):
    """v176: name the screen in front of the bot.

    Returns one of: start, training_window, gem_dialog, map, city, queue_panel, profile, mail,
    alliance, tavern, unknown.
    """
    try:
        picture = img if img is not None else g.screenshot()
    except Exception:
        return "unknown"
    for name, template, thr in SCREEN_TEMPLATES:
        try:
            if g.find_image(template, thr, img=picture):
                return name
        except Exception:
            pass
    try:
        boxes = _ocr_boxes(picture, "screen_type.png", 1.6)
    except Exception:
        return "unknown"
    text = " ".join((t or "").lower() for *_xy, t in boxes)
    if not text.strip():
        return "unknown"
    for name, words in SCREEN_WORDS:
        if any(wd in text for wd in words):
            return name
    return "unknown"


FAILURE_FILE = os.path.join(BASE, "failures.jsonl")


def _save_failure(g, label, note="", point=None):
    """v178: keep the picture of a failed action, plus one line in failures.jsonl."""
    import datetime as _dt
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (label or "action"))[:40]
    folder = os.path.join(BASE, "claude_out")
    path = ""
    try:
        import cv2
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"fail_{safe}_{stamp}.png")
        cv2.imwrite(path, g.screenshot())
    except Exception as e:
        log(f"  ! could not save the failure picture: {e!r}")
    try:
        screen = what_screen(g)
    except Exception:
        screen = "?"
    try:
        import json as _json
        with open(FAILURE_FILE, "a", encoding="utf-8") as f:
            f.write(_json.dumps({"time": stamp, "label": label, "screen": screen, "note": note,
                                 "point": list(point) if point else None,
                                 "file": path}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    log(f"  ! failure saved: {label} on screen '{screen}' -> {os.path.basename(path)}")
    return path


def click_verified(g, point, sleep, expect=None, wait=2.0, tries=2, label=""):
    """v178: click, then prove the screen reacted. Retries once, then reports a failure.

    expect : a screen name from what_screen() that must appear after the click
    Returns True when the click had a visible effect (or produced `expect`).
    """
    name = label or f"click {point[0]:.3f},{point[1]:.3f}"
    for attempt in range(max(1, tries)):
        try:
            before = g.screenshot()
        except Exception as e:
            log(f"  verify: no picture before '{name}': {e!r}")
            return False
        try:
            g.click_rel(point[0], point[1])
        except Exception as e:
            log(f"  verify: click failed for '{name}': {e!r}")
        sleep(wait)
        try:
            after = g.screenshot()
        except Exception:
            return False
        if expect:
            try:
                if what_screen(g, img=after) == expect:
                    return True
            except Exception:
                pass
        try:
            change = float(abs(after.astype(int) - before.astype(int)).mean())
        except Exception:
            change = 0.0
        if change > 1.5:
            return True
        log(f"  verify: '{name}' did nothing (picture change {change:.2f}), try {attempt + 1}/{tries}")
        if attempt == 0:
            try:
                recover_screen(g)
            except Exception:
                pass
    _save_failure(g, name, note="the click produced no visible change", point=point)
    return False


def learn_element_from_failure(g, sleep, half=32):
    """v180: crop the last failed element as a template and add it to the registry.

    Returns the element name, or None when there is no usable failure record.
    """
    import json as _json
    import datetime as _dt
    try:
        lines = [ln for ln in open(FAILURE_FILE, encoding="utf-8").read().splitlines() if ln.strip()]
        record = _json.loads(lines[-1])
    except Exception as e:
        log(f"  ! learn_element: no failure record ({e!r})")
        return None
    point = record.get("point")
    if not point:
        log("  ! learn_element: the last failure has no click point")
        return None
    try:
        import cv2
        picture = g.screenshot()
        h, w = picture.shape[:2]
        cx, cy = int(point[0] * w), int(point[1] * h)
        x1, y1 = max(0, cx - half), max(0, cy - half)
        crop = picture[y1:cy + half, x1:cx + half]
        if crop is None or crop.size == 0:
            log("  ! learn_element: the crop was empty")
            return None
        stamp = _dt.datetime.now().strftime("%H%M%S")
        name = "learned_%s_%s" % ("".join(ch if ch.isalnum() else "_" for ch in record.get("label", "x"))[:24], stamp)
        folder = os.path.join(BASE, "builtin_templates")
        os.makedirs(folder, exist_ok=True)
        cv2.imwrite(os.path.join(folder, name + ".png"), crop)
        reg = load_json(UI_REGISTRY_FILE, {}) or {}
        elements = reg.setdefault("elements", {})
        elements[name] = {"template": name,
                          "note": "learned from a failure at %s (screen %s)" % (record.get("time"), record.get("screen"))}
        save_json(UI_REGISTRY_FILE, reg)
        _UI_CACHE[0] = 0.0        # force a registry reload
        log(f"  learned element '{name}' from the last failure (size {crop.shape[1]}x{crop.shape[0]})")
        return name
    except Exception as e:
        log(f"  ! learn_element failed: {e!r}")
        return None


def ensure_screen(g, sleep, target, tries=3):
    """v176: get the game to `target` (city / map / queue_panel / training_window).

    Returns the screen name that is showing at the end.
    """
    if PARKED[0]:                                            # v685: a task started from the waiting view (dashboard action,
        unpark_view(g, sleep)                                # army back ...) - the normal zoom first
    screen = what_screen(g)
    if screen == target:
        return screen
    if (target, screen) in (("city", "map"), ("map", "city")):   # v240: SPACE switches city <-> map both ways
        for attempt in range(2):
            try:                                             # v683: Space is refused while a panel is open (38 refusals
                import common as _cm                         # and 5 s waits each on 7 Dec) - close the panel first
                if not _cm.screen_is_clear(g):
                    recover_screen(g); sleep(1)
                    screen = what_screen(g)
                    if screen == target:
                        return screen
            except Exception:
                pass
            log(f"  screen: {screen} -> {target} (SPACE)")
            try:
                g.focus()
            except Exception:
                pass
            press_key("space"); sleep(5)
            screen = what_screen(g)
            if screen == target:
                return screen
            if screen not in ("city", "map"):
                break
    for _ in range(tries):
        log(f"  screen: {screen} -> wanted {target}, recovering")
        try:
            recover_screen(g)
        except Exception:
            pass
        sleep(1.5)
        screen = what_screen(g)
        if screen == target:
            return screen
    log(f"  screen: still {screen} (wanted {target})")
    return screen


PARKED = [False]


def park_view(g, sleep):
    """v685 (owner, 7 Dec): between rounds the game waits on the map, zoomed out (the kingdom view): nothing in the
    city can be opened by a stray tap and the next round starts from one known picture. unpark_view() undoes it."""
    try:
        if ensure_screen(g, sleep, "map") != "map":
            return False
        try:
            g.focus()
        except Exception:
            pass
        sx, sy = g.to_screen(0.5, 0.5)
        pyautogui.moveTo(sx - 15, sy); sleep(0.2)
        pyautogui.moveTo(sx, sy); sleep(0.3)
        for _ in range(12):
            pyautogui.scroll(-5 * 120); sleep(0.35)
        PARKED[0] = True
        log("  waiting on the map, zoomed out (no stray tap can open a building)")
        return True
    except Exception as e:
        log(f"  (park on the map failed: {e!r})")
        return False


def unpark_view(g, sleep):
    """v685: back from the zoomed-out map - Space into the city gives the normal zoom again (seen on 5 Dec:
    scrolling back in does not)."""
    if not PARKED[0]:
        return
    PARKED[0] = False
    try:
        if _on_map(g):
            press_key("space"); sleep(5)
            log("  round start: from the zoomed-out map into the city (normal zoom again)")
    except Exception as e:
        log(f"  (unpark failed: {e!r})")


def goto_map(g, sleep, label=""):
    """v179: make sure the map is showing. Returns True when it is."""
    screen = ensure_screen(g, sleep, "map")
    if screen != "map":
        log(f"  ! {label or 'task'}: could not reach the map (screen: {screen})")
        return False
    return True


# ---------- v513 QO-01 (owner): when does an account HAVE the Queue Overview? ----------
# No guide found on the web names the City Hall level that adds the Queue Overview button (searched 3 Dec 2026: the
# guides list march queues - CH 5 / 11 / 17 / 22 - and buildings, not this button). So the bot learns it: every
# time it sees the button (or opens the panel) and every time the button is not on the city screen, it notes the
# City Hall level. From these notes:  yes_min = the lowest level where an account had it,  no_max = the highest
# level where an account did not. A character without the button is not pressed on its "remembered" spot (a new
# city has its quest book there), and the dashboard shows the Queue monitor locked with the reason.
QO_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "queue_unlock.json")
import json as _qo_json


def _qo_load():
    try:
        with open(QO_FILE, encoding="utf-8") as f:
            d = _qo_json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def qo_state():
    """True = this character has the Queue Overview, False = it does not (yet), None = not known."""
    d = _qo_load()
    try:
        ck = str(_char_key() or "")
    except Exception:
        ck = ""
    c = (d.get("chars") or {}).get(ck) or {}
    ch = city_hall_level()
    if c.get("has") is True:
        return True
    if c.get("has") is False and int(c.get("miss") or 0) >= 2 and (not ch or not c.get("ch") or int(ch) <= int(c["ch"])):
        return False
    if ch and d.get("no_max") is not None and int(ch) <= int(d["no_max"]) and not (d.get("yes_min") and int(ch) >= int(d["yes_min"])):
        return False
    return None


def qo_publish():
    import control
    d = _qo_load()
    st = qo_state()
    control.CITY["queue_overview"] = {"available": st, "ch": city_hall_level(), "need": d.get("yes_min"), "no_max": d.get("no_max")}
    return st


def qo_learn(has):
    """One observation: the Queue Overview is / is not on this character's city screen."""
    try:
        d = _qo_load()
        ck = str(_char_key() or "")
        ch = city_hall_level()
        chars = d.setdefault("chars", {})
        c = chars.get(ck) or {}
        was = c.get("has")
        if has:
            c = {"has": True, "ch": ch, "miss": 0, "at": time.strftime("%Y-%m-%d %H:%M")}
            if ch:
                d["yes_min"] = min(int(d.get("yes_min") or 99), int(ch))
                if d.get("no_max") is not None and int(d["no_max"]) >= int(d["yes_min"]):
                    d["no_max"] = int(d["yes_min"]) - 1
        else:
            if c.get("has") is True and (not ch or not c.get("ch") or int(ch) >= int(c["ch"])):
                return                                         # it was seen on this character before: a missed look, not a missing button
            c = {"has": False, "ch": ch, "miss": int(c.get("miss") or 0) + 1, "at": time.strftime("%Y-%m-%d %H:%M")}
            if ch and c["miss"] >= 2 and not (d.get("yes_min") and int(ch) >= int(d["yes_min"])):
                d["no_max"] = max(int(d.get("no_max") or 0), int(ch))
        chars[ck] = c
        if len(chars) > 60:
            for k in sorted(chars, key=lambda k: chars[k].get("at", ""))[:len(chars) - 60]:
                chars.pop(k, None)
        tmp = QO_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            _qo_json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, QO_FILE)
        if was is not c["has"]:
            log(f"  brain: Queue Overview {'is' if has else 'is NOT'} on this account (City Hall level {ch or '?'}); "
                f"learned so far: seen from level {d.get('yes_min') or '?'}, absent up to level {d.get('no_max') if d.get('no_max') is not None else '?'}")
        qo_publish()
    except Exception as e:
        log(f"    (qo_learn: {e!r})")


def queue_panel(g, sleep):
    """v164: open the game's Queue Overview (the three-line button at the top-left).

    The button is found by its picture (queue_btn) so it follows any window size; the panel is
    confirmed by its own title. Returns (ocr boxes, screenshot) or ([], None)."""
    def read(img):
        h, w = img.shape[:2]
        boxes = _ocr_boxes(img[:, :int(0.45 * w)], "queue_ocr.png", max(1.5, min(3.0, 900.0 / max(1, w))))
        if any("queue overview" in t.lower() for *_xy, t in boxes):
            return boxes, True
        try:                                  # v197: on a small window the title OCR fails - trust the panel colour
            import queue_manager
            return boxes, queue_manager.panel_visible(img)
        except Exception:
            return boxes, False

    # v185: the button is part of the city HUD; on the map the click reaches nothing
    screen_now = what_screen(g)
    if screen_now != "city":
        log(f"  queue: screen is {screen_now} - going to the city first")
        if ensure_screen(g, sleep, "city", tries=2) != "city":
            log("  queue: the city is not showing")
            return [], None

    img = g.screenshot()
    boxes, opened = read(img)
    if opened:                       # v165: already open - do not click the button again
        qo_learn(True)
        return boxes, img

    import common as _cm
    spot = find_element(g, "queue_button", img=img, allow_fallback=False)
    if not spot and qo_state() is not True:
        # v513 QO-01: the button is not on the screen and this character never had it: nothing is pressed
        qo_learn(False)
        log(f"  queue: no Queue Overview button on this account yet (City Hall level {city_hall_level() or 'not read'}) - nothing pressed")
        return [], None
    if not spot:
        # v396: the button is not SEEN - what follows are presses on remembered spots. On an account that has no
        # queue button yet (a new city: its quest book sits there) they opened other windows, every round. After
        # 3 rounds in a row without the Queue Overview the remembered spots rest (30 min, 1 h ... 6 h).
        rest = _cm.backoff_wait("ui:queue_button")
        if rest > 0:
            log(f"  queue: the queue button is not on this screen and its remembered spot did not open the Queue "
                f"Overview before - not pressed again for {rest / 60:.0f} minutes")
            return [], None
        spot = find_element(g, "queue_button", img=img)
    spots = [spot] if spot else [(0.0219, 0.1332), (0.019, 0.148), (0.019, 0.143)]
    for attempt in range(2):                 # v170: a missed click is retried once after ESC
        for spot in spots:
            g.click_rel(spot[0], spot[1]); sleep(2.2)
            img = g.screenshot()
            boxes, opened = read(img)
            if opened:
                _cm.backoff_ok("ui:queue_button")
                qo_learn(True)
                return boxes, img
        if attempt == 0:
            press_key("esc"); sleep(1.2)
            img = g.screenshot()
            hits = g.find_image("queue_btn", 0.55, img=img)
            spots = [hits[0]] if hits else spots
    _cm.backoff_fail("ui:queue_button")
    _save_failure(g, "queue_button", note="the Queue Overview did not open")   # v178
    return [], None


def queue_close(g, sleep):
    """v177: close the Queue Overview, but only when it is really open (ESC on a clear screen is
    refused by the safety guard and only filled the log)."""
    try:
        if what_screen(g) != "queue_panel":
            return
    except Exception:
        pass
    press_key("esc"); sleep(1.0)


def queue_goto_unit(g, sleep, troop_key):
    """v164: tap the troop row (cavalry / infantry / archer / siege) in the Queue Overview.

    The game then jumps to that building and selects it, which is the route the user described.
    Returns True when a row was tapped."""
    try:                                     # v199: the Queue Overview reader (folded sections, scrolling, small windows)
        import queue_manager
        if queue_manager.tap_row(g, sleep, "train", match=lambda r: queue_manager.unit_of(r["name"]) == troop_key):
            log(f"  queue: tapped the {troop_key} row")
            return True
    except Exception as e:
        log(f"  ! queue: unit row via queue_manager failed: {e!r}")
    boxes, img = queue_panel(g, sleep)
    if not boxes:
        return False
    vocab = TROOP_WORDS.get(troop_key, ())
    h, w = img.shape[:2]

    # v166: only rows inside the "Unit Training" section may be tapped. Without this, the
    # RESEARCH row "Long Swordsman Lvl 1" matched "swordsman" and the bot jumped to research.
    def header_y(word):
        for x1, y1, x2, y2, t in boxes:
            if word in (t or "").lower():
                return (y1 + y2) / 2.0
        return None

    top = header_y("unit training")
    bottom = header_y("unit healing") or header_y("building queues")
    for x1, y1, x2, y2, txt in boxes:
        t = (txt or "").lower()
        if not any(v in t for v in vocab):
            continue
        cy = (y1 + y2) / 2.0
        if top is not None and cy < top:
            continue
        if bottom is not None and cy > bottom:
            continue
        if any(bad in t for bad in ("lvl", "level", "queue", "research")):
            continue
        y = (y1 + y2) / 2.0 / h
        g.click_rel(0.10, y); sleep(3.0)
        log(f"  queue: tapped '{txt}' ({troop_key})")
        # v165: the game jumps to the building; close the list so its buttons are visible
        img2 = g.screenshot()
        h2, w2 = img2.shape[:2]
        still = _ocr_boxes(img2[:, :int(0.45 * w2)], "queue_after.png", 1.5)
        if any("queue overview" in t.lower() for *_xy, t in still):
            press_key("esc"); sleep(1.2)
        return True
    log(f"  queue: no {troop_key} row on the panel")
    queue_close(g, sleep)
    return False


def queue_goto(g, sleep, kind, words=None):
    """v153: open ☰ and jump to the row of `kind` (the game selects that building).

    Used for anything that is already running - healing, a building upgrade, research, a
    training queue - where tapping the right row is far more reliable than a city position.
    `words` overrides the vocabulary (e.g. the name of one military building).
    """
    sec = {"build": "build", "res": "research", "heal": "heal"}.get(kind)
    if sec and not words:                    # v199: tap the ROW (Building Queue 1 / Tech Research), never the header
        try:
            import queue_manager
            if queue_manager.tap_row(g, sleep, sec, prefer_idle=(sec == "build")):
                return True
        except Exception as e:
            log(f"  ! queue: {kind} row via queue_manager failed: {e!r}")
    # v166: the same templated panel the training uses (the old fixed spots missed the button)
    boxes, img = queue_panel(g, sleep)
    if not boxes:
        return False
    vocab = words or QUEUE_WORDS.get(kind, (kind,))
    h = img.shape[0]
    for x1, y1, x2, y2, txt in boxes:
        t = _norm_text(txt)
        if t and any(_norm_text(wd) and _norm_text(wd) in t for wd in vocab):
            y = (y1 + y2) / 2.0 / h
            g.click_rel(0.10, y); sleep(3)
            log(f"  queue: jumped to '{txt[:40]}' ({kind})")
            return True
    g.click_rel(0.188, 0.500); sleep(1.5)
    if g.find_image("queue_title", 0.8):
        recover_screen(g)
    return False


def _use_speedups(g, sleep, kind):
    """v153: use speedup ITEMS on the queue that is running (healing / building / research).

    Same rules as fast training: one item per call, speedup items only, and any "spend gems"
    window is refused. When the speedup window is not recognised nothing else is clicked.
    """
    n = _training_speedup(g, sleep, kind, max_items=6)       # v452: up to 6 items a visit (one 15-minute item changed little)
    if n:
        log(f"    {kind}: used {n} speedup item(s)")
    else:
        log(f"    {kind}: no speedup used (window not recognised or nothing running)")
    return n


def heal(g, sleep, speedups=False, use_bag=False):
    """Hospital: press the blue HEAL (resources) - never INSTANT, never gems."""
    from common import close_gem_dialogs
    import control
    hosp = control.CITY.get("hospital", "")
    if hosp.startswith("0/"):
        log("  - heal: no wounded troops")
        return True
    # v167: the queue panel only lists a "Unit Healing" section header, not the hospital, so
    # heal goes straight to the building (found by name) - the same lookup that works for training.
    import queue_manager
    hx = None
    if queue_manager.tap_row(g, sleep, "heal"):          # v197: Queue Overview > Unit Healing -> the hospital
        hx = g.find_image("hex_heal", 0.8)
        if not hx:
            g.click_rel(0.5, 0.5); sleep(2)                 # the camera is on the hospital - select it
            hx = g.find_image("hex_heal", 0.8)
    if not hx:
        pt = find_building(g, sleep, "hospital")
        if not pt:
            log("  ! heal: the hospital was not found in this city")
            recover_screen(g)
            return True
        g.click_rel(*pt); sleep(2)
        hx = g.find_image("hex_heal", 0.8)
    if not hx:
        log("  - heal: the hospital is already healing (or no heal button)")
        if speedups:
            _use_speedups(g, sleep, "healing")
        recover_screen(g); return True
    g.click_rel(*hx[0]); sleep(3)
    if not g.find_image("heal_title", 0.8):
        log("  ! heal: the healing window did not open"); recover_screen(g); return True
    b = g.find_image("btn_heal_blue", 0.8)
    if not b:
        log("  - heal: nothing to heal"); recover_screen(g); return True
    g.click_rel(*b[0]); sleep(3)
    if close_gem_dialogs(g):
        log("  - heal: not enough resources (gem offer refused)" + (" - bag resources not learned yet" if use_bag else ""))
    elif g.find_image("heal_title", 0.8):
        log("  ! heal: the HEAL did not start (resources?)")
    else:
        log("  heal: healing started with resources")
        if speedups:
            _use_speedups(g, sleep, "healing")
    recover_screen(g)
    return True


def build_upgrade(g, sleep, mode="smart", speedups=False, use_bag=False):
    """Free builder → the game's own suggestion from the Queue Overview (Building Queue 1) → blue Upgrade.
    Never INSTANT, never gems. mode 'smart' = City Hall line first (falls back to the game's suggestion)."""
    from common import close_gem_dialogs
    import control
    busy = [q for q in control.CITY.get("queues", []) if q.get("kind") == "build" and not q.get("done")]
    if len(busy) >= 2:
        log("  - build_upgrade: both builders are busy"); return True
    if mode == "smart":                                      # v368: City Hall line first (its requirements too)
        try:
            upgrade_city_hall(g, sleep, speedups=speedups)
            if (control.CITY.get("ch_upgrade") or {}).get("result") == "started":
                return True
        except Exception as e:
            log(f"  ! upgrade_city_hall failed: {e!r}")
    if not queue_goto(g, sleep, "build") and not _queue_card(g, sleep, 0.462):
        log("  ! build_upgrade: the Queue Overview did not open"); recover_screen(g); return True
    import queue_manager as _qm
    spot = None
    for _w in range(4):                                  # v245: the game is slow to move the camera - wait for it
        sleep(2.0)
        img_ = g.screenshot()
        spot = _qm.upgrade_button(g, img_) or _qm.glowing_button(g, img_)
        if spot:
            break
    if spot:
        g.click_rel(*spot); sleep(3)
    else:
        up = g.find_image("hex_upgrade", 0.85)
        if not up:
            log("  - build_upgrade: no free builder / no upgrade button"); _save_failure(g, "build_row", note="no glowing button"); recover_screen(g); return True
        g.click_rel(*up[0]); sleep(3)
    img = g.screenshot()
    h, w = img.shape[:2]
    title = _qm.window_title(g, img) or " ".join(_ocr_lines(img[int(0.285 * h):int(0.32 * h), int(0.3 * w):int(0.7 * w)], "build_title.png", scale=2))
    b = g.find_image("btn_upgrade_blue", 0.8, img=img)
    if not b:                                            # v204: the blue UPGRADE button by its text (never INSTANT)
        hits = [x for x in _ocr_boxes(img[int(0.5 * h):, int(0.5 * w):], "build_btn.png", 1.8)
                if "upgrade" in x[4].lower() and "instant" not in x[4].lower()]
        if hits:
            x1, y1, x2, y2, _t = hits[-1]
            b = [((int(0.5 * w) + (x1 + x2) / 2) / w, (int(0.5 * h) + (y1 + y2) / 2) / h)]
    if not b:
        log(f"  - build_upgrade: '{title}' cannot be upgraded now (requirements?)")
        _save_failure(g, "build_window", note=f"no blue UPGRADE button in '{title}'"); recover_screen(g); return True
    g.click_rel(*b[0]); sleep(3)
    if close_gem_dialogs(g):
        log(f"  - build_upgrade: not enough resources for '{title}' (gem offer refused)"
            + (" - bag resources not learned yet" if use_bag else ""))
    elif g.find_image("btn_upgrade_blue", 0.8):
        log(f"  ! build_upgrade: '{title}' did not start")
    else:
        log(f"  build_upgrade: started - {title}" + ("" if mode == "all" else "  (smart mode uses the game's suggestion for now)"))
        if speedups:
            _use_speedups(g, sleep, "building")
    recover_screen(g)
    return True


# ---------------- v368: City Hall upgrade path (owner) ----------------
# City Hall -> green Upgrade hexagon -> the upgrade window lists requirements ("Wall Lv. 3", "Tavern Lv. 3") with
# a GO button when one is not met. The bot follows GO to that building, upgrades it the same way (it may have
# its own requirement - followed up to 4 deep), and comes back to the City Hall next time. Resources only:
# a gem offer is always refused, INSTANT is never pressed. What each level asked for is kept in
# ch_road_learned.json so the bot learns the whole road from level 2 to 25.
CH_REQ_FILE = "ch_road_learned.json"   # written by the bot, not shipped (updates keep it)


def _upgrade_window(g):
    """Read the open upgrade window: (title, requirement lines, GO buttons [(x, y, line)], UPGRADE button or None)."""
    import queue_manager as _qm
    img = g.screenshot(); h, w = img.shape[:2]
    title = _qm.window_title(g, img) or ""
    boxes = _ocr_boxes(img[int(0.10 * h):int(0.95 * h), int(0.05 * w):int(0.95 * w)], "upg_win.png", 1.6)
    X0, Y0 = int(0.05 * w), int(0.10 * h)
    rows = []
    for b in sorted(boxes, key=lambda b: b[1]):
        if rows and abs(rows[-1][0] - b[1]) < 10:
            rows[-1][1].append(b)
        else:
            rows.append([b[1], [b]])
    lines, gos = [], []
    for y, bs in rows:
        bs = sorted(bs, key=lambda b: b[0])
        txt = " ".join(b[4] for b in bs).strip()
        for b in bs:
            if re.fullmatch(r"\W*go\W*", b[4].strip(), re.I):
                gos.append(((X0 + (b[0] + b[2]) / 2) / w, (Y0 + (b[1] + b[3]) / 2) / h, txt))
        if re.search(r"\blv\.?\s*\d|level\s*\d", txt, re.I) or re.search(r"\d\s*[KMB]?\s*/\s*\d", txt, re.I):   # v616: + 'have / need'
            lines.append(txt)
    up = g.find_image("btn_upgrade_blue", 0.8, img=img)
    up = up[0] if up else None
    if not up:
        hits = [b for b in boxes if re.fullmatch(r"\W*upgrade\W*", b[4].strip(), re.I) and (b[0] + X0) > 0.45 * w]
        if hits:
            b = max(hits, key=lambda b: b[1])
            up = ((X0 + (b[0] + b[2]) / 2) / w, (Y0 + (b[1] + b[3]) / 2) / h)
    return title, lines, gos, up


UPG_LAST = {}        # v616: the last upgrade window - title, depth, the short resources (City Tasks)


def _upg_short(lines):
    """v616: requirement lines 'have / need' whose have < need -> {resource: missing}. The resource of a line is the
    one whose top-bar amount equals 'have' (the window shows the stock you have)."""
    import control, training
    res = dict(control.RESOURCES or {})
    out = {}
    for ln in lines or []:
        for a, b in re.findall(r"([\d][\d,\.]*\s*[KMB]?)\s*/\s*([\d][\d,\.]*\s*[KMB]?)", ln, re.I):
            have, need = training._amount(a), training._amount(b)
            if not have or not need or have >= need:
                continue
            best = None
            for k in ("food", "wood", "stone", "gold"):
                v = res.get(k)
                try:
                    v = float(v)
                except Exception:
                    continue
                if v and abs(v - have) <= max(0.06 * have, 1500) and (best is None or abs(v - have) < best[1]):
                    best = (k, abs(v - have))
            if best:
                out[best[0]] = int(need - have)
    return out


def _press_upgrade_on_selected(g, sleep, who, depth=0):
    """A building is selected (its round buttons show) - open its upgrade window and upgrade, following GO."""
    from common import close_gem_dialogs
    import queue_manager as _qm, control
    spot = None
    for _ in range(3):
        img = g.screenshot()
        spot = _qm.upgrade_button(g, img) or (g.find_image("hex_upgrade", 0.85, img=img) or [None])[0]
        if spot:
            break
        sleep(1.5)
    if not spot:
        log(f"    upgrade: no Upgrade button under {who} (max level, or already upgrading)")
        return "no_button"
    g.click_rel(*spot); sleep(3)
    title, lines, gos, up = _upgrade_window(g)
    log(f"    upgrade window '{title[:40]}': needs {lines[:6]}" + (f" - {len(gos)} not met (GO)" if gos else " - all met"))
    UPG_LAST.clear(); UPG_LAST.update({"title": title, "depth": depth, "lines": lines[:10]})
    try:
        UPG_LAST["short"] = _upg_short(lines)
    except Exception:
        UPG_LAST["short"] = {}
    if "city hall" in title.lower() or who == "City Hall":
        m = re.search(r"(\d{1,2})", title)
        lv = control.CITY.get("city_hall_level")
        try:
            req = load_json(os.path.join(BASE, CH_REQ_FILE), {})
            key = str(int(lv) + 1) if lv else (m.group(1) if m else "?")
            req[key] = {"needs": lines[:8], "seen": time.strftime("%Y-%m-%d %H:%M")}
            save_json(os.path.join(BASE, CH_REQ_FILE), req)
            control.CITY["ch_road"] = req
        except Exception as e:
            log(f"    (could not keep the requirements: {e!r})")
    if gos:
        if depth >= 4:
            log("    upgrade: requirement chain too deep - stopping here")
            return "deep"
        gx, gy, line = gos[0]
        log(f"    upgrade: first the requirement '{line[:50]}' - GO")
        g.click_rel(gx, gy); sleep(4)
        return _press_upgrade_on_selected(g, sleep, line[:40], depth + 1)
    if not up:
        log(f"    ! upgrade: no UPGRADE button in '{title[:40]}'")
        _save_failure(g, "upgrade_window", note=f"{who}: {title}")
        return "no_upgrade"
    g.click_rel(*up); sleep(3)
    if close_gem_dialogs(g):
        log(f"    - upgrade {who}: not enough resources / builders (gem offer refused)")
        return "no_res"
    t2, _l, _g, up2 = _upgrade_window(g)
    if up2 and t2 == title:
        log(f"    ! upgrade {who}: the upgrade did not start (resources? builder busy?)")
        return "not_started"
    log(f"  upgrade: {who} started ({title[:40]})")
    return "started"


def upgrade_city_hall(g, sleep, speedups=False):
    """v368 (owner): upgrade the City Hall - or first whatever it needs (wall, tavern, ...)."""
    import control
    _city_reset(g, sleep)
    spot = find_building(g, sleep, "city_hall")
    if not spot:
        log("  ! upgrade_city_hall: the City Hall was not found")
        recover_screen(g); return True
    res = _press_upgrade_on_selected(g, sleep, "City Hall")
    control.CITY["ch_upgrade"] = {"result": res, "at": time.strftime("%Y-%m-%d %H:%M")}
    if res == "started" and speedups:
        _use_speedups(g, sleep, "building")
    recover_screen(g)
    return True


SMART["upgrade_city_hall"] = upgrade_city_hall


RES_STATE = {"last": "military"}


def research(g, sleep, focus="balanced", speedups=False, use_bag=False):
    """Academy (via Queue Overview → Tech Research): pick a tech that is not at max level and research it."""
    import re, cv2
    from common import close_gem_dialogs, BASE
    import control
    try:                                                     # v446: research is a task of its own - the Queue Overview
        import queue_manager as _qm, time as _t              # reading knows when the Academy is busy
        _r = ((_qm.LAST.get("qm") or {}).get("research") or [None])[0]
        _old = any(q.get("kind") == "res" and not q.get("done") for q in control.CITY.get("queues", []))
        if (_r and _r.get("state") == "busy" and (_r.get("end") or 0) > _t.time()) or _old:
            _left = f" for {int((_r['end'] - _t.time()) / 60)} more minute(s)" if _r and _r.get("end") else ""
            log(f"  - research: the Academy is busy ({(_r or {}).get('job') or 'research'}){_left}")
            if speedups:                                     # v447 (owner): speedups on -> used on the running research too
                try:
                    if _qm.open_panel(g, sleep) is not None and _qm.tap_row(g, sleep, "research"):
                        sleep(3.0)
                        try:
                            cv2.imwrite(os.path.join(BASE, "claude_out", "res_busy_tap.png"), g.screenshot())
                        except Exception:
                            pass
                        _use_speedups(g, sleep, "research")
                    recover_screen(g)
                except Exception as e:
                    log(f"    ! research speedups: {e!r}")
            return True
    except Exception:
        pass
    if not queue_goto(g, sleep, "res") and not _queue_card(g, sleep, 0.585):
        log("  ! research: the Queue Overview did not open"); recover_screen(g); return True
    try:                                                 # v204: row -> Academy selected -> its glowing Research button
        import queue_manager as _qm
        sleep(1.0)
        spot = _qm.glowing_button(g)
        if spot:
            g.click_rel(*spot); sleep(3)
            log(f"    research: academy window '{_qm.window_title(g)[:40]}'")
            cv2.imwrite(os.path.join(BASE, "claude_out", "res_window.png"), g.screenshot())
    except Exception as e:
        log(f"    ! research: glowing button: {e!r}")
    # v441: the Queue row + its glowing button open the game's own suggested technology ("Writing, Level 4 -> 5")
    # with the blue RESEARCH button. The bot used to tap the tree tabs on top of this window and found nothing.
    # Only the blue button is ever pressed - the orange INSTANT one costs gems.
    try:
        img0 = g.screenshot()
        h0, w0 = img0.shape[:2]
        ya, xa = int(0.60 * h0), int(0.58 * w0)
        reg = cv2.cvtColor(img0[ya:int(0.74 * h0), xa:int(0.78 * w0)], cv2.COLOR_BGR2HSV)
        mb = cv2.inRange(reg, (88, 150, 180), (105, 255, 255))
        nb, _lb, stb, ceb = cv2.connectedComponentsWithStats(mb)
        cand = [i for i in range(1, nb) if stb[i][4] > 0.0025 * w0 * h0 and stb[i][2] > 0.06 * w0 and stb[i][3] > 0.04 * h0]
        if cand:
            i = max(cand, key=lambda i: stb[i][4])
            g.click_rel((xa + ceb[i][0]) / w0, (ya + ceb[i][1]) / h0); sleep(3)
            if close_gem_dialogs(g):
                log("  - research: the suggested technology needs more resources (gem offer refused)")
            else:
                log("  research: started the technology the game suggested (blue RESEARCH button)")
                if speedups:
                    _use_speedups(g, sleep, "research")
                recover_screen(g); sleep(1); recover_screen(g)
                return True
            recover_screen(g); sleep(1)
            return True
        else:                                                # v446: no RESEARCH button - a small blue GO means a
            rg = cv2.cvtColor(img0[int(0.64 * h0):int(0.73 * h0), int(0.47 * w0):int(0.62 * w0)], cv2.COLOR_BGR2HSV)   # requirement
            if cv2.inRange(rg, (88, 150, 180), (105, 255, 255)).mean() / 255.0 > 0.08:
                log("  - research: the technology the game suggests needs a building upgraded first (GO) - "
                    "looking for another technology in the tree")
    except Exception as e:
        log(f"    ! research: suggested technology: {e!r}")
    tab = focus
    if focus == "balanced":
        tab = "economy" if RES_STATE["last"] == "military" else "military"
    RES_STATE["last"] = tab
    g.click_rel(0.19, 0.37 if tab == "economy" else 0.461); sleep(2.5)
    for _ in range(6):                                       # scroll to the start of the tree
        _drag(g, 0.30, 0.52, 0.72, 0.52, 0.4); sleep(0.8)
    started = False
    for page in range(10):
        img = g.screenshot()
        h, w = img.shape[:2]
        x0, y0 = int(0.225 * w), int(0.32 * h)
        crop = img[y0:int(0.73 * h), x0:int(0.77 * w)]
        import numpy as _np
        bb, gg, rr = [crop[:, :, i].astype(int) for i in range(3)]
        bm = ((bb > 110) & (rr < 80) & (gg < 150) & (gg > 40)).astype(_np.uint8) * 255
        n_, _l, st_, _c = cv2.connectedComponentsWithStats(bm)
        bars = sorted([tuple(st_[i][:4]) for i in range(1, n_) if st_[i][2] > 30 and 4 <= st_[i][3] <= 20], key=lambda t: (t[1], t[0]))
        parts = []
        for (bx, by, bw, bh) in bars:
            pc = crop[max(0, by - 2):by + bh + 2, max(0, bx - 4):bx + bw + 4]
            pc = cv2.resize(pc, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            pm = _np.where(pc.min(axis=2) > 180, 0, 255).astype(_np.uint8)
            n2, l2, st2, _c2 = cv2.connectedComponentsWithStats(255 - pm)
            for i2 in range(1, n2):                          # drop the bar outline / edges
                x2_, y2_, w2_, h2_, _a2 = st2[i2]
                if x2_ == 0 or y2_ == 0 or x2_ + w2_ >= pm.shape[1] or y2_ + h2_ >= pm.shape[0] or w2_ > 0.5 * pm.shape[1]:
                    pm[l2 == i2] = 255
            pm = cv2.erode(pm, _np.ones((3, 3), _np.uint8))     # thicker digits for the OCR
            parts.append(cv2.copyMakeBorder(pm, 16, 16, 30, 30 + max(0, 400 - pm.shape[1]), cv2.BORDER_CONSTANT, value=255))
        boxes, cands = [], []
        try:                                                 # v441: the levels ("4/10") by the bot's own digit reader
            import bar_digits
            for (bx, by, bw, bh) in bars:
                rd = bar_digits.read_text(crop[max(0, by - 3):by + bh + 3, max(0, bx - 4):bx + bw + 4], 0.70)
                m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", rd[0]) if rd else None
                if m:
                    boxes.append((0, 0, 0, 0, rd[0]))
                    if int(m.group(1)) < int(m.group(2)):
                        cands.append(((x0 + bx + bw / 2) / w, (y0 + by + bh / 2) / h, rd[0]))
        except Exception as e:
            log(f"    (research own level reader failed: {e!r})")
        if parts and not boxes:
            wmax = max(p_.shape[1] for p_ in parts)
            sheet = _np.vstack([cv2.copyMakeBorder(p_, 0, 0, 0, wmax - p_.shape[1], cv2.BORDER_CONSTANT, value=255) for p_ in parts])
            lines = _ocr_lines(cv2.cvtColor(sheet, cv2.COLOR_GRAY2BGR), "res_levels.png", scale=1.5)
            boxes = [(0, 0, 0, 0, t) for t in lines]
            if len(lines) == len(bars):
                for (bx, by, bw, bh), t in zip(bars, lines):
                    m = re.search(r"(\d{1,2})\s*[/|lI\s,.:;]\s*(\d{1,2})", t)
                    if m and int(m.group(1)) < int(m.group(2)):
                        cands.append(((x0 + bx + bw / 2) / w, (y0 + by + bh / 2) / h, f"{m.group(1)}/{m.group(2)}"))
            else:
                log(f"    research: {len(bars)} level bars but {len(lines)} OCR lines: {lines}")
        log(f"    research page {page + 1}: OCR {[x[4] for x in boxes][:16]} -> candidates {[c[2] for c in cands]}")
        for (cx, cy, t) in cands:
            g.click_rel(cx, cy - 0.01); sleep(2.5)           # the node (its level bar)
            img2 = g.screenshot()
            cv2.imwrite(os.path.join(BASE, "claude_out", "res_node_win.png"), img2)
            txt = " ".join(x[4] for x in _ocr_boxes(img2[int(0.28 * h):int(0.75 * h), int(0.23 * w):int(0.77 * w)], "res_node.png", 1.5)).lower()
            log(f"    research node {t}: {txt[:120]}")
            if "maximum" in txt or "require" in txt or "researching" in txt:
                g.click_rel(0.745, 0.299); sleep(1.5)        # X
                continue
            btns = [x for x in _ocr_boxes(img2[int(0.55 * h):int(0.75 * h), int(0.45 * w):int(0.77 * w)], "res_btn.png", 2.0)
                    if "research" in x[4].lower() and "instant" not in x[4].lower()]
            if not btns:
                g.click_rel(0.745, 0.299); sleep(1.5)
                continue
            bx1, by1, bx2, by2, _t = btns[0]
            g.click_rel((int(0.45 * w) + (bx1 + bx2) / 2) / w, (int(0.55 * h) + (by1 + by2) / 2) / h); sleep(3)
            if close_gem_dialogs(g):
                log("  - research: not enough resources (gem offer refused)" + (" - bag resources not learned yet" if use_bag else ""))
                g.click_rel(0.745, 0.299); sleep(1.5)
                continue
            log(f"  research: started a {tab} technology (level {t})")
            started = True
            if speedups:
                _use_speedups(g, sleep, "research")
            break
        if started:
            break
        _drag(g, 0.70, 0.52, 0.30, 0.52, 0.5); sleep(1.2)   # next part of the tree
    if not started:
        cv2.imwrite(os.path.join(BASE, "claude_out", "res_none.png"), g.screenshot())
        log(f"  - research: no {tab} technology could be started")
    recover_screen(g); sleep(1); recover_screen(g)
    return True


SMART["heal"] = heal
SMART["build_upgrade"] = build_upgrade
SMART["research"] = research
SMART["survey_city"] = survey_city
SMART["survey_research"] = survey_research


def barb_probe(g, sleep):
    """Test: search a barbarian, ATTACK, click the last non-gathering army card, save screenshots, close."""
    if _queue_cards(g):
        _barb_close(g, sleep)
    if _in_city(g) or not _on_map(g):
        press_key("space"); sleep(6)
    pos, lvl = _barb_search(g, sleep, 8, 12)
    if not pos:
        log("  barb_probe: no barbarian"); recover_screen(g); return True
    g.click_rel(*pos); sleep(3)
    _barb_shot(g, "bp_1_panel.png")
    cards = _queue_cards(g)
    free = [c for c in cards if not c[2]]
    log(f"  barb_probe: cards {cards}")
    if free:
        g.click_rel(free[-1][0], free[-1][1]); sleep(2)
        _barb_shot(g, "bp_2_card.png")
    _barb_close(g, sleep)
    _barb_shot(g, "bp_3_closed.png")
    return True


SMART["barb_probe"] = barb_probe


# ---------------- v105: mail - read everything, claim all attachments, notify private messages ----------------
MAIL_TABS = {"personal": (0.204, 0.030), "report": (0.290, 0.030), "alliance": (0.376, 0.030), "system": (0.462, 0.030)}


def _tab_badge(img, tab):
    """Red number badge on the top-right of a mail tab."""
    import cv2
    h, w = img.shape[:2]
    x, y = MAIL_TABS[tab]
    box = img[0:int(0.03 * h), int((x + 0.008) * w):int((x + 0.045) * w)]
    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 150, 120), (8, 255, 255)) | cv2.inRange(hsv, (170, 150, 120), (180, 255, 255))
    return cv2.countNonZero(red) > 25


def _mail_is_open(img):
    """Parchment bottom bar of the mail window (tan: R>190, G>150, B 90-140)."""
    h, w = img.shape[:2]
    b, gg, r = img[int(0.95 * h):int(0.98 * h), int(0.42 * w):int(0.56 * w)].reshape(-1, 3).mean(0)
    return r > 185 and gg > 150 and 80 < b < 150 and r > b + 60


def read_mail(g, sleep, personal=True, report=True, alliance=True, system=True, notify_private=True):
    """Mail (M): every chosen tab -> 'Read & Claim All' (green button, bottom left). Private messages are read
    first and sent to the dashboard / Telegram. Nothing is bought; gem windows are answered NO."""
    import hashlib
    from common import close_gem_dialogs
    if _queue_cards(g):
        _barb_close(g, sleep)
    recover_screen(g); sleep(1)
    for _ in range(2):
        press_key("m"); sleep(4)
        if _mail_is_open(g.screenshot()):
            break
        recover_screen(g); sleep(2)
    _barb_shot(g, "mail_open.png")
    if not _mail_is_open(g.screenshot()):
        log("  ! read_mail: the mail window did not open")
        recover_screen(g)
        return True
    img0 = g.screenshot()
    log("    mail badges: " + ", ".join(f"{t} {'yes' if _tab_badge(img0, t) else 'no'}" for t in MAIL_TABS))
    opened = 0
    for tab, on in (("personal", personal), ("report", report), ("alliance", alliance), ("system", system)):
        if not on:
            continue
        img = g.screenshot()
        had = _tab_badge(img, tab)
        g.click_rel(*MAIL_TABS[tab]); sleep(2.5)
        if tab == "personal" and had and notify_private:
            try:
                img = g.screenshot(); h, w = img.shape[:2]
                boxes = _ocr_boxes(img[int(0.09 * h):int(0.93 * h), int(0.18 * w):int(0.39 * w)], "mail_personal.png")
                lines = [b[4] for b in sorted(boxes, key=lambda b: (b[1], b[0])) if len(b[4].strip()) > 1][:8]
                text = " / ".join(lines)[:300]
                key = hashlib.md5(text.encode("utf-8")).hexdigest()
                d = _stats_load()
                if text and d.get("mail_seen") != key:
                    d["mail_seen"] = key
                    notify("mail", "رسالة خاصة جديدة في البريد: " + text, d)
                    _stats_save(d)
            except Exception as e:
                log(f"  ! read_mail: could not read the private mail ({e!r})")
        if not had:
            continue
        g.click_rel(0.182, 0.961); sleep(2.5)                 # Read & Claim All
        c = g.find_image("btn_confirm_blue", 0.8) or g.find_image("btn_confirm_cmd", 0.8)
        if c:
            g.click_rel(*c[0]); sleep(2)
        if close_gem_dialogs(g):
            log("  ! read_mail: a gem window appeared - answered NO")
        opened += 1
        log(f"  read_mail: {tab} - read & claimed all")
    try:
        stat("mail", opened)
    except Exception:
        pass
    g.click_rel(0.821, 0.030); sleep(2)                       # X
    recover_screen(g)
    log(f"  read_mail: {opened} tab(s) with new mail done")
    return True


SMART["read_mail"] = read_mail
SMART["mails"] = read_mail          # v148: the dashboard sends the task named "mails"; it was skipped as unknown


# ---------------- v110: characters - read them all, switch to the one picked in the dashboard ----------------
def _ocr_find(img, words, area=None, avoid=("delete", "unbind", "remove", "erase")):
    """v408: (x, y, text) of the first text containing one of `words` (relative to the whole picture), or None.
    area = (x0, y0, x1, y1) as fractions to read only part of the picture."""
    if img is None or getattr(img, "size", 0) == 0:          # v427: an empty screenshot (game window missing)
        return None
    h, w = img.shape[:2]
    x0, y0, x1, y1 = area or (0, 0, 1, 1)
    sub = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    for bx1, by1, bx2, by2, t in _ocr_boxes(sub, "find.png", 1.8):
        tl = t.lower().strip()
        if not tl or any(b in tl for b in avoid):
            continue
        if any(wd in tl for wd in words):
            return ((x0 * w + (bx1 + bx2) / 2) / w, (y0 * h + (by1 + by2) / 2) / h, t)
    return None


def _cover_check(g):
    import common
    common.cover_check(g)                                # v490: shared with recover_screen


class NoProfile(Exception):
    """v455: the governor profile did not open - the Settings path is abandoned, nothing pressed blind."""


PROFILE_WORDS = ("kill points", "civilization", "achievement", "rankings", "commanders")
# v470: no "governor" / "setting" - the maintenance announcement opens with "Greetings Governor,"
# v458: no "power" / "vip" / "alliance" - shop offers ("ONE STEP AHEAD", "VIP pack") carry those words too
_SETTINGS_OPEN = [False]


def _profile_words_seen(img):
    """v646: the governor profile is taken as open only when TWO of PROFILE_WORDS are on the screen. One word was
    not enough: on 5 Dec (vps-04-c001, W85) the quest 'Land of Civilization' in the city's quest list counted as
    the profile, and the bot pressed the Settings spot (0.244,0.910) on the city."""
    try:
        found = set()
        for *_xy, t in _ocr_boxes(img, "profchk.png", 1.8):
            tl = t.lower()
            for wd in PROFILE_WORDS:
                if wd in tl:
                    found.add(wd)
        return len(found) >= 2
    except Exception:
        return False


def _view_clear_for_tap(g, sleep, tries=2):
    """v704 (vps-04, 7 Dec 17:22, switch to ArchLord): the kingdom's history page was still open (X, BACK, X ...)
    when the governor avatar (0.030, 0.040) was tapped, so the tap fell on that page and the profile 'did not open'
    (14 times since 1 Dec). The avatar is tapped only on the plain city / map view; otherwise the screen is
    recovered up to `tries` more times, and if a window still stays open nothing is tapped."""
    import common as _cm
    for i in range(tries + 1):
        try:
            if _cm.screen_is_clear(g):
                return True
        except Exception:
            return True
        if i < tries:
            recover_screen(g); sleep(2)
    log("  ! profile: a window is still open after recovering - the avatar is not tapped")
    try:
        send_debug_frame("profile_blocked", g.screenshot(), gap=1800)
    except Exception:
        pass
    return False


def _open_characters(g, sleep):
    """Governor profile -> Settings -> Characters (the Account page). v408: Settings and Characters are found by
    their words - on the new vps-01 account the old fixed point for Settings was the Commanders button, so the
    sign-out read the Commanders page. The fixed points stay only as a last resort, each page is checked."""
    recover_screen(g); sleep(1)
    if _queue_cards(g):
        _barb_close(g, sleep)
    for _try in range(2):                                    # v455: the profile must really be open before
        if not _view_clear_for_tap(g, sleep):                # v704: never tap the avatar spot over an open window
            try:
                import brain
                brain.record("warn", "profile: a window stayed open - the avatar was not tapped", task="open_settings", shot=True)
            except Exception:
                pass
            raise NoProfile("a window stayed open - the avatar was not tapped")
        g.click_rel(0.030, 0.040); sleep(3)                  # anything on it is pressed - on a new character the
        img = g.screenshot()                                 # tutorial guide ("Visit the Academy") swallows the tap
        gear = [p for p in (g.find_image("profile_settings", 0.85, img=img, find_all=True) or []) if p[0] < 0.35 and p[1] > 0.7]
        if gear or _profile_words_seen(img):
            break
        log("  profile: the governor profile did not open" + (" - trying once more" if not _try else ""))
        if not _try:
            recover_screen(g); sleep(2)
    else:
        _cover_check(g)                                      # v488: another program in front -> 'game covered'
        log("  ! profile: not open after 2 taps (a tutorial guide may hold the screen) - nothing pressed on the city")
        try:
            import brain
            brain.record("warn", "profile: the governor profile did not open - Settings not pressed", task="open_settings", shot=True)
        except Exception:
            pass
        try:
            captcha_visible(g, force=True)                   # v470: a maintenance / disconnect notice is flagged
        except Exception:                                    # here, so the bot waits it out (bot.netdrop_wait)
            pass
        raise NoProfile("the governor profile did not open")
    _SETTINGS_OPEN[0] = True
    hit = None
    if gear:                                                 # v413: the gear icon (the buttons have no words; on
        hit = (gear[0][0], gear[0][1], "gear icon")          # newer accounts there is one more icon before it)
    else:
        hit = _ocr_find(img, ("setting",), (0.0, 0.70, 1.0, 1.0))
    if hit:
        log(f"  profile: 'Settings' found ({hit[2]}) at {hit[0]:.3f},{hit[1]:.3f}")
        g.click_rel(hit[0], hit[1])
    else:
        log("  profile: the word 'Settings' was not read - using its usual spot")
        try:                                                 # v411: what is on the profile page (texts + picture)
            log("    profile texts: " + " | ".join(t.strip() for *_xy, t in _ocr_boxes(img, "profile.png", 1.6))[:600])
            import brain
            brain.record("warn", "profile: the Settings button was not found by its word", task="open_settings", shot=True)
            sleep(3)                                         # the picture is taken in the background - keep the page
        except Exception:
            pass
        g.click_rel(0.244, 0.910)
    sleep(3)
    img = g.screenshot()
    if _ocr_find(img, ("commanders owned", "commander view")):
        log("  ! profile: that opened the Commanders page, not Settings - going back")
        try:
            _close_settings(g); sleep(2)
        except Exception:
            pass
        return img
    hit = _ocr_find(img, ("characters", "character management", "account"))
    if hit:                                                  # v415: the word is the label UNDER the icon - press
        log(f"  settings: '{hit[2].strip()}' found by its word at {hit[0]:.3f},{hit[1]:.3f} - pressing its icon")
        g.click_rel(hit[0], max(0.05, hit[1] - 0.07))        # the icon above it (a press on the label did nothing)
    else:
        log("  settings: 'Characters' / 'Account' was not read - using its usual spot")
        g.click_rel(0.150, 0.624)
    sleep(3)
    img2 = g.screenshot()
    if hit and not _ocr_find(img2, ("normal characters", "create new character", "kingdom of")):
        log("  settings: still the Settings page - pressing the label itself")
        g.click_rel(hit[0], hit[1]); sleep(3)
        img2 = g.screenshot()
        if not _ocr_find(img2, ("normal characters", "create new character", "kingdom of")):
            try:
                import brain
                brain.record("warn", "settings: the Account / Characters page did not open", task="open_characters", shot=True)
                sleep(3)
            except Exception:
                pass
    return img2


def _char_cards(img):
    """Character cards: [{name, kingdom, kingdom_no, kingdom_name, power, current, x, y, avatar}] from OCR of the
    Account/Characters page. URGENT-03: one card = name line, then '#1234 Kingdom of X', then the power number -
    kingdom and power lines are never taken as names, and split OCR pieces never become extra characters."""
    import cv2, base64, re
    h, w = img.shape[:2]
    x0, y0, x1, y1 = int(0.26 * w), int(0.40 * h), int(0.85 * w), int(0.78 * h)
    boxes = _ocr_boxes(img[y0:y1, x0:x1], "chars.png")
    boxes = [(b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0, b[4].strip()) for b in boxes if b[4].strip()]
    # v535: '#' is sometimes read as a bullet ('•4160 Kingdom of ...') - the second character of the new account
    # was never listed. Any one or two signs may stand before the number; 'Power:' may stand before the power.
    KING = re.compile(r"^[^\w\s]{0,2}\s*(\d{3,5})\s*(?:k[il1]ngd[o0]m\s*[o0][ft]\s*)?([A-Za-z][\w' .-]{2,})$", re.I)
    POWER = re.compile(r"^(?:p\w{3,5}r[.:]?)?#?\s*(\d{1,3}(?:\s*[,.]\s*\d{3})+|\d{4,})$", re.I)
    is_king = lambda t: bool(KING.match(t)) and bool(re.search(r"k[il1]ngd|#|^[^\w\s]", t, re.I))
    is_power = lambda t: bool(POWER.match(t.replace(" ", "")))
    cards = []
    for b in boxes:
        if not is_king(b[4]):
            continue
        m = KING.match(b[4])
        col = [o for o in boxes if abs(o[0] - b[0]) < 0.05 * w and o is not b]
        above = [o for o in col if 0 < b[1] - o[1] < 0.06 * h and not is_king(o[4]) and not is_power(o[4])]
        below = [o for o in col if 0 < o[1] - b[1] < 0.05 * h and is_power(o[4])]
        name = max(above, key=lambda o: o[1])[4] if above else ""
        name = re.sub(r"\s+", "", name) if re.match(r"^\[", name) else name.strip()
        name = re.sub(r"^[*•·+»>~^`'\"|.,:;_-]+\s*", "", name)   # v535: the little sign before a name is not part of it
        if not name or len(re.sub(r"\W", "", name)) < 2:
            continue                                              # no name line above: not a character card
        power = re.sub(r"[^\d]", "", min(below, key=lambda o: o[1])[4]) if below else ""
        power = f"{int(power):,}" if power else ""
        ax, ay = int(b[0] - 0.045 * w), int(b[1] + 0.005 * h)  # (old place: kept for the green "current" tick below)
        r = int(0.03 * w)
        # v486: the portrait was cut 12 px too far left and too high (half blue card, half face). The circle is
        # looked for left of the kingdom line; without one, the measured place is used (0.033 w left, line centre).
        cx, cy, cr = int(b[0] - 0.033 * w), int((b[1] + b[3]) / 2 + 0.004 * h), int(0.024 * w)
        try:
            rx0, ry0 = max(0, cx - int(0.045 * w)), max(0, cy - int(0.06 * h))
            roi = img[ry0:cy + int(0.06 * h), rx0:cx + int(0.03 * w)]
            cc = cv2.HoughCircles(cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 3), cv2.HOUGH_GRADIENT, 1.2, 20,
                                  param1=120, param2=22, minRadius=int(0.019 * w), maxRadius=int(0.028 * w))
            if cc is not None:
                k = min(cc[0], key=lambda k: (k[0] + rx0 - cx) ** 2 + (k[1] + ry0 - cy) ** 2)
                if abs(k[0] + rx0 - cx) < 0.02 * w and abs(k[1] + ry0 - cy) < 0.03 * h:
                    cx, cy, cr = int(k[0] + rx0), int(k[1] + ry0), int(k[2] * 1.2)
        except Exception:
            pass
        crop = img[max(0, cy - cr):cy + cr, max(0, cx - cr):cx + cr]
        av = ""
        if crop.size:
            ok, buf = cv2.imencode(".jpg", cv2.resize(crop, (56, 56)), [cv2.IMWRITE_JPEG_QUALITY, 70])
            av = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else ""
        chk = img[max(0, ay - r):ay + r, max(0, ax - int(1.6 * r)):max(1, ax - r // 2)]
        hsv = cv2.cvtColor(chk, cv2.COLOR_BGR2HSV) if chk.size else None
        current = bool(hsv is not None and cv2.countNonZero(cv2.inRange(hsv, (45, 120, 120), (80, 255, 255))) > 30)
        kname = re.sub(r"\s+", " ", m.group(2)).strip()
        cards.append({"name": name, "kingdom": "#" + m.group(1) + " " + kname, "kingdom_no": m.group(1), "kingdom_name": kname,
                      "power": power, "current": current, "x": round(((b[0] + b[2]) / 2) / w, 4),
                      "y": round(((b[1] + b[3]) / 2) / h, 4), "avatar": av})
    out, seen = [], set()
    for c in cards:                                               # one card per name
        k = re.sub(r"\W", "", c["name"]).lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(c)
    return out

def _close_settings(g):
    """v259: the Settings window X - at (0.880, 0.135) on the 946x532 window (0.226 was the old 4:3 place and
    left the Settings/Characters page open)."""
    try:
        hits = [p for p in (g.find_image("btn_x", 0.75, find_all=True) or []) if p[0] > 0.8 and p[1] < 0.3]
        if hits:
            g.click_rel(*hits[0])
            return
    except Exception:
        pass
    g.click_rel(0.880, 0.135)


CHAR_PURGE_MARK = os.path.join(BASE, "chars_purged_v1.txt")


def purge_characters(why="purge"):
    """URGENT-03: forget every cached character (list, per-character profiles, rotation state, per-character
    history) - they may have been copied from another server. Each server reads its own account again."""
    import json as _j, control
    for k in ("characters", "characters_at", "history_by_char", "profile_char"):
        control.CITY.pop(k, None)
    for fn in ("profiles_by_char.json", "rotation_state.json"):
        try:
            os.remove(os.path.join(BASE, fn))
        except FileNotFoundError:
            pass
        except Exception as e:
            log(f"  ! purge {fn}: {e!r}")
    try:
        sf = os.path.join(BASE, "stats_days.json")
        if os.path.isfile(sf):
            d = _j.load(open(sf, encoding="utf-8"))
            if d.pop("by_char", None) is not None:
                _j.dump(d, open(sf, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as e:
        log(f"  ! purge stats by character: {e!r}")
    _persist_save()
    log(f"Characters cache cleared ({why}) - the character list starts empty until this server reads its own account.")


def purge_characters_once():
    if os.path.isfile(CHAR_PURGE_MARK):
        return
    purge_characters("one-time clean-up of characters copied from other servers")
    try:
        open(CHAR_PURGE_MARK, "w").write("done")
    except Exception:
        pass


CONDUCT_STOP_FILE = os.path.join(BASE, "conduct_stop.json")
_CONDUCT_WORDS = re.compile(r"conduct|c0nduct|behavio|سلوك", re.I)
_CONDUCT_ZONES = (("at risk", "at_risk"), ("risk", "at_risk"), ("question", "questionable"), ("excellent", "excellent"), ("good", "good"))


_DBG_SENT = {}


def send_debug_frame(name, img, gap=10800):
    """v567: a page the bot could not read goes to this server's outbox as <name>.jpg (at most every 3 h per name),
    so the reader can be fixed on the real picture. Sealed like the screen picture."""
    try:
        import cv2, os, time as _tt, control, server_config
        if img is None or _tt.time() - _DBG_SENT.get(name, 0) < gap:
            return
        _DBG_SENT[name] = _tt.time()
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            folder = os.path.dirname(server_config.path("screen"))
            control._gh_put_bytes(f"{folder}/{name}.jpg", control._seal_bytes(buf.tobytes()), f"bot: {name} frame")
    except Exception:
        pass


def read_conduct(g, sleep):
    """URGENT-02: Settings -> the 'Conduct Score' gauge icon -> read the score (0-100), zone and restriction line,
    then close both windows (the Settings page is never left open). Returns the score or None."""
    import control, time as _t
    recover_screen(g); sleep(1)
    if _queue_cards(g):
        _barb_close(g, sleep)
    # v567: the Settings button is found like the sign-out does (gear icon, then its word). On the ArchLord
    # account (vps-04-c001, 4 Dec) Settings stands at 0.186,0.891 - the fixed point 0.244,0.910 missed it and the
    # conduct was never read ("Conduct Score icon not found", labels: '28 KM').
    # v570: the profile must really be open first - a map tile card ('Unoccupied') swallowed the first avatar tap.
    _hit = None
    for _try in range(2):
        g.click_rel(0.030, 0.040); sleep(3)                  # governor avatar -> profile
        try:
            _pimg = g.screenshot()
            _gear = [p for p in (g.find_image("profile_settings", 0.85, img=_pimg, find_all=True) or []) if p[0] < 0.35 and p[1] > 0.7]
            if _gear or _profile_words_seen(_pimg):
                _hit = (_gear[0][0], _gear[0][1], "gear icon") if _gear else _ocr_find(_pimg, ("setting",), (0.0, 0.70, 1.0, 1.0))
                break
        except Exception:
            pass
        log("    conduct: the governor profile did not open" + (" - trying once more" if not _try else ""))
        recover_screen(g); sleep(2)
    else:
        log("  ! conduct: the profile did not open - Settings not pressed")
        return None
    if _hit:
        log(f"    conduct: 'Settings' found ({_hit[2]}) at {_hit[0]:.3f},{_hit[1]:.3f}")
        g.click_rel(_hit[0], _hit[1]); sleep(3)
    else:
        g.click_rel(0.244, 0.910); sleep(3)                  # Settings (the old fixed point - last resort)
    score, zone, restrict, raw = None, "", "", ""
    try:
        img = g.screenshot(); h, w = img.shape[:2]
        x0, y0 = int(0.12 * w), int(0.18 * h)
        boxes = _ocr_boxes(img[y0:int(0.90 * h), x0:int(0.88 * w)], "settings_icons.png")
        lab = [b for b in boxes if _CONDUCT_WORDS.search(b[4] or "")]
        on_button = False
        if not lab:                                          # v328: Settings -> 'Other' tab -> 'Conduct Score' button
            other = [b for b in boxes if re.fullmatch(r"\W*other\W*", (b[4] or "").strip(), re.I)
                     and (b[0] + x0) < 0.35 * w]
            if other:
                b0 = other[0]
                g.click_rel(((b0[0] + b0[2]) / 2 + x0) / w, ((b0[1] + b0[3]) / 2 + y0) / h); sleep(2.5)
                img = g.screenshot()
                boxes = _ocr_boxes(img[y0:int(0.90 * h), x0:int(0.88 * w)], "settings_other.png")
                lab = [b for b in boxes if _CONDUCT_WORDS.search(b[4] or "") and (b[0] + x0) > 0.30 * w]
                on_button = bool(lab)
                log("    conduct: 'Other' tab opened" + (" - 'Conduct Score' button found" if lab else ""))
        if not lab:                                          # v308: more icons below - scroll the page once
            _drag(g, 0.5, 0.75, 0.5, 0.30); sleep(2)
            img = g.screenshot()
            boxes = _ocr_boxes(img[y0:int(0.90 * h), x0:int(0.88 * w)], "settings_icons2.png")
            lab = [b for b in boxes if _CONDUCT_WORDS.search(b[4] or "")]
        if not lab:
            send_debug_frame("dbg_conduct_settings", img)
            log("    ! conduct: the 'Conduct Score' icon was not found on the Settings page (labels: "
                + " | ".join(b[4] for b in boxes)[:200] + ")")
            return None
        b = lab[0]
        cx, cy = (b[0] + b[2]) / 2 + x0, b[1] + y0          # the icon sits right above its label
        if on_button:                                        # v328: a wide button - press its label
            g.click_rel(cx / w, ((b[1] + b[3]) / 2 + y0) / h); sleep(3)
        else:
            g.click_rel(cx / w, max(0.05, cy / h - 0.065)); sleep(3)
        img2 = g.screenshot()
        boxes2 = _ocr_boxes(img2[int(0.12 * h):int(0.90 * h), int(0.15 * w):int(0.85 * w)], "conduct_win.png", scale=2.0)
        raw = " | ".join(x[4] for x in boxes2)[:300]
        log("    conduct OCR: " + raw)
        if not any(_CONDUCT_WORDS.search(x[4] or "") for x in boxes2):
            g.click_rel(cx / w, cy / h); sleep(3)            # tap the label itself
            img2 = g.screenshot()
            boxes2 = _ocr_boxes(img2[int(0.12 * h):int(0.90 * h), int(0.15 * w):int(0.85 * w)], "conduct_win2.png", scale=2.0)
            raw = " | ".join(x[4] for x in boxes2)[:300]
            log("    conduct OCR (2): " + raw)
        # the score: the tallest standalone number 0-100 (gauge ticks 0 / 100 are small, so prefer the tallest box)
        nums = []
        for x in boxes2:
            t = (x[4] or "").strip().replace("O", "0").replace("o", "0")
            if re.fullmatch(r"\d{1,3}", t) and 0 <= int(t) <= 100:
                nums.append((x[3] - x[1], int(t)))
        if nums:
            nums.sort(reverse=True)
            cand = [n for hh, n in nums if hh >= nums[0][0] * 0.8]
            score = next((n for n in cand if n not in (0, 100)), cand[0])
        low = raw.lower()
        # v328: the gauge prints all four zone names, so the zone comes from the score (0-40-60-80-100)
        zone = ("" if score is None else "at_risk" if score < 40 else "questionable" if score < 60
                else "good" if score < 80 else "excellent")
        m = re.search(r"(no restrictions?|restricted[^|]*|restriction[^|]*)", raw, re.I)
        restrict = m.group(1).strip()[:60] if m else ""
    finally:
        # v714 (vps-04, 7-8 Dec): Conduct popup + Settings + profile are three layers; one X here left two of them for
        # the general recovery (X, X, profile X - 12 + 6 times in 6 h). Each layer's own X, top-most first, up to 3.
        closed = False
        try:
            for _ in range(3):
                hits = [p for p in ((g.find_image("btn_x", 0.75, find_all=True) or [])
                                    + (g.find_image("btn_x2", 0.8, find_all=True) or [])) if p[1] < 0.35]
                if not hits:
                    break
                g.click_rel(*sorted(hits, key=lambda p: -p[0])[0]); sleep(2)
                closed = True
        except Exception:
            pass
        if not closed:
            _close_settings(g); sleep(2)
        try:
            from common import profile_panel_open
            if profile_panel_open(g.screenshot()):
                g._click_absolute(0.271, 0.025); sleep(1.5)  # the profile's X (same spot as common.recover_screen)
        except Exception:
            pass
        recover_screen(g)
    if score is None:
        log("    ! conduct: the score could not be read")
        return None
    info = {"score": score, "zone": zone, "restriction": restrict, "read_at": _t.strftime("%Y-%m-%d %H:%M")}
    control.CITY["conduct"] = info
    prof = control.CITY.setdefault("profile", {})
    prof["conduct"] = score
    _persist_save()
    log(f"  conduct: {score}/100 {zone or ''} {restrict or ''}".rstrip())
    return score


def conduct_stopped():
    """True while a Conduct stop holds. v397: a cool-down (the score went DOWN) has an end time and ends by itself;
    the safety stop at the limit (80) has none and holds until the owner resumes or a later reading is above it."""
    if not os.path.isfile(CONDUCT_STOP_FILE):
        return False
    try:
        import time as _t
        until = float((load_json(CONDUCT_STOP_FILE, {}) or {}).get("until") or 0)
        if until and _t.time() >= until:
            conduct_clear("the cool-down is over")
            return False
    except Exception:
        pass
    return True


def conduct_stop(score, limit, why="", hours=0):
    import json as _j, time as _t
    try:
        d = {"score": score, "limit": limit, "at": _t.strftime("%Y-%m-%d %H:%M:%S"), "why": why}
        if hours:
            d["until"] = _t.time() + hours * 3600
            d["until_text"] = _t.strftime("%Y-%m-%d %H:%M", _t.localtime(d["until"]))
        with open(CONDUCT_STOP_FILE, "w", encoding="utf-8") as f:
            _j.dump(d, f)
    except Exception:
        pass


CONDUCT_TREND_FILE = os.path.join(BASE, "conduct_trend.json")


def conduct_char():
    """v614: the character the Conduct readings belong to (each character has its own score)."""
    try:
        import control as _c
        p = _c.CITY.get("profile") or {}
        return str(p.get("name") or p.get("governor") or "").strip() or "_"
    except Exception:
        return "_"


def conduct_tier(v):
    """v614: one 0-100 scale everywhere (bot, status.json, dashboard)."""
    try:
        v = int(v)
    except Exception:
        return "unknown"
    if v >= 100:
        return "healthy_100"
    if v >= 81:
        return "recovering_81_99"
    if v >= 61:
        return "warn_61_80"
    if v >= 41:
        return "critical_below_61"
    return "locked_below_41"


def conduct_trend(score, save=True):
    """v397: remember each Conduct reading; returns (previous score or None, points lost since then).
    v614: kept PER CHARACTER - with several characters on one account, ArchLord's 86 was compared with W85's
    reading. The old single record is used once as the first character's history."""
    import time as _t
    d = load_json(CONDUCT_TREND_FILE, {}) or {}
    ch = conduct_char()
    chars = d.get("chars")
    if not isinstance(chars, dict):
        chars = {"_old": {k: d[k] for k in ("score", "at", "history") if k in d}} if "score" in d else {}
        # the old single record cannot be given to a character safely (it was ArchLord's, the bot is on W85)
    c = chars.get(ch) or {}
    prev = c.get("score")
    try:
        prev = int(prev) if prev is not None else None
    except Exception:
        prev = None
    delta = (score - prev) if prev is not None else 0
    if save:
        hist = (c.get("history") or [])[-59:] + [{"t": _t.strftime("%Y-%m-%d %H:%M"), "score": score}]
        c.update({"score": score, "at": _t.time(), "history": hist, "last_delta": delta})
        if delta < 0:
            c["last_deduction_utc"] = _t.strftime("%Y-%m-%d %H:%M", _t.gmtime())
        elif delta > 0:
            c["last_gain_utc"] = _t.strftime("%Y-%m-%d %H:%M", _t.gmtime())
        chars[ch] = c
        save_json(CONDUCT_TREND_FILE, {"chars": chars, "score": score, "at": _t.time()})
    return prev, (prev - score if prev is not None and score < prev else 0)


def conduct_info():
    """v614: what the dashboard shows for the active character."""
    d = load_json(CONDUCT_TREND_FILE, {}) or {}
    c = ((d.get("chars") or {}).get(conduct_char())) or {}
    g = (load_json(CONDUCT_GUARD_FILE, {}) or {}).get(conduct_char()) or {}
    import time as _t
    hold = float(g.get("field_until") or 0)
    sc = c.get("score")
    # v671: 'score' / 'value' / 'read_at' are what the dashboard shows. Since v614 this record replaced the reading
    # without them, so the dashboard showed no Conduct score at all; a profile read or a restart also dropped it.
    return {"score": sc, "value": sc,
            "read_at": _t.strftime("%Y-%m-%d %H:%M", _t.localtime(float(c["at"]))) if c.get("at") else None,
            "zone": ("" if sc is None else "at_risk" if sc < 40 else "questionable" if sc < 60 else "good" if sc < 80
                     else "excellent"),
            "conduct_score": sc, "last_delta": c.get("last_delta"),
            "last_deduction_utc": c.get("last_deduction_utc"), "last_gain_utc": c.get("last_gain_utc"),
            "penalty_tier": conduct_tier(c.get("score")) if c.get("score") is not None else "unknown",
            "conduct_guard_state": "field_hold" if hold > _t.time() else "normal",
            "field_hold_until_utc": _t.strftime("%Y-%m-%d %H:%M", _t.gmtime(hold)) if hold > _t.time() else None}


def conduct_publish():
    """v671: the active character's last Conduct reading goes to the dashboard in every round (it was lost at each
    restart, character switch and profile read until the next reading, up to 90 minutes later)."""
    try:
        import control
        info = conduct_info()
        if info.get("score") is None:
            return
        control.CITY["conduct"] = info
        control.CITY.setdefault("profile", {})["conduct"] = info["score"]
    except Exception as e:
        log(f"  conduct: not published ({e!r})")


CONDUCT_GUARD_FILE = os.path.join(BASE, "conduct_guard.json")


def conduct_field_hold(hours, why=""):
    """v614: field activities (gathering, barbarians, forts, rallies...) of THIS character wait `hours`."""
    import time as _t
    d = load_json(CONDUCT_GUARD_FILE, {}) or {}
    ch = conduct_char()
    until = max(float((d.get(ch) or {}).get("field_until") or 0), _t.time() + hours * 3600)
    d[ch] = {"field_until": until, "why": why, "at": _t.strftime("%Y-%m-%d %H:%M")}
    save_json(CONDUCT_GUARD_FILE, d)


def conduct_field_held():
    import time as _t
    g = (load_json(CONDUCT_GUARD_FILE, {}) or {}).get(conduct_char()) or {}
    return float(g.get("field_until") or 0) > _t.time()


def conduct_clear(why=""):
    try:
        os.remove(CONDUCT_STOP_FILE)
        log(f"Conduct safety stop cleared ({why}).")
    except FileNotFoundError:
        pass


SMART["read_conduct"] = lambda g, sleep, **_o: (read_conduct(g, sleep), True)[1]


SIGNED_OUT_FILE = os.path.join(BASE, "signed_out.json")


def signed_out():
    """True while the bot signed the game account out and nobody logged in again (the bot does nothing then)."""
    return os.path.isfile(SIGNED_OUT_FILE)


def clear_signed_out(why=""):
    try:
        if os.path.isfile(SIGNED_OUT_FILE):
            os.remove(SIGNED_OUT_FILE)
            log("  sign-out: cleared" + (f" ({why})" if why else "") + " - the bot works again")
            try:
                import control as _c
                _c.private_hold_login()                      # v508 PRIV-01
            except Exception:
                pass
    except Exception:
        pass


def _signout_web(sleep, reason, wait):
    """v416/v541: press Switch Accounts / Sign out in the game's User Center web window (limpcbrowserex.exe),
    then its confirm button if one comes. True when pressed (the account is then signed out)."""
    import json as _j, time as _t
    try:
        import game_login
        got = game_login.press_in_web_window(("log out", "logout", "sign out", "switch account"), wait, "sign_out")
        if not got:
            return False
        sleep(2)
        game_login.press_in_web_window(("confirm", "log out", "logout", "sign out", "ok", "yes"), 6, "sign_out confirm")
        sleep(6)
        with open(SIGNED_OUT_FILE, "w", encoding="utf-8") as f:
            _j.dump({"at": _t.strftime("%Y-%m-%d %H:%M"), "reason": reason}, f)
        log("  sign_out: the account is signed out (account window) - the bot waits until someone logs in again")
        try:
            notify("info", "تم تسجيل الخروج من حساب اللعبة — البوت متوقف حتى تسجّل الدخول من جديد")
        except Exception:
            pass
        return True
    except Exception as e:
        log(f"  ! sign_out: account window: {e!r}")
        return False


def sign_out(g, sleep, reason="dashboard"):
    """v258: sign the game account out (Settings > Account > Sign out / Switch account).
    Read by text only; anything that says Delete / Unbind / Remove is never pressed. Every step is saved as a
    picture in claude_out/signout_*.png. Afterwards the bot stays idle (signed_out.json) until someone logs in
    again - it never logs back in by itself."""
    import json as _j, time as _t
    try:                                                     # v427: no game picture -> stop, nothing is pressed
        _probe = g.screenshot()
    except Exception:
        _probe = None
    if _probe is None or getattr(_probe, "size", 0) == 0:
        log("sign out: the game picture is empty - nothing pressed")
        return "failed: no game picture"
    try:
        img = _open_characters(g, sleep)                    # governor -> Settings -> Account
    except NoProfile:
        return "failed: the governor profile did not open"
    _barb_shot(g, "signout_1_account.png")
    h, w = img.shape[:2]
    BAD = ("delete", "unbind", "remove", "erase")

    def find(words, im):
        for x1, y1, x2, y2, t in _ocr_boxes(im, "signout_ocr.png", 1.6):
            tl = t.lower().strip()
            if any(b in tl for b in BAD):
                continue
            if any(wd in tl for wd in words):
                return ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h, t)
        return None

    log("    sign_out: texts on the first page: " + " | ".join(t.strip() for *_xy, t in _ocr_boxes(img, "signout_ocr.png", 1.6))[:500])
    hit = find(("sign out", "log out", "logout", "signout", "switch account"), img)
    if not hit:                                           # v259: the Account/Characters page has an "Account" button first
        acc = None
        # v534: the page has the word "Account" twice - the section heading in the middle and the button on the
        # left. On 3 Dec the heading was read first, the tap did nothing and the sign-out failed. The button is the
        # one nearest to its measured place.
        cand = [((x1 + x2) / 2 / w, (y1 + y2) / 2 / h) for x1, y1, x2, y2, t in _ocr_boxes(img, "signout_acc.png", 1.6)
                if t.strip().lower() == "account" and 0.24 < (x1 + x2) / 2 / w < 0.50 and 0.22 < (y1 + y2) / 2 / h < 0.45]
        if cand:
            acc = min(cand, key=lambda p: abs(p[0] - 0.335) + abs(p[1] - 0.288))
        g.click_rel(*(acc or (0.358, 0.288))); sleep(3)   # measured 26-11 on the 946x532 window
        # v541: the Account button opens the User Center in the game's own web window (limpcbrowserex.exe), never in
        # the game picture. On 4 Dec the bot first waited 10 s for "Switch Accounts" in the game picture, logged a
        # warning (d57781ad29) and only then found it in the web window - look there first.
        if _signout_web(sleep, reason, 8):
            return "done"
        img = g.screenshot()
        _barb_shot(g, "signout_1b_account.png")
        try:                                              # v418: where did the account centre open?
            import common as _cm, ctypes as _ct
            from ctypes import wintypes as _wt
            seen = []
            def _cb(hw, _):
                if _cm.user32.IsWindowVisible(hw) and not _cm.user32.IsIconic(hw):
                    r = _wt.RECT(); _cm.user32.GetWindowRect(hw, _ct.byref(r))
                    if r.right - r.left >= 200 and r.bottom - r.top >= 150:
                        seen.append(f"{_cm._win_name(hw)} {r.right - r.left}x{r.bottom - r.top}")
                return True
            _cm.user32.EnumWindows(_ct.WINFUNCTYPE(_ct.c_bool, _wt.HWND, _wt.LPARAM)(_cb), 0)
            log("    sign_out: windows after Account: " + " ; ".join(seen[:12]))
            for _i in range(5):                           # v419: the account centre can take a while to load
                sleep(2)
                img = g.screenshot()
                hit = find(("sign out", "log out", "logout", "signout", "switch account"), img)
                if hit:
                    break
            if not hit:
                seen = []
                _cm.user32.EnumWindows(_ct.WINFUNCTYPE(_ct.c_bool, _wt.HWND, _wt.LPARAM)(_cb), 0)
                log("    sign_out: windows 10 s after Account: " + " ; ".join(seen[:12]))
                log("    sign_out: texts 10 s after Account: " + " | ".join(t.strip() for *_xy, t in _ocr_boxes(img, "signout_10s.png", 1.6))[:500])
                import brain
                brain.record("warn", "sign_out: the screen 10 s after pressing Account", task="sign_out_account10", shot=True)
                sleep(3)
        except Exception as e:
            log(f"    sign_out: window list failed ({e!r})")
        hit = find(("sign out", "log out", "logout", "signout", "switch account"), img)
    if not hit:                                           # v416: the Account button opens a web window of its own
        if _signout_web(sleep, reason, 12):
            return "done"
    if not hit:
        log("  ! sign_out: no Sign out / Switch account button on the Account page - nothing done")
        try:                                              # v407: say what WAS on the page, with its picture
            seen = [t.strip() for *_xy, t in _ocr_boxes(img, "signout_acc.png", 1.6) if t.strip()]
            log("    sign_out: texts on this page: " + " | ".join(seen[:30])[:600])
            import brain
            brain.record("warn", "sign_out: no Sign out / Switch account button on the Account page", task="sign_out", shot=True)
        except Exception as e:
            log(f"    sign_out: page report failed ({e!r})")
        _close_settings(g); sleep(1)
        recover_screen(g)
        return "failed: button not found (pictures claude_out/signout_1_account.png, signout_1b_account.png)"
    log(f"  sign_out: pressing '{hit[2]}'")
    g.click_rel(hit[0], hit[1]); sleep(3)
    img2 = g.screenshot()
    _barb_shot(g, "signout_2_after.png")
    words = " ".join(t.lower() for *_xy, t in _ocr_boxes(img2, "signout_ocr2.png", 1.6))
    if any(b in words for b in BAD):
        log("  ! sign_out: the window talks about deleting/unbinding - cancelled, nothing confirmed")
        recover_screen(g)
        return "failed: unexpected window (delete/unbind) - cancelled"
    ok = find(("confirm", "ok", "yes", "sign out", "log out", "switch"), img2)
    if ok and ok[1] > 0.35:
        log(f"  sign_out: confirming '{ok[2]}'")
        g.click_rel(ok[0], ok[1]); sleep(5)
    _barb_shot(g, "signout_3_done.png")
    with open(SIGNED_OUT_FILE, "w", encoding="utf-8") as f:
        _j.dump({"at": _t.strftime("%Y-%m-%d %H:%M"), "reason": reason}, f)
    log("  sign_out: the account is signed out - the bot waits until someone logs in again")
    try:
        notify("info", "تم تسجيل الخروج من حساب اللعبة — البوت متوقف حتى تسجّل الدخول من جديد")
    except Exception:
        pass
    return "done"


SMART["sign_out"] = sign_out


def read_characters(g, sleep):
    """Settings > Account/Characters: read every character and send the list to the dashboard."""
    _SETTINGS_OPEN[0] = False
    try:
        return _read_characters(g, sleep)
    except NoProfile:
        return False
    finally:
        if _SETTINGS_OPEN[0]:                         # v455: only when Settings was really opened (no blind tap)
            _close_settings(g); sleep(1)              # never leave the characters page open


def _read_characters(g, sleep):
    import control, time as _t
    img = _open_characters(g, sleep)
    _barb_shot(g, "chars_page.png")
    cards = _char_cards(img)
    control.CITY["characters"] = cards
    control.CITY["characters_at"] = _t.strftime("%Y-%m-%d %H:%M")
    try:                                              # v308: a picture of the characters page for the dashboard
        import cv2, server_config
        ok, jpg = cv2.imencode(".jpg", img if img is not None else g.screenshot(), [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            dest = server_config.path("screen").rsplit("/", 1)[0] + "/characters.jpg"
            if control._gh_put_bytes(dest, control._seal_bytes(jpg.tobytes()), "bot: characters page"):
                control.CITY["characters_shot"] = {"path": dest, "at": _t.strftime("%Y-%m-%d %H:%M")}
                log("  read_characters: picture of the characters page sent to the dashboard")
    except Exception as e:
        log(f"  ! read_characters: picture not sent ({e!r})")
    if cards:
        _persist_save()
    log(f"  read_characters: {len(cards)} character(s): " + ", ".join(f"{c['name']} ({c['kingdom']}){' *' if c['current'] else ''}" for c in cards))
    _close_settings(g); sleep(2)                      # settings X
    recover_screen(g)
    return True


def _click_yes(g, sleep):
    """'Character Login - Log in as this character?' -> the cyan YES button (right of the red NO)."""
    import cv2
    img = g.screenshot(); h, w = img.shape[:2]
    y0, y1, x0, x1 = int(0.52 * h), int(0.70 * h), int(0.50 * w), int(0.72 * w)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (85, 120, 180), (105, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    b = max(range(1, n), key=lambda k: st[k][4], default=None)
    if b is None or st[b][4] < 1500:
        return False
    g.click_rel((x0 + cen[b][0]) / w, (y0 + cen[b][1]) / h); sleep(3)
    return True


def _match_char(cards, name, kingdom=""):
    """v136: the card for this name - exact/contained first, then a close OCR match (one or two letters off).
    v148: compare cleaned names only. The dashboard stores names like "[96SBArchLord" while the game
    card reads "96SBArchLord"; the bracket used to make every switch fail with 'not found'."""
    import difflib, re as _re

    def clean(s):
        return _re.sub(r"[^0-9a-z\u0600-\u06ff]+", "", (s or "").lower())

    nm = clean(name)                     # "[96SBArchLord" -> "96sbarchlord"
    if not nm:
        return []
    kd = clean((kingdom or "").split()[0]) if (kingdom or "").split() else ""
    pool = [c for c in cards if not kd or kd in clean(c["kingdom"])] or cards
    want = [c for c in pool if nm in clean(c["name"]) or (len(clean(c["name"])) >= 3 and clean(c["name"]) in nm)]
    if not want:
        best = max(pool, key=lambda c: difflib.SequenceMatcher(None, nm, clean(c["name"])).ratio(), default=None)
        if best and difflib.SequenceMatcher(None, nm, clean(best["name"])).ratio() >= 0.7:
            want = [best]
    if not want and kd:                  # v474: the name changed on the card (an alliance tag in front, cut with "...")
        same = [c for c in cards if kd in clean(c["kingdom"])]      # - the only character of that kingdom is the one
        if len(same) == 1:
            log(f"    characters: '{name}' is listed as '{same[0]['name']}' now - matched by its kingdom {kingdom}")
            want = same
    return want


def switch_character(g, sleep, name="", kingdom=""):
    """Switch to the character with this name (and kingdom) - picked in the dashboard."""
    try:                                                    # v309: new character - forget the old resource values
        import control
        control.RESOURCES.clear()
        import queue_manager
        queue_manager.reset_timers()                        # v352: the saved queue timers were the old city's
    except Exception:
        pass
    try:
        img = _open_characters(g, sleep)
    except NoProfile:
        return "failed"
    cards = _char_cards(img)
    want = _match_char(cards, name, kingdom)
    if not want:
        log(f"  ! switch_character: '{name}' not found on the characters page (read: " + ", ".join(x["name"] for x in cards) + ")")
        _barb_shot(g, "chars_notfound.png")
        _close_settings(g); sleep(2); recover_screen(g)
        return "notfound"
    c = want[0]
    if c["current"]:
        _char_alias(c["name"], name)
        log(f"  switch_character: {c['name']} is already the active character")
        _close_settings(g); sleep(2); recover_screen(g)
        return "already"
    g.click_rel(c["x"], c["y"]); sleep(3)
    _barb_shot(g, "chars_confirm.png")
    if not _click_yes(g, sleep):
        log("  ! switch_character: the YES button was not found - nothing switched")
        _close_settings(g); sleep(2); recover_screen(g)
        return "noyes"
    _char_alias(c["name"], name)
    log(f"  switch_character: switching to {c['name']} ({c['kingdom']}) - the game reloads")
    try:
        import common as _cm
        _cm.RELOAD_AT[0] = time.time() + 40                  # v396: a title screen may follow the reload
    except Exception:
        pass
    sleep(40)
    for _ in range(6):
        recover_screen(g); sleep(5)
    return "switched"


def read_characters_auto(g, sleep):
    """v707 (owner, 8 Dec): no automatic reading of the characters page every 12 h. The scheduled activity only
    reads when no list is known yet (new server / after a purge); otherwise the dashboard's «قراءة الشخصيات» button
    reads it on request, and every character switch still confirms the list."""
    import control
    if control.CITY.get("characters"):
        log("  - read_characters: the list is known - read only on request from the dashboard")
        return True
    log("  read_characters: no character list yet - reading it once")
    return read_characters(g, sleep)


SMART["read_characters"] = read_characters_auto
SMART["switch_character"] = switch_character


def _profile_open(img):
    """Governor profile panel: blue panel on the left (x 0.02-0.27, y 0.30-0.55)."""
    h, w = img.shape[:2]
    b, gg, r = img[int(0.30 * h):int(0.55 * h), int(0.03 * w):int(0.26 * w)].reshape(-1, 3).mean(0)
    return b > 110 and b > r + 50


def restore_character(g, sleep, name="ArchLord", steps=40):
    """v111: get back to the main character after an accidental switch - walks through the returning-player
    tutorial (dialogs, glowing targets) until the governor profile opens, then switches character."""
    import cv2, numpy as np
    for i in range(int(steps)):
        img = g.screenshot()
        h, w = img.shape[:2]
        if not _profile_open(img):
            g.click_rel(0.030, 0.040); sleep(3)
            img = g.screenshot()
        if _profile_open(img):
            g.click_rel(0.244, 0.910); sleep(3)
            g.click_rel(0.150, 0.624); sleep(3)
            _barb_shot(g, "rc_chars.png")
            cards = _char_cards(g.screenshot())
            log("  restore_character: cards " + ", ".join(c["name"] for c in cards))
            want = [c for c in cards if name.lower() in c["name"].lower()]
            if want:
                if want[0]["current"]:
                    log("  restore_character: already on " + want[0]["name"])
                else:
                    g.click_rel(want[0]["x"], want[0]["y"]); sleep(3)
                    _barb_shot(g, "rc_confirm.png")
                    _click_yes(g, sleep)
                    log("  restore_character: switching to " + want[0]["name"])
                    sleep(40)
                    for _ in range(6):
                        recover_screen(g); sleep(5)
                _barb_shot(g, "rc_done.png")
                return True
            log("  ! restore_character: character not found on the page")
            _barb_shot(g, "rc_nochar.png")
            return True
        # tutorial step
        img = g.screenshot()
        _barb_shot(g, "rc_step%02d.png" % i)
        hsv0 = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mb = cv2.inRange(hsv0, (92, 150, 200), (110, 255, 255))      # blue CONFIRM / OK button
        mb[: int(0.1 * h)] = 0
        nb, _, sb, cb = cv2.connectedComponentsWithStats(mb)
        bb = max(range(1, nb), key=lambda k: sb[k][4], default=None)
        if bb is not None and sb[bb][4] > 1500 and sb[bb][2] > 0.06 * w:
            g.click_rel(cb[bb][0] / w, cb[bb][1] / h); sleep(3)
            continue
        v = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 2]
        dark = (v < 60).mean()
        bottom = img[int(0.84 * h):int(0.96 * h), int(0.25 * w):int(0.75 * w)].reshape(-1, 3).mean(0)
        if bottom[2] > 200 and bottom[1] > 190:                  # counselor parchment dialog
            g.click_rel(0.78, 0.94); sleep(2)
            continue
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, (18, 120, 200), (35, 255, 255))
        m[: int(0.08 * h)] = 0
        n, _, st, cen = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((5, 5), "uint8")))
        best = max(range(1, n), key=lambda k: st[k][4], default=None)
        if dark > 0.45:
            if best is not None and st[best][4] > 300:
                g.click_rel(cen[best][0] / w, cen[best][1] / h)
            else:
                g.click_rel(0.5, 0.5)
            sleep(2.5)
            continue
        if best is not None and st[best][4] > 600:
            g.click_rel(cen[best][0] / w, cen[best][1] / h); sleep(2.5)
            continue
        g.click_rel(0.5, 0.5); sleep(2)
    log("  ! restore_character: could not reach the profile")
    return True


SMART["restore_character"] = restore_character


# ---------------- v116: governor profile card (name, alliance, power, kill points, VIP, avatar) ----------------
def _ocr_bin(crop, name, thr=150, scale=3.0):
    """OCR light text on a dark/coloured background: threshold -> black text on white, padded."""
    import cv2
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, b = cv2.threshold(gray, thr, 255, cv2.THRESH_BINARY_INV)
    b = cv2.copyMakeBorder(b, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    vb = _ocr_boxes(cv2.cvtColor(b, cv2.COLOR_GRAY2BGR), name, scale=scale)
    return " ".join(x[4] for x in sorted(vb, key=lambda x: x[0]))


def _ocr_sheet(crops, name="sheet.png", thr=150):
    """Several small crops of light text -> one white sheet (dark text, 48 px rows) -> one OCR call.
    Returns the text for each crop (by row order). Windows OCR reads small lone crops badly."""
    import cv2, numpy as np
    rows = []
    for c in crops:
        gray = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
        _, b = cv2.threshold(gray, thr, 255, cv2.THRESH_BINARY_INV)
        f = 48.0 / max(1, b.shape[0])
        rows.append(cv2.resize(b, (max(1, int(b.shape[1] * f)), 48), interpolation=cv2.INTER_CUBIC))
    W = max(r.shape[1] for r in rows) + 80
    sheet = np.full((len(rows) * 90 + 40, W), 255, np.uint8)
    for i, r in enumerate(rows):
        sheet[30 + i * 90:30 + i * 90 + 48, 40:40 + r.shape[1]] = r
    boxes = _ocr_boxes(cv2.cvtColor(sheet, cv2.COLOR_GRAY2BGR), name, scale=1.0)
    out = [""] * len(rows)
    for b in sorted(boxes, key=lambda b: b[0]):
        k = int((((b[1] + b[3]) / 2) - 30) // 90)
        if 0 <= k < len(out):
            out[k] = (out[k] + " " + b[4]).strip()
    return out


# ---------------- v125: tiny digit reader (templates learned from numbers Windows OCR reads correctly) ----------------
DIGITS = {}


def _dig_mask(crop, dark):
    import cv2, numpy as np
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if dark:                                                  # brown text on parchment
        bg = np.percentile(g, 80)
        return (g < bg - 45).astype(np.uint8)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)               # white text on blue
    return ((g > 170) & (hsv[:, :, 1] < 90)).astype(np.uint8)


def _dig_seg(crop, dark=True):
    import cv2, numpy as np
    m = _dig_mask(crop, dark)
    rs = m.sum(1)
    if rs.max() == 0:
        return []
    rows = np.nonzero(rs > 0.4 * rs.max())[0]
    top, base = rows[0], rows[-1]
    Hd = base - top + 1
    body = m[top:base + 1]
    cs = body.sum(0)
    segs, x = [], 0
    while x < len(cs):
        if cs[x] > 0:
            x0 = x
            while x < len(cs) and cs[x] > 0:
                x += 1
            segs.append((x0, x))
        x += 1
    if not segs:
        return []
    tall = [(a, b) for a, b in segs if (body[:, a:b].sum(1) > 0).sum() >= 0.7 * Hd]
    widths = sorted(b - a for a, b in tall)
    med = widths[len(widths) // 2] if widths else Hd * 0.6
    out = []
    for x0, x1 in segs:
        k = int(round((x1 - x0) / med)) if (x1 - x0) > 1.7 * med else 1
        for i in range(k):
            a, b = x0 + (x1 - x0) * i // k, x0 + (x1 - x0) * (i + 1) // k
            part = body[:, a:b]
            r = np.nonzero(part.sum(1))[0]
            if not len(r):
                continue
            if r[-1] - r[0] + 1 >= 0.7 * Hd:
                gl = cv2.GaussianBlur(cv2.resize((part * 255).astype(np.float32), (8, 11), interpolation=cv2.INTER_AREA), (3, 3), 0)
                out.append((a, "d", gl, b - a))
            else:
                out.append((a, ",", None, b - a))
    blk = []
    for it in reversed(out):                                  # right-most block (the number)
        if blk and blk[-1][0] - (it[0] + it[3]) > 0.45 * Hd:
            break
        blk.append(it)
    return [(a, k, g) for a, k, g, _ in reversed(blk)]


def _dig_groups(crop, dark=True):
    """x-ranges of the digit groups between the commas of the right-most number in the crop."""
    import numpy as np
    m = _dig_mask(crop, dark)
    items = _dig_seg(crop, dark)
    if not items:
        return []
    groups, cur = [], []
    for idx, (x, k, _) in enumerate(items):
        if k == ",":
            if cur:
                groups.append(cur); cur = []
        else:
            cur.append(x)
    if cur:
        groups.append(cur)
    cs = m.sum(0)
    out = []
    for gx in groups:
        x0 = gx[0]
        x1 = gx[-1] + 1
        while x1 < len(cs) and cs[x1] > 0:
            x1 += 1
        out.append((max(0, x0 - 1), min(len(cs), x1 + 1)))
    return out


def _ocr_number_groups(crop, dark=True, name="numgroups.png"):
    """Windows OCR misses some long numbers (e.g. 1,141,536,008). Cut the number at its commas and OCR every
    3-digit group on its own row of a white sheet, then join. Returns the digits string or ''."""
    import cv2, numpy as np, re
    gr = _dig_groups(crop, dark)
    if not gr:
        return ""
    m = _dig_mask(crop, dark)
    rows = np.nonzero(m.sum(1))[0]
    y0, y1 = max(0, rows[0] - 2), min(m.shape[0], rows[-1] + 3)
    parts = []
    for a, b in gr:
        gpiece = cv2.cvtColor(crop[y0:y1, a:b], cv2.COLOR_BGR2GRAY).astype(np.float32)
        if not dark:
            gpiece = 255 - gpiece
        lo, hi = np.percentile(gpiece, 5), np.percentile(gpiece, 95)
        piece = np.clip((gpiece - lo) * 255.0 / max(1.0, hi - lo), 0, 255).astype(np.uint8)
        piece = cv2.copyMakeBorder(piece, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=255)
        f = 56.0 / piece.shape[0]
        parts.append(cv2.resize(piece, (max(1, int(piece.shape[1] * f)), 56), interpolation=cv2.INTER_CUBIC))
    W = max(p.shape[1] for p in parts) + 120
    sheet = np.full((len(parts) * 100 + 40, W), 255, np.uint8)
    for i, p in enumerate(parts):
        sheet[30 + i * 100:30 + i * 100 + 56, 60:60 + p.shape[1]] = p
    boxes = _ocr_boxes(cv2.cvtColor(sheet, cv2.COLOR_GRAY2BGR), name, scale=1.0)
    txt = [""] * len(parts)
    for b in boxes:
        k = int((((b[1] + b[3]) / 2) - 30) // 100)
        if 0 <= k < len(txt):
            txt[k] += re.sub(r"[^0-9OoIl|SsBZ]", "", b[4])
    fix = {"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "s": "5", "B": "8", "Z": "2"}
    txt = ["".join(fix.get(c, c) for c in t) for t in txt]
    if any(not t for t in txt):                               # second try: all groups on one line, wide gaps
        W2 = sum(p.shape[1] for p in parts) + 60 * len(parts) + 80
        line = np.full((116, W2), 255, np.uint8)
        x = 40
        for p in parts:
            line[30:86, x:x + p.shape[1]] = p
            x += p.shape[1] + 60
        bx = _ocr_boxes(cv2.cvtColor(line, cv2.COLOR_GRAY2BGR), name.replace(".png", "_line.png"), scale=1.0)
        toks = []
        for b in sorted(bx, key=lambda b: b[0]):
            toks += ["".join(fix.get(c, c) for c in re.sub(r"[^0-9OoIl|SsBZ]", "", t)) for t in b[4].split()]
        toks = [t for t in toks if t]
        if len(toks) == len(parts):
            txt = [t if t else toks[i] for i, t in enumerate(txt)]
    if not txt[0] and len(parts) > 1 and txt[1]:                 # lone leading digit: OCR it glued to group 2
        p0, p1 = parts[0], parts[1]
        glued = np.full((116, p0.shape[1] + p1.shape[1] + 100), 255, np.uint8)
        glued[30:86, 40:40 + p0.shape[1]] = p0
        glued[30:86, 46 + p0.shape[1]:46 + p0.shape[1] + p1.shape[1]] = p1
        bx = _ocr_boxes(cv2.cvtColor(glued, cv2.COLOR_GRAY2BGR), name.replace(".png", "_lead.png"), scale=1.0)
        r = "".join(fix.get(c, c) for c in re.sub(r"[^0-9OoIl|SsBZ]", "", " ".join(b[4] for b in bx)))
        if r.endswith(txt[1]) and 1 <= len(r) - len(txt[1]) <= 3:
            txt[0] = r[:-len(txt[1])]
        else:
            log(f"    lead digit OCR: {r!r}")
    if not txt or any(not t.isdigit() for t in txt) or any(len(t) != 3 for t in txt[1:]) or not (1 <= len(txt[0]) <= 3):
        log(f"    number groups OCR: {txt}")
        return ""
    return "".join(txt)


def _dig_load():
    import numpy as np
    from common import BASE
    if DIGITS:
        return
    try:
        z = np.load(os.path.join(BASE, "digits_tpl.npz"))
        for k in z.files:
            DIGITS[k] = list(z[k])
    except Exception:
        pass


def _dig_save():
    import numpy as np
    from common import BASE
    try:
        np.savez(os.path.join(BASE, "digits_tpl.npz"), **{k: np.array(v) for k, v in DIGITS.items()})
    except Exception:
        pass


def _dig_learn(crop, text, dark=True):
    """Learn digit shapes of the font from a crop whose text OCR read as a clean number."""
    _dig_load()
    ds = [c for c in text if c.isdigit()]
    gl = [g for _, k, g in _dig_seg(crop, dark) if k == "d"]
    if not ds or len(ds) != len(gl):
        return False
    for d, g in zip(ds, gl):
        key = ("D" if dark else "W") + d
        DIGITS.setdefault(key, []).append(g)
        DIGITS[key] = DIGITS[key][-6:]
    _dig_save()
    return True


def _dig_read(crop, dark=True, need=0.5):
    """Read a number with the learned digit shapes. Returns (digits, missing) - missing>0 = unsure."""
    import numpy as np
    _dig_load()
    pre = "D" if dark else "W"
    s, miss = "", 0
    for _, k, g in _dig_seg(crop, dark):
        if k == ",":
            continue
        best, bs = "?", -1.0
        a = g - g.mean()
        for key, gs in DIGITS.items():
            if not key.startswith(pre):
                continue
            for t in gs:
                b = t - t.mean()
                sc = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))
                if sc > bs:
                    best, bs = key[1], sc
        if bs < need:
            miss += 1
        s += best
    return s, miss


KP_ROWS = (0.486, 0.511, 0.537, 0.562, 0.589)
KP_MULT = (0.2, 2, 4, 10, 20)                                   # kill points per kill, T1..T5


def _kp_from_tiers(img):
    """Kill Statistics: OCR every tier's kills and kill points (+ the total) on one clean sheet. A tier's KP is
    trusted when it equals kills x points-per-kill; the total is the sum, cross-checked with the Total line."""
    import cv2, numpy as np, re, itertools
    h, w = img.shape[:2]
    crops = []
    for y in KP_ROWS:
        for x0, x1 in ((0.0595, 0.165), (0.19, 0.300)):
            crops.append(img[int((y - 0.011) * h):int((y + 0.011) * h), int(x0 * w):int(x1 * w)])
    crops.append(img[int(0.603 * h):int(0.625 * h), int(0.19 * w):int(0.300 * w)])
    ps = []
    for c in crops:
        gg = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(np.float32)
        lo, hi = np.percentile(gg, 3), np.percentile(gg, 97)
        pp = np.clip((gg - lo) * 255 / max(1.0, hi - lo), 0, 255).astype(np.uint8)
        ps.append(cv2.resize(pp, None, fx=4, fy=4, interpolation=cv2.INTER_LANCZOS4))
    RH = max(p.shape[0] for p in ps) + 40
    W = max(p.shape[1] for p in ps) + 80
    sheet = np.full((len(ps) * RH + 40, W), 255, np.uint8)
    for i, p in enumerate(ps):
        sheet[20 + i * RH:20 + i * RH + p.shape[0], 40:40 + p.shape[1]] = p
    boxes = _ocr_boxes(cv2.cvtColor(sheet, cv2.COLOR_BGR2GRAY if False else cv2.COLOR_GRAY2BGR), "kp_sheet.png", scale=1.0)
    txt = [""] * len(ps)
    for b in boxes:
        k = int((((b[1] + b[3]) / 2) - 20) // RH)
        if 0 <= k < len(txt):
            txt[k] += " " + b[4]
    fix = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "B": "8", "Z": "2"})
    def num(t):
        t = re.sub(r"(?<=\d)[,\. ](?=\d)", "", t.translate(fix))
        m = re.findall(r"\d{4,}", t)
        return int(max(m, key=len)) if m else None
    def is_clean(t):
        t = t.strip().translate(fix)
        if t.lower().startswith("total"):
            t = t[5:].strip(" :")
        return bool(re.fullmatch(r"\d{1,3}(?:[,\.]\d{3})+|\d{4,}", t))
    vals = [num(t) for t in txt]
    clean = [is_clean(t) for t in txt]
    log("    kill statistics sheet: " + " | ".join(t.strip() for t in txt)[:300])
    if sum(1 for t in txt if re.search(r"\d{3}", t)) < 3:          # v567: most rows empty - keep the picture
        send_debug_frame("dbg_kill_stats", img)
    total = vals[10]
    opts = []
    for i in range(5):
        k, kp = vals[2 * i], vals[2 * i + 1]
        o = []
        calc = int(k * KP_MULT[i]) if k is not None else None
        if kp is not None and calc is not None and abs(kp - calc) <= 1:
            o = [kp]                                             # validated
        elif kp is not None and clean[2 * i + 1] and not (calc is not None and clean[2 * i]):
            o = [kp]
        elif calc is not None and clean[2 * i] and not (kp is not None and clean[2 * i + 1]):
            o = [calc]
        else:
            o = [v for v in (kp, calc) if v is not None]
        opts.append(o or [None])
    if all(len(o) == 1 and o[0] is not None for o in opts):
        sm = sum(o[0] for o in opts)
        if total is None or total == sm or not clean[10]:
            return sm
    if any(o == [None] for o in opts):
        return total if total and total > 0 else None
    sums = {sum(c) for c in itertools.product(*opts)}
    if total in sums:
        return total
    return None


def _stretch_ocr(crop, chan, pct, name):
    """v570: small light letters on a busy background: one channel (min = white text, max = gold text) is
    contrast-stretched from its pct percentile, made dark-on-white and read by the OCR."""
    import cv2
    import numpy as np
    if crop is None or crop.size == 0:
        return ""
    m = (crop.min(axis=2) if chan == "min" else crop.max(axis=2)).astype(np.float32)
    lo, hi = np.percentile(m, pct), np.percentile(m, 99.5)
    if hi - lo < 25:
        return ""
    g2 = np.clip((m - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    g2 = 255 - cv2.resize(g2, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    g2 = cv2.copyMakeBorder(g2, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return " ".join(b[4] for b in _ocr_boxes(cv2.merge([g2, g2, g2]), name, scale=2.0))


def _panel_value(img, yc):
    """v570: the number at the right end of a profile row (Power, Kill Points...) - white digits on the blue panel.
    The strip is contrast-stretched on its whitest channel, made dark-on-white and read by the OCR."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    c = img[max(0, yc - int(0.018 * h)):yc + int(0.018 * h), int(0.12 * w):int(0.285 * w)]
    if c.size == 0:
        return ""
    mn = c.min(axis=2).astype(np.float32)
    lo, hi = np.percentile(mn, 50), np.percentile(mn, 99.5)
    if hi - lo < 25:
        return ""
    g2 = np.clip((mn - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    g2 = 255 - cv2.resize(g2, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    g2 = cv2.copyMakeBorder(g2, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return " ".join(b[4] for b in _ocr_boxes(cv2.merge([g2, g2, g2]), "pv0.png", scale=2.0))


def _kp_popup(g, sleep):
    """Kill Points (i) next to the label -> 'Kill Statistics' (dark text on parchment) -> 'Total: N'."""
    import re
    g.click_rel(0.078, 0.413); sleep(2.5)
    try:
        img = g.screenshot(); h, w = img.shape[:2]
        boxes = _ocr_boxes(img[int(0.42 * h):int(0.645 * h), int(0.03 * w):int(0.315 * w)], "kp_stats.png", scale=2.0)
        txt = [b[4] for b in sorted(boxes, key=lambda b: (b[1], b[0]))]
        try:
            v = _kp_from_tiers(img)
        except Exception as e:
            v = None
            log(f"    ! kill statistics sheet failed: {e!r}")
        if v:
            log(f"    KP from kill statistics: {v:,}")
            return v
        # learn the font from tier values OCR read cleanly (e.g. 225,951,220), then read the Total by shape
        ox, oy = int(0.03 * w), int(0.42 * h)
        for b in boxes:
            t = b[4].strip().replace(".", ",")
            if re.fullmatch(r"\d{1,3}(,\d{3})+", t):
                _dig_learn(img[oy + int(b[1]) - 2:oy + int(b[3]) + 3, ox + int(b[0]) - 3:ox + int(b[2]) + 3], t, dark=True)
        tot = img[int(0.597 * h):int(0.630 * h), int(0.15 * w):int(0.305 * w)]
        grp = _ocr_number_groups(tot, dark=True, name="kp_groups.png")
        if grp:
            log(f"    KP total by comma groups: {grp}")
            return int(grp)
        digs, miss = _dig_read(tot, dark=True)
        log(f"    KP total by digit shapes: {digs} (unsure {miss}); known digits: {''.join(sorted(k[1] for k in DIGITS if k[0] == 'D'))}")
        if digs and miss == 0 and digs.isdigit() and len(digs) >= 4:
            return int(digs)
        joined = " ".join(txt)
        k = joined.lower().rfind("total")
        if k >= 0:
            m = re.search(r"\b(\d{1,3}(?:[,\.]\d{3}){2,})\b", joined[k:])
            if m:
                return int(re.sub(r"[^\d]", "", m.group(1)))
        for nm, crop, sc in (("kp_total3", img[int(0.597 * h):int(0.630 * h), int(0.15 * w):int(0.305 * w)], 3.0),
                             ("kp_total2", img[int(0.590 * h):int(0.635 * h), int(0.03 * w):int(0.31 * w)], 2.0)):
            t2 = " ".join(b[4] for b in sorted(_ocr_boxes(crop, nm + ".png", scale=sc), key=lambda b: b[0]))
            m = re.search(r"\b(\d{1,3}(?:[,\.]\d{3}){2,})\b", t2)
            if m:
                return int(re.sub(r"[^\d]", "", m.group(1)))
            txt.append(nm + ":" + t2)
        log("    kill statistics OCR: " + " | ".join(txt)[:200])
        return None
    finally:
        g.click_rel(0.15, 0.80); sleep(1.5)                  # close the popup (blank part of the profile panel)


def _ap_bar_crop(img):
    """The 'Action Points  1,500/1,500' numbers on the open profile: the strip right above the long green bar
    (owner: the green line marked with the green bottle). Returns the BGR crop or None."""
    import cv2, numpy as np
    h, w = img.shape[:2]
    reg = img[int(0.15 * h):int(0.60 * h), :int(0.32 * w)]
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (40, 140, 140), (78, 255, 255))
    best = None
    for y in range(m.shape[0]):
        xs = np.where(m[y] > 0)[0]
        if len(xs) >= 0.10 * w and (best is None or len(xs) > best[1]):
            best = (y, len(xs), int(xs.min()), int(xs.max()))
    if not best:
        return None
    y, _, x0, x1 = best
    y += int(0.15 * h)
    # v432: the numbers sit directly on the bar - the first crop ended 4 px above it and cut them in half
    top, bot = max(0, y - int(0.036 * h)), max(1, y - 1)
    return img[top:bot, x0 + int((x1 - x0) * 0.40):min(w, x1 + 2)]


def read_action_points(g, sleep, why=""):
    """v422 (owner): open the governor profile, read the action points over the green bar, close it.
    Run before every fort rally and every barbarian attack. Returns (cur, max) or None; saved for the dashboard."""
    import re, control, time as _t
    try:
        recover_screen(g); sleep(0.8)
        g.click_rel(0.030, 0.040); sleep(3)
        img = g.screenshot()
        if not _profile_open(img):
            log("    action points: the profile did not open - not read")
            recover_screen(g)
            return None
        apv = _ap_own(img)
        crop = _ap_bar_crop(img) if not apv else None
        if crop is not None and crop.size:
            for txt in (_ocr_bin(crop, "ap_bin.png", thr=170, scale=4.0),
                        " ".join(b[4] for b in _ocr_boxes_uncached(crop, "ap_gray.png", 4.0))):
                t = (txt or "").replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1")
                m = re.search(r"(\d[\d,\.]*)\s*/\s*(\d[\d,\.]*)", t)
                if m:
                    cur, mx = int(re.sub(r"\D", "", m.group(1))), int(re.sub(r"\D", "", m.group(2)))
                    if 500 <= mx <= 5000 and 0 <= cur <= mx:
                        apv = (cur, mx)
                        break
        if not apv:
            apv = _read_ap_ratio(img)
        g.click_rel(0.271, 0.025); sleep(1.5)                 # X of the profile
        recover_screen(g)
        if apv:
            control.CITY["ap"] = {"cur": apv[0], "max": apv[1], "read_at": _t.strftime("%Y-%m-%d %H:%M")}
            log(f"    action points: {apv[0]:,}/{apv[1]:,}" + (f" (before {why})" if why else ""))
        else:
            log("    action points: the number over the green bar was not readable")
        return apv
    except Exception as e:
        log(f"    (action points read failed: {e!r})")
        try:
            recover_screen(g)
        except Exception:
            pass
        return None


def _ap_own(img):
    """v430: action points by the bot's own digit reader (numbers over the green bar). -> (cur, max) or None"""
    try:
        import bar_digits
        crop = _ap_bar_crop(img)
        if crop is None or not crop.size:
            log("    action points: green bar not found on the profile")
            return None
        try:
            import cv2
            cv2.imwrite(os.path.join(BASE, "claude_out", "ap_crop.png"), crop)
        except Exception:
            pass
        r = bar_digits.read_text(crop, 0.55)
        if not r or "/" not in r[0]:
            log(f"    action points: own reader got {r!r}")
            return None
        cur, mx = (int(x) for x in r[0].split("/")[:2])
        ok = 500 <= mx <= 5000 and mx % 50 == 0 and 0 <= cur <= mx
        if not ok:
            log(f"    action points: own reader got {r[0]} (score {r[1]:.2f}) - not plausible")
        return (cur, mx) if ok else None
    except Exception as e:
        log(f"    (action points own reader failed: {e!r})")
        return None


def _read_ap_ratio(img):
    """UX-01: find "Action Points ... 1,234/1,500" on the open governor profile. Returns (cur, max) or None.
    Reads the left half of the profile window; only a sane ratio (cur <= max, max 1000..3000) is accepted."""
    import re
    h, w = img.shape[:2]
    boxes = _ocr_boxes(img[int(0.10 * h):int(0.75 * h), int(0.02 * w):int(0.55 * w)], "profile_ap.png")
    rows = []
    for b in sorted(boxes, key=lambda b: b[1]):
        if rows and abs(rows[-1][0] - b[1]) < 8:
            rows[-1][1].append(b)
        else:
            rows.append([b[1], [b]])
    lines = [" ".join(x[4] for x in sorted(r[1], key=lambda x: x[0])) for r in rows]
    for i, ln in enumerate(lines):
        if "action" not in ln.lower().replace(" ", ""):
            continue
        for t in lines[i:i + 3]:
            m = re.search(r"(\d[\d,\.]*)\s*/\s*(\d[\d,\.]*)", t.replace("O", "0").replace("o", "0"))
            if m:
                cur, mx = int(re.sub(r"\D", "", m.group(1))), int(re.sub(r"\D", "", m.group(2)))
                if 1000 <= mx <= 3000 and 0 <= cur <= mx:
                    return cur, mx
    return None


_GOV_NOISE = re.compile(r"gov[ae]rn|g[o0]vern|\bid\b|\(id|id[:;,.]|\d{6,}", re.I)


def _is_gov_header(t):
    """'Governor (ID: 194813507)' as OCR returns it ('Governor ,ID; 194813507)', 'Gmvernor (1D 1948...')."""
    low = t.lower()
    return bool(re.search(r"\d{7,}", t)) and bool(re.search(r"g[o0m]v|gov|vern|\bi[dD1]\b|id[:;,.]", low))


def _clean_gov_name(t):
    """A governor name from one OCR line, or '' when the line is the header, a label or noise."""
    nm = re.sub(r"^[^\w\[\u0600-\u06FF]+", "", str(t or "")).split("(")[0].strip()
    nm = re.sub(r"\s{2,}", " ", nm)
    if not nm or _GOV_NOISE.search(nm):
        return ""
    if re.match(r"(?i)^(civ|civilization|alliance|all[il1]ance|power|kill|ki11|vip)\b", nm):
        return ""
    return nm[:32] if len(re.sub(r"\W", "", nm)) >= 2 else ""


def read_profile(g, sleep):
    """Open the governor profile (avatar top-left), OCR name / alliance / power / kill points, crop the portrait,
    read VIP from the top bar. Sends everything to the dashboard (control.CITY['profile'])."""
    import cv2, base64, re, control, time as _t
    recover_screen(g); sleep(1)
    if _queue_cards(g):
        _barb_close(g, sleep)
    img0 = g.screenshot(); h, w = img0.shape[:2]
    vip = ""
    try:
        vt = ""
        for nm, crop in (("wide3", img0[int(0.025 * h):int(0.07 * h), int(0.04 * w):int(0.14 * w)]),
                         ("tight", img0[int(0.033 * h):int(0.062 * h), int(0.07 * w):int(0.115 * w)])):
            vt = " ".join(b[4] for b in _ocr_boxes(crop, "vip_%s.png" % nm, scale=3.0))
            if not re.search(r"\d|S", vt):
                vt = _ocr_bin(crop, "vipb_%s.png" % nm, thr=120, scale=3.0)
            log(f"    VIP OCR {nm}: {vt!r}")
            if nm == "tight" and not vt.strip():
                send_debug_frame("dbg_vip_top", img0)
            if re.search(r"VIP|V1P|\d", vt.upper()):
                break
        vt = vt.upper()
        if not re.search(r"\d", vt):
            vb = _ocr_boxes(img0[int(0.033 * h):int(0.062 * h), int(0.07 * w):int(0.115 * w)], "vip2.png", scale=3.0)
            vt = " ".join(b[4] for b in vb).upper()
        if not re.search(r"\d", vt):                        # v570: 'VIP 15' in small gold letters on the dark badge
            vt = _stretch_ocr(img0[int(0.045 * h):int(0.073 * h), int(0.068 * w):int(0.105 * w)], "max", 40, "vip3.png").upper()
            log(f"    VIP OCR stretched: {vt!r}")
        vt = re.sub(r"VIP", " VIP ", vt)
        vt = "".join({"O": "0", "S": "5", "I": "1", "L": "1", "|": "1", "B": "8"}.get(c, c) if i > vt.find("VIP") + 2 else c for i, c in enumerate(vt))
        m = re.search(r"VIP\s*(\d{1,2})", vt) or re.search(r"(\d{1,2})\s*$", vt)
        vip = m.group(1) if m else ""
    except Exception:
        pass
    g.click_rel(0.030, 0.040); sleep(3)
    img = g.screenshot()
    try:
        from common import profile_panel_open
        _panel_layout = bool(profile_panel_open(img))
    except Exception:
        _panel_layout = True                                 # unsure -> no blind taps on the profile
    prof = {"read_at": _t.strftime("%Y-%m-%d %H:%M")}
    try:
        if not _profile_open(img):
            log("  ! read_profile: the profile did not open")
            return True
        # v363: the profile now lists Power / Kill Points / Acclaim below Alliance - the old crop (to 0.49) cut them off
        boxes = _ocr_boxes(img[int(0.26 * h):int(0.64 * h), int(0.02 * w):int(0.28 * w)], "profile.png")
        rows = []
        for b in sorted(boxes, key=lambda b: b[1]):
            if rows and abs(rows[-1][0] - b[1]) < 6:
                rows[-1][1].append(b)
            else:
                rows.append([b[1], [b]])
        lines = [" ".join(x[4] for x in sorted(r[1], key=lambda x: x[0])).strip() for r in rows]
        log("    profile OCR: " + " | ".join(lines)[:300])
        def num(t):
            m = re.search(r"([\d][\d,\.]{3,})", t)
            return int(re.sub(r"[^\d]", "", m.group(1))) if m else None
        rowy = [r[0] for r in rows]
        def val_at(k):
            """The value of label row k: several OCR variants of the row strip; first with 3+ digits wins."""
            y = int(rowy[k]) + int(0.26 * h)
            strip = img[max(0, y - 5):y + int(0.032 * h), int(0.02 * w):int(0.28 * w)]
            val = img[max(0, y - 5):y + int(0.032 * h), int(0.12 * w):int(0.28 * w)]
            tries = []
            def _own():
                # v585: the white bold number at the right of the row, read by the bot's own digit reader - the
                # Windows OCR read the labels but none of the values (Power / Kill Points empty on the side panel)
                import bar_digits
                c = img[max(0, y - 5):y + int(0.032 * h), int(0.165 * w):int(0.272 * w)]
                best = None
                for th in (150, 160, 170, 180, 140):
                    r = bar_digits.read_text(c, 0.5, th)
                    if r and "/" not in r[0] and len(r[0]) >= 4 and (best is None or r[1] > best[1]):
                        best = r
                return best[0] if best else ""
            for nm, fn in (("digits", _own),
                           ("panel", lambda: _panel_value(img, y + int(0.012 * h))),
                           ("strip3", lambda: " ".join(b[4] for b in _ocr_boxes(strip, "pv1.png", scale=3.0))),
                           ("stripbin", lambda: _ocr_bin(strip, "pv2.png", thr=170, scale=2.0)),
                           ("val4", lambda: " ".join(b[4] for b in _ocr_boxes(val, "pv3.png", scale=4.0))),
                           ("sheet", lambda: _ocr_sheet([strip, val], "pv4.png", thr=170)[1])):
                try:
                    t = fn()
                except Exception as e:
                    t = f"err {e!r}"
                tries.append(f"{nm}={t!r}")
                if re.search(r"\d{3}", t.split("Points")[-1]):
                    log("    value OCR: " + "; ".join(tries)[:200])
                    return t.split("Points")[-1]
            log("    value OCR failed: " + "; ".join(tries)[:200])
            send_debug_frame("dbg_profile_page", img)
            return ""
        def upfix(t):
            return " ".join(wd.replace("l", "L") if sum(c.isupper() for c in wd) >= len(wd) - 2 else wd for wd in t.split())
        # URGENT-01: the name is the first real line AFTER the "Governor (ID: 123...)" header - never the header itself
        hdr = next((k for k, t in enumerate(lines) if _is_gov_header(t)), None)
        if hdr is not None:
            m = re.search(r"(\d{7,})", lines[hdr])
            if m:
                prof["gid"] = m.group(1)
            for t in lines[hdr + 1:hdr + 3]:
                nm = _clean_gov_name(t)
                if nm:
                    prof["name"] = nm
                    break
        for i, ln in enumerate(lines):
            low = ln.lower().replace(" ", "")
            if hdr is None and "name" not in prof and (i == 1 or (i > 0 and lines[i - 1].lower()[:3] in ("gov", "gmo", "gme", "gav"))):
                nm = _clean_gov_name(ln)
                if nm:
                    prof["name"] = nm
            if low.startswith("civ"):
                prof["civ"] = ln.split(" ", 1)[1].strip() if " " in ln else ""
            elif low.startswith("all"):
                al = ln.split(" ", 1)[1].strip() if " " in ln else ""
                m = re.match(r"\[\s*([0-9A-Za-z]{2,4}?)\s*[\]Il1|]\s*(.+)", al)
                if m:
                    prof["tag"], prof["alliance"] = m.group(1), upfix(m.group(2).strip())
                else:
                    prof["tag"], prof["alliance"] = "", upfix(al)
            elif "power" not in prof and (low.startswith(("po", "pc", "p0", "pw")) or
                                          (low[:1] == "p" and re.search(r"[vwn]er", low[:7]))):   # v385: OCR 'Pcnver
                m0 = re.search(r"(\d{1,3}(?:[,.]\d{3})+|\d+)\s*$", ln)     # v363: small accounts (4,287) too
                prof["power"] = num(ln) or (int(re.sub(r"\D", "", m0.group(1))) if m0 else None) or num(val_at(i))
            elif low.startswith("kil") or low.startswith("ki11"):
                # v570: the value is read on the row first. The Kill Statistics popup is opened only on the old
                # full-screen profile: on the side-panel profile (vps-04-c001, 4 Dec) its fixed point 0.078,0.413
                # is the governor NAME, which opens 'Edit Nickname' (500 gems) - never tapped there.
                prof["kp"] = num(ln) or num(val_at(i)) or (None if _panel_layout else _kp_popup(g, sleep))
            if "gid" not in prof:
                m = re.search(r"(\d{7,})", ln)
                if m and i <= 2:
                    prof["gid"] = m.group(1)
        try:                                             # UX-01: action points "cur / max" for the dashboard AP card
            apv = _ap_own(img) or _read_ap_ratio(img)        # v430: own digit reader first
            if apv:
                control.CITY["ap"] = {"cur": apv[0], "max": apv[1], "read_at": prof["read_at"]}
                log(f"    action points: {apv[0]}/{apv[1]}")
        except Exception as e:
            log(f"    action points OCR failed: {e!r}")
        ap = img[int(0.02 * h):int(0.15 * h), int(0.095 * w):int(0.19 * w)]
        ok, buf = cv2.imencode(".jpg", cv2.resize(ap, (96, 96)), [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            prof["avatar"] = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
        if vip:
            prof["vip"] = vip
        old = control.CITY.get("profile") or {}
        if not prof.get("name"):                          # URGENT-01: keep the last good name rather than show OCR noise
            if old.get("name") and _clean_gov_name(old["name"]):
                prof["name"] = old["name"]
            log("    ! profile: the governor name could not be read this time" + (" - kept the last one" if prof.get("name") else ""))
        same = not old.get("gid") or not prof.get("gid") or str(old.get("gid")) == str(prof.get("gid"))
        for k in ("ch", "conduct", "vip", "kp", "power", "gid"):
            if same and old.get(k) and not prof.get(k):         # v363: never another account's power/KP
                prof[k] = old[k]
        control.CITY["profile"] = prof
        try:
            control.private_release(prof, log)               # v508 PRIV-01: same account -> shown again; new -> clean start
        except Exception as e:
            log(f"    ! privacy release: {e!r}")
        _persist_save()
        log(f"  read_profile: {prof.get('name', '?')} [{prof.get('tag', '')}] power {prof.get('power')} KP {prof.get('kp')} VIP {vip}")
    finally:
        g.click_rel(0.271, 0.019); sleep(2)                  # profile X
        recover_screen(g)
    return True


SMART["read_profile"] = read_profile


# ---------------- v130: armies out (marches) for the dashboard ----------------
MARCH_Y0, MARCH_DY = 0.158, 0.0537          # right army column on the map (zoomed-in view)


_MI_CACHE = {"id": None, "v": None}


def _march_icons(img):
    """v374: the small round status icon at the lower right of every army card (blue tent = standby/camped,
    green = gathering, yellow = returning, red = attacking), found where it really is. The fixed card spacing
    (0.0537) no longer matched the column (icons now ~0.074 apart) and the gold frames of legendary commanders
    were read as 'returning' (29 Nov: 2 camped armies shown as returning). -> [(y, status)] top to bottom."""
    import cv2
    if _MI_CACHE["id"] == id(img):
        return _MI_CACHE["v"]
    h, w = img.shape[:2]
    x0, x1 = int(0.975 * w), int(0.993 * w)
    hsv = cv2.cvtColor(img[int(0.17 * h):int(0.80 * h), x0:x1], cv2.COLOR_BGR2HSV)
    kinds = (("standby", (86, 140, 120), (118, 255, 255)), ("gather", (40, 110, 110), (80, 255, 255)),
             ("return", (15, 140, 170), (32, 255, 255)), ("attack", (0, 150, 130), (7, 255, 255)))
    found = []
    for name, lo, hi in kinds:
        n, _, st, _ = cv2.connectedComponentsWithStats(cv2.inRange(hsv, lo, hi))
        for i in range(1, n):
            x, y, ww, hh, a = st[i]
            if 5 <= ww <= 16 and 5 <= hh <= 16 and a >= 18 and 0.5 <= ww / max(1, hh) <= 2:
                found.append(((y + hh / 2) / h + 0.17, name))
    found.sort()
    # v385: keep the regular card grid with the most icons (a green bit of a portrait is not on it)
    best = []
    ys = [y for y, _ in found]
    for a in range(len(found)):
        for b in range(a + 1, len(found)):
            dy = ys[b] - ys[a]
            if not 0.045 < dy < 0.11:
                continue
            for k0 in (1, 2, 3):
                step = dy / k0
                if step < 0.045:
                    break
                grid = {}
                for y, n in found:
                    q = (y - ys[a]) / step
                    if q > -0.2 and abs(q - round(q)) * step < 0.012:
                        kk = int(round(q))
                        if kk not in grid or (grid[kk][1] == "return" and n != "return"):
                            grid[kk] = (y, n)
                if len(grid) > len(best):
                    best = [grid[k] for k in sorted(grid)]
    if best and len(best) >= 2:
        out = best
    else:
        out = []
        for y, name in found:
            if out and y - out[-1][0] < 0.035:
                continue
            out.append((y, name))
    _MI_CACHE.update(id=id(img), v=out)
    return out


def _march_status(img, k):
    import cv2
    try:
        icons = _march_icons(img)
        if len(icons) >= 2 or (icons and k == 0):
            return icons[k][1] if k < len(icons) else "march"
    except Exception:
        pass
    h, w = img.shape[:2]
    cy = MARCH_Y0 + MARCH_DY * k
    box = cv2.cvtColor(img[int((cy + 0.010) * h):int((cy + 0.036) * h), int(0.974 * w):int(0.993 * w)], cv2.COLOR_BGR2HSV)
    cnt = lambda lo, hi: cv2.countNonZero(cv2.inRange(box, lo, hi))
    c = {"gather": cnt((40, 110, 110), (85, 255, 255)), "standby": cnt((92, 120, 120), (128, 255, 255)),
         "return": cnt((12, 120, 150), (32, 255, 255)),
         "attack": cnt((0, 140, 120), (8, 255, 255)) + cnt((170, 140, 120), (180, 255, 255))}
    k2 = max(c, key=c.get)
    return k2 if c[k2] > 12 else "march"


def _march_count(img):
    import re
    h, w = img.shape[:2]
    crop = img[int(0.100 * h):int(0.130 * h), int(0.930 * w):int(0.995 * w)]
    t = _ocr_words(crop, "march_n.png", light=True, thr=170)
    if not re.search(r"\d\s*/\s*\d", t):
        t = _ocr_sheet([crop], "march_n2.png", thr=170)[0]
    log(f"    marches counter OCR: {t!r}")
    m = re.search(r"(\d)\s*/\s*(\d)", t)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def _ocr_words(crop, name, light=True, thr=None):
    """Windows OCR drops some tokens like '423,088/945,000' or 'Y:608' inside a line. Split the line into words
    (by blank columns), put every word on its own row of a big white sheet and OCR that. Returns words joined."""
    import cv2, numpy as np
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if light:
        m = g > (thr or 170)
    else:
        m = g < (np.percentile(g, 80) - (thr or 45))
    cols = m.sum(0)
    rows = np.nonzero(m.sum(1) > 0)[0]
    if not len(rows):
        return ""
    H = rows[-1] - rows[0] + 1
    segs, x, gap = [], 0, max(2, int(0.35 * H))
    while x < len(cols):
        if cols[x] > 0:
            x0, last = x, x
            while x < len(cols) and (cols[x] > 0 or x - last <= gap):
                if cols[x] > 0:
                    last = x
                x += 1
            segs.append((max(0, x0 - 2), min(len(cols), last + 3)))
        x += 1
    y0, y1 = max(0, rows[0] - 3), min(g.shape[0], rows[-1] + 4)
    parts = []
    for a, b in segs:
        if b - a < 3:
            continue
        pg = g[y0:y1, a:b].astype(np.float32)
        if light:
            pg = 255 - pg
        lo, hi = np.percentile(pg, 3), np.percentile(pg, 97)
        pp = np.clip((pg - lo) * 255 / max(1.0, hi - lo), 0, 255).astype(np.uint8)
        f = 60.0 / pp.shape[0]
        parts.append(cv2.resize(pp, (max(1, int(pp.shape[1] * f)), 60), interpolation=cv2.INTER_CUBIC))
    if not parts:
        return ""
    W = max(p.shape[1] for p in parts) + 120
    sheet = np.full((len(parts) * 110 + 40, W), 255, np.uint8)
    for i, p in enumerate(parts):
        sheet[30 + i * 110:90 + i * 110, 60:60 + p.shape[1]] = p
    boxes = _ocr_boxes(cv2.cvtColor(sheet, cv2.COLOR_GRAY2BGR), name, scale=1.0)
    txt = [""] * len(parts)
    for b in sorted(boxes, key=lambda b: b[0]):
        k = int((((b[1] + b[3]) / 2) - 30) // 110)
        if 0 <= k < len(txt):
            txt[k] += b[4]
    return " ".join(t for t in txt if t)


def _xy_parts(text):
    """'x.\x07644 Y\x07.S20' -> (644, 520): tolerant X / Y reader (S->5, O->0, l/I->1)."""
    import re
    t = text.replace("\x07", " ")
    fix = str.maketrans({"S": "6", "s": "6", "O": "0", "o": "0", "l": "1", "I": "1", "|": "1", "B": "8"})
    out = [None, None]
    for i, key in enumerate("XY"):
        m = re.search(key + r"[\W_]{0,3}([0-9SsOolIB|]{3,4})", t, re.I)
        if m:
            v = m.group(1).translate(fix)
            if v.isdigit() and 0 < int(v) <= 1200:
                out[i] = int(v)
    return out


MARCH_AUTO = {"at": 0.0, "n": None}


def marches_auto(g, sleep):
    """v401 (owner): the armies list is read once and its timers are kept; it is read again only when a timer has
    ended (the army finished gathering / arrived), when the number of army cards on the screen changed, or after
    30 minutes without any timer. The dashboard counts the saved timers down by itself in between."""
    import control, time as _t
    try:
        lst = control.CITY.get("marches")
        try:
            n_now = len(_march_icons(g.screenshot()))
        except Exception:
            n_now = None
        why = ""
        if not isinstance(lst, list) or not MARCH_AUTO["at"]:
            why = "first read"
        elif n_now is not None and MARCH_AUTO["n"] is not None and n_now != MARCH_AUTO["n"]:
            why = f"army cards {MARCH_AUTO['n']} -> {n_now}"
        else:
            ends = [a.get("timer_end") for a in lst if isinstance(a, dict) and a.get("timer_end")]
            done = [e for e in ends if e + 20 < _t.time()]
            if done:
                why = f"{len(done)} timer(s) ended"
            elif not ends and lst and _t.time() - MARCH_AUTO["at"] > 1800:
                why = "30 minutes without a timer"
            elif _t.time() - MARCH_AUTO["at"] > 3 * 3600:
                why = "3 hours since the last read"
        if not why or _t.time() - MARCH_AUTO["at"] < 120:
            return False
        log(f"  armies: reading the list again ({why})")
        read_marches(g, sleep)
        MARCH_AUTO["at"] = _t.time()
        try:
            MARCH_AUTO["n"] = len(_march_icons(g.screenshot()))
        except Exception:
            MARCH_AUTO["n"] = n_now
        return True
    except Exception as e:
        log(f"  (armies auto read failed: {e!r})")
        return False


MARCH_GUARD_READ = {}
MARCH_COUNTER_ON_MAP = set()     # v714: characters whose march counter shows only on the map (W85, v404)
MARCH_ZERO_MAPREAD = {}          # v714: character -> time the map was last read with no army out


def read_marches(g, sleep):
    """Map view: every army card in the right column -> status icon, commander portrait, then click it:
    a resource tile popup gives the tile, coordinates and gathering quantity; an army on the move/standing gives
    its troop count (label above it) and coordinates (top bar = camera centre). Result -> control.CITY['marches']."""
    if ch_blocked("read_marches"):                           # v532: no armies button below that level - nothing to read
        import control as _cb
        _cb.CITY["marches"] = []
        _cb.CITY["deployed_marches_summary"] = {"active": 0, "total": march_total(_cb.CITY.get("marches_max")), "locked": True}
        return True
    import cv2, base64, re, control, numpy as np, time as _t
    try:
        # v689 (owner, 7 Dec: "many taps when it goes out of the city"): under the Conduct guard no army is sent, so with
        # 0 armies out at the last read nothing can have changed - the map trip (Space, troops button, cards) every
        # 15 min is only taps. It is read again after 2 hours, or at once when the guard ends.
        summ = control.CITY.get("deployed_marches_summary") or {}
        last = MARCH_GUARD_READ.get(_char_key(), 0)
        if conduct_field_held() and summ.get("active") == 0 and _t.time() - last < 2 * 3600:
            log("  - read_marches: no army out and the Conduct guard keeps them home - map not opened "
                f"(next look after {_t.strftime('%H:%M', _t.localtime(last + 2 * 3600))})")
            return True
        MARCH_GUARD_READ[_char_key()] = _t.time()
    except Exception:
        pass
    recover_screen(g); sleep(1)
    if _queue_cards(g):
        _barb_close(g, sleep)
    try:                                                     # v230: the in-game Troops list (all marches + timers)
        import troops
        lst = troops.read_troops(g, sleep)
    except Exception as e:
        lst = None
        log(f"  ! troops list failed: {e!r}")
        recover_screen(g)
    # v714 (vps-04, 7-8 Dec: "march counter (X/5) not found" 22 times): the game shows no counter while no army is out,
    # yet the map was opened every time to look again. No counter in the city + 0 armies at the last read (< 2 h ago)
    # = still 0; the map is opened only for a character whose counter was seen on the map before (W85, v404).
    try:
        import troops as _tr2
        _summ = control.CITY.get("deployed_marches_summary") or {}
        _key = _char_key()
        if (lst is None and _tr2.NO_BUTTON[0] and _summ.get("active") == 0 and _key not in MARCH_COUNTER_ON_MAP
                and _t.time() - MARCH_ZERO_MAPREAD.get(_key, 0) < 2 * 3600):
            log("  - read_marches: no march counter in the city and 0 armies at the last read - map not opened")
            lst = []
    except Exception:
        pass
    if lst is None:                                          # v404: W85's city view shows no army cards - the list
        try:                                                 # button is on the map; try there before the old reader
            if goto_map(g, sleep, "read_marches"):
                sleep(1.5)
                lst = troops.read_troops(g, sleep)
                if lst is not None and not troops.NO_BUTTON[0]:     # v714: this character's counter shows on the map
                    MARCH_COUNTER_ON_MAP.add(_char_key())
                elif not lst:                                       # v714: looked on the map too - nothing out
                    MARCH_ZERO_MAPREAD[_char_key()] = _t.time()
        except Exception as e:
            log(f"  ! troops list (map) failed: {e!r}")
            recover_screen(g)
    if lst is not None:
        n_act, mx = troops.COUNTER
        for a in lst:
            if not a.get("commanders"):
                task = ("gathering_" + a["kind"]) if a.get("kind") in ("food", "wood", "stone", "gold") else \
                       ("rallies" if a.get("mission") == "rally" else "barbarians" if a.get("mission") == "barbarians" else "")
                c1, c2 = _preset(task) if task else ("", "")
                if c1:
                    a["commanders"] = [c for c in (c1, c2) if c]
                    a["commanders_from"] = "preset"
        at = _t.strftime("%Y-%m-%d %H:%M")
        control.CITY["marches"] = lst
        control.CITY["deployed_marches"] = lst                # the name the roadmap schema uses (same list)
        control.CITY["marches_at"] = at
        import datetime as _dt
        control.CITY["marches_read_utc"] = _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        if mx:
            control.CITY["marches_max"] = mx
        control.CITY["deployed_marches_summary"] = {"active": n_act if n_act is not None else len(lst),
                                                     "total": march_total(mx or control.CITY.get("marches_max")), "last_read": at,
                                                     "last_read_utc": control.CITY["marches_read_utc"]}
        _persist_save()
        return True
    if not goto_map(g, sleep, "read_marches"):
        return True
    img = g.screenshot(); h, w = img.shape[:2]
    n, mx = _march_count(img)
    icons0 = _march_icons(img)                               # v385: the cards where they really are
    if n is None:
        # v685 (owner, 7 Dec): no counter and no army card = no army out (the game hides the column then). The old
        # guess counted 5 "armies" from the colours of the empty map edge, tapped each of them blind (a Teleport /
        # Unoccupied tile opened) and the dashboard showed 5 invented armies (2 "going to attack" under the conduct
        # guard). Nothing is guessed any more.
        n = len(icons0) if icons0 else 0
        try:                                                 # v687: the Troops reader found no counter and no blue
            import troops as _tr                             # button either - the column is not there, so the "cards"
            if _tr.NO_BUTTON[0] and n:                 # are the map's colours (19:13: 2 empty taps every read)
                log(f"    read_marches: no march counter on the screen - the {n} card look-alike(s) are not tapped")
                n = 0
        except Exception:
            pass
    out = []
    misses = 0
    for k in range(int(n or 0)):
        if misses >= 1:                                      # v702 (owner, 8 Dec: 'no random taps'): the first tap
            log(f"    read_marches: a card opened no army - the other {int(n) - k} not tapped")   # that opens no army
            break                                            # ends the reading (was: two)
        if k >= len(icons0):                                 # v702: no card seen there - no tap at a guessed place
            log(f"    read_marches: {int(n) - k} army(ies) counted but no card seen for them - not tapped")
            break
        img = g.screenshot()
        cy = icons0[k][0] - 0.026
        st = _march_status(img, k)
        por = img[int((cy - 0.026) * h):int((cy + 0.026) * h), int(0.945 * w):int(0.99 * w)]
        av = ""
        if por.size:
            ok, buf = cv2.imencode(".jpg", cv2.resize(por, (56, 56)), [cv2.IMWRITE_JPEG_QUALITY, 75])
            av = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else ""
        g.click_rel(0.966, cy); sleep(2.5)
        img2 = g.screenshot()
        _barb_shot(g, "march_%d.png" % k)
        a = {"slot": k + 1, "status": st, "avatar": av}
        topc = img2[int(0.004 * h):int(0.032 * h), int(0.14 * w):int(0.25 * w)]
        top = " ".join(b[4] for b in _ocr_boxes(topc, "march_xy.png", scale=4.0))
        if not re.search(r"Y\s*[:;.]?\s*\d", top):
            top += " " + _ocr_sheet([topc], "march_xy2.png", thr=150)[0]
        m = re.search(r"X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})", top.replace(" ", ""))
        if m:
            a["x"], a["y"] = int(m.group(1)), int(m.group(2))
        pop = img2[int(0.36 * h):int(0.62 * h), int(0.53 * w):int(0.81 * w)]
        pb = _ocr_boxes(pop, "march_pop.png", scale=2.0)
        ptxt = [b[4] for b in sorted(pb, key=lambda b: (b[1], b[0]))]
        joined = " | ".join(ptxt)
        log(f"    march {k + 1}: top={top!r} popup={joined[:160]!r}")
        for src in (top, joined):
            px, py = _xy_parts(src)
            if px and "x" not in a:
                a["x"] = px
            if py and "y" not in a:
                a["y"] = py
        if re.search(r"deposit|farm|lumber|quarry|mine|cropland|field|gem", joined, re.I):
            qc = img2[int(0.522 * h):int(0.556 * h), int(0.555 * w):int(0.79 * w)]
            q = _ocr_words(qc, "march_q.png", light=True, thr=200)
            if not re.search(r"\d+\s*/\s*\d", q):
                q += " " + _ocr_sheet([qc], "march_q2.png", thr=200)[0]
            mq = re.search(r"([\d][\d,\.]{2,})\s*/\s*([\d][\d,\.]{2,})", q.replace(" ", ""))
            if "x" not in a or "y" not in a:
                pc = img2[int(0.370 * h):int(0.392 * h), int(0.62 * w):int(0.70 * w)]
                pt = _ocr_words(pc, "march_pxy.png", light=False)
                px, py = _xy_parts(pt)
                if px and "x" not in a:
                    a["x"] = px
                if py and "y" not in a:
                    a["y"] = py
                if "x" not in a or "y" not in a:
                    log(f"    march {k + 1}: popup xy OCR {pt!r}")
            if mq:
                a["got"], a["cap"] = int(re.sub(r"\D", "", mq.group(1))), int(re.sub(r"\D", "", mq.group(2)))
            else:
                log(f"    march {k + 1}: quantity OCR {q!r}")
            try:
                bar = cv2.cvtColor(qc, cv2.COLOR_BGR2HSV)
                gm = cv2.inRange(bar, (40, 120, 120), (85, 255, 255))
                colsg = np.nonzero(gm.sum(0) > gm.shape[0] * 0.3 * 255)[0]
                if len(colsg):
                    a["pct"] = max(0, min(100, int(round((colsg[-1] - int(0.03 * w)) / max(1, qc.shape[1] - int(0.05 * w)) * 100))))
            except Exception:
                pass
            for t in ptxt:
                if re.search(r"level\s*\d", t, re.I):
                    a["target"] = t.strip()
                mq = re.search(r"([\d,\.]{3,})\s*/\s*([\d,\.]{3,})", t)
                if mq and "quantity" in joined.lower():
                    a["got"] = int(re.sub(r"\D", "", mq.group(1)))
                    a["cap"] = int(re.sub(r"\D", "", mq.group(2)))
                mxy = re.search(r"X\W{0,3}(\d{2,4})\D{1,4}Y\W{0,3}(\d{2,4})", t)
                if mxy:
                    a["x"], a["y"] = int(mxy.group(1)), int(mxy.group(2))
            a["status"] = "gather"
            a["mission"] = "gather"                                # UX-03
            kind = next((k for k, rx in (("food", r"farm|cropland|field"), ("wood", r"lumber|wood"), ("stone", r"quarry|stone"),
                                        ("gold", r"gold|mine"), ("gems", r"gem")) if re.search(rx, joined, re.I)), "")
            if kind:
                a["kind"] = kind
        else:
            labc = img2[int(0.428 * h):int(0.454 * h), int(0.47 * w):int(0.56 * w)]
            lab = _ocr_words(labc, "march_lab.png", light=True, thr=170)
            if not re.search(r"\d{3}", lab):
                lab += " " + _ocr_sheet([labc], "march_lab2.png", thr=190)[0]
            mt = re.findall(r"\d{1,3}(?:[,\.]\d{3})+|\d{4,}", lab)
            log(f"    march {k + 1}: label {lab!r}")
            if mt:
                a["troops"] = int(re.sub(r"\D", "", mt[-1]))
            # UX-03: mission type and troop health when the popup shows them
            if re.search(r"rally", joined, re.I):
                a["mission"] = "rally"
            elif re.search(r"barbarian|fort", joined + " " + a.get("target", ""), re.I) or st == "attack":
                a["mission"] = "barbarians"
            mh = re.search(r"(\d{1,3})\s*%", joined)
            if mh and 0 <= int(mh.group(1)) <= 100:
                a["health"] = int(mh.group(1))
        # UX-03: commander names - read from the popup when shown, else the dashboard preset for that task
        names = []
        low = joined.lower().replace(" ", "")
        for cn in COMMANDER_NAMES:
            if len(cn) > 3 and cn.lower().replace(" ", "") in low and cn not in names:
                names.append(cn)
        if names:
            a["commanders"] = names[:2]
        # v685: an army is kept only when its tap showed an army (a gathered tile, troops or a commander).
        # An empty tile ("Unoccupied", "Teleport") or nothing means the icon was not an army card.
        if not (a.get("mission") == "gather" or a.get("troops") or names):
            misses += 1
            log(f"    march {k + 1}: no army behind this card - not counted")
            recover_screen(g); sleep(1)
            continue
        misses = 0
        if not names:
            task = ("gathering_" + a["kind"]) if a.get("kind") in ("food", "wood", "stone", "gold") else \
                   ("rallies" if a.get("mission") == "rally" else "barbarians" if a.get("mission") == "barbarians" else "")
            c1, c2 = _preset(task) if task else ("", "")
            if c1:
                a["commanders"] = [c for c in (c1, c2) if c]
                a["commanders_from"] = "preset"
        out.append(a)
        recover_screen(g); sleep(1)
    control.CITY["marches"] = control.CITY["deployed_marches"] = out
    control.CITY["marches_at"] = _t.strftime("%Y-%m-%d %H:%M")
    control.CITY["deployed_marches_summary"] = {"active": len(out), "total": march_total(mx or control.CITY.get("marches_max")),
                                                 "last_read": control.CITY["marches_at"], "source": "map"}
    if mx:
        control.CITY["marches_max"] = mx
    _persist_save()
    log(f"  read_marches: {len(out)} army(ies): " + "; ".join(
        f"{a['slot']}:{a['status']} {a.get('target', '')} {a.get('pct', '')}% {a.get('troops', '')} ({a.get('x', '?')},{a.get('y', '?')})" for a in out))
    return True


SMART["read_marches"] = read_marches

# ---------------- v129: keep profile / characters / marches across restarts ----------------
PERSIST_KEYS = ("profile", "characters", "characters_at", "marches", "deployed_marches", "marches_at", "marches_read_utc", "deployed_marches_summary", "commanders", "commanders_at", "ap", "shield")


def _persist_save():
    import json, control
    from common import BASE
    try:
        d = {k: control.CITY[k] for k in PERSIST_KEYS if k in control.CITY}
        json.dump(d, open(os.path.join(BASE, "persist_city.json"), "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as e:
        log(f"  ! persist save: {e!r}")


def _persist_load():
    import json, control
    from common import BASE
    try:
        d = json.load(open(os.path.join(BASE, "persist_city.json"), encoding="utf-8"))
        for k, v in d.items():
            control.CITY.setdefault(k, v)
    except Exception:
        pass


try:
    _persist_load()
except Exception:
    pass


try:
    purge_characters_once()             # URGENT-03: characters copied from other servers are dropped once
except Exception:
    pass


try:
    _stats_save(_stats_load())          # v105: dashboard gets history + notifications right after start
except Exception:
    pass


def march_probe(g, sleep):
    """Test: map view -> screenshot the right army column, click the first army card, screenshot."""
    recover_screen(g); sleep(1)
    if not _on_map(g):
        press_key("space"); sleep(6)
    _barb_shot(g, "mp0.png")
    g.click_rel(0.966, 0.3155); sleep(2.5)
    _barb_shot(g, "mp1.png")
    g.click_rel(0.966, 0.3155 + 0.0852); sleep(2.5)
    _barb_shot(g, "mp2.png")
    recover_screen(g)
    return True


SMART["march_probe"] = march_probe


def attack_baulur(g, sleep, explore=False, steps=4, survey=False, kingdom=None, queues=None, round_wait_min=10,
                  chain_next=True, wait_on=False, wait_min=5, dry_run=False, visit=None, attack_at=None):
    """v596: Attack Baulur (baulur.py) - survey of the kingdom's camps, then one army per queue."""
    import baulur
    if explore == "unzoom":                                  # v597: undo the city zoom of the v596 test
        import pyautogui
        sx, sy = g.to_screen(0.5, 0.5)
        pyautogui.moveTo(sx - 20, sy); sleep(0.2); pyautogui.moveTo(sx, sy); sleep(0.2)
        for _ in range(16):
            pyautogui.scroll(-5 * 120); sleep(0.5)
        sleep(2)
        log(f"  attack_baulur: city zoom put back (screen {what_screen(g)})")
        return True
    if survey:
        return baulur.survey(g, sleep, kingdom)
    if attack_at:                                            # v608: one real attack (test)
        q = next((x for x in (queues or []) if isinstance(x, dict) and x.get("on")), None) or {"on": True}
        r = baulur.visit(g, sleep, int(attack_at[0]), int(attack_at[1]), q, dry=False)
        log(f"  attack_baulur: test attack {attack_at}: {r}")
        return True
    if visit:
        r = baulur.visit(g, sleep, int(visit[0]), int(visit[1]), None, dry=True)
        log(f"  attack_baulur: test visit {visit}: {r}")
        return True
    if explore == 5:
        return baulur.explore5(g, sleep)
    if explore == 6:
        return baulur.explore6(g, sleep)
    return baulur.run(g, sleep, queues=queues, round_wait_min=round_wait_min, chain_next=chain_next,
                      kingdom=kingdom, dry_run=dry_run)


SMART["attack_baulur"] = attack_baulur


def fill_pass(g, sleep, queues=None, only_char="", **kw):
    """v612: Fill Pass (fillpass.py) - reinforce a pass / alliance flag / fortress, one army per queue (max 2).
    v690: only_char - the coordinates belong to one kingdom, so the task can be tied to one character."""
    import fillpass
    return fillpass.run(g, sleep, queues=queues, only_char=only_char)


SMART["fill_pass"] = fill_pass


def leader_resource_point(g, sleep, kind="granary", x=0, y=0, marker=True, marker_type="old", marker_text="", force=False, only_char="", search=10,
                          units=0, **kw):
    """v627 (owner): Leader - Resource Point (resource_point.py): place the alliance resource building when none stands."""
    import resource_point
    return resource_point.run(g, sleep, kind=kind, x=x, y=y, marker=marker, marker_type=marker_type,
                              marker_text=marker_text, force=force, only_char=only_char, search=search, units=units)


SMART["leader_resource_point"] = leader_resource_point


def leader_members(g, sleep, only_char="", **kw):
    """v697 (owner): Leader - Members, step 1: read the Members page and applications (nothing is pressed)."""
    import leader_members as lm
    _lm_lists(kw)
    return lm.run(g, sleep, only_char=only_char)


def _lm_lists(kw):
    """v719 Phase 4 step 2: the owner's accept / blocked lists from the task (applicants are marked only)."""
    import leader_members as lm
    for k in ("accept", "blocked"):
        v = (kw or {}).get(k + "_list")
        if isinstance(v, str):
            v = [x for x in re.split(r"[,\n;،]+", v) if x.strip()]
        if isinstance(v, list):
            lm.LISTS[k] = [str(x).strip()[:40] for x in v][:200]


def leader_members_auto(g, sleep, only_char="", **kw):
    """v708 (owner, 8 Dec): the members page is read on request (dashboard «قراءة الأعضاء» = action read_members);
    the activity itself reads only when this character has no reading yet."""
    import leader_members as lm
    from common import load_json
    try:
        import health_link
        who = health_link.char() or "default"
    except Exception:
        who = "default"
    _lm_lists(kw)
    have = (load_json(lm.STATE, {}) or {}).get(who)
    if have:
        log(f"  - leader_members: read at {have.get('at', '?')} - read again only on request from the dashboard")
        return True
    return leader_members(g, sleep, only_char=only_char, **kw)


SMART["leader_members"] = leader_members_auto


def marker_probe(g, sleep, **kw):
    import resource_point
    return resource_point.marker_probe(g, sleep, **kw)


SMART["marker_probe"] = marker_probe


def wounded_icon(img):
    """v650 (owner, 7 Dec): the small orange square with a white cross next to VIP (top left) = wounded troops waiting
    in the hospital. Found by its white cross with orange all round it. -> (x, y) screen fractions, or None."""
    import cv2
    H, W = img.shape[:2]
    x0, x1, y0, y1 = int(0.10 * W), int(0.24 * W), int(0.012 * H), int(0.08 * H)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, 210), (180, 90, 255))
    orange = cv2.inRange(hsv, (12, 140, 120), (34, 255, 255))
    n, _, st, cen = cv2.connectedComponentsWithStats(white)
    side = 0.020 * W                                         # the icon is ~19 px wide at 946
    for k in range(1, n):
        x, y, w, h, a = st[k]
        if not (0.30 * side <= w <= 0.85 * side and 0.30 * side <= h <= 0.85 * side and 0.7 <= w / max(1, h) <= 1.4):
            continue
        fill = a / float(w * h)
        if not 0.35 <= fill <= 0.80:                         # a cross, not a solid block
            continue
        cx, cy = int(cen[k][0]), int(cen[k][1])
        r = int(0.55 * side)
        ring = orange[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1]
        if ring.size and ring.mean() / 255.0 >= 0.30:
            return (x0 + cx) / W, (y0 + cy) / H
    return None


def heal_wounded(g, sleep, **_):
    """v652 (owner): tap the wounded cross next to VIP -> the hospital's heal window -> the blue HEAL (with resources).
    Never INSTANT, never gems. Frames heal_icon / heal_after go to the outbox."""
    from common import close_gem_dialogs
    recover_screen(g); sleep(1)
    img = g.screenshot()
    pt = wounded_icon(img)
    if not pt:
        log("  - heal_wounded: no wounded cross next to VIP")
        return True
    g.click_rel(*pt); sleep(3)
    img = g.screenshot()
    send_debug_frame("heal_icon", img, gap=0)
    H, W = img.shape[:2]
    boxes = _ocr_boxes(img, "heal_win.png", 1.5)
    log("  heal_wounded: words " + " | ".join(str(b[4])[:16] for b in boxes[:25]))
    btn = None
    for b in boxes:
        t = str(b[4]).strip().lower()
        if t in ("heal", "heal all") or (t.startswith("heal") and "instant" not in t and len(t) <= 9):
            cx, cy = (b[0] + b[2]) / 2.0 / W, (b[1] + b[3]) / 2.0 / H
            if cy > 0.55:                                    # the action button sits low in the window
                btn = (cx, cy)
    if not btn:
        log("  ! heal_wounded: the HEAL button was not read (frame heal_icon)")
        recover_screen(g)
        return "retry"
    g.click_rel(*btn); sleep(3)
    if close_gem_dialogs(g):
        log("  ! heal_wounded: the game asked for gems - answered NO")
        recover_screen(g)
        return True
    send_debug_frame("heal_after", g.screenshot(), gap=0)
    log(f"  heal_wounded: HEAL pressed at {btn[0]:.3f},{btn[1]:.3f}")
    recover_screen(g)
    return True


SMART["heal_wounded"] = heal_wounded


def flag_credit(g, sleep, x=0, y=0, units=1, credit_limit=20000, only_char="", probe=False, force=False, recall=False, **kw):
    """v654 (owner): daily alliance credit - a one-troop army builds an alliance flag, home at 20,000 credits.
    v655: named options (run_task passes only the options the function names)."""
    import flag_credit as fc
    return fc.run(g, sleep, x=x, y=y, units=units, credit_limit=credit_limit, only_char=only_char, probe=probe, force=force,
                  recall=recall)


SMART["flag_credit"] = flag_credit


try:                                                             # v719 Phase 4: reward activities (rewards.py)
    import rewards as _rewards
    SMART.update(_rewards.routines())
    _rewards.publish()
except Exception as _e:
    log(f"! rewards activities not loaded: {_e!r}")
