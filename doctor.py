# -*- coding: utf-8 -*-
"""
CrownBot doctor (v488) - a small program next to bot.py (started by it, like observer.py and stream_bot.py).

The watchdog task restarts a bot that is DEAD and the boot guard undoes an update that cannot START. Nothing
looked at a bot that is alive and busy but is not playing: on 2 Dec it "played" a web page for 6.5 hours and
wrote 'screen not recognised' five thousand times. The doctor reads what the other programs write and acts
on that - it never clicks, never presses a key and never moves the mouse:

  rule lost     the bot does not know the screen for 10 minutes (many 'screen not recognised', no good screen)
                -> the game program is closed (taskkill); the bot starts it again by itself
  rule no_game  the game does not open again and again            -> report (a person is needed)
  rule dark     the observer sees a black / unreadable game for 10 minutes -> the game is closed like 'lost'
  rule alerts   the alert channel answers 'Unauthorized'           -> shown on the dashboard (no alert can arrive)

Every case becomes a report: what was seen, what was done, the last log lines (secrets removed). The report
is kept in doctor_state.json (status.json -> doctor) and uploaded to servers/<id>/outbox/doctor/<time>.json,
where it can be read and answered with a fix (a new version; the bot installs it by itself).

A cure is tried at most twice in two hours; after that the doctor only reports. It stops when the dashboard
switches it off (live_state.json -> doctor.enabled == false) or when the bot is gone.
"""
import os, sys, re, json, time, datetime, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
LOG = os.path.join(BASE, "log.txt")
LIVE_FILE = os.path.join(BASE, "live_state.json")
OBS_FILE = os.path.join(BASE, "observer_state.json")
STATE_FILE = os.path.join(BASE, "doctor_state.json")
PID_FILE = os.path.join(BASE, "doctor.pid")
OWN_LOG = os.path.join(BASE, "doctor.log")

VERSION = 1
TICK = 30
WINDOW = 600            # seconds looked back
LOST_LINES = 25         # 'screen not recognised' lines inside the window
CURE_GAP = 1800         # between two cures
CURE_MAX = 2            # cures in CURE_SPAN, then report only
CURE_SPAN = 7200
STALE = 300

TS = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]")
BAD = re.compile(r"screen not recognised|screen: still unknown")
GOOD = re.compile(r"screen recovered|screen: (city|map)\b|queue\(s\) read|\]   resources:|read_profile: \S+ \[")
NO_GAME = re.compile(r"The game did not open within|Game window not found")
ALERT_401 = re.compile(r"Telegram connection failed.*401|alert: (telegram|discord) failed")


def _say(msg):
    try:
        if os.path.isfile(OWN_LOG) and os.path.getsize(OWN_LOG) > 200_000:
            os.replace(OWN_LOG, OWN_LOG + ".old")
        with open(OWN_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass


def _botlog(msg):
    """One line in the bot's own log, so the dashboard log shows what the doctor did."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + "  doctor: " + str(msg) + "\n")
    except Exception:
        pass
    _say(msg)


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _pid_alive(pid):
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=15, creationflags=0x08000000).stdout
        return str(pid) in out
    except Exception:
        return False


def _single_instance():
    try:
        old = int(open(PID_FILE, encoding="utf-8").read().strip())
    except Exception:
        old = 0
    if old and old != os.getpid() and _pid_alive(old):
        return False
    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    return True


def tail_lines(path=LOG, size=96_000):
    """The last lines of the log as [(epoch or None, text)]."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - size))
            raw = f.read().decode("utf-8", "replace")
    except Exception:
        return []
    out, last = [], None
    for ln in raw.splitlines()[1:]:
        m = TS.match(ln)
        if m:
            try:
                last = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
            except Exception:
                pass
        out.append((last, ln))
    return out


def examine(lines, now, obs=None, live=None):
    """What is wrong right now: [(rule, text)]. Pure - tested without Windows."""
    found = []
    recent = [(t, l) for t, l in lines if t and now - t <= WINDOW and "  doctor: " not in l]
    bad = [t for t, l in recent if BAD.search(l)]
    good = [t for t, l in recent if GOOD.search(l)]
    paused = bool(live) and (live.get("running") is False or str(live.get("state") or "") in ("paused", "frozen"))
    if not paused:
        if len(bad) >= LOST_LINES and not good:
            found.append(("lost", f"the bot did not know the screen {len(bad)} times in {WINDOW // 60} minutes and saw no known screen"))
        if sum(1 for t, l in recent if NO_GAME.search(l)) >= 2:
            found.append(("no_game", "the game did not open (launcher / update / login may need a person)"))
        if obs and now - float(obs.get("ts") or 0) < 120 and obs.get("screen") in ("black", "unreadable") \
                and not good and not any(r == "lost" for r, _ in found):
            dark_for = int(obs.get("frozen_s") or 0) if obs.get("screen") == "black" else int(obs.get("ocr_fail") or 0) * 12
            if dark_for >= WINDOW or obs.get("screen") == "unreadable":
                found.append(("dark", f"the observer sees a {obs.get('screen')} game picture"))
    hour = [(t, l) for t, l in lines if t and now - t <= 3600]
    if any(ALERT_401.search(l) for _, l in hour):
        found.append(("alerts", "the alert channel refuses the bot (Telegram 401: the bot token in telegram.txt is not valid)"))
    return found


def close_game():
    done = []
    for exe in ("MASS.exe",):
        try:
            r = subprocess.run(["taskkill", "/IM", exe, "/F"], capture_output=True, timeout=30, creationflags=0x08000000)
            if r.returncode == 0:
                done.append(exe)
        except Exception:
            pass
    try:                                              # the bot waits 90 s between two game starts: start at once
        f = os.path.join(BASE, "game_last_try.txt")
        import game_launcher
        f = getattr(game_launcher, "LAST_TRY_FILE", f)
        if os.path.exists(f):
            os.remove(f)
    except Exception:
        pass
    return done


def _version():
    return (_load(os.path.join(BASE, "version.json"), {}) or {}).get("version")


def upload(report):
    try:
        import control, server_config
        from common import redact
        raw = json.dumps(control._seal_json(json.loads(redact(json.dumps(report, ensure_ascii=False))),
                                            ("id", "at", "rule", "version")), ensure_ascii=False, indent=1).encode("utf-8")
        path = server_config.path("status").rsplit("/", 1)[0] + "/doctor/" + report["id"] + ".json"
        return bool(control._gh_put_bytes(path, raw, "doctor: report " + report["rule"]))
    except Exception as e:
        _say(f"upload failed: {e!r}")
        return False


def discord(text):
    try:
        import server_config, alerts
        url = server_config.get("DISCORD_WEBHOOK")
        if url and str(url).startswith("https://"):
            alerts._discord(url, text, None)
            return True
    except Exception as e:
        _say(f"discord failed: {e!r}")
    return False


def main():
    if not _single_instance():
        return
    _say(f"doctor v{VERSION} started (pid {os.getpid()})")
    st = _load(STATE_FILE, {}) or {}
    cures = [c for c in (st.get("cures") or []) if time.time() - c < CURE_SPAN]
    reports = (st.get("reports") or [])[-8:]
    said = dict(st.get("said") or {})
    while True:
        now = time.time()
        live = _load(LIVE_FILE, {})
        if live.get("ts") and now - float(live["ts"]) > STALE:
            _say("the bot has been silent - stopping (the watchdog task looks after a dead bot)")
            break
        if (live.get("doctor") or {}).get("enabled") is False:
            _say("switched off from the dashboard - stopping")
            break
        obs = _load(OBS_FILE, None)
        lines = tail_lines()
        found = examine(lines, now, obs, live)
        cures = [c for c in cures if now - c < CURE_SPAN]
        flags = {"alerts_broken": any(r == "alerts" for r, _ in found)}
        for rule, text in found:
            if rule == "alerts":
                continue
            if now - float(said.get(rule) or 0) < CURE_GAP:
                continue
            said[rule] = now
            action = "report only"
            if rule in ("lost", "dark"):
                if len(cures) < CURE_MAX:
                    closed = close_game()
                    cures.append(now)
                    action = ("closed the game (" + ", ".join(closed) + ") - the bot starts it again") if closed \
                        else "tried to close the game - it was not running; the bot starts it"
                else:
                    action = f"already cured {CURE_MAX} times in {CURE_SPAN // 3600} hours - a person is needed"
            rep = {"id": time.strftime("%Y%m%d-%H%M%S") + "-" + rule, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                   "rule": rule, "seen": text, "action": action, "version": _version(), "task": live.get("task"),
                   "state": live.get("state"), "observer": {k: (obs or {}).get(k) for k in ("screen", "frozen_s", "ocr_fail")},
                   "log": [l for _, l in lines[-150:]]}
            _botlog(f"{text} -> {action}")
            rep["uploaded"] = upload(rep)
            discord(f"🩺 CrownBot doctor: {text}\n→ {action}")
            reports.append({k: rep[k] for k in ("id", "at", "rule", "seen", "action", "uploaded")})
            reports = reports[-8:]
        try:
            _save(STATE_FILE, {"v": VERSION, "pid": os.getpid(), "ts": now, "cures": cures, "said": said, "reports": reports,
                               "flags": flags, "now": [list(x) for x in found]})
        except Exception:
            pass
        time.sleep(TICK)
    try:
        if open(PID_FILE, encoding="utf-8").read().strip() == str(os.getpid()):
            os.remove(PID_FILE)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as _e:
        _say(f"crashed: {_e!r}")
        raise
