"""Local simulator service: serves the report on 127.0.0.1 and runs what-if labs / single fights on request.

Only listens on the loopback address. Everything here is read-only with respect to your save folder.
"""
import json
import os
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bsdata.fightlog import parsed_fighter
from tools import sim as S
from tools.intel import scouted, latest_ladder

LABS = [
    {"id": "duel", "name": "Duel: how does my warrior do right now?",
     "text": "Fights the warrior exactly as saved against the chosen opponent(s) and reports the win rate. Start here."},
    {"id": "style", "name": "Style lab: which fighting style wins most?",
     "text": "Replays the same fights with each of the 15 fighting styles in the default-loop row (everything else unchanged)."},
    {"id": "activity", "name": "Activity lab: how aggressive should I be?",
     "text": "Tries activity levels 0-9 with the current style. Higher = more attacking, lower = more guarding."},
    {"id": "aim", "name": "Aim lab: which aiming point is best?",
     "text": "Tries each aiming point (head, chest, arms, legs...) with the current style."},
    {"id": "armor", "name": "Armor lab: which armor and helm?",
     "text": "Swaps in every armor and helm tier. Shows what protection is worth against the weight and fatigue it costs."},
    {"id": "weapon", "name": "Weapon lab: which weapon?",
     "text": "Tries every weapon, assuming the warrior has the same skill level in it as in the current weapon. Shows weapon quality, not retraining time."},
    {"id": "train", "name": "Training lab: which skill to train next?",
     "text": "Adds +1 level to each non-maxed skill one at a time. The biggest gain is the best next train."},
]


class SimService:
    def __init__(self, ds, rules):
        self.ds, self.rules = ds, rules
        self.lock = threading.Lock()                # random.seed is global: one simulation at a time
        S.load_saved_factor()
        self.live = S.live_dicts(ds)
        self.keys = sorted(self.live)
        self.template = next(iter(self.live.values())) if self.live else None
        if self.template:
            S.set_context(rules, self.template)
        self.scouts = [s for s in scouted(ds) if s["name"]]
        self.faced = self._faced()
        self._field = {}
        self.ladders = {}
        for a in ("normal", "elite", "veteran"):
            try:
                _t, nl = latest_ladder(ds, a)
            except Exception:
                nl = None
            names = rules.ARENA_TIER_NAMES[a]
            self.ladders[a] = {e["name"].lower(): dict(e, idx=names.index(e["tier"]) if e["tier"] in names else None)
                               for e in ((nl or {}).get("ladder") or [])}
        self.my_teams = {str(t.get("team_name", "")).lower() for ts in ds.teams.values() for t in ts.values()}
        self.my_ids = set(ds.team_ids)

    # ------------------------------------------------------------------------------------ catalogue
    def _faced(self):
        idx = {(r["arena"], r["turn"], r["team_id"]): r for r in self.ds.results}
        out = {}
        for b in self.ds.bouts:
            rec = idx.get((b["arena"], b["turn"], b["team_id"]))
            f = rec["fights"].get(str(b.get("fight_id"))) if rec else None
            if not f or not f["parsed"].get("ok"):
                continue
            fi = parsed_fighter(f["parsed"], b.get("opponent_name"))
            if not fi:
                continue
            key = ((b.get("opponent_name") or "").lower(), b["arena"])
            e = out.setdefault(key, {"name": b.get("opponent_name"), "n": 0, "turn": -1, "arena": b["arena"]})
            e["n"] += 1
            if b["turn"] >= e["turn"]:
                e.update(turn=b["turn"], fi=fi, race=b.get("opponent_race") or fi.get("race"),
                         fights=(b.get("opponent_wins") or 0) + (b.get("opponent_losses") or 0))
        return sorted(out.values(), key=lambda e: (-e["n"], e["name"] or ""))

    def options(self):
        r = self.rules
        weapons = sorted(w["display"] for w in r.weapons.values() if not w.get("is_shield"))
        shields = sorted(w["display"] for w in r.weapons.values() if w.get("is_shield"))
        return {
            "warriors": [{"id": f"{t}|{n}", "arena": self._arena_of(self.live[(t, n)]), "label": f"{n} (team {t})",
                          "tier": self._my_tier(self.live[(t, n)])} for (t, n) in self.keys],
            "labs": LABS,
            "opponents": {
                "field": "League field: the 25 opponents you have faced most (one fight set against each)",
                "scouts": [{"id": str(i), "arena": self._scout_arena(s), "ok": self._valid_arena_name(self._scout_arena(s), s["name"]),
                            "tier": self._tier_of_name(self._scout_arena(s), s["name"]),
                            "label": f"{s['name']} ({s['team']}, {s['fights']} fights, seen: {s['style'] or 'style unknown'})"}
                           for i, s in enumerate(self.scouts)],
                "faced": [{"id": str(i), "arena": e["arena"], "tier": self._tier_of_name(e["arena"], e["name"]), "label": f"{e['name']} ({(e['race'] + ', ') if e['race'] else ''}faced {e['n']}x)"}
                          for i, e in enumerate(self.faced)],
                "ladder": self._ladder_options(),
                "mine": [{"id": f"{t}|{n}", "arena": self._arena_of(self.live[(t, n)]), "label": f"{n} (team {t})"}
                         for (t, n) in self.keys],
                "custom": {"races": [x for x in r.d["races"] if x not in ("Monster", "Peasant")], "weapons": weapons,
                           "shields": shields, "armor": ["None"] + r.d["armor_tiers"], "helms": ["None"] + r.d["helm_tiers"],
                           "styles": r.d["styles"]},
            },
            "factor": S.OPP_TRAIN_FACTOR,
            "source": {"folder": self.ds.root, "manager": self.ds.manager_name},
        }

    @staticmethod
    def _arena_of(w):
        return w.get("current_arena") or "normal"

    @staticmethod
    def _scout_arena(s):
        a = s.get("arena") or "normal"
        return a if a in ("normal", "elite", "veteran") else "normal"

    def _ladder_options(self):
        known_faced = {(e["name"] or "").lower() + "|" + e["arena"] for e in self.faced}
        known_scout = {(x["name"] or "").lower() + "|" + self._scout_arena(x) for x in self.scouts}
        out = []
        for a, lad in self.ladders.items():
            for nm, e in lad.items():
                idx = self._tier_of_name(a, e["name"])
                if idx is None or idx == 0:
                    continue
                k = nm + "|" + a
                how = "fought" if k in known_faced else ("scouted" if k in known_scout else "")
                out.append({"id": e["name"], "arena": a, "tier": idx, "known": how, "rec": e["rec"],
                            "label": f"{e['name']} - {e['tier'].title()}, REC {e['rec']}, {e['w']}-{e['l']}-{e['k']}, {e['team']}"
                                     + (f" ({how} before: details known)" if how else " (never fought: set their gear below)")})
        out.sort(key=lambda x: (x["arena"], -x["rec"], x["id"]))
        return out

    def _tier_of_name(self, arena, name):
        e = self.ladders.get(arena, {}).get((name or "").lower())
        if not e or e.get("idx") is None:
            return None
        if e.get("team_id") in self.my_ids or str(e.get("team", "")).lower() in self.my_teams:
            return None          # one of your own teams: never matched against you
        return e["idx"]

    def _valid_arena_name(self, arena, name):
        return self._tier_of_name(arena, name) is not None

    def _my_tier(self, w):
        a = self._arena_of(w)
        name, _ = self.rules.tier_of(w.get("recognition", 0), a)
        return self.rules.ARENA_TIER_NAMES[a].index(name)

    def _valid_name(self, me, name):
        """Could this opponent be matched with `me` in the current turn? (match rules from matchmaking.py)
        Must be active on this arena's latest ladder, not on one of your teams, not the champion, and within one tier."""
        a = self._arena_of(me)
        e = self.ladders.get(a, {}).get((name or "").lower())
        if not e or e.get("idx") is None or e["idx"] == 0:
            return False
        if e.get("team_id") in self.my_ids or str(e.get("team", "")).lower() in self.my_teams:
            return False
        return abs(e["idx"] - self._my_tier(me)) <= 1

    # ------------------------------------------------------------------------------------ builders
    def _me_by_name(self, name):
        return next(w for w in self.live.values() if w.get("name") == name)

    def _me(self, wid):
        t, n = wid.split("|", 1)
        return self.live[(int(t), n)]

    def _opponents(self, spec, arena="normal", me=None):
        kind, ref = spec.get("kind"), spec.get("ref")
        r, tpl = self.rules, self.template
        names = {"normal": "Regular arena", "elite": "Elite Spire", "veteran": "Soul Spire"}
        if kind == "field":
            ck = (arena, self._my_tier(me))
            if ck not in self._field:
                allowed = {n for n, e in self.ladders.get(arena, {}).items() if self._valid_name(me, n)}
                fld = [o for _, o in S.field_from_ds(self.ds, r, tpl, 25, arena=arena, allowed=allowed)]
                self._field[ck] = fld
            fld = self._field[ck]
            if not fld:
                raise ValueError(f"No valid opponents are known for this warrior in the {names.get(arena, arena)}. A valid opponent is "
                                 "on the current ladder, not one of your own teams, within one tier of your warrior, and one you have fought "
                                 "before (so your save folder holds their details). Try a custom opponent instead.")
            return fld, (f"the {names.get(arena, arena)} field: {len(fld)} opponent(s) you could be matched with this turn "
                         "(on the current ladder, within one tier, not your own team)")
        if kind == "scouts":
            s = self.scouts[int(ref)]
            return [S.opponent_from_scout(r, tpl, s)], s["name"] + " (from the scout report)"
        if kind == "faced":
            e = self.faced[int(ref)]
            return [S.opponent_from_log(r, tpl, e["fi"], e["race"], e["fights"], name=e["name"] + " (est)")], e["name"] + " (rebuilt from fight logs)"
        if kind == "mine":
            w = self._me(ref)
            return [w], w["name"] + " (your own warrior - practice only, your own warriors never meet in a real turn)"
        if kind == "ladder":
            e = self.ladders.get(arena, {}).get((ref or "").lower())
            if not e or not self._valid_name(me, ref):
                raise ValueError("That warrior is not a valid matchup for the selected warrior this turn.")
            fights = e["w"] + e["l"]
            fe = next((x for x in self.faced if (x["name"] or "").lower() == ref.lower() and x["arena"] == arena), None)
            if fe:
                o = S.opponent_from_log(r, tpl, fe["fi"], fe["race"], fights, name=e["name"] + " (est)")
                src = "rebuilt from your fight logs against them"
            else:
                sc = next((x for x in self.scouts if (x["name"] or "").lower() == ref.lower() and self._scout_arena(x) == arena), None)
                if sc:
                    sc = dict(sc, fights=fights)
                    o = S.opponent_from_scout(r, tpl, sc)
                    src = "rebuilt from your scout report on them"
                else:
                    c = spec.get("custom") or {}
                    o = S.build_opponent(r, tpl, name=e["name"] + " (est)", race=c.get("race") or "Human",
                                         primary=c.get("weapon") or "Short Sword", secondary=(c.get("offhand") or None),
                                         armor=c.get("armor") or "Leather", helm=c.get("helm") or "Steel Cap", fights=fights,
                                         style=(c.get("style") or None), activity=int(c.get("activity") or 6))
                    src = "gear as you set it (never fought or scouted), training estimated from their fights"
            return [o], f"{e['name']} ({e['tier'].title()}, REC {e['rec']}, {e['w']}-{e['l']}-{e['k']}; {src})"
        c = spec.get("custom") or {}
        o = S.build_opponent(r, tpl, name="CUSTOM", race=c.get("race") or "Human", primary=c.get("weapon") or "Short Sword",
                             secondary=(c.get("offhand") or None), armor=c.get("armor") or "Leather", helm=c.get("helm") or "Steel Cap",
                             fights=int(c.get("fights") or 30), style=(c.get("style") or None),
                             activity=int(c.get("activity") or 6))
        return [o], (f"a custom {o['race']} with {o['primary_weapon']}, {o['armor']}, {o['helm']}, "
                     f"~{int(c.get('fights') or 30)} fights of training")

    # ------------------------------------------------------------------------------------ actions
    def run(self, p):
        if not self.template:
            raise ValueError("No live warriors found in this save folder.")
        me = self._me(p["warrior"])
        opps, desc = self._opponents(p["opp"], self._arena_of(me), me)
        lab = p.get("lab", "duel")
        n = max(5, min(2000, int(p.get("n") or 20)))
        if len(opps) == 1 and lab != "duel":
            n = max(n, 100)
        n_each = n * (5 if len(opps) == 1 and lab == "duel" else 1)
        with self.lock:
            per = S.per_opponent(me, opps, n_each if lab == "duel" else n)
            if lab == "duel":
                tw = sum(d["wins"] for _, d in per)
                tn = sum(d["n"] for _, d in per)
                lo, hi = S.wilson(tw, tn)
                rr = {"n": tn, "wins": tw, "rate": tw / tn if tn else 0, "lo": lo, "hi": hi,
                      "avg_min": sum(d["avg_min"] * d["n"] for _, d in per) / max(1, tn),
                      "kills": sum(d["kills"] for _, d in per), "deaths": sum(d["deaths"] for _, d in per)}
                rows = [{"label": "Current build", "delta": 0.0, **rr}]
            else:
                fn = {"style": S.style_lab, "activity": S.activity_lab, "aim": S.aim_lab, "armor": S.armor_lab,
                      "weapon": S.weapon_lab, "train": S.train_lab}[lab]
                rows = fn(self.rules, me, opps, n)
        cur = next((r for r in rows if r["label"].startswith("(current") or r["label"] == "Current build"), None)
        notes = []
        if cur and (cur["rate"] >= 0.92 or cur["rate"] <= 0.08):
            notes.append(f"The current build wins {cur['rate']:.0%} here, so options can't be told apart. "
                         "Try a tougher opponent (your Elite warriors or a scouted veteran).")
        good = [r for r in rows if not r.get("error") and r.get("delta", 0) >= 0.03 and not r["label"].startswith("(current")]
        if lab != "duel":
            if good:
                b = good[0]
                notes.insert(0, f"Best option: {b['label']} - {b['rate']:.0%} win rate, {b['delta']:+.1%} better than the current build.")
            else:
                notes.insert(0, "Nothing beats the current build by 3+ points. The differences are within simulation noise.")
        lad = self.ladders.get(self._arena_of(me), {})
        matchups = []
        for o, d in per:
            nm = (o.get("name") or "").replace(" (est)", "")
            e = lad.get(nm.lower())
            matchups.append({"name": o.get("name"), "race": o.get("race"), "tier": e["tier"].title() if e else "",
                             "rec": e["rec"] if e else None, "fights": o.get("total_fights"),
                             "record": (f'{e["w"]}-{e["l"]}-{e["k"]}' if e else ""), "career_fights": (e["w"] + e["l"]) if e else None,
                             "team": (e.get("team") if e else "") or "",
                             "w": d["wins"], "l": d["n"] - d["wins"], "n": d["n"], "rate": d["rate"], "avg_min": d["avg_min"],
                             "kills": d["kills"], "deaths": d["deaths"]})
        matchups.sort(key=lambda m: m["rate"])
        return {"matchups": matchups, "me_info": {"name": me["name"], "record": f'{me.get("wins", 0)}-{me.get("losses", 0)}-{me.get("kills", 0)}',
                    "fights": (me.get("wins", 0) or 0) + (me.get("losses", 0) or 0), "rec": me.get("recognition", 0),
                    "tier": self.rules.tier_of(me.get("recognition", 0), self._arena_of(me))[0].title()},
                "matchup_note": "Record of the warrior's CURRENT build against each opponent in the simulation.",
                "rows": rows, "opponent": desc, "n": rows[0].get("n", 0) if rows else 0, "notes": notes,
                "warrior": me["name"], "lab": lab}

    def watch(self, p):
        me = self._me(p["warrior"])
        opps, desc = self._opponents(p["opp"], self._arena_of(me), me)
        opp = opps[int(p.get("which") or 0) % len(opps)]
        seed = int(p.get("seed") or random.randrange(1, 10 ** 6))
        W, C = S.engine()
        with self.lock:
            random.seed(seed)
            a = W.Warrior.from_dict(S.clone(me))
            bd = S.clone(opp)
            if bd["name"] == me["name"]:
                bd["name"] += " (opp)"
            b = W.Warrior.from_dict(bd)
            r = C.run_fight(a, b, "YOUR TEAM", "OPPONENT TEAM", "YOU", "THEM")
        return {"seed": seed, "winner": r.winner.name, "i_won": r.winner is a, "minutes": r.minutes_elapsed,
                "died": bool(r.loser_died), "opponent": opp["name"], "text": r.narrative, "desc": desc}


# ---------------------------------------------------------------------------------------------- HTTP
def make_handler(holder, report_path, refresh=None):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _host_ok(self):
            h = (self.headers.get("Host") or "").split(":")[0]
            return h in ("127.0.0.1", "localhost")

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, "{}")
            if self.path in ("/", "/index.html"):
                try:
                    with open(report_path, "rb") as f:
                        return self._send(200, f.read(), "text/html")
                except OSError:
                    return self._send(404, "report not found", "text/plain")
            if self.path.split("?")[0] in ("/fightreport", "/fightreport.md"):
                try:
                    from urllib.parse import urlparse, parse_qs
                    from tools import fight_report
                    svc = holder["svc"]
                    if getattr(svc, "_fight_data", None) is None:
                        from tools import fights
                        svc._fight_data = fights.analyze(svc.ds, svc.rules)
                    w = (parse_qs(urlparse(self.path).query).get("w") or [None])[0]
                    if self.path.split("?")[0] == "/fightreport.md":
                        from tools import fight_export
                        return self._send(200, fight_export.to_markdown(svc._fight_data, svc.ds, w), "text/markdown")
                    return self._send(200, fight_report.build(svc._fight_data, svc.ds, w), "text/html")
                except Exception:
                    import traceback
                    return self._send(500, "<pre>" + traceback.format_exc().replace("<", "&lt;") + "</pre>", "text/html")
            if self.path == "/api/ai/config":
                from tools import ai_narrative
                return self._send(200, json.dumps(ai_narrative.public()))
            if self.path == "/api/options":
                return self._send(200, json.dumps(holder["svc"].options()))
            self._send(404, "{}")

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, "{}")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                p = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/api/refresh":
                    if refresh is None:
                        raise ValueError("Refresh is not available in this mode.")
                    with refresh_lock:
                        ds = refresh()
                        holder["svc"] = SimService(ds, holder["svc"].rules)
                    return self._send(200, json.dumps({"ok": True}))
                if self.path.startswith("/api/ai/"):
                    from tools import ai_narrative, fight_report, fights
                    try:
                        if self.path == "/api/ai/config":
                            return self._send(200, json.dumps(ai_narrative.save(p.get("key"), p.get("model"))))
                        if self.path == "/api/ai/test":
                            return self._send(200, json.dumps({"text": ai_narrative.test()}))
                        if self.path == "/api/ai/narrative":
                            svc = holder["svc"]
                            if getattr(svc, "_fight_data", None) is None:
                                svc._fight_data = fights.analyze(svc.ds, svc.rules)
                            txt = ai_narrative.narrate(fight_report.facts(svc._fight_data, p.get("w")))
                            return self._send(200, json.dumps({"text": txt, "model": ai_narrative.load()["model"]}))
                    except ValueError as e:
                        return self._send(200, json.dumps({"error": str(e)}))
                if self.path == "/api/run":
                    return self._send(200, json.dumps(holder["svc"].run(p)))
                if self.path == "/api/watch":
                    return self._send(200, json.dumps(holder["svc"].watch(p)))
                self._send(404, "{}")
            except Exception as e:
                import traceback
                self._send(500, json.dumps({"error": str(e), "trace": traceback.format_exc()[-600:]}))
    return H


refresh_lock = threading.Lock()


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False        # on Windows, reuse lets several servers share one port and a browser may reach a stale one
    daemon_threads = True


def serve(ds, rules, report_path, port=0, block=False, refresh=None):
    """Start the local server on a fresh private port (0 = the OS picks an unused one). Returns (server, url)."""
    svc = SimService(ds, rules)
    srv = _Server(("127.0.0.1", port), make_handler({"svc": svc}, report_path, refresh))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if block:
        srv.serve_forever()
    else:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, url
