"""Tiny self-contained HTML report builder (no external libraries; works offline)."""
import html as _h

CSS = """
:root{--bg:#14110f;--panel:#201b18;--line:#4a3b30;--text:#e8e0d4;--dim:#a89c8c;--gold:#d9a441;--red:#c0392b;--green:#4caf50;--amber:#e0a030}
@media (prefers-color-scheme: light){:root{--bg:#f6f1ea;--panel:#fff;--line:#d8cbb8;--text:#2a2118;--dim:#6b5d4d;--gold:#9a6a10;--red:#b02a1d;--green:#2e7d32;--amber:#a86a00}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 Segoe UI,Arial,sans-serif}
header{padding:14px 20px;border-bottom:1px solid var(--line)}h1{margin:0;font-size:20px;color:var(--gold)}
.meta{color:var(--dim);font-size:12px;margin-top:2px}
nav{display:flex;flex-wrap:wrap;gap:4px;padding:8px 20px 0;border-bottom:1px solid var(--line)}
nav button{background:none;border:1px solid transparent;border-bottom:none;color:var(--dim);padding:8px 14px;cursor:pointer;font:inherit;border-radius:6px 6px 0 0}
nav button.on{background:var(--panel);border-color:var(--line);color:var(--gold)}
main{padding:16px 20px;max-width:1500px}section.tab{display:none}section.tab.on{display:block}
h2{font-size:17px;color:var(--gold);margin:22px 0 8px}h3{font-size:14px;margin:16px 0 6px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:10px 0}
.warn{border-left:4px solid var(--amber)}.bad{color:var(--red)}.good{color:var(--green)}.dim{color:var(--dim)}
table{border-collapse:collapse;width:100%;margin:6px 0}th,td{padding:5px 9px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--dim);font-weight:600;font-size:12px;cursor:pointer;white-space:nowrap;position:sticky;top:0;background:var(--panel)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.bar{display:inline-block;height:9px;border-radius:5px;background:var(--gold);vertical-align:middle}
.track{display:inline-block;width:90px;height:9px;border-radius:5px;background:var(--line);vertical-align:middle;overflow:hidden}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.pill.good{border-color:var(--green)}.pill.bad{border-color:var(--red)}.pill.amber{border-color:var(--amber);color:var(--amber)}
details{margin:6px 0}summary{cursor:pointer;color:var(--gold)}
pre{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);padding:8px;border-radius:6px;font-size:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(520px,1fr));gap:16px}
.grid > div,.grid2 > div{min-width:0;overflow-x:auto}
td.nw,th.nw{white-space:nowrap}
.sub{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.sub button{background:var(--panel);border:1px solid var(--line);color:var(--dim);padding:5px 12px;border-radius:14px;cursor:pointer;font:inherit}
.sub button.on{border-color:var(--gold);color:var(--gold)}
.subpane{display:none}.subpane.on{display:block}
.wcard{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:12px 0}
.wcard.ready{border-color:var(--green)}.wcard.close{border-color:var(--amber)}
.wcard h3{margin:0 0 2px;font-size:16px;color:var(--text)}
.headline{margin:6px 0 10px;font-size:14px}
.meters{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px}
.meter{border:1px solid var(--line);border-radius:8px;padding:8px 10px}
.meter .lbl{font-size:12px;color:var(--dim)}.meter .val{font-size:15px;font-weight:600;margin:1px 0 4px}
.meter .trk{height:10px;border-radius:5px;background:var(--line);overflow:hidden}
.meter .fill{height:100%;background:var(--gold)}.meter.ok .fill{background:var(--green)}.meter .note{font-size:12px;margin-top:4px}
.next{margin-top:10px;padding:8px 10px;border-left:4px solid var(--gold);background:var(--bg);border-radius:4px}
.formchip{display:inline-block;width:18px;height:18px;line-height:18px;text-align:center;border-radius:3px;font-size:11px;font-weight:700;margin-right:2px;color:#fff}
.formchip.W{background:var(--green)}.formchip.L{background:var(--red)}.formchip.U{background:var(--dim)}
.fbar{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.split{display:grid;grid-template-columns:300px 1fr;gap:14px;align-items:start}
.split .list{max-height:75vh;overflow:auto;border:1px solid var(--line);border-radius:8px;background:var(--panel)}
.split .list select{width:100%;padding:6px 8px;border:0;border-bottom:1px solid var(--line);background:var(--bg);color:var(--text);font:inherit}
.split .list input{width:100%;padding:7px 9px;border:0;border-bottom:1px solid var(--line);background:var(--bg);color:var(--text);font:inherit}
.split .list .it{padding:6px 10px;border-bottom:1px solid var(--line);cursor:pointer}
.split .list .it:hover{background:var(--bg)}.split .list .it.on{background:var(--bg);border-left:4px solid var(--gold)}
.split .list .it small{color:var(--dim);display:block}
a.btn{display:inline-block;background:var(--panel);color:var(--gold);border:1px solid var(--gold);border-radius:6px;padding:5px 12px;text-decoration:none;margin:2px 0}
.toolbar select{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px}
@media (max-width:900px){.split{grid-template-columns:1fr}}
"""

JS = """
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('nav button,section.tab').forEach(x=>x.classList.remove('on'));
 b.classList.add('on');document.getElementById(b.dataset.t).classList.add('on');location.hash=b.dataset.t});
const h=location.hash.slice(1);const first=document.querySelector('nav button[data-t="'+h+'"]')||document.querySelector('nav button');first.click();
document.querySelectorAll('.subtabs > .sub').forEach(g=>g.querySelectorAll('button').forEach(b=>b.onclick=()=>{
 g.querySelectorAll('button').forEach(x=>x.classList.remove('on'));b.classList.add('on');
 const root=g.parentElement;root.querySelectorAll(':scope > .subpane').forEach(x=>x.classList.toggle('on',x.id===b.dataset.p))}));
document.querySelectorAll('.subtabs > .sub').forEach(g=>g.querySelector('button').click());
document.querySelectorAll('.split').forEach(sp=>{
 const items=[...sp.querySelectorAll('.it')],panes=[...sp.querySelectorAll('.dossier')],q=sp.querySelector('input');
 const show=id=>{items.forEach(i=>i.classList.toggle('on',i.dataset.d===id));panes.forEach(p=>p.style.display=p.id===id?'block':'none')};
 items.forEach(i=>i.onclick=()=>show(i.dataset.d));
 const sel=sp.querySelector('.sortsel'),lst=sp.querySelector('.list');
 const sortIt=()=>{const m=sel.value,cmp={n:(a,b)=>b.dataset.n-a.dataset.n||a.dataset.name.localeCompare(b.dataset.name),name:(a,b)=>a.dataset.name.localeCompare(b.dataset.name),turn:(a,b)=>b.dataset.turn-a.dataset.turn||a.dataset.name.localeCompare(b.dataset.name),wrlow:(a,b)=>a.dataset.wr-b.dataset.wr||b.dataset.n-a.dataset.n,wrhigh:(a,b)=>b.dataset.wr-a.dataset.wr||b.dataset.n-a.dataset.n}[m];[...items].sort(cmp).forEach(i=>lst.appendChild(i))};
 if(sel){sel.onchange=sortIt;sortIt()}
 q.oninput=()=>{const t=q.value.toLowerCase();items.forEach(i=>i.style.display=i.textContent.toLowerCase().includes(t)?'':'none')};
 if(items.length)show(items[0].dataset.d)});
if(location.protocol==='file:'){document.querySelectorAll('.serverhint').forEach(e=>e.style.display='block');document.querySelectorAll('a.btn[href^="/"]').forEach(a=>a.onclick=e=>{e.preventDefault();alert('Open this page from the Bloodspire Manager Tools window (Analyze, then Open last report) to use the report buttons.')})}
if(location.protocol!=='file:'){
 const hd=document.querySelector('header');const b=document.createElement('button');b.textContent='\u21BB Refresh data';b.id='refresh-btn';
 b.title='Re-read your save folder and rebuild this report without restarting the app';
 b.style.cssText='float:right;background:var(--gold);color:#1a1410;border:0;border-radius:6px;padding:7px 14px;font:inherit;font-weight:600;cursor:pointer';
 const msg=document.createElement('div');msg.id='refresh-msg';msg.className='meta';msg.style.cssText='float:right;margin-right:12px;padding-top:8px';
 hd.prepend(msg);hd.prepend(b);
 b.onclick=()=>{b.disabled=true;b.textContent='Refreshing...';msg.textContent='Re-reading your save folder. This can take one to two minutes.';
  fetch('/api/refresh',{method:'POST'}).then(r=>r.json()).then(d=>{if(d.error){b.disabled=false;b.textContent='\u21BB Refresh data';msg.textContent='Refresh failed: '+d.error;return}
   try{sessionStorage.setItem('tab',location.hash)}catch(e){}location.reload()}).catch(e=>{b.disabled=false;b.textContent='\u21BB Refresh data';msg.textContent='Refresh failed: '+e})}}
document.querySelectorAll('table.sortable').forEach(t=>t.querySelectorAll('th').forEach((th,i)=>th.onclick=()=>{
 const rows=[...t.tBodies[0].rows],dir=th.dataset.d=th.dataset.d=='1'?'-1':'1';
 const v=r=>{const c=r.cells[i],x=c.dataset.v!==undefined?c.dataset.v:c.textContent.trim();const n=parseFloat(x);return isNaN(n)?x.toLowerCase():n};
 rows.sort((a,b)=>{const x=v(a),y=v(b);return (x>y?1:x<y?-1:0)*dir});rows.forEach(r=>t.tBodies[0].appendChild(r))}));
"""


def esc(x):
    return _h.escape("" if x is None else str(x))


def pill(text, kind=""):
    return f'<span class="pill {kind}">{esc(text)}</span>'


def bar(value, maximum, width=90, cls=""):
    pct = 0 if not maximum else max(0, min(100, 100.0 * value / maximum))
    return f'<span class="track" style="width:{width}px"><span class="bar {cls}" style="width:{pct:.0f}%"></span></span>'


TIPS = {
    "Your fallen warrior": "The warrior of yours who was killed.",
    "Killer": "The warrior who killed yours. A blood challenge lets one of your living warriors fight them.",
    "Turns left": "How many more turns the killer must fight before the challenge expires. It only counts down on turns the killer actually fights.",
    "Killer's fights since": "Turns the killer has fought since the challenge opened (it expires at 3).",
    "Status": "active = still available to use. Other values mean it was avenged or used up.",
    "Assigned": "The one of your warriors you picked to carry out the challenge, if any.",
    "Killer's record": "The killer's wins-losses-kills on the latest ladder.",
    "Killer's fights then": "How many fights the killer had when they killed your warrior.",
    "Fights": "Decided fights (wins + losses) in this group.",
    "W-L": "Wins - losses in this group.",
    "Win %": "Share of decided fights won. The bar is the same number drawn as a length.",
    "95% range": "Where the true win rate probably lies. A wide range means few fights, so luck could explain the number.",
    "Avg min": "Average fight length in minutes (a fight ends at a kill, a concede or the time limit).",
    "Kills": "Fights where your warrior killed the opponent.",
    "My deaths": "Fights where your warrior was killed.",
    "W-L-K": "Career wins - losses - kills.",
    "REC": "Recognition: the points that decide a warrior's tier on the ladder (Recruits, Rookies, Initiates ... Elites, Champion).",
    "Tier": "Ladder tier, set by REC.",
    "Team #": "The team's id number in the league.",
    "Trains": "Total training gains: every skill level plus every attribute point trained. 45 is needed for Elite promotion.",
    "Chance": "Chance that one training attempt succeeds this turn (5-90%).",
    "Level/Value": "Current skill level, or the current attribute value.",
    "Attempts to 9": "Average number of training attempts to take this skill from its level to 9, at today's odds.",
    "Use": "Whether your strategy and weapon actually use this skill, so training it helps in fights.",
    "Type": "Kind of fight: standard league fight, challenge, blood challenge, etc.",
    "Region": "Body area, grouped from the hit descriptions in the fight text (approximate).",
    "Hits taken": "Hits your warriors suffered in that area.", "Hits landed": "Hits your warriors landed in that area.",
    "Row": "Strategy table row. D = the default row (always active, the fight starts here); 1-5 switch on when their trigger is met.",
    "Trigger": "The condition that makes the game switch to this row.",
    "Style": "Fighting style used by this row.",
    "Level": "Activity level 0-9: higher means more attacking, lower means more guarding.",
    "Fights it fired in": "In how many of the recent fights this row was the active row at some point. D always counts: every fight starts on it.",
    "Opponent training factor": "Assumed opponent training: their skill trains = factor x their number of fights.",
    "Simulated win %": "Win rate the simulator produces replaying your real fights.",
    "Real win %": "What actually happened in those fights.",
    "Bias": "Simulated minus real. Close to zero means the simulator is realistic.",
    "In bracket": "Yes = the target has 90-130% of your fights, the range the matchmaker usually pairs.",
    "Killed by": "The warrior who killed yours.", "Killer now": "Where the killer sits on the ladder today.",
    "Their record then": "The opponent's wins-losses-kills going into that fight.",
    "Their weapon": "Weapon the opponent used in that fight.", "Their armor": "Armor and helm the opponent wore.",
    "Result": "Outcome of that fight from your warrior's side.",
}


def legend(headers, extra=None):
    t = dict(TIPS)
    t.update(extra or {})
    items = [(h, t[h]) for h in headers if h in t and h]
    if not items:
        return ""
    return ('<div class="dim" style="font-size:12px;margin:2px 0 10px"><b>Columns:</b> ' +
            " &nbsp;&middot;&nbsp; ".join(f"<b>{esc(h)}</b> = {esc(d)}" for h, d in items) + "</div>")


def table(headers, rows, numeric=(), sortable=True, raw_cols=(), tips=None, explain=True, row_attrs=None):
    """headers: list of str. rows: list of lists. A cell may be (display, sortvalue). numeric: col indexes
    right-aligned. raw_cols: col indexes whose display is already HTML (not escaped)."""
    out = [f'<table class="{"sortable" if sortable else ""}"><thead><tr>']
    for i, hd in enumerate(headers):
        tp = (tips or {}).get(hd) or TIPS.get(hd)
        out.append(f'<th class="{"n" if i in numeric else ""}"' + (f' title="{esc(tp)}"' if tp else "") + f'>{esc(hd)}</th>')
    out.append("</tr></thead><tbody>")
    for ri, r in enumerate(rows):
        out.append("<tr" + (f' {row_attrs[ri]}' if row_attrs and row_attrs[ri] else "") + ">")
        for i, c in enumerate(r):
            sv = None
            if isinstance(c, tuple):
                c, sv = c
            disp = c if i in raw_cols else esc(c)
            dv = f' data-v="{esc(sv)}"' if sv is not None else ""
            out.append(f'<td class="{"n" if i in numeric else ""}"{dv}>{disp}</td>')
        out.append("</tr>")
    out.append("</tbody></table>")
    if explain:
        out.append(legend(headers, tips))
    return "".join(out)


_ARENA_BARS = [0]


def arena_bar():
    """Filter buttons (All / Regular / Elite Spire / Soul Spire) for the tab they sit in. Hides every element of that tab
    that carries data-arena="normal|elite|veteran". The choice is shared by all tabs that have a bar."""
    _ARENA_BARS[0] += 1
    bid = f"arenabar{_ARENA_BARS[0]}"
    return (f'<div class="fbar sub" id="{bid}"><button data-f="all">All warriors</button><button data-f="normal">Regular arena</button>'
            f'<button data-f="elite">Elite Spire</button><button data-f="veteran">Soul Spire</button></div>'
            """<script>(function(){const bar=document.getElementById('%s');const sec=bar.closest('section')||document;
 const apply=f=>{bar.querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.dataset.f===f));
  sec.querySelectorAll('[data-arena]').forEach(e=>{e.style.display=(f==='all'||e.dataset.arena===f)?'':'none'});
  try{localStorage.setItem('arenaF',f)}catch(e){}};
 bar.querySelectorAll('button').forEach(b=>b.onclick=()=>apply(b.dataset.f));
 let f='all';try{f=localStorage.getItem('arenaF')||'all'}catch(e){}apply(f)})();</script>""" % bid)


def subtabs(group, panes):
    """panes: list of (id, label, html). Sub-tab strip inside a tab; ids are namespaced by group."""
    btns = "".join(f'<button data-p="{esc(group)}-{esc(i)}">{esc(l)}</button>' for i, l, _ in panes)
    body = "".join(f'<div class="subpane" id="{esc(group)}-{esc(i)}">{b}</div>' for i, _, b in panes)
    return f'<div class="subtabs"><div class="sub">{btns}</div>{body}</div>'


def card(inner, kind=""):
    return f'<div class="card {kind}">{inner}</div>'


def page(title, subtitle, tabs):
    """tabs: list of (id, label, body_html)."""
    nav = "".join(f'<button data-t="{esc(i)}">{esc(l)}</button>' for i, l, _ in tabs)
    body = "".join(f'<section class="tab" id="{esc(i)}">{b}</section>' for i, _, b in tabs)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>'
            f'<style>{CSS}</style></head><body><header><h1>{esc(title)}</h1><div class="meta">{esc(subtitle)}</div></header>'
            f'<nav>{nav}</nav><main>{body}</main><script>{JS}</script></body></html>')
