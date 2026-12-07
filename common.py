# -*- coding: utf-8 -*-
"""Shared helpers: find the game window, screenshots, clicks, image search."""
import ctypes, json, os, re, time, datetime, random
from ctypes import wintypes

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

def _disable_quick_edit():
    try:
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_ulong()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)   # no QUICK_EDIT, keep EXTENDED_FLAGS
    except Exception:
        pass


_disable_quick_edit()

import numpy as np
import cv2
import pyautogui
from PIL import ImageGrab

pyautogui.FAILSAFE = True      # move mouse to a screen corner = emergency stop
pyautogui.PAUSE = 0.05
CAPTCHA = [None]               # TASK-09: id of the open verification (captcha) window; clicks are blocked
CLICK_JITTER_PX = [0]          # TASK-19: always 0 - the owner wants exact clicks, never random offsets

BASE = os.path.dirname(os.path.abspath(__file__))
ROUTINES_FILE = os.path.join(BASE, "routines.json")
TASKS_FILE = os.path.join(BASE, "tasks.json")
TEMPL_DIR = os.path.join(BASE, "templates")
BUILTIN_DIR = os.path.join(BASE, "builtin_templates")   # shipped with updates (smart activities)
LOG_FILE = os.path.join(BASE, "log.txt")
os.makedirs(TEMPL_DIR, exist_ok=True)

GAME_TITLE = "Rise of Kingdoms"

VK = {
    "F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F12": 0x7B,
    "ESC": 0x1B,
}
# keys the recorder can capture after F9
KEY_NAMES = {0x20: "space", 0x1B: "esc", 0x0D: "enter", 0x09: "tab", 0x08: "backspace",
             0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down"}
for c in range(0x30, 0x3A):
    KEY_NAMES[c] = chr(c)
for c in range(0x41, 0x5B):
    KEY_NAMES[c] = chr(c).lower()


LOG_HOOKS = []   # functions called with each log message (e.g. Telegram notifications)
LAST_ACTIVITY = [time.time()]   # updated on every log line and wait; read by the watchdog


LOG_MAX_BYTES = 12 * 1024 * 1024    # v390: log.txt grew for ever; at 12 MB it becomes log.1.txt (one old file is kept)
_LOG_N = [0]


def _log_rotate():
    """Every 400 lines: when log.txt is over the limit, rename it to log.1.txt. Any failure (another process
    is writing a line right now) is ignored - the next check tries again."""
    _LOG_N[0] += 1
    if _LOG_N[0] % 400 != 1:
        return
    try:
        if os.path.getsize(LOG_FILE) > LOG_MAX_BYTES:
            os.replace(LOG_FILE, os.path.join(BASE, "log.1.txt"))
    except Exception:
        pass


def tail_lines(path, n=60, block=65536):
    """v390: the last n lines of a text file, read from its END. The status upload read the whole of log.txt
    (many MB after a few weeks) every time it wanted 60 lines."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            pos = f.tell()
            data = b""
            while pos > 0 and data.count(b"\n") <= n:
                step = min(block, pos)
                pos -= step
                f.seek(pos)
                data = f.read(step) + data
        lines = data.split(b"\n")
        if lines and not lines[-1]:
            lines.pop()                                      # the file ends with a line break
        return [l.decode("utf-8", errors="replace").rstrip("\r") for l in lines[-n:]]
    except Exception:
        return []


# ---------------- v396: secrets never reach the log ----------------
# log.txt is copied into status.json, the bot's memory (brain.json), Telegram messages and the dashboard's
# 'Copy for Claude' text. An error message can carry a secret - a failed Telegram call names its whole address,
# bot token included. Every line is cleaned once, here, before it goes anywhere: access tokens (GitHub,
# Telegram, 'Bearer ...'), this server's own secrets by their exact value (github_token.txt, KB_PASSPHRASE,
# Telegram token) and e-mail addresses (a***@site.com).
_TOKEN_RE = re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|(?<![0-9])\d{8,10}:[A-Za-z0-9_-]{30,}"
                       r"|(?i:bearer|token)[ =:]+[A-Za-z0-9._~+/-]{20,}=*")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
_SECRETS = {"at": 0.0, "values": []}


def _own_secrets():
    """This server's secret values (read again every 5 minutes): never printed, wherever they turn up."""
    if time.time() - _SECRETS["at"] > 300:
        _SECRETS["at"] = time.time()
        vals = set()
        for name in ("github_token.txt", "telegram.txt", "telegram_token.txt"):
            try:
                with open(os.path.join(BASE, name), encoding="utf-8-sig") as f:
                    for part in re.split(r"[\s,;]+", f.read()):
                        if len(part) >= 12:
                            vals.add(part)
            except Exception:
                pass
        try:
            import server_config
            for k, v in (server_config.local() or {}).items():
                if isinstance(v, str) and len(v) >= 8 and re.search(r"PASS|TOKEN|SECRET|KEY|PWD", str(k), re.I):
                    vals.add(v)
        except Exception:
            pass
        _SECRETS["values"] = sorted(vals, key=len, reverse=True)
    return _SECRETS["values"]


def redact(text):
    """The text with every secret replaced. Cheap: called for every log line and every upload."""
    try:
        s = text if isinstance(text, str) else str(text)
        for v in _own_secrets():
            if v in s:
                s = s.replace(v, "[hidden]")
        if "@" in s:
            s = _EMAIL_RE.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", s)
        return _TOKEN_RE.sub("[hidden]", s)
    except Exception:
        return text


def _log_line(msg):
    msg = redact(msg)
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    for hook in LOG_HOOKS:
        try:
            hook(msg)
        except Exception:
            pass
    try:
        _log_rotate()
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def log_raw(msg):
    """v170: write a line without touching the progress clock (used by the watchdog itself)."""
    _log_line(msg)


def log(msg):
    LAST_ACTIVITY[0] = time.time()
    _log_line(msg)


# ---------------- v390: speed ----------------
PERF = {"since": time.time(), "find": 0, "find_s": 0.0, "match": 0, "match_s": 0.0, "shot": 0, "shot_s": 0.0,
        "worst_ms": 0, "worst": ""}
VISION_BEAT = [0, 0.0]      # picture matches finished, time of the last one: the watchdog tells 'slow' from 'stuck'
_CPU_MARK = [time.time(), time.process_time()]
PRIORITY_INFO = {}


def perf_snapshot(reset=False):
    """v390: how fast the bot's eyes work on this server (shown in status.json -> perf): picture searches,
    their average time, the time of one match and of one screenshot, plus the process priority found at start."""
    p = PERF
    out = {"minutes": round((time.time() - p["since"]) / 60, 1), "searches": p["find"],
           "search_ms": round(1000 * p["find_s"] / p["find"]) if p["find"] else 0,
           "matches": p["match"], "match_ms": round(1000 * p["match_s"] / p["match"], 1) if p["match"] else 0,
           "shots": p["shot"], "shot_ms": round(1000 * p["shot_s"] / p["shot"]) if p["shot"] else 0,
           "worst_ms": p["worst_ms"], "worst": p["worst"]}
    if PRIORITY_INFO:
        out["priority"] = dict(PRIORITY_INFO)
    try:                                                     # v396: the bot's own share of the whole machine's CPU
        now, used = time.time(), time.process_time()         # (the dashboard's 'cpu' is everything, game included)
        if now - _CPU_MARK[0] >= 20:
            PERF["bot_cpu"] = round(100 * (used - _CPU_MARK[1]) / (now - _CPU_MARK[0]) / max(1, os.cpu_count() or 1), 1)
            _CPU_MARK[0], _CPU_MARK[1] = now, used
        if "bot_cpu" in PERF:
            out["bot_cpu"] = PERF["bot_cpu"]
        out["vision"] = vision_snapshot()
        try:
            import mailer
            out["mail"] = mailer.snapshot()
        except Exception:
            pass
        out["guard"] = guard_snapshot()
        out["resting"] = backoff_snapshot()
    except Exception:
        pass
    try:
        wide_flush()
    except Exception:
        pass
    if reset:
        p.update(since=time.time(), find=0, find_s=0.0, match=0, match_s=0.0, shot=0, shot_s=0.0, worst_ms=0, worst="")
    return out


def boost_priority(want="above_normal"):
    """v390: Windows starts everything launched by Task Scheduler (the 'Kingbot' task and its watchdog) as a
    background job: CPU priority 'below normal', disk priority 'low', memory priority 'low' - and the bot
    inherits all three. The game (normal priority, drawing with the CPU) then takes every core and the bot only
    gets a moment every few seconds: on vps-01-main ONE picture search took minutes, the first look at the
    screen never finished within 10 minutes and the bot was restarted 66 times as 'stuck' (#f8c06520e3).
    The bot's own work is short bursts, so it raises itself to 'above normal' with normal disk / memory
    priority. Only this process is touched - never the game. local_config.json {"PRIORITY": "normal" | "off"}
    changes it. Returns a short text for the log."""
    names = {0x40: "idle", 0x4000: "below normal", 0x20: "normal", 0x8000: "above normal", 0x80: "high",
             0x100: "realtime"}
    target = {"normal": 0x20, "above_normal": 0x8000, "high": 0x80}.get(str(want or "").lower())
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)       # private copy: argtypes set here stay here
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetPriorityClass.argtypes = [wintypes.HANDLE]
        k.GetPriorityClass.restype = wintypes.DWORD
        k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.SetPriorityClass.restype = wintypes.BOOL
        h = k.GetCurrentProcess()
        before = int(k.GetPriorityClass(h))
        PRIORITY_INFO["cpu_was"] = names.get(before, hex(before))
        if target and before != target and before != 0x100:
            k.SetPriorityClass(h, target)
        PRIORITY_INFO["cpu"] = names.get(int(k.GetPriorityClass(h)), "?")
    except Exception as e:
        PRIORITY_INFO["error"] = repr(e)[:80]
        return f"process priority not changed ({e!r})"
    if target:
        try:                                                     # disk (33 = ProcessIoPriority) and memory
            nt = ctypes.WinDLL("ntdll")                          # (39 = ProcessPagePriority) priority
            nt.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                                     ctypes.c_void_p]
            nt.NtSetInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG]
            for label, cls, normal in (("disk", 33, 2), ("memory", 39, 5)):
                v = wintypes.ULONG(0)
                if nt.NtQueryInformationProcess(h, cls, ctypes.byref(v), 4, None) == 0:
                    PRIORITY_INFO[label + "_was"] = int(v.value)
                    if v.value < normal:
                        nv = wintypes.ULONG(normal)
                        nt.NtSetInformationProcess(h, cls, ctypes.byref(nv), 4)
                        v2 = wintypes.ULONG(0)
                        if nt.NtQueryInformationProcess(h, cls, ctypes.byref(v2), 4, None) == 0:
                            PRIORITY_INFO[label] = int(v2.value)
                    else:
                        PRIORITY_INFO[label] = int(v.value)
        except Exception as e:
            PRIORITY_INFO["io_error"] = repr(e)[:80]
    i = PRIORITY_INFO
    return (f"process priority {i.get('cpu_was')} -> {i.get('cpu')}"
            + (f", disk priority {i.get('disk_was')} -> {i.get('disk')}" if "disk_was" in i else "")
            + (f", memory priority {i.get('memory_was')} -> {i.get('memory')}" if "memory_was" in i else "")
            + (" (normal: disk 2, memory 5)" if "disk_was" in i else ""))


class _MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("mi", _MI)]


def _mouse(flags, dx=0, dy=0):
    """Send one mouse event with SendInput (what real mice use)."""
    inp = _INPUT(0, _MI(dx, dy, 0, flags, 0, None))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


CLICK_MODE_FILE = os.path.join(BASE, "click_mode.txt")
_click_mode = None


def click_mode():
    """'absolute' (default), 'message' or 'cursor'; the bot switches and remembers when one has no effect."""
    global _click_mode
    if _click_mode is None:
        try:
            _click_mode = open(CLICK_MODE_FILE).read().strip() or ""
        except Exception:
            _click_mode = ""
        if not _click_mode or (_click_mode != "interception" and interception_lib() is not None
                               and not os.path.exists(CLICK_MODE_FILE + ".checked")):
            # first run with the driver installed: start with Interception
            _click_mode = "interception" if interception_lib() is not None else "absolute"
            try:
                open(CLICK_MODE_FILE + ".checked", "w").write("1")
            except Exception:
                pass
    return _click_mode


CLICK_MODES = ["interception", "absolute", "message", "cursor"]
_ic = [None, False]   # module, tried

# v154: consecutive clicks that missed. After 3 the click method is switched and remembered;
# after 15 the round is aborted instead of spinning on a pointer that cannot reach the game.
CLICK_FAILS = [0]
CLICK_STUCK_AFTER = 15


def _click_missed(mode):
    CLICK_FAILS[0] += 1
    n = CLICK_FAILS[0]
    if n == 3:
        # v183: 'message' proved to work when the pointer cannot reach the game (RDP), so it is
        # tried before the cursor mode.
        if mode == "absolute":
            log("! 3 clicks in a row missed the target - switching to 'message' clicks (remembered)")
            set_click_mode("message")
        elif mode == "message":
            log("! message clicks missed too - switching to 'cursor' clicks (remembered)")
            set_click_mode("cursor")
    if n >= CLICK_STUCK_AFTER:
        CLICK_FAILS[0] = 0
        raise RuntimeError(f"{CLICK_STUCK_AFTER} clicks in a row failed - the game is not taking the mouse")


def interception_lib():
    """The Interception driver library, ready to use, or None if the driver is not installed."""
    if not _ic[1]:
        _ic[1] = True
        try:
            import interception
            interception.auto_capture_devices(keyboard=True, mouse=True)
            _ic[0] = interception
            log("Interception driver ready (real mouse/keyboard input).")
        except Exception as e:
            log(f"Interception driver not available: {str(e)[:120]}")
    return _ic[0]


CURRENT_GAME = [None]
RELOAD_AT = [time.time()]     # v396: last time the game (re)started or the bot started - a title screen may be up


def _cancel_right_of(img, rx, ry):
    """v296: 'Exit the game?' = red CONFIRM with a cyan CANCEL to its right on the same row (a reward card has
    CONFIRM alone). Returns the CANCEL centre (rel) or None. Works without OCR (OCR read nothing on this server)."""
    try:
        import numpy as np
        H, W = img.shape[:2]
        y = int(ry * H); x0 = int(rx * W) + int(0.08 * W); x1 = min(W, int(rx * W) + int(0.35 * W))
        band = img[max(0, y - int(0.02 * H)):min(H, y + int(0.02 * H)), x0:x1].astype(int)
        if band.size == 0:
            return None
        b, gg, r = band[..., 0], band[..., 1], band[..., 2]
        cyan = (b > 170) & (gg > 150) & (r < 130)
        cols = np.where(cyan.mean(axis=0) > 0.5)[0]
        if len(cols) < int(0.04 * W):
            return None
        cx = x0 + (cols[0] + cols[-1]) / 2
        return cx / W, ry
    except Exception:
        return None


def tavern_result(img, rx, ry):
    """v331: the tavern chest result screen - a cyan CONFIRM at the bottom-left with orange OPEN ANOTHER /
    OPEN / OPEN ALL buttons on its right (no CANCEL). CONFIRM only closes it; the OPEN buttons are never pressed.
    The bot sat 17 min on this screen on 28 Nov because the off-centre CONFIRM was taken for 'Exit the game?'."""
    try:
        import numpy as np
        h, w = img.shape[:2]
        y0, y1 = int(max(0, ry - 0.03) * h), int(min(1, ry + 0.03) * h)
        x0 = int(min(0.99, rx + 0.10) * w)
        reg = img[y0:y1, x0:].astype(np.int16)
        if reg.size == 0:
            return False
        b, g, r = reg[..., 0], reg[..., 1], reg[..., 2]
        orange = (r > 200) & (g > 110) & (g < 200) & (b < 90)
        cols = orange.any(axis=0)
        # three wide orange buttons -> well over a third of the strip is orange somewhere in its height
        return ry > 0.8 and float(cols.mean()) > 0.35
    except Exception:
        return False


def commander_reveal(g, img, rx, ry):
    """v424: the commander page after a chest (new commander, or 'You already own this commander and will receive
    ... Sculpture x10 instead'): ONE cyan CONFIRM on the LEFT under the commander's 'History' text, no CANCEL.
    It was taken for 'Exit the game?' (CONFIRM is on the left there too) and the tavern stopped on it (30 Nov).
    Pressed only when the 'History' heading is seen where that page has it AND there is no CANCEL beside."""
    try:
        if not (rx < 0.3 and 0.6 < ry < 0.85):
            return False
        hit = [p for p in (g.find_image("cmd_reveal_history", 0.85, img=img) or []) if p[0] < 0.2 and 0.3 < p[1] < 0.5]
        return bool(hit) and _cancel_right_of(img, rx, ry) is None
    except Exception:
        return False


def confirm_alone(img, rx, ry):
    """v322: True only when a CONFIRM button stands alone in the middle (a reward / commander card).
    'Exit the game?' has CONFIRM on the LEFT and CANCEL on the right. On vps-04-c001 OCR read nothing and the
    cyan test missed the CANCEL, so recover_screen took that CONFIRM for a reward card and pressed it - the game
    closed (queue_manager 'Game window closed', 27 Nov). An off-centre CONFIRM is never pressed now."""
    if abs(rx - 0.5) > 0.05:
        return False
    return _cancel_right_of(img, rx, ry) is None


def cancel_exit_notice(g, img):
    """v287: the title screen answers ESC with NOTICE 'Exit the game?' (CONFIRM / CANCEL). Read the words and
    press CANCEL. Returns True when that notice was there. CONFIRM is never pressed."""
    try:
        import smart
        H, W = img.shape[:2]
        tl = [(b, b[4].lower().strip()) for b in smart._ocr_boxes_uncached(img, "exit_ocr.png", 1.4)]
    except Exception as e:
        log(f"    (exit-notice read failed: {e!r})")
        return False
    if not any("exit the game" in t or "exit game" in t for _, t in tl):
        return False
    c = next((b for b, t in tl if t == "cancel"), None)
    if c:
        x = (c[0] + c[2]) / 2
    else:
        c = next((b for b, t in tl if t.endswith("cancel")), None)       # "CONFIRM CANCEL" read as one line
        if c:
            x = c[2] - (c[2] - c[0]) * 0.18
    if not c:
        log("  ! 'Exit the game?' is open - CANCEL was not read; leaving it (never ESC / CONFIRM here)")
        return True
    log("  ! 'Exit the game?' was open - pressing CANCEL")
    g._click_absolute(x / W, ((c[1] + c[3]) / 2) / H)
    time.sleep(1.5)
    return True


CLICKS = [0]
LEAVE_GARRISON_OK = [False]      # v696: set by flag_credit while it calls its army home


def close_gem_dialogs(g=None):
    """SAFETY: if a window asking to spend gems is open, press NO. Returns True if such a window was seen."""
    g = g or CURRENT_GAME[0]
    if g is None:
        return False
    seen = False
    for _ in range(3):
        try:
            img = g.screenshot()
        except Exception:
            return seen
        notice = g.find_image("notice_title", 0.8, img=img)
        if not notice and not (g.find_image("btn_confirm_word", 0.85, img=img) and g.find_image("btn_no", 0.8, img=img)):
            return seen
        no = g.find_image("btn_no", 0.8, img=img)
        if not no and not g.find_image("btn_confirm_word", 0.85, img=img):
            if cancel_exit_notice(g, img):                   # v287: it was "Exit the game?" - CANCEL, never CONFIRM
                continue
            # v141: a NOTICE title with no NO / CONFIRM is the Notice Board (events news), not a gem window
            log("  ! the Notice Board was open - closing it")
            g._click_absolute(0.766, 0.268); time.sleep(2)
            return seen
        seen = True
        if not no:
            cw = g.find_image("btn_confirm_word", 0.85, img=img) or g.find_image("btn_confirm_cmd", 0.8, img=img)
            cn = _cancel_right_of(img, *cw[0]) if cw else None
            if cn:                                           # v296: NOTICE + CONFIRM + CANCEL = "Exit the game?"
                log("  ! 'Exit the game?' was open - pressing CANCEL (not ESC, not CONFIRM)")
                g._click_absolute(*cn); time.sleep(2)
                continue
            # v148: the NO template can miss on some dialogs (this happened 608 times), which used to
            # leave a 'spend gems' window open in front of every later click. Close it properly now.
            log("! SAFETY: a 'spend gems' window is open but the NO button was not found - closing it")
            closed_by = ""
            for tpl in ("btn_x", "btn_x2"):
                xb = g.find_image(tpl, 0.85, img=img)
                if xb:
                    g._click_absolute(*xb[0])
                    closed_by = tpl
                    break
            if not closed_by:
                if not keys_blocked(getattr(g, "hwnd", None), "key 'esc'"):
                    pyautogui.press("esc")       # ESC cancels a dialog; press_key() would recurse here
                closed_by = "ESC"
            time.sleep(1.5)
            try:
                img3 = g.screenshot()
                still = bool(g.find_image("notice_title", 0.8, img=img3) and g.find_image("btn_confirm_word", 0.85, img=img3))
            except Exception:
                still = False
            if still:
                log("  ! the 'spend gems' window is STILL open after " + closed_by + " - no click may follow")
            else:
                log("  the 'spend gems' window was closed with " + closed_by + " (nothing was spent)")
            continue
        try:                                                 # v477: "Quit current mission?" (leaving Sunset Canyon's
            import smart as _sm, re as _re                   # battle screen with BACK) is not a gem window. NO kept the
            hh, ww = img.shape[:2]                           # bot inside for ever (BACK -> NO -> BACK ...). Only this
            body = " ".join(_sm._ocr_lines(img[int(0.36 * hh):int(0.58 * hh), int(0.30 * ww):int(0.70 * ww)],   # sentence gets YES.
                                           "notice_body.png", scale=2.0)).lower()
            if LEAVE_GARRISON_OK[0] and _re.search(r"leave\s*the\s*garrison", body) and "gem" not in body:
                # v696: 'Your troop is the garrison captain ... leave the garrison? YES / NO' - no gems. Only when the
                # flag-credit recall asked for it (the army is called home on purpose) it gets YES; else NO as before.
                yes = (no[0][0] - 0.183, no[0][1])
                log("  notice 'leave the garrison?' - pressing YES (the army is called home on purpose)")
                g._click_absolute(*yes); time.sleep(2.0)
                LEAVE_GARRISON_OK[0] = "done"
                continue
            if _re.search(r"quit\s+current\s+mission", body):
                yes = (no[0][0] - 0.183, no[0][1])
                log("  notice 'Quit current mission?' - pressing YES (leaving the battle screen)")
                g._click_absolute(*yes); time.sleep(2.0)
                continue
        except Exception:
            pass
        g._click_absolute(*no[0])
        log("! SAFETY: a 'spend gems' window was open - pressed NO (nothing was spent)")
        time.sleep(1.5)
    return seen


def screen_is_clear(g=None):
    """True when the plain city or map view is showing (no panel or dialog on top).

    v173: an open panel can cover the icons checked below (the governor profile covers them all),
    and then ESC was refused as "nothing is open". A visible close button means something is open.
    """
    g = g or CURRENT_GAME[0]
    if g is None:
        return True
    img = g.screenshot()
    if g.find_image("btn_x", 0.85, img=img) or g.find_image("btn_x2", 0.85, img=img) or profile_panel_open(img) \
            or g.find_image("btn_x_green", 0.85, img=img):
        return False
    if any(g.find_image(n, t, img=img) for n, t in (("space_on_map", 0.75), ("space_on_city", 0.75),
                                                      ("city_build_icon", 0.8), ("map_search_icon", 0.8),
                                                      ("hud_space_city", 0.85), ("hud_space_map", 0.85))):
        return True
    # v704 (vps-04, 7 Dec 22:07-22:16): the screen detector (smart.SCREEN_TEMPLATES) takes the HUD Space button at
    # 0.80 and called the view "map", but this check wanted 0.85 - "map -> city (SPACE)" and then "a panel is open,
    # Space was not pressed" 4 times in 10 minutes, with nothing open to close. Same 0.80 here, but only on a screen
    # that is not dimmed (an open window dims the city behind it).
    return _hud_space_plain(g, img)


def _hud_space_plain(g, img):
    """v704: the HUD Space button at the screen detector's own threshold (0.80) on a screen that is not dimmed."""
    if not (g.find_image("hud_space_city", 0.80, img=img) or g.find_image("hud_space_map", 0.80, img=img)):
        return False
    try:
        h, w = img.shape[:2]
        return img[int(.82 * h):int(.97 * h), int(.03 * w):int(.15 * w)].mean() > 70
    except Exception:
        return False


def _x_mark(img):
    """v460: an X-shaped close mark near the top-right of an open window, on a dimmed screen -> (x, y) or None.
    Shape only (two crossing strokes), so the colour of the window does not matter."""
    try:
        import cv2, numpy as np
        h, w = img.shape[:2]
        if img[int(.82 * h):int(.97 * h), int(.03 * w):int(.15 * w)].mean() > 70:      # the city is not dimmed
            return None
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        rx0, ry0, rx1, ry1 = int(.55 * w), int(.08 * h), int(.90 * w), int(.36 * h)
        crop = gray[ry0:ry1, rx0:rx1]
        best = None
        for inv in (0, 1):
            th = cv2.adaptiveThreshold(crop, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                       cv2.THRESH_BINARY_INV if inv else cv2.THRESH_BINARY, 21, 12 if inv else -12)
            n, lab, st, _ce = cv2.connectedComponentsWithStats(th, connectivity=8)
            for i in range(1, n):
                x, y, bw, bh, a = [int(v) for v in st[i]]
                if not (0.011 * w <= bw <= 0.028 * w and 0.75 <= bh / bw <= 1.3) or not 0.18 <= a / float(bw * bh) <= 0.55:
                    continue
                ys, xs = np.where(lab[y:y + bh, x:x + bw] == i)
                u, v = xs / float(bw - 1), ys / float(bh - 1)
                sc = float((np.minimum(abs(u - v), abs(u + v - 1)) < 0.17).mean())
                parts = [((u < .35) & (v < .35)).any(), ((u > .65) & (v < .35)).any(), ((u < .35) & (v > .65)).any(),
                         ((u > .65) & (v > .65)).any(), ((abs(u - .5) < .15) & (abs(v - .5) < .15)).any()]
                if sc >= 0.80 and all(parts) and (best is None or sc > best[0]):
                    best = (sc, (rx0 + x + bw / 2.0) / w, (ry0 + y + bh / 2.0) / h)
        return (best[1], best[2]) if best else None
    except Exception:
        return None


def quit_mission_notice(g, img):
    """v478: the NOTICE "Quit current mission?" (BACK inside Sunset Canyon's battle screen). BACK does nothing while
    it is open and NO returns to the battle screen, so the bot went round for ever. YES leaves. Only this sentence."""
    try:
        if not g.find_image("notice_title", 0.8, img=img):
            return False
        no = g.find_image("btn_no", 0.8, img=img)
        if not no:
            return False
        import smart as _sm, re as _re
        hh, ww = img.shape[:2]
        body = " ".join(_sm._ocr_lines(img[int(0.36 * hh):int(0.58 * hh), int(0.30 * ww):int(0.70 * ww)],
                                       "notice_body.png", scale=2.0)).lower()
        if not _re.search(r"quit\s+current\s+m", body):
            return False
        log("  notice 'Quit current mission?' - pressing YES (leaving the battle screen)")
        g._click_absolute(no[0][0] - 0.183, no[0][1]); time.sleep(2.5)
        return True
    except Exception:
        return False


def shop_offer(img):
    """v457: the game's paid bundle popup - every one has the same frame: an orange PRICE button in the middle of
    its lower edge, the X at its top-right corner, the city dimmed behind. The price button is never pressed."""
    try:
        import cv2
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        o = cv2.inRange(hsv, (10, 150, 200), (28, 255, 255))[int(.70 * h):int(.755 * h), int(.455 * w):int(.545 * w)].mean() / 255.0
        dim = img[int(.82 * h):int(.97 * h), int(.03 * w):int(.15 * w)].mean()
        return o > 0.55 and dim < 70
    except Exception:
        return False


def welcome_back(g=None, img=None):
    """v453 (owner): a character left for a long time opens with a letter - "Dearest Governor ... return gifts" in a
    red envelope with a golden "Welcome Back" in the middle. There is no X: the gifts are taken by pressing the
    golden heap, again until the letter is gone. Returns True when the letter was there."""
    g = g or CURRENT_GAME[0]
    if g is None:
        return False

    def _there(im):
        try:
            import cv2
            h, w = im.shape[:2]
            hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
            red = cv2.inRange(hsv, (0, 140, 120), (9, 255, 255)) | cv2.inRange(hsv, (172, 140, 120), (180, 255, 255))
            paper = cv2.inRange(hsv, (10, 10, 190), (35, 90, 255))
            return (red[int(.70 * h):int(.86 * h), int(.30 * w):int(.72 * w)].mean() / 255.0 > 0.75
                    and paper[int(.20 * h):int(.52 * h), int(.34 * w):int(.66 * w)].mean() / 255.0 > 0.60)
        except Exception:
            return False

    img = g.screenshot() if img is None else img
    if not _there(img):
        return False
    log("  welcome back: the return letter of a long-idle character is open - taking the return gifts")
    for n in range(6):
        g.click_rel(0.508, 0.635); time.sleep(3.0)
        if not _there(g.screenshot()):
            log(f"  welcome back: the letter is gone after {n + 1} tap(s)")
            try:
                import cv2
                cv2.imwrite(os.path.join(BASE, "claude_out", "welcome_after.png"), g.screenshot())
            except Exception:
                pass
            return True
    log("  ! welcome back: the letter is still open")
    return True


def skip_counselor(g=None, img=None, max_taps=25):
    """v339 (owner): the tutorial 'Counselor' lady talks in a box at the bottom - press the arrow at the
    box's bottom-right (or the box itself) until she is gone. Returns True when she was there."""
    g = g or CURRENT_GAME[0]
    if g is None:
        return False
    hit = g.find_image("counselor_tag", 0.78, img=img)
    if not hit:
        return False
    log("  tutorial: the Counselor is talking - skipping her instructions")
    for n in range(max_taps):
        x, y = hit[0]
        ax, ay = min(0.80, x + 0.058), min(0.93, y + 0.20)  # the arrow at the box's bottom-right
        g.click_rel(ax, ay); time.sleep(1.3)
        hit = g.find_image("counselor_tag", 0.78)
        if not hit:
            log(f"  tutorial: Counselor gone after {n + 1} tap(s)")
            return True
    log("  ! tutorial: the Counselor is still talking - she may be waiting for a tap somewhere else")
    return True


PROFILE_TAPS = []


def _profile_tap_ok():
    """v357: vps-04-c001 28 Nov 17:56-18:00 tapped the profile X every 4-5 s for 4 minutes (also while read_profile
    had opened the profile on purpose). After 3 taps in 90 s that did not close it, wait 5 minutes."""
    now = time.time()
    PROFILE_TAPS[:] = [t for t in PROFILE_TAPS if now - t < 300]
    recent = [t for t in PROFILE_TAPS if now - t < 90]
    if len(recent) >= 3:
        if len(PROFILE_TAPS) == 3:
            log("  ! the profile X did not close it 3 times - not tapping it again for 5 minutes")
            PROFILE_TAPS.append(now)
        return False
    PROFILE_TAPS.append(now)
    return True


def profile_panel_open(img):
    """v355: the governor profile slides in from the left (dark blue panel, gold top). Its X is not matched by the
    X pictures, and the Space button stays visible - the bot took it for the plain city and never closed it
    (a wrong tap on the queue button opens it)."""
    try:
        import numpy as np
        h, w = img.shape[:2]
        r = img[int(.36 * h):int(.62 * h), int(.02 * w):int(.26 * w)].astype(np.int16)
        b, g_, rr = r[..., 0], r[..., 1], r[..., 2]
        blue = float(((b > 100) & (rr < 70) & (b > g_ + 20)).mean())
        # v357: and the gold header of the panel (top-left) - map water on the left has no gold band
        t = img[int(.02 * h):int(.12 * h), int(.03 * w):int(.26 * w)].astype(np.int16)
        tb, tg, tr = t[..., 0], t[..., 1], t[..., 2]
        gold = float(((tr > 170) & (tg > 120) & (tb < 110) & (tr > tb + 70)).mean())
        return blue > 0.6 and gold > 0.4
    except Exception:
        return False


_DLG = {"at": 0.0}


def _unknown_dialog(img):
    """v468: a two-button dialog that is not 'Exit the game?' - its words go to the log and its picture to this
    server's outbox (dialog_confirm.jpg) at most every 30 min, so it can be taught. Nothing is pressed."""
    if time.time() - _DLG["at"] < 1800:
        return
    _DLG["at"] = time.time()
    try:
        import smart
        words = [b[4].strip() for b in smart._ocr_boxes_uncached(img, "dialog_ocr.png", 1.4) if b[4].strip()]
        log("    dialog texts: " + " | ".join(words)[:300])
    except Exception:
        pass
    try:
        import cv2, control, server_config
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            folder = os.path.dirname(server_config.path("screen"))
            control._gh_put_bytes(f"{folder}/dialog_confirm.jpg", control._seal_bytes(buf.tobytes()), "bot: unknown dialog")
    except Exception:
        pass


def entry_confirmation(g, img):
    """v598 (5 Dec): 'ENTRY CONFIRMATION - The Preliminary is about to begin. Please proceed to the exam page...'
    (Lyceum of Wisdom) has NO / YES and no X: recover_screen found nothing and the bot stayed stuck in the city.
    The bot does not take exams: NO."""
    try:
        import smart as _sm
        h, w = img.shape[:2]
        head = " ".join(_sm._ocr_lines(img[int(0.25 * h):int(0.33 * h), int(0.35 * w):int(0.65 * w)],
                                       "entry_conf.png", scale=2.0)).lower()
        if "entry" not in head or "confirm" not in head:
            return False
        log("  ! 'Entry Confirmation' (Lyceum exam about to begin) was open - pressing NO")
        g._click_absolute(0.411, 0.645); time.sleep(2)
        return True
    except Exception:
        return False


def recover_screen(g=None, tries=4):
    """Bring the game back to the plain city/map view: press NO on gem windows, use the BACK arrow,
    else ESC once. Returns True when the screen is clear."""
    g = g or CURRENT_GAME[0]
    if g is None:
        return True
    for i in range(tries):
        if hide_launcher(g.hwnd):                          # v323: the launcher covered the game
            activate(g.hwnd)
        close_gem_dialogs(g)
        img = g.screenshot()
        if skip_counselor(g, img=img):                     # v339: tutorial "Counselor" talk - skip it
            continue
        if welcome_back(g, img=img):                       # v453: the "Welcome Back" letter of a long-idle character
            continue
        if quit_mission_notice(g, img):                    # v478: "Quit current mission?" -> YES
            continue
        if entry_confirmation(g, img):                     # v598: Lyceum "The Preliminary is about to begin" -> NO
            continue
        chat = g.find_image("chat_close", 0.85, img=img)
        if chat:
            log("  ! the chat panel was open - closing it")
            g._click_absolute(*chat[0]); time.sleep(2)
            continue
        if profile_panel_open(img) and _profile_tap_ok():    # v355: before the "plain view" test below
            log("  ! the governor profile was open - closing it (X)")
            g._click_absolute(0.271, 0.025); time.sleep(1.5)
            continue
        if any(g.find_image(n, t, img=img) for n, t in (("space_on_map", 0.75), ("space_on_city", 0.75),
                                                          ("city_build_icon", 0.8), ("map_search_icon", 0.8))):
            if i:
                log("  screen recovered")
            return True
        cok = g.find_image("canyon_ok", 0.85, img=img)
        if cok:                                              # Sunset Canyon battle setup: leaving asks a question
            log("  ! Sunset Canyon battle setup was open - pressing OK (free attempt)")
            g._click_absolute(*cok[0]); time.sleep(10)
            g._click_absolute(0.5, 0.88); time.sleep(3)
            continue
        cf = g.find_image("btn_confirm_cmd", 0.8, img=img)
        if cf:                                               # v295/v296: that CONFIRM may be "Exit the game?"
            cn = _cancel_right_of(img, *cf[0])               # (it closed the game) - press its CANCEL instead
            if cn:
                log("  ! 'Exit the game?' was open (CONFIRM + CANCEL) - pressing CANCEL")
                g._click_absolute(*cn); time.sleep(2)
                return True
            if cancel_exit_notice(g, img):
                return True
        if cf and tavern_result(img, *cf[0]):            # v331: tavern chest result - CONFIRM just closes it
            log("  ! the tavern chest result was open - pressing CONFIRM (never OPEN)")
            g._click_absolute(*cf[0]); time.sleep(2.5)
            continue
        if cf and commander_reveal(g, img, *cf[0]):      # v424: commander page after a chest - CONFIRM closes it
            log("  ! a commander page (after a chest) was open - pressing its CONFIRM")
            g._click_absolute(*cf[0]); time.sleep(2.5)
            continue
        if cf and not confirm_alone(img, *cf[0]):        # v322: a two-button dialog - maybe "Exit the game?"
            log(f"  ! a CONFIRM button off-centre at {cf[0][0]:.3f},{cf[0][1]:.3f} (two-button dialog, maybe "
                "'Exit the game?') - not pressing it")
            _unknown_dialog(img)                         # v468: its words + picture, to learn which dialog it is
            cf = None
        if cf:
            log("  ! a reward card was open - pressing CONFIRM")
            g._click_absolute(*cf[0]); time.sleep(2.5)
            continue
        cts = g.find_image("click_to_start", 0.8, img=img)
        xb = g.find_image("btn_x", 0.85, img=img) or g.find_image("btn_x2", 0.85, img=img) \
            or g.find_image("btn_x_green", 0.85, img=img)                   # v426: green event windows ('DOWNLOAD NOW')
        back = g.find_image("btn_back", 0.8, img=img)
        if cts:
            log("  game start screen - pressing 'Click to Start'")
            g._click_absolute(*cts[0])
            time.sleep(25)
            continue
        if not xb and not back:                              # v310: the Queue Overview side panel has no X/BACK -
            try:                                             # fold it with the arrow on its right edge
                import queue_manager
                if queue_manager.panel_visible(img):
                    log("  ! the Queue Overview panel was left open - folding it (arrow)")
                    g.click_rel(0.188, 0.500); time.sleep(1.5)
                    continue
            except Exception as e:
                log(f"    (queue panel check failed: {e!r})")
        if not xb and not back and (g.find_image("hud_space_city", 0.85, img=img) or
                                    g.find_image("hud_space_map", 0.85, img=img) or
                                    _hud_space_plain(g, img)):          # v704: same threshold as the screen detector
            # v336: the small HUD Space button (the screen detector's picture) is visible and nothing has X/BACK -
            # the plain view. The old big Space pictures missed it on W85 and the bot sat in the city for hours
            # ("a panel is open, Space was not pressed" -> no map -> no barbarians).
            if i:
                log("  screen recovered")
            return True
        if not xb and not back:                              # v286: read the words - the title screen of a new
            try:                                             # account did not match the picture, and ESC there
                import smart                                 # opens "Exit the game?" (never press CONFIRM)
                H, W = img.shape[:2]
                tl = [(b, b[4].lower().strip()) for b in smart._ocr_boxes_uncached(img, "recover_ocr.png", 1.4)]
                if any("exit the game" in t for _, t in tl):
                    c = next((b for b, t in tl if t == "cancel" or t.endswith(" cancel")), None)
                    if c:
                        log("  ! 'Exit the game?' was open - pressing CANCEL")
                        g._click_absolute((c[2] - 18 if c[4].strip().lower() != "cancel" else (c[0] + c[2]) / 2) / W,
                                          ((c[1] + c[3]) / 2) / H)
                    else:
                        log("  ! 'Exit the game?' was open - CANCEL not read, waiting")
                    time.sleep(2)
                    continue
                if any(k in t for _, t in tl for k in ("special offer", "supply depot", "value bundle", "season bounty",
                                                       "road to greatness", "recharge")):
                    log("  ! the bundles / recharge page was open - leaving it with the back arrow (nothing bought)")
                    g._click_absolute(0.022, 0.040); time.sleep(2.5)       # v394: grey arrow, top left
                    continue
                c = next((b for b, t in tl if "click to start" in t), None)
                if c:
                    log("  game start screen (read) - pressing 'Click to Start'")
                    g._click_absolute(((c[0] + c[2]) / 2) / W, ((c[1] + c[3]) / 2) / H)
                    time.sleep(25)
                    continue
            except Exception as e:
                log(f"    (start-screen read failed: {e!r})")
        if not xb:
            # v683 (Crownss, 7 Dec): the kingdom's history scroll shows a BACK look-alike, so its own X (btn_x_chronicle,
            # matched at 0.96 on the real picture) was never tried: BACK x2 + a missed X, round after round, for 23 min.
            cx0 = g.find_image("btn_x_chronicle", 0.85, img=img)
            if cx0 and 0.65 < cx0[0][0] < 0.92 and cx0[0][1] < 0.40:
                log("  ! the kingdom history (chronicle) was open - closing it with its X")
                g.click_rel(*cx0[0]); time.sleep(2)
                continue
        if xb:
            log("  ! a window was left open - pressing X")
            g._click_absolute(*xb[0])
        elif _x_mark(img):                                    # v460: a window with an unusual X (the brown scroll
            xm = _x_mark(img)                                  # "History of Kingdom") - BACK was "pressed" forever
            log(f"  ! a window was left open - pressing its X mark at {xm[0]:.3f},{xm[1]:.3f}")
            g.click_rel(*xm)
        elif back:
            # v545 (4 Dec, ArchLord): the info card of our own city on the map ("ENTER") has a small white arrow that
            # looks like BACK. Pressing it does nothing: 30+ presses and three minutes lost, round after round.
            # The same BACK twice in a row -> read the words; a card with ENTER is closed with its ENTER (into the city).
            bp = (round(back[0][0], 2), round(back[0][1], 2))
            BACK_REP[1] = BACK_REP[1] + 1 if BACK_REP[0] == bp else 1
            BACK_REP[0] = bp
            done = False
            if BACK_REP[1] >= 2:                             # v683: read after one useless BACK, not two
                BACK_REP[1] = 0
                try:
                    import smart
                    H, W = img.shape[:2]
                    tl = [(b, b[4].lower().strip()) for b in smart._ocr_boxes_uncached(img, "recover_ocr.png", 1.4)]
                    en = next((b for b, t in tl if t == "enter"), None)
                    if en and any("power" in t for _, t in tl):
                        log("  ! our own city's card was open on the map (its arrow looks like BACK) - pressing ENTER")
                        g._click_absolute(((en[0] + en[2]) / 2) / W, ((en[1] + en[3]) / 2) / H)
                        time.sleep(4)
                        done = True
                    elif next((b for b, t in tl if "history of kingdom" in t), None):
                        # v675 (Crownss, 7 Dec): the kingdom's history scroll - its X is not the usual one and BACK
                        # does nothing; it stayed open for minutes in every round. Its X stands on the title's line.
                        hb = next(b for b, t in tl if "history of kingdom" in t)
                        log("  ! the kingdom's history page was open (BACK does nothing) - pressing its X")
                        # v683: measured on the real page (946x710): X at 0.793 = centre + 0.39 x height (was 0.333 -> missed)
                        g._click_absolute(min(0.95, 0.5 + 0.39 * H / W), ((hb[1] + hb[3]) / 2) / H)
                        time.sleep(2.5)
                        done = True
                    elif next((b for b, t in tl if t.replace(" ", "") in ("gotit!", "gotit")), None):
                        gi = next(b for b, t in tl if t.replace(" ", "") in ("gotit!", "gotit"))   # v546: an event's intro
                        log("  ! an event's intro page was open (GOT IT!) - pressing GOT IT")      # card inside the Events hub
                        g._click_absolute(((gi[0] + gi[2]) / 2) / W, ((gi[1] + gi[3]) / 2) / H)
                        time.sleep(3)
                        done = True
                    elif ((any("calendar" in t for _, t in tl) and any(k in t for _, t in tl for k in ("mightiest", "mobilization", "canyon", "event")))
                          or any(t.strip() in ("coming soon", "regular events", "story events") for _, t in tl)):   # v674: the hub with its tab list rolled down
                        log("  ! the Events hub was open (its X is not seen, BACK does nothing) - pressing its X corner")   # v558
                        g._click_absolute(0.755, 0.192)
                        time.sleep(2.5)
                        done = True
                    else:
                        log("  ! BACK was pressed 3 times and nothing changed - words on the screen: "
                            + " | ".join(t for _, t in tl if t)[:160])
                        try:                                 # v666: its picture for the reader (every 30 min at most)
                            import smart as _sm
                            _sm.send_debug_frame("stuck_window", g.screenshot(), gap=1800)
                        except Exception:
                            pass
                except Exception as e:
                    log(f"    (stuck-BACK read failed: {e!r})")
            if not done:
                log("  ! a window was left open - pressing BACK")
                g._click_absolute(*back[0])
        else:
            # v171: a click on the start banner (and then the middle) also continues the title screen.
            # v396: only while a title screen is possible - within 5 minutes of a game start / reload / bot
            # start. It used to click these two points on EVERY screen it did not know (379 times in two days
            # on vps-04): a blind click on an unknown window is exactly what the bot must never do.
            if i == 0 and time.time() - RELOAD_AT[0] < 300:
                try:
                    g.click_rel(0.5, 0.885); time.sleep(2)
                    g.click_rel(0.5, 0.5); time.sleep(4)
                except GameCovered:
                    raise
                except Exception:
                    pass
            # v148: neither X nor BACK matched. The icons checked above prove this is not the plain
            # view, so ESC closes a window here instead of asking to quit.
            ox = g.find_image("btn_x_offer", 0.80, img=img)   # v454: a shop offer ("ONE STEP AHEAD - EUR 99.99") has a
            if ox and ox[0][1] < 0.45 and ox[0][0] > 0.55:      # small dark X at its top-right corner; only that X is
                log("  ! a shop offer was open - closing it with its X (nothing bought)")   # pressed, never the price
                g.click_rel(*ox[0]); time.sleep(2)
                continue
            cx = g.find_image("btn_x_chronicle", 0.85, img=img)   # v466: "History of Kingdom" (kingdom chronicle)
            if cx and 0.70 < cx[0][0] < 0.90 and cx[0][1] < 0.35:   # - a parchment scroll whose X is a faint
                log("  ! the kingdom history (chronicle) was open - closing it with its X")   # brown cross
                g.click_rel(*cx[0]); time.sleep(2)
                continue
            hx = g.find_image("btn_x_hub", 0.85, img=img)     # v647: the Events hub as a centred window (4:3 game
            if hx and 0.60 < hx[0][0] < 0.92 and hx[0][1] < 0.40:   # window, 5 Dec): a faint brown cross on its frame
                log("  ! the Events window was open - closing it with its X")
                g.click_rel(*hx[0]); time.sleep(2)
                continue
            if shop_offer(img):                                # v457: any offer of this kind ("Muster the Men - EUR 4.99")
                log("  ! a shop offer (orange price button) was open - closing it with its X (nothing bought)")
                g.click_rel(0.758, 0.232); time.sleep(2)
                continue
            if i == 0:
                # v296: no ESC any more - on this game ESC on the plain view opens "Exit the game?" and a
                # second ESC / CONFIRM closed the game 5 times in an hour. Wait once and look again instead.
                log("  ! screen not recognised (no X / BACK found) - waiting 3 s and looking again (no ESC)")
                time.sleep(3)
                continue
            cover_check(g)                                   # v490: another program in front -> 'game covered'
            log("  ! screen not recognised (no X / BACK found) - leaving it as it is")
            _unknown_screen_note()
            return False
        time.sleep(2)
    return False


UNKNOWN_NOTE = [0.0]


def _unknown_screen_note():
    """v396: a screen the bot does not know used to leave nothing but a log line - nobody could see WHAT it
    was. At most every 30 minutes it becomes an entry (kind 'warn': no alert) with its picture on the admin page."""
    if time.time() - UNKNOWN_NOTE[0] < 1800:
        return
    UNKNOWN_NOTE[0] = time.time()
    try:
        import brain
        brain.record("warn", "screen not recognised (no X / BACK found)", shot=True)
    except Exception:
        pass


HOTKEY_FAIL = {}      # key -> (misses in a row, time of the last miss)


def hotkey_open(g, key, check, wait=2.5, label=""):
    """v358: open a game window with its keyboard shortcut (Settings > Shortcuts: V VIP, J Troops, H Events,
    O Alliance, F Search, I Items, P Commanders, L Quests, B Build) instead of finding and tapping its button.
    Pressed only on the plain city / map view; check() must confirm the window opened, otherwise the screen
    is recovered and the caller uses the mouse. A key that missed 3 times in a row rests for 6 hours."""
    misses, last = HOTKEY_FAIL.get(key, (0, 0.0))
    if misses >= 3 and time.time() - last < 6 * 3600:
        return False
    if g is None:
        return False
    if not screen_is_clear(g):
        recover_screen(g)
    activate(g.hwnd)
    press_key(key)
    time.sleep(wait)
    try:
        ok = bool(check())
    except Exception:
        ok = False
    if ok:
        HOTKEY_FAIL[key] = (0, 0.0)
        log(f"    shortcut {key.upper()}: {label or 'window'} opened")
        return True
    HOTKEY_FAIL[key] = (misses + 1, time.time())
    log(f"    shortcut {key.upper()} did not open {label or 'the window'} - using the mouse")
    recover_screen(g)
    return False


def press_key(key):
    """Press a key through Interception if available (games accept it), otherwise normally.
    SAFETY: never press a key while a 'spend gems' window is open; Space only on the plain city/map view."""
    if close_gem_dialogs():
        return
    if key in ("esc", "escape") and CURRENT_GAME[0] is not None and screen_is_clear():
        log("! SAFETY: nothing is open, ESC was not pressed (ESC would ask to quit the game)")
        return
    if key == "space" and CURRENT_GAME[0] is not None and not screen_is_clear():
        log("! SAFETY: a panel is open, Space was not pressed")
        return
    if keys_blocked(what=f"key '{key}'"):                     # v396: the keyboard is in another program's window
        return
    ic = interception_lib()
    if ic is not None:
        try:
            ic.press(key)
            return
        except Exception:
            pass
    pyautogui.press(key)


def set_click_mode(mode):
    global _click_mode
    _click_mode = mode
    try:
        open(CLICK_MODE_FILE, "w").write(mode)
    except Exception:
        pass
    log(f"Click method set to: {mode}")


def is_admin():
    """True when Kingbot runs as administrator (needed: the game runs elevated, and Windows
    blocks input from normal programs to elevated windows)."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def wait_key_release(vk):
    while key_down(vk):
        time.sleep(0.02)


# ---------------- window ----------------
def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def find_window():
    """Return hwnd of the game window: a visible window whose title contains GAME_TITLE.
    Prefers the game itself (Unity window) over launchers; ignores File Explorer folders."""
    found = []
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if GAME_TITLE.lower() in buf.value.lower():
            cls = window_class(hwnd)
            if cls in ("CabinetWClass", "ExploreWClass", "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
                return True
            # v484: a browser tab called "Rise of Kingdoms | Facebook - Google Chrome" was taken for the game after
            # the real game had been closed (2 Dec): for 6 hours the bot resized and "played" that web page and the
            # game was never started again. A browser / web-app window is never the game.
            if cls.startswith(("Chrome_WidgetWin", "Mozilla", "ApplicationFrame", "IEFrame", "OperaWindow")) \
                    or any(k in buf.value for k in (" - Google Chrome", " - Microsoft Edge", " - Mozilla Firefox",
                                                    "| Facebook", " - Opera", " - Brave")):
                return True
            if buf.value.startswith("RISE OF KINGDOMS") and cls != "UnityWndClass":
                return True      # the launcher, not the game
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            found.append((cls == "UnityWndClass", area, hwnd))
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    if not found:
        return None
    found.sort(reverse=True)
    return found[0][2]


LAUNCHER_CHECK = [0.0]


def hide_launcher(game_hwnd):
    """v323: the RoK launcher ('RISE OF KINGDOMS 1.1.x' with START / Pre-Download) can come up in front of the
    running game. Every screenshot then shows the launcher ('screen not recognised', 'tavern not found') and
    every click lands on it (vps-01-main 27 Nov 16:53, a minute later 'Game window closed').
    Minimise it without activating it - nothing on the launcher is ever clicked here. Checked every 10 s at most.
    Returns True when it was minimised."""
    if time.time() - LAUNCHER_CHECK[0] < 10:
        return False
    LAUNCHER_CHECK[0] = time.time()
    try:
        import game_launcher
        lh = game_launcher.find_launcher()
        if not lh or not game_hwnd or lh == game_hwnd or not user32.IsWindowVisible(lh) or user32.IsIconic(lh):
            return False
        a, b = wintypes.RECT(), wintypes.RECT()
        user32.GetWindowRect(lh, ctypes.byref(a))
        user32.GetWindowRect(game_hwnd, ctypes.byref(b))
        if a.right <= b.left or b.right <= a.left or a.bottom <= b.top or b.bottom <= a.top:
            return False                                   # not over the game
        user32.ShowWindowAsync(lh, 7)                      # SW_SHOWMINNOACTIVE
        log("  ! the game launcher was in front of the game - minimised it")
        time.sleep(0.8)
        return True
    except Exception:
        return False


def activate(hwnd):
    """v158: put the game window in front, even when another app (the dashboard, the DSH window)
    has the focus. AttachThreadInput + the ALT tap are what make SetForegroundWindow work from a
    background process; without them every click landed in the other window."""
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE (async: never waits for a busy window)
        time.sleep(1.0)
    if user32.GetForegroundWindow() == hwnd:
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tid_me = kernel32.GetCurrentThreadId()
        if tid_fg:
            user32.AttachThreadInput(tid_me, tid_fg, True)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if tid_fg:
            user32.AttachThreadInput(tid_me, tid_fg, False)
    except Exception:
        pass
    user32.keybd_event(0x12, 0, 0, 0)   # ALT down/up releases the foreground lock
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    return user32.GetForegroundWindow() == hwnd


def client_rect(hwnd):
    """Screen x, y, width, height of the game's drawing area (no title bar)."""
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    p = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, r.right, r.bottom


def game_frozen():
    """True when the client crashed: Unity keeps UnityCrashHandler64.exe up and the window shows
    one frozen frame while ignoring every click (that is what happened at 13:20 today)."""
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/fi", "IMAGENAME eq UnityCrashHandler64.exe", "/fo", "csv", "/nh"],
                             capture_output=True, encoding="utf-8", errors="replace", timeout=15).stdout
        return "UnityCrashHandler64" in out
    except Exception:
        return False


def close_window(hwnd):
    """v156: ask a black/dead game window to close, then kill its process if it is still there."""
    try:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)      # WM_CLOSE
    except Exception:
        pass
    time.sleep(2)
    try:
        if user32.IsWindow(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            log(f"  the game window did not close - killing process {pid.value}")
            os.system(f"taskkill /f /pid {pid.value} >nul 2>&1")
            time.sleep(3)
    except Exception as e:
        log(f"  ! could not close the game window: {e!r}")


def keep_on_screen(hwnd):
    """Keep the game window fully on screen. If it is bigger than the screen
    (e.g. after the screen size changed), maximize it so the whole game is visible."""
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w > sw + 16 or h > sh + 16:
        user32.ShowWindowAsync(hwnd, 3)     # SW_MAXIMIZE (async)
        time.sleep(1.5)
    elif r.left < -8 or r.top < -8 or r.right > sw + 8 or r.bottom > sh + 8:
        user32.SetWindowPos(hwnd, 0, 0, 0, min(w, sw), min(h, sh), 0x4000 | 0x0004)  # ASYNC | NOZORDER
        time.sleep(1.0)


DESIGN_W, DESIGN_H = 946, 710          # v201: the window size every picture and position was made for
_SIZE_TRY = [0.0]


def ensure_game_size(hwnd):
    """v201: put the game window back to 946x710 (drawing area). Remote Desktop at another resolution left it at
    941x529, where the windows inside the game sit elsewhere and the pictures no longer match. At most one try
    every 10 minutes, and only when the screen is big enough."""
    try:
        x, y, w, h = client_rect(hwnd)
        if abs(w - DESIGN_W) <= 8:            # the game keeps its own 16:9 shape - only the WIDTH matters:
            return False                      # the game's windows are laid out by width (measured 25-11)
        if time.time() - _SIZE_TRY[0] < 600 or user32.IsIconic(hwnd):
            return False
        _SIZE_TRY[0] = time.time()
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        fw, fh = (r.right - r.left) - w, (r.bottom - r.top) - h       # frame + title bar
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        ww, wh = DESIGN_W + fw, int(round(DESIGN_W * h / max(1, w))) + fh
        if ww > sw or wh > sh:
            log(f"  game size: the window is {w}x{h}, the screen ({sw}x{sh}) is too small to change it")
            return False
        user32.ShowWindow(hwnd, 9)                                    # SW_RESTORE (not maximized)
        time.sleep(0.8)
        user32.SetWindowPos(hwnd, 0, max(0, (sw - ww) // 2), 0, ww, wh, 0x0004)   # NOZORDER
        time.sleep(2.0)
        x2, y2, w2, h2 = client_rect(hwnd)
        log(f"  game size: {w}x{h} -> {w2}x{h2} (the bot was made for a game {DESIGN_W} wide)")
        return True
    except Exception as e:
        log(f"  ! game size: {e!r}")
        return False


CAPTURE = {"mode": None, "fails": 0, "off_until": 0.0, "checked": False, "busy": False}
CAPTURE_OFF_FILE = os.path.join(BASE, "capture_off.json")
PW_TIMEOUT = 4.0     # v375: seconds a PrintWindow call may take before it counts as hung
try:                 # v375: a hang remembered by an earlier run (the restart must not hang again)
    with open(CAPTURE_OFF_FILE, encoding="utf-8") as _f:
        CAPTURE["off_until"] = float(json.load(_f).get("until", 0))
except Exception:
    pass


CONSOLE_TRY = [0.0]
BACK_REP = [None, 0]


def console_attach(log=None, every=600):
    """v543 (4 Dec): somebody used the server over Remote Desktop and closed it - Windows then stops drawing the
    desktop, every picture is black and the bot is blind (the login of a new account never finished). When this
    session is DISCONNECTED (nobody is looking), it is moved to the server's own console so the desktop is drawn
    again - the same as 4_move_to_main_screen.bat. A connected Remote Desktop is never touched. True when moved."""
    if os.name != "nt" or time.time() - CONSOLE_TRY[0] < every:
        return False
    CONSOLE_TRY[0] = time.time()
    try:
        import ctypes, subprocess
        from ctypes import wintypes
        sid = wintypes.DWORD()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
            return False
        if ctypes.windll.kernel32.WTSGetActiveConsoleSessionId() == sid.value:
            return False                                     # already on the console - black for another reason
        buf, n = ctypes.c_void_p(), wintypes.DWORD()
        state = None
        if ctypes.windll.wtsapi32.WTSQuerySessionInformationW(None, sid.value, 8, ctypes.byref(buf), ctypes.byref(n)) and buf:
            state = ctypes.cast(buf, ctypes.POINTER(ctypes.c_int)).contents.value   # 8 = WTSConnectState
            ctypes.windll.wtsapi32.WTSFreeMemory(buf)
        if state != 4:                                       # 4 = WTSDisconnected
            return False
        tscon = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "tscon.exe")
        r = subprocess.run([tscon, str(sid.value), "/dest:console"], capture_output=True, timeout=30,
                           creationflags=0x08000000)
        if log:
            log(f"  screen: Remote Desktop was closed and the desktop went black - moved the session to the server's "
                f"own screen (tscon exit {r.returncode})")
        return r.returncode == 0
    except Exception as e:
        if log:
            log(f"  (screen: moving the session to the console failed: {e!r})")
        return False


def _capture_hung(why="PrintWindow hung"):
    """v375: PrintWindow did not return. It waits for the game's own window thread, and when the game is busy
    (CPU 99 %, a heavy screen) it can wait for ever - the main thread froze right after 'window capture on' and
    the watchdog restarted the bot every 15 minutes (vps-01-main 28-29 Nov, stuck #f8c06520e3 x28).
    Window capture is switched off for 24 hours and the choice is kept on disk for the restarts."""
    until = time.time() + 86400
    CAPTURE["off_until"], CAPTURE["mode"] = until, None
    try:
        with open(CAPTURE_OFF_FILE, "w", encoding="utf-8") as f:
            json.dump({"until": until, "why": why, "at": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"}, f)
    except Exception:
        pass
    log(f"  ! window capture off for 24 hours ({why}) - screen grab is used")


def _printwindow_safe(hwnd, w, h):
    """v375: _printwindow in a helper thread with a time limit, so a hung game can never freeze the bot.
    A helper that is still stuck blocks any new attempt (no pile of hung threads)."""
    import threading
    if CAPTURE["busy"]:
        return None
    box = {}

    def work():
        try:
            box["frame"] = _printwindow(hwnd, w, h)
        except Exception:
            box["frame"] = None
        finally:
            CAPTURE["busy"] = False

    CAPTURE["busy"] = True
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(PW_TIMEOUT)
    if t.is_alive():
        _capture_hung(f"PrintWindow did not answer in {PW_TIMEOUT:.0f} s")
        return None
    return box.get("frame")


def _printwindow(hwnd, w, h):
    """BGR picture of the window's client area drawn by the window itself (PrintWindow, PW_CLIENTONLY |
    PW_RENDERFULLCONTENT), so a window on top (launcher, Chrome, an error box) does not hide the game."""
    gdi = ctypes.windll.gdi32
    hdc = user32.GetDC(hwnd)
    if not hdc:
        return None
    mem = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    old = gdi.SelectObject(mem, bmp)
    try:
        if not user32.PrintWindow(hwnd, mem, 3):
            return None

        class BIH(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
        bi = BIH()
        bi.biSize, bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = ctypes.sizeof(BIH), w, -h, 1, 32
        buf = (ctypes.c_ubyte * (w * h * 4))()
        if gdi.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0) != h:
            return None
        return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[..., :3].copy()
    finally:
        gdi.SelectObject(mem, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)


def window_capture(game):
    """v360: picture of the game window itself. The first time it is compared with a normal screen grab; if the two
    differ (a game that cannot draw itself this way) or it comes back black 3 times in a row, the bot uses the
    screen grab for 30 minutes. Returns None to mean 'use the screen grab'."""
    if time.time() < CAPTURE["off_until"]:
        return None
    t0 = time.time()
    frame = _printwindow_safe(game.hwnd, game.w, game.h)
    if time.time() < CAPTURE["off_until"]:          # it hung just now
        return None
    dt = time.time() - t0                            # v387: slow (not hung) window pictures crawled the bot to a stop:
    CAPTURE["slow"] = CAPTURE.get("slow", 0) + 1 if dt > 1.2 else 0   # 3 slow ones in a row -> screen grab
    if CAPTURE["slow"] >= 3:
        _capture_hung(f"each window picture took {dt:.1f} s")
        return None
    if frame is None or float(frame.mean()) < 8 or float(frame.std()) < 3:
        CAPTURE["fails"] += 1
        if CAPTURE["fails"] >= 3:
            CAPTURE["fails"], CAPTURE["off_until"] = 0, time.time() + 1800
            log("  ! window capture gave empty pictures - screen grab for 30 minutes")
            try:
                if console_attach(log):
                    CAPTURE["off_until"] = 0
            except Exception:
                pass
        return None
    CAPTURE["fails"] = 0
    if not CAPTURE["checked"]:
        CAPTURE["checked"] = True
        try:
            ref = cv2.cvtColor(np.array(ImageGrab.grab(bbox=(game.x, game.y, game.x + game.w, game.y + game.h),
                                                       all_screens=True)), cv2.COLOR_RGB2BGR)
            diff = float(np.abs(ref.astype(np.int16) - frame.astype(np.int16)).mean())
        except Exception:                                # v375: no screen to compare with (RDP closed) - do not switch on
            CAPTURE["checked"] = False                   # blind; use the window picture now and compare next time
            return frame
        if diff > 30:                                    # v390: another window lay over the game (29 Nov: the bot saw
            try:                                         # that window instead of the game for 10 minutes) - lift the
                raise_window(game.hwnd); UNCOVER["at"] = 0; uncover_game(game); time.sleep(0.6)  # game above it and compare once more
                ref = cv2.cvtColor(np.array(ImageGrab.grab(bbox=(game.x, game.y, game.x + game.w, game.y + game.h),
                                                           all_screens=True)), cv2.COLOR_RGB2BGR)
                d2 = float(np.abs(ref.astype(np.int16) - frame.astype(np.int16)).mean())
                if d2 <= 30:
                    log(f"  the game window was covered by another window - brought to the front (difference {diff:.0f} -> {d2:.0f})")
                    diff = d2
            except Exception:
                pass
        if diff > 30:                                    # maybe something covered the game - check again in 2 h
            CAPTURE["checked"], CAPTURE["off_until"] = False, time.time() + 7200
            log(f"  ! window capture does not match the screen (difference {diff:.0f}) - screen grab for 2 hours")
            return None
        CAPTURE["mode"] = "window"
        log(f"  window capture on: the game is read from its own window (difference to the screen {diff:.0f})")
    return frame


def raise_window(hwnd):
    """Put the window above all others without stealing the keyboard (topmost on, then off again)."""
    try:
        # v392: stays always-on-top - the other window (the Claude app) came back over the game right away
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)   # HWND_TOPMOST, NOSIZE|NOMOVE|NOACTIVATE|SHOW
    except Exception:
        pass


UNCOVER = {"at": 0.0}
PIN = {"at": 0.0}


def pin_game_corner(hwnd):
    """v406 (owner): the game window always sits in the top-left corner of the screen, so the Kingbot panel
    (bottom-right) and the game never cover each other. Checked at most every 20 s; a maximized game is left."""
    if time.time() - PIN["at"] < 20:
        return
    PIN["at"] = time.time()
    try:
        if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
            return
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if abs(r.left) > 12 or abs(r.top) > 12:
            user32.SetWindowPos(hwnd, 0, -7, 0, 0, 0, 0x0001 | 0x0004 | 0x0010)     # NOSIZE | NOZORDER | NOACTIVATE
            log(f"  game window moved to the top-left corner (was at {r.left},{r.top})")
            time.sleep(0.5)
            return True
    except Exception:
        pass
    return False


def uncover_game(game):
    """v393: a window of another program lying over the game (29 Nov: the Claude app covered its right half, the
    bot read that window and clicked nothing right) is minimized. Desktop / taskbar are left alone."""
    if time.time() - UNCOVER["at"] < 15:
        return 0
    UNCOVER["at"] = time.time()
    from ctypes import wintypes
    n, seen = 0, set()
    try:
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.restype = wintypes.HWND
        for rx in (0.1, 0.3, 0.5, 0.7, 0.9):
            for ry in (0.15, 0.5, 0.85):
                pt = wintypes.POINT(int(game.x + rx * game.w), int(game.y + ry * game.h))
                h = user32.WindowFromPoint(pt)
                root = user32.GetAncestor(h, 2) if h else None
                if not root or root == game.hwnd or root in seen:
                    continue
                seen.add(root)
                cls = ctypes.create_unicode_buffer(128); user32.GetClassNameW(root, cls, 128)
                if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                    continue
                try:                                         # v396: never the game's own windows nor its Log In
                    if _same_owner(root, game.hwnd) or _h(root) in INPUT_TARGETS:   # form (a minimised form is
                        continue                             # invisible to the bot: the customer could not log in)
                except Exception:
                    pass
                ttl = ctypes.create_unicode_buffer(128); user32.GetWindowTextW(root, ttl, 128)
                user32.ShowWindow(root, 6)                           # SW_MINIMIZE
                user32.PostMessageW(root, 0x0112, 0xF020, 0)         # WM_SYSCOMMAND / SC_MINIMIZE (if the first was refused)
                n += 1
                log(f"  the window '{ttl.value[:40] or cls.value}' was lying over the game - minimized")
    except Exception as e:
        log(f"  (uncover game failed: {e!r})")
    if n:
        time.sleep(0.8)
    return n


# ---------------- v396: something that keeps failing rests - longer each time ----------------
# An activity (or a button) that failed was tried again in every round, for ever: the tavern 'did not open' 60
# times in two days, the City Hall 'was not found' 52 times, each try costing minutes and the same clicks again.
# From the 3rd failure in a row it now rests 30 minutes, then 1 h, 2 h ... up to 6 h (each +-15%), and starts
# fresh after one success, new settings from the dashboard, 'run now' or a bot update.
BACKOFF_FILE = os.path.join(BASE, "backoff.json")
_BACKOFF = {"data": None}


def _backoff_data():
    if _BACKOFF["data"] is None:
        d = load_json(BACKOFF_FILE, {})
        d = d if isinstance(d, dict) else {}
        try:                                                 # a new bot version may have cured it: start fresh
            import updater
            v = updater.local_version()
        except Exception:
            v = 0
        if d.get("_v") != v:
            d = {"_v": v}
        _BACKOFF["data"] = d
    return _BACKOFF["data"]


def backoff_wait(name):
    """Seconds this thing still rests (0 = it may run)."""
    try:
        e = _backoff_data().get(name)
        return max(0.0, float(e.get("until", 0)) - time.time()) if isinstance(e, dict) else 0.0
    except Exception:
        return 0.0


def backoff_fail(name, after=3, first=1800, cap=6 * 3600):
    """Count one failure; returns the rest that starts now in seconds (0 = none yet)."""
    try:
        d = _backoff_data()
        e = d.get(name) if isinstance(d.get(name), dict) else {}
        n = int(e.get("n", 0)) + 1
        rest = 0.0
        if n >= after:
            rest = min(cap, first * 2 ** min(n - after, 10))          # v703: no random factor
        d[name] = {"n": n, "until": time.time() + rest if rest else 0}
        save_json(BACKOFF_FILE, d)
        return rest
    except Exception:
        return 0.0


def backoff_ok(name):
    try:
        d = _backoff_data()
        if name in d:
            d.pop(name, None)
            save_json(BACKOFF_FILE, d)
    except Exception:
        pass


def backoff_reset(why=""):
    try:
        if _backoff_data():
            n = sum(1 for e in _BACKOFF["data"].values() if isinstance(e, dict) and e.get("until", 0) > time.time())
            _BACKOFF["data"] = {"_v": _BACKOFF["data"].get("_v")}
            save_json(BACKOFF_FILE, _BACKOFF["data"])
            if n:
                log(f"  {n} resting activit{'y' if n == 1 else 'ies'} may run again ({why})")
    except Exception:
        pass


def backoff_snapshot():
    now = time.time()
    try:
        return {k: {"failed": int(e.get("n", 0)), "rest_min": round((e.get("until", 0) - now) / 60)}
                for k, e in _backoff_data().items() if isinstance(e, dict) and e.get("until", 0) > now}
    except Exception:
        return {}


# ---------------- v396: the bot's mouse and keyboard only ever touch its own windows ----------------
# 29 Nov, vps-04: another program's window lay over the game for minutes. The bot read THAT window's picture, and
# every click, key and typed text went into it. Each action now first asks Windows which window is really under
# the pointer / holds the keyboard. A foreign window: the bot's window is lifted above it and looked at again;
# when the foreign window stays, the action is skipped. Unknown answers never block (the guard fails open).
# local_config.json {"INPUT_GUARD": "off"} switches it off.
INPUT_GUARD = {"on": True, "blocked": 0, "lifted": 0, "last": "", "said": 0.0, "streak": 0}
INPUT_TARGETS = {}            # windows the bot works on (game, Log In form, launcher) -> last time used
COVERED_AFTER = 6             # skipped actions in a row before the round is stopped as 'game covered'
GAME_COMPANIONS = ("limpcbrowserex.exe",)   # the game's own web-page helper: its windows count as the game
_GUARD_API = [None, False]


class GameCovered(RuntimeError):
    """Another program's window stays on top of the game - the round stops instead of working blind."""


def _guard_api():
    if not _GUARD_API[1]:
        _GUARD_API[1] = True
        try:
            import server_config
            if str(server_config.get("INPUT_GUARD", "on") or "on").lower() in ("off", "0", "false", "no"):
                INPUT_GUARD["on"] = False
        except Exception:
            pass
        try:
            u = ctypes.WinDLL("user32", use_last_error=True)         # private copy: these argtypes stay here
            u.WindowFromPoint.argtypes = [wintypes.POINT]
            u.WindowFromPoint.restype = wintypes.HWND
            u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            u.GetAncestor.restype = wintypes.HWND
            u.GetForegroundWindow.restype = wintypes.HWND
            u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u.GetWindowThreadProcessId.restype = wintypes.DWORD
            u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u.IsWindow.argtypes = [wintypes.HWND]
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.OpenProcess.restype = wintypes.HANDLE
            k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD)]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            _GUARD_API[0] = (u, k)
        except Exception:
            _GUARD_API[0] = None
    return _GUARD_API[0]


def _h(hwnd):
    """A window handle as one plain number: only its low 32 bits count, and the old user32 calls in this file
    hand them back as a signed C int (negative when bit 31 is set)."""
    try:
        return int(hwnd or 0) & 0xFFFFFFFF
    except Exception:
        return 0


def _win_root(hwnd):
    api = _guard_api()
    hwnd = _h(hwnd)
    if api is None or not hwnd:
        return 0
    return _h(api[0].GetAncestor(hwnd, 2)) or hwnd                   # GA_ROOT


def _win_pid(hwnd):
    api = _guard_api()
    hwnd = _h(hwnd)
    if api is None or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    api[0].GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _win_name(hwnd):
    """'program.exe [window class]' of a window - never its title (a title can hold private text)."""
    api = _guard_api()
    hwnd = _h(hwnd)
    if api is None or not hwnd:
        return "?"
    u, k = api
    exe = ""
    try:
        h = k.OpenProcess(0x1000, False, _win_pid(hwnd))             # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            try:
                buf = ctypes.create_unicode_buffer(520)
                n = wintypes.DWORD(520)
                if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    exe = os.path.basename(buf.value).lower()
            finally:
                k.CloseHandle(h)
    except Exception:
        pass
    cls = ctypes.create_unicode_buffer(80)
    try:
        u.GetClassNameW(hwnd, cls, 80)
    except Exception:
        pass
    return f"{exe or 'unknown program'} [{cls.value[:40]}]"


def window_at(sx, sy):
    """Top-level window under a screen point (0 when Windows does not say)."""
    api = _guard_api()
    if api is None:
        return 0
    hw = _h(api[0].WindowFromPoint(wintypes.POINT(int(sx), int(sy))))
    return _win_root(hw) if hw else 0


def foreground_window():
    api = _guard_api()
    if api is None:
        return 0
    return _win_root(_h(api[0].GetForegroundWindow()))


def input_target(hwnd):
    """Remember a window the bot works on (the game, the Log In form, the launcher)."""
    try:
        if hwnd:
            INPUT_TARGETS[_h(hwnd)] = time.time()
            if len(INPUT_TARGETS) > 12:
                INPUT_TARGETS.pop(min(INPUT_TARGETS, key=INPUT_TARGETS.get), None)
    except Exception:
        pass


def _lift(hwnd):
    """Bring one of the bot's windows above whatever covers it. The game: always-on-top and the covering window
    minimised (v392 / v393). Another bot window (Log In form, launcher): above the rest once, not for good."""
    cur = CURRENT_GAME[0]
    try:
        if cur is not None and _h(getattr(cur, "hwnd", 0)) == _h(hwnd):
            raise_window(hwnd)
            UNCOVER["at"] = 0.0
            uncover_game(cur)
        else:
            for z in (-1, -2):                               # HWND_TOPMOST, then HWND_NOTOPMOST
                user32.SetWindowPos(hwnd, z, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
        activate(hwnd)
    except Exception:
        pass


def _same_owner(a, b):
    """Two windows that belong together: the same window, the same top-level window or the same program."""
    a, b = _h(a), _h(b)
    if not a or not b:
        return True                                          # unknown: never block
    if a == b:
        return True
    ra = _win_root(a)
    if ra and ra == _win_root(b):
        return True
    try:                                                     # a dialog / web page the game itself opened: its
        api = _guard_api()                                   # owner chain ends at the game window (GA_ROOTOWNER)
        oa, ob = _h(api[0].GetAncestor(a, 3)), _h(api[0].GetAncestor(b, 3))
        if oa and oa == ob:
            return True
    except Exception:
        pass
    pa, pb = _win_pid(a), _win_pid(b)
    if pa and pa == pb:
        return True
    # the game's own helper program draws its web pages (Log In, notices, the shop page) in a window of its own
    return _win_name(a).startswith(GAME_COMPANIONS) or _win_name(b).startswith(GAME_COMPANIONS)


def _guard_skip(what, other):
    g = INPUT_GUARD
    g["blocked"] += 1
    g["streak"] += 1
    g["last"] = _win_name(other)
    if time.time() - g["said"] > 30:
        g["said"] = time.time()
        log(f"  ! SAFETY: another window is on top of the game ({g['last']}) - {what} skipped")
    if g["streak"] >= COVERED_AFTER:
        g["streak"] = 0
        raise GameCovered(f"the game window is covered by another window ({g['last']}) and could not be "
                          "brought to the front")


def click_blocked(game, sx, sy):
    """SAFETY: True when a window of ANOTHER program is on top at this screen point - a click there would press
    something in that program. `game` is the window object the click is meant for (game, Log In form, launcher)."""
    g = INPUT_GUARD
    try:
        if _guard_api() is None or not g["on"] or getattr(game, "full", False):
            return False                                     # 'full' = the Log In form read from the whole screen
        hwnd = _h(getattr(game, "hwnd", 0))
        if not hwnd:
            return False
        input_target(hwnd)
        other = 0
        for attempt in (0, 1):
            other = window_at(sx, sy)
            if not other or _same_owner(other, hwnd):
                g["streak"] = 0
                return False
            if attempt == 0:                                 # lift the bot's window above it and look once more
                g["lifted"] += 1
                _lift(hwnd)
                time.sleep(0.3)
    except Exception:
        return False
    _guard_skip("click", other)
    return True


def keys_blocked(hwnd=None, what="key"):
    """SAFETY: True when the keyboard belongs to another program's window - a key or typed text (an email, a
    verification code) would go to that program. hwnd: the window meant to get it (default: the game)."""
    g = INPUT_GUARD
    try:
        if _guard_api() is None or not g["on"]:
            return False
        if hwnd is None:
            hwnd = getattr(CURRENT_GAME[0], "hwnd", 0) if CURRENT_GAME[0] is not None else 0
        hwnd = _h(hwnd)
        if not hwnd:
            return False
        other = 0
        now = time.time()
        own = [hwnd] + [h for h, t in INPUT_TARGETS.items() if now - t < 1800]   # any of the bot's own windows
        for attempt in (0, 1):
            other = foreground_window()
            if not other or any(_same_owner(other, h) for h in own):
                g["streak"] = 0
                return False
            if attempt == 0:
                g["lifted"] += 1
                _lift(hwnd)
                time.sleep(0.3)
    except Exception:
        return False
    _guard_skip(what, other)
    return True


def pointer_blocked(what="mouse wheel"):
    """SAFETY for wheel turns and drags (sent where the pointer is): True when the pointer is over a window that
    is not one of the bot's own (game / Log In form / launcher used in the last 30 minutes)."""
    g = INPUT_GUARD
    try:
        if _guard_api() is None or not g["on"]:
            return False
        now = time.time()
        live = [h for h, t in INPUT_TARGETS.items() if now - t < 1800]
        if not live:
            return False
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        other = 0
        for attempt in (0, 1):
            other = window_at(pt.x, pt.y)
            if not other or any(_same_owner(other, h) for h in live):
                g["streak"] = 0
                return False
            cur = CURRENT_GAME[0]                            # v402: lift the game first, as for a click (the bot's
            if attempt == 0 and cur is not None:             # own stream window came up over the game at every
                g["lifted"] += 1                             # start and the first drags were skipped)
                _lift(getattr(cur, "hwnd", 0))
                time.sleep(0.3)
            else:
                break
    except Exception:
        return False
    _guard_skip(what, other)
    return True


def _guard_pyautogui():
    """The mouse wheel and drags go through pyautogui in a dozen places - one check for all of them."""
    def wrap(name, what):
        orig = getattr(pyautogui, name, None)
        if orig is None or getattr(orig, "_kingbot_guard", False):
            return

        def guarded(*a, **k):
            if pointer_blocked(what):
                return None
            return orig(*a, **k)
        guarded._kingbot_guard = True
        setattr(pyautogui, name, guarded)
    wrap("scroll", "mouse wheel")
    wrap("mouseDown", "drag")


try:
    _guard_pyautogui()
except Exception:
    pass


def guard_snapshot():
    g = INPUT_GUARD
    return {"on": g["on"], "blocked": g["blocked"], "lifted": g["lifted"], "last": g["last"]}


class Game:
    def __init__(self):
        self.hwnd = find_window()
        if not self.hwnd:
            raise SystemExit("Game window not found. Open Rise of Kingdoms first.")
        self.refresh()
        CURRENT_GAME[0] = self

    def refresh(self):
        if not user32.IsWindow(self.hwnd):
            self.hwnd = find_window()
            for _ in range(5):                               # v396: the game makes a new window when it reloads
                if self.hwnd:                                # (character switch, new size) - a moment without one
                    break                                    # is not 'closed'
                time.sleep(1.0)
                self.hwnd = find_window()
            if not self.hwnd:
                raise RuntimeError("Game window closed")
            RELOAD_AT[0] = time.time()                       # a new game window: the title screen may follow
        keep_on_screen(self.hwnd)
        ensure_game_size(self.hwnd)
        self.x, self.y, self.w, self.h = client_rect(self.hwnd)
        input_target(self.hwnd)

    def focus(self):
        hide_launcher(self.hwnd)                         # v323: never work on the launcher's picture
        activate(self.hwnd)
        self.refresh()
        if pin_game_corner(self.hwnd):
            self.refresh()
        raise_window(self.hwnd)                          # v392: always above every other window, so it is seen
        uncover_game(self)
        if user32.GetForegroundWindow() != self.hwnd:
            log("  ! game window is not in front; clicks may not reach it")

    def describe(self):
        return (f"screen {user32.GetSystemMetrics(0)}x{user32.GetSystemMetrics(1)}, "
                f"game area at {self.x},{self.y} size {self.w}x{self.h}")

    # relative (0..1) <-> screen pixels
    def to_screen(self, rx, ry):
        # TASK-19: round to the nearest pixel (int() always dropped up to 1 px) and stay inside the game area
        sx = int(round(self.x + rx * self.w))
        sy = int(round(self.y + ry * self.h))
        return min(self.x + self.w - 1, max(self.x, sx)), min(self.y + self.h - 1, max(self.y, sy))

    def to_rel(self, sx, sy):
        return (sx - self.x) / self.w, (sy - self.y) / self.h

    def click_rel(self, rx, ry):
        """Click at a relative point of the game area, using the method that works on this PC."""
        CLICKS[0] += 1                                        # v705: clicks per activity run (adaptive intervals)
        if close_gem_dialogs(self):
            return False          # a 'spend gems' window was open: closed it, skip this click
        if user32.GetForegroundWindow() != self.hwnd:
            # v158: the user works in another window on this desktop; without this the click
            # would land in that window instead of the game.
            activate(self.hwnd)
            time.sleep(0.1)
        if CAPTCHA[0]:                                        # TASK-09: a verification window is up - never click
            return False
        try:                                                  # TASK-19: exact clicks - read the game area again so a
            x, y, w, h = client_rect(self.hwnd)               # moved / resized window never shifts the click
            if w > 100 and h > 100:
                self.x, self.y, self.w, self.h = x, y, w, h
        except Exception:
            pass
        mode = click_mode()
        if mode != "message":                                 # v396: never click another program's window. Not a
            if click_blocked(self, *self.to_screen(rx, ry)):  # 'missed click': the click method stays as it is
                return False
            self._guard_ok = time.time()
        if mode == "interception":
            r = self._click_interception(rx, ry)
        elif mode == "cursor":
            r = self._click_cursor(rx, ry)
        elif mode == "message":
            r = self._click_message(rx, ry)
        else:
            r = self._click_absolute(rx, ry)
        if r is False:
            _click_missed(mode)
            return False          # False = the click was skipped
        CLICK_FAILS[0] = 0
        return True

    def _click_interception(self, rx, ry):
        """Click through the Interception driver: the game sees a real mouse."""
        ic = interception_lib()
        if ic is None:
            return self._click_absolute(rx, ry)
        sx, sy = self.to_screen(rx, ry)
        if time.time() - getattr(self, "_guard_ok", 0) > 1 and click_blocked(self, sx, sy):
            return False
        pt = wintypes.POINT()
        for _ in range(2):                                    # TASK-19: move again once if it ended off target
            ic.move_to(sx, sy)
            time.sleep(0.12)
            user32.GetCursorPos(ctypes.byref(pt))
            if abs(pt.x - sx) <= 2 and abs(pt.y - sy) <= 2:
                break
        if abs(pt.x - sx) > 2 or abs(pt.y - sy) > 2:
            log(f"  ! interception move ended at {pt.x},{pt.y} instead of {sx},{sy}; click skipped")
            return False
        ic.mouse_down("left")
        time.sleep(0.09)
        ic.mouse_up("left")
        time.sleep(0.05)

    def _click_absolute(self, rx, ry, tries=4):
        """Move and click with absolute screen coordinates in one input stream (like touch / remote tools).
        If something else moves the pointer (e.g. the RDP / iPad mouse), retry the move a few times."""
        sx, sy = self.to_screen(rx, ry)
        if time.time() - getattr(self, "_guard_ok", 0) > 1 and click_blocked(self, sx, sy):
            return False                                      # v396: another program's window is there
        vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        vw, vh = max(user32.GetSystemMetrics(78), 2), max(user32.GetSystemMetrics(79), 2)
        ax = int(round((sx - vx) * 65535 / (vw - 1)))           # TASK-19: rounded, not truncated
        ay = int(round((sy - vy) * 65535 / (vh - 1)))
        base = 0x8000 | 0x4000          # ABSOLUTE | VIRTUALDESK
        pt = wintypes.POINT()
        for attempt in range(tries):
            _mouse(base | 0x0001, ax, ay)   # move
            time.sleep(0.15 + 0.15 * attempt)
            user32.GetCursorPos(ctypes.byref(pt))
            if abs(pt.x - sx) <= 2 and abs(pt.y - sy) <= 2:
                _mouse(base | 0x0001 | 0x0002, ax, ay)   # down at the same point
                time.sleep(0.09)
                _mouse(base | 0x0001 | 0x0004, ax, ay)   # up
                time.sleep(0.05)
                if attempt:
                    log(f"  absolute click landed on try {attempt + 1}")
                return True
            # nudge: a tiny relative move wakes the input stream after RDP took the pointer
            _mouse(0x0001, 1, 1)
            time.sleep(0.25)
        log(f"  ! absolute move ended at {pt.x},{pt.y} instead of {sx},{sy} after {tries} tries; click skipped")
        if (pt.x, pt.y) == (0, 0) and (sx, sy) != (0, 0):
            # v170: the pointer is pinned at 0,0 because the session has no input desktop
            # (Remote Desktop disconnected, screen switched off). No click can land; say so in
            # the words the round loop already understands, so it can move the session back.
            raise RuntimeError("screen grab failed: the input desktop is gone (the remote session is disconnected)")
        return False

    def _click_message(self, rx, ry):
        """Send the click straight to the game window (does not need the mouse pointer)."""
        cx = min(self.w - 1, max(0, int(round(rx * self.w))))   # TASK-19: rounded, inside the window
        cy = min(self.h - 1, max(0, int(round(ry * self.h))))
        target = self.hwnd
        # the game may draw inside a child window: find it and convert the point
        pt = wintypes.POINT(cx, cy)
        child = user32.ChildWindowFromPointEx(self.hwnd, pt, 0x0001 | 0x0002)   # skip invisible/disabled
        if child and child != self.hwnd:
            p2 = wintypes.POINT(cx, cy)
            user32.MapWindowPoints(self.hwnd, child, ctypes.byref(p2), 1)
            target, cx, cy = child, p2.x, p2.y
        lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
        user32.PostMessageW(target, 0x0200, 0, lp)          # WM_MOUSEMOVE
        time.sleep(0.06)
        user32.PostMessageW(target, 0x0201, 0x0001, lp)     # WM_LBUTTONDOWN
        time.sleep(0.09)
        user32.PostMessageW(target, 0x0202, 0, lp)          # WM_LBUTTONUP
        time.sleep(0.05)

    def _click_cursor(self, rx, ry):
        """Human-like click with the real mouse pointer."""
        sx, sy = self.to_screen(rx, ry)
        if time.time() - getattr(self, "_guard_ok", 0) > 1 and click_blocked(self, sx, sy):
            return False
        user32.SetCursorPos(sx, sy)
        time.sleep(0.12)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        if abs(pt.x - sx) > 2 or abs(pt.y - sy) > 2:
            log(f"  ! mouse landed at {pt.x},{pt.y} instead of {sx},{sy}; click skipped")
            if (pt.x, pt.y) == (0, 0) and (sx, sy) != (0, 0):
                raise RuntimeError("screen grab failed: the input desktop is gone (the remote session is disconnected)")
            return False
        _mouse(0x0001, 1, 1)
        _mouse(0x0001, -1, -1)
        time.sleep(0.05)
        _mouse(0x0002)
        time.sleep(0.09)
        _mouse(0x0004)
        time.sleep(0.05)

    def screenshot(self):
        t0 = time.time()
        try:
            return self._screenshot()
        finally:
            PERF["shot"] += 1
            PERF["shot_s"] += time.time() - t0

    def _screenshot(self):
        # v396: is the game window still there? When the game closed in the middle of a round the bot went on
        # photographing the place where it had been - the desktop - for minutes ('screen not recognised', blind
        # X / BACK presses) until the next task noticed. refresh() finds the new window or says 'closed' now.
        if not user32.IsWindow(self.hwnd):
            self.refresh()
        # NOTE: UnityCrashHandler64.exe runs from game start (it is dormant, not a sign of a
        # crash), so it cannot be used as a frozen-client test. A black frame is the reliable one.
        frame = window_capture(self)                  # v360: the game window itself, even under other windows
        if frame is not None:
            return frame
        img = ImageGrab.grab(bbox=(self.x, self.y, self.x + self.w, self.y + self.h), all_screens=True)
        frame = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        # v156: a crashed or off-screen game window grabs a pure black picture. The bot used to
        # keep clicking on it for minutes ("screen not recognised", failed scans). Put the window
        # back on screen and try once; if it stays black, say so instead of guessing.
        if float(frame.mean()) < 8:
            keep_on_screen(self.hwnd)
            activate(self.hwnd)
            time.sleep(0.6)
            img = ImageGrab.grab(bbox=(self.x, self.y, self.x + self.w, self.y + self.h), all_screens=True)
            frame = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            if float(frame.mean()) < 8:
                log("  ! the game window shows a black picture - it is off-screen or has crashed")
                raise RuntimeError("game window is black (off-screen or crashed)")
            log("  the game window was off-screen - moved it back and continued")
        return frame

    # ---------- templates ----------
    def save_template_around(self, name, rx, ry, size=0.045):
        """Cut a square around a relative point and save it as a template."""
        img = self.screenshot()
        half = int(size * self.w / 2)
        cx, cy = int(rx * self.w), int(ry * self.h)
        x1, y1 = max(cx - half, 0), max(cy - half, 0)
        x2, y2 = min(cx + half, self.w), min(cy + half, self.h)
        cv2.imwrite(os.path.join(TEMPL_DIR, name + ".png"), img[y1:y2, x1:x2])
        meta = load_json(os.path.join(TEMPL_DIR, "meta.json"), {})
        meta[name] = {"width": self.w}
        save_json(os.path.join(TEMPL_DIR, "meta.json"), meta)
        forget_templates(name)

    def _match_at(self, img, tpl0, sc, thr=None, name=None):
        tpl = tpl0 if abs(sc - 1) < 0.02 else cv2.resize(tpl0, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
        if tpl.shape[0] < 8 or tpl.shape[1] < 8 or tpl.shape[0] > img.shape[0] or tpl.shape[1] > img.shape[1]:
            return None
        bk = (name, round(float(thr), 2)) if thr is not None else None
        if thr is not None and VISION["fast"] and name not in _FAST_OFF and _fast_worth(bk):
            r = _fast_match(img, tpl, thr)                   # v396: grey search first, colour only where it may be
            _FAST_BAIL[bk] = 0 if r is not None else _FAST_BAIL.get(bk, 0) + 1
            if r is not None:
                if r[0] < thr and _shadow_due(name):         # now and then the old full colour search checks it
                    ex = _exact_match(img, tpl)
                    VISION["checks"] += 1
                    if ex[0] >= thr:
                        _fast_wrong(name, f"colour {ex[0]:.2f} at size {sc:.2f}, the grey search saw nothing")
                        return ex
                return r
        return _exact_match(img, tpl)

    def find_image(self, name, threshold=0.80, find_all=False, img=None):
        """Return list of (rx, ry) centres where the template matches.
        Looks in templates/ (your recordings) then builtin_templates/ (smart activities).
        Tries a few sizes around the expected scale, so small window-size changes still match."""
        t_find = time.time()
        try:
            return self._find_image(name, threshold, find_all, img)
        finally:
            dt = time.time() - t_find
            PERF["find"] += 1
            PERF["find_s"] += dt
            if dt * 1000 > PERF["worst_ms"]:
                PERF["worst_ms"], PERF["worst"] = int(dt * 1000), name

    def _find_image(self, name, threshold=0.80, find_all=False, img=None):
        tc = _template(name)                                 # v390: picture + its window width kept in memory
        if tc is None:
            log(f"  ! template missing: {name}")
            return []
        tpl0, tsize = tc[4], tc[3]
        if tpl0 is None:
            if name not in _TPL_BAD:
                _TPL_BAD.add(name)
                log(f"  ! template '{name}' cannot be read as a picture ({tc[0]})")
            return []
        _fast_load()
        img = self.screenshot() if img is None else img
        mk = (name, float(threshold), bool(find_all), tsize, self.w, self.h)
        if _memo_frame(img):                                 # v396: the very same screen was searched for this
            hit = _MEMO["res"].get(mk)                       # picture a moment ago - same pixels, same answer
            if hit is not None:
                VISION["memo"] += 1
                return list(hit)
        out = self._search(name, tpl0, tsize, _template_meta(tc[1]), threshold, find_all, img)
        _MEMO["res"][mk] = list(out)
        return out

    def _search(self, name, tpl0, tsize, meta, threshold, find_all, img):
        base = self.w / meta.get(name, {}).get("width", self.w)
        # v254: scales learned for this window size (pictures recorded on the old 4:3 window are ~0.75 smaller now)
        key = f"{self.w}x{self.h}"
        learned = _scale_table().get(key, {})
        scales = []
        if name in learned:
            scales.append(learned[name])
        scales += [base * f for f in (1.0, 0.92, 1.08, 0.85, 1.17)]
        med = _median_ratio(learned)
        if med and name not in learned:
            scales += [base * med, base * med * 0.95, base * med * 1.05]
        best = None
        seen = set()
        for sc in scales:
            if round(sc, 3) in seen:
                continue
            seen.add(round(sc, 3))
            r = self._match_at(img, tpl0, sc, threshold, name)
            if r and (best is None or r[0] > best[0]):
                best = r + (sc,)
            if r and r[0] >= 0.9:
                break
        if (best is None or best[0] < threshold) and name not in learned and _wide_due(key, name, tsize):
            # The 'any size' search. v396: it only counts - and is only learned - when the match is solid: score
            # >= 0.86 and the scaled picture at least 14 px on its short side. Before, any score >= the caller's
            # threshold counted and >= 0.82 was learned at any size: pictures shrunk to 9-12 px 'matched' corners
            # and dots all over the screen (btn_back at 0.55 and 0.65, hud_space_city at 0.65, canyon_skip_off at
            # 0.55 on both servers) and the learned size then gave false finds for ever - a BACK arrow that was
            # not there got pressed, a 'plain view' was seen behind an open window.
            need = max(threshold, LEARN_MIN_SCORE)
            wide = None
            for i in range(16):
                sc = base * (0.55 + 0.05 * i)
                if round(sc, 3) in seen or min(tpl0.shape[:2]) * sc < LEARN_MIN_SIDE:
                    continue
                r = self._match_at(img, tpl0, sc, need, name)
                if r and (wide is None or r[0] > wide[0]):
                    wide = r + (sc,)
            if wide and wide[0] >= need:
                best = wide
                _learn_scale(key, name, best[3], base)
                log(f"  vision: '{name}' learned at scale {best[3]:.2f} for {key} (score {best[0]:.2f})")
        if best is None or best[0] < threshold:
            return []
        best = best[:3]
        _, res, (th, tw) = best
        hits = []
        if not find_all:
            _, _, _, loc = cv2.minMaxLoc(res)
            hits.append(loc)
        else:
            ys, xs = np.where(res >= threshold)
            for x, y in sorted(zip(xs, ys), key=lambda p: -res[p[1], p[0]]):
                if all(abs(x - hx) > tw // 2 or abs(y - hy) > th // 2 for hx, hy in hits):
                    hits.append((x, y))
        return [((x + tw / 2) / self.w, (y + th / 2) / self.h) for x, y in hits]


# v396: the same screenshot (or a new one with exactly the same pixels - a window that does not move) is often
# searched for the same picture several times within seconds. The answer is kept for 8 seconds.
MEMO_TTL = 8.0
_MEMO = {"img": None, "fp": None, "t": 0.0, "res": {}}


def _memo_frame(img):
    """True when the kept answers belong to exactly this screen picture; otherwise starts a new set for it."""
    m = _MEMO
    now = time.time()
    try:
        fp = hash(img[::17, ::19].tobytes())
        if m["img"] is not None and 0 <= now - m["t"] <= MEMO_TTL and img.shape == m["img"].shape and fp == m["fp"]:
            if img is m["img"] or np.array_equal(img, m["img"]):
                m["img"] = img
                return True
        m["img"], m["fp"], m["t"], m["res"] = img, fp, now, {}
    except Exception:
        m["img"], m["res"] = None, {}
    return False


def match_best(img, tpl, thr):
    """(best colour score, (x, y) of its top-left corner) of one picture in one size - fast search when it
    is suited, else the full colour search. Scores below thr may come back as -1 (they were not needed)."""
    r = _fast_match(img, tpl, thr) if VISION["fast"] else None
    if r is None:
        r = _exact_match(img, tpl)
    _, mx, _, loc = cv2.minMaxLoc(r[1])
    return float(mx), loc


_SCALES = {"data": None, "t": 0.0}
SCALE_FILE = os.path.join(BASE, "vision_scales.json")
LEARN_MIN_SCORE = 0.86        # v396: a size found by the 'any size' search must score this ...
LEARN_MIN_SIDE = 14           # ... with the scaled picture at least this many pixels on its short side
SCALES_RULES = 2              # v396: sizes learned under the old loose rule are thrown away once (marker file)

# ---------------- v396: fast picture search ----------------
# One colour search of the whole screen cost 25-90 ms and a picture that is NOT on the screen needed 5-8 of them
# (one per size) - the bot spent most of its working time, and most of the server's CPU, inside them.
# Now: 1. a grey search of the whole screen (about 8 times cheaper); 2. the old colour search only on the small
# patches where grey came near the threshold. The colour scores there are the same numbers the full search gives,
# so every decision made from them (found / not found, where, which size, what is learned) stays what it was.
# Safety nets: pictures that are tiny or flat in grey keep the full colour search; when grey 'sees' the picture in
# too many places the full colour search runs; and now and then a 'not found' is checked by the full colour search -
# a picture that fails this check goes back to the full search for good (vision_fast.json, status.json -> perf).
# local_config.json {"VISION": "exact"} switches the fast search off.
VISION = {"fast": True, "fast_n": 0, "exact_n": 0, "verify_n": 0, "checks": 0, "wrong": 0, "memo": 0}
FAST_MARGIN = 0.15            # grey may score this much below the colour threshold and is still looked at in colour
#                               (largest gap measured on real frames: 0.09, on a gold-coloured icon)
FAST_PAD = 4                  # pixels around every grey candidate that get their colour score
FAST_MAX_PATCHES = 24         # more candidates than this: grey is not selective here - full colour search
FAST_MAX_SHARE = 0.02         # ... or when more than 2% of all places pass the grey test
FAST_MIN_SIDE = 12            # smaller pictures: full colour search (grey is unreliable on a handful of pixels)
FAST_MIN_STD = 6.0            # pictures that are flat in grey: full colour search
FAST_FILE = os.path.join(BASE, "vision_fast.json")
_FAST_OFF = {}                # picture name -> why it went back to the full colour search
_FAST_OK = {}                 # picture name -> checks it has passed (kept on the disk)
_FAST_SEEN = {}               # picture name -> 'not found' answers so far in this run (for the check rhythm)
_FAST_STATE = {"loaded": False, "dirty": False, "saved": 0.0}
_GREY = [None, None, None]    # id of the screen picture, fingerprint, its grey version


def _grey(img):
    """Grey version of a screen picture, made once per picture (the same screenshot is searched many times)."""
    fp = (img.shape, hash(img[::17, ::19].tobytes()))
    if _GREY[0] == id(img) and _GREY[1] == fp:
        return _GREY[2]
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _GREY[0], _GREY[1], _GREY[2] = id(img), fp, g
    return g


def _exact_match(img, tpl):
    """The full colour search (what every search was before v396)."""
    t0 = time.time()
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    t1 = time.time()
    PERF["match"] += 1
    PERF["match_s"] += t1 - t0
    VISION["exact_n"] += 1
    VISION_BEAT[0] += 1
    VISION_BEAT[1] = t1
    return (float(res.max()), res, tpl.shape[:2])


def _fast_match(img, tpl, thr):
    """Same answer as _exact_match for every place that can reach `thr`, at a fraction of the cost: the returned
    map holds the true colour score wherever the grey search came within FAST_MARGIN of thr and -1 elsewhere.
    None = this picture / screen is not suited (the caller runs the full colour search)."""
    try:
        return _fast_match_inner(img, tpl, thr)
    except Exception:                                        # anything unexpected: the full colour search decides
        return None


def _fast_match_inner(img, tpl, thr):
    th, tw = tpl.shape[:2]
    if img.ndim != 3 or tpl.ndim != 3 or img.shape[2] != 3 or tpl.shape[2] != 3 or min(th, tw) < FAST_MIN_SIDE:
        return None
    tg = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
    if float(tg.std()) < FAST_MIN_STD:
        return None
    t0 = time.time()
    rg = cv2.matchTemplate(_grey(img), tg, cv2.TM_CCOEFF_NORMED)
    mask = rg >= (thr - FAST_MARGIN)
    n = int(np.count_nonzero(mask))
    res = np.full(rg.shape, -1.0, np.float32)
    best = -1.0
    if n:
        if n > FAST_MAX_SHARE * mask.size:
            return None
        k = 2 * FAST_PAD + 1
        cnt, _lab, stats, _cen = cv2.connectedComponentsWithStats(
            cv2.dilate(mask.astype(np.uint8), np.ones((k, k), np.uint8)), connectivity=8)
        if cnt - 1 > FAST_MAX_PATCHES:
            return None
        for i in range(1, cnt):
            x, y, w, h = (int(v) for v in stats[i][:4])
            x1, y1 = x + w, y + h                             # places x..x1-1, y..y1-1 of the score map
            rc = cv2.matchTemplate(img[y:y1 - 1 + th, x:x1 - 1 + tw], tpl, cv2.TM_CCOEFF_NORMED)
            res[y:y1, x:x1] = rc
            VISION["verify_n"] += 1
        best = float(res.max())
    t1 = time.time()
    PERF["match"] += 1
    PERF["match_s"] += t1 - t0
    VISION["fast_n"] += 1
    VISION_BEAT[0] += 1
    VISION_BEAT[1] = t1
    return (best, res, (th, tw))


def _fast_load():
    if not _FAST_STATE["loaded"]:
        _FAST_STATE["loaded"] = True
        try:
            import server_config
            if str(server_config.get("VISION", "fast") or "fast").lower() in ("exact", "classic", "off", "slow"):
                VISION["fast"] = False
        except Exception:
            pass
        d = load_json(FAST_FILE, {})
        if isinstance(d, dict):
            if isinstance(d.get("off"), dict):
                _FAST_OFF.update({str(k): str(v)[:160] for k, v in list(d["off"].items())[:300]})
            if isinstance(d.get("ok"), dict):
                _FAST_OK.update({str(k): int(v) for k, v in list(d["ok"].items())[:600]
                                 if isinstance(v, (int, float))})


def _fast_save(force=False):
    st = _FAST_STATE
    if st["dirty"] and (force or time.time() - st["saved"] > 120):
        st["dirty"], st["saved"] = False, time.time()
        try:
            save_json(FAST_FILE, {"off": _FAST_OFF, "ok": _FAST_OK})
        except Exception:
            pass


_FAST_BAIL = {}               # (picture, threshold) -> grey searches in a row that could not decide
_FAST_SKIP = {}               # (picture, threshold) -> full colour searches still to do before grey is tried again


def _fast_worth(key):
    """v401: for some pictures at a low threshold (queue_btn at 0.55) the grey search 'sees' the picture all over
    the screen and the full colour search has to run anyway - the grey search was only extra work. After 3 such
    searches in a row the next 150 searches of that picture go straight to the full colour search."""
    left = _FAST_SKIP.get(key, 0)
    if left > 0:
        _FAST_SKIP[key] = left - 1
        return False
    if _FAST_BAIL.get(key, 0) >= 3:
        _FAST_BAIL[key] = 0
        _FAST_SKIP[key] = 150
        return False
    return True


def _shadow_due(name):
    """Check rhythm per picture: every 11th 'not found' answer until it has passed 6 checks (remembered on the
    disk), then every 97th - prime numbers, so the check walks through all the sizes of a picture instead of
    always landing on the same one."""
    c = _FAST_SEEN.get(name, 0) + 1
    _FAST_SEEN[name] = c
    if c % (11 if _FAST_OK.get(name, 0) < 6 else 97):
        return False
    _FAST_OK[name] = _FAST_OK.get(name, 0) + 1               # counted here; _fast_wrong() takes the picture out
    _FAST_STATE["dirty"] = True
    return True


def _fast_wrong(name, why):
    """The grey search missed a picture the colour search finds: this picture keeps the full colour search."""
    VISION["wrong"] += 1
    if name is None or name in _FAST_OFF:
        return
    _FAST_OFF[name] = why[:160]
    _FAST_OK.pop(name, None)
    _FAST_STATE["dirty"] = True
    log(f"  vision: the fast search missed '{name}' ({why}) - this picture keeps the full colour search")
    _fast_save(force=True)


def match_report(game, name, img=None):
    """v396, for a picture a task could NOT find: (best colour score, size, x, y, text) over all its sizes, by
    the full colour search. One line in the log / failure record then tells 'nearly there' (the button looks a
    little different now, or the threshold is a hair too high) from 'not on this screen at all'. About one
    second of work - only called for failures."""
    try:
        tc = _template(name)
        if tc is None or tc[4] is None:
            return (0.0, 0.0, 0.0, 0.0, "no such picture")
        img = game.screenshot() if img is None else img
        base = game.w / _template_meta(tc[1]).get(name, {}).get("width", game.w)
        best, seen = None, set()
        for sc in [base * f for f in (1.0, 0.92, 1.08, 0.85, 1.17)] + [base * (0.55 + 0.05 * i) for i in range(16)]:
            if round(sc, 3) in seen:
                continue
            seen.add(round(sc, 3))
            tpl = tc[4] if abs(sc - 1) < 0.02 else cv2.resize(tc[4], None, fx=sc, fy=sc,
                                                              interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
            th, tw = tpl.shape[:2]
            if th < 8 or tw < 8 or th > img.shape[0] or tw > img.shape[1]:
                continue
            _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED))
            if best is None or mx > best[0]:
                best = (float(mx), sc, (loc[0] + tw / 2) / img.shape[1], (loc[1] + th / 2) / img.shape[0], min(th, tw))
        if best is None:
            return (0.0, 0.0, 0.0, 0.0, "the picture does not fit this screen")
        kind = ("nearly there" if best[0] >= 0.70 and best[4] >= LEARN_MIN_SIDE else "not on this screen")
        return best[:4] + (f"best match {best[0]:.2f} at size {best[1]:.2f} near {best[2]:.3f},{best[3]:.3f} - {kind}",)
    except Exception as e:
        return (0.0, 0.0, 0.0, 0.0, f"no report ({e!r})")


def vision_snapshot():
    v = VISION
    _fast_save()
    return {"fast": v["fast"], "fast_searches": v["fast_n"], "colour_searches": v["exact_n"], "patches": v["verify_n"],
            "checks": v["checks"], "wrong": v["wrong"], "same_screen": v["memo"], "full_colour_only": sorted(_FAST_OFF)[:30]}


# v390: pictures and their meta.json were read from the disk on EVERY search (two file checks, a PNG decode and a
# JSON parse each time). They are kept in memory now and looked at again only when the file changes.
_TPL = {}            # name -> [path, folder, mtime, size, picture, checked at]
_TPL_META = {}       # folder -> [mtime, data, checked at]
_TPL_BAD = set()
TPL_RECHECK = 2.0    # seconds between two looks at the file's date


def _template(name):
    now = time.time()
    c = _TPL.get(name)
    if c and now - c[5] < TPL_RECHECK:
        return c
    path, folder = os.path.join(TEMPL_DIR, name + ".png"), TEMPL_DIR
    try:
        st = os.stat(path)
    except OSError:
        path, folder = os.path.join(BUILTIN_DIR, name + ".png"), BUILTIN_DIR
        try:
            st = os.stat(path)
        except OSError:
            _TPL.pop(name, None)
            return None
    if c and c[0] == path and c[2] == st.st_mtime and c[3] == st.st_size:
        c[5] = now
        return c
    c = [path, folder, st.st_mtime, st.st_size, cv2.imread(path), now]
    _TPL[name] = c
    _TPL_BAD.discard(name)
    m = _TPL_META.get(folder)
    if m:
        m[2] = 0.0                                           # a picture changed: look at its meta.json again too
    return c


def _template_meta(folder):
    now = time.time()
    m = _TPL_META.get(folder)
    if m and now - m[2] < TPL_RECHECK:
        return m[1]
    path = os.path.join(folder, "meta.json")
    try:
        mt = os.stat(path).st_mtime
    except OSError:
        mt = 0.0
    if m and m[0] == mt:
        m[2] = now
        return m[1]
    data = load_json(path, {}) if mt else {}
    _TPL_META[folder] = [mt, data if isinstance(data, dict) else {}, now]
    return _TPL_META[folder][1]


def forget_templates(name=None):
    """Drop the pictures kept in memory (one name or all) - called after a picture is recorded or re-learned."""
    if name is None:
        _TPL.clear()
    else:
        _TPL.pop(name, None)
    _TPL_META.clear()
    _MEMO["res"] = {}


# v390: the 'any size' search (16 extra sizes) ran for every picture that was not on the screen, again every
# 10 minutes and again after every restart (the list was only in memory): on a busy server the first look at the
# screen after a start took longer than the 10-minute watchdog, the bot restarted and began again. The list is kept
# on the disk now and a picture gets its wide search every 2 hours (at once when its file is new or changed -
# 'changed' is the file SIZE: an update rewrites every picture, so the file date says nothing).
WIDE_EVERY = 7200             # with the fast search (v396) one wide search costs ~0.1 s: _wide_every() says 10 min
WIDE_FILE = os.path.join(BASE, "vision_wide.json")
_WIDE = {"data": None, "saved": 0.0, "dirty": False}


def _wide_data():
    if _WIDE["data"] is None:
        d = load_json(WIDE_FILE, {})
        _WIDE["data"] = d if isinstance(d, dict) else {}
    return _WIDE["data"]


def wide_reset(key, name):
    """Allow the wide search for this picture at once (dashboard 'vision_scan')."""
    _wide_data().pop(f"{key}|{name}", None)


def wide_flush(force=False):
    """Write the list when something is waiting (called with every status write)."""
    w = _WIDE
    if w["data"] is not None and w["dirty"] and (force or time.time() - w["saved"] > 5):
        w["saved"], w["dirty"] = time.time(), False
        try:
            save_json(WIDE_FILE, w["data"])
        except Exception:
            pass


def _wide_every(name):
    """Seconds between two 'any size' searches of one picture: 10 minutes while the fast search does them (a
    picture whose real size was not on the screen the first time is not missed for 2 hours), 2 hours when they
    cost a full colour search each."""
    return 600 if VISION["fast"] and name not in _FAST_OFF else WIDE_EVERY


def _wide_due(key, name, size=0):
    data = _wide_data()
    now = time.time()
    k = f"{key}|{name}"
    e = data.get(k)
    if isinstance(e, list) and len(e) == 2 and e[1] == size and 0 <= now - e[0] < _wide_every(name):
        return False
    data[k] = [int(now), size]                               # int(): never a moment in the future
    _WIDE["dirty"] = True
    wide_flush()                                             # a few writes during the first look, then rarely
    return True


def _scales_clean_once():
    """v396: the sizes learned so far came from the loose rule and several are false (see _search). Forget them
    once - the right ones are found again within minutes by the stricter 'any size' search - and let that search
    run again for every picture."""
    mark = os.path.join(BASE, f"vision_rules_v{SCALES_RULES}.txt")
    if os.path.exists(mark):
        return
    try:
        old = load_json(SCALE_FILE, {}) or {}
        n = sum(len([k for k in v if not str(k).startswith("_")]) for v in old.values() if isinstance(v, dict))
        with open(mark, "w", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} forgot {n} learned sizes: "
                    + json.dumps({k: {a: b for a, b in v.items() if not str(a).startswith('_')}
                                  for k, v in old.items() if isinstance(v, dict)})[:4000] + "\n")
        if n:
            save_json(SCALE_FILE, {})
            log(f"  vision: {n} picture sizes learned under the old loose rule were forgotten (several were false) "
                "- they are learned again under the strict rule")
        _WIDE["data"], _WIDE["dirty"] = {}, True
        wide_flush(force=True)
    except Exception:
        pass


def _scale_table():
    if _SCALES["data"] is None or time.time() - _SCALES["t"] > 300:
        if _SCALES["data"] is None:
            _scales_clean_once()
        _SCALES["data"] = load_json(SCALE_FILE, {}) or {}
        _SCALES["t"] = time.time()
    return _SCALES["data"]


def _median_ratio(learned):
    r = sorted(v.get("ratio") for v in learned.get("_ratios", {}).values() if isinstance(v, dict) and v.get("ratio")) \
        if isinstance(learned.get("_ratios"), dict) else []
    return r[len(r) // 2] if len(r) >= 3 else None


def _learn_scale(key, name, scale, base):
    t = _scale_table()
    d = t.setdefault(key, {})
    d[name] = round(scale, 4)
    d.setdefault("_ratios", {})[name] = {"ratio": round(scale / base, 4) if base else 1.0}
    try:
        save_json(SCALE_FILE, t)
    except Exception:
        pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    """Write JSON atomically, with retries.

    v148: Google Drive / antivirus on this VPS sometimes hold a file for a moment; the plain
    open(...,"w") then raised PermissionError and killed the character rotation. Writing to a
    temporary file and replacing it means a reader never sees half a file, and a retry rides
    over the short lock.
    """
    text = json.dumps(data, ensure_ascii=False, indent=2)
    tmp = path + ".tmp"
    last = None
    for attempt in range(5):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
            return True
        except OSError as e:                     # PermissionError / sharing violation
            last = e
            time.sleep(0.4 * (attempt + 1))
            try:
                os.remove(tmp)
            except Exception:
                pass
    log(f"  ! could not save {os.path.basename(path)}: {last!r}")
    return False


_COVER_SEEN = {"at": 0.0}


def cover_check(g=None):
    """v488/v490: 2 Dec, vps-04: Chrome (a Facebook log-in page) lay in front of the game; every activity saw
    Chrome, found nothing it knew and reported 'screen not recognised' / 'profile did not open'. When the window
    in front belongs to another program the game is lifted once; if it stays covered the round stops as
    'game covered' (the bot waits 2 min, one owner note an hour). Nothing is clicked or typed in that window."""
    try:
        cur = CURRENT_GAME[0] or g
        hw = getattr(cur, "hwnd", 0)
        fg = foreground_window()
        if not hw or not fg or _same_owner(fg, hw):
            return
        name = _win_name(fg) or "?"
        if time.time() - _COVER_SEEN["at"] > 60:
            _COVER_SEEN["at"] = time.time()
            log(f"  ! another program is in front of the game ({name}) - lifting the game")
        _lift(hw); time.sleep(1.0)
        fg = foreground_window()
        if fg and not _same_owner(fg, hw):
            raise GameCovered(f"the game window is covered by another window ({name}) and could not be "
                              "brought to the front")
    except GameCovered:
        raise
    except Exception:
        pass
