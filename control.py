# -*- coding: utf-8 -*-
"""
Link between the bot and the Kingbot dashboard via GitHub REST API (dwtgraphics-sys/kingbot-syn).
  control/control.json  -> settings sent from the dashboard
  outbox/status.json    -> bot status for the dashboard
  outbox/screen.jpg     -> screenshot when requested
"""
import os, json, base64, datetime, urllib.request, urllib.error

from updater import local_version
from common import LOG_FILE, ROUTINES_FILE, load_json, log

import server_config
import kb_crypto

# v196: encryption. On when C:\RisBot\local_config.json has "KB_PASSPHRASE" (never uploaded to GitHub).
PUBLIC_STATUS = ("updated", "version", "state", "task", "server_id", "sys", "shot_request_done")
_ENC_WARN = {"at": 0.0}

def enc_key():
    p = server_config.get("KB_PASSPHRASE")
    return kb_crypto.derive(p) if p else None

def _seal_bytes(b):
    k = enc_key()
    return kb_crypto.seal_bytes(k, b) if k else b

def _seal_json(obj, public=()):
    k = enc_key()
    return kb_crypto.seal_json(k, obj, public) if k else obj

def _open_json(obj):
    """Decrypt a sealed envelope; None when it cannot be read here (no / wrong passphrase)."""
    if not kb_crypto.is_sealed(obj):
        return obj
    import time as _t
    k = enc_key()
    try:
        if not k:
            raise ValueError("it is encrypted but this server has no KB_PASSPHRASE in local_config.json")
        return kb_crypto.open_json(k, obj)
    except Exception as e:
        if _t.time() - _ENC_WARN["at"] > 900:
            _ENC_WARN["at"] = _t.time()
            log(f"! dashboard settings cannot be decrypted: {e}")
        return None
GITHUB_OWNER = "dwtgraphics-sys"
GITHUB_REPO = "kingbot-syn"
TOKEN_FILE = r"C:\RisBot\github_token.txt"

ALLOWED_KEYS = {"use_presets", 
    "running", "telegram", "loop_minutes", "tasks", "run_now", "shot_request", "sent_at",
    "schedule", "probe_request", "daily_pause", "action_request", "freeze_until",
    "presets", "char_rotation", "keep_screen", "stream", "observer", "doctor",
    # v227: dashboard sections that were read by the bot but dropped here before
    "march_control", "commander_presets", "smart_schedule", "events_hunter", "merchant_tavern",
    "relogin_cooldown_min", "conduct_min", "schedule_profiles",
    "automation_rules", "sched_ranges",         # TASK-15, GUIDE-18
    "telegram_reset",                           # GUIDE-20
    "alerts",                                   # TASK-18
    "sign_out_schedule",                        # v258
    "plan",                                     # PLAN-01: solo | leader | solo_leader_bundle | group
    "vary_order",
    "city_hall_level",                          # v337: buildings available at this City Hall level                               # v331: a different task order each day of the week
    "brain_notes"                               # BRAIN-01: admin decisions per incident {key: {status, note, at}}
}

RESOURCES = {}
CITY = {}

def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")

def _get_token():
    if os.path.isfile(TOKEN_FILE):
        try:
            return open(TOKEN_FILE, "r", encoding="utf-8").read().strip()
        except Exception:
            pass
    return os.environ.get("KINGBOT_GH_TOKEN", "").strip()

_BAD_TOKEN = {"at": 0.0, "logged": 0.0}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LIVE_FILE = os.path.join(BASE_DIR, "live_state.json")         # read by stream_bot.py
STREAM_FILE = os.path.join(BASE_DIR, "stream_status.json")    # written by stream_bot.py

def _raw_get(path):
    """Public read with no token, through raw.githubusercontent.com (no 60-an-hour API limit;
    the CDN may serve a copy up to a few minutes old). Same shape as the contents API."""
    import hashlib, time as _t
    url = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/{path}?t={int(_t.time())}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Kingbot-VPS", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read()
        return {"content": base64.b64encode(raw).decode("ascii"), "sha": hashlib.sha1(raw).hexdigest()}
    except urllib.error.HTTPError as e:
        if e.code != 404:
            log(f"! GitHub read {path} HTTP {e.code}")
    except Exception as e:
        log(f"! GitHub read {path} error: {e}")
    return None

_CPU_PREV = [None]

def _sys_stats():
    """v194: CPU % (since the previous status) and RAM % of this server, for the dashboard's server list."""
    import ctypes
    out = {}
    try:
        class MEM(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("t", "a", "tp", "ap", "tv", "av", "ae")]
        m = MEM(); m.dwLength = ctypes.sizeof(MEM)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            out["ram"] = int(m.dwMemoryLoad)
        FT = ctypes.c_ulonglong
        idle, kern, user = FT(), FT(), FT()
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            cur = (idle.value, kern.value + user.value)
            prev = _CPU_PREV[0]
            _CPU_PREV[0] = cur
            if prev and cur[1] > prev[1]:
                out["cpu"] = max(0, min(100, round(100 * (1 - (cur[0] - prev[0]) / (cur[1] - prev[1])))))
    except Exception:
        pass
    try:                                        # ADM-01: disk use of the bot's drive
        import shutil
        du = shutil.disk_usage(os.path.dirname(os.path.abspath(__file__)))
        out["disk"] = round(100 * du.used / du.total)
        out["disk_free_gb"] = round(du.free / 2 ** 30, 1)
    except Exception:
        pass
    return out

def _write_live(data=None, info=None):
    """What the dashboard wants + what the bot does now, for stream_bot.py (local file, no API calls)."""
    try:
        cur = load_json(LIVE_FILE, {}) if os.path.isfile(LIVE_FILE) else {}
        if data is not None:
            cur.update(running=bool(data.get("running", True)), freeze_until=data.get("freeze_until"),
                       stream=data.get("stream") if isinstance(data.get("stream"), dict) else {},
                       observer=data.get("observer") if isinstance(data.get("observer"), dict) else {},
                       doctor=data.get("doctor") if isinstance(data.get("doctor"), dict) else {})
        if info:
            cur.update({k: info.get(k) for k in ("state", "task") if k in info})
        cur["private_hold"] = bool(os.path.isfile(HOLD_FILE))   # v508: the observer and the stream keep quiet too
        if info and info.get("control_seen"):                  # v523: info is None on the settings path - the error
                                                                # was swallowed and the watch request never reached the stream
            cur["control_seen"] = info["control_seen"]          # v515: the observer file carries it within seconds
        import time as _t
        cur["ts"] = _t.time()
        tmp = LIVE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False)
        os.replace(tmp, LIVE_FILE)
    except Exception:
        pass

def _gh_request(path, method="GET", payload=None):
    """GitHub contents API. The repo is public, so reads also work with no token
    (or with a revoked one); writes need a valid token in github_token.txt."""
    import time as _t
    token = _get_token()
    if _t.time() - _BAD_TOKEN["at"] < 600:
        token = ""          # token was refused lately: read anonymously
    if not token and method != "GET":
        return None
    if not token:
        return _raw_get(path)
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{path}"
    if method == "GET":
        url += f"?t={int(datetime.datetime.now().timestamp())}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Kingbot-VPS"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401 and token:
            _BAD_TOKEN["at"] = _t.time()
            if _t.time() - _BAD_TOKEN["logged"] > 600:
                _BAD_TOKEN["logged"] = _t.time()
                log("! GitHub token in github_token.txt was refused (401: expired or revoked). "
                    "Control is still read without it, but status cannot be sent - put a new token in github_token.txt.")
            if method == "GET":
                return _gh_request(path, method, payload)
            return None
        if e.code != 404 and not (e.code == 401 and method != "GET") and not (e.code == 409 and method == "PUT"):
            # v683: a PUT 409 (another write moved the branch) is read again and retried by _gh_put_bytes - not logged here
            log(f"! GitHub API {method} {path} HTTP {e.code}")
        return None
    except Exception as e:
        log(f"! GitHub API {method} {path} error: {e}")
        return None

_ISO_WARN = {"at": 0.0}

_OBS_PUSH = {"key": None}
OBS_STATE_FILE = os.path.join(BASE_DIR, "observer_state.json")
OBS_IN_FILE = os.path.join(BASE_DIR, "observer_in.json")


# ---------- v508 PRIV-01: nothing of an account leaves the server while the game is signed out ----------
# The owner hands a server from one customer to the next. While the game waits for a login (or the account is
# signed out) the status upload carries no account data at all; after the login the data stays held back until the
# bot has read the governor profile. A known governor (same account) -> everything is shown again. An unknown one
# (new customer) -> the old account's files are MOVED to old_account/<time>/ (nothing is deleted) and the bot
# starts clean.
HOLD_FILE = os.path.join(BASE_DIR, "private_hold.json")
HOLD_KEEP = ("game_login", "action_done", "action_progress", "captcha")      # what the dashboard still needs
HOLD_MAX_S = 90 * 60                                                          # never hold a readable account back for longer
ACCOUNT_FILES = ("profiles_by_char.json", "commanders_by_char.json", "stats_days.json", "persist_city.json", "daycheck.json",
                 "buildings.json", "city_buildings.json", "building_pos.json", "research.json", "research_survey.json",
                 "gems_day.json", "gem_sched_state.json", "conduct_trend.json", "conduct_stop.json", "rotation_state.json",
                 "char_alias.json", "task_state.json", "ch_road_learned.json", "mat_scan_cd.json", "observer_in.json",
                 "built_new.json", "barb_day.json", "locks_seen.json", "commanders_seen.json", "marches_by_char.json")


def _brain_dir():
    import server_config
    return os.path.join(BASE_DIR, "state", "brain", server_config.server_id() or "server")


def account_brain_archive(dest, log=None):
    """v517: the brain folder (buildings, research, character aliases) belongs to the account too. On 3 Dec it stayed
    behind: the new account's only character was filed under the old account's character name (an alias made by
    the last rotation switch) and its city list was mixed with the old city's buildings. Moved, never deleted."""
    import shutil
    d, n = _brain_dir(), 0
    if not os.path.isdir(d):
        return 0
    os.makedirs(os.path.join(dest, "brain"), exist_ok=True)
    for fn in os.listdir(d):
        if fn.endswith(".json"):
            try:
                shutil.move(os.path.join(d, fn), os.path.join(dest, "brain", fn)); n += 1
            except Exception as e:
                if log:
                    log(f"  ! privacy: brain file {fn} not moved: {e!r}")
    return n


def account_brain_migrate(log=None):
    """Once per server: an account change made before v517 left the old brain files in place - put them away now."""
    import time as _t, shutil
    mark = os.path.join(BASE_DIR, "account_brain_v517.json")
    old = os.path.join(BASE_DIR, "old_account")
    if os.path.exists(mark):
        return 0
    n = 0
    if os.path.isdir(old) and os.listdir(old) and not private_hold():
        dest = os.path.join(old, sorted(os.listdir(old))[-1])
        n = account_brain_archive(dest, log)
        for fn in ("built_new.json", "building_pos.json", "task_state.json"):       # filed under the old character's name
            p = os.path.join(BASE_DIR, fn)
            if os.path.isfile(p):
                try:
                    shutil.move(p, os.path.join(dest, "after_" + fn)); n += 1
                except Exception:
                    pass
        for k in ("buildings", "characters", "rotation", "city_hall_level"):
            CITY.pop(k, None)
        if log:
            log(f"  privacy: {n} file(s) kept under the previous account's character were moved to {os.path.basename(dest)} - this account starts its own")
    with open(mark, "w", encoding="utf-8") as f:
        json.dump({"at": _t.time(), "moved": n}, f)
    return n


def _norm_name(n):
    return "".join(ch for ch in str(n or "").lower() if ch.isalnum())


def private_hold():
    """The hold record, or None."""
    try:
        return load_json(HOLD_FILE, None) if os.path.isfile(HOLD_FILE) else None
    except Exception:
        return None


def private_hold_begin(why=""):
    """Called when the bot finds the game signed out / waiting for a login. Remembers who the account was."""
    try:
        if os.path.isfile(HOLD_FILE):
            return
        import time as _t
        gids, names = set(), set()
        prof = CITY.get("profile") or {}
        if prof.get("gid"):
            gids.add(str(prof["gid"]))
        names.add(_norm_name(prof.get("name")))
        pb = load_json(os.path.join(BASE_DIR, "profiles_by_char.json"), {}) if os.path.isfile(os.path.join(BASE_DIR, "profiles_by_char.json")) else {}
        if isinstance(pb, dict):
            for k, v in pb.items():
                names.add(_norm_name(k))
                if isinstance(v, dict):
                    names.add(_norm_name(v.get("name")))
                    if v.get("gid"):
                        gids.add(str(v["gid"]))
        for c in (CITY.get("characters") or []):
            if isinstance(c, dict):
                names.add(_norm_name(c.get("name")))
        names.discard("")
        tmp = HOLD_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"since": _t.time(), "why": why, "gids": sorted(gids), "names": sorted(names), "login_at": 0}, f, ensure_ascii=False)
        os.replace(tmp, HOLD_FILE)
    except Exception:
        pass


def private_hold_login():
    """The login window is gone: the hold now waits for the first profile read."""
    try:
        h = private_hold()
        if h and not h.get("login_at"):
            import time as _t
            h["login_at"] = _t.time()
            with open(HOLD_FILE, "w", encoding="utf-8") as f:
                json.dump(h, f, ensure_ascii=False)
    except Exception:
        pass


def _hold_end():
    try:
        os.remove(HOLD_FILE)
    except Exception:
        pass


def private_release(prof, log=None):
    """Called after every profile read. Ends the hold: same account -> show again; new account -> archive the old one."""
    h = private_hold()
    if not h or not isinstance(prof, dict):
        return None
    gid, name = str(prof.get("gid") or ""), _norm_name(prof.get("name"))
    known_g, known_n = set(h.get("gids") or []), set(h.get("names") or [])
    if not gid and not name:
        return None                                           # nothing readable yet - keep holding
    near = False                                              # the name is read by OCR: a close match is the same name
    if name and known_n:
        import difflib
        near = any(difflib.SequenceMatcher(None, name, k).ratio() >= 0.6 or (len(k) >= 4 and (k in name or name in k)) for k in known_n)
    if (not known_g and not known_n) or (gid and gid in known_g) or (name and name in known_n) or near:
        _hold_end()
        if log:
            log("  privacy: the same account is back - its data is shown again")
        return "same"
    if not gid or not name:
        return None                                           # a new account is only accepted with both read
    import time as _t, shutil
    dest = os.path.join(BASE_DIR, "old_account", _t.strftime("%Y%m%d-%H%M%S"))
    while os.path.exists(dest):
        dest += "x"
    moved = 0
    try:
        os.makedirs(dest, exist_ok=True)
        for fn in ACCOUNT_FILES:
            p = os.path.join(BASE_DIR, fn)
            if os.path.isfile(p):
                shutil.move(p, os.path.join(dest, fn))
                moved += 1
    except Exception as e:
        if log:
            log(f"  ! privacy: archive failed: {e!r}")
    try:
        moved += account_brain_archive(dest, log)             # v517
    except Exception:
        pass
    try:                                                      # v522: who this archive belongs to
        with open(os.path.join(dest, "account.json"), "w", encoding="utf-8") as f:
            json.dump({"gids": sorted(known_g), "names": sorted(known_n), "at": _t.time()}, f, ensure_ascii=False)
    except Exception:
        pass
    for k in list(CITY.keys()):
        if k not in HOLD_KEEP and k != "profile":
            CITY.pop(k, None)
    RESOURCES.clear()
    back = 0
    try:
        back = account_restore(gid, name, dest, log)          # v522: the account that comes back gets its own data again
    except Exception as e:
        if log:
            log(f"  ! privacy: restore failed: {e!r}")
    try:                                                      # v512: the old account's rotation list is not used on the new one
        with open(os.path.join(BASE_DIR, "rotation_off.json"), "w", encoding="utf-8") as f:
            json.dump({"at": _t.time()}, f)
    except Exception:
        pass
    _hold_end()
    if back and log:
        log(f"  privacy: this account was here before - its own saved data is back ({back} files)")
    if log:
        log(f"  privacy: a different account signed in - the previous account's data was moved to old_account ({moved} files) and the dashboard starts clean")
    return "new"


def account_restore(gid, name, skip_dest, log=None):
    """v522 (owner): signing in again with the SAME game account brings its characters and history back. Every
    archive in old_account carries account.json (the governor IDs and names it belongs to); the newest one that
    matches the profile just read is moved back. An archive without account.json (made before v522) is not
    guessed at. Returns the number of files restored."""
    import shutil, difflib
    root = os.path.join(BASE_DIR, "old_account")
    if not os.path.isdir(root):
        return 0
    for dn in sorted(os.listdir(root), reverse=True):
        src = os.path.join(root, dn)
        if os.path.abspath(src) == os.path.abspath(skip_dest) or dn.endswith("-back"):
            continue
        meta = load_json(os.path.join(src, "account.json"), None) if os.path.isfile(os.path.join(src, "account.json")) else None
        if not isinstance(meta, dict):
            continue
        names = [str(x) for x in meta.get("names") or []]
        same = (gid and gid in [str(x) for x in meta.get("gids") or []]) or \
               (name and any(n == name or difflib.SequenceMatcher(None, name, n).ratio() >= 0.85 for n in names))
        if not same:
            continue
        n = 0
        for fn in ACCOUNT_FILES:
            p = os.path.join(src, fn)
            if os.path.isfile(p):
                shutil.move(p, os.path.join(BASE_DIR, fn)); n += 1
        bsrc = os.path.join(src, "brain")
        if os.path.isdir(bsrc):
            os.makedirs(_brain_dir(), exist_ok=True)
            for fn in os.listdir(bsrc):
                shutil.move(os.path.join(bsrc, fn), os.path.join(_brain_dir(), fn)); n += 1
        try:
            os.rename(src, src + "-back")
        except Exception:
            pass
        try:
            import smart
            smart._persist_load()
        except Exception:
            pass
        return n
    return 0


def _held():
    h = private_hold()
    if not h:
        return False
    import time as _t
    if h.get("login_at") and _t.time() - float(h["login_at"]) > HOLD_MAX_S:
        _hold_end()                                           # the profile could not be read for 90 min: keep the data, show it
        return False
    return True


def observer_push():
    """v483: hand the panel results the main bot already read (marches, queue monitor) to the observer process.
    A small local file; the observer uploads it on its own, so the dashboard gets it without waiting for this
    loop's next status upload. Only written when something new was read."""
    try:
        keys = ("marches", "deployed_marches", "marches_at", "marches_read_utc", "marches_max",
                "deployed_marches_summary", "qm", "queues", "queues_at")
        c = {k: CITY[k] for k in keys if k in CITY}
        if not c:
            return
        qa = (c.get("qm") or {}).get("at") if isinstance(c.get("qm"), dict) else None
        key = [c.get("marches_at"), c.get("marches_read_utc"), qa, c.get("queues_at")]
        if key == _OBS_PUSH["key"]:
            return
        _OBS_PUSH["key"] = key
        for k in ("marches", "deployed_marches"):             # a copy without the portraits (small file); CITY stays as it is
            if isinstance(c.get(k), list):
                c[k] = [{kk: vv for kk, vv in a.items() if kk != "avatar"} if isinstance(a, dict) else a for a in c[k]]
        tmp = OBS_IN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": key, "city": c}, f, ensure_ascii=False)
        os.replace(tmp, OBS_IN_FILE)
    except Exception:
        pass


def observer_info():
    """v483: what the observer process says about itself, for status.json -> observer."""
    try:
        d = load_json(OBS_STATE_FILE, None) if os.path.isfile(OBS_STATE_FILE) else None
        if not isinstance(d, dict):
            return None
        import time as _t
        return {"screen": d.get("screen"), "age_s": int(_t.time() - float(d.get("ts") or 0)),
                "frozen_s": d.get("frozen_s"), "ocr_fail": d.get("ocr_fail"), "v": d.get("v"),
                "resources_age_s": int(_t.time() - float(d.get("resources_ts") or 0)) if d.get("resources_ts") else None,
                "upload_ok_age_s": d.get("upload_ok_age"), "upload_fails": d.get("upload_fails")}
    except Exception:
        return None



def _gh_put_bytes(path, raw_bytes, message):
    if not server_config.own_path(path):                 # v396 isolation: only this server's own folder
        import time as _t
        if _t.time() - _ISO_WARN["at"] > 600:
            _ISO_WARN["at"] = _t.time()
            log(f"! SAFETY: refused to write '{str(path)[:80]}' - it is outside this server's folder "
                f"({server_config.server_id()})")
        return False
    content = base64.b64encode(raw_bytes).decode("ascii")
    for attempt in range(3):                            # v482: GitHub answers 409 when another write moved the
        existing = _gh_request(path, "GET")             # branch at the same moment - read the sha again and retry
        sha = existing.get("sha") if isinstance(existing, dict) else None
        body = {"message": message, "content": content}
        if sha:
            body["sha"] = sha
        if _gh_request(path, "PUT", body) is not None:
            return True
        import time as _t
        _t.sleep(2 + 3 * attempt)
    if _t.time() - _BAD_TOKEN["at"] > 600:                 # a refused token is already reported on its own
        log(f"! GitHub API PUT {path}: not written after 3 tries")
    return False

def _smart_names():
    try:
        import smart
        return list(smart.SMART)
    except Exception:
        return []

def _opt_ok(v, deep=True):
    # v525: a list of small option maps is accepted too (barbarian troop queues, extra marches - the extra marches
    # of v128 were dropped here silently and never reached the bot)
    if deep and isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        return len(v) <= 8 and all(len(x) <= 18 and all(isinstance(k, str) and len(k) <= 30 and _opt_ok(y, False)
                                                         for k, y in x.items()) for x in v)
    if isinstance(v, (bool, int, float)):
        return True
    if isinstance(v, str):
        return len(v) <= 60
    if isinstance(v, list):
        return len(v) <= 12 and all(isinstance(x, (bool, int, float)) or (isinstance(x, str) and len(x) <= 30) for x in v)
    if isinstance(v, dict):                     # v252: small option maps (e.g. upgrade_troops.counts) were dropped silently
        return len(v) <= 16 and all(isinstance(k, str) and len(k) <= 30 and (isinstance(x, (bool, int, float)) or
                                    (isinstance(x, str) and len(x) <= 30)) for k, x in v.items())
    return False

DROPPED = {}                                    # routine -> option keys the bot could not accept (shown in status)

def _clean_tasks(lst):
    tasks = []
    for t in lst or []:
        if isinstance(t, dict) and isinstance(t.get("routine"), str):
            try:
                times = max(1, min(int(t.get("times", 1) or 1), 10))
            except Exception:
                times = 1
            d = {"routine": t["routine"][:40], "times": times, "enabled": bool(t.get("enabled", True))}
            bad = []
            for k, v in list(t.items())[:60]:
                if k in d or not isinstance(k, str) or k.startswith("_"):
                    continue
                if len(k) <= 30 and _opt_ok(v):
                    d[k] = v
                else:
                    bad.append(str(k)[:30])
            if len(t) > 60:
                bad.append(f"+{len(t) - 60} more")
            if bad:
                DROPPED[d["routine"]] = bad[:10]
            else:
                DROPPED.pop(d["routine"], None)
            tasks.append(d)
    return tasks

def _hhmm(v):
    h, m = str(v).split(":")[:2]
    return f"{max(0, min(int(h), 23)):02d}:{max(0, min(int(m), 59)):02d}"

def _clean(d):
    out = {k: v for k, v in d.items() if k in ALLOWED_KEYS}
    bn = out.get("brain_notes") if isinstance(out.get("brain_notes"), dict) else {}
    out["brain_notes"] = {str(k)[:12]: {"status": str(v.get("status") or "")[:10], "note": str(v.get("note") or "")[:300],
                                         "at": str(v.get("at") or "")[:24]}
                          for k, v in list(bn.items())[:300] if isinstance(v, dict)}
    out["running"] = bool(out.get("running", True))
    try:
        out["loop_minutes"] = max(5, min(int(out.get("loop_minutes", 60)), 24 * 60))
    except Exception:
        out["loop_minutes"] = 60
    out["tasks"] = _clean_tasks(out.get("tasks"))
    pr = out.get("presets") if isinstance(out.get("presets"), dict) else {}
    out["presets"] = {}
    for name, p in list(pr.items())[:30]:
        if isinstance(p, dict) and isinstance(p.get("tasks"), list):
            q = {"tasks": _clean_tasks(p["tasks"])}
            try:
                q["loop_minutes"] = max(5, min(int(p.get("loop_minutes") or out["loop_minutes"]), 24 * 60))
            except Exception:
                q["loop_minutes"] = out["loop_minutes"]
            out["presets"][str(name)[:40]] = q
    rot = out.get("char_rotation") if isinstance(out.get("char_rotation"), dict) else {}
    slots = []
    for x in (rot.get("slots") or [])[:10]:
        if isinstance(x, dict) and str(x.get("name") or "").strip():
            try:
                mins = max(10, min(int(x.get("minutes") or 120), 24 * 60))
            except Exception:
                mins = 120
            slots.append({
                "name": str(x["name"])[:48],
                "kingdom": str(x.get("kingdom") or "")[:40],
                "preset": str(x.get("preset") or "")[:40],
                "minutes": mins
            })
    out["char_rotation"] = {
        "enabled": bool(rot.get("enabled")) and bool(slots),
        "slots": slots,
        "collect_on_switch": bool(rot.get("collect_on_switch", True))
    }
    sc = out.get("schedule") or {}
    try:
        out["schedule"] = {
            "enabled": bool(sc.get("enabled")),
            "from": _hhmm(sc.get("from", "00:00")),
            "to": _hhmm(sc.get("to", "23:59")),
            "days": [int(d) for d in sc.get("days", list(range(7))) if 0 <= int(d) <= 6]
        }
    except Exception:
        out["schedule"] = {"enabled": False}
    return out

def in_schedule(settings, now=None):
    sc = (settings or {}).get("schedule") or {}
    if not sc.get("enabled"):
        return True
    now = now or datetime.datetime.now()
    day = (now.weekday() + 1) % 7
    cur = now.strftime("%H:%M")
    a, b = sc.get("from", "00:00"), sc.get("to", "23:59")
    if a <= b:
        return day in sc.get("days", []) and a <= cur <= b
    if cur >= a:
        return day in sc.get("days", [])
    return ((day - 1) % 7) in sc.get("days", []) and cur <= b

def take_screenshot(dest):
    import shutil, tempfile
    img, errors = None, []
    try:
        from PIL import ImageGrab
        from common import CURRENT_GAME, find_window, client_rect
        g = CURRENT_GAME[0]
        hwnd = g.hwnd if g is not None else find_window()
        if hwnd:
            x, y, w, h = client_rect(hwnd)
            if w > 100 and h > 100:
                img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    except Exception as e:
        errors.append(f"game window: {e}")
    if img is None:
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab(all_screens=True)
        except Exception as e:
            errors.append(f"ImageGrab: {e}")
    if img is None:
        try:
            import pyautogui
            img = pyautogui.screenshot()
        except Exception as e:
            errors.append(f"pyautogui: {e}")
    if img is None:
        log("! Screenshot failed: " + " | ".join(errors))
        return None
    try:
        img.thumbnail((1400, 1400))
        tmp = os.path.join(tempfile.gettempdir(), "kingbot_screen.jpg")
        img.convert("RGB").save(tmp, "JPEG", quality=75)
        if dest != tmp:
            shutil.copyfile(tmp, dest)
        return dest
    except Exception as e:
        log(f"! Screenshot save failed: {e}")
        return None

class Control:
    def __init__(self):
        self.root = "github://dwtgraphics-sys/kingbot-syn"
        self.file = server_config.path("control")
        self.data = None
        self.shot_done = None
        self.pending_change = False
        self.seen = False
        self.last = {}
        self._last_sha = None
        self._last_poll_ts = 0.0

    def poll(self):
        import time
        self.root = "github://dwtgraphics-sys/kingbot-syn"
        if not self.root:
            return None, False
        now_ts = time.time()
        if self.seen and (now_ts - self._last_poll_ts) < 4.0:
            return self.data, False
        self._last_poll_ts = now_ts
        first = not self.seen
        self.seen = True
        res = _gh_request(server_config.path("control"), "GET")
        if self.data is not None:
            _write_live(self.data)
        if not isinstance(res, dict) or "content" not in res:
            return self.data, False
        try:
            import kb_guard
            kb_guard.synced()
        except Exception:
            pass
        if res.get("sha") == self._last_sha and self.data is not None:
            return self.data, False
        try:
            raw = base64.b64decode(res["content"]).decode("utf-8-sig")
            d = _open_json(json.loads(raw))
            if d is None:
                return self.data, False
            d = _clean(d)
        except Exception:
            return self.data, False
        self._last_sha = res.get("sha")
        self.data = d
        _write_live(d)
        sig = json.dumps(
            {k: v for k, v in d.items() if k not in ("shot_request", "action_request", "probe_request", "sent_at")},
            sort_keys=True, ensure_ascii=False, default=str
        )
        changed = (not first) and sig != getattr(self, "sig", None)
        self.sig = sig
        if changed:
            self.pending_change = True
        return d, changed

    def screenshot_if_asked(self):
        if not self.data or not self.root:
            return
        req = self.data.get("shot_request")
        if not req or req == self.shot_done:
            return
        self.shot_done = req
        import tempfile
        try:
            import kb_guard
        except Exception:
            kb_guard = None
        tmp_jpg = os.path.join(tempfile.gettempdir(), "kingbot_gh_screen.jpg")
        path = take_screenshot(tmp_jpg)
        if path and os.path.isfile(path):
            ok = _gh_put_bytes(server_config.path("screen"), _seal_bytes(open(path, "rb").read()), "bot: screenshot")
            log("Screenshot uploaded to GitHub." if ok else "! GitHub screenshot upload failed.")
        else:
            ok = False
            log("! Screenshot failed.")
        if kb_guard:
            kb_guard.command("shot", req, "screenshot", "done" if ok else "failed", "" if ok else "upload or capture failed")

    def upload_screen(self, message="bot: screenshot"):
        """TASK-09: upload the game picture now (the same file the dashboard shows as the latest screenshot)."""
        if not self.root:
            return False
        import tempfile
        path = take_screenshot(os.path.join(tempfile.gettempdir(), "kingbot_gh_screen.jpg"))
        if path and os.path.isfile(path):
            return _gh_put_bytes(server_config.path("screen"), _seal_bytes(open(path, "rb").read()), message)
        return False

    def send_settings(self, changes):
        if not self.root:
            return False
        d = dict(self.data or {"running": True, "loop_minutes": 60, "tasks": []})
        d.update(changes)
        d["sent_at"] = _now()
        ok = _gh_put_bytes(server_config.path("control"), json.dumps(_seal_json(d, ("sent_at",)), ensure_ascii=False, indent=2).encode("utf-8"), "bot: update settings")
        if ok:
            self.data = _clean(d)
        return ok

    def write_status(self, **info):
        held = _held()                                        # v508 PRIV-01
        try:                                                  # v515: which save of the dashboard the bot holds now -
            info.setdefault("control_seen", str((self.data or {}).get("sent_at") or ""))   # the dashboard ticks its button
        except Exception:
            pass
        if RESOURCES and not held:
            info.setdefault("resources", dict(RESOURCES))
        if CITY:
            info.setdefault("city", {k: v for k, v in CITY.items() if k in HOLD_KEEP} if held else dict(CITY))
        if held:
            info["private_hold"] = True
        info.setdefault("server_id", server_config.server_id())
        info.setdefault("sys", _sys_stats())
        self.last = dict(info, version=local_version(), updated=_now())
        _write_live(None, info)
        observer_push()
        try:
            oi = observer_info()
            if oi:
                info.setdefault("observer", oi)
            dj = load_json(os.path.join(BASE_DIR, "doctor_state.json"), None) if os.path.isfile(os.path.join(BASE_DIR, "doctor_state.json")) else None
            if isinstance(dj, dict):                       # v488: what the doctor sees and did
                import time as _t
                info.setdefault("doctor", {"v": dj.get("v"), "age_s": int(_t.time() - float(dj.get("ts") or 0)),
                                           "now": dj.get("now") or [], "flags": dj.get("flags") or {},
                                           "reports": (dj.get("reports") or [])[-5:]})
        except Exception:
            pass
        st = load_json(STREAM_FILE, None) if os.path.isfile(STREAM_FILE) else None
        if isinstance(st, dict):
            info.setdefault("stream", st)
        if not self.root:
            return
        from common import tail_lines              # v390: read from the end of the file, not all of it
        tail = tail_lines(LOG_FILE, 60)            # MON: 60 lines so an hour of monitoring misses nothing between uploads
        status = {
            "updated": _now(),
            "version": local_version(),
            "recorded": sorted(set(load_json(ROUTINES_FILE, {}).keys()) | set(_smart_names())),
            "settings_file": "control.json",
            "shot_request_done": self.shot_done,
            "log": tail,
        }
        status.update(info)
        try:                                    # v252: health + command acknowledgements for the dashboard
            import kb_guard
            d = self.data or {}
            status.update(kb_guard.snapshot(info.get("state"), d.get("freeze_until"), d.get("running", True)))
            if DROPPED:
                status["dropped_options"] = dict(DROPPED)
            import updater                              # ADM-02: version, backups, rollback hold, last updates
            status["update"] = updater.update_info()
            try:                                        # v390: a version that could not start / was stepped back
                import bootguard
                status["boot"] = bootguard.info()
            except Exception:
                pass
            try:                                        # URGENT-02: the Conduct safety stop, if any
                cs = os.path.join(BASE_DIR, "conduct_stop.json")
                status["conduct_stop"] = load_json(cs, None) if os.path.isfile(cs) else None
            except Exception:
                pass
            try:                                        # BRAIN-01: incident memory - admin decisions in, list out
                import brain
                brain.apply_admin(d.get("brain_notes"))
                status["brain"] = brain.summary()
                brain.upload()
            except Exception:
                pass
            try:                                        # PLAN-01: tier + activities it skipped
                import plans
                status["plan"] = dict(plans.info(d), skipped=dict(CITY.get("plan_skipped") or {}))
            except Exception:
                pass
            from common import _scale_table             # v254: pictures re-learned for the current window size
            status["vision"] = {k: len([n for n in v if not n.startswith("_")]) for k, v in _scale_table().items()}
            try:                                        # v390: speed of the bot's eyes + the learned sizes
                import common as _cm
                status["perf"] = _cm.perf_snapshot()
                status["vision_sizes"] = {k: {n: sc for n, sc in v.items() if not n.startswith("_")}
                                          for k, v in _scale_table().items()}
            except Exception:
                pass
        except Exception:
            pass
        try:                                            # v396: no secret in anything that leaves the server
            from common import redact
            status = json.loads(redact(json.dumps(status, ensure_ascii=False)))
        except Exception:
            pass
        _gh_put_bytes(server_config.path("status"), json.dumps(_seal_json(status, PUBLIC_STATUS), ensure_ascii=False, indent=2).encode("utf-8"), "bot: status")
