# -*- coding: utf-8 -*-
"""
v390 boot guard - standard library only, so it still runs when everything else is broken.

An update is installed only when every file compiles and the GitHub checks passed. A file can still fail the
first time it is LOADED on the server (a Windows function that is not there, a damaged download, a file half
written when the power went). Before v390 the bot then died at start - every 2 minutes, for ever - because it
never reached the update check that would have brought the fix.

bot.py loads its modules inside a try block and calls failed() when that breaks:
  1. the error goes to log.txt and launcher.log and is kept in boot_guard.json (status.json -> boot),
  2. a newer version on GitHub is installed at once when there is one (the quickest cure),
  3. otherwise, from the 2nd failed start of the same version, the previous version is put back from its
     backup folder; the broken version is skipped and any newer one is installed normally.
Nothing here touches the game, the settings or the recordings.
"""
import os, sys, json, time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "boot_guard.json")
ROLLBACK_AFTER = 2          # failed starts of one version before the previous version is put back
EXIT_CODE = 1               # not the restart code: the watchdog task starts the bot again within 2 minutes


def _version():
    try:
        with open(os.path.join(BASE, "version.json"), encoding="utf-8") as f:
            return int(json.load(f).get("version", 0))
    except Exception:
        return 0


def _say(msg):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    for name in ("log.txt", "launcher.log"):
        try:
            with open(os.path.join(BASE, name), "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
    try:
        print(line)
    except Exception:
        pass


def _load():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    try:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def info():
    """For status.json -> boot: the last failed start / automatic step back, or None when there was none."""
    d = _load()
    return d or None


def ok():
    """The modules loaded: forget the failed starts of this version (the last failure stays as a note)."""
    d = _load()
    if d.get("fails"):
        d["fails"] = 0
        _save(d)


def failed(err, stage="loading the bot"):
    """Called by bot.py when its modules cannot be loaded. Never returns."""
    import traceback
    ver = _version()
    d = _load()
    if d.get("version") != ver:
        d = {"version": ver, "fails": 0, "rolled_back": d.get("rolled_back")}
    d["fails"] = int(d.get("fails", 0)) + 1
    d["error"] = repr(err)[:300]
    d["stage"] = stage
    d["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        d["where"] = traceback.format_exc()[-700:]
    except Exception:
        pass
    _save(d)
    _say(f"! Kingbot v{ver} cannot start ({stage}, failed start {d['fails']}): {err!r}")
    for line in str(d.get("where", "")).strip().splitlines()[-6:]:
        _say("    " + line[:200])
    # 1. a newer version on GitHub cures it faster than anything else
    upd = None
    try:
        import updater as upd
        try:
            upd.NO_WAIT[0] = True                            # v408: a server that cannot start does not wait its turn
        except Exception:
            pass
        if upd.check_and_update(_say):
            _say("  boot guard: a newer version was installed - starting again")
            os._exit(EXIT_CODE)
    except Exception as e:
        _say(f"  boot guard: update check failed ({e!r})")
    # 2. the same version failed again: put the previous one back
    if d["fails"] >= ROLLBACK_AFTER:
        back = None
        try:
            if upd is not None:
                back = upd.rollback(log=_say, auto=True)
        except TypeError:                                    # an older updater.py without 'auto'
            try:
                back = upd.rollback(log=_say)
            except Exception as e:
                _say(f"  boot guard: step back failed ({e!r})")
        except Exception as e:
            _say(f"  boot guard: step back failed ({e!r})")
        if back:
            d["rolled_back"] = {"from": ver, "to": back, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "error": d.get("error")}
            d["fails"] = 0
            _save(d)
            knows = False                                    # the updater that is back now: does it skip only the
            try:                                             # broken version (v390+), or hold every update?
                with open(os.path.join(BASE, "updater.py"), encoding="utf-8-sig") as f:
                    knows = 'pin.get("auto")' in f.read()
            except Exception:
                pass
            _say(f"  boot guard: v{ver} failed {ROLLBACK_AFTER} starts in a row - v{back} is back and v{ver} is "
                 "skipped; " + ("a newer version is installed as usual" if knows else
                                "updates are held until they are released from the dashboard"))
        else:
            _say("  boot guard: no older version on this server to go back to - waiting for a new version")
    os._exit(EXIT_CODE)
