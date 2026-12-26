"""Round 3: the round 2 keepers together, and top 30 vs coins ranked 31-100. 1D, last year held back."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import CANDIDATES, make_sim, trades_for
from scanner.data import klines, universe
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
KEEP = ["Supertrend", "OBV", "Ichimoku cloud", "Range breakout on volume"]
VARIANTS = {
    "Plain 3 of 5": [],
    "Supertrend": ["Supertrend"], "OBV": ["OBV"], "Ichimoku": ["Ichimoku cloud"], "Breakout": ["Range breakout on volume"],
    "Supertrend + OBV": ["Supertrend", "OBV"], "Ichimoku + OBV": ["Ichimoku cloud", "OBV"],
    "Supertrend + Ichimoku + OBV": ["Supertrend", "Ichimoku cloud", "OBV"],
    "Any 2 of the 4": "any2",
}


def main():
    coins, skipped = universe(top_n=100)
    print(len(coins), "coins; skipped", skipped)
    data = {}
    for k, c in enumerate(coins):
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) >= 250:
            df = compute(raw)
            data[c["symbol"]] = ("top30" if k < 30 else "31-100", df, make_sim(df),
                                 {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in KEEP})
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    rows, out = [], {}
    for cohort in ("top100", "top30", "31-100"):
        base = None
        for vname, need in VARIANTS.items():
            tr = []
            for sym, (coh, df, sim, cand) in data.items():
                if cohort != "top100" and coh != cohort:
                    continue
                warm = pd.Series(range(len(df)), index=df.index) >= 200
                L, S = df.fresh_long & warm, df.fresh_short & warm
                if need == "any2":
                    cl = sum(cand[n][0].astype(int) for n in KEEP) >= 2
                    cs = sum(cand[n][1].astype(int) for n in KEEP) >= 2
                    L, S = L & cl, S & cs
                else:
                    for n in need:
                        L, S = L & cand[n][0], S & cand[n][1]
                tr += trades_for(df, sim, L, S, sym)
            t = pd.DataFrame(tr)
            i_s = stats(t[t.time < cut], "split") if len(t) else {"trades": 0}
            o_s = stats(t[t.time >= cut], "split") if len(t) else {"trades": 0}
            if base is None:
                base = (i_s, o_s)
            ok = bool(o_s.get("trades", 0) >= 20 and vname != "Plain 3 of 5"
                      and i_s.get("avgR", -9) > base[0]["avgR"] and o_s.get("avgR", -9) > base[1]["avgR"])
            rows.append({"coins": cohort, "rule": vname, "IS trades": i_s.get("trades"), "IS avgR": i_s.get("avgR"),
                         "IS DD": i_s.get("maxDD_R"), "OOS trades": o_s.get("trades"), "OOS avgR": o_s.get("avgR"),
                         "OOS DD": o_s.get("maxDD_R"), "OOS win%": o_s.get("win%"), "beats plain": "yes" if ok else ""})
            print(rows[-1])
    n30 = sum(1 for v in data.values() if v[0] == "top30")
    md = ["# Round 3: keepers together, top 30 vs 31-100 (1D)", "",
          f"In-sample before {pd.Timestamp(cut, unit='s'):%Y-%m-%d}, out-of-sample after. {n30} top-30 coins, {len(data) - n30} coins ranked 31-100 with a MEXC perp.",
          "Every rule takes the plain 3-of-5 signals and keeps only those the listed filters agree with.", "",
          pd.DataFrame(rows).to_markdown(index=False)]
    (OUT / "combos.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "combos.json").write_text(json.dumps({"rows": rows, "cut": f"{pd.Timestamp(cut, unit='s'):%Y-%m-%d}"}, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
