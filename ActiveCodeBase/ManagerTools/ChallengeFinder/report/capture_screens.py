"""Capture window-only screenshots of Challenge Finder for the HTML report, plus the position and hover text of every
control that has a tooltip (used for the clickable hotspots).

Run from the ChallengeFinder folder:   python report\\capture_screens.py
Needs the saves and engine folders set up in Settings. Your settings.json is backed up and restored.
Only the app's own windows are captured (never the whole screen). No password is ever typed in.
"""
import json
import multiprocessing as mp
import os
import shutil
import struct
import sys
import tempfile
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
OUT = os.path.join(HERE, "screens")
sys.path.insert(0, APP)
sys.path.insert(0, os.path.dirname(os.path.dirname(APP)))   # game engine folder
MANIFEST = {}


def pump(app, cond, limit=400):
    t = time.time()
    while not cond() and time.time() - t < limit:
        app.update()
        time.sleep(0.02)
    return bool(cond())


def write_png(path, w, h, bgra):
    raw = bytearray()
    stride = w * 4
    for y in range(h):
        row = bgra[y * stride:(y + 1) * stride]
        rgb = bytearray(w * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        raw += b"\x00" + rgb

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    with open(path, "wb") as f:
        f.write(bytes([137, 80, 78, 71, 13, 10, 26, 10]) + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def hotspots(win):
    """[{x, y, w, h, label, tip}] for every visible control under `win` that has a tooltip."""
    import tkinter.ttk as ttk
    ox, oy = win.winfo_rootx(), win.winfo_rooty()
    out = []

    def walk(w):
        for c in w.winfo_children():
            tip = getattr(c, "_cf_tip", None)
            if tip is not None and c.winfo_viewable() and c.winfo_width() > 4:
                label = ""
                try:
                    label = str(c.cget("text")).strip()
                except Exception:
                    pass
                if not label:
                    try:
                        import cf_help
                        label = cf_help._row_label(c)
                    except Exception:
                        label = ""
                out.append({"x": c.winfo_rootx() - ox, "y": c.winfo_rooty() - oy, "w": c.winfo_width(),
                            "h": c.winfo_height(), "label": label, "tip": tip.text})
            walk(c)
    walk(win)
    return out


def shot(win, name, title, caption, group, hot=True):
    """Capture the client area of this window only (PrintWindow), never the screen."""
    import ctypes
    from ctypes import wintypes
    win.update()
    time.sleep(0.5)
    win.update()
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
    r = wintypes.RECT()
    ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    gdi, usr = ctypes.windll.gdi32, ctypes.windll.user32
    hdc = usr.GetDC(0)
    mdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    gdi.SelectObject(mdc, bmp)
    usr.PrintWindow(hwnd, mdc, 3)                      # PW_CLIENTONLY | PW_RENDERFULLCONTENT

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("a", wintypes.LONG), ("b", wintypes.LONG),
                    ("c", wintypes.DWORD), ("d", wintypes.DWORD)]
    bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(mdc)
    usr.ReleaseDC(0, hdc)
    write_png(os.path.join(OUT, name + ".png"), w, h, bytes(buf))
    MANIFEST[name] = {"file": name + ".png", "w": w, "h": h, "title": title, "caption": caption, "group": group,
                      "hot": hotspots(win) if hot else []}
    print(time.strftime("%H:%M:%S"), "saved", name, w, h, "hotspots", len(MANIFEST[name]["hot"]), flush=True)


def main():
    import tkinter.messagebox as mb
    for fn in ("showinfo", "showwarning", "showerror"):
        setattr(mb, fn, lambda *a, **k: print("  [dialog]", a[:2]))
    mb.askokcancel = mb.askyesno = lambda *a, **k: True
    import cf_builds
    import cf_lab
    import challenge_finder as cfapp
    tmp = os.path.join(tempfile.mkdtemp(), "b.json")
    cf_builds.save.__defaults__ = (tmp,)
    cf_builds.load.__defaults__ = (tmp,)

    class Dlg:
        q = []

        def __init__(self, *a, **k):
            self.result = Dlg.q.pop(0)
    cf_lab.BuildDialog = Dlg

    app = cfapp.App()
    app.geometry("1320x770+20+4")
    pump(app, lambda: app.W is not None and app.planner.mgr_labels, 90)
    app.sims_var.set("10")
    pl, lab = app.planner, app.lab

    # ------------------------------------------------------------------ arena tab
    tab = app.tabs["normal"]
    t = next(t for t in tab.teams if t["manager_name"] == "The Punisher" and t["warriors"])
    tab.pick(t["team_id"], t["warriors"][0]["name"])
    app.nb.select(tab)
    app.update()
    tab.start_scan()
    pump(app, lambda: not (tab.run_thread and tab.run_thread.is_alive()), 300)
    app.update()
    kids = tab.tree.get_children()
    if kids:
        tab.tree.selection_set(kids[0])
    shot(app, "arena_ranked", "Arena tab: ranked targets",
         "Find best challenges has simulated one warrior against everyone it may challenge. Rows are ordered by win %, "
         "then kills. Green rows are 70% or better, red rows are under 40%.", "Arena")
    tab.sub.select(tab.sub.tabs()[1])
    tab.one_cb.current(2 if len(tab.one_cb["values"]) > 2 else 0)
    tab.run_single()
    pump(app, lambda: not tab.run_thread.is_alive(), 120)
    app.update()
    shot(app, "arena_single", "Arena tab: single opponent",
         "Single opponent simulates one chosen matchup and shows wins, kills, how often your warrior dies, the average "
         "fight length and the accept chance.", "Arena")
    tab.sub.select(tab.sub.tabs()[0])
    tab.tree.selection_set(kids[0]) if kids else None
    tab.view_fight()
    app.update()
    fw = [w for w in tab.winfo_children() if w.winfo_class() == "Toplevel"]
    if fw:
        fw[-1].geometry("820x640+80+40")
        shot(fw[-1], "fight_window", "Sample fight window",
             "View a sample fight plays one narrated fight against the selected opponent. The badge shows Win or Loss; "
             "Roll another plays a new one.", "Arena", hot=True)
        fw[-1].destroy()

    # ------------------------------------------------------------------ planner
    lab_ = [m for m in pl.mgr_labels if m.startswith("The Punisher")][0]
    pl.mgr_cb.set(lab_)
    pl._manager_changed()
    app.nb.select(pl)
    pl.scr_var.set("6")
    pl.fin_var.set("8")
    pl.min_var.set("80")
    shot(app, "planner_start", "Team Planner: before the first plan",
         "Pick the arena and manager, then press Build plan. The tab at the bottom, How to use this tab, explains every "
         "control with examples.", "Team Planner")
    pl._toggle_options()
    shot(app, "planner_options", "Team Planner: Options",
         "The Options panel: minimum win %, accept-chance weighting, death penalty, managers to leave out, 0-0-0 rule, "
         "experience matching, champion, avoid list and screening.", "Team Planner")
    pl._toggle_options()
    pl.start()
    pump(app, lambda: pl.run is None and pl.cands, 900)
    app.update()
    kids = pl.tree.get_children()
    if kids:
        pl.tree.selection_set(kids[0])
    shot(app, "planner_plan", "Team Planner: a finished plan",
         "One row per warrior with its opponent's race and record, win %, accept chance and notes. The Change a pick "
         "tab below lists every alternative and who has taken it.", "Team Planner")
    pl.low.select(pl.low.tabs()[1])
    shot(app, "planner_who", "Team Planner: who is in the plan",
         "Click the box in the In column to leave a warrior out, then press Build plan again. Targets in range shows how "
         "many opponents each warrior may legally challenge.", "Team Planner")
    pl.low.select(pl.low.tabs()[2])
    shot(app, "planner_help", "Team Planner: How to use this tab",
         "The built-in instructions, with a worked example, shown until the first plan is built.", "Team Planner")
    pl.low.select(pl.low.tabs()[0])

    # ------------------------------------------------------------------ Loadout Lab
    t = next(t for t in tab.teams if t["manager_name"] == "The Punisher" and t["warriors"])
    lab.select("normal", t["team_id"], t["warriors"][0]["name"])
    app.nb.select(lab)
    rows = lab.sets["Standard"]
    di = lab._default_row_idx(rows)
    rows[di]["activity"] = 3
    lab._refresh_rows()
    shot(app, "lab_loadout", "Loadout Lab: loadout",
         "Edit gear and strategy rows on a copy of the warrior. Original gear is shown in grey beside each box; "
         "the strategy table holds up to 6 rows.", "Loadout Lab")
    opp = sorted({e["team"]["manager_name"] for e in lab.pool})[0]
    lab.mgr_var.set(opp)
    lab._scope_changed()
    app.sims_var.set("10")
    lab.compare()
    pump(app, lambda: not lab.run_thread.is_alive(), 300)
    app.update()
    time.sleep(0.5)
    shot(app, "lab_compare", "Loadout Lab: compare results",
         "The original and modified builds fought the same opponents with the same random seeds. The verdict says "
         "whether the change is real or within simulation noise.", "Loadout Lab")
    for cat in lab.sw_cats:
        lab.sw_cats[cat].set(cat == "Default activity")
    lab.sweep()
    pump(app, lambda: not (lab.run_thread and lab.run_thread.is_alive()), 400)
    app.update()
    time.sleep(0.5)
    lab.res_nb.select(lab.sw_page)
    shot(app, "lab_sweep", "Loadout Lab: auto-sweep",
         "Auto-sweep tries each option in the ticked categories one at a time and ranks them against the unchanged "
         "reference build.", "Loadout Lab")
    for cat in lab.sw_cats:
        lab.sw_cats[cat].set(cat == cf_lab.GRID)
    lab.sweep()
    pump(app, lambda: not (lab.run_thread and lab.run_thread.is_alive()), 600)
    app.update()
    time.sleep(0.5)
    lab.res_nb.select(next(t for t in lab.res_nb.tabs() if lab.res_nb.tab(t, "text") == "Style grid"))
    shot(app, "lab_grid", "Loadout Lab: style grid",
         "A heat map of every style and activity combination for the chosen strategy row. Green cells win the most.",
         "Loadout Lab")
    Dlg.q = [("Calmer default row", "try lower activity first")]
    lab.res_nb.select(lab.ld_page)
    lab.save_build()
    rows[di]["activity"] = 8
    lab._refresh_rows()
    Dlg.q = [("Hard push", "")]
    lab.save_build()
    lab.res_nb.select(lab.sv_page)
    try:
        lab.sv_tree.selection_set(lab.sv_tree.get_children()[-1])
    except Exception:
        pass
    shot(app, "lab_builds", "Loadout Lab: saved builds",
         "Save a loadout under a name and reuse it on any warrior. Load into editor, Load and compare, Edit and "
         "Delete manage the list.", "Loadout Lab")

    # ------------------------------------------------------------------ settings
    app.server_url_var.set("https://your-server.example.com")
    app.nb.select(app.settings_tab)
    app.update()
    shot(app, "settings", "Settings tab",
         "Folders, the Server group for fetching data away from home, the strategy templates folder and the "
         "simulation settings. The tab scrolls on small screens.", "Settings")
    app.destroy()


if __name__ == "__main__":
    mp.freeze_support()
    os.makedirs(OUT, exist_ok=True)
    sj = os.path.join(APP, "settings.json")
    bk = os.path.join(tempfile.gettempdir(), "settings_backup_report.json")
    shutil.copy2(sj, bk)
    try:
        main()
    finally:
        shutil.copy2(bk, sj)
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(MANIFEST, f, indent=1)
    print("manifest written; settings restored")
    os._exit(0)
