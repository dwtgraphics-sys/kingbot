# -*- coding: utf-8 -*-
"""Shared helpers: find the game window, screenshots, clicks, image search."""
import ctypes, json, os, time, datetime, random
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


def _log_line(msg):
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
                pyautogui.press("esc")           # ESC cancels a dialog; press_key() would recurse here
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
    if g.find_image("btn_x", 0.85, img=img) or g.find_image("btn_x2", 0.85, img=img) or profile_panel_open(img):
        return False
    return any(g.find_image(n, t, img=img) for n, t in (("space_on_map", 0.75), ("space_on_city", 0.75),
                                                          ("city_build_icon", 0.8), ("map_search_icon", 0.8),
                                                          ("hud_space_city", 0.85), ("hud_space_map", 0.85)))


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
        if cf and not confirm_alone(img, *cf[0]):        # v322: a two-button dialog - maybe "Exit the game?"
            log(f"  ! a CONFIRM button off-centre at {cf[0][0]:.3f},{cf[0][1]:.3f} (two-button dialog, maybe "
                "'Exit the game?') - not pressing it")
            cf = None
        if cf:
            log("  ! a reward card was open - pressing CONFIRM")
            g._click_absolute(*cf[0]); time.sleep(2.5)
            continue
        cts = g.find_image("click_to_start", 0.8, img=img)
        xb = g.find_image("btn_x", 0.85, img=img) or g.find_image("btn_x2", 0.85, img=img)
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
                                    g.find_image("hud_space_map", 0.85, img=img)):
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
        if xb:
            log("  ! a window was left open - pressing X")
            g._click_absolute(*xb[0])
        elif back:
            log("  ! a window was left open - pressing BACK")
            g._click_absolute(*back[0])
        else:
            # v171: a click on the start banner (and then the middle) also continues the title screen
            if i == 0:
                try:
                    g.click_rel(0.5, 0.885); time.sleep(2)
                    g.click_rel(0.5, 0.5); time.sleep(4)
                except Exception:
                    pass
            # v148: neither X nor BACK matched. The icons checked above prove this is not the plain
            # view, so ESC closes a window here instead of asking to quit.
            if i == 0:
                # v296: no ESC any more - on this game ESC on the plain view opens "Exit the game?" and a
                # second ESC / CONFIRM closed the game 5 times in an hour. Wait once and look again instead.
                log("  ! screen not recognised (no X / BACK found) - waiting 3 s and looking again (no ESC)")
                time.sleep(3)
                continue
            log("  ! screen not recognised (no X / BACK found) - leaving it as it is")
            return False
        time.sleep(2)
    return False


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
            if not self.hwnd:
                raise RuntimeError("Game window closed")
        keep_on_screen(self.hwnd)
        ensure_game_size(self.hwnd)
        self.x, self.y, self.w, self.h = client_rect(self.hwnd)

    def focus(self):
        hide_launcher(self.hwnd)                         # v323: never work on the launcher's picture
        activate(self.hwnd)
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

    def _match_at(self, img, tpl0, sc):
        tpl = tpl0 if abs(sc - 1) < 0.02 else cv2.resize(tpl0, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
        if tpl.shape[0] < 8 or tpl.shape[1] < 8 or tpl.shape[0] > img.shape[0] or tpl.shape[1] > img.shape[1]:
            return None
        t0 = time.time()
        res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        t1 = time.time()
        PERF["match"] += 1
        PERF["match_s"] += t1 - t0
        VISION_BEAT[0] += 1
        VISION_BEAT[1] = t1
        return (float(res.max()), res, tpl.shape[:2])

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
        base = self.w / _template_meta(tc[1]).get(name, {}).get("width", self.w)
        img = self.screenshot() if img is None else img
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
            r = self._match_at(img, tpl0, sc)
            if r and (best is None or r[0] > best[0]):
                best = r + (sc,)
            if r and r[0] >= 0.9:
                break
        if (best is None or best[0] < threshold) and name not in learned and _wide_due(key, name, tsize):
            for i in range(16):
                sc = base * (0.55 + 0.05 * i)
                if round(sc, 3) in seen:
                    continue
                r = self._match_at(img, tpl0, sc)
                if r and (best is None or r[0] > best[0]):
                    best = r + (sc,)
            if best and best[0] >= max(threshold, 0.82):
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


_SCALES = {"data": None, "t": 0.0}
SCALE_FILE = os.path.join(BASE, "vision_scales.json")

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


# v390: the 'any size' search (16 extra sizes) ran for every picture that was not on the screen, again every
# 10 minutes and again after every restart (the list was only in memory): on a busy server the first look at the
# screen after a start took longer than the 10-minute watchdog, the bot restarted and began again. The list is kept
# on the disk now and a picture gets its wide search every 2 hours (at once when its file is new or changed -
# 'changed' is the file SIZE: an update rewrites every picture, so the file date says nothing).
WIDE_EVERY = 7200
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


def _wide_due(key, name, size=0):
    data = _wide_data()
    now = time.time()
    k = f"{key}|{name}"
    e = data.get(k)
    if isinstance(e, list) and len(e) == 2 and e[1] == size and 0 <= now - e[0] < WIDE_EVERY:
        return False
    data[k] = [int(now), size]                               # int(): never a moment in the future
    _WIDE["dirty"] = True
    wide_flush()                                             # a few writes during the first look, then rarely
    return True


def _scale_table():
    if _SCALES["data"] is None or time.time() - _SCALES["t"] > 300:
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
