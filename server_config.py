# -*- coding: utf-8 -*-
"""
Which server is this bot? (v193, multi-server)

The answer lives in a LOCAL file that is never uploaded to GitHub:
    C:\\RisBot\\local_config.json   {"SERVER_ID": "vps-02-pilot"}
or  C:\\RisBot\\.env               SERVER_ID=vps-02-pilot
Without either, the bot is the main server "vps-01-main" (as before).

kingbot-syn/servers/index.json says where each server's files are:
    control  -> settings from the dashboard
    status   -> bot status for the dashboard
    screen   -> screenshot
The main server is marked "legacy": it keeps control/control.json and outbox/ until it is moved.
"""
import os, json, time, base64, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
LOCAL_JSON = os.path.join(BASE, "local_config.json")
LOCAL_ENV = os.path.join(BASE, ".env")
CACHE = os.path.join(BASE, "servers_index_cache.json")
OWNER, REPO = "dwtgraphics-sys", "kingbot-syn"
DEFAULT_ID = "vps-01-main"
REFRESH = 120            # seconds between reads of servers/index.json (raw CDN, no API limit)

# used when GitHub cannot be reached and nothing is cached yet
BUILTIN = {
    "vps-01-main": {"id": "vps-01-main", "legacy": True, "control": "control/control.json",
                    "status": "outbox/status.json", "screen": "outbox/screen.jpg"},
}

_local = {"data": None, "mtime": None}
_index = {"data": None, "at": 0.0}


def _read_env(path):
    out = {}
    try:
        for line in open(path, encoding="utf-8-sig"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def local():
    """local_config.json merged over .env (both optional, both git-ignored). Re-read when changed."""
    stamp = tuple(os.path.getmtime(p) if os.path.isfile(p) else 0 for p in (LOCAL_JSON, LOCAL_ENV))
    if _local["data"] is not None and _local["mtime"] == stamp:
        return _local["data"]
    d = _read_env(LOCAL_ENV)
    try:
        j = json.load(open(LOCAL_JSON, encoding="utf-8-sig"))
        if isinstance(j, dict):
            d.update({k: v for k, v in j.items() if v not in (None, "")})
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"! local_config.json is not valid JSON: {e}")
    _local.update(data=d, mtime=stamp)
    return d


def get(key, default=None):
    return local().get(key, os.environ.get(key, default))


ID_FILE = os.path.join(BASE, "server_id.txt")       # v425: the last known name of this server


def _ok_id(sid):
    sid = str(sid or "").strip()
    return sid if sid and sid.replace("-", "").replace("_", "").isalnum() else ""


def server_id():
    """This server's name. v425: it is also kept in server_id.txt - if local_config.json is deleted or broken
    (30 Nov: the owner lost it by a wrong click), the bot keeps its own name instead of falling back to
    vps-01-main and writing over the main server's status and settings."""
    sid = _ok_id(get("SERVER_ID", ""))
    if sid:
        try:
            if not os.path.isfile(ID_FILE) or open(ID_FILE, encoding="utf-8").read().strip() != sid:
                with open(ID_FILE, "w", encoding="utf-8") as f:
                    f.write(sid)
        except Exception:
            pass
        return sid
    try:
        kept = _ok_id(open(ID_FILE, encoding="utf-8").read())
    except Exception:
        kept = ""
    if kept:
        if time.time() - _ERR.get("idfile", 0.0) > 1800:
            _ERR["idfile"] = time.time()
            _log(f"! local_config.json has no SERVER_ID (missing or broken) - staying '{kept}' (server_id.txt)")
        return kept
    return DEFAULT_ID


_ERR = {"logged": 0.0}


def _log(msg):
    try:
        import datetime
        with open(os.path.join(BASE, "log.txt"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass


def _token():
    try:
        return open(os.path.join(BASE, "github_token.txt"), encoding="utf-8-sig").read().strip()
    except Exception:
        return ""


def _fetch_index():
    """GitHub contents API with the server's token (fresh), else raw.githubusercontent.com (may be minutes old)."""
    errors = []
    tok = _token()
    if tok:
        try:
            url = f"https://api.github.com/repos/{OWNER}/{REPO}/contents/servers/index.json?t={int(time.time())}"
            req = urllib.request.Request(url, headers={"User-Agent": "Kingbot-VPS", "Authorization": f"Bearer {tok}",
                                                       "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=12) as r:
                meta = json.loads(r.read().decode("utf-8"))
            d = json.loads(base64.b64decode(meta["content"]).decode("utf-8-sig"))
            if isinstance(d, dict) and isinstance(d.get("servers"), list):
                return d
            errors.append("API: no server list")
        except Exception as e:
            errors.append(f"API: {e!r}")
    try:
        url = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/main/servers/index.json?t={int(time.time())}"
        req = urllib.request.Request(url, headers={"User-Agent": "Kingbot-VPS", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=12) as r:
            d = json.loads(r.read().decode("utf-8-sig"))
        if isinstance(d, dict) and isinstance(d.get("servers"), list):
            return d
        errors.append("raw: no server list")
    except Exception as e:
        errors.append(f"raw: {e!r}")
    raise RuntimeError("; ".join(errors))


def index():
    if _index["data"] is not None and time.time() - _index["at"] < REFRESH:
        return _index["data"]
    try:
        d = _fetch_index()
        try:
            json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:
            pass
    except Exception as e:
        if time.time() - _ERR["logged"] > 1800:
            _ERR["logged"] = time.time()
            _log(f"! servers/index.json could not be read ({e}) - using the last known paths")
        d = _index["data"]
        if d is None:
            try:
                d = json.load(open(CACHE, encoding="utf-8"))
            except Exception:
                d = {"servers": list(BUILTIN.values())}
    _index.update(data=d, at=time.time())
    return d


def me():
    """This server's entry: id, legacy, control/status/screen paths in kingbot-syn."""
    sid = server_id()
    s = next((x for x in index().get("servers", []) if x.get("id") == sid), None)
    if s is None:
        s = BUILTIN.get(sid) or {"id": sid, "legacy": False, "control": f"servers/{sid}/control.json",
                                 "status": f"servers/{sid}/outbox/status.json",
                                 "screen": f"servers/{sid}/outbox/screen.jpg"}
    return dict(s)


def own_path(p, sid=None):
    """v396 isolation: True when a path in kingbot-syn belongs to THIS server - servers/<id>/..., history/<id>/...
    or, for the main server only, its old places (control/, outbox/). servers/index.json comes from the
    repository; a wrong line there (or a wrong path built anywhere in the bot) must never make one server read
    another server's settings or write over its status, pictures and memory."""
    sid = sid or server_id()
    p = str(p or "")
    if not p or p.startswith("/") or "\\" in p or ":" in p or any(seg in ("", ".", "..") for seg in p.split("/")):
        return False
    if p.startswith(f"servers/{sid}/") or p.startswith(f"history/{sid}/"):
        return True
    return sid == DEFAULT_ID and p.split("/", 1)[0] in ("control", "outbox")


def path(kind):
    """kind = control | status | screen"""
    sid = server_id()
    p = me().get(kind) or BUILTIN[DEFAULT_ID][kind]
    if own_path(p, sid):
        return p
    canon = {"control": f"servers/{sid}/control.json", "status": f"servers/{sid}/outbox/status.json",
             "screen": f"servers/{sid}/outbox/screen.jpg"}.get(kind) or BUILTIN[DEFAULT_ID][kind]
    if time.time() - _ERR.get("iso", 0.0) > 1800:
        _ERR["iso"] = time.time()
        _log(f"! SAFETY: servers/index.json gives this server ({sid}) the {kind} path '{str(p)[:80]}' - that is "
             f"outside its own folder; using {canon}")
    return canon


_SUB = {"at": 0.0, "data": None}
SUB_CACHE = os.path.join(BASE, "subscription_cache.json")


def subscription():
    """v709 (owner, 8 Dec): this server's subscription from kingbot-syn servers/<id>/server.json "client"
    (start + days) -> {"start": epoch, "end": epoch, "days": n, "frozen": bool} or None (no subscription set).
    Read with the server's token, kept 6 h (and on disk when GitHub cannot be reached)."""
    if _SUB["data"] is not None and time.time() - _SUB["at"] < 6 * 3600:
        return _SUB["data"] or None
    sid, got = server_id(), None
    try:
        tok = _token()
        if not tok:
            raise RuntimeError("no token")
        url = f"https://api.github.com/repos/{OWNER}/{REPO}/contents/servers/{sid}/server.json?t={int(time.time())}"
        req = urllib.request.Request(url, headers={"User-Agent": "Kingbot-VPS", "Authorization": f"Bearer {tok}",
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=12) as r:
            meta = json.loads(r.read().decode("utf-8"))
        c = (json.loads(base64.b64decode(meta["content"]).decode("utf-8-sig")) or {}).get("client") or {}
        import datetime
        st = datetime.datetime.strptime(str(c.get("start", ""))[:10], "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp()
        days = int(c.get("days") or 0)
        got = {"start": st, "end": st + days * 86400, "days": days, "frozen": bool(c.get("frozen"))} if days > 0 else {}
        try:
            json.dump(got, open(SUB_CACHE, "w", encoding="utf-8"))
        except Exception:
            pass
    except Exception:
        try:
            got = json.load(open(SUB_CACHE, encoding="utf-8"))
        except Exception:
            got = {}
    _SUB.update(at=time.time(), data=got)
    return got or None
