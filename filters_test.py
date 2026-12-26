"""Tests four extra filters on the 1D 3-of-5 signals: ADX trend, Fear & Greed, funding rate, open interest change.
Same entries, stops and exits as backtest.py. A filter only removes trades, so we compare the kept trades
against the baseline over the same dates (funding and OI only have short free history)."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, simulate, stats
from scanner.data import klines, universe
from scanner.extras import fear_greed, funding_history, open_interest_history
from scanner.indicators import adx
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
TF = "1D"


def main():
    coins, _ = universe()
    try:
        fg = fear_greed()
    except Exception as e:
        print("fear greed failed", e)
        fg = pd.Series(dtype=float)
    trades, cover = [], {"funding": 0, "oi": 0}
    for c in coins:
        try:
            raw = klines(c["contract"], TF, bars=HISTORY[TF])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 150:
            continue
        df = compute(raw)
        df["adx"] = adx(df)
        try:
            fund = funding_history(c["contract"])
        except Exception as e:
            print("funding fail", c["symbol"], e)
            fund = pd.Series(dtype=float)
        try:
            oi = open_interest_history(c["symbol"])
        except Exception:
            oi = pd.Series(dtype=float)
        cover["funding"] += int(len(fund) > 0)
        cover["oi"] += int(len(oi) > 0)
        print(c["symbol"], "funding", len(fund), fund.index.min() if len(fund) else "-", "oi", len(oi), oi.index.min() if len(oi) else "-")
        for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
            for i in np.flatnonzero(df[col].values):
                r = simulate(df, int(i), side)
                if not r:
                    continue
                row = df.iloc[i]
                close_t = row["dt"] + pd.Timedelta(days=1)  # candle close
                day = row["dt"].normalize()
                f3 = fund[(fund.index <= close_t) & (fund.index > close_t - pd.Timedelta(days=1))] if len(fund) else []
                oi_now = oi.get(day) if len(oi) else None
                oi_prev = oi.get(day - pd.Timedelta(days=3)) if len(oi) else None
                trades.append({
                    "symbol": c["symbol"], "side": side, "time": row["dt"], **r,
                    "adx": row["adx"], "fg": fg.get(day) if len(fg) else None,
                    "funding": float(np.mean(f3)) if len(f3) else None,
                    "oi_chg": (oi_now / oi_prev - 1) * 100 if oi_now and oi_prev else None,
                })
        time.sleep(0.2)
    t = pd.DataFrame(trades)
    t.to_csv(OUT / "filter_trades.csv", index=False)
    L = t.side == "LONG"

    def fg_ok(x, lo, hi):  # longs need fg <= hi, shorts need fg >= lo
        return np.where(x.side == "LONG", x.fg <= hi, x.fg >= lo)

    def fund_ok(x, th):  # skip longs when funding very positive, shorts when very negative
        return np.where(x.side == "LONG", x.funding <= th, x.funding >= -th)

    tests = [
        ("ADX >= 20", None, lambda x: x.adx >= 20),
        ("ADX >= 25", None, lambda x: x.adx >= 25),
        ("Fear&Greed not extreme against (long<=75, short>=25)", "fg", lambda x: fg_ok(x, 25, 75)),
        ("Fear&Greed strict (long<=50, short>=50)", "fg", lambda x: fg_ok(x, 50, 50)),
        ("Funding not crowded (|rate| 0.03%/8h)", "funding", lambda x: fund_ok(x, 0.0003)),
        ("Funding not crowded (|rate| 0.01%/8h)", "funding", lambda x: fund_ok(x, 0.0001)),
        ("Open interest rising over 3 days", "oi_chg", lambda x: x.oi_chg > 0),
    ]
    rows = [{"filter": "Baseline (all 1D 3-of-5)", "period": f"{t.time.min():%Y-%m-%d} on", **stats(t, "split")}]
    results = {}
    for name, need, fn in tests:
        sub = t if need is None else t[t[need].notna()]
        if len(sub) < 30:
            rows.append({"filter": name, "period": "not enough data", "trades": len(sub)})
            continue
        base = stats(sub, "split")
        kept = sub[np.asarray(fn(sub), dtype=bool)]
        k = stats(kept, "split")
        period = f"{sub.time.min():%Y-%m-%d} on"
        if need is not None:
            rows.append({"filter": f"  baseline, same dates as below", "period": period, **base})
        rows.append({"filter": name, "period": period, **k})
        results[name] = {"base": base, "kept": k, "period": period,
                         "better": bool(k.get("trades", 0) >= 20 and k["avgR"] > base["avgR"] and k["maxDD_R"] >= base["maxDD_R"])}
    keepers = [n for n, v in results.items() if v["better"]]
    # combined: one best variant per family
    fam = {}
    for n in keepers:
        key = n.split(" ")[0]
        if key not in fam or results[n]["kept"]["avgR"] > results[fam[key]]["kept"]["avgR"]:
            fam[key] = n
    combo = list(fam.values())
    if len(combo) > 1:
        fns = {n: f for n, _, f in tests}
        needs = {n: nd for n, nd, _ in tests}
        sub = t.copy()
        for n in combo:
            if needs[n]:
                sub = sub[sub[needs[n]].notna()]
        base = stats(sub, "split")
        mask = np.ones(len(sub), dtype=bool)
        for n in combo:
            mask &= np.asarray(fns[n](sub), dtype=bool)
        k = stats(sub[mask], "split")
        rows.append({"filter": "  baseline, same dates as below", "period": f"{sub.time.min():%Y-%m-%d} on", **base})
        rows.append({"filter": "Combined: " + " + ".join(combo), "period": f"{sub.time.min():%Y-%m-%d} on", **k})
        results["combined"] = {"names": combo, "base": base, "kept": k}
    md = ["# Extra filters on 1D 3-of-5 signals", "",
          f"Coins with funding history: {cover['funding']}, with open interest history: {cover['oi']}.",
          "Split exit (half at 2R, rest at 3R), 0.1% costs. A filter counts as better only if avg R goes up",
          "and the worst drawdown doesn't get deeper, on the same dates.", "",
          pd.DataFrame(rows).to_markdown(index=False), "", f"Better: {', '.join(keepers) or 'none'}"]
    (OUT / "filters.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "filters.json").write_text(json.dumps({"rows": rows, "keepers": keepers, "cover": cover}, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
