"""Live 1D rule with the safer exit on the 200 biggest coins that have a MEXC USDT perp (stablecoins, wrapped, gold out),
vs the top 100 it uses now. Coins 101-200 also run with double costs (0.2% round trip) for thinner order books.
$1,000 at 1% a trade, profits reinvested, max 5 open, held-back last year vs the earlier years."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from ideas_test import run, sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
X = "x_be1_half2_st"


def main():
    coins, _ = universe(top_n=200, save=False)
    print(len(coins), "coins; deepest market cap rank", max((c.get("rank") or 0) for c in coins))
    fg = fear_greed()
    cache, rows = {}, []
    for k, c in enumerate(coins):
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        dvol = float((df.volume * df.close).tail(30).median()) if "volume" in df else None
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i)
                if not extras_ok(c["symbol"], c["contract"], side, df.dt.iloc[i].normalize(), fg, cache):
                    continue
                res = sim(df, st_dir, i, side, "be1_half2_st")
                if res is None:
                    continue
                g, j, e, risk = res
                rows.append({"s": c["symbol"], "grp": "top100" if k < 100 else "101-200", "t": int(df.time.iloc[i]) + 86400,
                             X: int(df.time.iloc[j]) + 86400, "f1": g - 0.001 * e / risk, "f2": g - 0.002 * e / risk})
    rows.sort(key=lambda r: r["t"])
    for r in rows:
        r["mix"] = r["f1"] if r["grp"] == "top100" else r["f2"]
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    res = []
    tests = [("Top 100 (what runs now)", lambda r: r["grp"] == "top100", "f1"),
             ("Coins 101-200 alone, normal costs", lambda r: r["grp"] == "101-200", "f1"),
             ("Coins 101-200 alone, double costs", lambda r: r["grp"] == "101-200", "f2"),
             ("Top 200, double costs on 101-200", lambda r: True, "mix")]
    for name, f, col in tests:
        for r in rows:
            r["x_" + col] = r[X]
        sub = [r for r in rows if f(r)]
        a, b = run([r for r in sub if r["t"] < cut], col), run([r for r in sub if r["t"] >= cut], col)
        res.append({"test": name, "first": a, "held_back": b}); print(name, "| first:", a, "| held back:", b)
    OUT.mkdir(exist_ok=True)
    (OUT / "top200.json").write_text(json.dumps({"coins": len(coins), "cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "rows": res}, indent=1, default=str))


if __name__ == "__main__":
    main()
