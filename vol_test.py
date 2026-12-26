"""Volume spikes on the live 1D rule with the safer exit (stop to entry once up the risk, half at TP1, rest on
Supertrend flip). Spike = signal-day volume divided by its 20-day average. Tested as a must-have and as a skip.
$1,000 at 1% a trade, profits reinvested, max 5 open, judged on the held-back last year."""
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
COL = "be1_half2_st|0.001"


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    cache, rows = {}, []
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        ratio = (df.volume / df.volume.shift(1).rolling(20).mean()).values
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i)
                if not extras_ok(c["symbol"], c["contract"], side, df.dt.iloc[i].normalize(), fg, cache):
                    continue
                res = sim(df, st_dir, i, side, "be1_half2_st")
                if res is None:
                    continue
                g, j, e, risk = res
                rows.append({"s": c["symbol"], "side": side, "t": int(df.time.iloc[i]) + 86400,
                             "x_be1_half2_st": int(df.time.iloc[j]) + 86400, COL: g - 0.001 * e / risk,
                             "vr": float(ratio[i]) if np.isfinite(ratio[i]) else None})
    rows.sort(key=lambda r: r["t"])
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    IS, OOS = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
    vr = [r["vr"] for r in rows if r["vr"] is not None]
    print("volume ratio on signal day: median", round(float(np.median(vr)), 2), "| share >=2x", round(np.mean(np.array(vr) >= 2) * 100), "%")
    res = []
    tests = [("Live rule with the safer exit", lambda r: True)]
    for k in (1.5, 2, 3):
        tests.append((f"Only when volume is at least {k:g}x its 20-day average", lambda r, k=k: r["vr"] is not None and r["vr"] >= k))
    for k in (3, 5):
        tests.append((f"Skip when volume is {k:g}x or more", lambda r, k=k: r["vr"] is None or r["vr"] < k))
    for name, f in tests:
        a, b = run([r for r in IS if f(r)], COL), run([r for r in OOS if f(r)], COL)
        res.append({"test": name, "first": a, "held_back": b})
        print(name, "| first:", a, "| held back:", b)
    OUT.mkdir(exist_ok=True)
    (OUT / "volume.json").write_text(json.dumps({"cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "rows": res}, indent=1, default=str))


if __name__ == "__main__":
    main()
