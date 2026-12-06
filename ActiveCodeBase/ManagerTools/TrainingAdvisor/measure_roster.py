"""Measure every living warrior of one manager by fighting and write the plans to a text file.

    python measure_roster.py [manager] [fights per test]

Same code as the Training Advisor's "Measure all listed" button. Reads saves, writes only the report file.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "OpponentIntel"), os.path.join(ROOT, "ChallengeFinder")):
    sys.path.insert(0, p)

if __name__ == "__main__":
    import oi_profiles as P
    import ta_model as M
    import ta_sim as S
    manager = sys.argv[1] if len(sys.argv) > 1 else "Ilneval"
    per_test = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
    saves = os.path.join(ROOT, "ChallengeFinder", "server_data")
    eng = M.Engine(ROOT)
    world = P.load_world(saves)
    rows = [wp for t in world["teams"] if t.manager.lower() == manager.lower() for wp in t.warriors
            if wp.race != "Monster" and not wp.raw.get("is_dead") and not wp.raw.get("is_retired")]
    rows.sort(key=lambda w: (w.team_id, w.name))
    out_txt = os.path.join(HERE, "measured_plans_%s.txt" % manager.replace(" ", "_"))
    out_json = os.path.join(HERE, "measured_plans_%s.json" % manager.replace(" ", "_"))
    parts, data, t0 = [], {}, time.time()
    for n, wp in enumerate(rows, 1):
        a = M.analyze(eng, wp.raw)
        meas, info = S.measure(eng, ROOT, saves, wp.arena, wp.team_id, wp.raw, a.items, per_test=per_test)
        if info.get("error"):
            print("%d/%d %s: %s" % (n, len(rows), wp.name, info["error"]), flush=True)
            parts.append("%s: could not measure (%s)" % (wp.name, info["error"]))
            continue
        b = M.analyze(eng, wp.raw, 10, S.blend(a.items, meas), meas)
        head = "[%s, %s, base win rate %.0f%% over %d opponents]" % (wp.team_name, wp.arena, info["base"] * 100, info["opponents"])
        parts.append(head + "\n" + M.render_text(b))
        data[wp.name] = {"team": wp.team_name, "arena": wp.arena, "base_win": round(info["base"], 3),
                         "next": [i.key for i, _ in b.best_queue],
                         "queue_now": [(nm, v) for nm, _it, v in b.queue],
                         "wasted": [(i.key, i.level) for i in b.wasted],
                         "measured": {k: v for k, v in meas.items()}}
        print("%d/%d %s done (%.0fs elapsed)" % (n, len(rows), wp.name, time.time() - t0), flush=True)
        with open(out_txt, "w", encoding="utf-8") as f:
            f.write(("\n\n" + "=" * 78 + "\n\n").join(parts))
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    print("ALL DONE in %.0fs -> %s" % (time.time() - t0, out_txt), flush=True)
