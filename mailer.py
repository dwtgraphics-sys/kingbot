# -*- coding: utf-8 -*-
"""v409: e-mail alerts - standard library only (smtplib).

When the same fault comes back (2nd time and later) the owner gets an e-mail at ALERT_EMAIL. Sent through the
Gmail account in local_config.json on the server:
    "MAIL_FROM": "kingbot.rok@gmail.com",
    "MAIL_APP_PASSWORD": "<16-letter Google app password>",      (Google account > Security > App passwords)
    "ALERT_EMAIL": "kingbot.rok@gmail.com"                        (optional, this is the default)
    "MAIL_ALERTS": "off"                                          (optional, switch off)
Without an app password nothing is sent and the status says so (status.json -> perf.mail).
Limits: one mail per fault per 6 hours, at most 12 mails a day per server. Secrets are cleaned from the text.
"""
import os, json, time, threading, smtplib, ssl
from email.message import EmailMessage

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "mail_state.json")
DEFAULT_TO = "kingbot.rok@gmail.com"
PER_KEY = 6 * 3600
PER_DAY = 12
INFO = {"configured": False, "sent": 0, "last": "", "error": ""}
_lock = threading.Lock()


def _cfg():
    try:
        import server_config
        g = server_config.get
        return {"from": (g("MAIL_FROM", "") or "").strip(), "pw": (g("MAIL_APP_PASSWORD", "") or "").replace(" ", ""),
                "to": (g("ALERT_EMAIL", DEFAULT_TO) or DEFAULT_TO).strip(),
                "off": str(g("MAIL_ALERTS", "on")).lower() in ("off", "0", "no", "false"),
                "sid": server_config.server_id()}
    except Exception:
        return {"from": "", "pw": "", "to": DEFAULT_TO, "off": True, "sid": "?"}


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
            json.dump(d, f)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def snapshot():
    c = _cfg()
    INFO["configured"] = bool(c["from"] and c["pw"]) and not c["off"]
    return dict(INFO, to=c["to"])


def _send(subject, body, c):
    try:
        from common import redact
        subject, body = redact(subject), redact(body)
    except Exception:
        pass
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = c["from"], c["to"], subject
    m.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
        s.login(c["from"], c["pw"])
        s.send_message(m)


def alert(key, subject, body):
    """Send in the background, within the limits. Never raises."""
    c = _cfg()
    if c["off"] or not (c["from"] and c["pw"]):
        INFO["configured"] = False
        return False
    with _lock:
        d = _load()
        now = time.time()
        day = time.strftime("%Y-%m-%d")
        if d.get("day") != day:
            d = {"day": day, "n": 0, "keys": d.get("keys", {})}
        if d["n"] >= PER_DAY or now - float(d["keys"].get(key, 0)) < PER_KEY:
            return False
        d["n"] += 1
        d["keys"][key] = now
        d["keys"] = {k: v for k, v in d["keys"].items() if now - v < 2 * 86400}
        _save(d)

    def run():
        try:
            _send(f"[Kingbot {c['sid']}] {subject}", body, c)
            INFO.update(sent=INFO["sent"] + 1, last=time.strftime("%Y-%m-%d %H:%M"), error="")
        except Exception as e:
            INFO["error"] = repr(e)[:160]
    threading.Thread(target=run, daemon=True).start()
    return True
