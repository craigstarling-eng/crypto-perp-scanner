// Grid search over Lab settings, same maths as the app (rowsFor / labRunFor). Rank on earlier years only.
const fs = require("fs"), D = __dirname + "/docs/data/";
const L = {"1D": JSON.parse(fs.readFileSync(D+"lab_1d.json")), "4H": JSON.parse(fs.readFileSync(D+"lab_4h.json"))};
const BR = JSON.parse(fs.readFileSync(D+"breadth.json")), ST = JSON.parse(fs.readFileSync(D+"stables.json"));
const look = (arr, t) => { if(!arr.length || t < arr[0]) return -1; let lo=0, hi=arr.length-1; while(lo<hi){ const m=(lo+hi+1)>>1; if(arr[m]<=t) lo=m; else hi=m-1; } return lo; };
const pc = v => ((v&1)+((v>>1)&1)+((v>>2)&1)+((v>>3)&1));
const pre = {};
for(const tf of ["1D","4H"]){ const c = L[tf].cols, n = c.t.length, m = new Array(n), s7 = new Array(n), s30 = new Array(n), sc = new Array(n);
  for(let i=0;i<n;i++){ const j = look(BR.t, c.t[i]); m[i] = j<0? null : BR.pct[j]; const k = look(ST.t, c.t[i]); s7[i] = k<0? null : ST.c7[k]; s30[i] = k<0? null : ST.c30[k];
    sc[i] = 10*c.cnt[i] + 10*c.A[i] + 5*(c.btc[i]===1) + 15*(c.oi[i]===1 && c.fu[i]===1 && c.fg[i]===1) + 5*pc(c.tv[i]); }
  pre[tf] = {m, s7, s30, sc}; }
function rowsFor(cfg){ const d = L[cfg.tf], c = d.cols, P = pre[cfg.tf], out = [];
  for(let i=0;i<c.t.length;i++){
    if(c.cnt[i] < cfg.need) continue; if(cfg.dir!=="both" && (cfg.dir==="long")!==(c.side[i]>0)) continue; if(c.rank[i] > cfg.coins) continue;
    if(pc(c.tv[i]) < cfg.tech) continue; if(cfg.oi && c.oi[i]===0) continue; if(cfg.fu && c.fu[i]===0) continue; if(cfg.fg && c.fg[i]===0) continue;
    if(cfg.A && !c.A[i]) continue; if(cfg.vol && !(c.vr[i] >= cfg.vol)) continue;
    if(cfg.stab){ const v = cfg.stab===7? P.s7[i] : P.s30[i]; if(v!=null && (c.side[i]>0? v<=0 : v>=0)) continue; }
    if(cfg.mkt){ const v = P.m[i]; if(v!=null && (c.side[i]>0? v < cfg.mkt : v > 100-cfg.mkt)) continue; }
    if(P.sc[i] < (cfg.minScore||0)) continue;
    out.push({t:c.t[i], x:c.t[i]+c["x_"+cfg.exit][i], R:c["R_"+cfg.exit][i] - c.fee[i]*cfg.fee/0.1, sc:P.sc[i], rank:c.rank[i]}); }
  if(cfg.perDay){ const by = {}; out.forEach(r=>{ const k = Math.floor(r.t/86400); (by[k]=by[k]||[]).push(r); });
    const keep = new Set(); Object.values(by).forEach(rs=>rs.sort((a,b)=>b.sc-a.sc||a.rank-b.rank).slice(0,cfg.perDay).forEach(r=>keep.add(r))); return out.filter(r=>keep.has(r)); }
  return out; }
function run(rows, from, to, cfg){ const tr = rows.filter(r=>r.t>=from && r.t<to), ev = [];
  tr.forEach((r,k)=>{ ev.push([r.t,1,k]); ev.push([r.x,0,k]); }); ev.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
  let bal=1000, peak=1000, dd=0; const open=new Set(), stake={}; let n=0, w=0;
  for(const [ts,kind,k] of ev){ if(kind===1){ if(open.size>=cfg.maxOpen) continue; stake[k]=bal*cfg.risk/100; open.add(k); continue; }
    if(!open.has(k)) continue; open.delete(k); bal += stake[k]*tr[k].R; n++; if(tr[k].R>0.05) w++; peak=Math.max(peak,bal); dd=Math.min(dd,bal/peak-1); }
  return {bal, n, w, dd, first: tr.length? tr[0].t : from}; }
const clamp01 = x => Math.max(0, Math.min(1, x));
function score(a, b, first, cut){ const yrs = Math.max(0.5,(cut-first)/31557600), last = (b.bal/1000-1)*100, early = (Math.pow(Math.max(a.bal,1)/1000,1/yrs)-1)*100, dd = -Math.min(a.dd,b.dd)*100;
  return Math.round(clamp01(last/40)*40 + clamp01(early/25)*20 + clamp01((25-dd)/20)*20 + clamp01(b.n/60)*10 + 5); }
const grid = { tf:["1D","4H"], need:[3,4], tech:[0,1,2,3], ex:[0,1], A:[0,1], vol:[0,1.5], minScore:[0,45], perDay:[0,1,2,3], exit:["safer","st","targets","trail"],
  dir:["both","long","short"], coins:[30,100], mkt:[0,50], stab:[0,7,30] };
const keys = Object.keys(grid); let tried = 0; const res = [];
function rec(i, cfg){ if(i===keys.length){ tried++;
    const c = {style:"rule", tf:cfg.tf, need:cfg.need, tech:cfg.tech, oi:cfg.ex, fu:cfg.ex, fg:cfg.ex, A:cfg.A, btc:0, vol:cfg.vol, minScore:cfg.minScore, perDay:cfg.perDay,
      exit:cfg.exit, dir:cfg.dir, coins:cfg.coins, mkt:cfg.mkt, stab:cfg.stab, maxOpen:5, fee:0.1, risk:1};
    const rows = rowsFor(c), cut = L[c.tf].meta.cut, a = run(rows,0,cut,c), b = run(rows,cut,9e10,c);
    if(a.n < 60 || b.n < 20) return;
    res.push({c, a, b, sig: rows.length+":"+Math.round(a.bal)+":"+Math.round(b.bal), score: score(a,b,a.first,cut)}); return; }
  for(const v of grid[keys[i]]){ cfg[keys[i]] = v; rec(i+1, cfg); } }
rec(0, {});
const seen = new Set(), uniq = res.filter(r=>{ if(seen.has(r.sig)) return false; seen.add(r.sig); return true; });
uniq.sort((x,y)=>y.a.bal-x.a.bal);
const winners = uniq.filter(r=>r.b.bal>1000);
const live = (()=>{ const c = {style:"rule",tf:"1D",need:3,tech:2,oi:1,fu:1,fg:1,A:0,btc:0,vol:0,minScore:0,perDay:2,exit:"safer",dir:"both",coins:100,mkt:0,stab:0,maxOpen:5,fee:0.1,risk:1};
  const rows = rowsFor(c), cut = L["1D"].meta.cut, a = run(rows,0,cut,c), b = run(rows,cut,9e10,c); return {c,a,b,score:score(a,b,a.first,cut)}; })();
const top = winners.slice(0,10);
const out = {made:new Date().toISOString().slice(0,16), tried, kept:uniq.length, lostLast: uniq.length-winners.length,
  live:{earlier:Math.round(live.a.bal), last:Math.round(live.b.bal), score:live.score, n:[live.a.n, live.b.n], dd:Math.round(-Math.min(live.a.dd,live.b.dd)*1000)/10},
  top: top.map(r=>({cfg:r.c, earlier:Math.round(r.a.bal), last:Math.round(r.b.bal), n:[r.a.n,r.b.n], won:[Math.round(100*r.a.w/r.a.n), Math.round(100*r.b.w/r.b.n)], dd:Math.round(-Math.min(r.a.dd,r.b.dd)*1000)/10, score:r.score})),
  // how the top 50 by earlier years did last year, to show how much earlier-year ranking holds up
  top50last: uniq.slice(0,50).map(r=>Math.round(r.b.bal)) };
fs.writeFileSync(__dirname + "/docs/data/top_bots.json", JSON.stringify(out, null, 1));
console.log("tried", tried, "kept", uniq.length, "lost last year", out.lostLast);
console.log("live", out.live);
top.forEach((r,i)=>console.log(i+1, r.c.tf, "need", r.c.need, "tech", r.c.tech, "ex", r.c.oi, "A", r.c.A, "vol", r.c.vol, "ms", r.c.minScore, "pd", r.c.perDay, r.c.exit, r.c.dir, "top"+r.c.coins, "mkt", r.c.mkt, "stab", r.c.stab, "|", Math.round(r.a.bal), r.a.n, "|", Math.round(r.b.bal), r.b.n, "dd", (Math.min(r.a.dd,r.b.dd)*100).toFixed(1), "score", r.score));
const l50 = out.top50last; console.log("top50 by earlier: last-year median", l50.slice().sort((a,b)=>a-b)[25], "losers", l50.filter(x=>x<1000).length);
// variety: best (by earlier years) of each family, last year must make money on 30+ trades
const fam = r => [r.c.tf, r.c.exit, r.c.dir, r.c.coins, r.c.perDay?"pd":"all", r.c.mkt||r.c.stab?"macro":"plain"].join("|");
const best = new Map(); for(const r of winners){ if(r.b.n < 30) continue; const k = fam(r); if(!best.has(k)) best.set(k, r); }
const top2 = [...best.values()].sort((x,y)=>y.a.bal-x.a.bal).slice(0,10);
const beatBoth = uniq.filter(r=>r.a.bal>live.a.bal && r.b.bal>live.b.bal);
console.log("\nVARIED TOP 10"); top2.forEach((r,i)=>console.log(i+1, fam(r), "need", r.c.need, "tech", r.c.tech, "ex", r.c.oi, "A", r.c.A, "vol", r.c.vol, "ms", r.c.minScore, "pd", r.c.perDay, "mkt", r.c.mkt, "stab", r.c.stab, "|", Math.round(r.a.bal), r.a.n, "|", Math.round(r.b.bal), r.b.n, "dd", (Math.min(r.a.dd,r.b.dd)*100).toFixed(1), "score", r.score));
console.log("beat live on both:", beatBoth.length, "of", uniq.length, "; of those long-only:", beatBoth.filter(r=>r.c.dir==="long").length, "top30:", beatBoth.filter(r=>r.c.coins===30).length, "1D:", beatBoth.filter(r=>r.c.tf==="1D").length);
const bb = beatBoth.filter(r=>r.c.dir==="both" && r.c.coins===100).sort((x,y)=>y.b.bal-x.b.bal).slice(0,5);
console.log("beat both, both directions, top100:"); bb.forEach(r=>console.log(fam(r),"need",r.c.need,"tech",r.c.tech,"ex",r.c.oi,"A",r.c.A,"vol",r.c.vol,"ms",r.c.minScore,"pd",r.c.perDay,"mkt",r.c.mkt,"stab",r.c.stab,"|",Math.round(r.a.bal),r.a.n,"|",Math.round(r.b.bal),r.b.n,"dd",(Math.min(r.a.dd,r.b.dd)*100).toFixed(1),"score",r.score));
out.top = top2.map((r,i)=>({tid:require("crypto").createHash("sha1").update(JSON.stringify(Object.fromEntries(Object.entries(r.c).sort()))).digest("hex").slice(0,6), name:"Search #"+(i+1), cfg:r.c, earlier:Math.round(r.a.bal), last:Math.round(r.b.bal), n:[r.a.n,r.b.n], won:[Math.round(100*r.a.w/r.a.n), Math.round(100*r.b.w/r.b.n)], dd:Math.round(-Math.min(r.a.dd,r.b.dd)*1000)/10, score:r.score}));
out.beatBoth = beatBoth.length;
fs.writeFileSync(__dirname + "/docs/data/top_bots.json", JSON.stringify(out, null, 1));
