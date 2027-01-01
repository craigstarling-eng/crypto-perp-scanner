// Half off at a fixed multiple of the risk (2.5x, 3x, 4x) vs current 2x and fib 1.618/100 (his "Run the 3x test", 2 Jan). Runs the app's own maths (docs/index.html) over research/fib/lab_*.json.
// usage: node fib_analysis.js <docs dir> <research/fib dir>   (needs jsdom)
const fs=require("fs"),path=require("path"),{JSDOM}=require(process.env.JSDOM||"jsdom");const root=process.argv[2], dir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>{u=String(u); const p=path.join(root,u.split("?")[0].replace(/^https:\/\/x\.test\//,"")); if(fs.existsSync(p)) return {ok:true,json:async()=>JSON.parse(fs.readFileSync(p,"utf8")),text:async()=>fs.readFileSync(p,"utf8")}; return {ok:false,json:async()=>({}),text:async()=>""};};
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
setTimeout(()=>{
 const tfs = ["1D","4H","8H","12H"].filter(tf=>fs.existsSync(path.join(dir,"lab_"+tf.toLowerCase()+".json")));
 dom.window.FIBD = {}; for(const tf of tfs) dom.window.FIBD[tf] = JSON.parse(fs.readFileSync(path.join(dir,"lab_"+tf.toLowerCase()+".json"),"utf8"));
 dom.window.BNP = JSON.parse(fs.readFileSync(path.join(root,"data/binance_picks.json"),"utf8"));
 const out = dom.window.eval(`(()=>{
  const YRS=[2020,2021,2022,2023,2024,2025,2026], SPLIT=Date.UTC(2024,0,1)/1000;
  const FIB = ["h25","h3","h4"], EXTRA = ["h2","f162_100"];
  function run(rows, cfg, from, to){ const r = labRunFor(rows.filter(x=>x.t>=from && x.t<to), 0, 9e12, Object.assign({}, cfg, {risk:cfg.risk||1, start:1000})), cv = r.curve, y = {};
    for(const yr of YRS){ const a = Date.UTC(yr,0,1)/1000, b = Date.UTC(yr+1,0,1)/1000; let st=null, en=null, any=false;
      for(const [t,v] of cv){ if(t<a) st=v; if(t<b) en=v; if(t>=a && t<b) any=true; } if(!any){ y[yr]=null; continue; } if(st==null) st=cv[0][1]; y[yr]=+((en/st-1)*100).toFixed(0); }
    const ys = Object.values(y).filter(v=>v!=null);
    return {end:Math.round(r.bal), dd:+(-r.dd*100).toFixed(0), n:r.n, up:ys.filter(v=>v>0).length, down:ys.filter(v=>v<0).length, y}; }
  const test = (cfg, L) => { const own = cfg.exit, exits = [...new Set([own, "safer", "st"].concat(EXTRA, FIB))], res = {};
    for(const ex of exits){ const c = Object.assign({}, cfg, {exit:ex}), rows = rowsFor(c, L);
      res[ex] = Object.assign(run(rows, c, 0, 9e12), {early:run(rows, c, 0, SPLIT).end, late:run(rows, c, SPLIT, 9e12).end}); }
    // honesty check: pick the best fib version on 2020-23 only, then see how it did on 2024-26 against the bot's own exit
    const pick = FIB.slice().sort((a,b)=>res[b].early-res[a].early)[0];
    return {own, res, pickedOnEarly:pick, pickLate:res[pick].late, ownLate:res[own].late}; };
  const out = {};
  for(const tf of Object.keys(FIBD)){ const L = FIBD[tf], top = (BNP.picks[tf]||[]).map(p=>p.cfg);
    const o = out[tf] = {rows:L.meta.rows, top1:null, live:null, wins:{}, top10:[]};
    if(tf==="1D"){ const live = Object.assign({}, LAB_LIVE["1D"], {tf:"1D"}); o.live = Object.assign({name:"Live daily alert rule"}, test(live, L)); }
    top.forEach((cfg, i)=>{ const t = Object.assign({name:shortName(cfg)}, test(cfg, L)); if(i===0) o.top1 = t;
      o.top10.push({name:t.name, own:t.own, ownEnd:t.res[t.own].end, best:FIB.reduce((b,e)=>t.res[e].end>t.res[b].end?e:b, FIB[0])});
      FIB.forEach(e=>{ o.wins[e] = (o.wins[e]||0) + (t.res[e].end > t.res[t.own].end ? 1 : 0); }); });
  }
  return JSON.stringify(out); })()`);
 fs.writeFileSync(path.join(dir,"results_fixed.json"), out); console.log(out.slice(0,400)); process.exit(0)},2500);
