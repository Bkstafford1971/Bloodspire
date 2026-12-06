/* Team Planner solver: a line-for-line port of cf_plan.py (hungarian_min, cand_value, solve, double_booked)
   so the interactive example in the report gives the same answers as the app. */
var PlannerSim = (function () {
  var BONUS = 1.0, BIG = 1e9, DEATH_WEIGHT = 0.5, XP_PENALTY = 0.03;

  function candValue(c, weighted, penalize) {
    var n = Math.max(1, c.n);
    var v = c.wins / n;
    if (weighted) v *= c.accept / 100;
    if (penalize) v -= DEATH_WEIGHT * c.deaths / n;
    v -= (c.xpen || 0) * (c.excess || 0);
    return v + 1e-3 * c.accept / 100 + 1e-4 * c.kills / n;
  }

  function hungarianMin(cost) {
    var n = cost.length;
    if (n === 0) return [];
    var m = cost[0].length, INF = Infinity, j, i;
    var u = new Array(n + 1).fill(0), v = new Array(m + 1).fill(0);
    var p = new Array(m + 1).fill(0), way = new Array(m + 1).fill(0);
    for (i = 1; i <= n; i++) {
      p[0] = i;
      var j0 = 0, minv = new Array(m + 1).fill(INF), used = new Array(m + 1).fill(false);
      for (;;) {
        used[j0] = true;
        var i0 = p[j0], delta = INF, j1 = 0, row = cost[i0 - 1];
        for (j = 1; j <= m; j++) {
          if (!used[j]) {
            var cur = row[j - 1] - u[i0] - v[j];
            if (cur < minv[j]) { minv[j] = cur; way[j] = j0; }
            if (minv[j] < delta) { delta = minv[j]; j1 = j; }
          }
        }
        for (j = 0; j <= m; j++) {
          if (used[j]) { u[p[j]] += delta; v[j] -= delta; } else { minv[j] -= delta; }
        }
        j0 = j1;
        if (p[j0] === 0) break;
      }
      for (;;) {
        var jj = way[j0];
        p[j0] = p[jj];
        j0 = jj;
        if (j0 === 0) break;
      }
    }
    var ans = new Array(n).fill(-1);
    for (j = 1; j <= m; j++) if (p[j]) ans[p[j] - 1] = j - 1;
    return ans;
  }

  /* cands: {wid: [cand]}; locks: {wid: tid | null}; returns {wid: cand | null} */
  function solve(cands, minPct, locks, weighted, penalize) {
    locks = locks || {};
    var out = {}, taken = {}, wid, k;
    Object.keys(locks).forEach(function (w) {
      if (!(w in cands)) return;
      var tid = locks[w];
      if (tid === null) { out[w] = null; return; }
      var c = cands[w].filter(function (x) { return x.tid === tid; })[0];
      if (c) { out[w] = c; taken[tid] = true; }
    });
    var free = Object.keys(cands).filter(function (w) { return !(w in out); });
    var allowed = {};
    free.forEach(function (w) {
      allowed[w] = cands[w].filter(function (c) {
        return !taken[c.tid] && 100 * c.wins / Math.max(1, c.n) >= minPct;
      });
    });
    var colSet = {};
    free.forEach(function (w) { allowed[w].forEach(function (c) { colSet[c.tid] = true; }); });
    var cols = Object.keys(colSet).sort();
    var index = {};
    cols.forEach(function (t, j) { index[t] = j; });
    var n = free.length;
    if (n) {
      var cost = [];
      for (var i = 0; i < n; i++) {
        var row = [];
        for (k = 0; k < cols.length; k++) row.push(BIG);
        for (k = 0; k < n; k++) row.push(0);
        cost.push(row);
      }
      free.forEach(function (w, i) {
        allowed[w].forEach(function (c) { cost[i][index[c.tid]] = -(candValue(c, weighted, penalize) + BONUS); });
      });
      var pick = hungarianMin(cost);
      free.forEach(function (w, i) {
        var j = pick[i];
        if (j >= 0 && j < cols.length) {
          var tid = cols[j];
          out[w] = allowed[w].filter(function (c) { return c.tid === tid; })[0];
        } else out[w] = null;
      });
    }
    return out;
  }

  /* how many targets would be claimed by two or more warriors if everyone took their own favourite */
  function doubleBooked(cands, minPct, weighted, penalize) {
    var claims = {};
    Object.keys(cands).forEach(function (w) {
      var ok = cands[w].filter(function (c) { return 100 * c.wins / Math.max(1, c.n) >= minPct; });
      if (!ok.length) return;
      var best = ok.reduce(function (a, b) { return candValue(b, weighted, penalize) > candValue(a, weighted, penalize) ? b : a; });
      claims[best.tid] = (claims[best.tid] || 0) + 1;
    });
    return Object.keys(claims).filter(function (t) { return claims[t] > 1; }).length;
  }

  return { candValue: candValue, hungarianMin: hungarianMin, solve: solve, doubleBooked: doubleBooked, XP_PENALTY: XP_PENALTY };
})();
if (typeof module !== "undefined") module.exports = PlannerSim;
