"""rb_model.py - learn which creation builds succeed, then suggest where to spend the 16 extra points.

No UI, standard library only.

How it works
  1. Every historical warrior gets a SUCCESS SCORE from 0 to 1 that blends a shrunk win rate, kills per fight and how
     long the career lasted (weights are settings). Warriors with too few fights are ignored.
  2. A ridge regression learns how the six attributes (and race) relate to that score. Each attribute contributes a
     straight-line part plus a curved part, so "enough is enough" effects can show up.
  3. For a rolled set of stats every legal way to spend the 16 points is scored (about 40,000 combinations) and the
     best, clearly different builds are kept.
  4. Each suggestion gets a grade by comparing its predicted score with the predicted scores of the builds you have
     actually used, plus real evidence: the most similar warriors and how they did.
"""
import json
import math

from rb_data import ATTRS, EXTRA_POINTS, MAX_ADD, ROLL_MAX, ROLL_MIN, STAT_CEILING

DEFAULTS = {
    "min_fights": 6,        # warriors with fewer fights are ignored
    "w_win": 0.60,          # success blend
    "w_kills": 0.20,
    "w_length": 0.20,
    "scope": "blend",       # "mine" | "all" | "blend"
    "mine_weight": 3.0,     # in "blend", one of my warriors counts this many times
    "ridge": 8.0,           # higher = smoother, less eager to chase noise
    "length_cap": 40,       # fights that count as a full-length career
}
GRADES = [(0.90, "A"), (0.70, "B"), (0.45, "C"), (0.20, "D"), (0.0, "E")]


# ----------------------------------------------------------------------------- scoring
def win_rate(b, k=6.0):
    """Win rate pulled toward 50% for small samples."""
    return (b["wins"] + 0.5 * k) / (b["fights"] + k)


def success_score(b, cfg):
    f = max(1, b["fights"])
    kills = min(1.0, 2.0 * b["kills"] / f)            # 0.5 kills per fight is the ceiling
    length = min(1.0, b["fights"] / float(cfg["length_cap"]))
    tw = cfg["w_win"] + cfg["w_kills"] + cfg["w_length"]
    if tw <= 0:
        return win_rate(b)
    return (cfg["w_win"] * win_rate(b) + cfg["w_kills"] * kills + cfg["w_length"] * length) / tw


def is_mine(b, names):
    m = b["manager"].strip().lower()
    return any(n and n.strip().lower() == m for n in names)


# ----------------------------------------------------------------------------- linear algebra
def solve_linear(A, y):
    """Gaussian elimination with partial pivoting. A is n x n (list of lists)."""
    n = len(A)
    M = [row[:] + [y[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-12:
            continue
        M[c], M[p] = M[p], M[c]
        piv = M[c][c]
        for j in range(c, n + 1):
            M[c][j] /= piv
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c]
                for j in range(c, n + 1):
                    M[r][j] -= f * M[c][j]
    return [M[i][n] for i in range(n)]


def load_gear_effects(path):
    """game_gear.json (from rb_simulate.py gear): net worth in combat of each armor and helm, in win-rate points."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if d.get("armor") else None
    except (OSError, ValueError):
        return None


class Effects:
    """What each attribute point is worth in the game's own combat engine, per race (game_effects.json, from rb_simulate.py).
    Units: win-rate percentage points per attribute point. Race values are pulled toward the all-race value when thin."""

    TAU = 0.25

    def __init__(self, data):
        self.data = data

    @classmethod
    def load(cls, path):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            return cls(d) if d.get("all") else None
        except (OSError, ValueError):
            return None

    means = None

    def value(self, race, attr, v):
        m = (self.means or {}).get(attr, 12)
        return self.slope(race)[attr] / 100.0 * (v - m)

    def slope(self, race):
        out = {}
        for a in ATTRS:
            allv = self.data["all"].get(a, {"slope": 0.0})
            r = (self.data["races"].get(race) or {}).get(a) if race else None
            if not r:
                out[a] = allv["slope"]
                continue
            prec_r = 1.0 / max(r["se"], 0.02) ** 2
            prec_t = 1.0 / self.TAU ** 2
            out[a] = (prec_r * r["slope"] + prec_t * allv["slope"]) / (prec_r + prec_t)
        return out


class Linear:
    """score(stats, race) = b0 + race effect + sum over attributes of (a*z + c*z^2 + race-specific slope * z).

    The race effect can come from the game's own race rules (hit points, damage, initiative, dodge, parry,
    training speed and Half-Orc's DEX steps), which lets small races borrow strength from the rules instead of relying only on
    their few examples. A per-race adjustment on top of that is penalised so it only appears when the data insists.
    Separable per attribute, so every allocation of the 16 points can be scored cheaply."""

    @classmethod
    def fit(cls, builds, ys, ws, ridge, inter_mult=6.0, game=None, dummy_mult=1.0, effects=None, prior_scale=1.0):
        n = len(builds)
        self = cls.__new__(cls)
        rows = [b["stats"] for b in builds]
        counts = {}
        for b in builds:
            counts[b["race"]] = counts.get(b["race"], 0) + 1
        self.races = sorted(r for r in counts if r)
        self.counts = counts
        self.game = game
        self.effects = effects
        self.prior_scale = prior_scale
        self.mean = {a: sum(r[a] for r in rows) / n for a in ATTRS}
        self.sd = {a: max(1e-6, math.sqrt(sum((r[a] - self.mean[a]) ** 2 for r in rows) / n)) for a in ATTRS}
        ordered = {a: sorted(r[a] for r in rows) for a in ATTRS}
        self.lo = {a: ordered[a][int(0.02 * (n - 1))] for a in ATTRS}      # the range the history actually covers
        self.hi = {a: ordered[a][int(0.98 * (n - 1))] for a in ATTRS}
        self._setup_game()
        ys = [y - self._prior(b["stats"], b["race"]) for y, b in zip(ys, builds)]      # learn only what the game rules do not already say
        X = [self._feat(b["stats"], b["race"]) for b in builds]
        m = len(X[0])
        XtWX = [[0.0] * m for _ in range(m)]
        XtWy = [0.0] * m
        for x, y, w in zip(X, ys, ws):
            nz = [i for i in range(m) if x[i] != 0.0]
            for i in nz:
                wi = w * x[i]
                XtWy[i] += wi * y
                row = XtWX[i]
                for j in nz:
                    row[j] += wi * x[j]
        scale = max(1.0, sum(ws) / n)
        pen = [0.0] * m
        for i in range(1, m):
            if i < self.k_game:
                pen[i] = 1.0
            elif i < self.k_dummy:
                pen[i] = 1.0   # game race numbers
            elif i < self.k_int:
                pen[i] = dummy_mult                # per-race leftovers
            else:
                pen[i] = inter_mult                # per-race stat slopes
            XtWX[i][i] += ridge * scale * pen[i]
        self.beta = solve_linear(XtWX, XtWy)
        return self

    # layout: 0 intercept | 1..12 stat terms | game race numbers | race dummies | race x stat slopes
    def _setup_game(self):
        self.k_game = 1 + 2 * len(ATTRS)
        self.gnames = []
        self.rvec = {}
        if self.game is not None and self.races:
            nets = {r: self.game.net(r) for r in self.races if self.game.net(r)}
            if nets:
                keys = ["hp_bonus", "damage", "initiative", "dodge", "parry"]
                vecs = {r: [nets[r][k] for k in keys] + [self.game.train_bonus(r)] for r in nets}
                nv = len(keys) + 1
                mu = [sum(v[i] for v in vecs.values()) / len(vecs) for i in range(nv)]
                sd = [max(1e-6, math.sqrt(sum((v[i] - mu[i]) ** 2 for v in vecs.values()) / len(vecs))) for i in range(nv)]
                self.rvec = {r: [(v[i] - mu[i]) / sd[i] for i in range(nv)] for r, v in vecs.items()}
                self.gnames = keys + ["training"]
        self.ng = (len(self.gnames) + 1) if self.rvec else 0          # + the Half-Orc DEX-step feature
        self.i_tier = self.k_game + len(self.gnames) if self.rvec else None
        self.i_sim = None
        self.k_dummy = self.k_game + self.ng
        self.k_int = self.k_dummy + max(0, len(self.races) - 1)

    def _tier(self, race, dex):
        return self.game.dex_tier_total(race, int(dex)) / 10.0 if self.game is not None else 0.0

    def _feat(self, stats, race):
        f = [1.0]
        zs = []
        for a in ATTRS:
            z = (stats[a] - self.mean[a]) / self.sd[a]
            zs.append(z)
            f.append(z)
            f.append(z * z - 1.0)
        if self.ng:
            if self.rvec:
                f.extend(self.rvec.get(race, [0.0] * len(self.gnames)))
                f.append(self._tier(race, stats["dexterity"]))
        for r in self.races[1:]:
            f.append(1.0 if race == r else 0.0)
        for r in self.races:                        # race-specific slope for each attribute
            on = race == r
            for z in zs:
                f.append(z if on else 0.0)
        return f

    def _prior(self, stats, race):
        if not self.effects:
            return 0.0
        return self.prior_scale * sum(self.effects.value(race, a, stats[a]) for a in ATTRS)

    def predict(self, stats, race):
        return self._prior(stats, race) + sum(b * x for b, x in zip(self.beta, self._feat(stats, race)))

    def tables(self, race):
        """value of each attribute at each level 3..25 for this race, race constants folded in."""
        const = self.beta[0]
        ri = self.races.index(race) if race in self.races else None
        if self.ng:
            vec = self.rvec.get(race) if self.rvec else None
            if vec:
                const += sum(self.beta[self.k_game + i] * vec[i] for i in range(len(vec)))
        if ri is not None and ri > 0:
            const += self.beta[self.k_dummy + ri - 1]
        t = {}
        for i, a in enumerate(ATTRS):
            la, qa = self.beta[1 + 2 * i], self.beta[2 + 2 * i]
            if ri is not None:
                la += self.beta[self.k_int + ri * len(ATTRS) + i]

            def zf(v, a=a):
                return (min(max(v, self.lo[a]), self.hi[a]) - self.mean[a]) / self.sd[a]   # flat outside the data
            t[a] = {v: la * zf(v) + qa * (zf(v) ** 2 - 1.0) for v in range(ROLL_MIN, STAT_CEILING + 1)}
            if self.effects:                            # the game's own value of each level, the starting point the history corrects
                for v in t[a]:
                    t[a][v] += self.prior_scale * self.effects.value(race, a, v)
            if a == "dexterity" and self.rvec and race in self.rvec:
                bt = self.beta[self.i_tier]
                for v in t[a]:
                    t[a][v] += bt * self._tier(race, v)
        return t, const


def corr(a, b):
    n = len(a)
    if n < 3:
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    return 0.0 if sa == 0 or sb == 0 else sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


# ----------------------------------------------------------------------------- the trained model
class Advisor:
    def __init__(self, builds, mine_names, cfg=None, game=None, effects=None, gear_fx=None):
        self.game = game
        self.gear_fx = gear_fx
        self.effects = effects
        self.cfg = dict(DEFAULTS)
        self.cfg.update(cfg or {})
        c = self.cfg
        pool = [b for b in builds if b["fights"] >= c["min_fights"]]
        for b in pool:
            b["mine"] = is_mine(b, mine_names)
        if c["scope"] == "mine":
            pool = [b for b in pool if b["mine"]]
        self.total_seen = len(builds)
        self.pool = pool
        self.ok = len(pool) >= 25
        self.problem = "" if self.ok else ("Only %d usable warriors (need at least 25). Lower the minimum fights, widen the "
                                           "scope, or check the saves folder." % len(pool))
        if not self.ok:
            return
        if effects is not None and hasattr(effects, "turns"):         # what a typical career looks like in your history
            fl = sorted(b["fights"] for b in pool)
            effects.turns = max(8, min(50, fl[len(fl) // 2]))
            effects.ref = {"intelligence": int(round(sum(b["stats"]["intelligence"] for b in pool) / len(pool))),
                           "constitution": int(round(sum(b["stats"]["constitution"] for b in pool) / len(pool)))}
            effects._plans.clear()
            effects._extra.clear()
        if effects is not None:
            effects.means = {a: sum(b["stats"][a] for b in pool) / len(pool) for a in ATTRS}
        self.y = [success_score(b, c) for b in pool]
        self.ywin = [win_rate(b) for b in pool]
        self.w = [min(b["fights"], 30) / 30.0 * (c["mine_weight"] if (c["scope"] == "blend" and b["mine"]) else 1.0) for b in pool]
        self.score_model = self._fit(pool, self.y, self.w)
        self.win_model = self._fit(pool, self.ywin, self.w)
        self.preds = sorted(self.score_model.predict(b["stats"], b["race"]) for b in pool)
        self.cv = self._cross_validate()
        self.mine_count = sum(1 for b in pool if b["mine"])
        self.base_win = 100.0 * sum(b["wins"] for b in pool) / max(1, sum(b["fights"] for b in pool))

    def _fit(self, builds, ys, ws):
        """Every model is fitted the same way: game race rules as the race effect, small penalised per-race corrections."""
        return Linear.fit(builds, ys, ws, self.cfg["ridge"], inter_mult=20.0, game=self.game, dummy_mult=4.0, effects=self.effects)

    # -- honesty check
    def _cross_validate(self, folds=5):
        pool, y, w = self.pool, self.y, self.w
        idx = list(range(len(pool)))
        pred = [0.0] * len(pool)
        for f in range(folds):
            tr = [i for i in idx if i % folds != f]
            te = [i for i in idx if i % folds == f]
            try:
                m = self._fit([pool[i] for i in tr], [y[i] for i in tr], [w[i] for i in tr])
            except Exception:
                return 0.0
            for i in te:
                pred[i] = m.predict(pool[i]["stats"], pool[i]["race"])
        return corr(pred, y)

    def confidence_text(self):
        r = self.cv
        word = "very weak" if r < 0.15 else "weak" if r < 0.30 else "moderate" if r < 0.50 else "good"
        return "%s (held-out correlation %.2f)" % (word, r)

    # -- grading
    def percentile(self, v):
        lo, hi = 0, len(self.preds)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.preds[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        return lo / float(len(self.preds))

    @staticmethod
    def grade_for(p):
        for cut, g in GRADES:
            if p >= cut:
                return g
        return "E"

    # -- evidence
    def neighbors(self, stats, race, k=15):
        scored = []
        for b in self.pool:
            d = sum(abs(b["stats"][a] - stats[a]) for a in ATTRS) + (0 if b["race"] == race else 2)
            scored.append((d, b))
        scored.sort(key=lambda t: (t[0], -t[1]["fights"]))
        near = scored[:k]
        fights = sum(b["fights"] for _, b in near) or 1
        wins = sum(b["wins"] for _, b in near)
        return {
            "n": len(near), "avg_dist": sum(d for d, _ in near) / max(1, len(near)),
            "win_pct": 100.0 * wins / fights, "fights": fights,
            "examples": [(b["name"], b["manager"], b["race"], b["wins"], b["losses"], b["status"], d) for d, b in near[:5]],
        }

    def weapons(self, stats, race, k=70, top=3):
        """Weapons that worked for similar builds, filtered by the game's rules for this race.

        Evidence comes from the most similar warriors, with same-race warriors counted as much closer. Weapons the game
        penalises for this race (heavy weapons for Goblins and Tabaxi) or that the build is too weak to wield are not
        recommended, however well they did for other races; they are listed separately with the reason.
        Returns {"picks": [...], "excluded": [(name, reason)]}.
        """
        g = self.game
        scored = sorted(((sum(abs(b["stats"][a] - stats[a]) for a in ATTRS) + (0 if b["race"] == race else 6), b)
                         for b in self.pool), key=lambda t: t[0])[:k]
        agg = {}
        prior = sum(self.y) / len(self.y)
        for d, b in scored:
            if not b["weapon"]:
                continue
            wt = 1.0 / (1.0 + d)
            s = agg.setdefault(b["weapon"], [0.0, 0.0, 0, 0, 0, 0])
            s[0] += wt * success_score(b, self.cfg)
            s[1] += wt
            s[2] += 1
            s[3] += b["wins"]
            s[4] += b["fights"]
            s[5] += 1 if b["race"] == race else 0
        picks, excluded = [], []
        meta = g.races.get(race, {}) if g else {}
        pref = [w.lower() for w in meta.get("preferred_weapons", [])]
        weak = [w.lower() for w in meta.get("weak_weapons", [])]
        for name, (sw, w, n, wins, fights, n_same) in agg.items():
            if n < 3:
                continue
            if g and g.heavy_penalty(race, name):
                excluded.append((name, "heavy weapon: a %s loses 10 to hit and 10 dodge with it" % race))
                continue
            if g and g.under_strength(race, name, stats["strength"]):
                excluded.append((name, "needs STR %d, this build has %d" % (g.min_strength(name), stats["strength"])))
                continue
            val = (sw + 1.0 * prior) / (w + 1.0)             # shrink toward the overall average
            if name.lower() in pref:
                val += 0.02
            if name.lower() in weak:
                val -= 0.02
            picks.append({"name": name, "n": n, "n_same": n_same, "value": val, "win_pct": 100.0 * wins / max(1, fights),
                          "fights": fights, "history": True})
        picks.sort(key=lambda p: -p["value"])
        picks = picks[:top]
        if g and len(picks) < top:                           # too little history: fall back on what the game favours
            have = {p["name"].lower() for p in picks}
            for wname in meta.get("preferred_weapons", []):
                if len(picks) >= top:
                    break
                if wname.lower() in have or g.weapon_weight(wname) is None:
                    continue
                if g.heavy_penalty(race, wname) or g.under_strength(race, wname, stats["strength"]):
                    continue
                picks.append({"name": wname, "n": 0, "n_same": 0, "value": None, "win_pct": None, "fights": 0, "history": False})
        excluded.sort(key=lambda t: t[0])
        return {"picks": picks, "excluded": excluded}

    def gear(self, stats, race, k=70, top=3):
        """Body armor and helm suggestions: what worked for similar warriors, limited to what this build can wear
        without an under-strength penalty (Dwarves get the game's one-tier bonus). Returns
        {"armor": [...], "helm": [...], "excluded": [(name, reason)], "dex_note": str}."""
        g = self.game
        if not g or not g.armor:
            return None
        scored = sorted(((sum(abs(b["stats"][a] - stats[a]) for a in ATTRS) + (0 if b["race"] == race else 6), b)
                         for b in self.pool), key=lambda t: t[0])[:k]
        wsum = sum(1.0 / (1.0 + d) for d, b in scored)
        prior = sum(success_score(b, self.cfg) / (1.0 + d) for d, b in scored) / max(1e-9, wsum)   # how builds like this do on average
        out = {"armor": [], "helm": [], "excluded": []}
        dex = stats["dexterity"]
        # what a lost DEX point costs: the game's own measured value for this race (never below zero), because the armor
        # penalty is a game rule; the history's local DEX curve is too noisy to price it
        if self.effects:
            dex_pt_win = max(0.0, self.effects.slope(race)["dexterity"])
        else:
            wn_t, _ = self.win_model.tables(race)
            lo = max(ROLL_MIN, dex - 4)
            dex_pt_win = max(0.0, (wn_t["dexterity"][dex] - wn_t["dexterity"][lo]) / max(1, dex - lo) * 100.0)
        dex_pt = dex_pt_win / 100.0 * (self.cfg["w_win"] + 0.5 * self.cfg["w_kills"])      # in score units
        out["dex_point_win"] = dex_pt_win
        fx = self.gear_fx if (self.gear_fx and race != "Lizardfolk") else None      # Lizardfolk wear armor under different rules
        scale = self.cfg["w_win"] + 0.5 * self.cfg["w_kills"]
        out["measured"] = bool(fx)
        for field, want_helm, key in (("armor", False, "style"), ("helm", True, "helm")):
            agg = {}
            for d, b in scored:
                nm = b.get(key)
                if not nm or nm not in g.armor or g.armor[nm]["helm"] != want_helm and nm != "None":
                    continue
                wt = 1.0 / (1.0 + d)
                s = agg.setdefault(nm, [0.0, 0.0, 0, 0, 0, 0])
                s[0] += wt * success_score(b, self.cfg)
                s[1] += wt
                s[2] += 1
                s[3] += b["wins"]
                s[4] += b["fights"]
                s[5] += 1 if b["race"] == race else 0
            picks = []
            for nm in g.data.get("helm_tiers" if want_helm else "armor_tiers", []):
                sw, w, n, wins, fights, n_same = agg.get(nm, [0.0, 0.0, 0, 0, 0, 0])
                pen = g.armor_penalty(nm, race, stats["strength"])
                if pen > 0:
                    if n >= 3:
                        out["excluded"].append((nm, "needs more strength: weighs %g, STR %d carries %g (%d%% penalty)" %
                                                (g.armor[nm]["weight"], stats["strength"], g.armor_capacity(stats["strength"]), int(pen * 100))))
                    continue
                dpen = g.armor[nm]["dex"]
                rel = fx[field].get(nm, {}).get("rel") if fx else None          # net worth in combat, DEX cost included
                if rel is not None:
                    base = prior + rel / 100.0 * scale                         # the game's value is the starting point
                    value = (sw + base) / (w + 1.0) - (0.0 if n >= 3 else 0.03)   # nothing seen in the history: be cautious
                    cost = 0.0
                else:
                    base = prior
                    value = (sw + prior) / (w + 1.0) - dpen * dex_pt          # no measurement: price the DEX loss explicitly
                    cost = dpen * dex_pt_win
                    if n < 3:
                        continue
                hist = n >= 3
                picks.append({"name": nm, "n": n if hist else 0, "n_same": n_same if hist else 0, "value": value, "raw": value,
                              "dex_pen": dpen, "dex_cost_win": cost, "game_rel": rel,
                              "win_pct": 100.0 * wins / max(1, fights) if hist else None, "fights": fights if hist else 0, "history": hist})
            picks.sort(key=lambda p: -p["value"])
            out[field] = picks[:top]
            if len(out[field]) < top:                        # nothing measured and little history: heaviest pieces this build wears freely
                have = {p["name"] for p in out[field]}
                tiers = g.data.get("helm_tiers" if want_helm else "armor_tiers", [])
                for nm in reversed(tiers):
                    if len(out[field]) >= top:
                        break
                    if nm not in have and g.armor_penalty(nm, race, stats["strength"]) == 0:
                        out[field].append({"name": nm, "n": 0, "n_same": 0, "value": None, "win_pct": None, "fights": 0, "history": False,
                                           "game_rel": None, "dex_pen": g.armor[nm]["dex"], "dex_cost_win": 0.0})
        seen = set()
        out["excluded"] = [e for e in sorted(out["excluded"]) if not (e[0] in seen or seen.add(e[0]))]
        a, h = (out["armor"][0] if out["armor"] else None), (out["helm"][0] if out["helm"] else None)
        pen = (g.armor[a["name"]]["dex"] if a else 0) + (g.armor[h["name"]]["dex"] if h else 0)
        out["pair"] = (a["name"] if a else "None", h["name"] if h else "None", pen, max(1, stats["dexterity"] - pen))
        return out

    # -- how much to trust a suggestion
    def _boot(self, count=14):
        """Refit on resampled history. How much a build's standing moves tells us how stable the advice is."""
        if getattr(self, "_boots", None) is not None:
            return self._boots
        import random
        rng = random.Random(11)
        n = len(self.pool)
        boots = []
        for _ in range(count):
            idx = [rng.randrange(n) for _ in range(n)]
            try:
                m = self._fit([self.pool[i] for i in idx], [self.y[i] for i in idx], [self.w[i] for i in idx])
            except Exception:
                continue
            boots.append((m, sorted(m.predict(self.pool[i]["stats"], self.pool[i]["race"]) for i in range(n))))
        self._boots = boots
        return boots

    @staticmethod
    def _pct(sorted_vals, v):
        lo, hi = 0, len(sorted_vals)
        while lo < hi:
            mid = (lo + hi) // 2
            if sorted_vals[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        return lo / float(len(sorted_vals))

    def confidence(self, final, race, evidence, outside):
        """0-100. Four parts: stability when the history is resampled, how close the similar warriors are, how many
        warriors of this race we have seen, and the model's held-out accuracy. Unseen stat levels cost points."""
        boots = self._boot()
        pcts = [self._pct(sp, m.predict(final, race)) for m, sp in boots]
        if len(pcts) >= 3:
            mean = sum(pcts) / len(pcts)
            sd = math.sqrt(sum((p - mean) ** 2 for p in pcts) / len(pcts))
        else:
            sd = 0.25
        stability = max(0.0, 1.0 - sd / 0.20)
        near = max(0.0, min(1.0, (14.0 - evidence["avg_dist"]) / 10.0))
        race_n = self.score_model.counts.get(race, 0)
        support = min(1.0, race_n / 60.0)
        quality = max(0.0, min(1.0, self.cv / 0.5))
        parts = {"stability": stability, "similar": near, "race": support, "model": quality}
        score = 100.0 * (0.40 * stability + 0.30 * near + 0.15 * support + 0.15 * quality)
        score = max(0.0, score - 12.0 * len(outside))
        label = "High" if score >= 70 else "Medium" if score >= 45 else "Low"
        return {"score": score, "label": label, "parts": parts, "sd_pct": sd, "race_n": race_n}

    # -- the main entry point
    def eligible_races(self):
        """Races with enough history to suggest; relaxes the bar when the sample is small (for example 'only mine')."""
        for minimum in (10, 5, 1):
            found = [r for r in self.score_model.races if self.score_model.counts.get(r, 0) >= minimum]
            if found:
                return found
        return []

    def _race_candidates(self, roll, race, keep=40):
        t, const = self.score_model.tables(race)
        caps = [max(0, min(MAX_ADD, STAT_CEILING - roll[a])) for a in ATTRS]
        combos, cur = [], [0] * len(ATTRS)

        def rec(i, left, acc):
            if i == len(ATTRS) - 1:
                if left <= caps[i]:
                    cur[i] = left
                    combos.append((acc + t[ATTRS[i]][roll[ATTRS[i]] + left], tuple(cur)))
                return
            tail = sum(caps[i + 1:])
            for add in range(max(0, left - tail), min(caps[i], left) + 1):
                cur[i] = add
                rec(i + 1, left - add, acc + t[ATTRS[i]][roll[ATTRS[i]] + add])
        rec(0, EXTRA_POINTS, const)
        combos.sort(key=lambda c: -c[0])
        out = []
        for val, adds in combos:                    # keep a diverse shortlist per race
            if all(sum(abs(x - y) for x, y in zip(adds, o[2])) >= 2 for o in out):
                out.append((val, race, adds))
                if len(out) >= keep:
                    break
        return out

    def suggest(self, roll, race=None, count=3, min_distance=6):
        """Best builds for this roll. With race=None every race with enough history is considered and each suggestion
        names its race. Two suggestions count as different when their point spreads differ by at least `min_distance`
        (a different race counts for 4 of that). Without a fixed race, the first choices are the best build of each
        different race."""
        if not self.ok:
            return []
        races = [race] if race else self.eligible_races()
        pool = []
        for r in races:
            pool.extend(self._race_candidates(roll, r, keep=max(40, count * 6)))
        pool.sort(key=lambda c: -c[0])
        chosen = []
        if not race:                                    # first choices: the best build of up to three different races
            for val, r, adds in pool:
                if all(r != o[1] and sum(abs(x - y) for x, y in zip(adds, o[2])) >= 4 for o in chosen):
                    chosen.append((val, r, adds))
                    if len(chosen) == min(count, 3):
                        break
        for dist in [min_distance] + [d for d in (4, 3, 2, 1) if d < min_distance]:   # then clearly different spreads, loosening if needed
            for val, r, adds in pool:
                if len(chosen) >= count:
                    break
                if (val, r, adds) not in chosen and all(sum(abs(x - y) for x, y in zip(adds, o[2])) + (4 if r != o[1] else 0) >= dist for o in chosen):
                    chosen.append((val, r, adds))
            if len(chosen) >= count:
                break
        chosen.sort(key=lambda c: -c[0])
        out = []
        avg_race_win = {}
        for rank, (val, r, adds) in enumerate(chosen):
            final = {a: roll[a] + adds[i] for i, a in enumerate(ATTRS)}
            wt, wconst = self.win_model.tables(r)
            winp = 100.0 * (wconst + sum(wt[a][final[a]] for a in ATTRS))
            by_race = {}
            for r2 in self.eligible_races():
                t2, c2 = self.win_model.tables(r2)
                by_race[r2] = 100.0 * (c2 + sum(t2[a][final[a]] for a in ATTRS))
            edge = winp - (sum(by_race.values()) / len(by_race) if by_race else winp)
            best_race = max(by_race, key=by_race.get) if by_race else r
            pct = self.percentile(val)
            ev = self.neighbors(final, r)
            outside = [a for a in ATTRS if not (self.score_model.lo[a] <= final[a] <= self.score_model.hi[a])]
            wpn = self.weapons(final, r)
            t, _ = self.score_model.tables(r)
            out.append({
                "rank": rank + 1, "race": r, "adds": {a: adds[i] for i, a in enumerate(ATTRS)}, "final": final, "score": val,
                "percentile": pct, "grade": self.grade_for(pct), "win_est": max(0.0, min(100.0, winp)),
                "race_edge": edge, "race_fixed": bool(race), "best_race": best_race,
                "best_race_win": max(0.0, min(100.0, by_race.get(best_race, winp))), "evidence": ev, "weapons": wpn, "gear": self.gear(final, r), "training": self._training(final, r, wpn),
                "why": self._why(roll, adds, wt), "table": self.stat_table(roll, adds, wt, r), "outside": outside,
                "confidence": self.confidence(final, r, ev, outside),
            })
        return out

    def game_slopes(self, race):
        return self.effects.slope(race) if self.effects else None

    # -- keep this roll or use the one re-roll?
    def _best_build(self, t, const, roll):
        """Best way to place the 16 points for a roll, by dynamic programming over the attribute tables. Returns (value, adds)."""
        E = EXTRA_POINTS
        NEG = -1e9
        caps = [max(0, min(MAX_ADD, STAT_CEILING - roll[a])) for a in ATTRS]
        dp = [NEG] * (E + 1)
        dp[0] = const
        back = []
        for i, a in enumerate(ATTRS):
            nd, bk = [NEG] * (E + 1), [0] * (E + 1)
            row = t[a]
            for used in range(E + 1):
                if dp[used] <= NEG:
                    continue
                base = dp[used]
                for add in range(0, min(caps[i], E - used) + 1):
                    v = base + row[roll[a] + add]
                    if v > nd[used + add]:
                        nd[used + add], bk[used + add] = v, add
            dp = nd
            back.append(bk)
        if dp[E] <= NEG:
            return None, None
        adds, left = [], E
        for i in range(len(ATTRS) - 1, -1, -1):
            a = back[i][left]
            adds.append(a)
            left -= a
        return dp[E], tuple(reversed(adds))

    def _win_tables(self):
        if not hasattr(self, "_wt"):
            self._wt = {r: self.win_model.tables(r) for r in self.eligible_races()}
        return self._wt

    def _roll_values(self, roll, race):
        """Estimated win % of the best build for this roll: per race, and for a fixed race or the best race."""
        best, br = None, None
        for r, (t, const) in self._win_tables().items():
            if race and r != race:
                continue
            v, _ = self._best_build(t, const, roll)
            if v is not None and (best is None or v > best):
                best, br = v, r
        return (100.0 * best if best is not None else None), br

    def _roll_dist(self, race):
        key = race or "*"
        if not hasattr(self, "_rd"):
            self._rd = {}
        if key not in self._rd:
            import random
            from rb_train import random_roll
            rng = random.Random(2024)
            self._rd[key] = sorted(v for v in (self._roll_values(random_roll(rng), race)[0] for _ in range(300)) if v is not None)
        return self._rd[key]

    def roll_check(self, roll, race=None):
        """Compare this roll with what a re-roll would be worth. A replacement warrior gets exactly one re-roll and must keep it."""
        now, now_race = self._roll_values(roll, race)
        dist = self._roll_dist(race)
        if now is None or not dist:
            return None
        n = len(dist)
        better = sum(1 for v in dist if v > now) / float(n)
        mean = sum(dist) / n
        verdict = "keep" if better <= 0.40 else ("reroll" if better >= 0.60 else "close")
        return {"now": now, "race": now_race, "mean": mean, "p10": dist[int(0.1 * (n - 1))], "p90": dist[int(0.9 * (n - 1))],
                "p_better": better, "verdict": verdict, "fixed_race": bool(race)}

    def _training(self, final, race, wpn):
        if not hasattr(self.effects, "training_plan"):
            return None
        top = wpn["picks"][0]["name"] if wpn and wpn["picks"] else None
        return self.effects.training_plan(race, final, (top + " skill") if top else None)

    def stat_table(self, roll, adds, wt, race=None):
        """One row per attribute: rolled, added, final and a plain-language reason."""
        rows = []
        gs = self.game_slopes(race)
        for i, a in enumerate(ATTRS):
            gtxt = ""
            if gs:
                cs = self.effects.combat_slope(race) if hasattr(self.effects, "combat_slope") else None
                if cs and abs(gs[a] - cs[a]) >= 0.05:
                    gtxt = " Game: combat %+.1f plus training %+.1f per point." % (cs[a], gs[a] - cs[a])
                else:
                    gtxt = " The game's combat alone says %+.1f." % gs[a]
            at, add = roll[a], adds[i]
            cap = max(0, min(MAX_ADD, STAT_CEILING - at))
            nxt = (wt[a][min(at + 1, STAT_CEILING)] - wt[a][at]) * 100.0          # worth of one more point right now
            if add:
                per = (wt[a][at + add] - wt[a][at]) * 100.0 / add
                if add >= cap and cap == MAX_ADD:
                    note = "Maximum allowed (+%d). Worth about %+.1f%% win rate per point.%s" % (MAX_ADD, per, gtxt)
                elif per <= 0.05:
                    note = "Added because all 16 points must be placed and the better spots are full; worth little here.%s" % gtxt
                else:
                    note = "Worth about %+.1f%% win rate per point.%s" % (per, gtxt)
            elif cap == 0:
                note = "Already at the maximum, nothing can be added."
            elif at >= self.score_model.hi[a]:
                note = "Already very high compared with your history; more would not help."
            elif nxt <= 0.05:
                note = "More points here do not help (about %+.1f%% each).%s" % (nxt, gtxt)
            else:
                note = "Worth %+.1f%% per point, but the points did more good elsewhere.%s" % (nxt, gtxt)
            rows.append({"stat": a, "roll": at, "add": add, "final": at + add, "note": note})
        return rows

    def _why(self, roll, adds, wt):
        notes = []
        gains = []
        for i, a in enumerate(ATTRS):
            at = roll[a]
            if adds[i]:
                per = (wt[a][at + adds[i]] - wt[a][at]) * 100.0 / adds[i]
                gains.append((per, a, adds[i]))
        gains.sort(reverse=True)
        for per, a, n in gains:
            notes.append("+%d %s (roll %d to %d): about %+.1f%% win rate per point in your history." % (n, a.upper()[:3], roll[a], roll[a] + n, per))
        untouched = [a.upper()[:3] for i, a in enumerate(ATTRS) if adds[i] == 0]
        if untouched:
            notes.append("Nothing added to %s: the history says those points do less there." % ", ".join(untouched))
        return notes

    # -- numbers for the Insights tab
    def attr_values(self, race=None):
        """Per attribute, win-rate points per attribute point around the typical build: from the game's combat engine alone,
        from your history alone, and the blend the tool actually uses."""
        if not hasattr(self, "_hist_only"):
            self._hist_only = Linear.fit(self.pool, self.ywin, self.w, self.cfg["ridge"], inter_mult=20.0, game=self.game, dummy_mult=4.0)
        out = {}
        gs = self.effects.slope(race) if self.effects else None
        th, _ = self._hist_only.tables(race)
        tb, _ = self.win_model.tables(race)
        for a in ATTRS:
            m = int(round(self.win_model.mean[a]))
            cs = self.effects.combat_slope(race) if (self.effects is not None and hasattr(self.effects, "combat_slope")) else None
            out[a] = {"game": (cs[a] if cs else (gs[a] if gs else None)), "train": ((gs[a] - cs[a]) if (gs and cs) else None),
                      "history": (th[a][m + 1] - th[a][m - 1]) * 50.0, "used": (tb[a][m + 1] - tb[a][m - 1]) * 50.0}
        return out

    def profile(self):
        """Average creation build of the top and bottom quarter of warriors."""
        order = sorted(range(len(self.pool)), key=lambda i: self.y[i])
        q = max(5, len(order) // 4)
        def avg(ix):
            return {a: sum(self.pool[i]["stats"][a] for i in ix) / len(ix) for a in ATTRS}
        return avg(order[-q:]), avg(order[:q]), avg(range(len(order)))

    def stat_curves(self):
        """Per attribute: model's win-rate effect (in %) of each level relative to the average level."""
        t, _ = self.win_model.tables(None)
        out = {}
        for a in ATTRS:
            ref = t[a][int(round(self.win_model.mean[a]))]
            out[a] = {v: (t[a][v] - ref) * 100.0 for v in range(ROLL_MIN, STAT_CEILING + 1)}
        return out
