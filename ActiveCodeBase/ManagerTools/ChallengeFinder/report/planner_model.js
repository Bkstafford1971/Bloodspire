/* Sample data and rules for the interactive Team Planner example in the report.
   The names, records and percentages are made up; the rules and the solver are the app's (see planner_sim.js). */
var PlannerModel = (function () {
  var Sim = (typeof PlannerSim !== "undefined") ? PlannerSim : require("./planner_sim.js");

  var WARRIORS = [
    { id: "Grimtooth", tier: "Veterans", upper: true,  w: 14, l: 10, k: 6, team: "Last Command" },
    { id: "Vex",       tier: "Experts",  upper: true,  w: 11, l: 8,  k: 4, team: "Last Command" },
    { id: "Mara",      tier: "Adepts",   upper: false, w: 7,  l: 5,  k: 2, team: "Iron Pact" },
    { id: "Brak",      tier: "Rookies",  upper: false, w: 3,  l: 3,  k: 0, team: "Iron Pact" },
    { id: "Ilse",      tier: "Recruits", upper: false, w: 0,  l: 0,  k: 0, team: "Fresh Blood" },
    { id: "Tomm",      tier: "Initiates",upper: false, w: 5,  l: 4,  k: 1, team: "Fresh Blood" }
  ];
  /* name, manager, race, W, L, K, accept %, then [win %, my death %] against each warrior in WARRIORS order */
  var OPPS = [
    ["Bonecrusher", "Ilneval", "Half-Orc", 14, 6, 5, 70, [[85, 6], [80, 9], [55, 25], [30, 40], [20, 50], [40, 35]]],
    ["Skarn", "Ilneval", "Dwarf", 12, 8, 3, 74, [[70, 12], [78, 9], [62, 15], [41, 30], [30, 45], [52, 20]]],
    ["Hollow Jack", "Nalkor", "Human", 9, 11, 2, 76, [[64, 15], [66, 14], [60, 18], [48, 25], [35, 40], [58, 18]]],
    ["Venomfang", "Celtis", "Lizardfolk", 7, 5, 4, 72, [[72, 10], [70, 11], [66, 14], [56, 16], [42, 30], [64, 15]]],
    ["Gloria Steel", "Celtis", "Human", 6, 6, 1, 72, [[90, 3], [74, 9], [68, 12], [52, 20], [38, 32], [61, 16]]],
    ["Kaiser Wil", "Modofo", "Half-Orc", 4, 4, 1, 80, [[66, 14], [71, 10], [74, 9], [66, 12], [51, 22], [70, 11]]],
    ["Lady Singer", "Modofo", "Human", 3, 3, 0, 78, [[60, 16], [62, 15], [70, 12], [75, 0], [58, 18], [73, 9]]],
    ["Pip Squeak", "Dark Horse", "Halfling", 2, 4, 0, 82, [[55, 20], [58, 18], [66, 13], [80, 20], [72, 12], [75, 8]]],
    ["Newblood", "Rhea", "Gnome", 0, 0, 0, 90, [[95, 1], [94, 1], [92, 2], [90, 3], [88, 4], [91, 3]]],
    ["Greenhorn", "Rhea", "Human", 1, 0, 0, 85, [[93, 2], [92, 2], [90, 3], [86, 5], [80, 8], [88, 5]]],
    ["Old Reliable", "Dark Horse", "Dwarf", 22, 14, 9, 66, [[62, 16], [55, 20], [40, 32], [25, 48], [15, 60], [30, 42]]],
    ["Ironhide", "Grey Phantom", "Dwarf", 30, 12, 8, 60, [[58, 18], [50, 24], [35, 38], [20, 55], [10, 65], [25, 50]]]
  ].map(function (r) {
    return { name: r[0], mgr: r[1], race: r[2], w: r[3], l: r[4], k: r[5], acc: r[6], cells: r[7] };
  });

  function fights(x) { return x.w + x.l; }
  function untested(x) { return x.w + x.l === 0 && x.k === 0; }

  var DEFAULT_OPTS = { minPct: 50, weighted: false, penalize: false, skipNew: true, xpMode: "Prefer", gapLow: 4, gapHigh: 8 };

  var PRESETS = [
    { id: "start", title: "Start here: a whole team with the default options",
      text: "Six warriors share twelve opponents. Change any option on the left and watch the plan re-solve instantly, exactly as the app does.",
      warriors: null, opps: null, opts: {}, overrides: {}, steps: [
        "Move Minimum win % up to 80 and see who sits out.",
        "Select a warrior in the plan to see its alternatives, then press Use this target.",
        "Open Edit the data to change a win % and see the plan react."] },
    { id: "share", title: "Sharing a favourite target",
      text: "Grimtooth and Vex both want Bonecrusher. The planner compares every way to share the three targets and keeps the highest total.",
      warriors: ["Grimtooth", "Vex", "Mara"], opps: ["Bonecrusher", "Skarn", "Hollow Jack"],
      opts: { xpMode: "Off", skipNew: false }, overrides: {}, steps: [
        "Read the Notes column: Vex's favourite goes to Grimtooth.",
        "Select Vex and use Use this target on Bonecrusher: the total drops, so the planner's choice was better.",
        "Press Clear all locks to go back."] },
    { id: "accept", title: "A target who may say no",
      text: "Gloria Steel is a 90% win for Grimtooth but accepts only 20% of the time. Venomfang is 70% with 90% acceptance.",
      warriors: ["Grimtooth"], opps: ["Gloria Steel", "Venomfang"], opts: { xpMode: "Off", skipNew: false },
      overrides: { cells: { "Grimtooth|Venomfang": [70, 10] }, acc: { "Gloria Steel": 20, "Venomfang": 90 } }, steps: [
        "The plan picks Gloria Steel on win % alone.",
        "Tick Weigh by accept chance: scores become 18 and 63, so Venomfang is chosen."] },
    { id: "deaths", title: "Protecting a warrior",
      text: "Pip Squeak is an 80% win but Brak dies in 20% of those fights. Lady Singer is 75% with no deaths.",
      warriors: ["Brak"], opps: ["Pip Squeak", "Lady Singer"], opts: { xpMode: "Off", skipNew: false }, overrides: {}, steps: [
        "The plan picks Pip Squeak (80%).",
        "Tick Count my deaths against a target: 80 minus half of 20 is 70, so Lady Singer (75) wins."] },
    { id: "manager", title: "A manager you will not fight",
      text: "Bonecrusher and Skarn both belong to Ilneval. Leave that manager out and the planner re-plans without them.",
      warriors: ["Grimtooth", "Vex"], opps: ["Bonecrusher", "Skarn", "Venomfang", "Hollow Jack"],
      opts: { xpMode: "Off", skipNew: false }, overrides: {}, steps: [
        "Tick Ilneval under Leave out managers.",
        "Both warriors move to the best remaining opponents and the note line says: Leaving out: Ilneval."] },
    { id: "experience", title: "Matching experience",
      text: "Brak has 6 fights; the gap for Rookies is 4, so 2 to 10 fights is ideal. Skarn has 20 fights and is a 70% win. Kaiser Wil has 8 fights and is 66%.",
      warriors: ["Brak"], opps: ["Skarn", "Kaiser Wil"], opts: { xpMode: "Prefer", skipNew: false },
      overrides: { cells: { "Brak|Skarn": [70, 8], "Brak|Kaiser Wil": [66, 12] } }, steps: [
        "In Prefer mode Skarn is 10 fights past the gap, so its score drops by 30 points and Kaiser Wil is chosen.",
        "Switch Match experience to Require: Skarn is not offered at all.",
        "Switch to Off: Skarn wins on win % alone."] },
    { id: "zero", title: "The 0-0-0 rule",
      text: "Newblood has never fought. Tomm has had nine fights; Ilse is a brand-new 0-0-0 warrior herself.",
      warriors: ["Tomm", "Ilse"], opps: ["Newblood", "Greenhorn", "Lady Singer", "Pip Squeak"], opts: { xpMode: "Off", skipNew: true },
      overrides: {}, steps: [
        "Select Tomm and look at Change a pick: Newblood is not in his list, but Ilse (also 0-0-0) is allowed to face him.",
        "Untick Skip 0-0-0 opponents: Newblood now appears in Tomm's list (as Taken by Ilse)."] }
  ];

  function clone(o) { return JSON.parse(JSON.stringify(o)); }

  function newState(presetId) {
    var p = PRESETS.filter(function (x) { return x.id === presetId; })[0] || PRESETS[0];
    var st = {
      preset: p.id,
      opts: Object.assign({}, DEFAULT_OPTS, p.opts || {}),
      inPlan: {}, visible: {}, excluded: {}, locks: {}, sel: null,
      cells: {}, acc: {}, base: {}
    };
    WARRIORS.forEach(function (w) { st.inPlan[w.id] = !p.warriors || p.warriors.indexOf(w.id) >= 0; });
    OPPS.forEach(function (o) {
      st.visible[o.name] = !p.opps || p.opps.indexOf(o.name) >= 0;
      st.acc[o.name] = o.acc;
      o.cells.forEach(function (c, i) { st.cells[WARRIORS[i].id + "|" + o.name] = c.slice(); });
    });
    var ov = p.overrides || {};
    Object.keys(ov.cells || {}).forEach(function (k) { st.cells[k] = ov.cells[k].slice(); });
    Object.keys(ov.acc || {}).forEach(function (k) { st.acc[k] = ov.acc[k]; });
    st.base = { cells: clone(st.cells), acc: clone(st.acc) };
    return st;
  }

  function candidates(st) {
    var o = st.opts, out = {};
    WARRIORS.forEach(function (w) {
      if (!st.inPlan[w.id]) return;
      var allowed = w.upper ? o.gapHigh : o.gapLow, list = [];
      OPPS.forEach(function (op) {
        if (!st.visible[op.name] || st.excluded[op.mgr]) return;
        if (o.skipNew && !untested(w) && untested(op)) return;
        var gap = Math.abs(fights(op) - fights(w));
        var excess = o.xpMode !== "Off" ? Math.max(0, gap - allowed) : 0;
        if (o.xpMode === "Require" && excess > 0) return;
        var c = st.cells[w.id + "|" + op.name];
        list.push({ tid: op.name, wins: c[0], n: 100, kills: Math.round(c[0] * 0.3), deaths: c[1], accept: st.acc[op.name],
                    gap: gap, excess: excess, xpen: o.xpMode === "Prefer" ? Sim.XP_PENALTY : 0, op: op });
      });
      out[w.id] = list;
    });
    return out;
  }

  /* Everything the page needs to draw: the plan rows, the headline numbers and the alternatives for the selection. */
  function compute(st) {
    var o = st.opts, cands = candidates(st);
    Object.keys(st.locks).forEach(function (w) {            // a lock on a target that has gone cannot stand
      var t = st.locks[w];
      if (!(w in cands) || (t !== null && !cands[w].some(function (c) { return c.tid === t; }))) delete st.locks[w];
    });
    var plan = Sim.solve(cands, o.minPct, st.locks, o.weighted, o.penalize);
    var conflicts = Sim.doubleBooked(cands, o.minPct, o.weighted, o.penalize);
    var takenBy = {};
    Object.keys(plan).forEach(function (w) { if (plan[w]) takenBy[plan[w].tid] = w; });
    var rows = [], planned = 0, exp = 0, sit = 0;
    WARRIORS.forEach(function (w) {
      if (!(w.id in cands)) return;
      var c = plan[w.id];
      if (!c) {
        sit++;
        var why = (w.id in st.locks && st.locks[w.id] === null) ? "sits out (you chose this)"
          : (!cands[w.id].length ? "no opponent left after your rules" : "no target at " + o.minPct + "% or better");
        rows.push({ w: w, out: true, notes: why });
        return;
      }
      planned++; exp += c.wins / c.n;
      var notes = [];
      if (w.id in st.locks) notes.push("locked by you");
      var best = cands[w.id].reduce(function (a, b) { return Sim.candValue(b, o.weighted, o.penalize) > Sim.candValue(a, o.weighted, o.penalize) ? b : a; });
      if (best.tid !== c.tid && !(w.id in st.locks) && takenBy[best.tid]) notes.push("best pick " + best.tid + " goes to " + takenBy[best.tid]);
      if (c.excess) notes.push(c.gap + " fights apart (over the gap by " + c.excess + ")");
      rows.push({ w: w, c: c, pct: 100 * c.wins / c.n, notes: notes.join("; ") });
    });
    var alts = [];
    if (st.sel && st.sel in cands) {
      var cur = plan[st.sel];
      cands[st.sel].slice().sort(function (a, b) { return Sim.candValue(b, o.weighted, o.penalize) - Sim.candValue(a, o.weighted, o.penalize); })
        .forEach(function (c) {
          var pct = 100 * c.wins / c.n, status, kind;
          if (cur && c.tid === cur.tid) { status = "In the plan" + (st.sel in st.locks ? " (locked)" : ""); kind = "plan"; }
          else if (takenBy[c.tid]) { status = "Taken by " + takenBy[c.tid]; kind = "out"; }
          else if (pct < o.minPct) { status = "Below " + o.minPct + "%"; kind = "out"; }
          else { status = "Free" + (c.excess ? ", " + c.excess + " past the experience gap" : ""); kind = ""; }
          alts.push({ c: c, pct: pct, status: status, kind: kind });
        });
    }
    return { cands: cands, plan: plan, rows: rows, planned: planned, total: rows.length, sit: sit, expected: exp,
             avg: planned ? 100 * exp / planned : 0, conflicts: conflicts, alts: alts };
  }

  return { WARRIORS: WARRIORS, OPPS: OPPS, PRESETS: PRESETS, newState: newState, compute: compute,
           fights: fights, untested: untested, DEFAULT_OPTS: DEFAULT_OPTS };
})();
if (typeof module !== "undefined") module.exports = PlannerModel;
