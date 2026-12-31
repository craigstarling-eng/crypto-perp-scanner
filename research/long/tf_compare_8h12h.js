const fs=require("fs"),path=require("path"),{JSDOM}=require("jsdom");const root=process.argv[2], longDir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>{u=String(u); const p=path.join(root,u.split("?")[0].replace(/^https:\/\/x\.test\//,"")); if(fs.existsSync(p)) return {ok:true,json:async()=>JSON.parse(fs.readFileSync(p,"utf8")),text:async()=>fs.readFileSync(p,"utf8")}; return {ok:false,json:async()=>({}),text:async()=>""};};
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
setTimeout(async()=>{ for(let k=0;k<80 && dom.window.eval("MODEL.busy || !MODEL.month");k++) await wait(500);
 await dom.window.eval("modelEnsure()");
 dom.window.LONG = {}; for(const tf of ["1D","4H","8H","12H"]) dom.window.LONG[tf] = JSON.parse(fs.readFileSync(path.join(longDir,"lab_"+tf.toLowerCase()+".json"),"utf8"));
 const out = dom.window.eval(`(()=>{
  const YRS=[2020,2021,2022,2023,2024,2025,2026], D21=Date.UTC(2021,11,1)/1000, R21 = rows => rows.filter(r=>r.t>=D21);
  function yearly(rows, cfg){ const run = labRunFor(rows, 0, 9e12, Object.assign({}, cfg, {risk:1, start:1000})), cv = run.curve, y = {};
    if(!cv.length) return {y, end:1000, dd:0, n:0};
    for(const yr of YRS){ const a = Date.UTC(yr,0,1)/1000, b = Date.UTC(yr+1,0,1)/1000; let st=null, en=null, any=false;
      for(const [t,v] of cv){ if(t<a) st=v; if(t<b) en=v; if(t>=a && t<b) any=true; } if(!any){ y[yr]=null; continue; } if(st==null) st=cv[0][1]; y[yr]=+((en/st-1)*100).toFixed(0); }
    return {y, end:Math.round(run.bal), dd:+(-run.dd*100).toFixed(0), n:run.n}; }
  const base = {risk:1, coins:100, maxOpen:5, fee:0.2, need:3, tech:0, oi:0, fu:0, fg:0, A:0, btc:0, vol:0, minScore:0, perDay:0, mkt:0, stab:0, prem:0, wkd:0, vsz:0};
  const jobsFor = tf => { const j = []; for(let m=0;m<16;m++) for(const x of [0,1]) for(const dir of ["both","long","short"]) for(const exit of ["safer","st","targets","trail"]) for(const pd of [0,2]) for(const vsz of (tf!=="4H"?[0,1]:[0])) for(const prem of (tf!=="4H"?[0,0.1]:[0])){
      const c = Object.assign({}, base, {style:"rule", tf, dir, exit, perDay:pd, vsz, prem, oi:x, fu:x, fg:x}); if(m) c.tmask = m; j.push(c); } return j; };
  const res = {};
  for(const tf of ["1D","4H","8H","12H"]){ const L = LONG[tf], all = [];
    const live = Object.assign({}, LAB_LIVE["1D"], {tf}), lrows = rowsFor(live, L), lz = yearly(R21(lrows), live), lr = rateRows(R21(lrows), L.meta.cut, live, false);
    for(const c of jobsFor(tf)){ const rows = rowsFor(c, L), r = rateRows(R21(rows), L.meta.cut, c, false); if(r && r.lastPct > 0 && r.a.bal > S.acct) all.push(Object.assign({cfg:c, rows}, r)); }
    const seen = new Set(), names = new Set(), fams = {}, picks = [];
    for(const r of all.sort((x,y)=>y.score-x.score || y.b.bal-x.b.bal)){ const k = Math.round(r.a.bal)+"|"+Math.round(r.b.bal)+"|"+r.b.n, nm = sensibleName(Object.assign({}, r.cfg));
      const c = r.cfg, fam = [c.style, c.dir, c.exit, c.tmask||0, c.oi, c.coins].join("|"); fams[fam] = (fams[fam]||0);
      if(seen.has(k) || names.has(nm) || fams[fam] >= 2) continue; seen.add(k); names.add(nm); fams[fam]++; picks.push(r); if(picks.length===10) break; }
    res[tf] = {rows:L.meta.rows, tested: jobsFor(tf).length, passing: all.length,
      live: Object.assign({score: lr? lr.score : null, end21:lz.end, dd21:lz.dd}, yearly(lrows, live)),
      top: picks.map((r,i)=>{ const z = yearly(R21(r.rows), r.cfg), f = yearly(r.rows, r.cfg); return {rank:i+1, name:shortName(r.cfg), score:r.score, end21:z.end, dd21:z.dd, n21:z.n, endAll:f.end, ddAll:f.dd, y:f.y}; })};
  }
  return JSON.stringify(res); })()`);
 fs.writeFileSync("/tmp/long8_result.json", out); console.log(out.slice(0,300)); process.exit(0)},2500);