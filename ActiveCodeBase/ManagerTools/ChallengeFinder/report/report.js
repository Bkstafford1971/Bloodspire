/* Interactive behaviour for the Bloodspire Warrior Optimizer report. Plain JavaScript, no libraries. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  /* ================================================================== theme */
  var root = document.documentElement;
  var savedTheme = store("bs-theme");
  if (savedTheme) root.setAttribute("data-theme", savedTheme);
  $("#themeBtn").addEventListener("click", function () {
    var t = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    root.setAttribute("data-theme", t); store("bs-theme", t);
  });

  /* ================================================================== views and navigation */
  var VIEWS = ["home", "guide", "screens", "lab", "arch"];
  var current = "home";
  function showView(v, keepScroll) {
    if (VIEWS.indexOf(v) < 0) v = "home";
    current = v;
    VIEWS.forEach(function (n) { $("#v-" + n).classList.toggle("on", n === v); });
    $$(".tab").forEach(function (t) { t.setAttribute("aria-selected", t.dataset.view === v ? "true" : "false"); });
    $(".side.open") && $(".side.open").classList.remove("open");
    if (!keepScroll) window.scrollTo(0, 0);
  }
  function viewOf(node) { var v = node.closest(".view"); return v ? v.id.slice(2) : current; }
  function expandPath(node) {
    var s = node.closest(".sec");
    while (s) { s.classList.remove("collapsed"); s.classList.remove("hidden"); s = s.parentElement && s.parentElement.closest(".sec"); }
  }
  function go(target, opts) {
    opts = opts || {};
    var node = typeof target === "string" ? document.getElementById(target) : target;
    if (!node) return;
    var v = viewOf(node);
    if (node.closest(".sec.hidden") && v === "guide") { $("#topicSel").value = ""; applyTopic(); }
    showView(v, true);
    expandPath(node);
    var head = node.classList.contains("sec") ? node : node;
    setTimeout(function () {
      head.scrollIntoView({ behavior: "smooth", block: "start" });
      head.classList.remove("flash"); void head.offsetWidth; head.classList.add("flash");
      if (opts.terms) markTerms(head, opts.terms);
    }, 30);
    try { history.replaceState(null, "", "#" + (node.id || "")); } catch (e) {}
  }
  $$(".tab").forEach(function (t) { t.addEventListener("click", function () { showView(t.dataset.view); try { history.replaceState(null, "", "#" + t.dataset.view); } catch (e) {} }); });
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[href^='#']");
    if (!a) return;
    var id = a.getAttribute("href").slice(1);
    if (!id) return;
    if (VIEWS.indexOf(id) >= 0) { e.preventDefault(); showView(id); return; }
    var t = document.getElementById(id);
    if (t) { e.preventDefault(); go(t); }
  });
  $$(".burger").forEach(function (b) { b.addEventListener("click", function () { var s = b.closest(".view").querySelector(".side"); s && s.classList.toggle("open"); }); });
  $$("[data-go]").forEach(function (b) { b.addEventListener("click", function () { var d = b.dataset.go; if (VIEWS.indexOf(d) >= 0) showView(d); else go(d); }); });

  /* ================================================================== collapsible sections */
  $$(".sec").forEach(function (s) {
    var head = $(":scope > .sechead", s);
    var lvl = parseInt(s.dataset.lvl, 10);
    if (lvl >= 3) s.classList.add("collapsed");
    head.addEventListener("click", function (e) { if (e.target.closest("a")) return; s.classList.toggle("collapsed"); });
    var tg = $(".tg", head); tg.setAttribute("aria-expanded", String(!s.classList.contains("collapsed")));
    tg.setAttribute("aria-label", "Expand or collapse section");
    var obs = new MutationObserver(function () { tg.setAttribute("aria-expanded", String(!s.classList.contains("collapsed"))); });
    obs.observe(s, { attributes: true, attributeFilter: ["class"] });
  });
  $$("[data-expand]").forEach(function (b) {
    b.addEventListener("click", function () {
      var doc = $("#" + b.dataset.doc), open = b.dataset.expand === "all";
      $$(".sec", doc).forEach(function (s) { if (!s.classList.contains("hidden")) s.classList.toggle("collapsed", !open); });
    });
  });

  /* ================================================================== tables: filter and sort */
  $$("table.dt").forEach(function (t) {
    var rows = $$("tbody tr", t), wrap = t.closest(".tablewrap");
    if (rows.length >= 5) {
      var bar = el("div", "ttools", '<input type="search" placeholder="Filter rows..." aria-label="Filter table rows"><span></span>');
      wrap.insertBefore(bar, t);
      var inp = $("input", bar), cnt = $("span", bar);
      var upd = function () {
        var q = inp.value.trim().toLowerCase(), shown = 0;
        rows.forEach(function (r) { var ok = !q || r.textContent.toLowerCase().indexOf(q) >= 0; r.classList.toggle("nomatch", !ok); if (ok) shown++; });
        cnt.textContent = shown + " of " + rows.length + " rows";
      };
      inp.addEventListener("input", upd); upd();
    }
    $$("th", t).forEach(function (th, ci) {
      th.title = "Click to sort";
      th.addEventListener("click", function () {
        var dir = th.classList.contains("asc") ? -1 : 1;
        $$("th", t).forEach(function (x) { x.classList.remove("asc", "desc"); });
        th.classList.add(dir === 1 ? "asc" : "desc");
        var tb = $("tbody", t);
        rows.slice().sort(function (a, b) {
          var x = a.children[ci].textContent.trim(), y = b.children[ci].textContent.trim();
          var nx = parseFloat(x.replace(/[,%]/g, "")), ny = parseFloat(y.replace(/[,%]/g, ""));
          if (!isNaN(nx) && !isNaN(ny) && /^[~\d]/.test(x) && /^[~\d]/.test(y)) return (nx - ny) * dir;
          return x.localeCompare(y, undefined, { numeric: true, sensitivity: "base" }) * dir;
        }).forEach(function (r) { tb.appendChild(r); });
      });
    });
  });

  /* ================================================================== code copy buttons */
  document.addEventListener("click", function (e) {
    var b = e.target.closest(".copy");
    if (!b) return;
    var text = $("code", b.parentNode).textContent;
    var done = function () { b.textContent = "Copied"; setTimeout(function () { b.textContent = "Copy"; }, 1400); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, done);
    else { var ta = el("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); try { document.execCommand("copy"); } catch (x) {} ta.remove(); done(); }
  });

  /* ================================================================== topic chips + filter (guide) */
  $$(".sec[data-topics]").forEach(function (s) {
    var topics = s.dataset.topics.split("|").filter(Boolean);
    if (!topics.length) return;
    var head = $(":scope > .sechead", s);
    var c = el("span", "chips", topics.slice(0, 3).map(function (t) { return '<span class="chip">' + esc(t) + "</span>"; }).join(""));
    head.appendChild(c);
  });
  function secMatches(s, topic) {
    if (!topic) return true;
    if ((s.dataset.topics || "").split("|").indexOf(topic) >= 0) return true;
    return $$(":scope > .secbody > .sec", s).some(function (c) { return secMatches(c, topic); });
  }
  function applyTopic() {
    var topic = $("#topicSel").value, doc = $("#doc-guide"), shown = 0, total = 0;
    $$(".sec", doc).forEach(function (s) {
      var ok = secMatches(s, topic);
      s.classList.toggle("hidden", !ok);
      total++; if (ok) shown++;
      if (topic && ok && s.dataset.lvl === "2") s.classList.remove("collapsed");
    });
    $$("#toc-guide a").forEach(function (a) { var s = document.getElementById(a.dataset.target); a.classList.toggle("hide", !!(s && s.classList.contains("hidden"))); });
    $("#topicCount").textContent = topic ? shown + " of " + total + " sections match" : total + " sections";
  }
  var topicSel = $("#topicSel");
  DATA.topics.forEach(function (t) { var o = el("option"); o.value = t; o.textContent = t; topicSel.appendChild(o); });
  topicSel.addEventListener("change", applyTopic);
  applyTopic();

  /* ================================================================== architecture: module filter */
  var modSel = $("#modSel");
  DATA.modules.forEach(function (m) { var o = el("option"); o.value = m.name; o.textContent = m.name; modSel.appendChild(o); });
  modSel.addEventListener("change", function () {
    var m = modSel.value, doc = $("#doc-arch"), shown = 0, total = 0;
    $$(".sec", doc).forEach(function (s) {
      var own = $(":scope > .secbody > .own", s);
      var ok = !m || s.dataset.title.indexOf(m) >= 0 || (own && own.textContent.indexOf(m) >= 0) || $$(".own", s).some(function (o) { return o.textContent.indexOf(m) >= 0; });
      s.classList.toggle("hidden", !ok);
      total++; if (ok) shown++;
      if (m && ok && s.dataset.lvl === "2") s.classList.remove("collapsed");
    });
    $$("#toc-arch a").forEach(function (a) { var s = document.getElementById(a.dataset.target); a.classList.toggle("hide", !!(s && s.classList.contains("hidden"))); });
    $("#modCount").textContent = m ? shown + " of " + total + " sections mention " + m : total + " sections";
    if (m) selectModule(m);
  });
  $("#modCount").textContent = $$(".sec", $("#doc-arch")).length + " sections";

  /* ================================================================== side tables of contents + scrollspy */
  function buildToc(docId, tocId) {
    var toc = $("#" + tocId), links = [];
    toc.innerHTML = "<h4>Contents</h4>";
    $$(".sec", $("#" + docId)).forEach(function (s) {
      var lvl = parseInt(s.dataset.lvl, 10);
      if (lvl > 3) return;
      var a = el("a", lvl === 2 ? "l2" : "l3"); a.href = "#" + s.id; a.textContent = s.dataset.title; a.dataset.target = s.id;
      toc.appendChild(a); links.push([a, s]);
    });
    return links;
  }
  var spy = [buildToc("doc-guide", "toc-guide"), buildToc("doc-arch", "toc-arch")];
  var tick = false;
  window.addEventListener("scroll", function () {
    if (tick) return; tick = true;
    requestAnimationFrame(function () {
      tick = false;
      var list = current === "guide" ? spy[0] : (current === "arch" ? spy[1] : null);
      if (!list) return;
      var act = null;
      list.forEach(function (p) { var h = $(":scope > .sechead", p[1]); if (h && h.offsetParent !== null && h.getBoundingClientRect().top <= 120) act = p[0]; });
      list.forEach(function (p) { p[0].classList.toggle("active", p[0] === act); });
    });
  }, { passive: true });

  /* ================================================================== global search */
  var index = [];
  function textOf(s) { var o = $(":scope > .secbody > .own", s); return o ? o.textContent.replace(/\s+/g, " ") : ""; }
  function pathOf(s) {
    var parts = [], n = s;
    while (n) { parts.unshift(n.dataset.title); n = n.parentElement && n.parentElement.closest(".sec"); }
    return parts.join("  >  ");
  }
  $$(".sec").forEach(function (s) {
    var doc = s.closest("#doc-guide") ? "guide" : "arch";
    index.push({ scope: doc, kind: doc === "guide" ? "Guide" : "Architecture", id: s.id, title: s.dataset.title, path: pathOf(s), text: textOf(s) });
  });
  DATA.screens.forEach(function (sc) {
    index.push({ scope: "screens", kind: "Screen", screen: sc.id, title: sc.title, path: "Screens", text: sc.caption });
    sc.hot.forEach(function (h) { index.push({ scope: "screens", kind: "Control on " + sc.title, screen: sc.id, title: h.label || "(control)", path: sc.title, text: h.tip }); });
  });
  DATA.workflows.forEach(function (w) { index.push({ scope: "guide", kind: "Workflow", id: w.guide, title: w.label, path: "Workflows", text: w.blurb }); });
  index.forEach(function (it) { it.hay = (it.title + " " + it.text).toLowerCase(); it.tl = it.title.toLowerCase(); });

  var sInput = $("#q"), sScope = $("#qScope"), sRes = $("#results");
  function terms(q) { return q.toLowerCase().split(/\s+/).filter(function (t) { return t.length > 1; }); }
  function hilite(text, ts) {
    var out = esc(text);
    ts.forEach(function (t) { out = out.replace(new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "ig"), "<mark>$1</mark>"); });
    return out;
  }
  function snippet(text, ts) {
    var low = text.toLowerCase(), pos = -1;
    ts.forEach(function (t) { var p = low.indexOf(t); if (p >= 0 && (pos < 0 || p < pos)) pos = p; });
    if (pos < 0) return text.slice(0, 140);
    var a = Math.max(0, pos - 60), b = Math.min(text.length, pos + 120);
    return (a > 0 ? "... " : "") + text.slice(a, b) + (b < text.length ? " ..." : "");
  }
  function runSearch() {
    var q = sInput.value.trim(), ts = terms(q);
    if (!ts.length) { sRes.classList.remove("open"); return; }
    var scope = sScope.value, hits = [];
    index.forEach(function (it) {
      if (scope !== "all" && it.scope !== scope) return;
      var score = 0;
      for (var i = 0; i < ts.length; i++) {
        var t = ts[i], c = it.hay.indexOf(t);
        if (c < 0) return;
        score += (it.tl.indexOf(t) >= 0 ? 8 : 0) + Math.min(5, it.hay.split(t).length - 1);
      }
      hits.push([score, it]);
    });
    hits.sort(function (a, b) { return b[0] - a[0]; });
    sRes.innerHTML = '<div class="hd">' + hits.length + " result" + (hits.length === 1 ? "" : "s") + ' for "' + esc(q) + '"' + (hits.length > 40 ? " (showing 40)" : "") + "</div>";
    hits.slice(0, 40).forEach(function (h) {
      var it = h[1], b = el("button", "it", '<div class="k">' + esc(it.kind) + " &middot; " + esc(it.path) + '</div><div class="t">' + hilite(it.title, ts) +
        '</div><div class="s">' + hilite(snippet(it.text, ts), ts) + "</div>");
      b.type = "button";
      b.addEventListener("click", function () {
        sRes.classList.remove("open");
        if (it.screen) openViewer(it.screen, it.kind.indexOf("Control") === 0 ? it.title : null);
        else go(it.id, { terms: ts });
      });
      sRes.appendChild(b);
    });
    if (!hits.length) sRes.appendChild(el("div", "hd", "Nothing found. Try fewer or different words."));
    sRes.classList.add("open");
  }
  var stm; sInput.addEventListener("input", function () { clearTimeout(stm); stm = setTimeout(runSearch, 120); });
  sScope.addEventListener("change", runSearch);
  sInput.addEventListener("focus", function () { if (sInput.value.trim()) runSearch(); });
  document.addEventListener("click", function (e) { if (!e.target.closest(".searchbox")) sRes.classList.remove("open"); });
  document.addEventListener("keydown", function (e) {
    if ((e.key === "/" || (e.key === "k" && (e.ctrlKey || e.metaKey))) && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); sInput.focus(); sInput.select(); }
    if (e.key === "Escape") { sRes.classList.remove("open"); closeViewer(); clearMarks(); }
  });
  function clearMarks() { $$("mark.hit").forEach(function (m) { var p = m.parentNode; p.replaceChild(document.createTextNode(m.textContent), m); p.normalize(); }); }
  function markTerms(sec, ts) {
    clearMarks();
    var own = $(":scope > .secbody > .own", sec); if (!own || !ts.length) return;
    var rx = new RegExp("(" + ts.map(function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }).join("|") + ")", "ig");
    var w = document.createTreeWalker(own, NodeFilter.SHOW_TEXT, null), nodes = [], n;
    while ((n = w.nextNode())) if (rx.test(n.nodeValue)) nodes.push(n);
    rx.lastIndex = 0;
    nodes.forEach(function (tn) {
      var frag = document.createDocumentFragment(), txt = tn.nodeValue, last = 0, m;
      var r2 = new RegExp(rx.source, "ig");
      while ((m = r2.exec(txt))) { frag.appendChild(document.createTextNode(txt.slice(last, m.index))); var mk = el("mark", "hit"); mk.textContent = m[0]; frag.appendChild(mk); last = m.index + m[0].length; }
      frag.appendChild(document.createTextNode(txt.slice(last))); tn.parentNode.replaceChild(frag, tn);
    });
  }

  /* ================================================================== home: "I want to..." */
  var wantSel = $("#wantSel"), wantAns = $("#wantAns");
  DATA.workflows.forEach(function (w, i) { var o = el("option"); o.value = i; o.textContent = w.want; wantSel.appendChild(o); });
  wantSel.addEventListener("change", function () {
    var w = DATA.workflows[wantSel.value];
    if (!w) { wantAns.classList.remove("on"); return; }
    wantAns.innerHTML = "<h3>" + esc(w.label) + "</h3><p>" + esc(w.blurb) + "</p>";
    var row = el("div"); row.style.cssText = "display:flex;gap:10px;flex-wrap:wrap";
    var b1 = el("button", "btn accent", "Read the instructions"); b1.type = "button"; b1.addEventListener("click", function () { go(w.guide); });
    row.appendChild(b1);
    if (w.screen) { var b2 = el("button", "btn", "See the screen"); b2.type = "button"; b2.addEventListener("click", function () { showView("screens"); openViewer(w.screen); }); row.appendChild(b2); }
    if (w.lab) { var b3 = el("button", "btn", "Try it in the Planner lab"); b3.type = "button"; b3.addEventListener("click", function () { showView("lab"); loadPreset(w.lab); }); row.appendChild(b3); }
    wantAns.appendChild(row); wantAns.classList.add("on");
  });

  /* ================================================================== screens gallery and viewer */
  var byId = {}; DATA.screens.forEach(function (s) { byId[s.id] = s; });
  var groupSel = $("#groupSel"), gallery = $("#gallery"), shownIds = [];
  ["All"].concat(DATA.screenGroups).forEach(function (g) { var o = el("option"); o.value = g === "All" ? "" : g; o.textContent = g; groupSel.appendChild(o); });
  function drawGallery() {
    var g = groupSel.value, q = ($("#shotQ").value || "").toLowerCase();
    gallery.innerHTML = ""; shownIds = [];
    DATA.screens.forEach(function (s) {
      if (g && s.group !== g) return;
      if (q && (s.title + " " + s.caption + " " + s.hot.map(function (h) { return h.label + " " + h.tip; }).join(" ")).toLowerCase().indexOf(q) < 0) return;
      shownIds.push(s.id);
      var b = el("button", "shot", '<img loading="lazy" alt="' + esc(s.title) + '" src="' + s.src + '"><div><b>' + esc(s.title) + "</b><span>" + esc(s.group) + " &middot; " + s.hot.length + " explained controls</span></div>");
      b.type = "button"; b.addEventListener("click", function () { openViewer(s.id); });
      gallery.appendChild(b);
    });
    $("#shotCount").textContent = shownIds.length + " of " + DATA.screens.length + " screens";
  }
  groupSel.addEventListener("change", drawGallery); $("#shotQ").addEventListener("input", drawGallery); drawGallery();

  var viewer = $("#viewer"), vwrap = $("#vwrap"), vimg = $("#vimg"), pop = $("#pop"), cur = null;
  function showPop(h, x, y) {
    pop.innerHTML = "<b>" + esc(h.label || "Control") + "</b>" + esc(h.tip); pop.style.display = "block";
    var w = pop.offsetWidth, hh = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(x + 14, innerWidth - w - 8)) + "px";
    pop.style.top = Math.max(8, Math.min(y + 16, innerHeight - hh - 8)) + "px";
  }
  function openViewer(id, focusLabel) {
    var s = byId[id]; if (!s) return; cur = s;
    viewer.classList.add("on"); document.body.style.overflow = "hidden";
    $("#vtitle").textContent = s.title; $("#vcap").textContent = s.caption;
    vimg.src = s.src; vimg.alt = s.title;
    $$(".hs", vwrap).forEach(function (n) { n.remove(); });
    var list = $("#vlist"); list.innerHTML = ""; $("#vq").value = "";
    s.hot.forEach(function (h, i) {
      var d = el("div", "hs"); d.style.left = (100 * h.x / s.w) + "%"; d.style.top = (100 * h.y / s.h) + "%";
      d.style.width = (100 * h.w / s.w) + "%"; d.style.height = (100 * h.h / s.h) + "%"; d.dataset.i = i;
      d.addEventListener("mousemove", function (e) { showPop(h, e.clientX, e.clientY); hl(i, true, false); });
      d.addEventListener("mouseleave", function () { pop.style.display = "none"; hl(i, false); });
      vwrap.appendChild(d);
      var c = el("div", "ctl", "<b>" + esc(h.label || "(control)") + "</b><span>" + esc(h.tip) + "</span>"); c.dataset.i = i;
      c.addEventListener("mouseenter", function () { hl(i, true, false); }); c.addEventListener("mouseleave", function () { hl(i, false); });
      c.addEventListener("click", function () { hl(i, true, true); });
      list.appendChild(c);
    });
    var gl = $("#vguide"); gl.dataset.go = s.guide || ""; gl.style.display = s.guide ? "" : "none";
    var idx = shownIds.indexOf(id); $("#vpos").textContent = idx >= 0 ? (idx + 1) + " / " + shownIds.length : "";
    if (focusLabel) { var k = s.hot.findIndex(function (h) { return h.label === focusLabel; }); if (k >= 0) setTimeout(function () { hl(k, true, true); }, 120); }
  }
  function hl(i, on, scroll) {
    $$(".hs.hl, .ctl.hl", viewer).forEach(function (n) { n.classList.remove("hl"); });
    if (!on) return;
    var h = $('.hs[data-i="' + i + '"]', vwrap), c = $('.ctl[data-i="' + i + '"]', viewer);
    h && h.classList.add("hl"); c && c.classList.add("hl");
    if (scroll) { h && h.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" }); c && c.scrollIntoView({ block: "nearest" }); }
  }
  function closeViewer() { viewer.classList.remove("on"); document.body.style.overflow = ""; pop.style.display = "none"; }
  function step(d) { if (!cur) return; var i = shownIds.indexOf(cur.id); if (i < 0) i = 0; var n = shownIds[(i + d + shownIds.length) % shownIds.length]; if (n) openViewer(n); }
  $("#vclose").addEventListener("click", closeViewer);
  $("#vprev").addEventListener("click", function () { step(-1); }); $("#vnext").addEventListener("click", function () { step(1); });
  $("#vshow").addEventListener("change", function (e) { vwrap.classList.toggle("show", e.target.checked); });
  $("#vactual").addEventListener("change", function (e) { vwrap.classList.toggle("actual", e.target.checked); });
  $("#vguide").addEventListener("click", function () { var g = $("#vguide").dataset.go; if (g) { closeViewer(); go(g); } });
  $("#vq").addEventListener("input", function (e) {
    var q = e.target.value.toLowerCase();
    $$(".ctl", viewer).forEach(function (c) { c.style.display = !q || c.textContent.toLowerCase().indexOf(q) >= 0 ? "" : "none"; });
  });
  document.addEventListener("keydown", function (e) { if (!viewer.classList.contains("on")) return; if (e.key === "ArrowRight") step(1); if (e.key === "ArrowLeft") step(-1); });
  vwrap.classList.add("show");
  /* screens referenced from other places */
  $$("[data-screen]").forEach(function (b) { b.addEventListener("click", function () { showView("screens"); openViewer(b.dataset.screen); }); });

  /* ================================================================== architecture: module graph */
  var mods = {}; DATA.modules.forEach(function (m) { mods[m.name] = m; });
  (function drawGraph() {
    var depth = {};
    function d(n) { if (depth[n] != null) return depth[n]; var best = 0; Object.keys(mods).forEach(function (k) { if (mods[k].deps.indexOf(n) >= 0) best = Math.max(best, d(k) + 1); }); return (depth[n] = best); }
    Object.keys(mods).forEach(d);
    var cols = {}; Object.keys(mods).forEach(function (n) { (cols[depth[n]] = cols[depth[n]] || []).push(n); });
    var nc = Object.keys(cols).length, W = 980, H = 70 + Math.max.apply(null, Object.keys(cols).map(function (k) { return cols[k].length; })) * 64;
    var pos = {}; Object.keys(cols).forEach(function (c) { cols[c].sort(); cols[c].forEach(function (n, i) { pos[n] = { x: 70 + c * ((W - 200) / Math.max(1, nc - 1)), y: 50 + i * 64 + (H - 100 - cols[c].length * 64) / 2 }; }); });
    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Module import graph"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>';
    var edges = "";
    Object.keys(mods).forEach(function (a) { mods[a].deps.forEach(function (b) { if (!pos[a] || !pos[b]) return; var x1 = pos[a].x + 66, y1 = pos[a].y, x2 = pos[b].x - 66, y2 = pos[b].y, mx = (x1 + x2) / 2;
      edges += '<path class="gedge" data-a="' + a + '" data-b="' + b + '" d="M' + x1 + " " + y1 + " C" + mx + " " + y1 + " " + mx + " " + y2 + " " + x2 + " " + y2 + '"/>'; }); });
    var nodes = "";
    Object.keys(mods).forEach(function (n) { var p = pos[n]; nodes += '<g class="gnode" tabindex="0" role="button" data-n="' + n + '" transform="translate(' + (p.x - 66) + "," + (p.y - 17) + ')"><rect width="132" height="34"/><text x="66" y="17">' + n + "</text></g>"; });
    var box = $("#graph"); box.innerHTML = svg + edges + nodes + "</svg>";
    $$(".gnode", box).forEach(function (g) {
      g.addEventListener("click", function () { selectModule(g.dataset.n); });
      g.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectModule(g.dataset.n); } });
    });
  })();
  function selectModule(n) {
    var m = mods[n]; if (!m) return;
    $$(".gnode").forEach(function (g) {
      var k = g.dataset.n, isDep = m.deps.indexOf(k) >= 0, isUsed = mods[k].deps.indexOf(n) >= 0;
      g.classList.toggle("sel", k === n); g.classList.toggle("dep", isDep); g.classList.toggle("used", isUsed); g.classList.toggle("dim", !(k === n || isDep || isUsed));
    });
    $$(".gedge").forEach(function (e) { var on = e.dataset.a === n || e.dataset.b === n; e.classList.toggle("on", on); e.classList.toggle("dim", !on); });
    var used = Object.keys(mods).filter(function (k) { return mods[k].deps.indexOf(n) >= 0; });
    $("#modcard").innerHTML = "<h4>" + n + ".py</h4><p style='margin:4px 0'>" + esc(m.role) + "</p><p style='margin:4px 0;color:var(--dust)'>About " + esc(m.lines) + " lines. Imports: " +
      (m.deps.length ? m.deps.join(", ") : "nothing local") + ". Used by: " + (used.length ? used.join(", ") : "no other module (entry point)") + ".</p>";
  }
  $("#graphReset").addEventListener("click", function () {
    $$(".gnode").forEach(function (g) { g.classList.remove("sel", "dep", "used", "dim"); }); $$(".gedge").forEach(function (e) { e.classList.remove("on", "dim"); });
    $("#modcard").innerHTML = "<p style='margin:0;color:var(--dust)'>Select a module to see what it imports and what imports it.</p>";
    modSel.value = ""; modSel.dispatchEvent(new Event("change"));
  });

  /* ================================================================== Planner lab */
  var M = PlannerModel, state = M.newState("start"), SIMUI = {};
  var presetSel = $("#presetSel");
  M.PRESETS.forEach(function (p) { var o = el("option"); o.value = p.id; o.textContent = p.title; presetSel.appendChild(o); });
  function loadPreset(id) {
    state = M.newState(id); presetSel.value = id;
    var p = M.PRESETS.filter(function (x) { return x.id === id; })[0];
    $("#presetText").innerHTML = "<p style='margin:0 0 6px'>" + esc(p.text) + "</p><ol class='steps'>" + p.steps.map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("") + "</ol>";
    buildControls(); draw();
  }
  presetSel.addEventListener("change", function () { loadPreset(presetSel.value); });
  $("#simReset").addEventListener("click", function () { loadPreset(presetSel.value); });

  function buildControls() {
    var o = state.opts, h = "";
    $("#simWar").innerHTML = M.WARRIORS.map(function (w) {
      return '<label><input type="checkbox" data-w="' + w.id + '"' + (state.inPlan[w.id] ? " checked" : "") + '><span><b>' + w.id + "</b> <small>" + w.tier + "</small></span><small>" + w.w + "-" + w.l + "-" + w.k + " (" + M.fights(w) + " fights)</small></label>";
    }).join("");
    $$("#simWar input").forEach(function (c) { c.addEventListener("change", function () { state.inPlan[c.dataset.w] = c.checked; if (!c.checked) delete state.locks[c.dataset.w]; draw(); }); });
    var mg = {}; M.OPPS.forEach(function (op) { if (state.visible[op.name]) mg[op.mgr] = true; });
    $("#simMgr").innerHTML = Object.keys(mg).sort().map(function (m) { return '<label><input type="checkbox" data-m="' + m + '"' + (state.excluded[m] ? " checked" : "") + "> " + m + "</label>"; }).join("") || "<small>No opponents</small>";
    $$("#simMgr input").forEach(function (c) { c.addEventListener("change", function () { if (c.checked) state.excluded[c.dataset.m] = true; else delete state.excluded[c.dataset.m]; draw(); }); });
    $("#optMin").value = o.minPct; $("#optMinN").value = o.minPct; $("#optAcc").checked = o.weighted; $("#optDeath").checked = o.penalize;
    $("#optSkip").checked = o.skipNew; $("#optXp").value = o.xpMode; $("#optGapLo").value = o.gapLow; $("#optGapHi").value = o.gapHigh;
    buildMatrix();
  }
  function bindOpts() {
    var sync = function (src) {
      var o = state.opts;
      if (src === "range") $("#optMinN").value = $("#optMin").value;
      if (src === "num") $("#optMin").value = $("#optMinN").value;
      o.minPct = Math.max(0, Math.min(100, parseInt($("#optMin").value, 10) || 0));
      o.weighted = $("#optAcc").checked; o.penalize = $("#optDeath").checked; o.skipNew = $("#optSkip").checked;
      o.xpMode = $("#optXp").value; o.gapLow = Math.max(0, parseInt($("#optGapLo").value, 10) || 0); o.gapHigh = Math.max(0, parseInt($("#optGapHi").value, 10) || 0);
      draw();
    };
    ["optMin"].forEach(function (i) { $("#" + i).addEventListener("input", function () { sync("range"); }); });
    $("#optMinN").addEventListener("input", function () { sync("num"); });
    ["optAcc", "optDeath", "optSkip", "optXp", "optGapLo", "optGapHi"].forEach(function (i) { $("#" + i).addEventListener("input", function () { sync(); }); });
  }
  function buildMatrix() {
    var t = "<table><thead><tr><th>Opponent</th><th>Show</th><th>Fights</th><th>Accept %</th>" + M.WARRIORS.map(function (w) { return "<th>" + w.id + "<br><small>win %</small></th>"; }).join("") + "</tr></thead><tbody>";
    M.OPPS.forEach(function (op) {
      t += '<tr><td style="text-align:left"><b>' + op.name + "</b><br><small>" + op.mgr + ", " + op.race + ", " + op.w + "-" + op.l + "-" + op.k + "</small></td>" +
        '<td><input type="checkbox" data-v="' + op.name + '"' + (state.visible[op.name] ? " checked" : "") + "></td><td>" + M.fights(op) + "</td>" +
        '<td><input type="number" min="1" max="100" data-a="' + op.name + '" value="' + state.acc[op.name] + '"' + (state.acc[op.name] !== state.base.acc[op.name] ? ' class="ov"' : "") + "></td>";
      M.WARRIORS.forEach(function (w) { var k = w.id + "|" + op.name, c = state.cells[k], ch = c[0] !== state.base.cells[k][0];
        t += '<td><input type="number" min="0" max="100" data-c="' + k + '" value="' + c[0] + '"' + (ch ? ' class="ov"' : "") + "></td>"; });
      t += "</tr>";
    });
    $("#simMatrix").innerHTML = t + "</tbody></table>";
    $$("#simMatrix input[data-v]").forEach(function (i) { i.addEventListener("change", function () { state.visible[i.dataset.v] = i.checked; draw(); buildMgrOnly(); }); });
    $$("#simMatrix input[data-a]").forEach(function (i) { i.addEventListener("change", function () { state.acc[i.dataset.a] = Math.max(1, Math.min(100, parseInt(i.value, 10) || 1)); i.classList.toggle("ov", state.acc[i.dataset.a] !== state.base.acc[i.dataset.a]); draw(); }); });
    $$("#simMatrix input[data-c]").forEach(function (i) { i.addEventListener("change", function () { var v = Math.max(0, Math.min(100, parseInt(i.value, 10) || 0)); state.cells[i.dataset.c][0] = v; i.classList.toggle("ov", v !== state.base.cells[i.dataset.c][0]); draw(); }); });
  }
  function buildMgrOnly() {
    var mg = {}; M.OPPS.forEach(function (op) { if (state.visible[op.name]) mg[op.mgr] = true; });
    Object.keys(state.excluded).forEach(function (m) { if (!mg[m]) delete state.excluded[m]; });
    $("#simMgr").innerHTML = Object.keys(mg).sort().map(function (m) { return '<label><input type="checkbox" data-m="' + m + '"' + (state.excluded[m] ? " checked" : "") + "> " + m + "</label>"; }).join("");
    $$("#simMgr input").forEach(function (c) { c.addEventListener("change", function () { if (c.checked) state.excluded[c.dataset.m] = true; else delete state.excluded[c.dataset.m]; draw(); }); });
  }
  function draw() {
    var r = M.compute(state);
    var head = r.total ? r.planned + " of " + r.total + " warriors challenge: about " + r.expected.toFixed(1) + " wins expected (" + Math.round(r.avg) + "% each)." + (r.sit ? " " + r.sit + " sit out." : "") : "Tick at least one warrior.";
    $("#simHead").textContent = head;
    var extra = [];
    if (r.conflicts) extra.push(r.conflicts + " double-booked target(s) avoided.");
    var nl = Object.keys(state.locks).length; if (nl) extra.push(nl + " locked by you.");
    var ex = Object.keys(state.excluded); if (ex.length) extra.push("Leaving out: " + ex.join(", ") + ".");
    $("#simNote").textContent = extra.join("  ");
    var tb = "";
    r.rows.forEach(function (x) {
      var cls = x.out ? "out" : (x.pct >= 70 ? "good" : (x.pct < 40 ? "bad" : "")), sel = state.sel === x.w.id ? " sel" : "";
      tb += '<tr class="' + cls + sel + '" data-w="' + x.w.id + '"><td><b>' + x.w.id + "</b><br><small>" + x.w.tier + ", " + M.fights(x.w) + " fights</small></td>";
      if (x.out) tb += '<td colspan="6">' + esc(x.notes) + "</td></tr>";
      else { var op = x.c.op; tb += "<td>" + op.name + "</td><td>" + op.race + "</td><td>" + op.w + "-" + op.l + "-" + op.k + "</td><td>" + op.mgr + '</td><td class="num">' + Math.round(x.pct) + '%</td><td class="num">' + x.c.accept + "%</td></tr>"; }
      if (!x.out && x.notes) tb += '<tr class="' + cls + '" data-w="' + x.w.id + '"><td></td><td colspan="6"><small>' + esc(x.notes) + "</small></td></tr>";
    });
    $("#simPlan tbody").innerHTML = tb || '<tr><td colspan="7">Nothing to plan.</td></tr>';
    $$("#simPlan tbody tr").forEach(function (tr) { tr.addEventListener("click", function () { state.sel = tr.dataset.w; draw(); }); });
    var at = "", sel = state.sel;
    if (sel && r.alts.length) {
      r.alts.forEach(function (a) {
        at += '<tr class="' + (a.kind ? "st-" + a.kind : "") + '" data-t="' + a.c.tid + '"><td>' + a.c.op.name + "</td><td>" + a.c.op.race + "</td><td>" + a.c.op.w + "-" + a.c.op.l + "-" + a.c.op.k + "</td><td>" + a.c.op.mgr +
          '</td><td class="num">' + Math.round(a.pct) + '%</td><td class="num">' + a.c.accept + '%</td><td class="num">' + a.c.deaths + "</td><td>" + esc(a.status) + "</td></tr>";
      });
      $("#altTitle").textContent = "Choices for " + sel + " (double-click one to use it)";
    } else { $("#altTitle").textContent = "Select a warrior in the plan to see its other choices."; }
    $("#simAlts tbody").innerHTML = at;
    $$("#simAlts tbody tr").forEach(function (tr) {
      tr.addEventListener("click", function () { SIMUI.alt = tr.dataset.t; $$("#simAlts tbody tr").forEach(function (x) { x.style.outline = x === tr ? "2px solid var(--brass)" : ""; }); });
      tr.addEventListener("dblclick", function () { SIMUI.alt = tr.dataset.t; lockAlt(); });
    });
    SIMUI.last = r;
  }
  function lockAlt() {
    if (!state.sel || !SIMUI.alt) { return; }
    for (var w in state.locks) if (state.locks[w] === SIMUI.alt && w !== state.sel) { $("#simNote").textContent = w + " is already locked to that target. Unlock that warrior first."; return; }
    state.locks[state.sel] = SIMUI.alt; SIMUI.alt = null; draw();
  }
  $("#btnUse").addEventListener("click", lockAlt);
  $("#btnSit").addEventListener("click", function () { if (state.sel) { state.locks[state.sel] = null; draw(); } });
  $("#btnUnlock").addEventListener("click", function () { if (state.sel) { delete state.locks[state.sel]; draw(); } });
  $("#btnClear").addEventListener("click", function () { state.locks = {}; draw(); });
  $("#btnCopy").addEventListener("click", function () {
    var r = SIMUI.last; if (!r) return;
    var lines = ["Challenge plan (example data), turn 71", ""];
    r.rows.forEach(function (x) {
      lines.push(x.out ? x.w.id + "  ->  sits out (" + x.notes + ")" : x.w.id + "  ->  " + x.c.op.name + " [" + x.c.op.race + ", " + x.c.op.w + "-" + x.c.op.l + "-" + x.c.op.k + "] (" + x.c.op.mgr + "): " + Math.round(x.pct) + "% to win, accepts about " + x.c.accept + "%" + (x.notes ? "  [" + x.notes + "]" : ""));
    });
    var txt = lines.join("\n"), b = $("#btnCopy"), done = function () { b.textContent = "Copied"; setTimeout(function () { b.textContent = "Copy turn sheet"; }, 1500); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(done, done); else done();
    $("#simSheet").textContent = txt; $("#simSheet").style.display = "block";
  });
  bindOpts(); loadPreset("start");

  /* ================================================================== start-up: honour the URL hash */
  var h = location.hash.replace("#", "");
  if (h) { if (VIEWS.indexOf(h) >= 0) showView(h); else if (document.getElementById(h)) go(h); }
  $("#year").textContent = new Date().getFullYear();
})();
