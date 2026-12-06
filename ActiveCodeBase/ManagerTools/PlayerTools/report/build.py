"""Assemble the HTML report from the tool modules."""
import os
import re
import time

from . import html as H


def detect_client_version(root):
    """Best effort: the Players Guide in the save folder often states the client version."""
    try:
        p = os.path.join(root, "guides", "Bloodspire_Players_Guide.html")
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(400000)
        m = re.search(r"version\s+v?(\d+\.\d+\.\d+)", head, re.I)
        return m.group(1) if m else None
    except OSError:
        return None


def overview(ds, rules):
    s = ds.stats
    eng = rules.engine or {}
    cv = detect_client_version(ds.root)
    warn = []
    if eng.get("game_version") and cv and eng["game_version"] != cv:
        warn.append(f"The bundled game engine is version {eng['game_version']} but your save folder is from client {cv}. "
                    "Run refresh_engine.py before trusting the simulator or the rule tables.")
    if not eng:
        warn.append("Engine snapshot not found (PlayerTools/engine). Run refresh_engine.py.")
    turns = sorted({r["turn"] for r in ds.results if r["arena"] == "normal"})
    out = ["<h2>Overview</h2>"]
    for w in warn:
        out.append(H.card(H.esc(w), "warn"))
    rows = [["Manager", ds.manager_name or "Not found in the folder", "The manager account these files belong to."],
            ["Teams (normal / Elite / Soul Spire)", f'{s["teams"]["normal"]} / {s["teams"]["elite"]} / {s["teams"]["veteran"]}',
             "How many of your teams were found in each arena."],
            ["Result files read", s["result_files"], "One file per team per turn, holding that turn's fights, training and team snapshot."],
            ["Bouts (fights fought)", s["bouts"], "Every individual fight found in those files. This is the base for all win rates."],
            ["Fight logs parsed", f'{s["fights_parsed_ok"]} of {s["fights"]}',
             "Fights whose play-by-play text could be read. Opponent gear and hit areas come from these."],
            ["Training lines", s["training_events"], "Each training attempt your warriors made, used to check the training formula."],
            ["Scout reports", s["scout_reports"], "Street-scout reports you have received about other warriors."],
            ["Newsletters", s["newsletters"], "Weekly league newsletters: tier ladder and standings."],
            ["Turns covered (normal arena)", f"{turns[0]}-{turns[-1]}" if turns else "none", "First and last turn with data."],
            ["Last turn run (settings)", ds.last_turn_ran, "The most recent turn your client reports having run."],
            ["Game engine snapshot", f'{eng.get("game_version", "-")} ({eng.get("generated", "-")})',
             "The game version the simulator's combat engine was copied from."],
            ["Save folder client version (best guess)", cv or "Not stated in this folder",
             "The client version this folder came from. If it differs from the engine snapshot, refresh the engine before trusting the simulator."],
            ["Load time", f'{s["seconds"]} s', "How long reading and parsing the folder took."]]
    out.append(H.table(["Item", "Value", "What it means"], rows, sortable=False, explain=False))
    out.append("<p class='dim'>These tools read only the files in your save folder plus a rules snapshot written from the game code. "
               "Anything the game does not save locally (opponent skills, stats and strategies) is never shown as fact.</p>")
    return "".join(out)


def build_report(ds, rules, tool_modules, out_dir, opts=None, progress=None):
    """tool_modules: list of (tab_id, label, module). Returns path of the written HTML file."""
    say = progress or (lambda m, f=None: None)
    tabs = [("overview", "Overview", overview(ds, rules))]
    n = len(tool_modules)
    for i, (tid, label, mod) in enumerate(tool_modules):
        say(f"Analyzing: {label}...", 0.6 + 0.35 * i / max(1, n))
        try:
            data = mod.analyze(ds, rules, opts)
            try:
                body = mod.render(data, ds, rules)
            except TypeError:
                body = mod.render(data, ds)
        except Exception as e:                      # one broken tool must not kill the report
            import traceback
            body = H.card("<b class='bad'>This section failed.</b><pre>" + H.esc(traceback.format_exc()) + "</pre>", "warn")
        tabs.append((tid, label, body))
    title = "Bloodspire Manager Tools"
    sub = f"{ds.manager_name} - generated {time.strftime('%Y-%m-%d %H:%M')} - {ds.root}"
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "BloodspireReport.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(H.page(title, sub, tabs))
    return path
