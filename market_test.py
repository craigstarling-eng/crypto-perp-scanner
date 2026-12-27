"""Whole-market trend: share of the top 100 coins closing above their own 200-day average, each day.
Tests it on the Lab's signal data (live 1D rule, and plain 4H) three ways, earlier years vs the held-back last year.
Writes docs/data/breadth.json (the daily series, for the app's Lab switch) and docs/data/market.json (results).
Note: uses today's top 100 for past days, so older readings lean a little bullish."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from scanner.data import klines, universe

APP = Path(__file__).parent / "docs" / "data"
DAY = 86400


def breadth():
    coins, _ = universe(top_n=100, save=False)
    above = {}
    for c in coins:
        try:
            df = klines(c["contract"], "1D", bars=HISTORY["1D"] + 220)
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(df) < 220:
            continue
        ema = df.close.ewm(span=200, adjust=False).mean()
        ok = pd.Series((df.close > ema).astype(float).values, index=(df.time + DAY).astype(int).values)
        ok.iloc[:200] = np.nan
        above[c["symbol"]] = ok
        time.sleep(0.05)
    tab = pd.DataFrame(above)
    pct = (tab.mean(axis=1, skipna=True) * 100).where(tab.count(axis=1) >= 20).dropna()
    return pct.sort_index()


def rows_for(c, cfg):
    pc = lambda v: (v & 1) + ((v >> 1) & 1) + ((v >> 2) & 1) + ((v >> 3) & 1)
    out = []
    for i in range(len(c["t"])):
        if c["cnt"][i] < cfg["need"] or pc(c["tv"][i]) < cfg["tech"]:
            continue
        if cfg["oi"] and c["oi"][i] == 0 or cfg["fu"] and c["fu"][i] == 0 or cfg["fg"] and c["fg"][i] == 0:
            continue
        sc = 10 * c["cnt"][i] + 10 * c["A"][i] + 5 * (c["btc"][i] == 1) + 15 * (c["oi"][i] == 1 and c["fu"][i] == 1 and c["fg"][i] == 1) + 5 * pc(c["tv"][i])
        out.append({"t": c["t"][i], "x": c["t"][i] + c["x_" + cfg["exit"]][i], "R": c["R_" + cfg["exit"]][i] - c["fee"][i],
                    "side": c["side"][i], "sc": sc, "rank": c["rank"][i]})
    if cfg["perDay"]:
        by = {}
        for r in out:
            by.setdefault(r["t"] // DAY, []).append(r)
        keep = set()
        for rs in by.values():
            for r in sorted(rs, key=lambda r: (-r["sc"], r["rank"]))[:cfg["perDay"]]:
                keep.add(id(r))
        out = [r for r in out if id(r) in keep]
    return out


def run(rows, lo, hi, risk_of):
    tr = [r for r in rows if lo <= r["t"] < hi]
    ev = sorted([(r["t"], 1, k) for k, r in enumerate(tr)] + [(r["x"], 0, k) for k, r in enumerate(tr)])
    bal = peak = 1000.0; dd = 0; open_ = set(); stake = {}; n = wins = 0
    for ts, kind, k in ev:
        if kind == 1:
            rk = risk_of(tr[k])
            if len(open_) >= 5 or rk <= 0:
                continue
            stake[k] = bal * rk / 100; open_.add(k); continue
        if k not in open_:
            continue
        open_.discard(k); bal += stake[k] * tr[k]["R"]; n += 1; wins += tr[k]["R"] > 0.05
        peak = max(peak, bal); dd = min(dd, bal / peak - 1)
    return {"end": round(bal), "trades": n, "won": round(100 * wins / n) if n else 0, "drop": round(-dd * 100, 1)}


def main():
    pct = breadth()
    idx, vals = pct.index.values, pct.values
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "breadth.json").write_text(json.dumps({"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"),
                                                  "t": [int(x) for x in idx], "pct": [round(float(v), 1) for v in vals]}, separators=(",", ":")))
    print("breadth days", len(pct), "latest", round(float(vals[-1]), 1))

    def mkt(t):
        j = np.searchsorted(idx, t, side="right") - 1
        return float(vals[j]) if j >= 0 else None

    live = {"1D": dict(need=3, tech=2, oi=1, fu=1, fg=1, exit="safer", perDay=2),
            "4H": dict(need=3, tech=0, oi=0, fu=0, fg=0, exit="targets", perDay=0)}
    res = {}
    lines = ["# Whole-market trend test", "", "Share of the top 100 coins above their own 200-day average. $1,000 at 1% a trade, max 5 open.", ""]
    for tf in ("1D", "4H"):
        d = json.loads((APP / f"lab_{tf.lower()}.json").read_text())
        cut = d["meta"]["cut"]
        rows = rows_for(d["cols"], live[tf])
        for r in rows:
            r["m"] = mkt(r["t"])
        def with_trend(r, lo, hi):
            if r["m"] is None:
                return True
            return r["m"] >= hi if r["side"] > 0 else r["m"] <= lo
        variants = {
            "Now (no market trend)": lambda r: 1,
            "Longs only above 50%, shorts only below": lambda r: 1 if with_trend(r, 50, 50) else 0,
            "Longs only above 60%, shorts only below 40%": lambda r: 1 if with_trend(r, 40, 60) else 0,
            "1.5% with the trend, 0.5% against (50% line)": lambda r: 1.5 if with_trend(r, 50, 50) else 0.5,
        }
        res[tf] = {}
        lines += [f"## {tf}", "", "| Version | Earlier years | Last year |", "|---|---|---|"]
        for name, f in variants.items():
            a, b = run(rows, 0, cut, f), run(rows, cut, 9e10, f)
            res[tf][name] = {"earlier": a, "last": b}
            lines.append(f"| {name} | ${a['end']:,} ({a['trades']} trades, drop {a['drop']}%) | ${b['end']:,} ({b['trades']} trades, drop {b['drop']}%) |")
            print(tf, name, a, b)
        lines.append("")
    (APP / "market.json").write_text(json.dumps(res, indent=1))
    Path("backtest").mkdir(exist_ok=True)
    Path("backtest/market.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
