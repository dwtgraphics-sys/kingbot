# -*- coding: utf-8 -*-
"""CrownBot app (v507, first step of the one-app plan): one window for the whole team on a server.

  four cards   the player (bot.py), the observer, the doctor, the live stream - a light, what each one is doing,
               a ❗ help text
  check & fix  the things that stop a server from working (token, server id, Python packages, the game, the
               scheduled tasks, the alert channel, GitHub) - each with what to do, some with a one-press fix
  assistant    plain answers to the common faults (from the doctor's rules and the lessons so far)

It only reads the files the other programs write and starts the existing .bat files. It never clicks in the game
and never presses a key. Open it with CrownBot.bat. The logic below has no window in it, so it can be tested
without a screen; the window (tkinter) is built in main().
"""
import os, sys, json, time, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000 if os.name == "nt" else 0
TEAM = [
    {"key": "bot", "name": "اللاعب", "pid": "kingbot.pid", "state": "live_state.json", "fresh": 180,
     "help": "البرنامج الوحيد الذي يلمس اللعبة: يجمع، يبني، يدرّب ويستلم المكافآت. إذا توقف تعيده مهمة المراقبة خلال دقيقتين."},
    {"key": "observer", "name": "المراقب", "pid": "observer.pid", "state": "observer_state.json", "fresh": 120,
     "help": "يقرأ الموارد وحالة الشاشة فقط ويرسلها للوحة بسرعة. لا يضغط أي زر. يشغّله اللاعب ويعيد تشغيله عند كل تحديث."},
    {"key": "doctor", "name": "الطبيب", "pid": "doctor.pid", "state": "doctor_state.json", "fresh": 180,
     "help": "يراقب السجل: إذا ضاع البوت عن اللعبة 10 دقائق أو أظلمت الشاشة يغلق اللعبة ليعيد اللاعب فتحها، ويكتب تقريراً."},
    {"key": "stream", "name": "البث المباشر", "pid": "stream_bot.pid", "state": "stream_status.json", "fresh": 0,
     "help": "يشغّل برنامج البث فقط عندما يفتح أحد صفحة البث في اللوحة، ثم يوقفه لتخفيف الحمل على السيرفر."},
]


def _json(name):
    try:
        with open(os.path.join(BASE, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def pid_alive(pid):
    try:
        pid = int(pid)
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                 text=True, timeout=15, creationflags=NOWIN).stdout
            return str(pid) in out
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _pid(name):
    try:
        with open(os.path.join(BASE, name), encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def team_status(now=None):
    """[{key, name, light: green|amber|red|grey, text, help}] for the four cards."""
    now = now or time.time()
    out = []
    live = _json("live_state.json") or {}
    for t in TEAM:
        pid = _pid(t["pid"])
        alive = bool(pid) and pid_alive(pid)
        st = _json(t["state"]) or {}
        light, text = ("green", "يعمل") if alive else ("red", "متوقف")
        if t["key"] == "bot":
            age = now - float(live.get("ts") or 0)
            if alive and age > t["fresh"]:
                light, text = "amber", "يعمل لكنه لم يكتب حالته منذ %d دقيقة" % (age // 60)
            elif alive and live.get("running") is False:
                light, text = "amber", "موقوف من لوحة التحكم"
            elif alive:
                text = "يعمل — " + str(live.get("task") or live.get("state") or "")
        elif t["key"] == "observer":
            off = (live.get("observer") or {}).get("enabled") is False
            if off:
                light, text = "grey", "مطفأ من لوحة التحكم"
            elif alive:
                scr = st.get("screen") or "?"
                names = {"ok": "الشاشة سليمة", "black": "الشاشة سوداء", "frozen": "الشاشة متجمدة", "no_window": "لا توجد نافذة للعبة",
                         "not_responding": "اللعبة لا تستجيب", "unreadable": "الشاشة غير مقروءة"}
                text = names.get(scr, scr)
                if scr != "ok":
                    light = "amber"
        elif t["key"] == "doctor":
            off = (live.get("doctor") or {}).get("enabled") is False
            if off:
                light, text = "grey", "مطفأ من لوحة التحكم"
            elif alive:
                nowf = st.get("now") or []
                text = "لا أعطال الآن" if not nowf else "يرى: " + "، ".join(str(x) for x in nowf[:3])
                if nowf:
                    light = "amber"
        elif t["key"] == "stream":
            if st.get("active"):
                light, text = "green", "يبث الآن"
            elif alive:
                light, text = "grey", {"no one is watching": "ينتظر مشاهداً", "the bot is paused": "البوت موقوف",
                                       "switched off in the dashboard": "مطفأ من اللوحة"}.get(st.get("reason"), "متوقف")
        out.append({"key": t["key"], "name": t["name"], "light": light, "text": text, "help": t["help"]})
    return out


def _task_exists(name):
    if os.name != "nt":
        return None
    try:
        return subprocess.run(["schtasks", "/query", "/tn", name], capture_output=True, timeout=20,
                              creationflags=NOWIN).returncode == 0
    except Exception:
        return None


def _game_running():
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq MASS.exe", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=15, creationflags=NOWIN).stdout
        return "MASS.exe" in out
    except Exception:
        return None


def run_checks():
    """[{id, name, ok: True|False|None (unknown), say, fix}] - fix is the id of a one-press repair or ''."""
    res = []

    def add(i, name, ok, say, fix=""):
        res.append({"id": i, "name": name, "ok": ok, "say": say, "fix": fix})

    tok = os.path.join(BASE, "github_token.txt")
    has_tok = os.path.isfile(tok) and os.path.getsize(tok) > 20
    add("token", "رمز GitHub", has_tok, "موجود." if has_tok else
        "الملف github_token.txt غير موجود أو فارغ. أنشئ الرمز من لوحة التحكم ← إدارة السيرفرات ← «رمز GitHub» وضعه في هذا المجلد.")
    cfg = _json("local_config.json") or {}
    sid = str(cfg.get("SERVER_ID") or "")
    add("sid", "اسم السيرفر", bool(sid), ("السيرفر: " + sid) if sid else
        "لا يوجد SERVER_ID في local_config.json. أضف السيرفر من لوحة التحكم ثم اكتب اسمه هنا.")
    miss = []
    for mod in ("cv2", "numpy", "pyautogui", "PIL"):
        try:
            __import__(mod)
        except Exception:
            miss.append(mod)
    add("py", "مكتبات بايثون", not miss, "كلها مثبتة." if not miss else "ناقص: " + "، ".join(miss), "pip" if miss else "")
    g = _game_running()
    add("game", "اللعبة", g, "تعمل." if g else "اللعبة غير مفتوحة الآن. اللاعب يفتحها بنفسه خلال دقائق؛ إن لم يفعل راجع بطاقة اللاعب." if g is False else "لا يمكن الفحص على هذا النظام.")
    for tn, nm in (("Kingbot", "مهمة تشغيل البوت"), ("Kingbot watchdog", "مهمة المراقبة")):
        e = _task_exists(tn)
        add("task_" + tn.split()[-1].lower(), nm, e, "مسجّلة." if e else "غير مسجّلة: البوت لن يعود وحده بعد إعادة التشغيل." if e is False else "لا يمكن الفحص على هذا النظام.",
            "tasks" if e is False else "")
    tg = os.path.join(BASE, "telegram.txt")
    has_tg = os.path.isfile(tg) and os.path.getsize(tg) > 20
    doc = _json("doctor_state.json") or {}
    bad_tg = bool((doc.get("flags") or {}).get("alerts"))
    add("alerts", "تنبيهات تيليجرام", has_tg and not bad_tg, "تعمل." if has_tg and not bad_tg else
        "الرمز مرفوض (401): أنشئ رمزاً جديداً من BotFather وضعه في telegram.txt." if bad_tg else "لا يوجد telegram.txt: لن يصلك أي تنبيه.")
    live = _json("live_state.json") or {}
    age = time.time() - float(live.get("ts") or 0)
    add("sync", "الاتصال بلوحة التحكم", age < 300, "آخر مزامنة قبل %d ثانية." % age if age < 300 else
        "لم يتصل البوت باللوحة منذ %d دقيقة: تحقق من الإنترنت ومن رمز GitHub." % (age // 60))
    return res


def do_fix(fix):
    """One-press repairs. Returns a line to show."""
    try:
        if fix == "pip":
            subprocess.Popen([sys.executable, "-m", "pip", "install", "opencv-python", "numpy", "pyautogui", "pillow", "cryptography"])
            return "بدأ تثبيت المكتبات. أعد الفحص بعد دقيقتين."
        if fix == "tasks":
            subprocess.Popen(["cmd", "/c", os.path.join(BASE, "install_tasks.bat")], cwd=BASE)
            return "فُتحت نافذة تسجيل المهام (تحتاج صلاحية المدير)."
        if fix == "start":
            subprocess.Popen(["cmd", "/c", os.path.join(BASE, "3_start_bot.bat")], cwd=BASE)
            return "بدأ تشغيل البوت."
        if fix == "game":
            subprocess.Popen(["cmd", "/c", os.path.join(BASE, "restart_game.bat")], cwd=BASE)
            return "جارٍ إعادة تشغيل اللعبة."
    except Exception as e:
        return "تعذّر التنفيذ: %r" % (e,)
    return "لا يوجد إصلاح تلقائي لهذا البند."


# the assistant: plain answers, matched by words (no network, no AI key)
FAQ = [
    (("لا يعمل", "متوقف", "توقف", "لا يشتغل", "stopped"), "افتح «افحص وأصلح». إذا كانت بطاقة اللاعب حمراء اضغط «تشغيل البوت». إذا كانت خضراء والبوت لا يلعب فانظر آخر سطور السجل: السطور التي تبدأ بـ ! هي سبب التوقف."),
    (("سوداء", "اسود", "أسود", "black", "البث"), "الشاشة السوداء في البث تعني غالباً أن اللعبة مغلقة أو مصغّرة. الطبيب يغلقها ويعيد اللاعب فتحها خلال 10 دقائق. للاستعجال اضغط «إعادة تشغيل اللعبة»."),
    (("تيليجرام", "تنبيه", "telegram", "401"), "أرسل /revoke ثم /token إلى BotFather، ضع الرمز الجديد في ملف telegram.txt داخل مجلد البوت، ثم أرسل /start لبوتك ليعرف أنك المالك."),
    (("رمز", "token", "github"), "رمز GitHub يُنشأ من github.com ← Settings ← Developer settings ← Fine-grained tokens، بصلاحية قراءة kingbot وقراءة/كتابة kingbot-syn. الشرح بالصور في لوحة التحكم ← إدارة السيرفرات."),
    (("تحديث", "اصدار", "إصدار", "update", "version"), "البوت يحدّث نفسه خلال دقائق من صدور إصدار جديد. للاستعجال اضغط «تحديث الآن» في لوحة التحكم. إذا فشل إصدار في البدء يرجع تلقائياً للسابق."),
    (("شخصية", "تبديل", "switch", "character"), "تبديل الشخصيات يُضبط من لوحة التحكم ← تبديل الشخصيات. إذا فشل التبديل مرتين يتخطى البوت الشخصية ويكتب السبب في السجل."),
    (("جواهر", "gems", "شراء"), "البوت لا يصرف الجواهر أبداً ويرفض أي نافذة تطلبها. المتاجر والتبرعات بالموارد فقط."),
    (("سيرفر جديد", "نقل", "تثبيت", "install", "setup"), "على السيرفر الجديد شغّل setup_new_server.ps1 كمدير: يثبّت بايثون والمكتبات، ينزّل البوت، يسأل عن الرمز واسم السيرفر ويسجّل المهام. ثم ثبّت اللعبة وادخل مرة واحدة بيدك."),
]


def ask(q):
    q = (q or "").strip().lower()
    if not q:
        return "اكتب سؤالك، مثلاً: البوت متوقف، الشاشة سوداء، لا تصلني التنبيهات."
    best, score = None, 0
    for words, ans in FAQ:
        n = sum(1 for w in words if w.lower() in q)
        if n > score:
            best, score = ans, n
    return best or "لم أجد جواباً جاهزاً. اضغط «افحص وأصلح»، وإن بقي العطل أرسل آخر 20 سطراً من السجل للدعم."


def main():
    import tkinter as tk
    from tkinter import messagebox
    BG, CARD, FG, GOLD, DIM = "#14110d", "#1e1912", "#f1e6d0", "#e0a94a", "#9a8f7c"
    COL = {"green": "#6ecf7a", "amber": "#e0a94a", "red": "#e06a5a", "grey": "#7d7466"}
    root = tk.Tk()
    root.title("CrownBot")
    root.configure(bg=BG)
    root.geometry("560x640")
    ver = (_json("version.json") or {}).get("version", "?")
    tk.Label(root, text="CrownBot  v%s" % ver, bg=BG, fg=GOLD, font=("Segoe UI", 16, "bold")).pack(pady=(10, 4))
    cards = tk.Frame(root, bg=BG)
    cards.pack(fill="x", padx=12)
    rows = {}
    for i, t in enumerate(TEAM):
        f = tk.Frame(cards, bg=CARD, padx=10, pady=8)
        f.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
        cards.grid_columnconfigure(i % 2, weight=1)
        top = tk.Frame(f, bg=CARD)
        top.pack(fill="x")
        dot = tk.Label(top, text="●", bg=CARD, fg=COL["grey"], font=("Segoe UI", 14))
        dot.pack(side="right")
        tk.Label(top, text=t["name"], bg=CARD, fg=FG, font=("Segoe UI", 12, "bold")).pack(side="right", padx=6)
        tk.Button(top, text="❗", bg=CARD, fg=GOLD, relief="flat", command=lambda t=t: messagebox.showinfo(t["name"], t["help"])).pack(side="left")
        txt = tk.Label(f, text="", bg=CARD, fg=DIM, font=("Segoe UI", 9), wraplength=230, justify="right", anchor="e")
        txt.pack(fill="x")
        rows[t["key"]] = (dot, txt)
    bar = tk.Frame(root, bg=BG)
    bar.pack(fill="x", padx=12, pady=6)
    out = tk.Text(root, bg="#0c0a08", fg=FG, font=("Segoe UI", 10), height=14, wrap="word", relief="flat")
    out.pack(fill="both", expand=True, padx=12)
    out.tag_configure("r", justify="right")

    def show(lines):
        out.delete("1.0", "end")
        out.insert("end", "\n".join(lines), "r")

    def check():
        res = run_checks()
        lines = []
        for r in res:
            lines.append(("✅ " if r["ok"] else "❔ " if r["ok"] is None else "❌ ") + r["name"] + " — " + r["say"])
        show(lines)
        fixes = [r for r in res if r["fix"]]
        if fixes and messagebox.askyesno("CrownBot", "يوجد %d بند يمكن إصلاحه تلقائياً. أصلحها الآن؟" % len(fixes)):
            show(lines + [""] + [do_fix(r["fix"]) for r in fixes])

    for label, cmd in (("🩺 افحص وأصلح", check), ("▶ تشغيل البوت", lambda: show([do_fix("start")])),
                       ("🔄 إعادة تشغيل اللعبة", lambda: show([do_fix("game")])),
                       ("📄 السجل", lambda: subprocess.Popen(["notepad.exe", os.path.join(BASE, "log.txt")]))):
        tk.Button(bar, text=label, command=cmd, bg=GOLD if "افحص" in label else "#2a241b", fg="#1a1408" if "افحص" in label else FG,
                  relief="flat", font=("Segoe UI", 10, "bold"), padx=8).pack(side="right", padx=3)
    qf = tk.Frame(root, bg=BG)
    qf.pack(fill="x", padx=12, pady=8)
    ent = tk.Entry(qf, bg="#0c0a08", fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 11), justify="right")
    ent.pack(side="right", fill="x", expand=True, ipady=5)
    tk.Button(qf, text="اسأل المساعد", bg="#2a241b", fg=FG, relief="flat", command=lambda: show([ask(ent.get())])).pack(side="left", padx=(0, 6))
    ent.bind("<Return>", lambda e: show([ask(ent.get())]))
    show([ask("")])

    def tick():
        try:
            for s in team_status():
                dot, txt = rows[s["key"]]
                dot.config(fg=COL[s["light"]])
                txt.config(text=s["text"])
        except Exception:
            pass
        root.after(3000, tick)

    tick()
    root.mainloop()


if __name__ == "__main__":
    main()
