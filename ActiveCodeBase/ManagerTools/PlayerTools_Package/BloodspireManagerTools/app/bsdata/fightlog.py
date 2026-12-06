"""Parse a Bloodspire fight-log text block into a structured dict (see RULES_KNOWLEDGE.md section 4)."""
import re

_VS = re.compile(r"^(.*?)\s{2,}vs\s{2,}(.*)$")
_STRAT = re.compile(r"^(\d|D): (.{1,44}?)\s{2,}(.+?)\s{2,}(\d)\s+(.+?)\s{2,}(.+?)\s*$")
_SWITCH = re.compile(r"^\s*\*\s+(.+?) switches to strategy (\w)\s*$")
_MINUTE = re.compile(r"^MINUTE (\d+)\s*$")
_REC = re.compile(r"^(\d+)-(\d+)-(\d+)$")
_TRAINED = re.compile(r"^(.+?) has trained in (.+)$")


def _split_pair(line):
    m = _VS.match(line.rstrip())
    return (m.group(1).strip(), m.group(2).strip()) if m else (None, None)


def parse_fight_log(text):
    """Return a dict; never raises (unparsed parts are simply missing)."""
    lines = text.split("\n")
    out = {"ok": False, "fighters": {}, "order": [], "strategy": [], "switches": {}, "minutes": 0,
           "hits": [], "trained": {}, "wound_lines": 0, "challenge_table": False}
    # ---- header: first block between ==== bars --------------------------------
    bars = [i for i, l in enumerate(lines[:30]) if l.startswith("====")]
    if len(bars) >= 2:
        hdr = [l for l in lines[bars[0] + 1:bars[1]] if l.strip()]
        pairs = [_split_pair(l) for l in hdr]
        if len(pairs) >= 5 and pairs[0][0]:
            a, b = pairs[0]
            out["order"] = [a, b]
            for who, idx in ((a, 0), (b, 1)):
                f = out["fighters"].setdefault(who, {})
                rec = _REC.match(pairs[1][idx] or "")
                if rec:
                    f["wins"], f["losses"], f["kills"] = (int(x) for x in rec.groups())
                f["team"] = (pairs[2][idx] or "").replace("TEAM:", "").strip()
                f["manager"] = (pairs[3][idx] or "").replace("MANAGER:", "").strip()
                rg = (pairs[4][idx] or "").rsplit(" ", 1)
                if len(rg) == 2:
                    f["race"], f["gender"] = rg
    names = out["order"]
    if len(names) != 2:
        return out

    def who_of(line):
        for n in names:
            if line.startswith(n + " ") or line.startswith(n + "'"):
                return n
        return None

    cur_minute = 0
    in_table = False
    last_hit = None
    for ln in lines:
        s = ln.rstrip()
        m = _MINUTE.match(s)
        if m:
            cur_minute = int(m.group(1))
            out["minutes"] = max(out["minutes"], cur_minute)
            in_table = False
            continue
        if s.startswith("STRATEGY TABLE"):
            in_table = True
            out["challenge_table"] = "CHALLENGE" in s
            continue
        if in_table:
            m = _STRAT.match(s)
            if m:
                out["strategy"].append({"row": m.group(1), "trigger": m.group(2).strip(), "style": m.group(3).strip(),
                                        "level": int(m.group(4)), "aim": m.group(5).strip(), "defense": m.group(6).strip()})
                continue
            if s.startswith("===="):
                if out["strategy"]:
                    in_table = False
                continue
        if cur_minute == 0:      # pre-fight description
            w = who_of(s)
            if not w:
                continue
            f = out["fighters"].setdefault(w, {})
            m = re.match(r"^" + re.escape(w) + r" is (\d+)'(\d+)\"", s)
            if m:
                f["height_in"] = int(m.group(1)) * 12 + int(m.group(2))
            m = re.search(r"weighs (\d+) lbs", s)
            if m:
                f["weight_lbs"] = int(m.group(1))
            m = re.search(r"\(pop\. (\d+)\)", s)
            if m:
                f["popularity"] = int(m.group(1))
            m = re.search(r"enters the arena in (.+?) and will wear an? (.+?)\.?$", s)
            if m:
                f["armor"], f["helm"] = m.group(1).strip(), m.group(2).strip()
            else:
                m = re.search(r"enters the arena in (.+?) and wears no helm\.?$", s)
                if m:
                    f["armor"], f["helm"] = m.group(1).strip(), "None"
                else:
                    m = re.search(r"enters the arena in (.+?)\.?$", s)
                    if m:
                        f["armor"] = m.group(1).strip()
            m = re.search(r"fights using an? (.+?)(?: with an off-hand (.+?))?\.?$", s)
            if m:
                f["weapon"] = m.group(1).strip()
                if m.group(2):
                    f["offhand"] = m.group(2).strip()
            m = re.search(r"(?:carries|has) an? (.+?) (?:at (?:his|her|its) side|strapped to (?:his|her|its) back)", s)
            if m:
                f["sidearm"] = m.group(1).strip()
            continue
        # ---- in-fight lines ---------------------------------------------------
        m = _SWITCH.match(s)
        if m and m.group(1) in names:
            out["switches"].setdefault(m.group(1), []).append((cur_minute, m.group(2)))
            continue
        if s.startswith("   ") and s.strip():
            out["wound_lines"] += 1
            if last_hit is not None and "wound" not in last_hit:
                last_hit["wound"] = s.strip()
            continue
        m = _TRAINED.match(s)
        if m and m.group(1) in names:
            out["trained"][m.group(1)] = m.group(2).strip()
            continue
        att = who_of(s)
        if att and s.endswith("!") and "'s " in s:
            other = names[1] if att == names[0] else names[0]
            k = s.find(other + "'s ")
            if k > 0 and s.startswith(att + "'s "):
                loc = s[k + len(other) + 3:].rstrip("!").strip()
                last_hit = {"minute": cur_minute, "attacker": att, "defender": other, "location": loc}
                out["hits"].append(last_hit)
                continue
        last_hit = None
    out["ok"] = bool(out["fighters"]) and out["minutes"] > 0
    return out


def parsed_fighter(parsed, name):
    """Fighter info by name, case-insensitive (bouts store NPC names in mixed case, logs in upper case)."""
    fi = (parsed or {}).get("fighters") or {}
    if name in fi:
        return fi[name]
    low = (name or "").strip().lower()
    for k, v in fi.items():
        if k.lower() == low:
            return v
    return {}


def parsed_switches(parsed, name):
    sw = (parsed or {}).get("switches") or {}
    if name in sw:
        return sw[name]
    low = (name or "").strip().lower()
    for k, v in sw.items():
        if k.lower() == low:
            return v
    return []
