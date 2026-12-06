#!/usr/bin/env python3
"""
Bloodspire Manager Tools - launcher.

    python app.py                       GUI: pick your save folder, click Analyze, the report opens in your browser
    python app.py --folder PATH         headless: analyze PATH and write output/BloodspireReport.html
"""
import json
import os
import sys
import threading
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from bsdata.loader import load_dataset, NotASaveFolder          # noqa: E402
from bsdata.rules import Rules                                  # noqa: E402
from report.build import build_report                           # noqa: E402
from tools import promotion, training, fights, intel, sim, briefing   # noqa: E402

TOOLS = [("briefing", "This Turn", briefing), ("promotion", "Promotion & Career", promotion), ("training", "Training Planner", training),
         ("fights", "Fights & Strategy", fights),
         ("intel", "Opponents & League", intel),
         ("sim", "Simulator", sim)]
CACHE = os.path.join(HERE, "cache")
OUT = os.path.join(HERE, "output")
CFG = os.path.join(CACHE, "app_config.json")


def _cfg_load():
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if os.environ.get("BS_MANAGER_FILES"):   # Manager Hub shared setting overrides the saved folder
        d["folder"] = os.environ["BS_MANAGER_FILES"]
    return d


def _cfg_save(d):
    os.makedirs(CACHE, exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(d, f)


_SERVER = {"srv": None, "url": None}


def run_analysis(folder, progress=None, serve=True):
    """Load -> analyze -> write report -> start the local simulator server.
    Returns the URL to open (http://127.0.0.1:PORT/) or, if serving is off/fails, the report file path.
    Raises NotASaveFolder on a bad folder."""
    ds = load_dataset(folder, progress=progress, cache_dir=CACHE)
    rules = Rules()
    path = build_report(ds, rules, TOOLS, OUT, progress=progress)
    if serve:
        try:
            from tools import simserver
            if _SERVER["srv"] is not None:
                _SERVER["srv"].shutdown()
                _SERVER["srv"].server_close()
            def _refresh():
                ds2 = load_dataset(folder, cache_dir=CACHE)
                build_report(ds2, rules, TOOLS, OUT)
                return ds2
            _SERVER["srv"], _SERVER["url"] = simserver.serve(ds, rules, path, refresh=_refresh)
            return _SERVER["url"]
        except Exception as e:                       # report still works as a plain file
            print("Simulator server could not start:", e)
    return path


def open_target(t):
    webbrowser.open(t if t.startswith("http") else "file:///" + t.replace("\\", "/"))


def main_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    cfg = _cfg_load()
    root = tk.Tk()
    root.title("Bloodspire Manager Tools")
    root.geometry("640x300")
    folder = tk.StringVar(value=cfg.get("folder", ""))
    status = tk.StringVar(value="Pick the folder where your game saves its files (the one that contains 'teams' and 'results').")
    last = {"path": None}

    frm = ttk.Frame(root, padding=14)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="Save folder:").grid(row=0, column=0, sticky="w")
    ttk.Entry(frm, textvariable=folder, width=62).grid(row=1, column=0, sticky="we", pady=4)

    def choose():
        d = filedialog.askdirectory(title="Select your Bloodspire save folder", initialdir=folder.get() or HERE)
        if d:
            folder.set(d)
            cfg["folder"] = d
            _cfg_save(cfg)

    ttk.Button(frm, text="Select...", command=choose).grid(row=1, column=1, padx=6)
    bar = ttk.Progressbar(frm, mode="determinate", maximum=100)
    bar.grid(row=3, column=0, columnspan=2, sticky="we", pady=12)
    ttk.Label(frm, textvariable=status, wraplength=590, justify="left").grid(row=4, column=0, columnspan=2, sticky="w")
    btn_analyze = ttk.Button(frm, text="Analyze")
    existing = os.path.join(OUT, "BloodspireReport.html")
    btn_open = ttk.Button(frm, text="Open last report", state="normal" if os.path.isfile(existing) else "disabled")
    btn_analyze.grid(row=2, column=0, sticky="w", pady=6)
    btn_open.grid(row=2, column=1)
    frm.columnconfigure(0, weight=1)

    def progress(msg, frac=None):
        def upd():
            status.set(msg)
            if frac is not None:
                bar["value"] = frac * 100
        root.after(0, upd)

    def work(path):
        try:
            rp = run_analysis(path, progress)
            last["path"] = rp

            def done():
                status.set("Done. The report is open in your browser at " + rp + " (keep this window open to use the Simulator tab).")
                bar["value"] = 100
                btn_analyze.config(state="normal")
                btn_open.config(state="normal")
                open_target(rp)
            root.after(0, done)
        except NotASaveFolder as e:
            root.after(0, lambda: (btn_analyze.config(state="normal"), status.set("Not a save folder."),
                                   messagebox.showerror("Wrong folder", str(e))))
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            root.after(0, lambda: (btn_analyze.config(state="normal"), status.set("Failed: " + str(e)),
                                   messagebox.showerror("Analysis failed", tb[-1500:])))

    def analyze():
        p = folder.get().strip()
        if not p:
            messagebox.showinfo("Pick a folder", "Select your save folder first.")
            return
        cfg["folder"] = p
        _cfg_save(cfg)
        btn_analyze.config(state="disabled")
        bar["value"] = 0
        threading.Thread(target=work, args=(p,), daemon=True).start()

    btn_analyze.config(command=analyze)
    def open_last():
        t = last["path"]
        if t and t.startswith("http") and _SERVER["srv"] is not None:
            open_target(t)
        elif os.path.isfile(existing):
            open_target(existing)        # older report from a previous session (simulator tab needs Analyze)
        else:
            messagebox.showinfo("No report yet", "Click Analyze first.")
    btn_open.config(command=open_last)
    root.mainloop()


if __name__ == "__main__":
    if "--folder" in sys.argv:
        f = sys.argv[sys.argv.index("--folder") + 1]
        try:
            t = run_analysis(f, lambda m, fr=None: print("  ", m), serve="--serve" in sys.argv)
            print("Report:", t)
            if "--serve" in sys.argv and t.startswith("http"):
                print("Simulator is live at", t, "(Ctrl+C to stop)")
                import time
                while True:
                    time.sleep(3600)
        except NotASaveFolder as e:
            sys.exit(str(e))
        except KeyboardInterrupt:
            pass
    else:
        main_gui()
