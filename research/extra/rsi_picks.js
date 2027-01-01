// Builds the "RSI must agree" 4 and 8 hour lists for docs/data/binance_picks.json (his "Add the RSI list", 2 Jan):
// the same bots as the 4 and 8 hour Binance lists with RSI required, rated and summarised on research/extra data.
// usage: node rsi_picks.js <docs dir> <research/extra dir>
const fs=require("fs"),path=require("path"),{JSDOM}=require(process.env.JSDOM||"jsdom");const root=process.argv[2], dir=process.argv[3];
const html=fs.readFileSync(path.join(root,"index.html"),"utf8");
const dom=new JSDOM(html,{runScripts:"dangerously",pretendToBeVisual:true,url:"https://x.test/",beforeParse(w){
 w.fetch=async u=>({ok:false,json:async()=>({}),text:async()=>""});
 Object.defineProperty(w.navigator,"serviceWorker",{value:{register:async()=>({update(){}}),addEventListener(){} }}); w.scrollTo=()=>{}; w.Element.prototype.scrollIntoView=()=>{}; }});
setTimeout(()=>{
 const P = JSON.parse(fs.readFileSync(path.join(root,"data/binance_picks.json"),"utf8"));
 dom.window.XD = {}; for(const tf of ["4H","8H"]) dom.window.XD[tf] = JSON.parse(fs.readFileSync(path.join(dir,"lab_"+tf.toLowerCase()+".json"),"utf8"));
 dom.window.BNP = P;
 const out = JSON.parse(dom.window.eval(`(()=>{
  const D21=Date.UTC(2021,11,1)/1000, R21 = rows => rows.filter(r=>r.t>=D21), res = {};
  for(const tf of ["4H","8H"]){ const L = XD[tf], k = "lab_"+tf.toLowerCase(), save = LABD[k]; LABD[k] = L;
    const list = BNP.picks[tf].map(p=>{ const cfg = Object.assign({}, p.cfg, {rsiv:1}), rows = rowsFor(cfg, L), r = rateRows(R21(rows), L.meta.cut, cfg, false);
      const o = {id:"bnr"+tf+Math.random(), cfg}, st = Object.assign({}, btStats(o)), yrs = yearStats(o);
      const cv = st.curve, kk = Math.max(1, Math.ceil(cv.length/300)); st.curve = cv.filter((x,j)=>j%kk===0 || j===cv.length-1).map(([t,v])=>[t, Math.round(v*100)/100]); st.years = yrs;
      return {score: r? r.score : 0, cfg, bt: r? {last:+r.lastPct.toFixed(1), earlier:+((r.a.bal/S.acct-1)*100).toFixed(1), dd:+r.dd.toFixed(1), n:r.a.n+r.b.n} : {last:0, earlier:0, dd:0, n:0}, stats:st}; });
    list.sort((a,b)=>b.score-a.score || b.bt.last-a.bt.last); list.forEach((p,i)=>p.rank=i+1);
    res[tf+"R"] = list; LABD[k] = save; }
  return JSON.stringify(res); })()`));
 Object.assign(P.picks, out); P.made = String(P.made).split("|rsi")[0] + "|rsi";
 fs.writeFileSync(path.join(root,"data/binance_picks.json"), JSON.stringify(P));
 for(const k of Object.keys(out)) console.log(k, out[k].map(p=>p.rank+":"+p.score+" last "+p.bt.last+" dd "+p.bt.dd).join(" | "));
 process.exit(0)},2500);
