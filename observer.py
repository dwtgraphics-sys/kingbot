# -*- coding: utf-8 -*-
"""
CrownBot observer (v483) - a second, READ-ONLY program that runs next to bot.py (started by it, like stream_bot.py).

It never clicks, never presses a key and never moves the mouse or a window. It only:
  1. photographs the game window (PrintWindow, works under other windows) every few seconds,
  2. reads the 5 resource counters in the header (food, wood, stone, gold, gems) - no panel needs opening,
  3. judges the screen: ok / black / frozen / no game window,
  4. takes the small panel results the main bot already read (marches, queue monitor) from observer_in.json,
  5. uploads all of it to its OWN file (servers/<id>/outbox/observer.json), on its own thread, so the dashboard
     is fresh even while the main bot is busy with a long task and its own status upload is late.

Files (all next to bot.py):
  observer_state.json  written here, read by the main bot (skips its slow OCR when this reading is fresh)
  observer_in.json     written by the main bot (control.observer_push): marches / queue monitor, small
  observer.pid, observer.log
It stops by itself when the dashboard switches it off (live_state.json -> observer.enabled == false), when the bot
stops answering, or when it is replaced by a newer copy of this file.
"""
import os, sys, json, time, datetime, threading

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
STATE_FILE = os.path.join(BASE, "observer_state.json")
IN_FILE = os.path.join(BASE, "observer_in.json")
LIVE_FILE = os.path.join(BASE, "live_state.json")
PID_FILE = os.path.join(BASE, "observer.pid")
LOG_FILE = os.path.join(BASE, "observer.log")

TICK = 10             # seconds between pictures (v484: was 4 - as light on the game window as possible)
READ_EVERY = 12       # a resource reading at most this often
UP_MIN = 20           # an upload at most this often (one GET + one PUT on GitHub)
UP_BEAT = 150         # ... and at least this often (heartbeat) while the game is fine
FROZEN_AFTER = 420    # an identical picture for this long = the game hangs (the city always moves a little)
STALE = 300           # the bot has not written live_state.json for this long -> it is gone, stop
VERSION = 2


def _log(msg):
    try:
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 200_000:
            os.replace(LOG_FILE, LOG_FILE + ".old")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass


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


def _now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _pid_alive(pid):
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=15, creationflags=0x08000000).stdout
        return str(pid) in out
    except Exception:
        return False


def _single_instance():
    """One copy only. The newer copy of the file wins (the main bot kills an old one when this file changes)."""
    try:
        old = int(open(PID_FILE, encoding="utf-8").read().strip())
    except Exception:
        old = 0
    if old and old != os.getpid() and _pid_alive(old):
        return False
    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    return True


class Eyes:
    """Read-only window picture. Uses common's PrintWindow helpers; nothing here touches the game."""

    def __init__(self):
        import common
        self.c = common
        self.hwnd = 0

    def frame(self):
        c = self.c
        if not self.hwnd or not c.user32.IsWindow(self.hwnd):
            self.hwnd = c.find_window()
        if not self.hwnd:
            return None, "no_window"
        _x, _y, w, h = c.client_rect(self.hwnd)
        if w < 200 or h < 200:
            return None, "no_window"
        try:                                             # v484: never ask a window that is not answering for a picture
            if c.user32.IsHungAppWindow(self.hwnd):
                return None, "not_responding"
        except Exception:
            pass
        fr = c._printwindow_safe(self.hwnd, w, h)
        if fr is None:
            return None, "no_capture"
        if float(fr.mean()) < 8 or float(fr.std()) < 3:
            return fr, "black"
        return fr, "ok"


def _sig(frame):
    import cv2
    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (96, 54), interpolation=cv2.INTER_AREA)
    return small.tobytes()


class Uploader(threading.Thread):
    """Own thread: the picture loop never waits for GitHub."""

    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.pending = None
        self.last_ok = 0.0
        self.fails = 0
        self.wake = threading.Event()

    def put(self, doc):
        with self.lock:
            self.pending = doc
        self.wake.set()

    def run(self):
        while True:
            self.wake.wait(5)
            self.wake.clear()
            with self.lock:
                doc, self.pending = self.pending, None
            if not doc:
                continue
            try:
                import control, server_config
                from common import redact
                raw = json.dumps(control._seal_json(json.loads(redact(json.dumps(doc, ensure_ascii=False))),
                                                    control.PUBLIC_STATUS), ensure_ascii=False).encode("utf-8")
                path = server_config.path("status").rsplit("/", 1)[0] + "/observer.json"
                if control._gh_put_bytes(path, raw, "observer"):
                    self.last_ok, self.fails = time.time(), 0
                else:
                    self.fails += 1
                    _log(f"upload failed ({self.fails})")
                    time.sleep(min(60, 5 * self.fails))
            except Exception as e:
                self.fails += 1
                _log(f"upload error: {e!r}")
                time.sleep(min(60, 5 * self.fails))


def main():
    if not _single_instance():
        return
    try:
        os.nice(0)
    except Exception:
        pass
    try:                                             # below normal priority: the game and the bot come first
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
    except Exception:
        pass
    _log(f"observer v{VERSION} started (pid {os.getpid()})")
    eyes = Eyes()
    import smart, server_config
    up = Uploader()
    up.start()

    res, res_ts, res_prev = {}, 0.0, {}
    screen, sig, same_since = "starting", None, time.time()
    last_read = last_up = 0.0
    last_doc_key = None
    ocr_fail = 0
    in_seen = 0.0
    panels = {}

    while True:
        t0 = time.time()
        live = _load(LIVE_FILE, {})
        if live.get("ts") and t0 - float(live["ts"]) > STALE:
            _log("the bot has been silent - stopping")
            break
        if (live.get("observer") or {}).get("enabled") is False:
            _log("switched off from the dashboard - stopping")
            break

        fr, st = eyes.frame()
        if fr is not None and st == "ok":
            s = _sig(fr)
            if s != sig:
                sig, same_since = s, t0
            elif t0 - same_since > FROZEN_AFTER:
                st = "frozen"
        if st == "ok" and ocr_fail >= 50:               # v487 (was 20: panels cover the bar for minutes) v484: a picture that never shows the resource bar for minutes is not
            st = "unreadable"                            # the game as we know it (2 Dec: a web page was "ok" for 6 hours)
        screen = st

        if st in ("ok", "unreadable") and t0 - last_read >= READ_EVERY:
            last_read = t0
            try:
                r, lines, err = smart.parse_resources(fr, res_prev, tag="res_bar_obs")
            except Exception as e:
                r, lines, err = {}, [], repr(e)
            if r:
                ocr_fail = 0
                res_prev = dict(r)
                res = dict(r, read_at=time.strftime("%Y-%m-%d %H:%M"), by="observer")
                res_ts = time.time()
            else:
                ocr_fail += 1
                if ocr_fail in (1, 10, 100):
                    _log(f"resource bar not readable ({ocr_fail}): {err} {lines[:5]}")

        try:                                         # panel results from the main bot (marches, queue monitor)
            m = os.path.getmtime(IN_FILE) if os.path.isfile(IN_FILE) else 0
            if m and m != in_seen:
                in_seen = m
                panels = _load(IN_FILE, {}) or {}
        except Exception:
            pass

        state = {"v": VERSION, "pid": os.getpid(), "ts": time.time(), "updated": _now_iso(), "screen": screen,
                 "resources": res, "resources_ts": res_ts, "frozen_s": int(t0 - same_since) if sig else 0,
                 "ocr_fail": ocr_fail, "upload_ok_age": int(time.time() - up.last_ok) if up.last_ok else None,
                 "upload_fails": up.fails}
        try:
            _save(STATE_FILE, state)
        except Exception:
            pass

        strm = None                                           # v506: the live stream's state, so the dashboard
        try:                                                  # hears "ON" in seconds, not with the next status upload
            sp = os.path.join(BASE, "stream_status.json")
            if os.path.isfile(sp):
                with open(sp, encoding="utf-8") as f:
                    strm = json.load(f)
        except Exception:
            strm = None
        key = json.dumps([screen, res, panels.get("at"), (strm or {}).get("active"), (strm or {}).get("reason"), live.get("control_seen")], sort_keys=True, default=str)
        due = (key != last_doc_key and t0 - last_up >= UP_MIN) or t0 - last_up >= UP_BEAT
        if due:
            last_up, last_doc_key = t0, key
            doc = {"updated": _now_iso(), "version": "observer-%d" % VERSION, "state": "observer",
                   "server_id": server_config.server_id(), "observer": {
                       "v": VERSION, "screen": screen, "frozen_s": state["frozen_s"], "ocr_fail": ocr_fail,
                       "started": getattr(main, "_t0", None), "resources_age": int(time.time() - res_ts) if res_ts else None},
                   "resources": res, "city": panels.get("city") or {}}
            if live.get("private_hold") or os.path.isfile(os.path.join(BASE, "private_hold.json")):   # v508/v510 PRIV-01: signed out - no account data
                doc["resources"], doc["city"] = {}, {}
            if isinstance(strm, dict):
                doc["stream"] = strm
            if live.get("control_seen"):
                doc["control_seen"] = live["control_seen"]     # v515
            up.put(doc)

        time.sleep(max(0.5, TICK - (time.time() - t0)))

    try:
        if os.path.isfile(PID_FILE) and open(PID_FILE, encoding="utf-8").read().strip() == str(os.getpid()):
            os.remove(PID_FILE)
    except Exception:
        pass


main._t0 = _now_iso()

if __name__ == "__main__":
    try:
        main()
    except Exception as _e:
        _log(f"crashed: {_e!r}")
        raise
