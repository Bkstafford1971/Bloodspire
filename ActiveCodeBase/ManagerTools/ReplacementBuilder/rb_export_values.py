"""rb_export_values.py - hand the measured combat values to the Manager Tools (PlayerTools/skill_values.json).

    python rb_export_values.py [output file]

Writes, from game_curves.json (made by rb_curves.py): the worth of one more skill level (win-rate points) for the weapon skill
and each other combat skill, and for each race the worth curve of every attribute level. The Training Planner uses them to
rank training sessions by what they are worth in a fight, not just by hand-set labels. Re-run it after rb_curves.py.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rb_game  # noqa: E402
import rb_train  # noqa: E402

DEFAULT_OUT = os.path.normpath(os.path.join(HERE, "..", "PlayerTools", "skill_values.json"))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT
    game = rb_game.load(rb_game.default_engine_dir() or None)
    pr = rb_train.Prior(os.path.join(HERE, "game_curves.json"), game=game)
    races = sorted(pr.curves["races"])
    data = {
        "kind": "bloodspire_measured_values", "made": time.strftime("%Y-%m-%d"),
        "note": "Win-rate percentage points, measured by replaying real warriors in the game's combat engine (rb_curves.py).",
        "skill_per_level": {k: round(v["per_level"], 3) for k, v in pr.skills.items()},
        "skill_samples": {k: v["n"] for k, v in pr.skills.items()},
        "attr_curve": {r: {a: {str(v): round(pr.combat(r, a)[v], 2) for v in range(3, 26)} for a in rb_train.TRAINABLE} for r in races},
        "attr_curve_all": {a: {str(v): round(pr.combat(None, a)[v], 2) for v in range(3, 26)} for a in rb_train.TRAINABLE},
        # INT also makes every later skill session more likely to succeed (rb_train.Prior); this is the approximate career worth of one point
        "attr_training_extra": {"intelligence": round((pr.extra("Human", "intelligence", 15) - pr.extra("Human", "intelligence", 9)) / 6.0, 2),
                                "constitution": round((pr.extra("Human", "constitution", 15) - pr.extra("Human", "constitution", 9)) / 6.0, 2)},
        "opponents": pr and getattr(pr, "levels", None) and None,
    }
    data.pop("opponents")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    print("wrote", out)
    print("skills:", sorted(data["skill_per_level"].items(), key=lambda t: -t[1])[:6], "extra:", data["attr_training_extra"])


if __name__ == "__main__":
    main()
