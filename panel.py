# -*- coding: utf-8 -*-
"""Kingbot panel (v406, owner): a small window in the bottom-right corner of the screen instead of the black
command window - what the bot is doing now, the last lines of the log, pause / resume. It only reads local files
(live_state.json, log.txt, version.json) and writes panel_pause.flag; it never touches the game."""
import json
import os
import subprocess
import time
import tkinter as tk

BASE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(BASE, "live_state.json")
LOG = os.path.join(BASE, "log.txt")
VER = os.path.join(BASE, "version.json")
PAUSE = os.path.join(BASE, "panel_pause.flag")
BEAT = os.path.join(BASE, "panel.pid")
W, H = 300, 210
BG, FG, GOLD, DIM = "#14110d", "#f1e6d0", "#e0a94a", "#9a8f7c"
STATE_AR = {"working": "يعمل", "waiting": "ينتظر الجولة القادمة", "paused": "موقوف", "starting": "يبدأ"}


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _tail(n=5):
    try:
        with open(LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 60000))
            lines = f.read().decode("utf-8", "replace").splitlines()
        out = [l for l in lines if "ocr_boxes" not in l and "HTTP 409" not in l and l.strip()]
        return [l[12:20] + " " + l[22:].strip()[:60] if l.startswith("[20") else l[:70] for l in out[-n:]]
    except Exception:
        return []


def main():
    root = tk.Tk()
    root.title("Kingbot")
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{W}x{H}+{sw - W - 12}+{sh - H - 90}")          # bottom-right, above the taskbar; the game is top-left
    head = tk.Label(root, text="Kingbot", bg=BG, fg=GOLD, font=("Segoe UI", 12, "bold"), anchor="w")
    head.pack(fill="x", padx=10, pady=(6, 0))
    st = tk.Label(root, text="", bg=BG, fg=FG, font=("Segoe UI", 10, "bold"), anchor="w", justify="left")
    st.pack(fill="x", padx=10)
    task = tk.Label(root, text="", bg=BG, fg=FG, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=W - 20)
    task.pack(fill="x", padx=10)
    logl = tk.Label(root, text="", bg="#0c0a08", fg=DIM, font=("Consolas", 7), anchor="nw", justify="left", height=6)
    logl.pack(fill="both", expand=True, padx=8, pady=4)
    row = tk.Frame(root, bg=BG)
    row.pack(fill="x", padx=8, pady=(0, 6))

    def toggle():
        try:
            if os.path.exists(PAUSE):
                os.remove(PAUSE)
            else:
                open(PAUSE, "w").write(str(time.time()))
        except Exception:
            pass
        tick(False)

    btn = tk.Button(row, text="", command=toggle, bg=GOLD, fg="#1a1408", relief="flat", font=("Segoe UI", 9, "bold"), width=12)
    btn.pack(side="left")
    tk.Button(row, text="السجل الكامل", command=lambda: subprocess.Popen(["notepad.exe", LOG]), bg="#2a241b", fg=FG,
              relief="flat", font=("Segoe UI", 9), width=12).pack(side="right")

    def tick(again=True):
        try:
            with open(BEAT, "w") as f:
                f.write(str(os.getpid()))
            live = _json(LIVE)
            fresh = time.time() - float(live.get("ts") or 0) < 180
            paused_here = os.path.exists(PAUSE)
            state = live.get("state") or ""
            if not fresh:
                txt, col = "● البوت لا يستجيب / مغلق", "#e06a5a"
            elif paused_here:
                txt, col = "● موقوف من هذا التطبيق", "#e0a94a"
            elif live.get("running") is False:
                txt, col = "● موقوف من لوحة التحكم", "#e0a94a"
            else:
                txt, col = "● " + STATE_AR.get(state, state or "يعمل"), "#6ecf7a"
            st.config(text=txt, fg=col)
            task.config(text=(live.get("task") or "") if fresh else "")
            head.config(text=f"Kingbot  v{_json(VER).get('version', '?')}")
            logl.config(text="\n".join(_tail()))
            btn.config(text="▶ تشغيل" if paused_here else "⏸ إيقاف مؤقت")
        except Exception:
            pass
        if again:
            root.after(2000, tick)

    tick()
    root.mainloop()


if __name__ == "__main__":
    main()
