const fs=require("fs"),path=require("path"),{JSDOM}=require("jsdom");const root=process.argv[2], longDir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>{u=String(u); const p=path.join(root,u.split("?")[0].replace(/^https:\/\/x\.test\//,"")); if(fs.existsSync(p)) return {ok:true,json:async()=>JSON.parse(fs.readFileSync(p,"utf8")),text:async()=>fs.readFileSync(p,"utf8")}; return {ok:false,json:async()=>({}),text:async()=>""};};
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
setTimeout(async()=>{ for(let k=0;k<80 && dom.window.eval("MODEL.busy || !MODEL.month");k++) await wait(500);
 await dom.window.eval("modelEnsure()");
 dom.window.LONG = {"1D": JSON.parse(fs.readFileSync(path.join(longDir,"lab_1d.json"),"utf8")), "4H": JSON.parse(fs.readFileSync(path.join(longDir,"lab_4h.json"),"utf8"))};
 const out = dom.window.eval(`(()=>{
  const YRS=[2020,2021,2022,2023,2024,2025,2026], D21=Date.UTC(2021,11,1)/1000, R21 = rows => rows.filter(r=>r.t>=D21);
  function yearly(rows, cfg){ const run = labRunFor(rows, 0, 9e12, Object.assign({}, cfg, {risk:1, start:1000})), cv = run.curve, y = {};
    for(const yr of YRS){ const a = Date.UTC(yr,0,1)/1000, b = Date.UTC(yr+1,0,1)/1000; let st=null, en=null, any=false;
      for(const [t,v] of cv){ if(t<a) st=v; if(t<b) en=v; if(t>=a && t<b) any=true; } if(!any){ y[yr]=null; continue; } if(st==null) st=cv[0][1]; y[yr]=+((en/st-1)*100).toFixed(0); }
    return {y, end:Math.round(run.bal), dd:+(-run.dd*100).toFixed(0), n:run.n, from:new Date(cv[0][0]*1000).toISOString().slice(0,7)}; }
  const res = {meta:{}, cur:{}, live:null, picks:{}};
  for(const tf of ["1D","4H"]){ const L = LONG[tf]; res.meta[tf] = {rows:L.meta.rows, coinsPerYear:L.meta.signal_coins_per_year, top:L.meta.top_per_year};
    res.cur[tf] = modelBots(tf).map(s=>{ if(s.cfg.style!=="rule") return {rank:s.rank, name:s.short, style:true};
      const rows = rowsFor(Object.assign({}, s.cfg, {risk:1}), L), r = rateRows(R21(rows), L.meta.cut, s.cfg, false);
      const z = yearly(R21(rows), s.cfg); return Object.assign({rank:s.rank, name:s.short, score:s.score, newScore: r? r.score : null, end21:z.end, dd21:z.dd}, yearly(rows, s.cfg)); });
    const jobs = modelJobs().filter(c=>c.tf===tf && c.style==="rule"), all = [];
    for(const c of jobs){ const rows = rowsFor(c, L), r = rateRows(R21(rows), L.meta.cut, c, false); if(r && r.lastPct > 0 && r.a.bal > S.acct) all.push(Object.assign({cfg:c, rows}, r)); }
    const seen = new Set(), names = new Set(), fams = {}, picks = [];
    for(const r of all.sort((x,y)=>y.score-x.score || y.b.bal-x.b.bal)){ const k = Math.round(r.a.bal)+"|"+Math.round(r.b.bal)+"|"+r.b.n, nm = sensibleName(Object.assign({}, r.cfg));
      const c = r.cfg, fam = [c.style, c.dir, c.exit, c.tmask||0, c.oi, c.coins].join("|"); fams[fam] = (fams[fam]||0);
      if(seen.has(k) || names.has(nm) || fams[fam] >= 2) continue; seen.add(k); names.add(nm); fams[fam]++; picks.push(r); if(picks.length===10) break; }
    const curCfgs = modelBots(tf).map(s=>s.cfg);
    const save = LABD["lab_"+tf.toLowerCase()]; LABD["lab_"+tf.toLowerCase()] = L;
    res.file = res.file || {made: L.meta.made, span:"Binance USDT perps, Jan 2020 to now, rated on Dec 2021 onward", picks:{}};
    res.file.picks[tf] = picks.map((r,i)=>{ const o = {id:"bnx"+tf+i, cfg:r.cfg}, st = Object.assign({}, btStats(o)), yrs = yearStats(o);
      const cv = st.curve, k = Math.max(1, Math.ceil(cv.length/300)); st.curve = cv.filter((x,j)=>j%k===0 || j===cv.length-1).map(([t,v])=>[t, Math.round(v*100)/100]); st.years = yrs;
      return {rank:i+1, score:r.score, cfg:r.cfg, bt:{last:+r.lastPct.toFixed(1), earlier:+((r.a.bal/S.acct-1)*100).toFixed(1), dd:+r.dd.toFixed(1), n:r.a.n+r.b.n}, stats:st}; });
    LABD["lab_"+tf.toLowerCase()] = save;
    res.picks[tf] = picks.map((r,i)=>{ const z = yearly(R21(r.rows), r.cfg); return Object.assign({rank:i+1, name:shortName(r.cfg), score:r.score, inCurrent: curCfgs.some(c=>sameCfg(c, r.cfg)), end21:z.end, dd21:z.dd}, yearly(r.rows, r.cfg)); });
    res.jobs = (res.jobs||0) + jobs.length; }
  const lr = Object.assign({tf:"1D"}, LAB_LIVE["1D"]), lrows = rowsFor(lr, LONG["1D"]); const lz = yearly(R21(lrows), lr); res.live = Object.assign({end21:lz.end, dd21:lz.dd, score:(rateRows(R21(lrows), LONG["1D"].meta.cut, lr, false)||{}).score}, yearly(lrows, lr));
  return JSON.stringify(res); })()`);
 fs.writeFileSync("/tmp/long_result.json", out); fs.writeFileSync("/tmp/binance_picks.json", JSON.stringify(JSON.parse(out).file)); console.log(out.slice(0,200)); process.exit(0)},2500);
