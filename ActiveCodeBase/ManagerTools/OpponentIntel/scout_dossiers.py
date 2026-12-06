"""Bloodspire Scout Dossiers.

Gathers every report saved in the Scout Desk library into one dossier dashboard (index.html): pick a manager, then
narrow their warriors by team and arena. Each warrior shows all their reports, newest first.

Run:  python scout_dossiers.py [library folder] [--no-open]     (or double-click RUN_ScoutDossiers.bat)
With no folder given it uses the library set in settings.json (Scout Desk's), or OpponentIntel/scout_library.
The page is written to <library>/dossiers/index.html and opens in your browser. Nothing is written to the game saves.
"""
import json
import os
import sys
import time
import urllib.parse
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sd_library as L  # noqa: E402

ARENA_NAME = {"normal": "Regular arena", "elite": "Elite Spire", "veteran": "Soul Spire"}

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scouting Dossiers</title>
<style>
:root { --pit:#17120F; --slab:#221B17; --stone:#2E2520; --edge:#40342D; --bone:#E6DCC8; --dust:#A0937E;
        --brass:#CFA23A; --blood-txt:#E8725F; --bad-bg:#38191A; color-scheme:dark; }
* { box-sizing:border-box; }
[hidden] { display:none !important; }
body { margin:0; background:var(--pit); color:var(--bone); font:14px/1.5 'Segoe UI',Tahoma,Arial,sans-serif; }
.wrap { max-width:1060px; margin:0 auto; padding:0 max(16px, 4vw); }
header.top { padding:26px 0 14px; }
h1 { font:700 30px/1.2 Georgia,'Times New Roman',serif; margin:0; letter-spacing:.02em; }
h2 { font:700 22px/1.25 Georgia,serif; margin:0; color:var(--brass); }
h3 { font:700 17px/1.3 Georgia,serif; margin:0; }
.sub { color:var(--dust); margin:4px 0 0; }

/* Filter bar: stays on screen while scrolling a long dossier */
.bar { position:sticky; top:0; z-index:5; background:var(--pit); border-bottom:1px solid var(--edge); padding:10px 0; }
.bar .wrap { display:flex; flex-wrap:wrap; gap:10px 16px; align-items:center; }
.bar label { display:flex; gap:8px; align-items:center; color:var(--dust); font-size:12px; text-transform:uppercase;
             letter-spacing:.06em; }
select { padding:7px 10px; background:var(--slab); color:var(--bone); border:1px solid var(--edge); border-radius:4px;
         font:14px 'Segoe UI',Tahoma,Arial,sans-serif; text-transform:none; letter-spacing:normal; cursor:pointer; }
#f-manager { min-width:230px; font-weight:600; }
#f-team, #f-arena { min-width:180px; }
select:disabled { opacity:.45; cursor:not-allowed; }
select:focus-visible, button:focus-visible, summary:focus-visible { outline:2px solid var(--brass); outline-offset:2px; }
.bar .count { margin-left:auto; color:var(--dust); font-size:13px; }
.btn { background:transparent; color:var(--dust); border:1px solid var(--edge); border-radius:4px; padding:6px 12px;
       font:13px 'Segoe UI',Tahoma,Arial,sans-serif; cursor:pointer; }
.btn:hover { color:var(--bone); border-color:var(--dust); }

main { padding:20px 0 48px; display:grid; gap:20px; }
.tiles { display:flex; flex-wrap:wrap; gap:12px; }
.tile { background:var(--slab); border:1px solid var(--edge); border-radius:4px; padding:10px 16px; min-width:130px; }
.tile b { display:block; font:700 22px Georgia,serif; color:var(--brass); font-variant-numeric:tabular-nums; }
.tile span { color:var(--dust); font-size:12px; text-transform:uppercase; letter-spacing:.07em; }
.scroll { overflow-x:auto; }
table { border-collapse:collapse; width:100%; }
th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--edge); vertical-align:top; }
th { color:var(--dust); font-size:12px; text-transform:uppercase; letter-spacing:.06em; background:var(--stone); }
td.n { text-align:right; font-variant-numeric:tabular-nums; }
.pick { background:none; border:0; padding:0; color:var(--brass); font:600 14px 'Segoe UI',Tahoma,Arial,sans-serif;
        cursor:pointer; text-decoration:underline; text-underline-offset:3px; text-align:left; }
.hint { color:var(--dust); margin:0; }

.mgr-head { display:grid; gap:4px; }
.chk { cursor:pointer; text-transform:none !important; letter-spacing:normal !important; font-size:13px !important; color:var(--bone) !important; }
.chk input { width:16px; height:16px; accent-color:var(--brass); cursor:pointer; margin:0; }
.chk:has(input:disabled) { opacity:.45; cursor:not-allowed; }

/* Warrior list (left) and the chosen dossier (right) */
.layout { display:grid; grid-template-columns:minmax(240px, 300px) minmax(0, 1fr); gap:18px; align-items:start; }
.wlist { display:grid; gap:6px; position:sticky; top:calc(var(--bar-h, 64px) + 12px); max-height:calc(100vh - var(--bar-h, 64px) - 24px);
         overflow-y:auto; padding-right:4px; align-content:start; }
.wlist h3 { font:600 12px 'Segoe UI',Tahoma,Arial,sans-serif; color:var(--dust); text-transform:uppercase; letter-spacing:.06em; margin:0 0 2px; }
.witem { display:grid; gap:1px; text-align:left; width:100%; background:var(--slab); color:var(--bone); border:1px solid var(--edge);
         border-left:3px solid var(--edge); border-radius:4px; padding:8px 10px; cursor:pointer; font:13px 'Segoe UI',Tahoma,Arial,sans-serif; }
.witem:hover { border-color:var(--dust); }
.witem[aria-current="true"] { border-color:var(--brass); border-left-color:var(--brass); background:var(--stone); }
.witem b { font:700 14px Georgia,serif; }
.witem span { color:var(--dust); font-size:12px; }
.detail { display:grid; gap:16px; min-width:0; }
.warrior, #detail { scroll-margin-top:calc(var(--bar-h, 64px) + 12px); }
.placeholder { background:var(--slab); border:1px dashed var(--edge); border-radius:4px; padding:28px 20px; color:var(--dust); text-align:center; }
@media (max-width:860px) { .layout { grid-template-columns:1fr; } .wlist { position:static; max-height:none; } }
.team { background:var(--slab); border:1px solid var(--edge); border-radius:4px; padding:16px 18px; display:grid; gap:14px; }
.warrior { border-top:1px solid var(--edge); padding-top:14px; display:grid; gap:8px; }
.team .warrior:first-of-type { border-top:0; padding-top:0; }
.facts { display:flex; flex-wrap:wrap; gap:4px 18px; color:var(--dust); font-size:13px; }
.facts b { color:var(--bone); font-weight:600; }
.tag { display:inline-block; font:700 11px 'Segoe UI',Tahoma,Arial,sans-serif; padding:1px 7px; border-radius:3px;
       margin-left:8px; background:var(--stone); color:var(--dust); vertical-align:middle; letter-spacing:.03em; }
.tag.dead { background:var(--bad-bg); color:var(--blood-txt); }
details { background:var(--pit); border:1px solid var(--edge); border-radius:4px; }
summary { cursor:pointer; padding:7px 12px; font-size:13px; }
summary .meta { color:var(--dust); }
pre { margin:0; padding:12px 14px; border-top:1px solid var(--edge); white-space:pre-wrap; word-wrap:break-word;
      font:13px/1.45 Consolas,'Courier New',monospace; }
.none { color:var(--dust); font-style:italic; }
footer { color:var(--dust); font-size:12px; padding-bottom:32px; }
@media (max-width:620px) { .bar label { width:100%; } .bar select { flex:1; } .bar .count { margin-left:0; } }
.print-only { display:none; }

/* PDF export (Export PDF button or Ctrl+P): the dossier only, on white, one warrior per page */
@media print {
  @page { margin:14mm 12mm; }
  :root { color-scheme:light; background:#fff; }
  html, body { background:#fff !important; }
  body { color:#000; font-size:11pt; }
  .wrap { max-width:none; padding:0; }
  .bar, .wlist, .placeholder, footer, header.top .sub, .btn { display:none !important; }
  header.top { padding:0 0 4mm; }
  h1 { font-size:18pt; }
  h2 { color:#000; }
  .print-only { display:block; color:#444; font-size:10pt; }
  .layout { display:block; }
  .mgr-head { border-bottom:1.5pt solid #000; padding-bottom:3mm; margin-bottom:2mm; }
  .mgr-head .sub, .facts { color:#444; }
  .team { background:#fff; border:0; padding:0; gap:3mm; }
  .team > h2 { display:none; }
  .warrior { border:0; padding:0; break-before:page; gap:2mm; }
  .detail > .team:first-child .warrior:first-of-type { break-before:auto; }
  .warrior h3 { font-size:15pt; border-bottom:.75pt solid #999; padding-bottom:1mm; }
  .facts b, summary, pre { color:#000; }
  .tag { background:#eee; color:#000; }
  .tag.dead { background:#f3d6d6; color:#7a0000; }
  details { background:#fff; border:.75pt solid #999; break-inside:auto; }
  summary { list-style:none; font-weight:normal; }
  summary::-webkit-details-marker { display:none; }
  summary .meta { color:#444; }
  pre { border-top:.75pt solid #999; font-size:9pt; line-height:1.35; }
  main { padding:0; gap:4mm; }
}
</style>
</head>
<body>
<div class="wrap"><header class="top"><h1>Scouting Dossiers</h1>
<p class="sub">Every report saved from the Scout Desk. Built __BUILT__.</p></header></div>

<div class="bar" role="group" aria-label="Choose what to show"><div class="wrap">
  <label for="f-manager">Manager <select id="f-manager"></select></label>
  <label for="f-team">Team <select id="f-team" disabled></select></label>
  <label for="f-arena">Arena <select id="f-arena" disabled></select></label>
  <label class="chk" for="f-all"><input type="checkbox" id="f-all" disabled> Show all listed warriors</label>
  <button type="button" class="btn" id="f-pdf" hidden title="Opens the print window: choose Save as PDF">Export PDF</button>
  <button type="button" class="btn" id="f-clear" hidden>All managers</button>
  <span class="count" id="f-count" aria-live="polite"></span>
</div></div>

<div class="wrap"><main id="main"></main>
<footer>Library: __LIB__. Records and status are as of each report. The Arena filter uses the arena each warrior was in at their latest report.</footer></div>

<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  var D = JSON.parse(document.getElementById('data').textContent);
  var ARENA = {normal: 'Regular arena', elite: 'Elite Spire', veteran: 'Soul Spire'};
  var ORDER = ['normal', 'elite', 'veteran'];
  var selM = document.getElementById('f-manager'), selT = document.getElementById('f-team'), selA = document.getElementById('f-arena');
  var main = document.getElementById('main'), count = document.getElementById('f-count'), clear = document.getElementById('f-clear');

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function plural(n, w) { return n + ' ' + w + (n === 1 ? '' : 's'); }
  function mgr() { return D.managers.filter(function (m) { return m.key === selM.value; })[0]; }
  function flat(m) { var out = []; m.teams.forEach(function (t) { t.warriors.forEach(function (w) { out.push({t: t, w: w}); }); }); return out; }
  function match(x, team, arena) { return (!team || x.t.id === team) && (!arena || x.w.arena === arena); }

  // ---- dropdowns
  selM.innerHTML = '<option value="">Choose a manager\u2026</option>' + D.managers.map(function (m) {
    return '<option value="' + esc(m.key) + '">' + esc(m.name) + ' (' + plural(m.n_warriors, 'warrior') + ')</option>'; }).join('');

  function refreshOptions() {
    var m = mgr(), on = !!m;
    selT.disabled = selA.disabled = !on; clear.hidden = !on;
    if (!on) { selT.innerHTML = '<option value="">All teams</option>'; selA.innerHTML = '<option value="">All arenas</option>'; return; }
    var all = flat(m), t = selT.value, a = selA.value;
    // each list shows how many warriors each choice leaves, given the other filter
    selT.innerHTML = '<option value="">All teams (' + all.filter(function (x) { return match(x, '', a); }).length + ')</option>' +
      m.teams.map(function (tm) { var n = all.filter(function (x) { return match(x, tm.id, a); }).length;
        return '<option value="' + esc(tm.id) + '">' + esc(tm.name) + ' (' + n + ')</option>'; }).join('');
    var arenas = ORDER.filter(function (k) { return all.some(function (x) { return x.w.arena === k; }); });
    selA.innerHTML = '<option value="">All arenas (' + all.filter(function (x) { return match(x, t, ''); }).length + ')</option>' +
      arenas.map(function (k) { var n = all.filter(function (x) { return match(x, t, k); }).length;
        return '<option value="' + k + '">' + ARENA[k] + ' (' + n + ')</option>'; }).join('');
    selT.value = m.teams.some(function (tm) { return tm.id === t; }) ? t : '';
    selA.value = arenas.indexOf(a) >= 0 ? a : '';
  }

  // ---- views
  function overview() {
    var nw = 0, nr = 0; D.managers.forEach(function (m) { nw += m.n_warriors; nr += m.n_reports; });
    count.textContent = '';
    main.innerHTML = '<div class="tiles"><div class="tile"><b>' + D.managers.length + '</b><span>Managers</span></div>' +
      '<div class="tile"><b>' + nw + '</b><span>Warriors</span></div><div class="tile"><b>' + nr + '</b><span>Reports</span></div></div>' +
      '<p class="hint">Choose a manager above, or from the list below, to open their dossier.</p>' +
      '<section><div class="scroll"><table><thead><tr><th>Manager</th><th>Teams</th><th>Warriors</th><th>Reports</th><th>Last scouted</th></tr></thead><tbody>' +
      D.managers.map(function (m) {
        return '<tr><td><button type="button" class="pick" data-key="' + esc(m.key) + '">' + esc(m.name) + '</button></td><td>' +
          esc(m.teams.map(function (t) { return t.name; }).join(', ')) + '</td><td class="n">' + m.n_warriors + '</td><td class="n">' +
          m.n_reports + '</td><td>' + esc(m.last.slice(0, 16)) + '</td></tr>'; }).join('') +
      '</tbody></table></div></section>';
  }

  function report(r, open) {
    var head = '<b>' + esc(r.created.slice(0, 16)) + '</b> <span class="meta">&middot; turn ' + esc(r.turn) + ' &middot; ' +
      esc(ARENA[r.arena] || r.arena) + ' &middot; ' + esc(r.scout) + ' &middot; ' + esc(r.fight || 'no fight (appearance and equipment)') +
      ' &middot; ' + (r.mistakes ? 'with scout mistakes' : 'exact') + '</span>';
    return '<details' + (open ? ' open' : '') + '><summary>' + head + '</summary><pre>' + esc(r.text) + '</pre></details>';
  }

  var sel = '';                                       // chosen warrior: "team id|name"
  var chkAll = document.getElementById('f-all'), bar = document.querySelector('.bar'), pdf = document.getElementById('f-pdf');
  function wkey(x) { return x.t.id + '|' + x.w.name; }
  function wid(k) { return 'w-' + k.replace(/[^A-Za-z0-9]+/g, '-'); }

  function article(x) {
    var w = x.w, last = w.reports[0], first = w.reports[w.reports.length - 1];
    var tag = w.status === 'living' ? '' : '<span class="tag' + (w.status === 'dead' ? ' dead' : '') + '">' + esc(w.status) + '</span>';
    var span = first.created.slice(0, 10) === last.created.slice(0, 10) ? '<b>' + esc(last.created.slice(0, 10)) + '</b>'
      : '<b>' + esc(first.created.slice(0, 10)) + '</b> to <b>' + esc(last.created.slice(0, 10)) + '</b>';
    return '<article class="warrior" id="' + wid(wkey(x)) + '"><h3>' + esc(w.name) + tag + '</h3><div class="facts">' +
      '<span>Team <b>' + esc(x.t.name) + '</b></span><span>Race <b>' + esc(w.race) + '</b></span>' +
      '<span>Arena <b>' + esc(ARENA[w.arena] || w.arena) + '</b></span>' +
      '<span>Record at last report <b>' + esc(last.record) + '</b> (' + esc(last.fights) + ' fights)</span>' +
      '<span>Reports <b>' + w.reports.length + '</b></span><span>Scouted ' + span + '</span></div>' +
      w.reports.map(function (r, i) { return report(r, i === 0); }).join('') + '</article>';
  }

  function dossier() {
    var m = mgr(), t = selT.value, a = selA.value, all = flat(m);
    var shown = all.filter(function (x) { return match(x, t, a); });
    if (!shown.some(function (x) { return wkey(x) === sel; })) sel = '';   // chosen warrior filtered out
    count.textContent = shown.length === all.length ? plural(all.length, 'warrior') : shown.length + ' of ' + plural(all.length, 'warrior');
    var html = '<div class="mgr-head"><h2>' + esc(m.name) + '</h2><p class="sub">' + plural(m.teams.length, 'team') + ' &middot; ' +
      plural(m.n_warriors, 'warrior') + ' scouted &middot; ' + plural(m.n_reports, 'report') + ' &middot; last scouted ' + esc(m.last.slice(0, 16)) + '</p>' +
      '<p class="print-only" id="print-line"></p></div>';
    if (!shown.length) {
      main.innerHTML = html + '<p class="none">None of ' + esc(m.name) + '\u2019s scouted warriors match this team and arena.</p>';
      return;
    }
    var list = '<nav class="wlist" aria-label="Warriors"><h3>' + plural(shown.length, 'warrior') + '</h3>' + shown.map(function (x) {
      var w = x.w, last = w.reports[0];
      return '<button type="button" class="witem" data-k="' + esc(wkey(x)) + '" aria-current="' + (wkey(x) === sel) + '">' +
        '<b>' + esc(w.name) + '</b><span>' + esc(x.t.name) + ' &middot; ' + esc(ARENA[w.arena] || w.arena) + '</span>' +
        '<span>' + esc(last.record) + ' &middot; ' + plural(w.reports.length, 'report') + '</span></button>'; }).join('') + '</nav>';
    var detail;
    if (chkAll.checked) {
      detail = '';
      m.teams.forEach(function (tm) {
        var ws = shown.filter(function (x) { return x.t === tm; });
        if (ws.length) detail += '<section class="team"><h2>' + esc(tm.name) + ' <span class="tag">team ' + esc(tm.id) + '</span></h2>' +
          ws.map(article).join('') + '</section>';
      });
    } else if (sel) {
      var x = shown.filter(function (s) { return wkey(s) === sel; })[0];
      detail = '<section class="team">' + article(x) + '</section>';
    } else {
      detail = '<div class="placeholder">Select a warrior from the list to read their scouting reports,<br>' +
        'or tick <b>Show all listed warriors</b> to read every listed warrior\u2019s reports.</div>';
    }
    main.innerHTML = html + '<div class="layout">' + list + '<div class="detail" id="detail">' + detail + '</div></div>';
  }

  // ---- state (kept in the address so a refresh or bookmark returns to the same view)
  function render(save) {
    refreshOptions();
    chkAll.disabled = !mgr();
    pdf.hidden = !mgr();
    if (mgr()) dossier(); else { sel = ''; overview(); }
    document.documentElement.style.setProperty('--bar-h', bar.offsetHeight + 'px');
    if (save) {
      var h = selM.value ? 'm=' + encodeURIComponent(selM.value) + (selT.value ? '&t=' + encodeURIComponent(selT.value) : '') +
        (selA.value ? '&a=' + encodeURIComponent(selA.value) : '') + (sel ? '&w=' + encodeURIComponent(sel) : '') +
        (chkAll.checked ? '&all=1' : '') : '';
      try { history.replaceState(null, '', h ? '#' + h : location.pathname); } catch (e) {}
    }
  }
  function top() { window.scrollTo(0, 0); }
  selM.addEventListener('change', function () { selT.value = ''; selA.value = ''; sel = ''; render(true); top(); });
  selT.addEventListener('change', function () { render(true); });
  selA.addEventListener('change', function () { render(true); });
  chkAll.addEventListener('change', function () {
    render(true);
    if (chkAll.checked && sel) { var el = document.getElementById(wid(sel)); if (el) el.scrollIntoView(); }
  });
  clear.addEventListener('click', function () { selM.value = ''; render(true); selM.focus(); });
  window.addEventListener('resize', function () { document.documentElement.style.setProperty('--bar-h', bar.offsetHeight + 'px'); });
  main.addEventListener('click', function (ev) {
    var b = ev.target.closest('.pick');
    if (b) { selM.value = b.dataset.key; selT.value = ''; selA.value = ''; sel = ''; render(true); top(); return; }
    var w = ev.target.closest('.witem');
    if (!w) return;
    sel = w.dataset.k;
    render(true);
    var target = chkAll.checked ? document.getElementById(wid(sel)) : document.getElementById('detail');
    var item = document.querySelector('.witem[data-k="' + CSS.escape(sel) + '"]');
    if (item) item.focus({preventScroll: true});
    // jump to the dossier when it is not already beside the list (show-all mode, or the stacked phone layout)
    if (target && (chkAll.checked || window.innerWidth <= 860)) target.scrollIntoView();
  });

  // ---- PDF export: print the dossier on the right (every listed warrior when none is picked), all reports unfolded
  var printState = null;
  function beforePrint() {
    var m = mgr();
    if (!m || printState) return;
    printState = {title: document.title, tempAll: false, closed: []};
    if (!chkAll.checked && !sel) { chkAll.checked = true; printState.tempAll = true; render(false); }
    document.querySelectorAll('#detail details:not([open])').forEach(function (d) { d.open = true; printState.closed.push(d); });
    var tName = selT.value ? selT.options[selT.selectedIndex].text.replace(/ \(\d+\)$/, '') : 'All teams';
    var aName = selA.value ? ARENA[selA.value] : 'All arenas';
    var who = (!printState.tempAll && !chkAll.checked && sel) ? sel.split('|').slice(1).join('|') : null;
    var line = document.getElementById('print-line');
    if (line) line.textContent = 'Team: ' + tName + ' · Arena: ' + aName + (who ? ' · Warrior: ' + who : '') +
      ' · Exported ' + new Date().toISOString().slice(0, 16).replace('T', ' ');
    document.title = ['Dossier', m.name, who || (selT.value ? tName : null), selA.value ? aName : null].filter(Boolean).join(' - ');
  }
  function afterPrint() {
    if (!printState) return;
    var s = printState; printState = null;
    document.title = s.title;
    if (s.tempAll) { chkAll.checked = false; render(false); }
    else s.closed.forEach(function (d) { d.open = false; });
  }
  window.addEventListener('beforeprint', beforePrint);
  window.addEventListener('afterprint', afterPrint);
  pdf.addEventListener('click', function () { beforePrint(); window.print(); setTimeout(afterPrint, 0); });

  var q = {}; location.hash.replace(/^#/, '').split('&').forEach(function (p) {
    var kv = p.split('='); if (kv[0]) q[kv[0]] = decodeURIComponent(kv[1] || ''); });
  if (q.m && D.managers.some(function (m) { return m.key === q.m; })) {
    selM.value = q.m; refreshOptions(); selT.value = q.t || ''; selA.value = q.a || ''; sel = q.w || ''; chkAll.checked = q.all === '1';
  }
  render(false);
})();
</script>
</body>
</html>
"""


def _data(reports):
    """Group the library (newest first) into managers -> teams -> warriors -> reports for the page."""
    mgrs = {}
    for r in reports:
        mk = str(r.get("manager") or "Unknown").strip().lower()
        m = mgrs.setdefault(mk, {"key": mk, "name": r.get("manager") or "Unknown", "teams": {}})
        tid = str(r.get("team_id", "?"))
        t = m["teams"].setdefault(tid, {"id": tid, "name": r.get("team") or "?", "warriors": {}})
        w = t["warriors"].setdefault(r.get("warrior") or "?", {
            "name": r.get("warrior") or "?", "race": r.get("race") or "?",
            "arena": r.get("arena") or "normal",              # arena at the latest report
            "status": r.get("status") or "living", "reports": []})
        w["reports"].append({
            "created": r.get("created", ""), "turn": r.get("turn", "?"), "arena": r.get("arena") or "normal",
            "scout": "%s (%s)" % (r.get("scout_name") or "scout", r.get("scout_type") or "?"),
            "fight": r.get("fight_label") or "", "mistakes": bool(r.get("mistakes")),
            "record": "%s-%s-%s" % (r.get("wins", 0), r.get("losses", 0), r.get("kills", 0)),
            "fights": r.get("fights", 0), "text": r.get("text", "")})
    out = []
    for m in sorted(mgrs.values(), key=lambda m: m["name"].lower()):
        teams = []
        for t in sorted(m["teams"].values(), key=lambda t: t["name"].lower()):
            t["warriors"] = sorted(t["warriors"].values(), key=lambda w: w["name"].lower())
            teams.append(t)
        m["teams"] = teams
        ws = [w for t in teams for w in t["warriors"]]
        m["n_warriors"] = len(ws)
        m["n_reports"] = sum(len(w["reports"]) for w in ws)
        m["last"] = max(w["reports"][0]["created"] for w in ws)
        out.append(m)
    return {"managers": out}


def build(lib):
    """Write the dossier dashboard for library `lib`. Returns (index path, number of managers, number of reports)."""
    reports = L.load_reports(lib)
    out = os.path.join(lib, "dossiers")
    os.makedirs(out, exist_ok=True)
    for fn in os.listdir(out):                       # pages earlier versions of this tool wrote
        if fn in ("index.html", "open.html") or (fn.startswith("manager_") and fn.endswith(".html")):
            os.remove(os.path.join(out, fn))
    data = _data(reports)
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")      # safe inside <script>
    page = (PAGE.replace("__BUILT__", time.strftime("%Y-%m-%d %H:%M"))
                .replace("__LIB__", _html(lib))
                .replace("__DATA__", blob))
    index = os.path.join(out, "index.html")
    with open(index, "w", encoding="utf-8") as f:
        f.write(page)
    return index, len(data["managers"]), len(reports)


def open_in_browser(index, manager=None, arena=None, show_all=False):
    """Open the dashboard, optionally already on one manager / arena. Windows drops the #part of a file link when it
    hands it to the browser, so a one-line page next to the dashboard does the jump."""
    parts = []
    if manager:
        parts.append("m=" + urllib.parse.quote(str(manager).strip().lower()))
        if arena:
            parts.append("a=" + urllib.parse.quote(arena))
        if show_all:
            parts.append("all=1")
    target = index
    if parts:
        target = os.path.join(os.path.dirname(index), "open.html")
        with open(target, "w", encoding="utf-8") as f:
            f.write('<!DOCTYPE html><meta charset="utf-8"><title>Scouting Dossiers</title>'
                    '<script>location.replace("index.html#%s");</script>'
                    '<a href="index.html">Open the dossiers</a>' % "&".join(parts))
    webbrowser.open("file:///" + target.replace("\\", "/"))


def _html(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _settings():
    try:
        with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _tell(msg):
    """Print, or show a message box when there is no console (launched with pythonw from the Manager Hub)."""
    if sys.stdout is not None:
        print(msg)
        return
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("Scout Dossiers", msg)
        root.destroy()
    except Exception:
        pass


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    lib = args[0] if args else L.library_dir(_settings())
    if not L.load_reports(lib):
        _tell("No saved scout reports found in %s.\nMake some reports in the Scout Desk with library saving on first." % lib)
        return 1
    index, n_m, n_r = build(lib)
    if sys.stdout is not None:      # quiet when launched without a console: the page opening is the confirmation
        print("Built the dossier dashboard for %d manager%s from %d report%s:\n  %s" % (n_m, "s" * (n_m != 1), n_r, "s" * (n_r != 1), index))
    if "--no-open" not in sys.argv:
        webbrowser.open("file:///" + index.replace("\\", "/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
