"""The interactive Simulator panel shown at the top of the Simulator tab (talks to tools/simserver.py)."""

PANEL = r"""
<div id="simlive">
<div class="card" id="sim-offline" style="display:none">
 <b>The simulator needs the app.</b> This page was opened as a plain file. Start <code>RunManagerTools.bat</code> (or
 <code>python app.py</code>), click <b>Analyze</b>, and the report opens at a local address (127.0.0.1) where the simulator works.
</div>
<div id="sim-ui" style="display:none">
<div class="card" id="sim-source"></div>
<p>Pick one of your warriors, pick who they fight, and choose what you want to find out. The simulator plays out hundreds of
real fights with the game's own combat engine and tells you which choice wins most.</p>
<p class="dim">Opponent skills and strategies are not saved locally, so opponents are <b>estimates</b> rebuilt from what the logs show. Compare options
with each other; do not trust one single number.</p>
<div class="card">
 <div class="grid2">
  <div>
   <h3>1. My warrior</h3>
   <div class="sub" id="sim-arena" style="margin:4px 0">
    <button data-a="normal">Regular arena</button><button data-a="veteran">Soul Spire</button><button data-a="elite">Elite Spire</button>
   </div>
   <select id="sim-w" style="width:100%"></select>
   <h3>2. Opponent <span class="dim" style="font-weight:400;font-size:12px" id="sim-arena-note"></span></h3>
   <select id="sim-ok" style="width:100%">
    <option value="field">The field in this arena (up to 25 opponents)</option>
    <option value="faced">An opponent I have faced (only ones I could be matched with)</option>
    <option value="scouts">A scouted warrior (only ones I could be matched with)</option>
    <option value="mine">One of my own warriors (practice only)</option>
    <option value="ladder">A specific warrior in my matchup range (anyone on the ladder)</option>
    <option value="custom">Build a custom opponent</option>
   </select>
   <select id="sim-or" style="width:100%;margin-top:6px"></select>
   <div id="sim-custom" style="display:none;margin-top:6px">
    <div id="sim-custom-note" class="dim" style="margin-bottom:6px"></div>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(140px,1fr))">
     <label>Race<br><select id="c-race"></select></label>
     <label>Weapon<br><select id="c-weapon"></select></label>
     <label>Off-hand<br><select id="c-offhand"></select></label>
     <label>Armor<br><select id="c-armor"></select></label>
     <label>Helm<br><select id="c-helm"></select></label>
     <label>Style<br><select id="c-style"></select></label>
     <label>Fights fought<br><input id="c-fights" type="number" value="30" min="0" max="200" style="width:80px"></label>
    </div>
    <div class="dim">More fights fought = more trained skills. 30 is a mid-career warrior.</div>
   </div>
  </div>
  <div>
   <h3>3. What do you want to find out?</h3><select id="sim-lab" style="width:100%"></select>
   <div id="sim-labtext" class="dim" style="margin:6px 0"></div>
   <label>Fights per option: <input id="sim-n" type="number" value="20" min="5" max="2000" style="width:80px"></label>
   <span class="dim">(against a single opponent it uses at least 100)</span>
   <div style="margin-top:12px">
    <button id="sim-run" class="btn">Run the labs</button>
    <button id="sim-watch" class="btn">Watch one fight</button>
    <span id="sim-status" class="dim"></span>
   </div>
  </div>
 </div>
</div>
<div id="sim-out"></div>
</div>
</div>
<style>
.btn{background:var(--gold);color:#1a1410;border:0;border-radius:6px;padding:8px 16px;font:inherit;font-weight:600;cursor:pointer;margin-right:8px}
.btn:disabled{opacity:.5;cursor:wait}
#simlive select,#simlive input{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:5px;padding:5px;font:inherit}
#simlive label{font-size:12px;color:var(--dim)}
.fightlog{max-height:520px;overflow:auto;font-size:13px}
</style>
<script>
(function(){
 const $=id=>document.getElementById(id);
 if(location.protocol==='file:'){ $('sim-offline').style.display='block'; return; }
 let opt=null;
 const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
 const fill=(sel,items)=>{sel.innerHTML=items.map(i=>typeof i==='string'?`<option>${esc(i)}</option>`:`<option value="${esc(i.id)}">${esc(i.label)}</option>`).join('')};
 fetch('/api/options').then(r=>r.json()).then(o=>{
  opt=o; $('sim-ui').style.display='block';
  $('sim-source').innerHTML='Using the save folder <b>'+esc(o.source.folder)+'</b> (manager <b>'+esc(o.source.manager||'unknown')+'</b>). The warriors below come from this folder only.';
  const counts={};o.warriors.forEach(w=>counts[w.arena]=(counts[w.arena]||0)+1);
  document.querySelectorAll('#sim-arena button').forEach(b=>{b.textContent+=' ('+(counts[b.dataset.a]||0)+')';b.onclick=()=>setArena(b.dataset.a)});
  setArena(counts.normal?'normal':(counts.veteran?'veteran':'elite'));
  $('sim-lab').innerHTML=o.labs.map(l=>`<option value="${l.id}">${esc(l.name)}</option>`).join('');
  const c=o.opponents.custom;
  fill($('c-race'),c.races);fill($('c-weapon'),c.weapons);fill($('c-armor'),c.armor);fill($('c-helm'),c.helms);
  fill($('c-style'),['(automatic)'].concat(c.styles));fill($('c-offhand'),['Open Hand'].concat(c.shields));
  $('c-armor').value='Leather';$('c-helm').value='Steel Cap';$('c-weapon').value='Short Sword';
  labText();
 }).catch(()=>{$('sim-offline').style.display='block'});
 function labText(){const l=opt.labs.find(x=>x.id===$('sim-lab').value);$('sim-labtext').textContent=l?l.text:''}
 const ARN={normal:'Regular arena',veteran:'Soul Spire',elite:'Elite Spire'};
 let arena='normal';
 function setArena(a){
  arena=a;document.querySelectorAll('#sim-arena button').forEach(b=>b.classList.toggle('on',b.dataset.a===a));
  fill($('sim-w'),opt.warriors.filter(w=>w.arena===a));okChange();
 }
 function curArena(){const w=opt.warriors.find(x=>x.id===$('sim-w').value);return w?w.arena:arena}
 function okChange(){
  const k=$('sim-ok').value,ref=$('sim-or'),a=curArena();
  $('sim-arena-note').textContent='(only '+ARN[a]+' warriors are offered)';
  $('sim-custom').style.display=k==='custom'?'block':'none';
  ref.style.display=(k==='field'||k==='custom')?'none':'block';
  if(k==='ladder'){
   const w=opt.warriors.find(x=>x.id===$('sim-w').value),mt=w?w.tier:null;
   const items=opt.opponents.ladder.filter(x=>x.arena===a&&mt!==null&&Math.abs(x.tier-mt)<=1);
   fill(ref,items.length?items:[{id:'',label:'(no ladder data for the '+ARN[a]+' in your save folder)'}]);ladderNote();
  }
  if(k==='faced'||k==='scouts'||k==='mine'){
   const w=opt.warriors.find(x=>x.id===$('sim-w').value),mt=w?w.tier:null;
   const items=opt.opponents[k].filter(x=>x.arena===a&&!(k==='mine'&&x.id===$('sim-w').value)&&(k==='mine'||(x.tier!==null&&x.tier!==undefined&&x.tier!==0&&mt!==null&&Math.abs(x.tier-mt)<=1)));
   fill(ref,items.length?items:[{id:'',label:'(none you could be matched with this turn in the '+ARN[a]+')'}]);
  }
 }
 function ladderNote(){
  if($('sim-ok').value!=='ladder')return;
  const it=opt.opponents.ladder.find(x=>x.id===$('sim-or').value&&x.arena===curArena());
  const c=$('sim-custom'),n=$('sim-custom-note');
  if(it&&!it.known){c.style.display='block';n.innerHTML='<b>You have never fought or scouted this warrior,</b> so their race and gear are unknown. Set what you believe (a scout report is the best source). Their training is estimated from their fight count.'}
  else{c.style.display='none';n.textContent=''}
 }
 $('sim-or').onchange=ladderNote;
 $('sim-w').onchange=okChange;
 $('sim-lab').onchange=labText;$('sim-ok').onchange=okChange;
 function spec(){
  const k=$('sim-ok').value,s={kind:k,ref:$('sim-or').value};
  if(k==='custom'||k==='ladder')s.custom={race:$('c-race').value,weapon:$('c-weapon').value,offhand:$('c-offhand').value==='Open Hand'?'':$('c-offhand').value,
   armor:$('c-armor').value,helm:$('c-helm').value,style:$('c-style').value==='(automatic)'?'':$('c-style').value,fights:$('c-fights').value};
  return s;
 }
 function post(url,body){return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(r=>r.json())}
 function busy(on,msg){$('sim-run').disabled=$('sim-watch').disabled=on;$('sim-status').textContent=msg||''}
 $('sim-run').onclick=()=>{
  busy(true,'Simulating... this can take up to a minute');$('sim-out').innerHTML='';
  post('/api/run',{warrior:$('sim-w').value,opp:spec(),lab:$('sim-lab').value,n:$('sim-n').value}).then(d=>{
   busy(false,'');if(d.error){$('sim-out').innerHTML='<div class="card warn"><b>Failed:</b> '+esc(d.error)+'</div>';return}
   let h=`<div class="card"><b>${esc(d.warrior)}</b> vs <b>${esc(d.opponent)}</b> &middot; ${d.n} fights per option`;
   d.notes.forEach(n=>h+=`<div class="headline">${esc(n)}</div>`);
   h+=`</div>`;
   if(d.matchups&&d.matchups.length>1){
    h+=`<h3>Who was simulated against</h3><p>Your warrior: <b>${esc(d.me_info.name)}</b> &middot; ${esc(d.me_info.tier)} (REC ${d.me_info.rec}) &middot; record ${esc(d.me_info.record)} &middot; ${d.me_info.fights} fights.</p>
     <p class="dim">The record and tier columns are each opponent's real standing on the latest ladder, so you can check the matchup is valid. ${esc(d.matchup_note)} Sorted from the hardest opponent (lowest win rate) to the easiest. Opponent skills are estimates.</p>
     <table><thead><tr><th>Opponent</th><th>Team</th><th>Race</th><th>Tier now</th><th class="n">REC</th><th class="n">Current record (W-L-K)</th><th class="n">Fights</th><th class="n">Sim record (W-L)</th><th class="n">Win %</th><th class="n">Avg min</th></tr></thead><tbody>`;
    d.matchups.forEach(m=>{const c=m.rate>=.75?'good':(m.rate<.4?'bad':'');
     h+=`<tr><td>${esc(m.name)}</td><td>${esc(m.team||'')}</td><td>${esc(m.race||'')}</td><td>${esc(m.tier||'')}</td><td class="n">${m.rec===null?'':m.rec}</td><td class="n">${esc(m.record||'')}</td><td class="n">${m.career_fights===null?'':m.career_fights}</td><td class="n">${m.w}-${m.l}</td><td class="n ${c}"><b>${(m.rate*100).toFixed(0)}%</b></td><td class="n">${m.avg_min.toFixed(1)}</td></tr>`});
    h+='</tbody></table>';
   }
   h+=`<h3>${d.lab==='duel'?'Overall result':'Lab results'}</h3><table><thead><tr><th>Option</th><th class="n">Win %</th><th class="n">95% range</th><th class="n">vs current</th><th class="n">Avg minutes</th><th class="n">Kills</th><th class="n">My deaths</th></tr></thead><tbody>`;
   d.rows.forEach(r=>{
    if(r.error){h+=`<tr><td>${esc(r.label)}</td><td colspan="6" class="dim">skipped: ${esc(r.error)}</td></tr>`;return}
    const cur=r.label.indexOf('urrent')>=0,cls=cur?'':(r.delta>=.03?'good':(r.delta<=-.03?'bad':''));
    h+=`<tr><td>${esc(r.label)}${cur?' <span class="pill">current</span>':''}</td><td class="n ${cls}"><b>${(r.rate*100).toFixed(0)}%</b></td>
     <td class="n dim">${(r.lo*100).toFixed(0)}-${(r.hi*100).toFixed(0)}%</td><td class="n ${cls}">${cur?'-':(r.delta*100>=0?'+':'')+(r.delta*100).toFixed(1)+'%'}</td>
     <td class="n">${r.avg_min.toFixed(1)}</td><td class="n">${r.kills}</td><td class="n">${r.deaths}</td></tr>`});
   h+='</tbody></table><p class="dim">Green/red = 3+ points better/worse than the current build. Differences under about 3 points are simulation noise.</p>';
   $('sim-out').innerHTML=h}).catch(e=>{busy(false,'');$('sim-out').innerHTML='<div class="card warn">Request failed: '+esc(e)+'</div>'});
 };
 let which=0;
 function watch(again){
  busy(true,'Fighting...');
  post('/api/watch',{warrior:$('sim-w').value,opp:spec(),which:which}).then(d=>{
   busy(false,'');if(d.error){$('sim-out').innerHTML='<div class="card warn"><b>Failed:</b> '+esc(d.error)+'</div>';return}
   which++;
   $('sim-out').innerHTML=`<div class="card"><b>${d.i_won?'<span class="good">Your warrior won</span>':'<span class="bad">Your warrior lost</span>'}</b> against ${esc(d.opponent)} in ${d.minutes} minute(s)${d.died?' (death)':''}.
    <span class="dim">Fight number ${d.seed}. Press Watch again for a different fight.</span></div><pre class="fightlog">${esc(d.text)}</pre>`}).catch(e=>{busy(false,'');$('sim-out').innerHTML='<div class="card warn">Request failed: '+esc(e)+'</div>'});
 }
 $('sim-watch').onclick=()=>watch();
})();
</script>
"""
