"""Player Doctor - pick a manager, see in plain English whether their teams will play and what is wrong.

For the league host.  STRICTLY READ-ONLY: it reads the server's saves folder and never writes, moves or deletes anything,
and it never shows passwords, hashes or e-mail addresses.  It needs the real server saves (it will not run on a copy of
the tools that has no manager registry).

    python player_doctor.py                       the window (the Manager Hub starts it this way)
    python player_doctor.py "The Punisher"        the window, with that manager already selected
    python player_doctor.py --text "Punisher"     plain-text report in the console (no window)
    python player_doctor.py --list                list the human managers and how healthy each looks
    python player_doctor.py --saves C:\\path\\to\\saves

Left: every human manager, worst first (red = a team will not play, amber = look at it, green = fine).
Right: what is wrong and how to fix it, each team with a verdict, the account, recent activity, and a friendly draft
message you can copy and send to the player (it is never sent for you).  Standard library only.
"""
import argparse
import os
import sys
import threading
import queue

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                     # the ManagerTools folder
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(TOOLS, "ChallengeFinder"))
sys.path.insert(0, TOOLS)

import doctor_core as core  # noqa: E402
import tool_paths  # noqa: E402


def find_saves(arg):
    if arg:
        return arg
    try:
        return tool_paths.saves_dir()
    except Exception:
        return ""


# ------------------------------------------------------------------------------------------------ console modes
def run_text(saves, who):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if not core.is_server_saves(saves):
        print("This needs the real server saves folder (with the manager registry). Found: %s" % (saves or "nothing"))
        return 2
    if not who:
        rows = core.overview(saves)
        print("Human managers (%d), worst first:" % len(rows))
        for r in rows:
            print("  %-4s %-26s %-5s %s" % (r["id"], r["name"], r["level"].upper(),
                                            "%d problem(s), %d to check" % (r["bad"], r["warn"])))
        return 0
    mid, hits = core.find_manager(saves, who)
    if not mid:
        if hits:
            print("'%s' matches more than one manager:" % who)
            for h in hits:
                print("  %-4s %s" % (h, core.human_managers(saves)[h].get("manager_name")))
        else:
            print("No manager matches '%s'." % who)
        return 1
    print(core.render_text(core.diagnose(saves, mid)))
    return 0


# ------------------------------------------------------------------------------------------------ the window
def run_gui(saves, who):
    import tkinter as tk
    from tkinter import ttk
    import cf_theme as theme

    root = tk.Tk()
    root.title("Player Doctor")
    root.geometry("1240x780")
    root.minsize(980, 600)
    theme.apply(root)

    GOOD = "#6DBB63"
    LEVEL_FG = {"bad": theme.BLOOD_TXT, "warn": theme.BRASS, "info": theme.DUST, "ok": GOOD}
    LEVEL_BG = {"bad": theme.BAD_BG, "warn": "#33290F", "info": theme.SLAB, "ok": theme.GOOD_BG}
    LEVEL_WORD = {"bad": "Problem", "warn": "Check", "info": "Note", "ok": "OK"}

    state = {"rows": [], "by_id": {}, "current": None, "q": queue.Queue()}

    # ---- header
    top = ttk.Frame(root, padding=(16, 12, 16, 6))
    top.pack(fill="x")
    ttk.Label(top, text="PLAYER DOCTOR", font=("Georgia", 18, "bold"), foreground=theme.BRASS).pack(side="left")
    sub = ttk.Label(top, text="", style="Hint.TLabel")
    sub.pack(side="left", padx=18, pady=(8, 0))
    ttk.Button(top, text="Refresh", command=lambda: start_scan()).pack(side="right")
    ttk.Label(top, text="Read-only: nothing here changes any game file", style="Hint.TLabel").pack(side="right", padx=14)

    body = ttk.PanedWindow(root, orient="horizontal")
    body.pack(fill="both", expand=True, padx=12, pady=(0, 10))

    # ---- left: managers
    left = ttk.Frame(body, padding=(4, 4, 8, 4))
    body.add(left, weight=0)
    ttk.Label(left, text="Managers", style="Big.TLabel").pack(anchor="w", pady=(0, 6))
    sv = tk.StringVar()
    ent = ttk.Entry(left, textvariable=sv)
    ent.pack(fill="x", pady=(0, 6))
    mtree = ttk.Treeview(left, columns=("issues",), show="tree headings", selectmode="browse", height=20)
    mtree.heading("#0", text="Manager")
    mtree.heading("issues", text="Status")
    mtree.column("#0", width=190, stretch=True)
    mtree.column("issues", width=100, stretch=False)
    for lv, col in LEVEL_FG.items():
        mtree.tag_configure(lv, foreground=col)
    mtree.pack(fill="both", expand=True)
    legend = ttk.Label(left, text="red = a team will not play\namber = worth a look\ngrey/green = fine",
                       style="Hint.TLabel", justify="left")
    legend.pack(anchor="w", pady=(8, 0))

    # ---- right
    right = ttk.Frame(body, padding=(8, 4, 4, 4))
    body.add(right, weight=1)
    banner = tk.Label(right, text="Scanning...", anchor="w", padx=14, pady=10, font=("Georgia", 13, "bold"),
                      bg=theme.SLAB, fg=theme.BONE, justify="left", wraplength=800)
    banner.pack(fill="x", pady=(0, 8))
    nb = ttk.Notebook(right)
    nb.pack(fill="both", expand=True)

    def text_tab(title):
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=title)
        t = tk.Text(f, wrap="word", font="CFBody", padx=10, pady=8, state="disabled", cursor="arrow")
        sb = ttk.Scrollbar(f, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        return f, t

    def set_text(widget, txt):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", txt)
        widget.configure(state="disabled")

    # tab 1: what's wrong
    f_find, t_find = text_tab("What is wrong")
    for lv, col in LEVEL_FG.items():
        t_find.tag_configure("lv_" + lv, foreground=col, font="CFBold")
    t_find.tag_configure("fix", foreground=theme.BRASS, lmargin1=24, lmargin2=24)
    t_find.tag_configure("body", lmargin1=0, lmargin2=0, spacing3=2)
    t_find.tag_configure("dim", foreground=theme.DUST)

    # tab 2: teams
    f_team = ttk.Frame(nb, padding=6)
    nb.add(f_team, text="Teams")
    cols = ("verdict", "active", "run", "streak", "last", "why")
    ttree = ttk.Treeview(f_team, columns=cols, show="tree headings", selectmode="browse", height=6)
    ttree.heading("#0", text="Team")
    for c, txt, w in (("verdict", "Will it play?", 150), ("active", "Active", 55), ("run", "Run next", 70),
                      ("streak", "Auto-carried", 90), ("last", "Last turn", 70), ("why", "Why", 420)):
        ttree.heading(c, text=txt)
        ttree.column(c, width=w, stretch=(c == "why"), anchor="w")
    ttree.column("#0", width=210, stretch=False)
    for lv, bgc in (("bad", theme.BAD_BG), ("warn", "#33290F"), ("ok", theme.GOOD_BG), ("info", theme.SLAB)):
        ttree.tag_configure(lv, background=bgc)
    ttree.pack(fill="x")
    ttk.Label(f_team, text="Roster of the selected team", style="Big.TLabel").pack(anchor="w", pady=(10, 4))
    rtree = ttk.Treeview(f_team, columns=("record", "notes"), show="tree headings", selectmode="none", height=7)
    rtree.heading("#0", text="Slot / warrior")
    rtree.heading("record", text="W-L")
    rtree.heading("notes", text="Notes")
    rtree.column("#0", width=260, stretch=False)
    rtree.column("record", width=70, stretch=False)
    rtree.column("notes", width=400, stretch=True)
    rtree.tag_configure("open", background=theme.BAD_BG)
    rtree.tag_configure("inactive", foreground=theme.DUST)
    rtree.pack(fill="x")
    spire_lbl = ttk.Label(f_team, text="", foreground=theme.BONE, justify="left", wraplength=820)
    spire_lbl.pack(anchor="w", pady=(8, 0))

    # tab 3: account and activity
    f_acct, t_acct = text_tab("Account and activity")
    t_acct.tag_configure("h", foreground=theme.BRASS, font="CFSerifSmall", spacing1=8, spacing3=2)

    # tab 4: message
    f_msg = ttk.Frame(nb, padding=6)
    nb.add(f_msg, text="Message to player")
    ttk.Label(f_msg, text="A draft you can edit, copy and send yourself. Nothing is ever sent for you.",
              style="Hint.TLabel").pack(anchor="w", pady=(0, 6))
    t_msg = tk.Text(f_msg, wrap="word", font="CFBody", padx=10, pady=8, height=16)
    t_msg.pack(fill="both", expand=True)
    mbar = ttk.Frame(f_msg)
    mbar.pack(fill="x", pady=(8, 0))
    copied = ttk.Label(mbar, text="", style="Hint.TLabel")

    def copy_to_clipboard(txt, note):
        root.clipboard_clear()
        root.clipboard_append(txt)
        copied.configure(text=note)
        root.after(2500, lambda: copied.configure(text=""))

    ttk.Button(mbar, text="Copy message", style="Accent.TButton",
               command=lambda: copy_to_clipboard(t_msg.get("1.0", "end").strip(), "Message copied.")).pack(side="left")
    copied.pack(side="left", padx=12)

    # tab 5: full report
    f_full, t_full = text_tab("Full report")
    fbar = ttk.Frame(f_full)
    ttk.Button(fbar, text="Copy full report",
               command=lambda: copy_to_clipboard(state.get("full", ""), "Report copied.")).pack(side="left")
    fbar.pack(side="bottom", fill="x", pady=(6, 0))

    # ---- filling the right side
    def show(mid):
        row = state["by_id"].get(mid)
        if not row:
            return
        d = row["diag"]
        state["current"] = mid
        lv = d["level"]
        probs = len([f for f in d["findings"] if f["level"] == "bad"])
        checks = len([f for f in d["findings"] if f["level"] == "warn"])
        if d.get("inactive"):
            head = "%s: looks inactive (no uploads or activity for 2+ weeks)" % d["name"]
        elif lv == "bad":
            head = "%s: %d problem(s) to fix" % (d["name"], probs) + (" and %d to check" % checks if checks else "")
        elif lv == "warn":
            head = "%s: %d thing(s) worth checking" % (d["name"], checks)
        else:
            head = "%s: all teams are set to play" % d["name"]
        n_play = len([t for t in d["teams"] if t["verdict"].startswith("PLAYS")])
        banner.configure(text="%s   (%d of %d teams will play turn %s)" % (head, n_play, len(d["teams"]), d["turn"]),
                         bg=LEVEL_BG.get(lv, theme.SLAB), fg=LEVEL_FG.get(lv, theme.BONE))

        # what is wrong
        t_find.configure(state="normal")
        t_find.delete("1.0", "end")
        shown = [f for f in d["findings"] if f["level"] != "ok"]
        if not shown:
            t_find.insert("end", "Nothing wrong found.\n", "lv_ok")
            t_find.insert("end", "Every team is set to play turn %s and there is no upload trouble in the log.\n" % d["turn"], "body")
        for f in shown:
            t_find.insert("end", LEVEL_WORD[f["level"]].upper() + "  ", "lv_" + f["level"])
            t_find.insert("end", f["text"] + "\n", "body")
            if f["fix"]:
                t_find.insert("end", "What to do: " + f["fix"] + "\n", "fix")
            t_find.insert("end", "\n")
        t_find.configure(state="disabled")

        # teams
        ttree.delete(*ttree.get_children())
        for t in d["teams"]:
            ttree.insert("", "end", iid=str(t["id"]), text="%s  %s" % (t["id"], t["name"]) + ("  *" if t["autopilot"] else ""),
                         values=(t["verdict"], "%d/5" % t["active"], "ON" if t["run_next"] else "OFF",
                                 "%s of %d" % (t["streak"], core.AUTO_RUN_TURN_LIMIT), t["last_run"] if t["last_run"] is not None else "-",
                                 " ".join(t["reasons"])), tags=(t["level"],))
        kids = ttree.get_children()
        if kids:
            ttree.selection_set(kids[0])
            show_roster(kids[0])
        else:
            show_roster(None)

        # account and activity
        a, ap, act = d["account"], d["autopilot"], d["activity"]
        t_acct.configure(state="normal")
        t_acct.delete("1.0", "end")

        def sec(title):
            t_acct.insert("end", title + "\n", "h")

        sec("Account")
        t_acct.insert("end", "Registered: %s\nLast upload: %s%s\nClient: %s (league minimum %s%s)\nResults downloaded up to turn: %s\n" % (
            a["registered"], a["last_upload"] or "never",
            "  (%s days ago)" % a["days_since_upload"] if a["days_since_upload"] is not None else "",
            a["client_version"] or "not recorded", a["min_client_version"], ", enforced" if a["enforced"] else "",
            a["last_downloaded_turn"]))
        if a["reset_unacknowledged"]:
            t_acct.insert("end", "Has not yet acknowledged the latest league reset notice.\n")
        if a["rerun_unacknowledged"]:
            t_acct.insert("end", "Has not yet acknowledged the latest turn re-run notice.\n")
        sec("Autopilot")
        t_acct.insert("end", ("On the autopilot list.\n" if ap["on_list"] else "Not on autopilot.\n") +
                      "".join("%s\n" % n for n in ap["notes"]))
        sec("Activity, last %d days  (%d events)" % (act["days"], act["total"]))
        t_acct.insert("end", ", ".join("%s %d" % kv for kv in sorted(act["counts"].items(), key=lambda kv: -kv[1])) or "none")
        t_acct.insert("end", "\n")
        if act["problems"]:
            sec("Problem events")
            for when, what, det in act["problems"]:
                t_acct.insert("end", "%s  %-16s %s\n" % (when, what, det))
        sec("Most recent")
        for when, what, det in reversed(act["recent"]):
            t_acct.insert("end", "%s  %-16s %s\n" % (when, what, det))
        t_acct.configure(state="disabled")

        set_text(t_full, core.render_text(d))
        state["full"] = core.render_text(d)
        t_msg.delete("1.0", "end")
        t_msg.insert("1.0", core.player_message(d))

    def show_roster(tid):
        rtree.delete(*rtree.get_children())
        spire_lbl.configure(text="")
        row = state["by_id"].get(state["current"])
        if not row or tid is None:
            return
        t = next((x for x in row["diag"]["teams"] if str(x["id"]) == str(tid)), None)
        if not t:
            return
        for r in t["roster"]:
            tags = []
            if "open" in r["tags"]:
                tags.append("open")
            elif not r["active"]:
                tags.append("inactive")
            rtree.insert("", "end", text="slot %d   %s" % (r["slot"], r["name"]),
                         values=("%s-%s" % (r["w"], r["l"]) if r["w"] != "" else "", ", ".join(x for x in r["tags"] if x != "open")),
                         tags=tuple(tags))
        lines = ["Why: %s" % (" ".join(t["reasons"]) or "-")]
        if t.get("fix"):
            lines.append("What to do: %s" % t["fix"])
        u = t["upload"]
        lines.append("Upload for turn %s: %s" % (row["diag"]["turn"],
                     ("%s (%s)" % (u.get("kind", u.get("status")), u.get("when", "")) if u.get("exists") else "none yet")))
        if t["history"]:
            lines.append("Recent turns (wins-losses): " + "   ".join("T%s %s-%s" % h for h in t["history"]))
        for s in t["spire"]:
            lines.append(core.spire_line(s))
        spire_lbl.configure(text="\n".join(lines))

    ttree.bind("<<TreeviewSelect>>", lambda e: (show_roster(ttree.selection()[0]) if ttree.selection() else None))

    # ---- manager list
    def refill_list(*_):
        q = sv.get().strip().lower()
        keep = state["current"]
        mtree.delete(*mtree.get_children())
        for r in state["rows"]:
            if q and q not in r["name"].lower() and q != r["id"]:
                continue
            word = ("inactive" if r["inactive"] else
                    "%d problem(s)" % r["bad"] if r["level"] == "bad" else
                    "%d to check" % r["warn"] if r["level"] == "warn" else "OK")
            mtree.insert("", "end", iid=r["id"], text="  " + r["name"], values=(word,),
                         tags=("info" if r["inactive"] else r["level"],))
        if keep and mtree.exists(keep):
            mtree.selection_set(keep)

    sv.trace_add("write", refill_list)
    mtree.bind("<<TreeviewSelect>>", lambda e: (show(mtree.selection()[0]) if mtree.selection() else None))

    # ---- scanning (in a thread so the window stays alive)
    def start_scan():
        banner.configure(text="Scanning the league...", bg=theme.SLAB, fg=theme.BONE)

        def work():
            try:
                state["q"].put(("ok", core.overview(saves)))
            except Exception as e:  # never let a thread die silently
                state["q"].put(("err", "%s: %s" % (type(e).__name__, e)))
        threading.Thread(target=work, daemon=True).start()
        root.after(150, poll)

    def poll():
        try:
            kind, payload = state["q"].get_nowait()
        except queue.Empty:
            root.after(150, poll)
            return
        if kind == "err":
            banner.configure(text="Could not scan: %s" % payload, bg=theme.BAD_BG, fg=theme.BLOOD_TXT)
            return
        state["rows"] = payload
        state["by_id"] = {r["id"]: r for r in payload}
        any_row = payload[0]["diag"] if payload else {}
        sub.configure(text="League turn %s (%s)   |   %d managers   |   %d need attention" % (
            any_row.get("turn"), any_row.get("turn_state"), len(payload),
            len([r for r in payload if r["level"] in ("bad", "warn") and not r["inactive"]])))
        refill_list()
        target = state["current"] or state.get("want")
        if target and target in state["by_id"]:
            mtree.selection_set(target)
            mtree.see(target)
        elif payload:
            first = payload[0]["id"]
            mtree.selection_set(first)
        show(mtree.selection()[0] if mtree.selection() else (payload[0]["id"] if payload else None))

    if who:
        mid, hits = core.find_manager(saves, who)
        state["want"] = mid
        if not mid and hits:
            sv.set(who)
    start_scan()
    ent.focus_set()
    root.mainloop()
    return 0


def run_refusal(saves):
    """A small window that explains why there is nothing to show (not the server's saves)."""
    import tkinter as tk
    from tkinter import ttk
    import cf_theme as theme
    root = tk.Tk()
    root.title("Player Doctor")
    root.geometry("560x220")
    theme.apply(root)
    ttk.Label(root, text="Player Doctor needs the league server's saves", font=("Georgia", 14, "bold"),
              foreground=theme.BRASS).pack(pady=(24, 8), padx=20, anchor="w")
    ttk.Label(root, text="It looks at every manager's account, so it only works on the machine that runs the "
                         "league (the saves folder with the manager registry).\n\nSaves folder tried: %s" % (saves or "none found"),
              wraplength=500, justify="left").pack(padx=20, anchor="w")
    ttk.Button(root, text="Close", command=root.destroy).pack(pady=18)
    root.mainloop()
    return 2


def main():
    ap = argparse.ArgumentParser(description="Read-only diagnosis of a manager's account and teams.")
    ap.add_argument("manager", nargs="?", help="manager name (or part of it) or id")
    ap.add_argument("--text", action="store_true", help="print the report in the console instead of opening a window")
    ap.add_argument("--list", action="store_true", help="list managers and their health, then exit")
    ap.add_argument("--saves", default="", help="saves folder (default: the Hub's / auto-detected)")
    args = ap.parse_args()
    saves = find_saves(args.saves)
    if args.list or args.text:
        return run_text(saves, None if args.list else args.manager)
    if not saves or not core.is_server_saves(saves):
        return run_refusal(saves)
    return run_gui(saves, args.manager)


if __name__ == "__main__":
    sys.exit(main())
