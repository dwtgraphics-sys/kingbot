# -*- coding: utf-8 -*-
"""
Runs your recorded routines on a schedule.

Settings come from the Kingbot dashboard (through Google Drive) when available,
otherwise from tasks.json.
Stop the bot completely: hold F12, or move the mouse into any screen corner.
"""
import os, re, sys, time, random, datetime
import bootguard                                   # v390: standard library only - see bootguard.py
try:
    from common import *
    from updater import check_and_update, local_version
    from control import Control, in_schedule
    import smart
    import claude_channel
    import queue_manager
    import city                                         # v616: City Tasks
    import health_link                                  # v617: Account Health & Risk Mitigation
    import automation
    import alerts
    import events_today
    import kb_guard
    import game_login
    smart.SMART["queue_manager"] = queue_manager.run
except Exception as _boot_error:                   # a file of this version cannot be loaded on this server:
    if __name__ == "__main__":                     # say so, install a newer version or put the previous one back
        bootguard.failed(_boot_error)
    raise
if __name__ == "__main__":
    bootguard.ok()


def conduct_watch(g, sleep, notify_below=100, stop_below=80, **_opts):
    """URGENT-02: read the Conduct Score from Settings -> Conduct Score (closing Settings after), alert under
    notify_below and STOP the bot at stop_below or lower (default 80) - the safety stop holds until the owner
    resumes from the dashboard or a later reading is above the limit."""
    v = smart.read_conduct(g, sleep)
    try:
        lim = int(stop_below or 80)
        note = int(notify_below or 100)
    except Exception:
        lim, note = 80, 100
    if v is None:
        log("  conduct_watch: Conduct not read")
        return True
    log(f"  conduct_watch: Conduct {v}/100 (alert below {note}, safety stop at {lim} or lower)")
    if v < note:
        try:
            alerts.fire("conduct_low", f"Conduct {v}/100", screenshot=False)
        except Exception:
            pass
    prev, lost = None, 0
    try:
        prev, lost = smart.conduct_trend(v, save=False)
        if lost > 0 or v <= lim:                             # v397: an alarming reading (lower than last time, or
            v2 = smart.read_conduct(g, sleep)                # at the limit) is read once more: one misread digit
            if v2 != v:                                      # must not stop the bot or send it to rest
                log(f"  conduct_watch: two readings differ ({v} / {v2}, last time {prev}) - nothing is decided "
                    "from a reading that is not certain; it is read again next time")
                return True
        smart.conduct_trend(v)
        smart.stat_set("conduct", v)                         # v410: the daily report shows the day's last score
        health_link.record_score(v)                          # v617: account health (state machine + review days)
        try:                                                 # v614: the dashboard sees score, change, tier, guard
            import control as _cc
            (_cc.CITY.setdefault("profile", {}))["conduct"] = v
            if lost > 0:
                # a deduction: this character's field activities wait 72 hours (the game reviews each day once,
                # around 06:55 UTC, and punished every day the bot gathered or attacked barbarians)
                smart.conduct_field_hold(int(_opts.get("field_hold_hours") or 72), f"the score went down {prev} -> {v}")
            _cc.CITY["conduct"] = smart.conduct_info()
        except Exception as _e:
            log(f"  conduct_watch: guard state not saved ({_e!r})")
    except Exception as e:
        log(f"  conduct_watch: trend not saved ({e!r})")
    if v <= lim:
        # v619 (owner, 5 Dec): no whole-bot stop and no button any more - at 85 or lower this character goes to
        # SAFE MODE by itself (account health: city tasks only; 80 or lower = HALTED), and back when the score rises.
        log(f"  conduct_watch: {v} is at or below {lim} - this character is in SAFE MODE (automatic)")
        if smart.conduct_stopped() and not (load_json(smart.CONDUCT_STOP_FILE, {}) or {}).get("until"):
            smart.conduct_clear("safe mode replaces the safety stop")
    elif lost > 0 and _opts.get("cooldown"):                 # v619: off by default - the whole-bot rest stopped every
        # character; a deduction now means this character's 72 h field hold (above) and its automatic safe mode
        # v397: the score went down since the last reading - the game has just punished this account. Rest NOW:
        # 6 hours for every point lost (at most 48), then go on by itself. 'Resume' on the dashboard ends it early.
        hours = min(48, 6 * lost)
        smart.conduct_stop(v, lim, f"cool-down: the score went down {prev} -> {v}", hours=hours)
        log(f"! Conduct went DOWN {prev} -> {v}: the bot rests {hours} hours (6 h per point lost), then continues by "
            "itself. Resume from the dashboard ends the rest early.")
        try:
            alerts.fire("conduct_low", f"Conduct {prev} -> {v}: الراحة {hours} ساعة ثم يكمل تلقائياً", screenshot=False)
        except Exception:
            pass
    elif smart.conduct_stopped():
        info = load_json(smart.CONDUCT_STOP_FILE, {}) or {}
        if not info.get("until"):                            # a cool-down runs to its end; the limit stop is lifted
            smart.conduct_clear(f"conduct is {v}, above {lim}")
    return True


smart.SMART["conduct_watch"] = conduct_watch
START_VER = [0]
RUN_NOW = [False]        # v150: the dashboard's "run now" button starts a round even while paused
TASK_NOW = [0.0, ""]     # v154: (started at, task name) - a task that never ends is aborted
TASK_LIMIT = 900         # v154: one activity may not run longer than 15 minutes
TASK_LIMITS = {"queue_manager": 1800, "attack_baulur": 1800, "train": 1500, "train_troops": 1500, "sunset_canyon": 1500, "attack_barbarians": 1500, "chain_barbarians": 1500}   # v371: barbarians stop themselves at 11 min    # v244: the queue manager does several jobs (train, build, donate x20 ...) in one task

RESTART_CODE = 3  # 3_start_bot.bat restarts the bot when it exits with this code


class Stop(Exception):
    pass


class NewSettings(Exception):
    pass


class ArmyBack(Exception):
    pass


LAST_ROUND = [0.0]
EFF = [None]      # v136: the settings in effect (character rotation: the preset of the active character)


def cur_data():
    return EFF[0] or ctl.data or {}
WATCH = [0.0]
SHIELD_WATCH = [0.0]
PROBE_WATCH = [0.0]


def rally_probe_watch():
    """Every 2 minutes while waiting: join alliance fort rallies (they only last a few minutes)."""
    if time.time() - PROBE_WATCH[0] < 120:
        return
    PROBE_WATCH[0] = time.time()
    d = cur_data()
    t = next((x for x in d.get("tasks", []) if x.get("routine") == "join_rally"), None)
    if t is not None and not t.get("enabled"):
        return
    if conduct_hold(d):                                      # GUIDE-13
        return
    t = t or {}
    try:
        if find_window():
            smart.join_rally(Game(), sleep, max_troops=t.get("max_troops", 600000),
                             max_armies=t.get("max_armies", 2), quiet=True,
                             min_ap_reserve=t.get("min_ap_reserve", 0),                 # TASK-03
                             max_march_time_minutes=t.get("max_march_time_minutes", 0),
                             target_types=t.get("target_types", "forts"), commander_preset=t.get("commander_preset", 0),
                             daily_cap=t.get("daily_cap", 0), only_players=t.get("only_players", ""),   # GUIDE-14
                             queues=t.get("queues"), skip_troops_on=t.get("skip_troops_on", True),    # v539: troop queues
                             daily_cap_on=t.get("daily_cap_on"), use_ap_items=t.get("use_ap_items", False))
    except Exception as e:
        if "screen grab failed" not in str(e):
            log(f"! join_rally watch failed: {e!r}")


MARCH_GROUPS = {"rallies": ("rally_fort", "join_rally"), "gathering": ("gather_gems", "gather"),
                "barbarians": ("attack_barbarians", "chain_barbarians")}


MARCH_ROUTINES = {"fill_pass", "rally_fort", "join_rally", "gather_gems", "gather", "attack_barbarians", "chain_barbarians", "hunt_guardians"}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _day_shuffle(tasks, seed):
    """One day's order: the march tasks stay together in their priority order (TASK-06) and the block moves;
    every other activity is shuffled."""
    rnd = random.Random(seed)
    marches = [t for t in tasks if t.get("routine") in MARCH_ROUTINES]
    others = [t for t in tasks if t.get("routine") not in MARCH_ROUTINES]
    rnd.shuffle(others)
    at = rnd.randint(0, len(others)) if others else 0
    return others[:at] + marches + others[at:]


def ready_order(tasks):
    """v624 (owner, 5 Dec): the round starts with what the game has READY for us - no randomness, the same input
    always gives the same order, and the log says why.
      1. tasks with a ready signal from the last Queue Overview (an idle training camp -> train, a free builder ->
         city_upgrade, an idle Academy -> research), the most overdue first;
      2. the other due tasks, in the dashboard's own order (day order, march priority, its list);
      3. tasks that are not due yet (they are only passed over, so they go last and cost nothing).
    Only the order changes: every task keeps all its own rules (due time, daily once, account health...)."""
    try:
        state = load_json(TASK_STATE_FILE, {}) or {}
        qm = queue_manager.LAST.get("qm") or {}
    except Exception:
        return tasks
    free = lambda rows: any((r or {}).get("state") in ("idle", "done", "ready") for r in (rows or []))
    signal = {}
    if free(qm.get("train")):
        signal["train"] = "a training camp is idle"
    if free(qm.get("build")):
        signal["city_upgrade"] = signal["upgrade_city_hall"] = signal["build_upgrade"] = "a builder is free"
    if free(qm.get("research")):
        signal["city_research"] = signal["research"] = "the Academy is idle"
    now = time.time()
    first, due, later, why = [], [], [], []
    for i, t in enumerate(tasks):
        name = t.get("routine")
        nxt = float(state.get(name, 0) or 0)
        if not t.get("enabled", True):
            later.append((i, t))
        elif nxt > now and task_every(t):
            later.append((i, t))
        elif name in signal:
            first.append((now - nxt, i, t))
            why.append(f"{name} ({signal[name]})")
        else:
            due.append((i, t))
    if not first:
        return tasks
    first.sort(key=lambda x: (-x[0], x[1]))
    log("  order: ready first - " + ", ".join(why))
    return [t for _, _, t in first] + [t for _, t in due] + [t for _, t in later]


def day_order(tasks, settings):                             # v713: not used (owner rule 5 Dec: no random order) - ready_order decides
    """v331 (owner): the activities do not start in the same order every day. A weekly plan - each day of the
    week has its own order, a new plan every week and per character - is written to the dashboard."""
    if not settings.get("vary_order", True):
        try:
            import control as _c
            _c.CITY.pop("week_order", None)
        except Exception:
            pass
        return tasks
    import control as _c
    prof = _c.CITY.get("profile") if isinstance(_c.CITY.get("profile"), dict) else {}
    who = str(prof.get("gid") or prof.get("name") or "")
    now = datetime.datetime.utcnow()
    y, wk, wd = now.isocalendar()
    week = {}
    for d in range(7):
        order = _day_shuffle(tasks, f"{who}|{y}-W{wk:02d}|{d}")
        week[DAY_NAMES[d]] = [t.get("routine") for t in order if t.get("enabled", True)]
    _c.CITY["week_order"] = {"week": f"{y}-W{wk:02d}", "today": DAY_NAMES[wd - 1], "days": week,
                             "at": time.strftime("%Y-%m-%d %H:%M")}
    out = _day_shuffle(tasks, f"{who}|{y}-W{wk:02d}|{wd - 1}")
    return out


def march_priority(tasks, mc):
    """TASK-06: march tasks run in the dashboard order (march_control.priority_order, e.g. ["rallies", "gathering",
    "barbarians"]); they keep the first places the march tasks had, every other task keeps its place."""
    order = [x for x in (mc.get("priority_order") or []) if x in MARCH_GROUPS]
    if not order:
        return tasks
    rank = {r: i for i, grp in enumerate(order) for r in MARCH_GROUPS[grp]}
    slots = [i for i, t in enumerate(tasks) if t.get("routine") in rank]
    moved = sorted((tasks[i] for i in slots), key=lambda t: rank[t["routine"]])
    out = list(tasks)
    for i, t in zip(slots, moved):
        out[i] = t
    return out


PAUSE_LOGGED = [0]


def in_daily_pause(settings=None):
    """v82: the bot rests every day before the game reset (00:00 UTC) and starts again right at the reset.
    Default 23:30-00:00 UTC (= 03:30-04:00 Muscat). Dashboard key daily_pause {"from": "HH:MM", "to": "HH:MM"} (UTC).
    v642 (owner): an optional second window from2/to2 (UTC). Returns the window ("HH:MM-HH:MM") or False."""
    d = (settings or ctl.data or {}).get("daily_pause") or {"from": "23:30", "to": "00:00"}
    if d.get("off"):
        return False
    now = datetime.datetime.utcnow()
    cur = now.hour * 60 + now.minute
    def mins(t):
        h, m = str(t).split(":")
        return int(h) * 60 + int(m)
    wins = [(d.get("from", "23:30"), d.get("to", "00:00"))]
    if d.get("from2") and d.get("to2"):
        wins.append((d["from2"], d["to2"]))
    for fa, fb in wins:
        try:
            a, b = mins(fa), mins(fb)
        except Exception:
            continue
        if (a <= cur < b) if a < b else (cur >= a or cur < b):
            return f"{fa}-{fb}"
    return False


HEAL_SEEN = [0.0]           # v650: last time the wounded cross was acted on
PAUSE_CLOSED = [None]          # v642: the break window in which the game was already closed


def pause_close_game(settings, win):
    """v642 (owner): 'close the game during the break' - once per break; the normal start-up opens it again after."""
    d = (settings or ctl.data or {}).get("daily_pause") or {}
    if not d.get("close_game"):
        return
    key = datetime.datetime.utcnow().strftime("%Y-%m-%d ") + str(win)
    if PAUSE_CLOSED[0] == key:
        return
    PAUSE_CLOSED[0] = key
    import subprocess
    log(f"Daily break {win} UTC: closing the game client - it opens again when the break ends.")
    for exe in ("MASS.exe", "UnityCrashHandler64.exe"):
        try:
            subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, timeout=30)
        except Exception:
            pass


def _daycheck(name=None, ok=None):
    """v502: the day's reward table (daycheck.py): one result recorded, the table put into the status for the
    dashboard and, once after the game day ended, yesterday's table sent to the owner."""
    try:
        import daycheck, control as _c
        en = {t.get("routine") for t in (cur_data().get("tasks") or []) if t.get("enabled")}
        if name:
            daycheck.record(smart._char_key(), name, ok)
        _c.CITY["daycheck"] = daycheck.snapshot(en)
        txt = daycheck.report_due(en)
        if txt and alerts.enabled("daily_report"):
            import threading
            threading.Thread(target=alerts._send, args=(txt, None, "daily_report"), daemon=True).start()
            log("  daily report: yesterday's reward table sent")
    except Exception as e:
        log(f"  (daycheck failed: {e!r})")


HELP_WATCH = [0]


def help_watch():
    """v88: press the alliance Help bubble whenever it shows while the bot waits (about once a minute)."""
    if time.time() - HELP_WATCH[0] < 60:
        return
    HELP_WATCH[0] = time.time()
    d = cur_data()
    t = next((x for x in d.get("tasks", []) if x.get("routine") == "alliance_help"), None)
    if t is not None and not t.get("enabled"):
        return
    if smart.ch_blocked("alliance_help"):                    # v521
        return
    try:
        if find_window():
            g = Game()
            if g.find_image("alliance_help", 0.75):
                log("Alliance help bubble seen - helping.")
                if smart.alliance_help(g, sleep):
                    _daycheck("alliance_help", True)
    except Exception as e:
        log(f"! help watch failed: {e!r}")


TAVERN_WATCH = [0]
TAVERN_WATCH_REST = [0.0, 0]      # v704: (rest until, failures in a row) after "the tavern did not open"
# v714 (vps-04, 7 Dec 23:07-00:13): the rest lived only in memory - every update/restart (8 that night) cleared it, so
# the tavern was tried and failed every ~6 min. Kept per character in state/tavern_rest.json (updates never touch state/).
TAVERN_REST_FILE = os.path.join(BASE, "state", "tavern_rest.json")


def _tavern_rest(save=False):
    """Load (or save) this character's tavern-watch rest into TAVERN_WATCH_REST."""
    try:
        key = smart._char_key() or "?"
    except Exception:
        key = "?"
    try:
        d = load_json(TAVERN_REST_FILE, {}) or {}
        if save:
            d[key] = [float(TAVERN_WATCH_REST[0]), int(TAVERN_WATCH_REST[1])]
            os.makedirs(os.path.dirname(TAVERN_REST_FILE), exist_ok=True)
            save_json(TAVERN_REST_FILE, d)
        else:
            v = d.get(key) or [0.0, 0]
            TAVERN_WATCH_REST[0], TAVERN_WATCH_REST[1] = float(v[0]), int(v[1])
    except Exception:
        pass


def tavern_watch():
    """v79: every ~9 minutes while waiting: open the free tavern chests (silver chest has a short cooldown)."""
    if time.time() - TAVERN_WATCH[0] < 540:
        return
    _tavern_rest()                                  # v714: this character's rest, kept across restarts
    if time.time() < TAVERN_WATCH_REST[0]:
        return
    TAVERN_WATCH[0] = time.time()
    d = cur_data()
    t = next((x for x in d.get("tasks", []) if x.get("routine") == "tavern"), None)
    if t is not None and not t.get("enabled"):
        return
    try:
        if find_window():
            r = smart.tavern(Game(), sleep)
            # v704 (vps-04, 7 Dec 22:08 and 22:17): the round had put the tavern off after "did not open" (next 00:04),
            # but this watch went back every 9 minutes and failed again. A failure here rests 30, 60, 120 ... min (6 h max).
            if r == "retry":
                TAVERN_WATCH_REST[1] += 1
                rest = min(6 * 3600, 1800 * 2 ** (TAVERN_WATCH_REST[1] - 1))
                TAVERN_WATCH_REST[0] = time.time() + rest
                _tavern_rest(save=True)
                log(f"  tavern watch: the tavern did not open - next look in {rest // 60} min")
            elif r is True and TAVERN_WATCH_REST[1]:
                TAVERN_WATCH_REST[0], TAVERN_WATCH_REST[1] = 0.0, 0
                _tavern_rest(save=True)
    except Exception as e:
        log(f"! tavern watch failed: {e!r}")


ATTACK_WATCH = [0]


WATCH_ERR = [0.0, ""]        # last watchdog fault: (time, text), so a repeating one is logged once


def no_screen_error(e):
    """v317: True when the failure only means the server has no screen right now (Remote Desktop
    disconnected / input desktop gone): PIL's OSError('screen grab failed'), our own
    RuntimeError('screen grab failed: ...') from a click pinned at 0,0. That is not a bug in an
    activity - the round loop (same test) moves the session back to the console."""
    return "screen grab failed" in repr(e)


def game_gone_error(e):
    """v320: the game client closed under the activity (crash, self-exit, update). Common.refresh() raises
    RuntimeError('Game window closed'); the round loop then warns the owner and reopens the game
    (game_launcher.ensure_game_running, START on the launcher). That is a game state, not a code fault."""
    return "Game window closed" in repr(e)


COVER_NOTE = [0.0]


def covered_error(e):
    """v396: another program's window stays on top of the game (common.GameCovered). The bot did not click or
    type into it; the round stops and is tried again in 2 minutes. A state of the server, not a code fault."""
    return "covered by another window" in repr(e)


def watch_error(prefix, e):
    """Log a watchdog failure without flooding log.txt.

    v148: attack_watch / auto_shield run every 20-30 s; an empty picture while the screen is off
    raised a cv2 assertion that was written to the log dozens of times a minute. Screen-off
    failures are ignored (the round loop already handles them) and the same fault is logged at
    most once every 10 minutes.
    """
    msg = repr(e)
    if "screen grab failed" in msg or "-215" in msg or "!_src.empty()" in msg:
        return
    now = time.time()
    if WATCH_ERR[1] != msg or now - WATCH_ERR[0] > 600:
        log(f"! {prefix}: {msg}")
        WATCH_ERR[0], WATCH_ERR[1] = now, msg


def attack_watch():
    """v105: every 20 s - red warning border -> notification (dashboard + Telegram)."""
    if time.time() - ATTACK_WATCH[0] < 20:
        return
    ATTACK_WATCH[0] = time.time()
    try:
        if find_window():
            smart.attack_watch(Game())
    except Exception as e:
        watch_error("attack watch failed", e)


RECALL_WATCH = [0.0]


def recall_watch():
    """TASK-05: every 30 s while waiting - Auto-Return & Recall (task auto_recall switched on in the dashboard)."""
    if time.time() - RECALL_WATCH[0] < 30:
        return
    RECALL_WATCH[0] = time.time()
    d = cur_data()
    t = next((x for x in d.get("tasks", []) if x.get("routine") == "auto_recall" and x.get("enabled")), None)
    if t is None:                                            # v540: "If being attacked, return and wait" of Gather Resources
        gt = next((x for x in d.get("tasks", []) if x.get("routine") in ("gather", "gather_gems") and x.get("enabled")
                   and x.get("attack_return_on") and isinstance(x.get("queues"), list)), None)   # v564: gems too
        if gt and gt.get("attack_return_on") and isinstance(gt.get("queues"), list):
            t = {"recall_on_threat": True, "cooldown_minutes": gt.get("attack_wait_min", 30)}
    if not t:
        return
    try:
        if find_window():
            smart.auto_recall(Game(), sleep, recall_on_threat=t.get("recall_on_threat", True),
                              cooldown_minutes=t.get("cooldown_minutes", 10))
    except Exception as e:
        watch_error("auto_recall check failed", e)


def shield_watch():
    """Every 30 s while waiting: if Auto Shield is switched on in the dashboard, look for an attack."""
    if time.time() - SHIELD_WATCH[0] < 30:
        return
    SHIELD_WATCH[0] = time.time()
    d = cur_data()
    t = next((x for x in d.get("tasks", []) if x.get("routine") == "auto_shield" and x.get("enabled")), None)
    if not t:
        return
    try:
        if not find_window():
            return
        g = Game()
        smart.auto_shield(g, sleep, mode=t.get("mode", "on_attack"), pct=t.get("pct", 20),
                          react_scout=t.get("react_scout", False),
                          trigger_on_attack=t.get("trigger_on_attack", True),          # TASK-04
                          trigger_on_scout=t.get("trigger_on_scout", t.get("react_scout", False)),
                          shield_duration_hours=t.get("shield_duration_hours", 8),
                          scheduled_shield_times=t.get("scheduled_shield_times", ""))
    except Exception as e:
        watch_error("auto_shield check failed", e)


ARMY_FULL_SEEN = [False]


def army_back():
    """True when an army came back (march counter is no longer 5/5) and a round may start.
    v703: only after the counter was SEEN full while waiting. With no army out the game hides the counter, so
    'not full' was true at once and a new round started 2 minutes after the last one (Crownss, 7 Dec: 5 times)."""
    if time.time() - WATCH[0] < 120 or time.time() - LAST_ROUND[0] < 600:
        return False
    WATCH[0] = time.time()
    try:
        if not find_window():
            return False
        g = Game()
        full = smart._queue_full(g)
        if full:
            ARMY_FULL_SEEN[0] = True
            return False
        if ARMY_FULL_SEEN[0]:
            ARMY_FULL_SEEN[0] = False
            return True
        return False
    except Exception:
        return False


ctl = Control()
alerts.SETTINGS[0] = lambda: (ctl.data or {}).get("alerts") or {}      # TASK-18


def check_stop():
    if key_down(VK["F12"]):
        raise Stop()


QUICK = [0.0, False, 0.0]   # last poll, busy, last status written from inside a task (v252)


def quick_requests():
    """v137: answer a screenshot request right away, even in the middle of a round (it does not click)."""
    if QUICK[1] or time.time() - QUICK[0] < 3:
        return
    QUICK[0], QUICK[1] = time.time(), True
    try:
        ctl.poll()
        ctl.screenshot_if_asked()
        d = ctl.data or {}                                   # v252: tell the dashboard its command was seen
        new = False
        ar = d.get("action_request")
        if isinstance(ar, dict) and ar.get("id") and str(ar["id"]) != str(getattr(ctl, "action_done", "") or ""):
            new |= kb_guard.command("action", ar["id"], ar.get("do"), "queued",
                                    f"after the current activity ({TASK_NOW[1] or 'round'})")
        pr = d.get("probe_request")
        if pr and pr != getattr(ctl, "probe_done", None):
            new |= kb_guard.command("probe", pr, "probe", "queued", "after the current activity")
        rn = d.get("run_now")
        if rn and rn != getattr(ctl, "run_now_done", None) and TASK_NOW[0]:
            new |= kb_guard.command("run_now", rn, "run_now", "queued", "a round is running - the next one starts right after it")
        if new or (TASK_NOW[0] and time.time() - QUICK[2] > 120):   # the ack (and a fresh status) reach GitHub now
            QUICK[2] = time.time()
            ctl.write_status(state="working", task=f"{TASK_NOW[1] or 'round'}")
    except Exception:
        pass
    finally:
        QUICK[1] = False


CAPTCHA_BUSY = [False]


def captcha_watch(force=False):
    """TASK-09: a verification (captcha) window halts everything: no clicks, screenshot to the dashboard,
    status captcha_required, urgent alert; wait until the dashboard says it is solved and it is really gone."""
    if CAPTCHA_BUSY[0]:
        return
    g = CURRENT_GAME[0]
    if g is None:
        return
    try:
        seen = smart.captcha_visible(g, force=force)
    except Exception:
        return
    alerts.shield_watch()                                    # TASK-18: shield ended -> one alert
    try:
        events_today.tick()                                  # daily: events that start today -> customer's Telegram/Discord
    except Exception:
        pass
    if not seen and smart.NETDROP[0]:
        netdrop_wait(g)                                      # TASK-20: network drop / maintenance
        return
    if not seen and smart.RELOGIN[0]:
        relogin_wait(g)                                      # GUIDE-13: logged in from another device
        return
    if not seen:
        return
    CAPTCHA_BUSY[0] = True
    import control
    task_saved = list(TASK_NOW)
    TASK_NOW[0] = 0                                          # the task timer and the stuck watchdog wait too
    cid = datetime.datetime.utcnow().strftime("%Y%m%d%H%M%S")
    CAPTCHA[0] = cid
    try:
        log("! VERIFICATION (captcha) window in the game - every click is stopped until it is solved.")
        control.CITY["captcha"] = {"id": cid, "at": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z", "still": False}
        try:
            ctl.upload_screen("bot: captcha screenshot")
        except Exception as e:
            log(f"  captcha: screenshot upload failed {e!r}")
        try:
            smart.notify("captcha", "⚠️ نافذة تحقق (كابتشا) في اللعبة — البوت متوقف حتى تحلّها ثم اضغط «تم الحل — استئناف»")
        except Exception:
            pass
        last = 0
        while True:
            check_stop()
            LAST_ACTIVITY[0] = time.time()
            ctl.poll()
            if time.time() - last > 30:
                last = time.time()
                ctl.write_status(state="captcha_required", task="verification window - waiting for the owner")
                _touch_pid()
            if game_login.find_login_window():               # v263: it was the game's Log In window, not a captcha
                log("  captcha: it is the game's Log In window - switching to the login wait")
                break
            if str((ctl.data or {}).get("captcha_resume") or "") == cid:
                if smart.captcha_visible(g, force=True):
                    if not control.CITY["captcha"].get("still"):
                        log("  captcha: 'solved' pressed but the window is still there - still waiting")
                        control.CITY["captcha"]["still"] = True
                        try:
                            ctl.upload_screen("bot: captcha screenshot")
                        except Exception:
                            pass
                        last = 0
                else:
                    log("  captcha: solved - Kingbot continues.")
                    break
            time.sleep(5)
    finally:
        if task_saved[0]:
            TASK_NOW[0] = time.time()
        CAPTCHA[0] = None
        control.CITY.pop("captcha", None)
        CAPTCHA_BUSY[0] = False


NET_BACKOFF = (30, 120, 300, 600)                            # TASK-20: 30 s -> 2 min -> 5 min -> 10 min
NET_STATE = {"level": 0, "last": 0.0}


def _net_dialog_button(g):
    """Retry / Reconnect / Confirm / OK on the disconnect dialog -> (x, y) relative or None."""
    try:
        img = g.screenshot()
        h, w = img.shape[:2]
        y0 = int(0.45 * h)
        for x1, y1, x2, y2, t in smart._ocr_boxes(img[y0:int(0.85 * h), int(0.2 * w):int(0.8 * w)], "net_btn.png", 1.6):
            if re.search(r"^(retry|reconnect|confirm|ok|try again|re-?login|refresh|enter)$", t.strip(), re.I):
                return ((int(0.2 * w) + (x1 + x2) / 2) / w, (y0 + (y1 + y2) / 2) / h)
    except Exception:
        pass
    return None


def netdrop_wait(g):
    """TASK-20: the game shows a disconnect / reconnecting / maintenance dialog. No rapid tapping: wait with an
    exponential backoff (30 s, 2 min, 5 min, 10 min), then press Retry/Confirm once. Drops close together raise
    the level; after the last level the game client is restarted. 30 quiet minutes reset the level."""
    CAPTCHA_BUSY[0] = True
    task_saved = list(TASK_NOW)
    TASK_NOW[0] = 0
    try:
        now = time.time()
        if now - NET_STATE["last"] > 30 * 60:
            NET_STATE["level"] = 0
        lvl = NET_STATE["level"]
        NET_STATE["last"] = now
        maint = bool(re.search(r"maintenance|shutting down the servers|servers are offline", smart.NETDROP[1] or "", re.I))
        wait = NET_BACKOFF[min(lvl, len(NET_BACKOFF) - 1)] * (2 if maint else 1)
        if maint:                                            # v469: server maintenance - wait out the time the game
            m = re.search(r"remaining\W*(\d{1,2}):(\d{2}):(\d{2})", smart.NETDROP[1] or "", re.I)   # shows, then REFRESH
            left = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else 0
            wait = min(6 * 3600, left + 60) if left else (5 if m else 600)   # v472: 00:00:00 -> ENTER at once
            lvl = 0                                          # maintenance is not a failing network: never a client restart
        log(f"! Network drop{' (maintenance)' if maint else ''} - waiting {wait} s before retrying (level {lvl + 1}/{len(NET_BACKOFF)})")
        if lvl == 0:
            try:
                smart.notify("info", "انقطع اتصال اللعبة" + (" (صيانة)" if maint else "") + " — البوت ينتظر ثم يعيد المحاولة تلقائياً")
            except Exception:
                pass
        CAPTCHA[0] = "network"                               # no clicks while waiting
        end = time.time() + wait
        while time.time() < end:
            check_stop()
            LAST_ACTIVITY[0] = time.time()
            ctl.poll()
            ctl.write_status(state="waiting", task=f"network drop - retry in {max(0, int(end - time.time()))} s")
            _touch_pid()
            time.sleep(min(15, max(1, end - time.time())))
        CAPTCHA[0] = None
        if lvl >= len(NET_BACKOFF) - 1:
            log("  network: still down after every backoff step - restarting the game client")
            alerts.fire("on_server_offline", "اللعبة بقيت بلا اتصال بعد كل محاولات الانتظار — البوت يعيد تشغيل اللعبة")
            import subprocess, game_launcher
            for exe in ("MASS.exe", "UnityCrashHandler64.exe"):
                subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, timeout=30)
            time.sleep(6)
            try:
                if os.path.exists(game_launcher.LAST_TRY_FILE):
                    os.remove(game_launcher.LAST_TRY_FILE)
            except Exception:
                pass
            game_launcher.ensure_game_running(sleep)
            NET_STATE["level"] = 0
            return
        p = _net_dialog_button(g)
        if p:
            g.click_rel(*p)
            log("  network: pressed the dialog's retry/confirm button once")
        time.sleep(8)
        NET_STATE["level"] = 0 if maint else lvl + 1
    finally:
        smart.NETDROP[0] = 0
        CAPTCHA[0] = None
        if task_saved[0]:
            TASK_NOW[0] = time.time()
        CAPTCHA_BUSY[0] = False


RELOGIN_HIST = []        # v321: times of the last 'another device' kicks


def relogin_wait(g):
    """GUIDE-13: the game says the account was opened on another device. Wait relogin_cooldown_min minutes
    (default 10, dashboard) before reconnecting, so the owner can play on the other device without being kicked."""
    CAPTCHA_BUSY[0] = True
    task_saved = list(TASK_NOW)
    TASK_NOW[0] = 0
    try:
        mins = max(1, min(240, int((ctl.data or {}).get("relogin_cooldown_min") or 10)))
        # v321: two servers (or a server and a phone) on the same game account kick each other every few
        # minutes; each kick also closed the game client ('Game window closed' x6 on vps-01-main and
        # vps-04-c001 on 27 Nov). Repeated kicks within 3 hours double the wait (max 2 h) and warn the owner.
        now = time.time()
        RELOGIN_HIST[:] = [t for t in RELOGIN_HIST if now - t < 3 * 3600] + [now]
        n = len(RELOGIN_HIST)
        if n > 1:
            mins = min(120, max(mins, mins * 2 ** (n - 1)))
        log(f"The account was opened on another device - waiting {mins} min before logging in again"
            + (f" (kick {n} in 3 hours)" if n > 1 else "") + ".")
        try:
            smart.notify("info", f"دخل أحد للحساب من جهاز آخر — البوت ينتظر {mins} دقيقة ثم يعود")
        except Exception:
            pass
        if n == 3:
            try:
                msg = ("نفس حساب اللعبة مفتوح على جهاز أو سيرفر آخر: طُرد البوت 3 مرات خلال 3 ساعات. "
                       "إذا كان هذا الحساب يعمل على سيرفرين فهما يطردان بعضهما — اترك الحساب على سيرفر واحد فقط.")
                smart.notify("warn", msg)
                alerts.fire("bot_incident", msg, screenshot=False)
            except Exception:
                pass
        end = time.time() + mins * 60
        CAPTCHA[0] = "relogin"                               # no clicks while waiting
        while time.time() < end:
            check_stop()
            LAST_ACTIVITY[0] = time.time()
            ctl.poll()
            ctl.write_status(state="waiting", task=f"logged in on another device - back in {max(0, int((end - time.time()) / 60))} min")
            _touch_pid()
            time.sleep(30)
        CAPTCHA[0] = None
        for name in ("btn_confirm_blue", "btn_confirm_word"):
            p = g.find_image(name, 0.8)
            if p:
                g.click_rel(*p[0]); time.sleep(8)
                break
        else:
            g.click_rel(0.5, 0.62); time.sleep(8)            # the dialog's single button
        log("  relogin: reconnected after the cooldown")
    finally:
        smart.RELOGIN[0] = 0
        CAPTCHA[0] = None
        if task_saved[0]:
            TASK_NOW[0] = time.time()
        CAPTCHA_BUSY[0] = False


WAIT_JITTER = [0.0]     # TASK-08: +/- fraction applied to every wait (smart_schedule.jitter_percent)


def human_wait(sec, j):
    """v397, TASK-08: a wait the way a person waits. Before: every wait x a number spread EVENLY between 1-j and
    1+j - no person's reaction times look like that, and the short end (0.85 x) is where clicks came before the
    game had answered. Now: mostly close to the planned time, more often a little longer than shorter, never
    under 1-j/2, at most 1+3j - and about one wait in 50 has 'a look away' of 0.5-2.5 s on top.
    Only when the smart schedule is on (dashboard), as before; j is its jitter setting."""
    return sec                                               # v703: no random waits (owner's rule, 5 Dec: no human-like
                                                             # timing; the bot waits exactly what it needs)


def sleep(sec):
    captcha_watch()                                          # TASK-09 (checks every 10 s at most)
    try:
        session_watch(every=20)                              # v252: a disconnect in the middle of a task
    except Exception:
        pass
    if WAIT_JITTER[0] > 0 and sec > 0:
        sec = human_wait(sec, WAIT_JITTER[0])
    end = time.time() + sec
    while time.time() < end:
        check_stop()
        LAST_ACTIVITY[0] = time.time()
        quick_requests()
        time.sleep(0.1)


def _status_then_exit(**status):
    """v193: tell the dashboard, then exit - but never wait more than 15 s for GitHub.
    (14:02 on 25-11: write_status hung on the network, os._exit was never reached and the bot stayed dead.)"""
    import threading
    t = threading.Thread(target=lambda: ctl.write_status(**status), daemon=True)
    t.start()
    t.join(15)
    os._exit(RESTART_CODE)


def watchdog(limit=600):
    """If the bot shows no activity for `limit` seconds (stuck on a frozen window), restart it.

    v170: the limit was 3 minutes, which was reached by tasks that legitimately block for a while
    (an OCR subprocess, a slow window) - the bot then restarted 35 times in one night. It now
    warns at 2.5 minutes and restarts only after 10, naming the task that is stuck.
    """
    import threading
    warned = [0.0]
    slow_seen = [0.0, 0]          # v390: time of the last 'slow, not stuck' line and the match count then

    hung_since = [0.0]

    def game_hung_check():
        """v193: the game window stopped answering Windows (\"Not Responding\") for 3 minutes -> close it.
        The next round starts the game again."""
        try:
            hwnd = find_window()
            if hwnd and ctypes.windll.user32.IsHungAppWindow(hwnd):
                if not hung_since[0]:
                    hung_since[0] = time.time()
                    log_raw("  ! the game window is not responding - waiting up to 3 minutes")
                elif time.time() - hung_since[0] > 180:
                    log("! the game has been frozen for 3 minutes - closing it (it is started again)")
                    import subprocess
                    subprocess.run(["taskkill", "/IM", "MASS.exe", "/F"], capture_output=True, timeout=20,
                                   creationflags=0x08000000)
                    hung_since[0] = 0.0
            else:
                hung_since[0] = 0.0
        except Exception:
            pass

    def main_stack():
        """v375: where the main thread is waiting - written with a stuck report (they came with no log at all)."""
        try:
            import sys, traceback
            fr = sys._current_frames().get(threading.main_thread().ident)
            if not fr:
                return ""
            return " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                               for f in reversed(traceback.extract_stack(fr)[-6:]))
        except Exception:
            return ""

    def run():
        n = 0
        while True:
            time.sleep(15)
            n += 1
            try:                                  # v193: heartbeat for the external watchdog (watchdog.ps1)
                with open(HEARTBEAT_FILE, "w") as f:
                    f.write(f"{os.getpid()} {time.time():.0f}")
            except Exception:
                pass
            kb_guard.beat()
            if n % 4 == 0:
                game_hung_check()
            t0, tname = TASK_NOW[0], TASK_NOW[1]
            lim = TASK_LIMITS.get(str(tname or "").split(" ")[0], TASK_LIMIT)
            if t0 and time.time() - t0 > lim:
                log(f"! task '{tname}' has been running for over {lim // 60} minutes "
                    f"- aborting it and restarting the bot")
                _status_then_exit(state="restarting", task=f"{tname} took too long")
            quiet = time.time() - LAST_ACTIVITY[0]
            if quiet > 150 and time.time() - warned[0] > 300:
                warned[0] = time.time()
                log_raw(f"  ! no progress for {quiet / 60:.1f} minutes"
                        + (f" in task '{tname}'" if tname else "")
                        + f" - will restart after {limit // 60} minutes")
                st = main_stack()
                if st:
                    log_raw(f"    waiting in: {st}")
                try:                                         # v387: every stuck start since v360 had window capture on
                    import common as _c                      # (vps-01: 47 restarts) - switch it off, the screen grab works
                    if _c.CAPTURE.get("mode") == "window":
                        _c._capture_hung(f"no progress for {quiet / 60:.1f} minutes while reading the game window")
                except Exception:
                    pass
            if limit < quiet < 3 * limit and time.time() - VISION_BEAT[1] < 90:
                # v390: the eyes are still working (a picture match finished in the last 90 s) - the server is
                # slow, not stuck. A restart only throws the work away and begins the same slow look again
                # (vps-01-main: 66 restarts). Wait up to 3x the limit before giving up.
                if time.time() - slow_seen[0] > 300:
                    log_raw(f"  ! slow, not stuck: the bot is still looking at the screen "
                            f"({VISION_BEAT[0] - slow_seen[1]} picture matches since the last note, "
                            f"{perf_snapshot().get('match_ms')} ms each) - the server CPU is overloaded; "
                            f"waiting up to {3 * limit // 60} minutes")
                    slow_seen[0], slow_seen[1] = time.time(), VISION_BEAT[0]
            elif quiet > limit:
                log(f"! Kingbot was stuck for over {limit // 60} minutes"
                    + (f" in task '{tname}'" if tname else "") + ". Restarting ...")
                try:                                   # BRAIN-01: a stuck task is an incident (with a picture)
                    import brain
                    brain.record("stuck", f"no progress for {limit // 60} minutes", task=tname or "-",
                                 detail=main_stack() or None)
                    time.sleep(8)                      # let the screenshot upload before the restart
                    brain.upload(force=True)
                except Exception:
                    pass
                _status_then_exit(state="restarting")
    threading.Thread(target=run, daemon=True).start()


def idle(sec, **status):
    """Wait, while answering the dashboard. Raises NewSettings when new settings arrive."""
    end = time.time() + sec
    last_status = 0
    while time.time() < end:
        check_stop()
        LAST_ACTIVITY[0] = time.time()       # v333: a deliberate wait (paused / frozen / sleeping) is not "stuck" -
                                             # paused from the dashboard was restarted every 10 min (vps-01-main 28 Nov)
        _, changed = ctl.poll()
        ctl.screenshot_if_asked()
        probe_if_asked()
        action_if_asked()
        if smart.signed_out():                               # v258: signed out - stop answering the game
            return
        if game_login.find_login_window():                   # v262: the game waits for a login - no clicks
            return
        claude_channel.check(sleep)
        captcha_watch()                                      # TASK-09
        shield_watch()
        recall_watch()
        attack_watch()
        session_watch()
        stream_keeper()
        observer_keeper()
        rn = (ctl.data or {}).get("run_now")
        if rn and rn != getattr(ctl, "run_now_done", None):
            ctl.run_now_done = rn
            RUN_NOW[0] = True
            kb_guard.command("run_now", rn, "run_now", "running", "round started")
            log("Dashboard asked for a round right now.")
            raise NewSettings()
        if status.get("state") == "waiting" and in_daily_pause():
            return                                           # daily pause starts now
        if status.get("state") == "waiting":
            rally_probe_watch()
            if not smart.PARKED[0]:                          # v703 (owner, 8 Dec): the tavern watch went back into the
                tavern_watch()                               # city every 9 min while the bot waited on the zoomed-out
            help_watch()                                     # map (Space, Space refused x5, 'tavern did not open'); the
                                                             # tavern is visited in the rounds
        if status.get("state") == "waiting" and army_back():
            raise ArmyBack()
        if local_version() != START_VER[0]:
            log("New Kingbot version found. Restarting ...")
            sys.exit(RESTART_CODE)
        if time.time() - last_status > 30:          # v148: the dashboard looked late with 60 s
            ctl.write_status(**status)
            _touch_pid()                            # v168: heartbeat for the single-instance lock
            last_status = time.time()
        if changed or getattr(ctl, "pending_change", False):
            ctl.pending_change = False
            raise NewSettings()
        LAST_ACTIVITY[0] = time.time()
        time.sleep(1)


def probe_if_asked():
    d = ctl.data or {}
    req = d.get("probe_request")
    if not req or req == getattr(ctl, "probe_done", None) or not ctl.root:
        return
    ctl.probe_done = req
    kb_guard.command("probe", req, "probe", "received")
    g = get_game()
    if g is None:
        log("! Probe skipped: game window not found.")
        kb_guard.command("probe", req, "probe", "failed", "game window not found")
        return
    import control, server_config
    sent = []
    def save(name, path):                                    # v252: ctl.root is a GitHub address, not a folder
        folder = os.path.dirname(server_config.path("screen"))
        if control._gh_put_bytes(f"{folder}/{name}.jpg", control._seal_bytes(open(path, "rb").read()), "bot: probe " + name):
            sent.append(name)
    log("Taking probe screenshots for Claude ...")
    kb_guard.command("probe", req, "probe", "running")
    kb_guard.routine("probe")
    try:
        smart.probe_screens(g, sleep, save)
        kb_guard.command("probe", req, "probe", "done" if sent else "failed", f"{len(sent)} picture(s): " + ", ".join(sent))
    except (Stop, SystemExit, pyautogui.FailSafeException):
        raise
    except Exception as e:
        kb_guard.command("probe", req, "probe", "failed", repr(e)[:150])
        kb_guard.error(f"probe: {e!r}")
    finally:
        kb_guard.routine(None)



# ---------------- v144: live stream keeper (OBS virtual camera -> VDO.Ninja in a minimized Chrome) ----------------
OBS_EXE = r"C:\Users\Administrator\obs-studio\bin\64bit\obs64.exe"
CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
_STREAM_LAST = [0.0]


def _proc_running(image, title_part=None):
    import subprocess
    try:
        args = ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"] + (["/V"] if title_part else [])
        out = subprocess.run(args, capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout
        if title_part:
            return any(title_part.lower() in line.lower() for line in out.splitlines())
        return image.lower() in out.lower()
    except Exception:
        return True                                          # unknown -> do not start a second copy


def stream_keeper(force=False):
    """v192: the live stream is run by stream_bot.py (its own process). It starts and stops OBS and the
    Chrome sender by itself when the dashboard pauses, freezes or resumes the bot. Here we only make sure
    that stream_bot.py is running (checked at most once a minute)."""
    import subprocess, sys
    if not force and time.time() - _STREAM_LAST[0] < 60:
        return
    _STREAM_LAST[0] = time.time()
    try:
        pid_file = os.path.join(BASE, "stream_bot.pid")
        try:
            pid = int(open(pid_file, encoding="utf-8").read().strip())
        except Exception:
            pid = 0
        if pid:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                 text=True, timeout=15, creationflags=0x08000000).stdout
            if str(pid) in out:
                # v193: stream_bot.py was updated after this copy started -> replace it with the new code
                try:
                    import hashlib                           # v351: the update keeps old file times - compare content
                    h = hashlib.sha1(open(os.path.join(BASE, "stream_bot.py"), "rb").read()).hexdigest()
                    hf = os.path.join(BASE, "stream_bot.sha1")
                    try:
                        old_h = open(hf, encoding="utf-8").read().strip()
                    except Exception:
                        old_h = ""
                    changed = old_h != h or os.path.getmtime(os.path.join(BASE, "stream_bot.py")) > os.path.getmtime(pid_file) + 5
                    if changed:
                        open(hf, "w", encoding="utf-8").write(h)
                    if changed:
                        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=30,
                                       creationflags=0x08000000)
                        log("  stream: stream_bot.py was updated - restarting it")
                        pid = 0
                except Exception:
                    pass
                if pid:
                    return
        exe = sys.executable
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        subprocess.Popen([w if os.path.exists(w) else exe, os.path.join(BASE, "stream_bot.py")], cwd=BASE,
                         creationflags=0x00000008 | 0x08000000 | 0x00004000)   # v390: + BELOW_NORMAL (as before:
        #                                                      it used to inherit that from the scheduled task)
        log("  stream: stream_bot.py started (live stream follows the dashboard)")
    except Exception as e:
        log(f"  ! stream keeper failed: {e!r}")


_HELPER_LAST = {}


def helper_keeper(name, what, force=False):
    """v488: keeps one helper program running (observer.py, doctor.py): started when it is not there, restarted
    when its file changed (an update), left off when the dashboard switched it off (settings -> <name>.enabled
    == false; the helper reads the same switch and stops by itself). Looked at once a minute at most."""
    import subprocess, sys
    if not force and time.time() - _HELPER_LAST.get(name, 0) < 60:
        return
    _HELPER_LAST[name] = time.time()
    try:
        if ((ctl.data or {}).get(name) or {}).get("enabled") is False:
            return
        try:
            pid = int(open(os.path.join(BASE, name + ".pid"), encoding="utf-8").read().strip())
        except Exception:
            pid = 0
        if pid:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                 text=True, timeout=15, creationflags=0x08000000).stdout
            if str(pid) in out:
                try:
                    import hashlib
                    h = hashlib.sha1(open(os.path.join(BASE, name + ".py"), "rb").read()).hexdigest()
                    try:                                     # v498: a helper also runs smart.py / common.py - after ANY update
                        h += "-" + open(os.path.join(BASE, "version.json"), encoding="utf-8").read().strip()   # it starts again
                    except Exception:                        # (the observer kept W85's resources with the old code, 2 Dec)
                        pass
                    hf = os.path.join(BASE, name + ".sha1")
                    try:
                        old_h = open(hf, encoding="utf-8").read().strip()
                    except Exception:
                        old_h = ""
                    if old_h != h:
                        open(hf, "w", encoding="utf-8").write(h)
                        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=30,
                                       creationflags=0x08000000)
                        log(f"  {name}: {name}.py was updated - restarting it")
                        pid = 0
                except Exception:
                    pass
                if pid:
                    return
        exe = sys.executable
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        subprocess.Popen([w if os.path.exists(w) else exe, os.path.join(BASE, name + ".py")], cwd=BASE,
                         creationflags=0x00000008 | 0x08000000 | 0x00004000)
        log(f"  {name}: {name}.py started ({what})")
    except Exception as e:
        log(f"  ! {name} keeper failed: {e!r}")


def observer_keeper(force=False):
    helper_keeper("observer", "read-only eyes: resources, screen state, own upload", force)
    helper_keeper("doctor", "watches for a bot that is alive but not playing; reports and cures", force)


# ---------------- v145: keep the screen alive after Remote Desktop disconnects (tscon to console) ----------------
_KEEP_LAST = [0.0]


def _set_resolution(w, h):
    import ctypes
    from ctypes import wintypes

    class DEVMODE(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                    ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG), ("dmDisplayOrientation", wintypes.DWORD),
                    ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                    ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                    ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD),
                    ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if not ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
        return False
    if (dm.dmPelsWidth, dm.dmPelsHeight) == (w, h):
        return True
    dm.dmPelsWidth, dm.dmPelsHeight = w, h
    dm.dmFields = 0x00080000 | 0x00100000
    return ctypes.windll.user32.ChangeDisplaySettingsW(ctypes.byref(dm), 0) == 0


def no_sleep():
    """v146: the server's own screen must never sleep, blank or lock while the bot plays on it."""
    import ctypes, subprocess
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000002 | 0x00000001)   # continuous, display, system
        ctypes.windll.user32.SystemParametersInfoW(0x0011, 0, None, 3)                         # screen saver off
    except Exception:
        pass
    if not getattr(no_sleep, "done", False):
        no_sleep.done = True
        for args in (["powercfg", "/change", "monitor-timeout-ac", "0"], ["powercfg", "/change", "standby-timeout-ac", "0"],
                     ["powercfg", "/change", "monitor-timeout-dc", "0"]):
            try:
                subprocess.run(args, capture_output=True, timeout=20, creationflags=0x08000000)
            except Exception:
                pass
        log("  keep-screen: screen sleep, screen saver and standby switched off")


def keep_screen_alive():
    """When Remote Desktop disconnects, Windows switches the session's screen off and the bot is blind.
    tscon moves this session to the server's own console: the screen stays on and the bot keeps playing.
    Connecting again with Remote Desktop takes the session back as usual."""
    import ctypes, subprocess
    st = ((ctl.data or {}).get("keep_screen") or {})
    if st.get("enabled", True) is False:
        return False
    if time.time() - _KEEP_LAST[0] < 25:
        return False
    _KEEP_LAST[0] = time.time()
    no_sleep()
    try:
        sid = ctypes.c_ulong()
        ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Sysnative" if sys.maxsize <= 2**32 else "System32", "tscon.exe")
        r = subprocess.run([exe, str(sid.value), "/dest:console"], capture_output=True, text=True, timeout=30, creationflags=0x08000000)
        log(f"  keep-screen: session {sid.value} moved to the server console (rc {r.returncode}) {(r.stdout + r.stderr).strip()[:120]}")
        time.sleep(6)
        for w, h in ((1280, 800), (1280, 1024), (1280, 720), (1366, 768)):
            if _set_resolution(w, h):
                log(f"  keep-screen: screen {w}x{h}")
                break
        time.sleep(3)
        try:
            g = get_game()
            if g:
                g.focus()
        except Exception:
            pass
        return r.returncode == 0
    except Exception as e:
        log(f"  ! keep-screen failed: {e!r}")
        return False


SESSION_WATCH = [0.0]


def keep_screen_alive_ok():
    """v252: after a 'screen grab failed', only call tscon when the session really is disconnected
    (a black/locked screen with an active session is not fixed by tscon and used to loop)."""
    if kb_guard.session_disconnected():
        return False
    try:
        g = get_game()
        if g:
            g.screenshot()
        return True
    except Exception:
        return keep_screen_alive()


def session_disconnected():
    """True when this Windows session has no input desktop because Remote Desktop is disconnected.

    WTSQuerySessionInformation(WTSConnectState): 0 = active, 4 = disconnected.
    """
    try:
        import ctypes
        from ctypes import wintypes
        sid = wintypes.DWORD()
        ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
        buf, n = ctypes.POINTER(ctypes.c_void_p)(), wintypes.DWORD()
        if not ctypes.windll.wtsapi32.WTSQuerySessionInformationW(None, sid.value, 8, ctypes.byref(buf), ctypes.byref(n)):
            return False
        try:
            return ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] == 4
        finally:
            ctypes.windll.wtsapi32.WTSFreeMemory(buf)
    except Exception:
        return False


SIGNOUT_STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signout_sched.json")


def signout_due():
    """v258: dashboard 'sign_out_schedule' {enabled, time_local 'HH:MM', tz_min, time_utc, days [0..6] (Mon=0 in the
    owner's own week, empty = every day)}.
    Due once per day, from that time until 60 minutes after it."""
    cfg = (ctl.data or {}).get("sign_out_schedule") or {}
    if not cfg.get("enabled") or not cfg.get("time_utc"):
        return False
    try:                                                     # the owner's own clock when tz_min is sent
        local = cfg.get("time_local") and cfg.get("tz_min") is not None
        tz = int(cfg["tz_min"]) if local else 0
        hh, mm = (int(x) for x in str(cfg["time_local"] if local else cfg["time_utc"]).split(":")[:2])
    except Exception:
        return False
    now = datetime.datetime.utcnow() + datetime.timedelta(minutes=tz)     # days / time are the owner's
    days = cfg.get("days") or []
    if days and now.weekday() not in days:
        return False
    at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if not (at <= now < at + datetime.timedelta(minutes=60)):
        return False
    st = load_json(SIGNOUT_STATE, {})
    if st.get("day") == now.strftime("%Y-%m-%d"):
        return False
    save_json(SIGNOUT_STATE, {"day": now.strftime("%Y-%m-%d")})
    log(f"Scheduled sign-out ({cfg.get('time_local') or cfg.get('time_utc')}).")
    return True


def _save_action_done(cid):
    """Before an exit: remember the action so the restarted bot does not run it again."""
    try:
        open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "action_done.txt"), "w").write(str(cid))
    except Exception:
        pass


def logout_game(g, cid=None):
    """ADM-03: stop field work first (the current activity has already ended - actions run between
    activities; no new march is sent), then Settings > Account > Sign out with its confirmation."""
    kb_guard.routine("logout_game")
    kb_guard.command("action", cid, "logout_game", "running", "جاري تسجيل الخروج من اللعبة")
    ctl.write_status(state="working", task="جاري تسجيل الخروج من اللعبة")
    res = smart.sign_out(g, sleep, "dashboard")
    kb_guard.routine(None)
    if res == "done":
        kb_guard.command("action", cid, "logout_game", "done", "تم تسجيل الخروج من اللعبة")
        ctl.write_status(state="paused", task="تم تسجيل الخروج من اللعبة")
    return res


def conduct_stop_wait():
    """URGENT-02: the Conduct safety stop - no game actions; answer the dashboard; re-read the score every 3 hours."""
    import json as _j
    info = load_json(smart.CONDUCT_STOP_FILE, {}) or {}
    if info.get("until"):                                    # v397: a cool-down - it ends by itself
        log(f"Conduct cool-down ({info.get('why')}): the bot does nothing in the game until {info.get('until_text')}.")
    else:
        log(f"Conduct safety stop: score {info.get('score')} <= {info.get('limit')} - the bot does nothing in the game until you resume it.")
    last = time.time()
    while smart.conduct_stopped():
        check_stop()
        LAST_ACTIVITY[0] = time.time()                       # v303: a deliberate wait is not "stuck"
        try:
            ctl.poll()
            ctl.screenshot_if_asked()
            action_if_asked()
        except (Stop, SystemExit):
            raise
        except Exception:
            pass
        ctl.write_status(state="paused", task=(f"Conduct cool-down until {info.get('until_text')} ({info.get('why')})"
                                               if info.get("until") else
                                               f"Conduct safety stop ({info.get('score')}/100 <= {info.get('limit')})"))
        if time.time() - last > 2 * 3600 and not info.get("until"):    # v486: every 2 hours (was 3) - the stop ends by itself above the limit
            last = time.time()
            try:
                g = get_game()
                if g:
                    conduct_watch(g, sleep, stop_below=info.get("limit") or 80)
            except Exception:
                pass
        time.sleep(30)


def signed_out_wait():
    """The account is signed out: click nothing. Answer the dashboard and look at the screen every 2 minutes -
    when the city or the map shows again, someone logged in and the bot works again."""
    log("The game account is signed out - the bot waits (no clicks) until someone logs in again.")
    try:
        import control as _c
        _c.private_hold_begin("signed out")                  # v508 PRIV-01
    except Exception:
        pass
    last_look = 0
    while smart.signed_out():
        check_stop()
        LAST_ACTIVITY[0] = time.time()                       # v303: a deliberate wait is not "stuck"
        try:
            ctl.poll()
            ctl.screenshot_if_asked()
            action_if_asked()
        except (Stop, SystemExit):
            raise
        except Exception:
            pass
        if time.time() - last_look > 120:
            last_look = time.time()
            try:
                g = get_game()
                if g and float(g.screenshot().mean()) < 8:           # v543: a black desktop (Remote Desktop closed)
                    import common as _cm3
                    log("  signed out: the game picture is black - nothing can be read")
                    _cm3.console_attach(log)
                if g and smart.what_screen(g) in ("city", "map"):
                    smart.clear_signed_out("the game is logged in again")
                    break
            except Exception:
                pass
            ctl.write_status(state="paused", task="signed out of the game - waiting for a new login")
        time.sleep(15)


def login_wait():
    """v262 LOGIN-01: the game shows its Log In window (new account, never signed in). Click nothing in the game;
    the dashboard shows a form, the customer sends the email and then the code (actions game_login_email /
    game_login_code, done by game_login.py). Ends when the Log In window is gone."""
    log("The game is waiting for a login (Log In window) - the bot waits for the email + code from the dashboard.")
    try:
        import control as _c
        _c.private_hold_begin("login window")                # v508 PRIV-01: no account data leaves the server now
    except Exception:
        pass
    if game_login.STATE.get("stage") in ("", "logged_in"):
        game_login.set_stage("need_email", "اللعبة تنتظر تسجيل الدخول - أدخل البريد من لوحة التحكم")
        try:
            smart.notify("info", "الحساب على هذا السيرفر يحتاج تسجيل دخول في اللعبة - افتح لوحة التحكم وأدخل البريد ثم الكود.")
        except Exception:
            pass
    last = 0
    while game_login.find_login_window(15):
        check_stop()
        LAST_ACTIVITY[0] = time.time()                       # v303: waiting for the customer's email/code is not "stuck"
        try:
            session_watch()                                  # v269: keep the screen alive (Remote Desktop closed)
            ctl.poll()
            ctl.screenshot_if_asked()
            action_if_asked()
        except (Stop, SystemExit):
            raise
        except Exception:
            pass
        if time.time() - last > 60:
            last = time.time()
            ctl.write_status(state="paused", task="بانتظار تسجيل الدخول في اللعبة من لوحة التحكم")
            try:
                observer_keeper()                            # v510: helpers pick up a new version during the wait too
            except Exception:
                pass
            busy = game_login.STATE.get("stage") in ("sending_code", "code_sent", "logging_in") and \
                time.time() - game_login.stage_age_start() < 15 * 60      # v326: never restart mid-login
            try:                                             # v266: a fix for the login itself can arrive meanwhile
                if busy:
                    pass
                elif local_version() != START_VER[0] or (int(time.time() // 60) % 5 == 0 and check_and_update(log)):
                    sys.exit(RESTART_CODE)
            except SystemExit:
                raise
            except Exception:
                pass
        time.sleep(5)
    if game_login.STATE.get("stage") not in ("", "logged_in"):
        game_login.set_stage("logged_in", "نافذة الدخول أُغلقت")
    log("The Log In window is gone - the bot works again.")
    try:
        import control as _c
        _c.private_hold_login()                              # v508: held back until the governor profile is read
    except Exception:
        pass
    ctl.write_status(state="working", task="تم تسجيل الدخول - يبدأ العمل")
    time.sleep(10)


def _after_console():
    """Screen size + game focus once the session is on the console again."""
    for w, h in ((1280, 800), (1280, 1024), (1280, 720), (1366, 768)):
        if _set_resolution(w, h):
            log(f"  keep-screen: screen {w}x{h}")
            break
    time.sleep(2)
    g = get_game()
    if g:
        g.focus()


def session_watch(every=60):
    """v170: the screen goes off when Remote Desktop disconnects, and then every click is lost
    (the pointer stays at 0,0). v252: kb_guard.session_guard - tscon with a 20 s timeout, the result is
    checked, and failures back off 1 / 2 / 5 / 10 minutes instead of hanging or looping every minute."""
    if time.time() - SESSION_WATCH[0] < every:
        return kb_guard.HEALTH.get("session") != "disconnected"
    SESSION_WATCH[0] = time.time()
    if ((ctl.data or {}).get("keep_screen") or {}).get("enabled", True) is False:
        return True
    no_sleep()
    return kb_guard.session_guard(log, after_ok=_after_console)


# v395: the alliance button is not here - its dot is nearly always on (help / war counts), the bot went in every
# 45 min; Gifts and Territory are checked by their own dots inside the window on the normal schedule
BADGE_OF = {"mails": "mail", "read_mail": "mail",
            "events": "events", "event_claims": "events", "vip_chests": "vip"}     # commanders / settings dots: ignored
BADGE_RUN = {}


RUN_TASK_OK = ("city_upgrade", "city_research", "repair_wall", "read_city_hall", "build_new", "rally_fort", "attack_barbarians", "chain_barbarians", "gather", "tavern", "merchant", "alliance_help", "collect_city",
               "vip_chests", "train_troops", "train", "attack_baulur", "auto_shield", "fill_pass", "conduct_watch", "sunset_canyon", "materials", "tavern_legendary", "upgrade_city_hall", "build_upgrade", "alliance_gifts", "alliance_center", "research", "daily_objectives", "events", "read_commanders", "gather_gems", "leader_resource_point", "marker_probe", "heal_wounded", "flag_credit", "leader_members",
               "quest_rewards", "vip_gem_supply", "lucerne_scrolls", "expedition_rewards", "travelers_tales", "chat_with_hero", "dispatch")
NO_GAME_ACTIONS = ("conduct_resume", "purge_characters", "install_obs", "update_now", "health_override", "health_clear_blacklist")


def action_if_asked():
    """v110: one-off actions from the dashboard: read_characters / switch_character."""
    d = ctl.data or {}
    req = d.get("action_request")
    if not isinstance(req, dict) or not req.get("id"):
        return
    if getattr(ctl, "action_done", None) is None:
        try:
            ctl.action_done = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "action_done.txt")).read().strip()
        except Exception:
            ctl.action_done = ""
    if str(req.get("id")) == str(ctl.action_done):
        return
    ctl.action_done = req["id"]
    try:
        open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "action_done.txt"), "w").write(str(req["id"]))
    except Exception:
        pass
    do = req.get("do")
    kb_guard.command("action", req["id"], do, "received")
    try:                                                     # v427: an old order (lost settings, other server) is never run
        import datetime as _dt
        _s = str(req.get("id"))[:14]
        if len(_s) == 14 and _s.isdigit():
            _age = (_dt.datetime.utcnow() - _dt.datetime.strptime(_s, "%Y%m%d%H%M%S")).total_seconds()
            if _age > 1800:
                log(f"old dashboard action {do} ({int(_age // 60)} min) ignored")
                kb_guard.command("action", req["id"], do, "failed", "old order, ignored")
                return
        _sid = str(req.get("sid") or "")
        if _sid:
            import server_config
            if _sid != server_config.server_id():
                log(f"dashboard action {do} for {_sid} ignored (this is {server_config.server_id()})")
                kb_guard.command("action", req["id"], do, "failed", "other server")
                return
    except Exception as e:
        log(f"action age check: {e}")
    if do in ("game_login_email", "game_login_code"):        # v262 LOGIN-01: no game window needed, never log the data
        log(f"Dashboard action: {do}")
        kb_guard.command("action", req["id"], do, "running", "")
        try:                                                 # v269: a disconnected Remote Desktop leaves no screen to read
            session_watch(0)
        except Exception:
            pass
        res = game_login.handle(req)
        kb_guard.command("action", req["id"], do, "done" if res == "done" else "failed",
                         "" if res == "done" else res)
        try:
            import control
            control.CITY["action_done"] = str(req["id"])
            ctl.write_status(state="paused", task="تسجيل الدخول في اللعبة: " + (game_login.STATE.get("detail") or do))
        except Exception:
            pass
        return
    if do in NO_GAME_ACTIONS:                                # URGENT-02/03, v303: no game window needed
        log(f"Dashboard action: {do}")
        res = _do_action(None, req)
        _save_action_done(req.get("id"))
        kb_guard.command("action", req["id"], do, "failed" if str(res or "").startswith("failed") else "done",
                         str(res or "") if str(res or "").startswith("failed") else "")
        try:
            import control
            control.CITY["action_done"] = str(req["id"])
            ctl.write_status(state="working", task=f"dashboard: {do} done")
        except Exception:
            pass
        return
    steps_in = req.get("steps") if do == "multi" and isinstance(req.get("steps"), list) else [req]
    try:
        login_up = bool(game_login.find_login_window(5))
    except Exception:
        login_up = False
    if login_up:                                             # v307: the game waits for a login - never click into it
        ok_steps = [st for st in steps_in if st.get("do") in NO_GAME_ACTIONS]
        log(f"Dashboard action: {do} - the game is waiting for a login, only "
            + (", ".join(st.get("do") for st in ok_steps) or "nothing") + " can run now")
        for st in ok_steps:
            try:
                _do_action(None, st)
            except Exception as e:
                log(f"  ! {st.get('do')}: {e!r}")
        _save_action_done(req.get("id"))
        skipped = [st.get("do") for st in steps_in if st not in ok_steps]
        kb_guard.command("action", req["id"], do, "failed" if skipped else "done",
                         ("اللعبة تنتظر تسجيل الدخول - أعد المحاولة بعد الدخول: " + ", ".join(skipped)) if skipped else "")
        return
    g = get_game()
    if g is None:
        kb_guard.command("action", req["id"], do, "failed", "game window not found")
        return
    log(f"Dashboard action: {do}")
    steps = steps_in
    import control
    results = []
    for i, step in enumerate(steps[:12]):
        try:
            control.CITY["action_progress"] = {"id": str(req["id"]), "step": i, "of": len(steps), "do": step.get("do")}
            if do == "multi":
                ctl.write_status(state="working", task=f"assistant: {step.get('do')} ({i + 1}/{len(steps)})")
                log(f"  assistant step {i + 1}/{len(steps)}: {step.get('do')}")
        except Exception:
            pass
        kb_guard.command("action", req["id"], do, "running",
                         f"step {i + 1}/{len(steps)}: {step.get('do')}" if do == "multi" else "")
        kb_guard.routine("action:" + str(step.get("do")))
        try:
            res = _do_action(g, step)
        finally:
            kb_guard.routine(None)
        if res and res != "done":
            results.append(f"{step.get('do')}: {res}")
    final = "done" if not results else ("failed" if len(results) == len(steps[:12]) else "partial")
    kb_guard.command("action", req["id"], do, final, "; ".join(results)[:200])
    try:                                                     # v137: tell the dashboard at once
        control.CITY["action_progress"] = {"id": str(req["id"]), "step": len(steps), "of": len(steps)}
        control.CITY["action_done"] = str(req["id"])
        ctl.write_status(state="working", task=f"dashboard: {do} {final}")
    except Exception:
        pass


# TASK-17: the dashboard may only press these. There is no free (X, Y) tap: a free tap could hit
# gems / INSTANT / purchase buttons or the Settings page, which the owner's rules forbid.
SAFE_TAPS = ("back", "close_popups", "gem_no", "city_map")


def safe_tap(g, target):
    from common import close_gem_dialogs, recover_screen, press_key
    if target not in SAFE_TAPS:
        log(f"  ! safe_tap: '{target}' is not on the safe list - nothing pressed")
        return False
    g.focus()
    if target == "gem_no":
        close_gem_dialogs(g)                 # presses NO only
    elif target == "back":
        press_key("esc")                     # refused by press_key when nothing is open (ESC = quit dialog)
    elif target == "close_popups":
        recover_screen(g)                    # NO on gem windows, BACK arrow, ESC - back to the plain view
    elif target == "city_map":
        press_key("space")                   # refused by press_key when a panel is open
    sleep(1)
    close_gem_dialogs(g)
    return True


def _do_action(g, req):
    """v142: one dashboard / assistant action."""
    do = req.get("do")
    try:
        if do == "read_resources":
            smart.read_resources(g, sleep)
        elif do == "read_marches":
            smart.read_marches(g, sleep)
        elif do == "read_characters":
            import control
            if smart.read_characters(g, sleep) is False or not control.CITY.get("characters"):   # v707: say it, not "done"
                return "failed: the characters page was not read"
        elif do == "feedback":
            kinds = {"problem": "مشكلة", "idea": "اقتراح", "complaint": "شكوى", "other": "رسالة"}
            smart.notify("info", f"{kinds.get(req.get('kind'), 'رسالة')} من لوحة التحكم: {str(req.get('text', ''))[:1500]}")
        elif do == "learn_city":
            # v150: dashboard button "learn my city" - map every building by name for this character
            ctl.write_status(state="working", task="city: learning the buildings")
            found = smart.learn_city(g, sleep)
            smart.notify("info", "تعلّم المدينة: " + (", ".join(sorted(found)) if found else "لم يتعرّف على أي مبنى"))
        elif do == "learn_element":
            # v180: turn the last failed click into a template + registry entry
            ctl.write_status(state="working", task="ui: learning the last failed element")
            name = smart.learn_element_from_failure(g, sleep)
            smart.notify("info", ("تعلّم عنصرًا جديدًا: " + name) if name else "لا يوجد فشل صالح للتعلّم منه")
        elif do == "read_queues":                                # v197: Queue Overview read, for the live monitor
            ctl.write_status(state="working", task="reading the Queue Overview")
            queue_manager.scan(g, sleep, force=True)           # v352: "read now" always reads the panel
        elif do == "queue_manager":                              # v197: run the queue task now (dashboard / test)
            t = next((x for x in city.expand(queue_tasks(list((ctl.data or {}).get("tasks") or [])))
                      if x.get("routine") == "queue_manager"), {})
            if isinstance(req.get("opts"), dict):                 # a one-off test with other switches
                t = dict(t, **req["opts"])
            import inspect
            params = inspect.signature(queue_manager.run).parameters
            ctl.write_status(state="working", task="queue manager")
            queue_manager.run(g, sleep, **{k: v for k, v in t.items() if k in params and k not in ("g", "sleep")})
        elif do in ("capture_screen", "safe_tap"):               # TASK-17: live screenshot + safe button list only
            ok = safe_tap(g, req.get("target")) if do == "safe_tap" else True
            sleep(2)
            up = ctl.upload_screen("bot: screenshot (" + do + ")")
            log(f"  {do}{' ' + str(req.get('target')) if do == 'safe_tap' else ''}: "
                + ("done" if ok else "refused") + (", picture uploaded" if up else ", picture upload failed"))
        elif do == "purge_characters":                             # URGENT-03: clear this server's cached characters
            smart.purge_characters("dashboard")
        elif do == "conduct_resume":                               # URGENT-02: the owner resumes after a Conduct safety stop
            smart.conduct_clear("resumed from the dashboard")
        elif do in ("health_override", "health_clear_blacklist"):  # v617: the operator's account-health buttons
            health_link.action(do, req)
        elif do == "survey_city":                                  # v455: read every building and its level now
            ctl.write_status(state="working", task="city survey: reading the buildings and their levels")
            smart.survey_city(g, sleep, force=True)
        elif do == "survey_research":                              # v465: read every technology and its level now
            ctl.write_status(state="working", task="research survey: reading the technologies and their levels")
            smart.survey_research(g, sleep, force=True)
        elif do == "read_city_hall":                               # v343: read the City Hall level now
            smart.read_city_hall(g, sleep)
        elif do == "read_conduct":                                 # URGENT-02: read the Conduct Score now
            if not g:
                return "conduct not read"
            tk = next((x for x in ((ctl.data or {}).get("tasks") or []) if x.get("routine") == "conduct_watch"), None) or {}
            conduct_watch(g, sleep, **{k: tk[k] for k in ("notify_below", "stop_below", "field_hold_hours") if k in tk})   # v618: the
            # dashboard button now takes the same path as the activity: trend, the safety stop and account health
        elif do in ("sign_out", "logout_game"):                   # v258 / ADM-03: dashboard button
            return logout_game(g, req.get("id"))
        elif do == "rollback":                                   # ADM-02: back to the previous version
            import updater, control
            v = updater.rollback(req.get("version"), log)
            if not v:
                return "failed: no older backup on this server"
            control.CITY["action_done"] = str(req.get("id", ""))
            kb_guard.command("action", req.get("id"), "rollback", "done", f"back to v{v} - updates held")
            _save_action_done(req.get("id"))
            _status_then_exit(state="restarting", task=f"rolled back to v{v}")
        elif do == "release_updates":                            # ADM-02: undo the rollback hold
            import updater
            updater.unpin()
            log("  updates released - the next check installs the newest version")
        elif do == "update_now":                                 # ADM-02: check GitHub now
            import updater, control                              # v267: 'control' is local in this function
            updater.NO_WAIT[0] = True                            # v408: the owner asked - no staged-rollout wait
            try:
                got = updater.check_and_update(log)
            finally:
                updater.NO_WAIT[0] = False
            if got:
                control.CITY["action_done"] = str(req.get("id", ""))
                kb_guard.command("action", req.get("id"), "update_now", "done", "new version installed - restarting")
                _save_action_done(req.get("id"))
                _status_then_exit(state="restarting", task="installing an update")
        elif do == "install_obs":                                # v289: OBS for the live stream on a new server
            import subprocess
            ps1 = os.path.join(BASE, "tools", "install_obs.ps1")
            log("Installing OBS Studio for the live stream (tools/install_obs.ps1) ...")
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1],
                                   capture_output=True, timeout=1200, creationflags=0x08000000)
                out = (r.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-6:]
                err = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
                for ln in out + err:
                    log("  obs install: " + ln[:160])
                if r.returncode != 0:
                    return "failed: install_obs exit " + str(r.returncode)
            except Exception as e:
                log(f"  ! obs install failed: {e!r}")
                return "failed: " + repr(e)[:100]
        elif do == "signed_in":                                  # the owner logged in again
            smart.clear_signed_out("dashboard")
        elif do == "vision_scan":                                # v254: learn every picture visible on this screen
            import common, glob
            names = sorted({os.path.splitext(os.path.basename(f))[0] for d in (common.TEMPL_DIR, common.BUILTIN_DIR)
                            for f in glob.glob(os.path.join(d, "*.png"))})
            img = g.screenshot()
            before = len(common._scale_table().get(f"{g.w}x{g.h}", {}))
            for n in names:
                common.wide_reset(f"{g.w}x{g.h}", n)
                g.find_image(n, 0.82, img=img)
            after = len(common._scale_table().get(f"{g.w}x{g.h}", {}))
            log(f"  vision_scan: {len(names)} pictures checked, {max(0, after - before)} learned on this screen")
        elif do == "test_alert":                                 # TASK-18: dashboard "Send test alert"
            ok = alerts.fire("test", "رسالة تجريبية من لوحة التحكم — التنبيهات تعمل", screenshot=True, wait=True)
            log("  test alert " + ("sent" if ok else "not sent"))
        elif do == "close_game":                                 # v613 (owner): close the game while the bot is paused
            import subprocess
            log("  closing the game client (dashboard request) - the bot stays paused")
            for exe in ("MASS.exe", "UnityCrashHandler64.exe"):
                subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, timeout=30)
            ctl.write_status(state="paused", task="the game is closed (owner's request)")
            smart.notify("info", "أُغلقت اللعبة بطلب من لوحة التحكم — البوت موقوف")
        elif do == "restart_game":                               # MOD-03: assistant quick server control
            ctl.write_status(state="working", task="restarting the game (from the dashboard)")
            log("  restarting the game client (dashboard request)")
            import subprocess, game_launcher
            for exe in ("MASS.exe", "UnityCrashHandler64.exe"):
                subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True)
            sleep(6)
            try:
                if os.path.exists(game_launcher.LAST_TRY_FILE):
                    os.remove(game_launcher.LAST_TRY_FILE)       # start again at once, not after the 90 s guard
            except Exception:
                pass
            game_launcher.ensure_game_running(sleep)
            smart.notify("info", "أُعيد تشغيل اللعبة بطلب من لوحة التحكم")
            return
        elif do == "restart_bot":                                # MOD-03: assistant quick server control
            import control
            log("Restarting Kingbot (dashboard request) ...")
            try:
                control.CITY["action_done"] = str(req.get("id", ""))
                kb_guard.command("action", req.get("id"), "restart_bot", "done", "the bot restarts now")
                _save_action_done(req.get("id"))                # do not restart again after the restart
                ctl.write_status(state="working", task="restarting the bot (from the dashboard)")
            except Exception:
                pass
            sys.exit(RESTART_CODE)
        elif do == "read_profile":
            smart.read_profile(g, sleep)
        elif do == "recall_march":                               # v710 Phase 1: "Call home" on one march card
            import flag_credit
            _r = flag_credit.recall_march(g, sleep, index=req.get("index", 0), commander=str(req.get("commander", ""))[:40])
            if _r != "done":
                return _r
            try:
                smart.read_marches(g, sleep)                       # the card shows "returning" at once
            except Exception:
                pass
        elif do == "read_members":                               # v708: dashboard button - alliance members now
            _r = smart.leader_members(g, sleep)
            if _r is False or _r == "retry":
                return "failed: the alliance members page did not open"
        elif do == "read_commanders":
            _r = smart.read_commanders(g, sleep)                 # v708: the button always reads (and restarts the 30 days)
            if _r is False or _r == "retry":
                return "failed: no commander was read"
        elif do == "run_task":                                   # v316: dashboard "test now" - one task, once
            routine = str(req.get("routine") or "")
            fn = smart.SMART.get(routine)
            if routine not in RUN_TASK_OK or not fn:
                log(f"  ! run_task: '{routine}' cannot be started from the dashboard")
                return "failed: not allowed"
            import inspect
            params = req.get("params") if isinstance(req.get("params"), dict) else {}
            ok_args = set(inspect.signature(fn).parameters)
            kw = {k: v for k, v in params.items() if k in ok_args}
            if not kw:                                           # v526: "test now" plays the task as it is set in the dashboard
                tk = next((x for x in city.expand(list((ctl.data or {}).get("tasks") or [])) if x.get("routine") == routine), None) or {}
                kw = {k: v for k, v in tk.items() if k in ok_args and k not in ("g", "sleep")}
            log(f"  run_task: {routine} once now ({len(kw)} option(s) from the dashboard)")
            _daycheck(routine, fn(g, sleep, **kw))
        elif do == "recall_armies":                              # v387: dashboard - armies camped on the map go home
            smart.recall_armies(g, sleep)
        elif do == "switch_character":
            prev = load_json(ROT_FILE, {}).get("name") or _active_char()
            _keep_char_marches()                                 # v711
            res = smart.switch_character(g, sleep, name=req.get("name", ""), kingdom=req.get("kingdom", ""))
            smart.read_characters(g, sleep)
            cur = _active_char()
            if res in ("switched", "already") and (not cur or _same(cur, req.get("name", ""))):
                mark_active_char(req.get("name", ""), prev=prev)   # v136: rotation continues from this character
                _refresh_after_switch()
        else:                                                    # v252: never mark an unknown action as done
            log(f"  ? dashboard action '{do}' is not built in this bot - nothing done")
            return "unknown"
    except (Stop, SystemExit, pyautogui.FailSafeException):
        raise
    except Exception as e:
        log(f"! dashboard action {do} failed: {e!r}")
        if no_screen_error(e):                               # v317: no screen is not a bug report
            return "failed: the server screen is not available"
        if game_gone_error(e):                               # v320: nor is a game that closed
            return "failed: the game window closed"
        kb_guard.error(f"action {do}: {e!r}")
        try:
            import brain
            brain.record("error", repr(e), task="action:" + str(do))
        except Exception:
            pass
        return "failed: " + repr(e)[:120]
    try:
        recover_screen(g)
    except Exception:
        pass
    return "done"


def jitter(v, amount=0.004):
    return v                                                 # v703: no random click offsets (owner's rule)


def run_routine(g, name, steps):
    for i, s in enumerate(steps, 1):
        check_stop()
        g.refresh()
        if "click" in s:
            rx, ry = s["click"]
            g.click_rel(jitter(rx), jitter(ry))
        elif "key" in s:
            press_key(s["key"])
        elif "click_img" in s:
            hits = g.find_image(s["click_img"], s.get("threshold", 0.80), s.get("all", False))
            if not hits:
                if s.get("optional", True):
                    log(f"  - {name} step {i}: '{s['click_img']}' not visible, skipped")
                else:
                    log(f"  ! {name} step {i}: '{s['click_img']}' not found, routine stopped")
                    return False
            for rx, ry in hits:
                g.click_rel(rx, ry)
                sleep(0.6)
        sleep(s.get("wait", 0) + s.get("after", 1.5))
    return True


PANEL_PAUSE = os.path.join(BASE, "panel_pause.flag")
PANEL_BEAT = os.path.join(BASE, "panel.pid")


def start_panel():
    """v406 (owner): the small Kingbot window in the bottom-right corner replaces the black command window,
    which is minimized to the taskbar (not closed - the launcher and the watchdog still need it)."""
    try:
        import subprocess, ctypes
        fresh = os.path.exists(PANEL_BEAT) and time.time() - os.path.getmtime(PANEL_BEAT) < 20
        if not fresh:
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            subprocess.Popen([pyw if os.path.exists(pyw) else sys.executable, os.path.join(BASE, "panel.py")],
                             cwd=BASE, close_fds=True, creationflags=0x00000008 | 0x00000200)
            time.sleep(4)
            fresh = os.path.exists(PANEL_BEAT) and time.time() - os.path.getmtime(PANEL_BEAT) < 20
        if fresh:                                            # only when the panel really runs
            con = ctypes.windll.kernel32.GetConsoleWindow()
            if con:
                ctypes.windll.user32.ShowWindow(con, 7)      # SW_SHOWMINNOACTIVE
            log("Kingbot panel is open in the bottom-right corner (command window minimized).")
        else:
            log("! Kingbot panel did not start - the command window stays as it is.")
    except Exception as e:
        log(f"! Kingbot panel: {e!r}")


def current_settings():
    d, _ = ctl.poll()
    if d and os.path.exists(PANEL_PAUSE):                    # v406: paused with the button of the Kingbot panel
        try:                                                 # v586 (owner pressed Start in the dashboard and the bot
            import calendar                                  # stayed paused): a dashboard save with "running" that is
            sent = calendar.timegm(time.strptime(str(d.get("sent_at"))[:19], "%Y-%m-%dT%H:%M:%S"))   # NEWER than
            if d.get("running", True) and sent > os.path.getmtime(PANEL_PAUSE) + 5:                  # the pause wins
                os.remove(PANEL_PAUSE)
                log("Resumed from the dashboard (the pause of the Kingbot panel was older).")
                return d, "dashboard"
        except Exception:
            pass
        d = dict(d, running=False)
    if d:
        return d, "dashboard"
    return load_json(TASKS_FILE, {}), "tasks.json"


def get_game():
    hwnd = find_window()
    if not hwnd:
        return None
    return Game()


TASK_STATE_FILE = os.path.join(BASE, "task_state.json")
# activities that run on their own timer: a random interval between two numbers (minutes)
DEFAULT_EVERY = {"city_upgrade": [20, 30], "city_research": [30, 45], "repair_wall": [30, 45], "conduct_watch": [110, 130], "collect_city": [60, 180], "daily_objectives": [480, 480], "alliance_tech": [120, 120], "alliance_gifts": [30, 90], "alliance_help": [5, 10], "alliance_center": [120, 180],
                 "tavern": [8, 10], "sunset_canyon": [120, 180], "hunt_guardians": [60, 90], "merchant": [30, 45],
                 "heal": [30, 45], "research": [30, 45], "build_upgrade": [30, 45], "upgrade_city_hall": [30, 45], "read_mail": [3, 10], "read_profile": [60, 90], "read_characters": [720, 720], "read_marches": [15, 20], "materials": [60, 90], "read_commanders": [10080, 10080], "events": [120, 150],
                 # v719 Phase 4: reward activities (fixed ranges; the adaptive wait picks inside them)
                 "quest_rewards": [120, 240], "lucerne_scrolls": [360, 480], "expedition_rewards": [480, 720],
                 "travelers_tales": [480, 720], "chat_with_hero": [480, 720], "dispatch": [120, 240]}
DAILY_ONCE = {"vip_chests", "vip_gem_supply", "tavern_legendary", "read_commanders"}   # v505; v708: commanders kept 30 days (read_commanders_auto)
#                # v492: vip_shop has its own weekly rule (vip_shop_rule)     # v67: once per game day (UTC); the day is stored in task_state


def vip_shop_rule(state, now=None, mark=None):
    """v492 owner rule: the VIP Shop is visited only on the 6th day of its 7-day cycle, twice, at the start of that day.
    The shop refreshes every Monday 00:00 UTC (the game timer on 2 Dec 17:30 UTC said 4d 06:30), so the 6th day is
    Saturday (UTC). Returns a reason NOT to go now, or None. mark='ok' / 'miss' records a visit of this character.
    At most 2 visits that reached the shop and 3 that did not, at least 60 minutes apart."""
    now = now or datetime.datetime.utcnow()
    monday = (now - datetime.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    refresh = monday + datetime.timedelta(days=7)
    cyc = refresh.strftime("%Y-%m-%d")
    key = daily_key("vip_shop_cycle")
    rec = state.get(key) if isinstance(state.get(key), dict) and state[key].get("cycle") == cyc else {"cycle": cyc, "ok": 0, "miss": 0, "last": 0}
    if mark:
        rec[mark] = int(rec.get(mark, 0)) + 1
        rec["last"] = time.time()
        state[key] = rec
        return None
    if now.weekday() != 5:
        return "only on the 6th day of the shop's week (Saturday UTC, next " + (refresh - datetime.timedelta(days=2)).strftime("%d %b") + ")"
    if rec.get("ok", 0) >= 2:
        return "visited twice this week already"
    if rec.get("miss", 0) >= 3:
        return "the shop did not open 3 times this week - not trying again"
    if time.time() - float(rec.get("last") or 0) < 3600:
        return "second visit one hour after the first"
    return None


def daily_key(name):
    """v337: the 'done today' mark of a DAILY_ONCE activity belongs to the character that did it. With one key per
    activity, W85's VIP chests (01:13) marked them done for ArchLord too, and ArchLord's chests were never opened
    (vps-04-c001, 28 Nov). The first character ('default') keeps the old key."""
    try:
        ch = smart._char_key()
    except Exception:
        ch = "default"
    return name + "_day" + ("" if ch in ("", "default") else "@" + ch)


def adaptive_wait(name, every, state, worked):
    """v705 (owner, 8 Dec): the next run is chosen INSIDE the owner's range (e.g. alliance help 5-10 min) from what
    the earlier runs found - not by chance:
      - the last run had work (it clicked / took a while)  -> the short end: more may be waiting;
      - it found nothing                                  -> one third of the range longer than the last wait,
                                                             up to the long end;
      - no earlier run                                     -> the middle of the range.
    The previous wait is kept per activity, so the earlier periods carry on into the current one. Two activities
    are not put on the same minute: a time within 60 s of another activity's next run moves on by one minute
    (never past the long end)."""
    lo, hi = float(every[0]), float(every[1]) if len(every) > 1 else float(every[0])
    if hi <= lo:
        return lo
    key = f"{name}_lastwait"
    last = state.get(key)
    if worked:
        w = lo
    elif last is None:
        w = (lo + hi) / 2
    else:
        w = min(hi, float(last) + (hi - lo) / 3)
    try:
        due = time.time() + w * 60
        others = [float(v) for k, v in state.items() if k != name and isinstance(v, (int, float)) and v > 1e9
                  and not k.endswith(("_lastwait", "_retries"))]
        for _ in range(5):
            if w + 1 <= hi and any(abs(due - o) < 60 for o in others):
                w += 1
                due += 60
            else:
                break
    except Exception:
        pass
    state[key] = round(w, 1)
    return w


def task_every(t):
    """[min, max] minutes for an activity with its own timer, or None (runs every round)."""
    if t.get("routine") in DAILY_ONCE:
        return None
    ev = t.get("every") or DEFAULT_EVERY.get(t.get("routine"))
    if isinstance(ev, (list, tuple)) and len(ev) == 2 and float(ev[1]) > 0:
        lo, hi = sorted((float(ev[0]), float(ev[1])))
        return lo, hi
    return None


def soonest_due(settings):
    state = load_json(TASK_STATE_FILE, {})
    dues = [state.get(t["routine"], 0) for t in settings.get("tasks", [])
            if t.get("enabled", True) and task_every(t)]
    return min(dues) if dues else None


# ---------------- v136: character rotation with a saved preset per character ----------------
ROT_FILE = os.path.join(BASE, "rotation_state.json")
PER_CHAR_FILES = ("task_state.json", "gems_day.json")    # timers, daily-once marks and today's gems belong to one character


def _ckey(name):
    import re
    return re.sub(r"[^0-9A-Za-z_-]+", "_", str(name)).strip("_")[:30] or "char"


def _same(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    if not a or not b:
        return False
    if a == b or (len(a) >= 3 and a in b) or (len(b) >= 3 and b in a):
        return True
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _swap_char_files(old, new):
    import shutil
    for f in PER_CHAR_FILES:
        p = os.path.join(BASE, f)
        stem = f[:-5]
        if old:
            try:
                if os.path.exists(p):
                    shutil.copyfile(p, os.path.join(BASE, f"{stem}__{_ckey(old)}.json"))
            except Exception as e:
                log(f"  ! could not keep {f} of {old}: {e!r}")
        q = os.path.join(BASE, f"{stem}__{_ckey(new)}.json")
        try:
            if os.path.exists(q):
                shutil.copyfile(q, p)
            elif os.path.exists(p):
                os.remove(p)                                 # a new character starts with every activity due
        except Exception as e:
            log(f"  ! could not load {f} of {new}: {e!r}")


def _active_char():
    import control
    c = next((c for c in (control.CITY.get("characters") or []) if c.get("current")), None)
    return c.get("name") if c else None


def _rot_status(slot, until, note=""):
    import control
    since = load_json(ROT_FILE, {}).get("since")
    control.CITY["rotation"] = {"char": slot.get("name") if slot else None,
                                "preset": ((slot or {}).get("preset") or "") if (ctl.data or {}).get("use_presets") else "",
                                "until": datetime.datetime.fromtimestamp(until).astimezone().isoformat(timespec="seconds") if until else None,
                                "since": datetime.datetime.fromtimestamp(since).astimezone().isoformat(timespec="seconds") if since else None,
                                "note": note}


SWITCH_GAP_MIN = 10          # GUIDE-16: at least 10 minutes between two character switches


def _turn_minutes(slot):
    """GUIDE-16: a turn lasts 'minutes', or a random time between 'minutes' and 'minutes_max' when that is set."""
    lo = float(slot.get("minutes") or 120)
    hi = float(slot.get("minutes_max") or 0)
    return (lo + hi) / 2 if hi > lo else lo                # v705: the middle of the owner's range (no chance)


COLLECT_ON_SWITCH = ("collect_city", "tavern", "alliance_gifts", "alliance_help", "daily_objectives", "read_mail", "vip_shop", "events", "materials")


def _due_after_switch(rot=None):
    """v137: right after a character switch run the profile/marches readers, and (option, on by default)
    collect everything at once on the new character instead of waiting for each timer."""
    state = load_json(TASK_STATE_FILE, {})
    state["read_profile"] = 0; state["read_marches"] = 0
    if (rot or {}).get("collect_on_switch", True):
        for r in COLLECT_ON_SWITCH:
            state[r] = 0
        log("  character switch: collection activities set to run now (collect on switch)")
    save_json(TASK_STATE_FILE, state)


def _refresh_after_switch():
    """v137: read the new character's profile (name, power, KP, VIP) right after a switch and send it to the dashboard."""
    _publish_other_chars()                                   # v711: the card of the other characters
    try:
        import control
        g = get_game()
        if g is None:
            return
        name = (control.CITY.get("rotation") or {}).get("char") or load_json(ROT_FILE, {}).get("name")
        pf = os.path.join(BASE, "profiles_by_char.json")
        store = load_json(pf, {})
        known = store.get(_ckey(name)) if name else None
        if known:
            control.CITY["profile"] = known                  # show this character's last card at once
        else:
            control.CITY.pop("profile", None)                # never show the previous character's card
        control.CITY["profile_char"] = name or ""
        cs = load_json(os.path.join(BASE, "commanders_by_char.json"), {}).get(_ckey(name)) if name else None
        if cs:
            control.CITY["commanders"] = cs.get("list", [])
            control.CITY["commanders_at"] = cs.get("at", "")
        else:
            control.CITY.pop("commanders", None)             # this character's commanders are read on its own
        ctl.write_status(state="working", task="reading the new character's profile")
        smart.read_profile(g, sleep)
        prof = control.CITY.get("profile")
        if name and prof:
            store[_ckey(name)] = prof
            save_json(pf, store)
        st = load_json(TASK_STATE_FILE, {})
        st["read_profile"] = time.time() + 60 * 60
        # v513 (owner): the City Hall level is read after every character switch - buildings, march slots and the
        # Queue Overview depend on it, and each character has its own.
        try:
            ctl.write_status(state="working", task="reading this character's City Hall level")
            smart.read_city_hall(g, sleep)
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"  ! City Hall read after the switch failed: {e!r}")
        # v505 (owner): this character's commanders (picture + level) once per game day (was weekly): on its first
        # turn after 00:00 UTC. The day mark is per character (daily_key), the result goes to the day table.
        _cday = datetime.datetime.utcnow().strftime("%Y-%m-%d")
        try:
            _cdue, _cwhy = smart.commanders_due(name)                    # v709: kept for the subscription
            if not _cdue:
                log(f"  commanders: {_cwhy} - not read again (dashboard button reads on request)")
            elif st.get(daily_key("read_commanders")) == _cday:
                log("  commanders: already tried today for this character")
            else:
                ctl.write_status(state="working", task="reading the commanders of this character")
                _t0 = time.time()
                _cres = smart.read_commanders(g, sleep)
                log(f"  commanders: read took {int(time.time() - _t0)} s")
                if _cres is not False and _cres != "retry":
                    st[daily_key("read_commanders")] = _cday
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"  ! commanders read after switch failed: {e!r}")
        save_json(TASK_STATE_FILE, st)
        # v455 (owner): on the first login of a character (and weekly) - every building, its level and place
        ctl.write_status(state="working", task="city survey: reading the buildings and their levels")
        try:
            smart.survey_city(g, sleep)
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"  ! city survey after switch failed: {e!r}")
        ctl.write_status(state="working", task="research survey: reading the technologies and their levels")
        try:                                                 # v465: + every technology and its level
            smart.survey_research(g, sleep)
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"  ! research survey after switch failed: {e!r}")
        ctl.write_status(state="working", task="profile updated after character switch")
    except (Stop, SystemExit, pyautogui.FailSafeException):
        raise
    except Exception as e:
        log(f"  ! profile refresh after switch failed: {e!r}")


def mark_active_char(name, settings=None, prev=None):
    """The game is now on <name> (manual switch from the dashboard or a rotation switch): keep the per-character files."""
    st = load_json(ROT_FILE, {})
    if _same(st.get("name"), name):
        return
    _swap_char_files(st.get("name") or prev, name)
    rot = ((settings or ctl.data or {}).get("char_rotation") or {})
    slot = next((x for x in rot.get("slots", []) if _same(x.get("name"), name)), None)
    until = time.time() + (slot or {}).get("minutes", 120) * 60
    save_json(ROT_FILE, {"name": name, "until": until, "fails": 0, "skip": 0, "since": time.time()})
    _rot_status(slot or {"name": name}, until)
    _due_after_switch(rot)


def _apply_preset(settings, slot):
    eff = dict(settings)
    if not settings.get("use_presets"):                   # v396 (owner): every character follows the dashboard's
        return eff                                        # activities list - saved profiles are not applied any more
    pname = (slot or {}).get("preset") or ""
    p = (settings.get("presets") or {}).get(pname)
    if pname and not p:
        log(f"  ! preset '{pname}' for {slot.get('name')} no longer exists - using the main settings")
    if p and p.get("tasks"):
        eff["tasks"] = p["tasks"]
        eff["loop_minutes"] = p.get("loop_minutes") or settings.get("loop_minutes", 60)
    return eff


SCHED_PROF = [""]


def _hm(t):
    try:
        h, m = str(t).strip().split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def schedule_profile(settings, now=None):
    """GUIDE-17: settings['schedule_profiles'] = [{from: 'HH:MM', to: 'HH:MM', profile: name, on: bool}] in UTC.
    Inside a window the bot plays that saved profile (tasks + loop); when the window ends it goes back to the user's
    own settings by itself (nothing is overwritten). Character rotation keeps working - only the activities change."""
    import control
    rows = [r for r in (settings.get("schedule_profiles") or []) if isinstance(r, dict) and r.get("on", True) is not False]
    presets = settings.get("presets") or {}
    t = now if now is not None else datetime.datetime.utcnow()
    cur = t.hour * 60 + t.minute
    hit = None
    for r in rows:
        a, b = _hm(r.get("from")), _hm(r.get("to"))
        if a is None or b is None or a == b or not r.get("profile"):
            continue
        if (a < b and a <= cur < b) or (a > b and (cur >= a or cur < b)):
            hit = r
            break
    name = (hit or {}).get("profile") or ""
    p = presets.get(name) if name else None
    if name and not p:
        name = ""
    if name != SCHED_PROF[0]:
        log(f"Scheduled profile: {'now using ' + repr(name) if name else 'window ended - back to your own settings'}")
        SCHED_PROF[0] = name
    if not name:
        control.CITY.pop("sched_profile", None)
        return settings
    control.CITY["sched_profile"] = {"profile": name, "from": hit.get("from"), "to": hit.get("to")}
    eff = dict(settings)
    eff["tasks"] = p.get("tasks") or settings.get("tasks", [])
    eff["loop_minutes"] = p.get("loop_minutes") or settings.get("loop_minutes", 60)
    return eff


MARCHES_BY_CHAR = os.path.join(BASE, "marches_by_char.json")


def _keep_char_marches():
    """v711 Phase 2 (FanBot "Other characters"): before leaving a character, keep what it has out (commanders, kind,
    status, end time) so the dashboard can show every other character's armies, counted on from that read."""
    import control
    try:
        who = (control.CITY.get("rotation") or {}).get("char") or _active_char()
        if not who:
            return
        lst = control.CITY.get("deployed_marches") or control.CITY.get("marches") or []
        base = None
        for v in (control.CITY.get("marches_read_utc"),) + tuple(a.get("updated_at") for a in lst if isinstance(a, dict)):
            try:
                base = datetime.datetime.strptime(str(v)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()
                break
            except Exception:
                continue
        base = base or time.time()
        out = []
        for a in lst[:8]:
            if not isinstance(a, dict):
                continue
            cm = a.get("commanders") if isinstance(a.get("commanders"), list) else [a.get("primary_commander"), a.get("secondary_commander")]
            ts = a.get("timer_seconds")
            out.append({"commanders": [str(x) for x in cm if x][:2], "status": a.get("status") or "", "kind": a.get("kind") or "",
                        "target": str(a.get("target_label") or a.get("target") or "")[:40],
                        "end": int(base + float(ts)) if ts not in (None, "") else None})
        summ = control.CITY.get("deployed_marches_summary") or {}
        store = load_json(MARCHES_BY_CHAR, {}) or {}
        store[str(who)] = {"seen": int(time.time()), "out": len(out), "max": summ.get("total") or control.CITY.get("marches_max"),
                           "list": out}
        save_json(MARCHES_BY_CHAR, store)
    except Exception as e:
        log(f"  ! could not keep this character's armies: {e!r}")


def _publish_other_chars():
    """v711: city.other_chars = every kept character except the one playing now (newest first)."""
    import control
    try:
        now = (control.CITY.get("rotation") or {}).get("char") or _active_char() or ""
        store = load_json(MARCHES_BY_CHAR, {}) or {}
        control.CITY["other_chars"] = sorted(({"name": k, **v} for k, v in store.items() if k != now),
                                             key=lambda x: -int(x.get("seen") or 0))[:12]
    except Exception:
        pass


def _do_switch(slot):
    """Switch the game to slot['name'] and check it. True = the game is on that character now."""
    g = get_game()
    if g is None:
        return False
    _keep_char_marches()                                     # v711: what this character leaves out on the map
    g.focus()
    ctl.write_status(state="working", task="تبديل الشخصية إلى " + slot["name"])
    res = smart.switch_character(g, sleep, name=slot["name"], kingdom=slot.get("kingdom", ""))
    if res in ("notfound", "noyes", "failed"):
        return False
    try:
        smart.read_characters(g, sleep)                     # confirm and refresh the list (closes the page)
    except Exception as e:
        log(f"  ! read_characters after the switch failed: {e!r}")
    cur = _active_char()
    try:                                                     # v492: the characters page shows "[MTRD]IJ21q02105..." (tag, cut,
        cur_known = smart._char_alias().get(cur, cur)        # misread) - switch_character already learned whose card that is.
    except Exception:                                        # Without this the right character was refused ("could not switch
        cur_known = cur                                      # to IJ21 twice") and W85's round ran on IJ21 (2 Dec).
    if cur and not (_same(cur, slot["name"]) or _same(cur_known, slot["name"])):
        log(f"  ! after the switch the active character is {cur}, not {slot['name']}")
        if res == "switched":
            smart.notify("info", f"تبديل الشخصيات: اللعبة الآن على {cur} وليس {slot['name']}")
        return False
    return True


def city_growth_care(settings):
    """v514 (owner): what a growing city needs before the tasks - its City Hall level (every 6 h and whenever it
    is not known), the list of its buildings (the survey limits itself), and the new buildings a level opened
    (once per level and once a day). Each step is rate-limited per character, so a failed read is not repeated
    every round."""
    if not find_window():
        return
    try:                                                     # v700: a HALTED character does nothing at all - W85 (halted)
        if not health_link.allowed("read_city_hall"):        # tapped its whole city grid for 6 minutes (7 Dec 21:24)
            return
    except Exception:
        pass
    g = Game()
    st = load_json(TASK_STATE_FILE, {})
    now = time.time()
    ck = str(smart._char_key() or "")

    def due(key, every):
        if now - float(st.get(key) or 0) < every:
            return False
        st[key] = now
        save_json(TASK_STATE_FILE, st)
        return True

    if (not smart.city_hall_level() and due("ch_try:" + ck, 30 * 60)) or due("ch_read:" + ck, 6 * 3600):
        ctl.write_status(state="working", task="reading the City Hall level")
        smart.read_city_hall(g, sleep)
    if due("survey_try:" + ck, 6 * 3600):
        ctl.write_status(state="working", task="city survey: reading the buildings and their levels")
        smart.survey_city(g, sleep)
    if not smart.city_hall_level():
        smart.ch_from_survey()                                # v517: the survey read the level from the ribbon
    ch = smart.city_hall_level()
    bn = settings.get("build_new")
    if ch >= 2 and not (isinstance(bn, dict) and bn.get("enabled") is False) and bn is not False:
        last = st.get("build_new:" + ck) or {}
        if last.get("ch") != ch or now - float(last.get("at") or 0) > 24 * 3600:
            st["build_new:" + ck] = {"ch": ch, "at": now}
            save_json(TASK_STATE_FILE, st)
            ctl.write_status(state="working", task="building the new buildings of this City Hall level")
            smart.build_new(g, sleep)


def rotation_settings(settings):
    """v136: character rotation. Every slot = character + saved preset + minutes. Returns the settings to use now."""
    rot = settings.get("char_rotation") or {}
    slots = [x for x in (rot.get("slots") or []) if x.get("name") and x.get("on", True) is not False]   # GUIDE-16: in the rotation or not
    try:
        health_link.set_force_safe([x.get("name") for x in (rot.get("slots") or []) if x.get("safe")])   # v619: kept in safe mode
    except Exception:
        pass
    if rot.get("star_only"):                                   # GUIDE-16: switch only between the starred characters
        stars = [x for x in slots if x.get("star")]
        slots = stars or slots
    if not rot.get("enabled") or not slots:
        EFF[0] = None
        import control
        control.CITY.pop("rotation", None)
        return settings
    # v512 PRIV-01: no character switching for an account the bot has not identified yet, and none with the
    # PREVIOUS account's character names (3 Dec: a new account signed in and the bot first tried to switch to the
    # old customer's characters). The rotation starts again when the owner saves new characters in the dashboard.
    import control as _pc
    if _pc.private_hold():
        EFF[0] = None
        return settings
    _off = os.path.join(BASE, "rotation_off.json")
    if os.path.isfile(_off):
        _o = load_json(_off, {})
        _names = sorted(str(x.get("name")) for x in slots)
        _chs = (_pc.CITY.get("characters") or (load_json(os.path.join(BASE, "persist_city.json"), {}) or {}).get("characters") or [])
        _seen = {str(c.get("name")) for c in _chs if isinstance(c, dict)}
        if _seen and all(n in _seen for n in _names):          # v622: every slot is a character read on THIS account
            _o["names"] = ["(this account)"]                    # -> the old account's guard does not apply
        if not _o.get("names"):
            _o["names"] = _names
            save_json(_off, _o)
        if _o.get("names") == _names:
            if time.time() - float(_o.get("said") or 0) > 6 * 3600:
                _o["said"] = time.time()
                save_json(_off, _o)
                log("Character rotation: off - the saved characters belong to the previous account. Read the characters and set the rotation again in the dashboard.")
                try:
                    smart.notify("info", "تبديل الشخصيات متوقف: الشخصيات المحفوظة تخص الحساب السابق. اقرأ الشخصيات من اللوحة واضبط التبديل من جديد.")
                except Exception:
                    pass
            EFF[0] = None
            _pc.CITY.pop("rotation", None)
            return settings
        try:
            os.remove(_off)
        except Exception:
            pass
        log("Character rotation: new characters were saved - the rotation is on again")
    st = load_json(ROT_FILE, {})
    now = time.time()
    sn = str(rot.get("switch_now") or "")                       # GUIDE-16: "Switch now" from the dashboard
    if sn and sn != st.get("switch_now_done"):
        st["switch_now_done"] = sn
        if now - float(st.get("since") or 0) >= SWITCH_GAP_MIN * 60:
            st["until"] = 0
            log("Character rotation: 'Switch now' from the dashboard")
        else:
            log(f"Character rotation: 'Switch now' ignored - less than {SWITCH_GAP_MIN} min since the last switch")
        save_json(ROT_FILE, st)
    idx = next((i for i, x in enumerate(slots) if _same(x["name"], st.get("name"))), None)
    if idx is None:
        cur = _active_char() or st.get("name")
        i_cur = next((i for i, x in enumerate(slots) if _same(x["name"], cur)), None)
        if i_cur is not None:                               # start with the character that is already open
            log(f"Character rotation: starting with {slots[i_cur]['name']} (already open in the game)")
            if st.get("name") and not _same(st.get("name"), slots[i_cur]["name"]):
                _swap_char_files(st.get("name"), slots[i_cur]["name"])   # (no name yet: the files already belong to it)
            st = {"name": slots[i_cur]["name"], "until": now + _turn_minutes(slots[i_cur]) * 60, "fails": 0, "skip": 0, "since": now,
                  "switch_now_done": st.get("switch_now_done")}
            save_json(ROT_FILE, st)
            idx = i_cur
    target = None
    if idx is None:
        target = st.get("skip", 0) % len(slots)
    elif now >= st.get("until", 0):
        if len(slots) == 1:
            st["until"] = now + _turn_minutes(slots[0]) * 60
            save_json(ROT_FILE, st)
        else:
            target = (idx + 1 + st.get("skip", 0)) % len(slots)
            if target == idx:                               # every other character was skipped: stay on this one a full turn
                log(f"Character rotation: staying on {slots[idx]['name']} for another {slots[idx]['minutes']} min")
                st.update(until=now + _turn_minutes(slots[idx]) * 60, skip=0, fails=0)
                save_json(ROT_FILE, st)
                target = None
    if target is not None:                                  # v619: a HALTED character (Conduct 80 or lower) is passed over
        for _ in range(len(slots)):
            if health_link.can_switch_to(slots[target]["name"]) or target == idx:
                break
            log(f"Character rotation: {slots[target]['name']} is HALTED (Conduct 80 or lower) - passed over")
            target = (target + 1) % len(slots)
        if target == idx:
            target = None
            st["until"] = now + _turn_minutes(slots[idx]) * 60
            save_json(ROT_FILE, st)
    if target is not None:
        slot = slots[target]
        log(f"Character rotation: switching to {slot['name']} (preset: {slot.get('preset') or 'main settings'}, {slot['minutes']} min)")
        ok = False
        prev = st.get("name") or _active_char()
        try:
            ok = _do_switch(slot)
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"  ! character switch failed: {e!r}")
        if ok:
            _swap_char_files(prev, slot["name"])
            try:                                            # v309: the 60% OCR guard must not compare two characters
                import control
                control.RESOURCES.clear()
                queue_manager.reset_timers()                # v352: the saved queue timers were the old city's
            except Exception:
                pass
            mins = _turn_minutes(slot)
            st = {"name": slot["name"], "until": time.time() + mins * 60, "fails": 0, "skip": 0, "since": time.time(),
                  "switch_now_done": st.get("switch_now_done")}
            save_json(ROT_FILE, st)
            idx = target
            smart.notify("info", f"تبديل الشخصيات: البوت يعمل الآن على {slot['name']} بإعداد «{slot.get('preset') or 'الإعدادات الرئيسية'}» لمدة {round(mins)} دقيقة")
            _due_after_switch(rot)
            _refresh_after_switch()
        else:
            st["fails"] = st.get("fails", 0) + 1
            if st["fails"] >= 2:
                log(f"  ! could not switch to {slot['name']} twice - skipping it this time")
                smart.notify("info", f"تبديل الشخصيات: تعذّر التبديل إلى {slot['name']} مرتين، تخطيتها إلى الشخصية التالية")
                st["fails"] = 0
                st["skip"] = st.get("skip", 0) + 1
            st["until"] = time.time() + 5 * 60                 # try again in a few minutes
            save_json(ROT_FILE, st)
    slot = slots[idx] if idx is not None else None
    if slot is None:
        EFF[0] = None
        _rot_status(None, st.get("until"), "لم يتم التبديل بعد")
        return settings
    eff = _apply_preset(settings, slot)
    EFF[0] = eff
    _rot_status(slot, st.get("until"))
    return eff


UNKNOWN_ONCE = {}
ROUND_SIG = [None]


def _tasks_sig(d):
    """The dashboard's activities list as one text (to see a change in the middle of a round)."""
    try:
        # v413: only a real save from the dashboard counts ("sent_at" changes with every save). The task list
        # itself is also changed by the bot (automation rules, inserted tasks), which restarted the round after
        # nearly every task on 30 Nov - rallies, gathering and gems were never reached.
        d = d or {}                                          # v423: ...and only when the set of enabled activities
        on = sorted(t.get("routine", "") for t in (d.get("tasks") or []) if t.get("enabled"))   # really changed (the owner
        if ROUND_SIG[0] and str(d.get("sent_at") or "") == ROUND_SIG[0].split("|")[0]:           # saved 5 times in 12 min:
            return ROUND_SIG[0]                              # every save restarted the round before the later tasks)
        if ROUND_SIG[0] and ",".join(on) == ROUND_SIG[0].split("|", 1)[-1]:
            ROUND_SIG[0] = str(d.get("sent_at") or "") + "|" + ",".join(on)
            return ROUND_SIG[0]
        return str(d.get("sent_at") or "") + "|" + ",".join(on)
    except Exception:
        return None


TASK_RESULT = {}          # v252: routine -> {at, ok, result} of its last run (status.json city.task_results)
UNUSED_LOGGED = {}
TASK_META_KEYS = {"routine", "times", "enabled", "every", "pause_after", "on", "max_armies"}


def _unknown_routine(name):
    """v153: a task switched on in the dashboard that this bot has no activity for. Log it once a
    day instead of every round (events / merchant / conduct_watch are in this state)."""
    today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    if UNKNOWN_ONCE.get(name) == today:
        return
    UNKNOWN_ONCE[name] = today
    log(f"  ? routine '{name}' is switched on in the dashboard but not built yet - skipped")
    try:                                                     # v252: the dashboard shows "not built yet"
        import control as _c
        _c.CITY.setdefault("task_support", {})[name] = {"missing": True}
    except Exception:
        pass


FIELD_TASKS = {"attack_baulur", "fill_pass", "gather", "gather_gems", "rally_fort", "join_rally", "attack_barbarians", "chain_barbarians", "hunt_guardians", "scout"}
health_link.FIELD |= FIELD_TASKS | MARCH_ROUTINES        # v617: the risk matrix knows the field tasks
CONDUCT_LOGGED = [0.0]


def conduct_hold(settings):
    """GUIDE-13: while the governor's Conduct score (read from the profile) is below conduct_min (default 61),
    field activities (marches, gathering, scouting) wait; city tasks go on. Resumes by itself at 61+."""
    import control
    try:
        v = int(str((control.CITY.get("profile") or {}).get("conduct") or "").replace(",", "") or 0)
    except Exception:
        v = 0
    lim = int((settings or {}).get("conduct_min") or 90)       # v614: 90 (was 61) - well before the penalties
    held = smart.conduct_field_held()                          # v614: 72 h after every deduction
    if not held and (not v or v >= lim):
        return False
    if time.time() - CONDUCT_LOGGED[0] > 1800:
        CONDUCT_LOGGED[0] = time.time()
        why = f"a deduction - waiting until {smart.conduct_info().get('field_hold_until_utc')} UTC" if held else f"score {v} is below {lim}"
        log(f"Conduct guard ({why}): marches / gathering / barbarians / forts / scouting wait, city tasks go on.")
    return True


def one_round(settings):
    ROUND_SIG[0] = _tasks_sig(ctl.data)
    routines = load_json(ROUTINES_FILE, {})
    import game_launcher
    if not game_launcher.ensure_game_running(sleep):
        if not find_window():
            log("Game window not found. Kingbot will try to open it again later.")
        return
    g = get_game()
    if g is None:
        return
    g.focus()
    recover_screen(g)
    try:
        smart.read_resources(g, force=False)                 # v483: the observer's fresh reading is enough
        ctl.write_status(state="working", task="reading resources")
        try:
            smart.read_queues(g, sleep)                      # v69: city queues for the dashboard
            ctl.write_status(state="working", task="reading city queues")
        except Exception as e2:
            log(f"  ! read_queues failed: {e2!r}")
    except Exception as e:
        log(f"  ! read_resources failed: {e!r}")
    try:
        smart.marches_auto(g, sleep)                         # v401: armies list - only when a timer ended / cards changed
    except Exception as e:
        log(f"  ! armies read failed: {e!r}")
    tasks = list(settings.get("tasks", []))
    if not any(t.get("routine") == "rally_fort" for t in tasks):
        tasks.insert(0, {"routine": "rally_fort", "times": 1, "enabled": True})   # rally first (v39)
    if not any(t.get("routine") == "join_rally" for t in tasks):
        tasks.insert(1, {"routine": "join_rally", "times": 1, "enabled": True})   # v45
    if not any(t.get("routine") == "gather_gems" for t in tasks):
        tasks.append({"routine": "gather_gems", "times": 1, "enabled": True})   # gems first (v29)
    if not any(t.get("routine") == "gather" for t in tasks):
        tasks.append({"routine": "gather", "times": 1, "enabled": True})   # then normal resources (v25)
    for extra in ("daily_objectives", "vip_chests", "alliance_tech", "vip_shop", "tavern", "tavern_legendary", "sunset_canyon", "read_mail", "read_profile", "read_characters", "read_marches", "read_commanders"):   # v56
        if not any(t.get("routine") == extra for t in tasks):
            tasks.append({"routine": extra, "times": 1, "enabled": True})
    if not any(t.get("routine") == "events" for t in tasks):   # TASK-12: Event Milestone Claimer (off until enabled)
        tasks.append({"routine": "events", "times": 1, "enabled": False})
    mt = settings.get("merchant_tavern") or {}              # TASK-11: Mysterious Merchant & Tavern chests
    if isinstance(mt, dict) and mt:
        for t in tasks:
            # v378: the tavern's on/off is the activity-list switch only (tavern_free_chests used to override it,
            # so a tavern switched off in the list came back on)
            if t.get("routine") == "merchant":
                t["free_refresh"] = bool(mt.get("merchant_free_refresh"))   # resources only - always, not a choice
    eh = settings.get("events_hunter") or {}                 # TASK-10: Sunset Canyon & Guardians hunter
    if isinstance(eh, dict) and eh:
        # v378: Sunset Canyon on/off = the activity-list switch only (sunset_canyon_enabled used to override it:
        # vps-01 had the canyon off in the list but it still ran)
        if eh.get("guardians_enabled") and not any(t.get("routine") == "hunt_guardians" for t in tasks):
            tasks.append({"routine": "hunt_guardians", "times": 1, "enabled": True,
                          "max_attacks": int(eh.get("guardians_max_attacks") or 2)})
    tasks = queue_tasks(tasks)                               # v197: one Queue Overview task
    tasks = city.expand(tasks)                               # v616: City Tasks -> its own routines
    health_link.tick()                                       # v617: 24 h without a reading -> SAFE_MODE
    try:                                                     # v650 (owner): wounded waiting -> heal now
        if time.time() - HEAL_SEEN[0] > 900:
            smart.recover_screen(g)                          # the cross shows only with no window over the top bar
            _wi = smart.wounded_icon(g.screenshot())
            if not _wi:
                log("  heal check: no wounded cross next to VIP")
            if _wi:
                HEAL_SEEN[0] = time.time()
                log(f"Wounded troops in the hospital (the cross next to VIP at {_wi[0]:.3f},{_wi[1]:.3f}) - healing now")
                queue_manager.scan(g, sleep, force=True)     # v653: the Unit Healing row -> hospital -> HEAL
                queue_manager.run(g, sleep, train=False, heal=True, build=False, research=False, donate=False,
                                  materials=False, scout=False)
    except Exception as e:
        log(f"  heal check failed ({e!r})")
    health_link.set_task_caps(tasks)                         # v626: each task's daily limit per character
    try:
        import daily_counts
        daily_counts.set_limits(tasks)                       # v645: scouts / fort rallies a day
    except Exception as e:
        log(f"  daily limits not read ({e!r})")
    health_link.publish()
    smart.conduct_publish()                                  # v671: the dashboard keeps the last Conduct reading
    tasks = day_order(tasks, settings)                       # v331: each day of the week its own order
    tasks = march_priority(tasks, settings.get("march_control") or {})   # TASK-06
    tasks = ready_order(tasks)                               # v624: what the game has ready goes first
    smart.MARCH_CONTROL.clear(); smart.MARCH_CONTROL.update(settings.get("march_control") or {})
    smart.COMMANDER_PRESETS.clear(); smart.COMMANDER_PRESETS.update(settings.get("commander_presets") or {})   # TASK-07
    qm_on = any(t.get("routine") == "queue_manager" and t.get("enabled", True) for t in tasks)
    try:                                                     # v343: City Hall level once a day per character
        import control as _cm
        last = str(_cm.CITY.get("city_hall_read") or "")
        if last[:10] != time.strftime("%Y-%m-%d"):
            smart.read_city_hall(g, sleep)
        smart.ch_locks()
    except (Stop, SystemExit, pyautogui.FailSafeException):
        raise
    except Exception as e:
        log(f"! read_city_hall failed: {e!r}")
    for t in tasks:
        if not t.get("enabled", True):
            continue
        name = t["routine"]
        if qm_on and name in QM_REPLACED and not (name in ("train", "train_troops") and ("mode" in t or "inf_on" in t)):
            continue                                         # v660: the new Train Troops task is its own task (v574) -
                                                             # it was skipped here in every round and never trained
        if name in FIELD_TASKS and conduct_hold(settings):     # GUIDE-13: conduct score below 61
            continue
        try:                                                 # v137: dashboard read requests between activities
            ctl.poll()
            if (ctl.data or {}).get("action_request") or (ctl.data or {}).get("probe_request"):
                action_if_asked()
                probe_if_asked()
        except (Stop, SystemExit, pyautogui.FailSafeException):
            raise
        except Exception as e:
            log(f"! dashboard request between activities failed: {e!r}")
        if smart.signed_out():                               # v258: signed out from the dashboard - end the round
            log("Signed out of the game - the rest of this round is skipped.")
            return
        every = task_every(t)
        state = load_json(TASK_STATE_FILE, {})
        today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
        try:                                                 # v710: next times known after a restart too
            import control as _ctl
            _v = state.get(name)
            if isinstance(_v, (int, float)) and _v > time.time() - 3600:
                _ctl.CITY.setdefault("next_runs", {})[name] = int(_v)
        except Exception:
            pass
        # v396: an activity that will not run now needs no look at the screen. The screen was 'recovered' before
        # EVERY entry of the list - also the ones answered with 'not due yet' / 'already done today' (about 600
        # of 1500 on vps-04 in two days, ~5 s and a blind X / BACK search each). Only the red-dot rule needs the
        # screen, so only activities that have a HUD button keep the old order.
        if name == "vip_shop":                               # v492: 6th day of the week, twice
            why = vip_shop_rule(state)
            if why:
                log(f"  - vip_shop: {why}")
                continue
        if name == "conduct_watch" and health_link.review_read_due():   # v617: read right after the 06:55 UTC review
            state[name] = 0
        if not (name in BADGE_OF and time.time() - BADGE_RUN.get(name, 0) > 45 * 60):
            if name in DAILY_ONCE and state.get(daily_key(name)) == today:
                log(f"  - {name}: already done today (game day {today})")
                continue
            if every and time.time() < state.get(name, 0):
                nxt = datetime.datetime.fromtimestamp(state[name])
                log(f"  - {name}: not due yet (next at {nxt:%H:%M})")
                continue
        try:
            recover_screen(g)
        except Exception as e:
            if no_screen_error(e) or game_gone_error(e) or covered_error(e):   # v317/v320/v396: no screen / no game /
                raise                                        # game covered - do not start the next activity blind
        dot = False                                          # v389 owner rule: a red dot on the game button means
        if name in BADGE_OF and time.time() - BADGE_RUN.get(name, 0) > 45 * 60:   # a reward waits there - go now
            try:
                if smart._in_city(g) and BADGE_OF[name] in smart.hud_badges(g.screenshot()):
                    dot = True
            except Exception:
                pass
        if name in DAILY_ONCE and state.get(daily_key(name)) == today and not dot:
            log(f"  - {name}: already done today (game day {today})")
            continue
        if every and time.time() < state.get(name, 0) and not dot:
            nxt = datetime.datetime.fromtimestamp(state[name])
            log(f"  - {name}: not due yet (next at {nxt:%H:%M})")
            continue
        if dot and ((name in DAILY_ONCE and state.get(daily_key(name)) == today) or (every and time.time() < state.get(name, 0))):
            log(f"  {name}: red dot on the {BADGE_OF[name]} button - a reward is waiting, running it now")
            BADGE_RUN[name] = time.time()
        need_ch = smart.ch_blocked(name)                    # v521: opens at a City Hall level (gems 16, help 4)
        if need_ch:
            log(f"  - {name}: skipped - opens at City Hall level {need_ch} (this city is level {smart.city_hall_level()})")
            continue
        need_b = None if name in smart.ROUTINE_MIN_CH else smart.ROUTINE_NEEDS.get(name)   # v337: building not built at this City Hall level
        if need_b and not smart.has_building(need_b):
            log(f"  - {name}: skipped - no {need_b} at City Hall level {smart.city_hall_level()}")
            continue
        try:                                                 # PLAN-01..04: the slot's subscription tier
            import plans
            ok, why = plans.allowed(name, ctl.data or {})
        except Exception:
            ok, why = True, ""
        if not ok:
            log(f"  - plan: {why}")
            try:
                import control
                control.CITY.setdefault("plan_skipped", {})[name] = why
            except Exception:
                pass
            continue
        if name.startswith("leader_") and name not in routines and name not in smart.SMART:
            log(f"  - {name}: أمر القائد قيد التطوير (قريباً) - تم تخطيه")
            continue
        if name not in routines and name not in smart.SMART:
            _unknown_routine(name)
            continue
        h_ok, h_why = health_link.allowed(name)              # v617: HALTED / blacklist / SAFE_MODE = city only
        if not h_ok:
            log(f"  - {name}: skipped - {h_why}")
            continue
        rest = backoff_wait("task:" + name)                  # v396: it failed 3+ times in a row - it rests
        if rest > 0 and not RUN_NOW[0]:
            log(f"  - {name}: resting after repeated failures (next try at "
                f"{datetime.datetime.fromtimestamp(time.time() + rest):%H:%M})")
            continue
        times = t.get("times", 1)
        t = dict(t)
        if name == "gather_gems":                            # v88: the stepper = how many armies go to gems (max 5)
            t["max_armies"] = max(1, min(7, int(times or 1)))   # v423: up to 7 (KvK crystal tech)
            times = 1
        elif name in ("gather",):                            # v88: automatic - every free army
            t["max_armies"] = 7
            times = 1
        else:
            times = 1 if name not in ("collect_city",) else max(1, int(times or 1))
            times = 1
        for n in range(times):
            log(f"> {name} ({n + 1}/{times})")
            scr0 = None
            try:
                scr0 = smart.what_screen(g)
                log(f"  screen: {scr0}")     # v176: what the task starts on
            except Exception:
                pass
            try:
                import brain                                  # BRAIN-01: the bot's memory of its failures
                brain.task_start(name, scr0)
            except Exception:
                brain = None
            TASK_NOW[0], TASK_NOW[1] = time.time(), name
            h_t0, ok = time.time(), None
            CLICKS[0] = 0
            kb_guard.routine(name)
            ctl.write_status(state="working", task=f"{name} {n + 1}/{times}")
            try:
                if name in routines:
                    ok = run_routine(g, name, routines[name])
                else:
                    g.focus()
                    fn = smart.SMART[name]
                    import inspect
                    params = inspect.signature(fn).parameters
                    opts = {k: v for k, v in t.items() if k in params and k not in ("g", "sleep")}
                    unused = sorted(k for k in t if k not in params and k not in TASK_META_KEYS)
                    if unused and UNUSED_LOGGED.get(name) != tuple(unused):    # v252: options the activity ignores
                        UNUSED_LOGGED[name] = tuple(unused)
                        log(f"  ({name}: dashboard options not used by this activity: {', '.join(unused[:8])})")
                        import control as _c
                        _c.CITY.setdefault("task_support", {})[name] = {"ignored_options": unused[:12]}
                    ok = fn(g, sleep, **opts)
                TASK_RESULT[name] = {"at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     "ok": ok is not False, "result": ok if isinstance(ok, str) else None}
                _daycheck(name, ok)
                if ok is False and brain:
                    try:
                        brain.record("fail", brain.last_warning() or f"{name} returned False", task=name)
                    except Exception:
                        pass
                try:                                         # v410: daily report - tasks done / failed (and which)
                    smart.stat("tasks_fail" if ok is False else "tasks_ok")
                    if ok is False:
                        smart.stat("fail_" + name)
                except Exception:
                    pass
                if ok is False:                              # v396: 3 failures in a row -> a rest that doubles
                    rest = backoff_fail("task:" + name)
                    if rest:
                        log(f"  {name}: failed again - it rests {rest / 60:.0f} minutes before the next try "
                            "(new settings or 'run now' end the rest)")
                else:
                    backoff_ok("task:" + name)
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception as e:
                if no_screen_error(e) or game_gone_error(e) or covered_error(e):   # v317/v320/v396: not a code
                    why = ("no screen" if no_screen_error(e) else                   # fault - the round loop
                           "game covered" if covered_error(e) else "game closed")   # reconnects / reopens / waits
                    log(f"  {name}: stopped - " + ("the server screen is not available" if why == "no screen"
                                                   else "another window covers the game" if why == "game covered"
                                                   else "the game window closed (it will be reopened)"))
                    TASK_RESULT[name] = {"at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                         "ok": False, "result": why}
                    if brain:                                # BRAIN-02: remembered as a known, solved state
                        try:
                            brain.record("error", repr(e), task=name)
                        except Exception:
                            pass
                    raise
                kb_guard.error(f"{name}: {e!r}")
                if brain:
                    try:
                        brain.record("error", repr(e), task=name)
                    except Exception:
                        pass
                TASK_RESULT[name] = {"at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "ok": False,
                                     "result": repr(e)[:120]}
                raise
            finally:
                if brain:
                    try:
                        brain.task_end()
                    except Exception:
                        pass
                TASK_NOW[0] = 0.0        # v154: the task ended, the task watchdog is disarmed
                health_link.record_task(name, h_t0, time.time(), ok)   # v617: minutes per character per UTC day
                health_link.publish()
                kb_guard.routine(None)
                try:
                    import control as _c
                    _c.CITY["task_results"] = dict(TASK_RESULT)
                except Exception:
                    pass
            if name == "vip_shop":
                state = load_json(TASK_STATE_FILE, {})
                vip_shop_rule(state, mark="ok" if (ok is not False and ok != "retry") else "miss")
                save_json(TASK_STATE_FILE, state)
            if name in DAILY_ONCE and ok is not False and ok != "retry":
                state = load_json(TASK_STATE_FILE, {})
                state[daily_key(name)] = today
                save_json(TASK_STATE_FILE, state)
                log(f"  {name}: done for today ({today})")
            if every:
                state = load_json(TASK_STATE_FILE, {})
                # v362: a task that keeps saying "retry" (vip_shop: 20+ misses on 28 Nov, 2-5 minutes each) waits
                # longer every time: 30, 60, 120, 240, 360 minutes; a real run resets it.
                rk = daily_key(name).replace("_day", "_retries")
                n_retry = int(state.get(rk, 0)) + 1 if ok == "retry" else 0
                state[rk] = n_retry
                if n_retry >= 3 and n_retry in (3, 5):
                    log(f"  ! {name}: did not work {n_retry} times in a row - waiting longer between tries")
                wait_min = min(360, 30 * 2 ** (n_retry - 1)) if ok == "retry" else \
                    adaptive_wait(name, every, state, worked=(CLICKS[0] >= 4 or time.time() - h_t0 >= 60))
                if name == "tavern" and ok is True:              # v531: nothing free -> no visit every 10 minutes
                    if smart.TAVERN_LAST.get("until_midnight"):
                        g_ = time.gmtime()
                        wait_min = max(wait_min, (24 * 60 - (g_.tm_hour * 60 + g_.tm_min)) + 5)
                    elif smart.TAVERN_LAST.get("none_free"):
                        wait_min = max(wait_min, 60)
                    if smart.TAVERN_LAST.get("gold_min") and smart.TAVERN_LAST.get("none_free"):
                        wait_min = min(wait_min, smart.TAVERN_LAST["gold_min"])
                if name in ("train", "train_troops") and ok is True:   # v688: the saved training timers decide
                    try:                                               # when the queues are looked at again
                        import training as _tr
                        if _tr.NEXT_LOOK[0] > time.time():
                            wait_min = max(1.0, (_tr.NEXT_LOOK[0] - time.time()) / 60)
                    except Exception:
                        pass
                if name == "daily_objectives" and ok is True and smart.OBJ_MORE[0]:
                    wait_min = 10                            # v521: more finished quests are waiting
                try:                                         # v719: a reward activity whose way in was not found rests
                    import rewards as _rw
                    na = _rw.NEXT_AT.pop(name, 0)
                    if na and ok is True:
                        wait_min = max(wait_min, (na - time.time()) / 60)
                except Exception:
                    pass
                state[name] = time.time() + wait_min * 60
                save_json(TASK_STATE_FILE, state)
                log(f"  {name}: next time in {wait_min:.0f} minutes")
                try:                                         # v710 Phase 1: the dashboard shows "next in N min" per activity
                    import control as _ctl
                    nr = _ctl.CITY.setdefault("next_runs", {})
                    nr[name] = int(state[name])
                    for k in [k for k, v in nr.items() if v < time.time() - 86400]:
                        nr.pop(k, None)
                except Exception:
                    pass
            if not ok:
                break
            if name in ("gather", "gather_gems", "attack_barbarians", "chain_barbarians", "rally_fort", "join_rally"):
                try:                                         # v401: an army left or came back - the dashboard list follows
                    recover_screen(g)
                    smart.marches_auto(g, sleep)
                except Exception as e:
                    log(f"  ! armies read failed: {e!r}")
            _, changed = ctl.poll()
            ctl.screenshot_if_asked()
            if changed and not ctl.data.get("running", True):
                log("Paused from dashboard.")
                return
            if os.path.exists(PANEL_PAUSE):
                log("Paused from the Kingbot panel.")
                return
            if smart.conduct_stopped():                      # v616: a Conduct stop ends the round at once (it used
                log("Conduct safety stop - the rest of this round is skipped.")   # to run the remaining tasks)
                return
            if _tasks_sig(ctl.data) != ROUND_SIG[0]:        # v396: the activities list was changed in the dashboard -
                log("Activities changed in the dashboard - starting a new round with the new list now.")
                return                                       # no waiting for the old round to finish
        sleep(t.get("pause_after", 3))


QM_REPLACED = {"train", "train_troops", "heal", "build_upgrade", "alliance_tech", "materials", "scout",
               "read_queues"}                                # v446 (owner): research is a task of its own again


def queue_tasks(tasks):
    """v197: the old separate tasks (train, heal, build_upgrade, research, alliance_tech, materials, scout) are one
    task now: queue_manager, driven by the game's Queue Overview. Settings made before keep working: when the
    dashboard has not sent a queue_manager task yet, it is built from the old ones (on/off and their options)."""
    if any(t.get("routine") in ("train", "train_troops") and ("mode" in t or "inf_on" in t) for t in tasks):
        # v574 (owner): Train Troops is a task of its own again - the queue manager no longer trains
        tasks = [dict(t, train=False) if t.get("routine") == "queue_manager" else t for t in tasks]
    if any(t.get("routine") == "queue_manager" for t in tasks):
        return tasks
    old = {t.get("routine"): t for t in tasks}
    def on(name, default=False):
        t = old.get(name)
        return bool(t.get("enabled", True)) if t else default
    tr = old.get("train") or old.get("train_troops") or {}
    qm = {"routine": "queue_manager", "enabled": True,
          "train": on("train") or on("train_troops"), "heal": on("heal"), "build": on("build_upgrade"),
          "research": False, "donate": on("alliance_tech", True), "materials": on("materials"),
          "scout": on("scout"), "donate_min": 10,
          "inf_tier": tr.get("inf_tier", "4"), "arch_tier": tr.get("arch_tier", "4"),
          "cav_tier": tr.get("cav_tier", "4"), "siege_tier": tr.get("siege_tier", "4"),
          "fast": tr.get("fast", False), "use_bag": tr.get("use_bag", False),
          "heal_speedups": (old.get("heal") or {}).get("speedups", False),
          "build_mode": (old.get("build_upgrade") or {}).get("mode", "smart"),
          "build_speedups": (old.get("build_upgrade") or {}).get("speedups", False),
          "focus": (old.get("research") or {}).get("focus", "balanced"),
          "research_speedups": (old.get("research") or {}).get("speedups", False),
          "mat_kinds": (old.get("materials") or {}).get("kinds", ["leather", "ore", "ebony", "bone"])}
    out = [t for t in tasks if t.get("routine") not in QM_REPLACED]
    i = next((k + 1 for k, t in enumerate(out) if t.get("routine") == "collect_city"), 0)
    out.insert(i, qm)
    return out


STATE_AR = {"no_screen": "الشاشة مطفأة (لا يوجد اتصال سطح مكتب بعيد)", "error": "حدث خطأ، سيحاول مجدداً", "working": "يعمل الآن", "waiting": "ينتظر الجولة القادمة", "sleeping": "خارج ساعات العمل",
            "paused": "موقوف مؤقتاً", "stopped": "متوقف"}


def status_text():
    s = ctl.last or {}
    rec = load_json(ROUTINES_FILE, {})
    lines = [f"👑 Kingbot v{local_version()}",
             f"الحالة: {STATE_AR.get(s.get('state'), 'يبدأ')}",
             f"المهمة: {s.get('task') or '—'}",
             f"الجولة القادمة: {(s.get('next_round') or '—')[11:16] or '—'}",
             f"الأنشطة المسجّلة: {len(rec)}",
             f"لوحة التحكم: {'متصلة' if ctl.root else 'غير متصلة (Google Drive)'}"]
    return "\n".join(lines)


PID_FILE = os.path.join(BASE, "kingbot.pid")
HEARTBEAT_FILE = os.path.join(BASE, "heartbeat.txt")   # v193: written every 15 s by the watchdog thread


def _process_alive(pid):
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False


PID_MAX_AGE = 180        # v168: a pid file older than this is stale, even if the pid exists


def _touch_pid():
    try:
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def _single_instance():
    """v166/v168: refuse to run next to another Kingbot that is really alive.

    A pid alone is not enough: a half-dead instance kept the file and blocked every new start.
    The running bot refreshes the file; if it is older than PID_MAX_AGE it is taken over.
    """
    try:
        old = int(open(PID_FILE).read().strip())
    except Exception:
        old = 0
    if old and old != os.getpid() and _process_alive(old):
        try:
            age = time.time() - os.path.getmtime(PID_FILE)
        except Exception:
            age = PID_MAX_AGE + 1
        if age < PID_MAX_AGE:
            log(f"! another Kingbot is already running (pid {old}, heartbeat {age:.0f}s old) - exiting")
            os._exit(0)                  # hard exit: no thread is allowed to keep this process alive
        log(f"  the pid file of {old} is stale ({age:.0f}s) - this instance takes over")
    _touch_pid()


# ---------------- TASK-08: smart interval scheduling (human-like sessions and breaks, daily hour cap) ----------------
import control
SS_FILE = os.path.join(BASE, "smart_schedule_state.json")


def _ss_cfg(settings):
    c = (settings or {}).get("smart_schedule") or {}
    def num(k, d, lo, hi):
        try:
            return max(lo, min(hi, float(c.get(k, d))))
        except Exception:
            return d
    return {"enabled": bool(c.get("enabled")), "limit_h": num("daily_active_hours_limit", 14, 1, 24),
            "work_min": num("work_session_minutes", 90, 10, 600), "break_min": num("break_duration_minutes", 20, 1, 240),
            "jitter": num("jitter_percent", 15, 0, 50) / 100.0}


def _ss_state():
    st = load_json(SS_FILE, {}) or {}
    day = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    if st.get("day") != day:                          # a new game day (00:00 UTC): counters start again
        st = {"day": day, "active_sec": 0.0, "session_start": None, "session_len": 0, "break_until": 0}
    return st


def _ss_publish(cfg, st, state):
    try:
        control.CITY["smart_schedule"] = {"enabled": cfg["enabled"], "state": state, "active_h": round(st.get("active_sec", 0) / 3600, 2),
                                          "limit_h": cfg["limit_h"], "break_until": st.get("break_until") or 0, "day": st.get("day"),
                                          "at": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"}
    except Exception:
        pass


def smart_schedule_gate(settings):
    """TASK-08: (state, seconds to rest) - state 'active' (go on), 'break' or 'done' (daily cap reached)."""
    cfg = _ss_cfg(settings)
    WAIT_JITTER[0] = cfg["jitter"] if cfg["enabled"] else 0.0
    CLICK_JITTER_PX[0] = 0                                  # TASK-19: exact clicks (owner's choice), no pixel jitter
    if not cfg["enabled"]:
        control.CITY.pop("smart_schedule", None)
        return "active", 0
    st, now = _ss_state(), time.time()
    if st.get("active_sec", 0) >= cfg["limit_h"] * 3600:
        save_json(SS_FILE, st); _ss_publish(cfg, st, "done")
        return "done", 300
    if now < (st.get("break_until") or 0):
        _ss_publish(cfg, st, "break")
        return "break", min(120, st["break_until"] - now)
    if not st.get("session_start"):
        j = cfg["jitter"]
        st["session_start"] = now
        st["session_len"] = cfg["work_min"] * 60          # v703: fixed (no jitter)
        st["break_until"] = 0
        log(f"Smart schedule: new work session of about {st['session_len'] / 60:.0f} min "
            f"({st.get('active_sec', 0) / 3600:.1f} / {cfg['limit_h']:g} h today).")
    elif now - st["session_start"] >= st.get("session_len", cfg["work_min"] * 60):
        j = cfg["jitter"]
        rest = cfg["break_min"] * 60                      # v703: fixed (no jitter)
        st["session_start"], st["break_until"] = None, now + rest
        log(f"Smart schedule: taking a break of about {rest / 60:.0f} min.")
        save_json(SS_FILE, st); _ss_publish(cfg, st, "break")
        return "break", min(120, rest)
    save_json(SS_FILE, st); _ss_publish(cfg, st, "active")
    return "active", 0


def smart_schedule_add(settings, seconds):
    """TASK-08: add the time of one round to today's active runtime."""
    if seconds > 0:
        try:
            smart.stat("active_min", round(seconds / 60.0, 1))      # EARN-03: farming efficiency per active hour
        except Exception:
            pass
    cfg = _ss_cfg(settings)
    if not cfg["enabled"] or seconds <= 0:
        return
    st = _ss_state()
    st["active_sec"] = st.get("active_sec", 0) + seconds
    if st["active_sec"] >= cfg["limit_h"] * 3600:
        log(f"Smart schedule: {cfg['limit_h']:g} active hours reached today - resting until the game reset (00:00 UTC).")
    save_json(SS_FILE, st); _ss_publish(cfg, st, "done" if st["active_sec"] >= cfg["limit_h"] * 3600 else "active")


def main():
    _single_instance()
    log(f"Kingbot v{local_version()} starting.")
    try:
        smart.stat("restarts")                                 # TASK-16: restarts per day
    except Exception:
        pass
    try:
        import server_config
        me = server_config.me()
        log(f"Server: {me.get('id')}" + (" (main, old file paths)" if me.get("legacy") else "")
            + f" - settings {me.get('control')}, status {me.get('status')}")
    except Exception as e:
        log(f"! server config: {e!r}")
    if check_and_update(log):
        sys.exit(RESTART_CODE)
    start_ver = local_version()
    START_VER[0] = start_ver
    log("Kingbot started. Hold F12 or move the mouse to a screen corner to stop.")
    try:
        import control as _cm
        _cm.account_brain_migrate(log)
        smart.purge_old_rotation_notes()
        smart.scrub_foreign_chars()                        # v517: a previous account's brain files are put away once
    except Exception as e:
        log(f"  ! account brain: {e!r}")
    try:                                                       # v390: not a background job any more
        import server_config as _sc
        _pw = str(_sc.get("PRIORITY", "above_normal") or "above_normal").lower()
        if _pw != "off":
            log("  speed: " + boost_priority(_pw))
    except Exception as e:
        log(f"  ! speed: priority not set: {e!r}")
    if is_admin():
        log("Running as administrator: clicks can reach the game.")
    else:
        log("! NOT running as administrator. The game runs elevated, so Windows blocks the bot's clicks. "
            "Close Kingbot and start 3_start_bot.bat with right-click > Run as administrator.")
    ctl.poll()
    watchdog()
    start_panel()
    import telegram_link
    telegram_link.start(ctl, status_text)
    while True:
        try:
            if check_and_update(log) or local_version() != start_ver:
                sys.exit(RESTART_CODE)
            settings, source = current_settings()
            if not settings.get("running", True) and not RUN_NOW[0]:
                log("Paused (from dashboard). Waiting for new settings.")
                n_p = 0
                while True:
                    # v536 (owner, 4 Dec): a paused bot did not look at the game at all, so a game that was signed
                    # out by hand never showed the "log in to the game" card in the dashboard. Paused or not, the
                    # login window is noticed (every 2 minutes) and the dashboard login works. Nothing is pressed.
                    lw = False
                    try:
                        lw = bool(game_login.find_login_window(0))
                    except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                        raise
                    except Exception as e:
                        log(f"! login check while paused failed: {e!r}")
                    if lw:
                        log("  paused, but the game shows its Log In window - waiting for the login from the dashboard")
                        login_wait()
                        break
                    # v543 (4 Dec): a login finished while the bot was paused left the dashboard on "updating the
                    # data" for ever: nobody looked at the game, so the account was never identified. Paused or not,
                    # after a login the bot looks (every 2 minutes) and, on the city or the map, reads the governor
                    # profile once - that is what ends the wait. Nothing else is done while paused.
                    try:
                        import control as _pc2, common as _cm2
                        _h = _pc2.private_hold()
                        if (_h and _h.get("login_at")) or smart.signed_out():
                            g = get_game()
                            if g:
                                _img = g.screenshot()
                                if float(_img.mean()) < 8:
                                    log("  paused after a login: the game picture is black - the account cannot be read yet")
                                    _cm2.console_attach(log)
                                elif smart.what_screen(g) in ("city", "map"):
                                    smart.clear_signed_out("the game is logged in again")
                                    log("  paused after a login: reading the governor profile once, so the dashboard shows the account")
                                    smart.read_profile(g, sleep)
                    except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                        raise
                    except Exception as e:
                        log(f"! account check while paused failed: {e!r}")
                    idle(120, state="paused")
                    n_p += 1
                    # v521: a paused server never looked for updates (the test server sat on v511 for a day and
                    # held the others back). It checks every 10 minutes now.
                    if n_p % 5 == 0 and (check_and_update(log) or local_version() != start_ver):
                        sys.exit(RESTART_CODE)
                continue
            fz = settings.get("freeze_until")
            if fz:
                try:
                    until = datetime.datetime.fromisoformat(str(fz).replace("Z", "+00:00"))
                    if datetime.datetime.now(datetime.timezone.utc) < until:
                        if time.time() - PAUSE_LOGGED[0] > 1800:
                            log(f"Frozen from the dashboard until {until:%Y-%m-%d %H:%M} UTC.")
                            PAUSE_LOGGED[0] = time.time()
                        idle(300, state="frozen")
                        continue
                except Exception as e:
                    log(f"! freeze_until not understood: {fz!r} ({e!r})")
            _pw = in_daily_pause(settings)
            if _pw:
                if time.time() - PAUSE_LOGGED[0] > 600:
                    log(f"Daily break {_pw} UTC - Kingbot starts again when it ends.")
                    PAUSE_LOGGED[0] = time.time()
                pause_close_game(settings, _pw)
                idle(60, state="sleeping")
                continue
            if not in_schedule(settings):
                log("Outside working hours (scheduler). Sleeping.")
                idle(300, state="sleeping")
                continue
            try:                                                       # GUIDE-18: run ranges (UTC), offset, <15 min rule
                rg_run, rg_wait, rg_prof, rg_why = automation.sched_gate(settings)
            except Exception as e:
                rg_run, rg_wait, rg_prof, rg_why = True, 0, "", ""
                log(f"! smart scheduler ranges failed: {e!r}")
            if not rg_run and not RUN_NOW[0]:
                if time.time() - PAUSE_LOGGED[0] > 1800:
                    log(f"Smart scheduler: {rg_why}.")
                    PAUSE_LOGGED[0] = time.time()
                idle(rg_wait, state="sleeping", task="smart scheduler: " + rg_why)
                continue
            if rg_prof:
                settings = automation.apply_range_profile(settings, rg_prof)
            ss_state, ss_wait = smart_schedule_gate(settings)          # TASK-08
            if ss_state != "active" and not RUN_NOW[0]:
                idle(ss_wait, state="sleeping", task="smart schedule: " + ("on a break" if ss_state == "break" else "daily hours used up"))
                continue
            # v511: the login check comes BEFORE the character rotation. On 3 Dec the bot started with the game at its
            # Log In window and first tried to switch character there (pressed X, tapped for the profile) before it
            # noticed the login. Nothing is pressed on a signed-out game.
            try:
                if game_login.find_login_window(0):
                    login_wait()
                    continue
                if smart.signed_out():
                    signed_out_wait()
                    continue
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception as e:
                log(f"! login check before rotation failed: {e!r}")
            try:
                settings = rotation_settings(settings)
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception as e:
                import traceback
                log(f"! character rotation failed: {e!r}")
                log(traceback.format_exc()[-600:])
            try:
                settings = schedule_profile(settings)                 # GUIDE-17: profile for a time window
            except Exception as e:
                log(f"! scheduled profile failed: {e!r}")
            try:                                                       # TASK-15: if-this-then-that rules
                settings, rule_skip = automation.apply_rules(settings)
            except Exception as e:
                rule_skip = False
                log(f"! automation rules failed: {e!r}")
            try:
                automation.publish_daily_stats()                       # TASK-16
            except Exception:
                pass
            if rule_skip and not RUN_NOW[0]:
                log("A rule says: skip this round.")
                idle(min(900, int(settings.get("loop_minutes", 60)) * 60), state="sleeping", task="rule: skip this round")
                continue
            if EFF[0]:
                source += f", character {load_json(ROT_FILE, {}).get('name')}"
            if SCHED_PROF[0]:
                source += f", scheduled profile '{SCHED_PROF[0]}'"
            if signout_due():                                 # v258: the owner's scheduled sign-out
                g_ = get_game()
                if g_:
                    res = smart.sign_out(g_, sleep, "schedule")
                    kb_guard.command("action", "sched-" + time.strftime("%Y%m%d"), "sign_out", "done" if res == "done" else "failed", res)
            if game_login.find_login_window(0):             # v262 LOGIN-01: never signed in - ask the dashboard
                login_wait()
                continue
            if smart.signed_out():
                signed_out_wait()
                continue
            if smart.conduct_stopped():                      # URGENT-02: Conduct at or below the safety limit
                conduct_stop_wait()
                continue
            try:
                smart.survey_restore()                          # v464: this character's saved buildings for the dashboard
            except Exception:
                pass
            log(f"Round started (settings from {source}).")
            _publish_other_chars()                           # v711: other characters' armies (kept per character)
            try:                                             # v711: this character's last members reading
                import leader_members as _lm, control as _c3, health_link as _hl
                _w = _hl.char() or "default"
                _m = (load_json(_lm.STATE, {}) or {}).get(_w)
                if _m:
                    _c3.CITY["members"] = dict(_m, char=_w)
                else:
                    _c3.CITY.pop("members", None)
            except Exception:
                pass
            try:                                             # v711: subscription days left for the dashboard
                import server_config, control as _c2
                _sub = server_config.subscription()
                if _sub:
                    _c2.CITY["subscription"] = {"end": int(_sub["end"]), "days": _sub["days"], "frozen": _sub["frozen"],
                                                "left_days": max(0, int((_sub["end"] - time.time()) // 86400))}
                else:
                    _c2.CITY.pop("subscription", None)
            except Exception:
                pass
            try:                                             # v685: back from the zoomed-out waiting view
                if smart.PARKED[0] and find_window():
                    smart.unpark_view(Game(), sleep)
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception:
                pass
            _daycheck()
            try:
                city_growth_care(settings)                    # v514: City Hall level, buildings list, new buildings
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception as e:
                log(f"  ! city growth care failed: {e!r}")
            RUN_NOW[0] = False
            try:
                if find_window():
                    smart.probe_click_mode(Game(), sleep)      # v183: once per run
            except Exception as e:
                log(f"  ! click probe failed: {e!r}")
            LAST_ROUND[0] = time.time()
            no_sleep()
            session_watch()                                  # v170: bring a disconnected screen back first
            stream_keeper()
            observer_keeper()
            t_round = time.time()
            try:
                try:
                    one_round(settings)
                finally:
                    try:
                        smart_schedule_add(settings, time.time() - t_round)   # TASK-08
                    except Exception:
                        pass
            except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                raise
            except Exception as e:
                if "screen grab failed" in str(e):
                    log("! The server screen is switched off (nobody is connected by Remote Desktop).")
                    try:                                     # v170: the launch may be retried at once
                        import game_launcher
                        if os.path.exists(game_launcher.LAST_TRY_FILE):
                            os.remove(game_launcher.LAST_TRY_FILE)
                    except Exception:
                        pass
                    SESSION_WATCH[0] = 0.0
                    if kb_guard.HEALTH.get("session") != "disconnected":    # v304: minimised RDP window
                        kb_guard.force_console(log, after_ok=_after_console)
                    if session_watch() and keep_screen_alive_ok():
                        log("  keep-screen: the screen is on again - continuing in 20 seconds")
                        idle(20, state="working")
                    else:
                        log("  Kingbot cannot see or click the game now. Waiting 5 minutes ...")
                        idle(300, state="no_screen")
                elif covered_error(e):                       # v396: nothing was clicked or typed into that window
                    log(f"! {e} - waiting 2 minutes, then the game is lifted to the front again")
                    if time.time() - COVER_NOTE[0] > 3600:   # one dashboard note per hour, not one every 2 minutes
                        COVER_NOTE[0] = time.time()
                        try:
                            smart.notify("warn", "نافذة برنامج آخر تغطي اللعبة على السيرفر — البوت ينتظر ولا يضغط على شيء")
                        except Exception:
                            pass
                    idle(120, state="no_screen")
                else:
                    import traceback
                    kb_guard.error(f"round: {e!r}")
                    log(f"! Error in this round: {e!r}")
                    log(traceback.format_exc()[-600:])
                    if "window is black" in str(e):
                        # v172: a black picture only means the game is covered or the screen is
                        # off - never close it (closing it is what caused the endless reopen loop).
                        log("  the game picture is black - leaving the game alone and waiting")
                        idle(120, state="no_screen")
                    elif "Game window closed" in str(e) or "frozen" in str(e):
                        # the window is really gone: say so and put it back at once
                        try:
                            smart.notify("warn", "أُغلقت نافذة اللعبة — يحاول البوت فتحها من جديد")
                        except Exception:
                            pass
                        import game_launcher
                        game_launcher.ensure_game_running(sleep)
                    idle(60, state="error")
                continue
            if ctl.data and not ctl.data.get("running", True):
                continue
            mins = settings.get("loop_minutes", 60)
            due = soonest_due(settings)
            if due:   # wake up earlier for an activity with its own timer (e.g. collect_city)
                mins = min(mins, max(1.0, (due - time.time()) / 60 + 0.2))
            if EFF[0]:  # v136: wake up for the next character switch
                rt = load_json(ROT_FILE, {}).get("until")
                if rt:
                    mins = min(mins, max(1.0, (rt - time.time()) / 60 + 0.2))
            nxt = datetime.datetime.now().astimezone() + datetime.timedelta(minutes=mins)
            log(f"Round finished. Next round at {nxt:%H:%M}.")
            if mins >= 10 and settings.get("park_on_map", True):   # v685 (owner): wait on the zoomed-out map (v689: only for a wait of 10+ min - short waits went out and back every few minutes)
                try:
                    if find_window():
                        smart.park_view(Game(), sleep)
                except (Stop, NewSettings, SystemExit, pyautogui.FailSafeException):
                    raise
                except Exception:
                    pass
            ARMY_FULL_SEEN[0] = False
            idle(mins * 60, state="waiting",                 # v703: no random seconds (owner's rule, 5 Dec)
                 next_round=nxt.isoformat(timespec="seconds"),
                 last_round=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
        except NewSettings:
            log("New settings received from dashboard.")
            backoff_reset("new settings")                    # v396: the owner changed something - try everything again
            continue
        except ArmyBack:
            log("An army came back to the city. Starting a round to send it out again.")
            continue


if __name__ == "__main__":
    try:
        main()
    except Stop:
        log("Stopped by F12.")
        ctl.write_status(state="stopped")
    except pyautogui.FailSafeException:
        log("Stopped: mouse moved to screen corner.")
        ctl.write_status(state="stopped")
