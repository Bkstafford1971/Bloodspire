"""Bloodspire Character Sheets: build a printable HTML character sheet for every warrior in your saves.

Pick the saves folder (the Manager Hub fills it in from BS_SAVES_DIR), press Generate, then use "Open sheets folder"
to jump straight to the results. Sheets land in <saves>/character_sheets/ in Regular, Elite Spire and Soul Spire
subfolders. Nothing in the saves is changed.

Run:  python character_sheet_app.py        (or launch it from the Manager Hub)
"""
import contextlib
import json
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                     # the ManagerTools folder
ROOT = os.path.dirname(TOOLS)                     # the game folder
sys.path.insert(0, os.path.join(TOOLS, "ChallengeFinder"))
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import tool_paths  # noqa: E402
import cf_theme as theme  # noqa: E402  (shared look)
import character_sheet_generator as gen  # noqa: E402

SETTINGS = os.path.join(HERE, "settings.json")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    if not isinstance(s, dict):
        s = {}
    # A blank or missing saves folder falls back to <game>/saves (or the downloaded server data).
    s["saves_dir"] = tool_paths.resolve(s.get("saves_dir"), tool_paths.saves_dir)
    return s


def save_settings(d):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except OSError:
        pass


def open_folder(path):
    if os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        import subprocess
        subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", path])


class Masthead(theme.Masthead):
    """The shared title strip, with this tool's name."""

    def _draw(self, _e=None):
        self.delete("all")
        w = max(self.winfo_width(), 200)
        x = 14
        if self.logo:
            self.create_image(x, 4, image=self.logo, anchor="nw")
            x += 64 + 12
        self.create_text(x, 32, text="Bloodspire", anchor="w", fill=theme.BONE, font=("Georgia", 24, "bold"))
        self.create_text(x + self._measure("Bloodspire") + 14, 40, text="Character Sheets", anchor="w",
                         fill=theme.DUST, font=("Georgia", 13, "italic"))
        self.create_rectangle(0, self.H - 3, w, self.H - 1, fill=theme.BLOOD, outline="")


class _QueueWriter:
    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(("log", s))
        return len(s or "")

    def flush(self):
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.busy = False
        self.last_output = None
        s = load_settings()
        start = os.environ.get("BS_SAVES_DIR", "").strip() or s.get("saves_dir", "")
        self.saves = tk.StringVar(value=start)
        self.status = tk.StringVar(value="Choose your saves folder, then press Generate.")
        self._build()
        self._refresh_buttons()
        self.root.after(100, self._poll)

    # ------------------------------------------------------------------ layout
    def _build(self):
        Masthead(self.root).pack(fill="x")
        body = ttk.Frame(self.root, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="Builds an HTML character sheet for every warrior in your saves, including the Elite "
                  "Spire and Soul Spire. Open a sheet in your browser to read it, or print it to PDF.",
                  style="Hint.TLabel", wraplength=720, justify="left").pack(anchor="w", pady=(0, 12))

        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text="Saves folder").pack(side="left")
        ent = ttk.Entry(row, textvariable=self.saves)
        ent.pack(side="left", fill="x", expand=True, padx=8)
        ent.bind("<KeyRelease>", lambda _e: self._refresh_buttons())
        ttk.Button(row, text="Browse", command=self.browse).pack(side="left")

        btns = ttk.Frame(body)
        btns.pack(fill="x", pady=12)
        self.gen_btn = ttk.Button(btns, text="Generate character sheets", style="Accent.TButton", command=self.generate)
        self.gen_btn.pack(side="left")
        self.open_btn = ttk.Button(btns, text="Open sheets folder", command=lambda: self.open_sheets())
        self.open_btn.pack(side="left", padx=(12, 0))
        self.sub_btns = []
        for label in ("Regular", "Elite Spire", "Soul Spire"):
            b = ttk.Button(btns, text=label, command=lambda l=label: self.open_sheets(l))
            b.pack(side="left", padx=(6, 0))
            self.sub_btns.append(b)

        self.prog = ttk.Progressbar(body, mode="indeterminate")
        self.prog.pack(fill="x")
        ttk.Label(body, textvariable=self.status).pack(anchor="w", pady=(8, 6))

        logf = ttk.Frame(body)
        logf.pack(fill="both", expand=True)
        self.log = tk.Text(logf, height=16, wrap="word", state="disabled", bg=theme.SLAB, fg=theme.BONE,
                           insertbackground=theme.BONE, relief="flat", highlightthickness=1,
                           highlightbackground=theme.EDGE, font=(theme.FONT_MONO, 10))
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    # ------------------------------------------------------------------ helpers
    def out_dir(self):
        return os.path.join(self.saves.get().strip(), "character_sheets")

    def valid_saves(self):
        p = self.saves.get().strip()
        return bool(p) and os.path.isdir(os.path.join(p, "teams"))

    def _refresh_buttons(self):
        self.gen_btn.state(["!disabled"] if self.valid_saves() and not self.busy else ["disabled"])
        out = self.out_dir()
        self.open_btn.state(["!disabled"] if os.path.isdir(out) else ["disabled"])
        for b in self.sub_btns:
            b.state(["!disabled"] if os.path.isdir(os.path.join(out, b.cget("text"))) else ["disabled"])

    def _append(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    # ------------------------------------------------------------------ actions
    def browse(self):
        d = filedialog.askdirectory(title="Choose your saves folder (the one that contains 'teams')",
                                    initialdir=self.saves.get() or ROOT)
        if d:
            self.saves.set(os.path.normpath(d))
            self._refresh_buttons()

    def open_sheets(self, sub=None):
        path = os.path.join(self.out_dir(), sub) if sub else self.out_dir()
        if not os.path.isdir(path):
            messagebox.showinfo("Character Sheets", "Nothing there yet. Press Generate first.")
            return
        open_folder(path)

    def generate(self):
        if self.busy:
            return
        if not self.valid_saves():
            messagebox.showwarning("Character Sheets",
                                   "That folder has no 'teams' subfolder. Pick the saves folder itself.")
            return
        saves = self.saves.get().strip()
        save_settings({"saves_dir": saves})
        self.busy = True
        self._refresh_buttons()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.status.set("Generating...")
        self.prog.start(12)
        threading.Thread(target=self._work, args=(saves,), daemon=True).start()

    def _work(self, saves):
        try:
            with contextlib.redirect_stdout(_QueueWriter(self.q)):
                counts, out = gen.generate_all(saves)
            self.q.put(("done", (counts, out)))
        except Exception as ex:  # noqa: BLE001
            self.q.put(("error", str(ex)))

    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._append(val)
                elif kind == "done":
                    counts, out = val
                    self.last_output = out
                    total = sum(counts.values())
                    self.status.set("Generated %d sheets (%s). Use \"Open sheets folder\" to view them." % (
                        total, ", ".join("%s: %d" % kv for kv in counts.items())))
                    self._finish()
                elif kind == "error":
                    self.status.set("Failed: %s" % val)
                    self._append("\nERROR: %s\n" % val)
                    self._finish()
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _finish(self):
        self.prog.stop()
        self.busy = False
        self._refresh_buttons()


def main():
    root = tk.Tk()
    root.title("Bloodspire Character Sheets")
    theme.apply(root)
    theme.set_window_icon(root)
    root.geometry("%dx%d+40+30" % (min(860, root.winfo_screenwidth() - 80), min(640, int(root.winfo_screenheight() * 0.85))))
    App(root)
    root.minsize(640, 460)
    root.mainloop()


if __name__ == "__main__":
    main()
