# -*- coding: utf-8 -*-
"""
v262 / LOGIN-01: first login of a new game account from the dashboard (verification-code login).

When the game has never been signed in, Rise of Kingdoms opens a small "Log In" window (owned by
limpcbrowserex.exe, title "Rise of Kingdoms"): tabs "Verification Code Login" / "Password Login",
an email box, a verification-code box with "Get Code", the "I have read and agreed ..." circle,
START and Guest Login.

The bot clicks NOTHING in that window by itself. It reports `city.game_login.stage = "need_email"`, the
dashboard opens a form, and the customer sends:
  1. action game_login_email {email}            -> the bot types the email and presses Get Code
  2. action game_login_code  {code, agree:true} -> the bot types the code, ticks the agreement circle
                                                   (only when the customer ticked it in the form) and
                                                   presses START.
Rules: everything is found by its text (Windows OCR), never by a guessed position; Guest Login,
Password Login and anything about deleting / unbinding is never pressed; the email and the code are never
written to the log, the status or a saved picture (the OCR scratch pictures are deleted at once).
"""
import os, re, time, ctypes
from ctypes import wintypes

import common
from common import log, user32, client_rect, activate, BASE

LOGIN_PROC = "limpcbrowserex.exe"
STATE = {"stage": "", "detail": "", "at": "", "email_hint": ""}
_CACHE = {"t": 0.0, "hwnd": None}
NEVER = ("guest", "password login", "delete", "unbind", "remove", "erase", "facebook", "apple", "google")


# ------------------------------------------------------------------ status
def _iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "game_login_state.json")
_T0 = [time.time()]


def stage_age_start():
    """time.time() when the current stage was set (survives a restart)."""
    return _T0[0]


def set_stage(stage, detail=""):
    STATE.update(stage=stage, detail=str(detail or "")[:160], at=_iso())
    _T0[0] = time.time()
    try:
        import control
        control.CITY["game_login"] = dict(STATE)
    except Exception:
        pass
    try:                                                     # v326: keep the stage over a bot restart, so the
        import json as _j                                    # dashboard does not jump back to the email step
        with open(_STATE_FILE, "w", encoding="utf-8") as f:  # while the code is on its way (no email/code saved)
            _j.dump(dict(STATE, t=_T0[0]), f)
    except Exception:
        pass


def _restore():
    try:
        import json as _j
        d = _j.load(open(_STATE_FILE, encoding="utf-8"))
        if d.get("stage") in ("sending_code", "code_sent", "logging_in") and time.time() - float(d.get("t", 0)) < 15 * 60:
            STATE.update({k: d.get(k, "") for k in ("stage", "detail", "at", "email_hint")})
            _T0[0] = float(d["t"])
            import control
            control.CITY["game_login"] = dict(STATE)
    except Exception:
        pass


def clear():
    STATE.update(stage="", detail="", at="", email_hint="")
    try:
        os.remove(_STATE_FILE)
    except Exception:
        pass
    try:
        import control
        control.CITY.pop("game_login", None)
    except Exception:
        pass


def mask_email(e):
    e = str(e or "")
    if "@" not in e:
        return "***"
    u, d = e.split("@", 1)
    return (u[:1] + "***@" + d[:1] + "***") if u else "***"


# ------------------------------------------------------------------ the login window
def _exe_of(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).lower()
    finally:
        k.CloseHandle(h)
    return ""


def find_login_window(max_age=20):
    """hwnd of the visible Log In window, or None. Cached for max_age seconds (EnumWindows is cheap,
    but this runs in every idle tick)."""
    if time.time() - _CACHE["t"] < max_age and (_CACHE["hwnd"] is None or user32.IsWindow(_CACHE["hwnd"])):
        return _CACHE["hwnd"]
    found = []
    Enum = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w < 250 or h < 200:
            return True
        if _exe_of(hwnd) == LOGIN_PROC:
            found.append((w * h, hwnd))
        return True

    try:
        user32.EnumWindows(Enum(cb), 0)
    except Exception as e:
        log(f"  ! game_login: window scan failed: {e!r}")
    found.sort(reverse=True)
    _CACHE.update(t=time.time(), hwnd=found[0][1] if found else None)
    return _CACHE["hwnd"]


BROWSER_EXES = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "iexplore.exe")


def _candidates():
    """Every visible window that could hold the Log In form: windows of limpcbrowserex.exe and non-Unity windows
    titled 'Rise of Kingdoms' (v265: the biggest limpcbrowserex window was a 946x532 host, not the form)."""
    out = []
    Enum = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if r.right - r.left < 250 or r.bottom - r.top < 200:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = common.window_class(hwnd)
        exe = _exe_of(hwnd)
        if exe in BROWSER_EXES:                             # v541: a Chrome tab titled "Rise of Kingdoms" (the game's
            return True                                     # Facebook page) was read as the account window on 4 Dec
        if exe == LOGIN_PROC or ("rise of kingdoms" in buf.value.lower() and cls != "UnityWndClass"):
            out.append(hwnd)
        return True

    user32.EnumWindows(Enum(cb), 0)
    return out


LOGIN_WORDS = ("log in", "verification code", "enter your email", "get code", "guest login")


COVER_EXES = ("claude.exe",)        # v276: the Claude desktop app window sat on top of the Log In form


def _minimize_covers():
    """Minimise windows that are known to cover the game (the Claude desktop app). Nothing else is touched."""
    n = 0
    Enum = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        nonlocal n
        try:
            if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd) and _exe_of(hwnd) in COVER_EXES:
                user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                user32.ShowWindow(hwnd, 6)                                   # SW_MINIMIZE
                n += 1
        except Exception:
            pass
        return True

    user32.EnumWindows(Enum(cb), 0)
    if n:
        log(f"  game login: minimised {n} window(s) of the Claude app that covered the game")
        time.sleep(0.8)
    return n


class LoginWin:
    """The area the Log In form is drawn in. Each candidate window is read by OCR and the one that shows the
    form wins; if none does, the whole screen is used (clicks are then in screen pixels)."""
    def __init__(self, hwnd):
        _minimize_covers()
        self.hwnd = hwnd
        self.full = False
        best = None
        for h in [hwnd] + [c for c in _candidates() if c != hwnd]:
            self.hwnd = h
            self.refresh()
            try:
                txt = " ".join(b[4].lower() for b in _ocr(self.shot()))
            except Exception:
                txt = ""
            if not any(w in txt for w in LOGIN_WORDS):
                self.pin(False)
            hits = sum(w in txt for w in LOGIN_WORDS)
            log(f"  game login: window {self.w}x{self.h} at {self.x},{self.y} - {hits} login words")
            if hits and (best is None or hits > best[0]):
                best = (hits, h)
        if best:
            self.hwnd = best[1]
            self.refresh()
        else:
            self.full = True
            self.hwnd = hwnd
            self.refresh()
            log(f"  game login: the form was not found in a window - reading the whole screen {self.w}x{self.h}")

    def refresh(self):
        if getattr(self, "full", False):
            self.x, self.y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
            self.w, self.h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
        else:
            self.x, self.y, self.w, self.h = client_rect(self.hwnd)
            common.input_target(self.hwnd)                   # v396: the wheel / drag guard knows this window

    def to_screen(self, rx, ry):
        sx = int(round(self.x + rx * self.w))
        sy = int(round(self.y + ry * self.h))
        return min(self.x + self.w - 1, max(self.x, sx)), min(self.y + self.h - 1, max(self.y, sy))

    def pin(self, on):
        """v274: keep the Log In window always-on-top while the bot fills it (clicks land on what is on top)."""
        try:
            if on:
                if user32.IsIconic(self.hwnd):
                    user32.ShowWindow(self.hwnd, 9)                      # SW_RESTORE
                activate(self.hwnd)
            user32.SetWindowPos(self.hwnd, -1 if on else -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            if on:
                time.sleep(0.3)
        except Exception:
            pass

    def front(self):
        if not self.full:
            activate(self.hwnd)
        time.sleep(0.4)
        self.refresh()

    def shot(self):
        import cv2, numpy as np
        from PIL import ImageGrab
        if not self.full:                                    # v273/v274: the form must be on top of every other window
            self.pin(True)                                   # (a browser / the Claude app covered it)
        self.refresh()
        img = ImageGrab.grab(bbox=(self.x, self.y, self.x + self.w, self.y + self.h), all_screens=True)
        return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

    def click_px(self, px, py):
        """Exact click on a pixel of the window picture (TASK-19: no random offset)."""
        self.front()
        return common.Game._click_absolute(self, px / self.w, py / self.h) is not False

    def scroll(self, clicks):
        import pyautogui
        sx, sy = self.to_screen(0.5, 0.5)
        pyautogui.moveTo(sx, sy)
        pyautogui.scroll(clicks)
        time.sleep(0.8)


def press_in_web_window(words, wait=10, what="account window"):
    """v416: the game's Account button opens the account centre in a window of its own (limpcbrowserex.exe) -
    the bot's game picture never shows it, so 'Sign out' was never found. Look at every such window, press the
    first text that matches `words` (never a NEVER word: delete / unbind / guest ...). Returns the text pressed or
    None. The texts read are logged (e-mail addresses are hidden by the log)."""
    end = time.time() + wait
    seen = ""
    while time.time() < end:
        for h in _candidates():
            w = LoginWin.__new__(LoginWin)
            w.hwnd, w.full = h, False
            try:
                w.refresh()
                boxes = _ocr(w.shot())
                seen = " | ".join(b[4] for b in boxes)[:400]
                b = _find(boxes, words)
                if b:
                    log(f"  {what}: pressing '{b[4]}' in the game's web window {w.w}x{w.h}")
                    w.click_px(*_center(b))
                    time.sleep(2)
                    return b[4]
            except Exception as e:
                seen = f"(not readable: {e!r})"
            finally:
                try:
                    w.pin(False)
                except Exception:
                    pass
        time.sleep(1.5)
    log(f"  {what}: no {'/'.join(words[:3])} in the game's web windows" + (f" - texts: {seen}" if seen else " (no such window)"))
    return None


PHRASES = ("verification code login", "password login", "enter your email address", "enter your verification code",
           "get code", "send code", "resend", "i have read and agreed", "user agreement", "start", "login now", "guest login", "log in")


def _ocr_words(img_bgr, scale):
    """[(x1, y1, x2, y2, line, word)] in image pixels (ocr_words.ps1)."""
    import cv2, subprocess
    big = cv2.resize(img_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    path = os.path.join(BASE, "claude_out", "login_ocr.png")
    cv2.imwrite(path, big)
    out = []
    try:
        r = __import__("winocr").run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(BASE, "ocr_words.ps1"), path], capture_output=True, timeout=60,
                           creationflags=0x08000000)
        for ln in (r.stdout or b"").decode("utf-8", errors="replace").splitlines():
            p = ln.split("|", 5)
            if len(p) == 6 and p[0].lstrip("-").isdigit() and p[4].isdigit():
                out.append((int(p[0]) / scale, int(p[1]) / scale, int(p[2]) / scale, int(p[3]) / scale, int(p[4]), p[5].strip()))
    except Exception as e:
        log(f"    (ocr_words failed: {e!r})")
    return out


def _words_to_boxes(words):
    """Line boxes (like ocr_boxes) PLUS a box for every known phrase inside a line, made from its own words -
    so 'Get Code' gets its own box even when OCR puts it on one line with the code box's placeholder."""
    sq = lambda x: re.sub(r"[^a-z0-9@]", "", x.lower())
    lines = {}
    for w in words:
        lines.setdefault(w[4], []).append(w)
    boxes = []
    for ws in lines.values():
        ws.sort(key=lambda w: w[0])
        span = lambda a: (min(w[0] for w in a), min(w[1] for w in a), max(w[2] for w in a), max(w[3] for w in a))
        for ph in PHRASES:
            n = len(ph.split())
            for i in range(len(ws) - n + 1):
                part = ws[i:i + n]
                if sq("".join(w[5] for w in part)) == sq(ph):
                    boxes.append(span(part) + (" ".join(w[5] for w in part),))
        boxes.append(span(ws) + (" ".join(w[5] for w in ws),))
    boxes.sort(key=lambda b: (round(b[1] / 6), len(b[4])))        # same row: the exact phrase before the whole line
    return boxes


def _ocr(img, strong=False):
    """v270: strong=True reads light-grey placeholder text too (contrast stretch, bigger scale).
    v271: word-level OCR, phrase boxes first (see _words_to_boxes)."""
    try:
        if strong:
            import cv2
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            g = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
            g = cv2.convertScaleAbs(g, alpha=1.8, beta=-160)          # light grey -> dark, white stays white
            img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
            return _words_to_boxes(_ocr_words(img, 2.4))
        return _words_to_boxes(_ocr_words(img, 1.6))
    finally:
        try:                                               # the picture can show the email / code: never keep it
            os.remove(os.path.join(BASE, "claude_out", "login_ocr.png"))
        except Exception:
            pass


def _find(boxes, words, exact=False):
    """First box whose text matches one of words (lower case); boxes with a NEVER word are skipped."""
    sq = lambda x: re.sub(r"[\s.:]", "", x)                 # v271: OCR often glues words ("GetCode")
    for b in boxes:
        t = b[4].lower().strip()
        if any(n in t for n in NEVER):
            continue
        if any((sq(t) == sq(w)) if exact else (sq(w) in sq(t)) for w in words):
            return b
    return None


def _center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _type(text, clear_first=True, win=None):
    """Type into the box that was just clicked. v396 SAFETY: the email / code is typed only while the Log In
    window (or the game) holds the keyboard - never into another program that came to the front.
    Returns False when nothing was typed."""
    import pyautogui
    if win is not None and not getattr(win, "full", False) and common.keys_blocked(win.hwnd, "typing"):
        log("  ! game login: the Log In window does not have the keyboard - nothing was typed")
        return False
    if clear_first:
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        pyautogui.press("backspace")
        time.sleep(0.1)
    pyautogui.write(str(text), interval=0.04)
    time.sleep(0.3)
    return True


def _safe_texts(boxes):
    return [b[4][:30] for b in boxes if "@" not in b[4] and not re.fullmatch(r"[0-9 ]{4,10}", b[4].strip())][:25]   # never the email or the code


def _look(win, words, exact=False, scrolls=(0, -3, 3, 3)):
    """Find text, scrolling the window if it is below / above the visible part. Each view is read normally and,
    if that misses, once more with strong contrast (placeholders are light grey)."""
    boxes = []
    for s in scrolls:
        if s:
            win.scroll(s)
        img = win.shot()
        for strong in (False, True):
            boxes = _ocr(img, strong)
            b = _find(boxes, words, exact)
            if b:
                return b, boxes
    log(f"  game login: '{words[0]}' not found; last texts: {_safe_texts(boxes)}")
    return None, boxes


ERR_WORDS = ("invalid", "incorrect", "error", "wrong", "expired", "too many", "frequent", "failed", "format",
             "try again later", "not exist")


def _errors(boxes):
    for b in boxes:
        t = b[4].lower()
        if any(w in t for w in ERR_WORDS):
            return b[4][:120]
    return ""


# ------------------------------------------------------------------ the two steps
def send_email(email, agree=False):
    email = str(email or "").strip()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}", email):
        set_stage("need_email", "البريد غير صحيح")
        return "failed: bad email"
    hwnd = find_login_window(0)
    if not hwnd:
        set_stage("", "")
        return "failed: no login window"
    win = LoginWin(hwnd)
    STATE["email_hint"] = mask_email(email)
    set_stage("sending_code", "جاري كتابة البريد وطلب الكود")
    log(f"  game login: typing the email ({STATE['email_hint']}) and asking for a code")
    tab, bx = _look(win, ("verification code login",), scrolls=(0, 5))
    log(f"  game login: {len(bx)} texts read, tab {'found' if tab else 'not found'}")
    if tab:
        win.click_px(*_center(tab)); time.sleep(1.5)
    box, _ = _look(win, ("enter your email", "email address", "@"))     # "@": the email is already in the box
    if not box:
        set_stage("need_email", "لم أجد خانة البريد في نافذة الدخول")
        return "failed: email box not found"
    win.click_px(*_center(box)); time.sleep(0.5)
    if _type(email, win=win) is False:
        set_stage("need_email", "نافذة الدخول ليست في المقدمة — أعد المحاولة")
        return "failed: login window not in front"
    log("  game login: email typed")
    get, boxes = _look(win, ("get code", "resend", "send code", "get verification"), scrolls=(0, -3, -3))
    if not get:
        # v715 (vps-04, 9 Dec): a code was asked 35 s earlier; while the game counts down (~60 s) it shows no
        # "Get Code" - that is not a fault: the first code is on its way. Say so instead of "Get Code not found".
        ago = time.time() - float(STATE.get("code_t") or 0)
        cd = next((b for b in boxes if re.fullmatch(r"\(\s*\d{1,3}\s*s?\s*\)|\d{1,3}\s*s", b[4].strip().lower())), None)
        if ago < 150 or cd:
            left = max(0, 60 - int(ago)) if ago < 150 else 0
            set_stage("code_sent", "أُرسل الكود قبل " + (f"{int(ago)} ثانية" if ago < 150 else "قليل") + " إلى " + STATE["email_hint"] +
                      " — افحص بريدك (والبريد المزعج)." + (f" طلب كود جديد ممكن بعد {left} ثانية." if left else ""))
            log(f"  game login: no Get Code - the game is counting down after the code asked {int(ago)} s ago; keeping that code")
            return "done"
        set_stage("need_email", "لم أجد زر Get Code")
        return "failed: Get Code not found"
    if agree:                                                # v275: the game sends no code before the agreement
        _tick_agreement(win)
        get, boxes = _look(win, ("get code", "resend", "send code", "get verification"), scrolls=(0, -3, -3)) or (get, boxes)
        get = get or _find(boxes, ("get code",))
    if not get:
        set_stage("need_email", "لم أجد زر Get Code")
        return "failed: Get Code not found"
    log("  game login: pressing Get Code")
    win.click_px(*_center(get)); time.sleep(4)
    boxes = _ocr(win.shot())
    err = _errors(boxes)
    if err:
        set_stage("need_email", "رسالة اللعبة: " + err)
        log(f"  game login: the game says {err!r}")
        return "failed: " + err
    STATE["code_t"] = time.time()                            # v715: when the code was asked (the game's countdown)
    set_stage("code_sent", "أُرسل الكود إلى " + STATE["email_hint"])
    log("  game login: code requested - waiting for the code from the dashboard")
    return "done"


def _tick_agreement(win):
    """Tick the 'I have read and agreed ...' circle (only called when the customer ticked it in the dashboard)."""
    agr, _ = _look(win, ("i have read and agreed", "have read and agreed", "user agreement"), scrolls=(0, -3))
    if not agr:
        log("  game login: agreement sentence not found")
        return False
    img = win.shot()
    bxs = _ocr(img)                                          # v282: the LEFT end of the sentence - the 'User Agreement'
    ms = [b for b in bxs if any(k in b[4].lower() for k in ("have read", "agreed to", "user agreement"))]   # box sat mid-line
    if ms:
        agr = min(ms, key=lambda b: b[0])
    th = agr[3] - agr[1]
    log(f"  game login: agreement sentence starts at x={int(agr[0])} ('{agr[4][:20]}')")
    px, py = agr[0] - 1.4 * th, _center(agr)[1]           # the circle sits left of the sentence
    if re.match(r"^[OoQ0©@○◯]\s", agr[4]):                    # v284: OCR read the circle itself as 'O' -
        px = agr[0] + 0.45 * th                               # the line starts AT the circle
    if _circle_ticked(img, px, py, 2.5 * th):
        log("  game login: agreement circle already ticked")
        return True
    win.click_px(px, py); time.sleep(0.8)
    ok = _circle_ticked(win.shot(), px, py, 2.5 * th)
    log("  game login: agreement circle " + ("ticked" if ok else "clicked (does not look ticked)"))
    return ok


def _circle_ticked(img, px, py, span=None):
    """v278/v281: the ticked circle is a filled red dot. Look for clearly red pixels in a strip left of the
    sentence (OCR may drop the 'I', so the guessed centre can be a few pixels off)."""
    h, w = img.shape[:2]
    span = int(span or 20)
    y0, y1 = max(0, int(py) - 9), min(h, int(py) + 9)
    x0, x1 = max(0, int(px) - span), min(w, int(px) + 10)
    crop = img[y0:y1, x0:x1].astype(int)
    if crop.size == 0:
        return False
    b, g, rr = crop[..., 0], crop[..., 1], crop[..., 2]
    red = ((rr > 150) & (rr - g > 70) & (rr - b > 70)).sum()
    return red > 40


def send_code(code, agree=False):
    code = re.sub(r"\s", "", str(code or ""))
    if not re.fullmatch(r"[0-9A-Za-z]{4,8}", code):
        set_stage("code_sent", "الكود غير صحيح")
        return "failed: bad code"
    if not agree:
        set_stage("code_sent", "يجب الموافقة على اتفاقية المستخدم")
        return "failed: agreement not accepted"
    hwnd = find_login_window(0)
    if not hwnd:
        set_stage("", "")
        return "failed: no login window"
    win = LoginWin(hwnd)
    set_stage("logging_in", "جاري كتابة الكود وتسجيل الدخول")
    log("  game login: typing the code")
    _tick_agreement(win)                                     # v280: first - its tooltip hides the code box
    box = None
    for s in (0, -3, -3, 3):                                 # the box, never the "Verification Code Login" tab
        if s:
            win.scroll(s)
        bxs = _ocr(win.shot())
        box = next((b for b in bxs if ("enter your verification" in b[4].lower() or
                    ("verification code" in b[4].lower() and "login" not in b[4].lower()))), None)
        if not box:                                          # v279: the code is already in the box (no placeholder)
            box = next((b for b in bxs if re.fullmatch(r"[0-9A-Za-z]{4,8}", b[4].replace(" ", "")) and
                        any(c.isdigit() for c in b[4]) and "@" not in b[4]), None)
        if not box:                                          # v280: a tooltip can hide the code - use the row of
            rs = _find(bxs, ("resend", "get code"))           # "Resend"/"Get Code" and the left edge of the email box
            em = next((b for b in bxs if "@" in b[4] or "enter your email" in b[4].lower()), None)
            if rs and em:
                box = (em[0], rs[1], em[0] + 60, rs[3], "(code box)")
        if box:
            break
    if not box:
        set_stage("code_sent", "لم أجد خانة الكود")
        return "failed: code box not found"
    cx, cy = _center(box)
    win.click_px(min(cx, box[0] + 40), cy); time.sleep(0.5)     # left part of the box, away from Get Code
    if _type(code, win=win) is False:
        set_stage("code_sent", "نافذة الدخول ليست في المقدمة — أعد إرسال الكود")
        return "failed: login window not in front"
    _tick_agreement(win)
    # v309: older SDK windows say START, SDK 1.2.6 says "Login Now" (also "Log In Now" / "Sign In")
    start, _ = _look(win, ("start", "login now", "log in now", "loginnow", "sign in", "log in"), exact=True, scrolls=(0, -3))
    if not start:
        set_stage("code_sent", "لم أجد زر تسجيل الدخول (START / Login Now)")
        return "failed: START / Login Now not found"
    log(f"  game login: pressing '{start[4][:20]}'")
    win.click_px(*_center(start))
    for _ in range(20):                                      # up to 60 s
        time.sleep(3)
        _CACHE["t"] = 0
        if not find_login_window(0):
            set_stage("logged_in", "تم تسجيل الدخول في اللعبة")
            log("  game login: the login window closed - signed in")
            try:                                             # v718: a login can be another account - never compare its
                import control, smart                        # resources with the account before (or show those)
                control.RESOURCES.clear()
                smart._RES_SLIP.clear()
            except Exception:
                pass
            return "done"
        try:
            err = _errors(_ocr(win.shot()))
        except Exception:
            err = ""
        if err:
            set_stage("code_sent", "رسالة اللعبة: " + err)
            log(f"  game login: the game says {err!r}")
            return "failed: " + err
    ago = time.time() - float(STATE.get("code_t") or 0)      # v716 (vps-04, 9 Dec): a code typed 20 min after it was asked
    if STATE.get("code_t") and ago > 300:
        set_stage("code_sent", f"لم تقبل اللعبة الكود — طُلب قبل {int(ago // 60)} دقيقة وانتهت صلاحيته غالباً. اضغط «إعادة إرسال الكود» واكتب الكود الجديد خلال دقيقتين.")
        log(f"  game login: still on the login window - the code was asked {int(ago // 60)} min ago (expired?)")
    else:
        set_stage("code_sent", "نافذة الدخول ما زالت مفتوحة - تأكد من الكود")
        log("  game login: still on the login window after Login Now - the game did not take the code")
    return "failed: still on the login window"


def _unpin_all():
    for h in set(_candidates() + ([find_login_window(0)] if find_login_window(0) else [])):
        try:
            user32.SetWindowPos(h, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)   # not topmost, no activate
        except Exception:
            pass


def handle(req):
    """Dashboard action game_login_email / game_login_code. Never logs the email or the code."""
    do = req.get("do")
    try:
        return _handle(req, do)
    finally:
        _unpin_all()


def _handle(req, do):
    try:
        if do == "game_login_email":
            return send_email(req.get("email"), bool(req.get("agree")))
        if do == "game_login_code":
            return send_code(req.get("code"), bool(req.get("agree")))
    except Exception as e:
        set_stage(STATE.get("stage") or "need_email", "خطأ: " + repr(e)[:100])
        return "failed: " + repr(e)[:120]
    return "unknown"


_restore()
