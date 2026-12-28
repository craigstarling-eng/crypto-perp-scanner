"""Six extra factors on the live 1D rule with the safer exit, his ask 28 Dec ("Test all 6").
$1,000 at 1% a trade, profits reinvested, max 5 open, earlier years vs the held-back last year.
1 volatility regime (ATR% percentile vs the coin's own last 200 days), 2 BTC dominance (proxy: BTC vs an
equal-weight basket of the top 100, 30-day change), 3 perp premium vs index price (MEXC index klines),
4 skip weekend entries, 5 size by volatility, 6 cap on total open position size."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from backtest import HISTORY
from ideas_test import sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
COL = "be1_half2_st|0.001"


def index_klines(contract, bars):
    """MEXC perp index price, daily. Returns a Series of closes by day, or None if MEXC doesn't serve it."""
    try:
        import time
        end = int(time.time()); start = end - bars * 86400
        r = requests.get(f"https://contract.mexc.com/api/v1/contract/kline/index_price/{contract}",
                         params={"interval": "Day1", "start": start, "end": end}, timeout=20).json()
        d = r.get("data") or {}
        if not d.get("time"):
            return None
        return pd.Series(d["close"], index=pd.to_datetime(d["time"], unit="s", utc=True).normalize()).astype(float)
    except Exception as e:
        print("index warn", contract, e); return None


def run(trades, risk_fn=lambda t: 1.0, cap=None):
    ev = []
    for k, t in enumerate(trades):
        ev += [(t["t"], 1, k), (t["x"], 0, k)]
    ev.sort(key=lambda z: (z[0], z[1]))
    bal = peak = 1000.0; dd = 0.0; stake = {}; size = {}; open_ = set(); taken = []
    for ts, kind, k in ev:
        if kind:
            if len(open_) >= C.MAX_OPEN:
                continue
            st = bal * risk_fn(trades[k]) / 100; sz = st / trades[k]["stop_pct"]
            if cap and sum(size[j] for j in open_) + sz > cap * bal:
                continue
            stake[k] = st; size[k] = sz; open_.add(k); taken.append(k); continue
        if k in open_:
            bal += stake[k] * trades[k]["R"]; open_.discard(k); peak = max(peak, bal); dd = min(dd, bal / peak - 1)
    rs = [trades[k]["R"] for k in taken]; n = len(rs)
    return {"trades": n, "win%": round(100 * sum(r > 0.05 for r in rs) / n, 1) if n else None,
            "end": round(bal), "profit": round(bal - 1000), "pct": round((bal / 1000 - 1) * 100, 1), "worst_drop%": round(dd * 100, 1)}


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    frames, closes = {}, {}
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = compute(raw); frames[c["symbol"]] = (c, df)
        closes[c["symbol"]] = pd.Series(df.close.values, index=pd.DatetimeIndex(df.dt.dt.normalize()))
    px = pd.DataFrame(closes).sort_index()
    rets = px.pct_change(fill_method=None)
    alts = rets.drop(columns=[x for x in ("BTC",) if x in rets.columns]).mean(axis=1)
    rel = (1 + rets["BTC"].fillna(0)).cumprod() / (1 + alts.fillna(0)).cumprod()
    dom_up = (rel / rel.shift(30) - 1) > 0          # BTC beating the basket over 30 days = dominance rising (proxy)
    prem_ok_cnt = 0; idx_cache = {}
    cache, rows = {}, []
    for sym, (c, df) in frames.items():
        atrp = (df.atr / df.close)
        pctile = atrp.rolling(200, min_periods=100).apply(lambda w: (w[:-1] < w[-1]).mean() if len(w) > 1 else np.nan, raw=True).values
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        if not (L.any() or S.any()):
            continue
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        if sym not in idx_cache:
            idx_cache[sym] = index_klines(c["contract"], HISTORY["1D"])
        idx = idx_cache[sym]
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i); day = df.dt.iloc[i].normalize()
                if not extras_ok(sym, c["contract"], side, day, fg, cache):
                    continue
                res = sim(df, st_dir, i, side, "be1_half2_st")
                if res is None:
                    continue
                g, j, e, risk = res
                prem = None
                if idx is not None and day in idx.index and idx[day] > 0:
                    prem = float(df.close.iloc[i] / idx[day] - 1) * 100; prem_ok_cnt += 1
                t_in = int(df.time.iloc[i]) + 86400
                rows.append({"s": sym, "side": side, "t": t_in, "x": int(df.time.iloc[j]) + 86400, "R": g - 0.001 * e / risk,
                             "stop_pct": risk / e, "atrp": float(atrp.iloc[i]), "pctile": float(pctile[i]) if np.isfinite(pctile[i]) else None,
                             "dom_up": bool(dom_up.get(day, False)) if day in dom_up.index else None, "prem": prem,
                             "wkday": pd.Timestamp(t_in, unit="s").weekday()})
    rows.sort(key=lambda r: r["t"])
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    IS, OOS = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
    med_atr = float(np.median([r["atrp"] for r in IS])) if IS else 0.05
    print("signals", len(rows), "| with premium data", prem_ok_cnt, "| median ATR% of price", round(med_atr * 100, 2))
    out = []

    def test(group, name, f=lambda r: True, risk_fn=lambda t: 1.0, cap=None, note=""):
        a, b = run([r for r in IS if f(r)], risk_fn, cap), run([r for r in OOS if f(r)], risk_fn, cap)
        out.append({"group": group, "test": name, "earlier": a, "last_year": b, "note": note})
        print(f"[{group}] {name} | earlier: {a} | last year: {b}")

    test("base", "Live rule with the safer exit")
    # 1 volatility regime
    for lo, hi in ((0.1, 1.0), (0.2, 1.0), (0.0, 0.9), (0.0, 0.8), (0.2, 0.8)):
        test("1 volatility", f"Only when ATR is between the {int(lo*100)}th and {int(hi*100)}th percentile of the coin's last 200 days",
             lambda r, lo=lo, hi=hi: r["pctile"] is None or lo <= r["pctile"] <= hi)
    # 2 BTC dominance (proxy)
    test("2 dominance", "Longs only while dominance is falling, shorts only while it's rising",
         lambda r: r["dom_up"] is None or (r["side"] == "LONG") != r["dom_up"])
    test("2 dominance", "Skip alt longs while dominance is rising", lambda r: not (r["dom_up"] and r["side"] == "LONG" and r["s"] not in ("BTC", "ETH")))
    test("2 dominance", "BTC and ETH only while dominance is rising, everything while it's falling",
         lambda r: r["dom_up"] is not True or r["s"] in ("BTC", "ETH"))
    # 3 perp premium
    n_prem = sum(r["prem"] is not None for r in rows)
    if n_prem >= 100:
        for k in (0.1, 0.2, 0.5):
            test("3 premium", f"Skip when the perp trades more than {k}% away from spot in the trade's direction",
                 lambda r, k=k: r["prem"] is None or (r["prem"] < k if r["side"] == "LONG" else r["prem"] > -k))
    else:
        out.append({"group": "3 premium", "test": "Perp premium vs spot", "earlier": None, "last_year": None,
                    "note": f"Couldn't test: MEXC's free index price history only covered {n_prem} of {len(rows)} signals."})
        print("premium: not enough data", n_prem)
    # 4 weekends
    test("4 weekends", "Skip entries on Saturday and Sunday (UTC)", lambda r: r["wkday"] < 5)
    test("4 weekends", "Only weekend entries (for comparison)", lambda r: r["wkday"] >= 5)
    # 5 size by volatility
    for lo, hi in ((0.5, 1.5), (0.5, 2.0), (0.75, 1.25)):
        test("5 vol sizing", f"Risk scaled by calm vs jumpy coin ({lo}x to {hi}x of 1%)",
             risk_fn=lambda t, lo=lo, hi=hi: float(np.clip(med_atr / max(t["atrp"], 1e-9), lo, hi)))
    # 6 exposure cap
    for k in (2, 3, 5, 10):
        test("6 exposure cap", f"Total open position size capped at {k}x the balance", cap=k)
    OUT.mkdir(exist_ok=True)
    (OUT / "factors.json").write_text(json.dumps({"cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "median_atr_pct": med_atr * 100,
                                                  "premium_signals": n_prem, "signals": len(rows), "rows": out}, indent=1, default=str))


if __name__ == "__main__":
    main()
