// Trailing stop, taker volume and RSI/MACD tests (his "All three", 2 Jan). Runs the app's own maths over research/extra/lab_*.json.
// usage: node extra_analysis.js <docs dir> <research/extra dir>   (needs jsdom)
const fs=require("fs"),path=require("path"),{JSDOM}=require(process.env.JSDOM||"jsdom");const root=process.argv[2], dir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>{u=String(u); const p=path.join(root,u.split("?")[0].replace(/^https:\/\/x\.test\//,"")); if(fs.existsSync(p)) return {ok:true,json:async()=>JSON.parse(fs.readFileSync(p,"utf8")),text:async()=>fs.readFileSync(p,"utf8")}; return {ok:false,json:async()=>({}),text:async()=>""};};
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
setTimeout(()=>{
 const tfs = ["1D","4H","8H","12H"].filter(tf=>fs.existsSync(path.join(dir,"lab_"+tf.toLowerCase()+".json")));
 dom.window.XD = {}; for(const tf of tfs) dom.window.XD[tf] = JSON.parse(fs.readFileSync(path.join(dir,"lab_"+tf.toLowerCase()+".json"),"utf8"));
 dom.window.BNP = JSON.parse(fs.readFileSync(path.join(root,"data/binance_picks.json"),"utf8"));
 const out = dom.window.eval(`(()=>{
  const YRS=[2020,2021,2022,2023,2024,2025,2026], SPLIT=Date.UTC(2024,0,1)/1000;
  function run(rows, cfg, from, to){ const r = labRunFor(rows.filter(x=>x.t>=from && x.t<to), 0, 9e12, Object.assign({}, cfg, {risk:cfg.risk||1, start:1000})), cv = r.curve, y = {};
    for(const yr of YRS){ const a = Date.UTC(yr,0,1)/1000, b = Date.UTC(yr+1,0,1)/1000; let st=null, en=null, any=false;
      for(const [t,v] of cv){ if(t<a) st=v; if(t<b) en=v; if(t>=a && t<b) any=true; } if(!any){ y[yr]=null; continue; } if(st==null) st=cv[0][1]; y[yr]=+((en/st-1)*100).toFixed(0); }
    const ys = Object.values(y).filter(v=>v!=null);
    return {end:Math.round(r.bal), dd:+(-r.dd*100).toFixed(0), n:r.n, up:ys.filter(v=>v>0).length, down:ys.filter(v=>v<0).length, y}; }
  const full = (rows, cfg) => Object.assign(run(rows, cfg, 0, 9e12), {early:run(rows, cfg, 0, SPLIT).end, late:run(rows, cfg, SPLIT, 9e12).end});
  const FILT = {
    tb1: (c,i)=> c.tb1[i]!=null && (c.side[i]>0? c.tb1[i] > 0.5 : c.tb1[i] < 0.5),
    tb5: (c,i)=> c.tb5[i]!=null && (c.side[i]>0? c.tb5[i] > 0.5 : c.tb5[i] < 0.5),
    tb5s: (c,i)=> c.tb5[i]!=null && (c.side[i]>0? c.tb5[i] > 0.52 : c.tb5[i] < 0.48),
    rsiVote: (c,i)=> (c.sg[i] & 1) > 0,
    macdVote: (c,i)=> (c.sg[i] & 2) > 0,
    macdZero: (c,i)=> c.mz[i]===1,
    rsi50: (c,i)=> c.rs[i]!=null && (c.side[i]>0? c.rs[i] > 50 : c.rs[i] < 50) };
  const GROUPS = {taker:["tb1","tb5","tb5s"], rsimacd:["rsiVote","macdVote","macdZero","rsi50"]}, CH = ["ch2","ch3","ch3f"];
  const out = {};
  for(const tf of Object.keys(XD)){ const L = XD[tf], c = L.cols, idx = new Map(); c.t.forEach((t,i)=>idx.set(t+"|"+c.sym[i]+"|"+c.side[i], i));
    const keep = (rows, f) => rows.filter(r=>{ const i = idx.get(r.t+"|"+r.sym+"|"+r.side); return i!=null && FILT[f](c,i); });
    const bots = [];
    if(tf==="1D") bots.push(["Live daily alert rule", Object.assign({}, LAB_LIVE["1D"], {tf:"1D"}), true]);
    (BNP.picks[tf]||[]).forEach((p,i)=>bots.push([shortName(p.cfg), p.cfg, i===0]));
    const o = out[tf] = {rows:c.t.length, shown:[], wins:{}};
    for(const [name, cfg, show] of bots){ const base = rowsFor(cfg, L), res = {own:full(base, cfg)};
      for(const ex of [...new Set(["safer"].concat(CH))]){ if(ex===cfg.exit) continue; const c2 = Object.assign({}, cfg, {exit:ex}); res[ex] = full(rowsFor(c2, L), c2); }
      for(const g of Object.values(GROUPS)) for(const f of g) res[f] = full(keep(base, f), cfg);
      const pickOf = list => { const p = list.slice().sort((a,b)=>res[b].early-res[a].early)[0]; return {pick:p, late:res[p].late, ownLate:res.own.late}; };
      const t = {name, exit:cfg.exit, res, check:{trail:pickOf(CH), taker:pickOf(GROUPS.taker), rsimacd:pickOf(GROUPS.rsimacd)}};
      if(show) o.shown.push(t);
      if(name!=="Live daily alert rule") Object.keys(res).forEach(k=>{ if(k!=="own") o.wins[k] = (o.wins[k]||0) + (res[k].end > res.own.end ? 1 : 0); });
    }
  }
  return JSON.stringify(out); })()`);
 fs.writeFileSync(path.join(dir,"results.json"), out); console.log(out.slice(0,300)); process.exit(0)},2500);
