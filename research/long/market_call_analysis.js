const fs=require("fs"),path=require("path"),{JSDOM}=require("jsdom");const root=process.argv[2], longDir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>{u=String(u); const p=path.join(root,u.split("?")[0].replace(/^https:\/\/x\.test\//,"")); if(fs.existsSync(p)) return {ok:true,json:async()=>JSON.parse(fs.readFileSync(p,"utf8")),text:async()=>fs.readFileSync(p,"utf8")}; return {ok:false,json:async()=>({}),text:async()=>""};};
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
setTimeout(async()=>{ for(let k=0;k<80 && dom.window.eval("MODEL.busy || !MODEL.month");k++) await wait(500);
 await dom.window.eval("modelEnsure()"); await dom.window.eval("bnEnsure()");
 dom.window.LONG = {"1D": JSON.parse(fs.readFileSync(path.join(longDir,"lab_1d.json"),"utf8")), "4H": JSON.parse(fs.readFileSync(path.join(longDir,"lab_4h.json"),"utf8"))};
 dom.window.MLAB = JSON.parse(fs.readFileSync(path.join(longDir,"btc_month_labels.json"),"utf8"));
 const out = dom.window.eval(`(()=>{
  const LBL = ["bull","bear","side"], mo = t => new Date(t*1000).toISOString().slice(0,7);
  function perLabel(rows, cfg){ const res = {}; if(!rows.length) return null; const m0 = mo(rows[0].t);
    for(const L of LBL){ const rs = rows.filter(r=>(MLAB[mo(r.t)]||[])[0]===L), months = Object.entries(MLAB).filter(([m,v])=>v[0]===L && m>=m0).length;
      const run = labRunFor(rs, 0, 9e12, Object.assign({}, cfg, {risk:1, start:1000})), perMo = months? (Math.pow(Math.max(run.bal,1)/1000, 1/months)-1)*100 : 0, dd = -run.dd*100;
      const score = Math.min(dd>50?30:100, Math.round(clamp01(perMo/3)*60 + clamp01((25-dd)/20)*30 + clamp01(run.n/60)*10));
      res[L] = {perMo:+perMo.toFixed(2), ret:+((run.bal/1000-1)*100).toFixed(0), dd:+dd.toFixed(0), n:run.n, months, score}; }
    return res; }
  const file = {made: new Date().toISOString().slice(0,16), months:{}, now:null, labels:MLAB, picks:{bull:{}, bear:{}, side:{}, unsure:{}}};
  for(const L of LBL) file.months[L] = Object.values(MLAB).filter(v=>v[0]===L).length;
  const last = Object.keys(MLAB).sort().pop(); file.now = {month:last, label:MLAB[last][0], btc3m:MLAB[last][1]};
  for(const tf of ["1D","4H"]){ const D = LONG[tf], all = [];
    for(const c of modelJobs().filter(c=>c.tf===tf && c.style==="rule")){ const rows = rowsFor(c, D), pl = perLabel(rows, c); if(pl) all.push({cfg:c, pl}); }
    for(const L of LBL){ const seen = new Set(), names = new Set(), fams = {}, picks = [];
      for(const r of all.filter(r=>r.pl[L].n>=20 && r.pl[L].perMo>0).sort((x,y)=>y.pl[L].score-x.pl[L].score || y.pl[L].perMo-x.pl[L].perMo)){
        const k = r.pl[L].ret+"|"+r.pl[L].n+"|"+r.pl[L].dd, nm = sensibleName(Object.assign({}, r.cfg)), c = r.cfg, fam = [c.dir, c.exit, c.tmask||0, c.oi].join("|"); fams[fam] = fams[fam]||0;
        if(seen.has(k) || names.has(nm) || fams[fam] >= 2) continue; seen.add(k); names.add(nm); fams[fam]++; picks.push({rank:picks.length+1, name:shortName(r.cfg), cfg:r.cfg, pl:r.pl}); if(picks.length===10) break; }
      file.picks[L][tf] = picks; }
    file.picks.unsure[tf] = bnBots(tf).map(s=>({rank:s.rank, name:s.short||shortName(s.cfg), cfg:s.cfg, pl:perLabel(rowsFor(Object.assign({}, s.cfg, {risk:1}), D), s.cfg)}));
    file["tested_"+tf] = all.length; }
  return JSON.stringify(file); })()`);
 fs.writeFileSync("/tmp/market_picks.json", out); process.exit(0)},2500);
