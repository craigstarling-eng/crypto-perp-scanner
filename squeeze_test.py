"""Squeeze before a breakout (his ask 31 Dec, "Run the test"). Test only, nothing goes live.
Binance USDT perps from Jan 2020, every coin while in that month's top 100 by volume (dead coins included), daily candles.
Signs, as of each day's close:
  tight  - Bollinger band width (20 days, 2 sd) at its lowest in 180 days
  quiet  - 10-day average volume under 70% of the 60-day average
  oi     - open interest up 10%+ over 7 days while price moved less than 5% (open interest data only from about Dec 2021)
  lean   - funding over the last 3 days: longs paying more than 0.02% a payment, or shorts paying
Outcomes in the next 7 days: a close outside the 20-day high/low ("broke out"), and a 15%+ move at any close ("big move").
Baseline: every coin-day in the top 100. Direction checks: funding lean taken the opposite way to the crowd, and price drift.
Trades: follow the first close out of the range (enter next open) or take the funding call (enter next open); stop 1.5x
the 14-day average range, out after 7 days; 0.2% fees and slippage; 1% risk, from $1,000."""
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

import os

import long_data as L

OUT = Path(__file__).parent / "research" / "long"
FEE = 0.002
TF = os.environ.get("SQ_TF", "1D")                     # 1D, 8H or 12H (his ask: 8H/12H too, Binance only)
STEP = {"1D": 86400, "12H": 43200, "8H": 28800, "1H": 3600}[TF]
BPD = 86400 // STEP                                     # candles per day; windows below stay in days
HOLD_D = int(os.environ.get("SQ_DAYS", "1" if TF == "1H" else "7"))   # breakout window and trade hold, in days (1H: 1 day)


def daily(sym):
    k = L.kl_from(L.series_keys("klines", sym, TF.lower()))
    k = k[k["time"] + STEP <= time.time()]
    if len(k):
        k = k[k["time"] >= k["time"].iloc[0] + 7 * 86400]
    return k.reset_index(drop=True)


def funding_daily(sym):
    fr = [x for x in L.fetch_many(L.series_keys("fundingRate", sym)) if x is not None and len(x)]
    if not fr:
        return pd.Series(dtype=float)
    f = pd.concat([x.iloc[:, [0, 2]].set_axis(["t", "r"], axis=1) for x in fr]).astype(float)
    t = (f["t"] // 1000 // STEP * STEP).astype(np.int64)
    return f.groupby(t)["r"].mean()


def features(k, fu):
    c, h, l, v = k.close, k.high, k.low, k.volume
    sma, sd = c.rolling(20).mean(), c.rolling(20).std()
    bbw = 4 * sd / sma
    f = pd.DataFrame({"time": k.time})
    f["tight"] = bbw <= bbw.shift(1).rolling(180 * BPD, min_periods=180 * BPD).min()
    f["quiet"] = v.rolling(10 * BPD).mean() < 0.7 * v.rolling(60 * BPD).mean()
    f["drift7"] = c / c.shift(7 * BPD) - 1
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    f["atr"] = tr.rolling(14).mean()
    f["hi20"], f["lo20"] = h.rolling(20).max(), l.rolling(20).min()
    fd = fu.reindex(k.time.values).values if len(fu) else np.full(len(k), np.nan)
    f["fund3"] = pd.Series(fd).ffill(limit=BPD).rolling(3 * BPD, min_periods=2).mean().values
    n = len(k); C = c.values; H7 = HOLD_D * BPD
    brk, bdir, big = np.zeros(n, bool), np.zeros(n), np.zeros(n, bool)
    for i in range(n - H7):
        hi, lo = f.hi20.iat[i], f.lo20.iat[i]
        for j in range(i + 1, i + H7 + 1):
            if C[j] > hi or C[j] < lo:
                brk[i], bdir[i] = True, 1 if C[j] > hi else -1
                break
        big[i] = np.max(np.abs(C[i + 1:i + H7 + 1] / C[i] - 1)) >= 0.15
    f["brk"], f["bdir"], f["big"] = brk, bdir, big
    f["valid"] = np.arange(n) < n - H7
    return f


def trade(k, i_entry, side, atr, hold=None):
    hold = hold or HOLD_D * BPD
    o, h, l, c = k.open.values, k.high.values, k.low.values, k.close.values
    if i_entry >= len(k) or not atr or atr != atr:
        return None
    e = o[i_entry]; sd = 1.5 * atr / e
    if sd <= 0:
        return None
    stop = e * (1 - sd) if side > 0 else e * (1 + sd)
    x = None
    for j in range(i_entry, min(i_entry + hold, len(k))):
        if side > 0 and l[j] <= stop:
            x = min(stop, o[j]); break
        if side < 0 and h[j] >= stop:
            x = max(stop, o[j]); break
    if x is None:
        x = c[min(i_entry + hold - 1, len(k) - 1)]
    return (side * (x / e - 1) - FEE) * (0.01 / sd)


def summ(rs):
    rs = [float(r) for r in rs if r is not None and np.isfinite(r)]
    if not rs:
        return {"n": 0}
    eq, pk, dd = 1000.0, 1000.0, 0.0
    for r in rs:
        eq *= 1 + r; pk = max(pk, eq); dd = max(dd, 1 - eq / pk)
    return {"n": len(rs), "win": round(100 * np.mean([r > 0 for r in rs])), "avg": round(100 * float(np.mean(rs)), 3), "end": round(eq), "dd": round(100 * dd, 1)}


def rate(df):
    if not len(df):
        return {"n": 0}
    return {"n": int(len(df)), "broke": round(100 * df.brk.mean(), 1), "big": round(100 * df.big.mean(), 1),
            "up_share": round(100 * (df.bdir[df.brk] > 0).mean(), 1) if df.brk.any() else None}


def main():
    t0 = time.time()
    top = json.loads((OUT / "top100_by_month.json").read_text())
    by = {}
    for m, d in top.items():
        for s in d:
            by.setdefault(s, set()).add(m)
    rows, trades = [], []
    for k_i, (sym, ms) in enumerate(sorted(by.items())):
        if L.SKIP.match(sym):
            continue
        try:
            one_coin(sym, ms, rows, trades)
        except Exception as e:
            print("coin fail", sym, e, flush=True)
        if k_i % 25 == 0:
            L.progress(f"squeeze test {TF}: {k_i}/{len(by)} coins, {sum(x['kind']=='squeeze' for x in rows)} squeezes, {int(time.time()-t0)}s")
    finish(rows, trades)


def one_coin(sym, ms, rows, trades):
    if True:
        k = daily(sym)
        if len(k) < 260 * BPD:
            return
        f = features(k, funding_daily(sym))
        f["month"] = pd.to_datetime(f.time, unit="s", utc=True).dt.strftime("%Y-%m")
        f["in"] = f.month.isin(ms) & f.valid
        f["i"] = np.arange(len(f))
        sq = f[f["in"] & f.tight]
        # open interest on squeeze days only (today and 7 days back)
        days = {}
        for t in sq.time:
            for b in (0, 7):
                days[pd.Timestamp(t - b * 86400, unit="s").strftime("%Y-%m-%d")] = None
        avail = {}
        for x in (L.listing(f"data/futures/um/daily/metrics/{sym}/") if len(sq) else []):
            m_ = re.search(r"(\d{4}-\d{2}-\d{2})\.zip$", x)
            if m_:
                avail[m_.group(1)] = x
        keys = [avail[d] for d in days if d in avail]
        oi = {}
        for key, m in zip(keys, L.fetch_many(keys)):
            if m is not None and len(m) and "sum_open_interest_value" in m.columns:
                v = pd.to_numeric(m["sum_open_interest_value"], errors="coerce").dropna()
                if len(v):
                    oi[re.search(r"(\d{4}-\d{2}-\d{2})\.zip$", key).group(1)] = float(v.iloc[-1])
        last_ev = -1e18
        base = f[f["in"]].sample(frac=0.25 if BPD <= 3 else 0.75 / BPD, random_state=1) if f["in"].sum() > 0 else f.iloc[:0]
        for _, r in base.iterrows():
            rows.append({"t": int(r.time), "kind": "base", "brk": bool(r.brk), "big": bool(r.big), "bdir": r.bdir,
                         "tight": False, "quiet": bool(r.quiet), "oi": None, "fund3": r.fund3, "drift7": r.drift7})
            if r.brk and int(r.time) - last_ev >= 10 * 86400:
                j = int(r.i) + 1
                while j < len(f) - 1 and not (k.close.iat[j] > r.hi20 or k.close.iat[j] < r.lo20):
                    j += 1
                trades.append({"t": int(r.time), "kind": "base_follow", "r": trade(k, j + 1, int(r.bdir), r.atr)})
                last_ev = int(r.time)
        last_ev = -1e18
        for _, r in sq.iterrows():
            if int(r.time) - last_ev < 10 * 86400:
                continue
            last_ev = int(r.time)
            d0, d7 = pd.Timestamp(r.time, unit="s").strftime("%Y-%m-%d"), pd.Timestamp(r.time - 7 * 86400, unit="s").strftime("%Y-%m-%d")
            oiu = None
            if d0 in oi and d7 in oi and oi[d7] > 0:
                oiu = bool(oi[d0] / oi[d7] - 1 >= 0.10 and abs(r.drift7) < 0.05)
            ev = {"t": int(r.time), "sym": sym, "kind": "squeeze", "brk": bool(r.brk), "big": bool(r.big), "bdir": r.bdir,
                  "tight": True, "quiet": bool(r.quiet), "oi": oiu, "fund3": None if r.fund3 != r.fund3 else float(r.fund3), "drift7": float(r.drift7)}
            rows.append(ev)
            i = int(r.i)
            if r.brk:
                j = i + 1
                while j < len(f) - 1 and not (k.close.iat[j] > r.hi20 or k.close.iat[j] < r.lo20):
                    j += 1
                trades.append({"t": int(r.time), "kind": "sq_follow", "quiet": bool(r.quiet), "oi": oiu, "r": trade(k, j + 1, int(r.bdir), r.atr)})
            if ev["fund3"] is not None and (ev["fund3"] > 0.0002 or ev["fund3"] < 0):
                trades.append({"t": int(r.time), "kind": "sq_fund", "r": trade(k, i + 1, -1 if ev["fund3"] > 0 else 1, r.atr)})
            trades.append({"t": int(r.time), "kind": "sq_drift", "r": trade(k, i + 1, 1 if r.drift7 > 0 else -1, r.atr)})


def finish(rows, trades):
    # keep the raw events first, so the summary can be redone without pulling the data again
    Path("/tmp", f"squeeze_raw_{TF.lower()}.json").write_text(json.dumps({"rows": rows, "trades": trades}, default=float, separators=(",", ":")))
    df = pd.DataFrame(rows)
    sqd, bs = df[df.kind == "squeeze"], df[df.kind == "base"]
    res = {"made": int(time.time()), "baseline": rate(bs), "squeeze": rate(sqd),
           "squeeze+quiet": rate(sqd[sqd.quiet]), "squeeze+oi_building": rate(sqd[sqd.oi == True]),
           "squeeze+quiet+oi": rate(sqd[sqd.quiet & (sqd.oi == True)]), "squeeze_with_oi_data": int(sqd.oi.notna().sum())}
    fl = sqd[sqd.brk & sqd.fund3.notna()]
    lean_long, lean_short = fl[fl.fund3 > 0.0002], fl[fl.fund3 < 0]
    res["dir_funding"] = {"longs_crowded_n": int(len(lean_long)), "longs_crowded_broke_down_%": round(100 * (lean_long.bdir < 0).mean(), 1) if len(lean_long) else None,
                          "shorts_crowded_n": int(len(lean_short)), "shorts_crowded_broke_up_%": round(100 * (lean_short.bdir > 0).mean(), 1) if len(lean_short) else None}
    dr = sqd[sqd.brk]
    res["dir_drift"] = {"n": int(len(dr)), "broke_same_way_as_drift_%": round(100 * (np.sign(dr.drift7) == dr.bdir).mean(), 1) if len(dr) else None}
    td = pd.DataFrame(trades).sort_values("t")
    for kind in ("sq_follow", "base_follow", "sq_fund", "sq_drift"):
        res["trade_" + kind] = summ(td[td.kind == kind].r.tolist())
    sf = td[td.kind == "sq_follow"]
    res["trade_sq_follow_quiet"] = summ(sf[sf.quiet == True].r.tolist())
    res["trade_sq_follow_oi"] = summ(sf[sf.oi == True].r.tolist())
    yrs = {}
    for kind in ("sq_follow", "base_follow"):
        for y, g in td[td.kind == kind].groupby(pd.to_datetime(td[td.kind == kind].t, unit="s").dt.year):
            yrs.setdefault(str(y), {})[kind] = summ(g.r.tolist())
    res["years"] = yrs
    sy = {}
    for y, g in sqd.groupby(pd.to_datetime(sqd.t, unit="s").dt.year):
        sy[str(y)] = rate(g)
    res["squeeze_years"] = sy
    res["tf"] = TF; res["hold_days"] = HOLD_D
    (OUT / ("squeeze_test.json" if TF == "1D" else f"squeeze_test_{TF.lower()}.json")).write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))
    L.progress(f"squeeze test done: {len(sqd)} squeezes")


if __name__ == "__main__":
    main()
