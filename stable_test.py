"""Stablecoin money flow: total stablecoin supply (DefiLlama, free) growing = fresh money coming into crypto,
shrinking = money leaving. Tested as a filter on the Lab's signal data, earlier years vs the held-back last year.
Writes docs/data/stables.json (daily 7 and 30 day supply change, for the app's Lab switch) and docs/data/stables_test.json."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from market_test import rows_for, run

APP = Path(__file__).parent / "docs" / "data"
DAY = 86400


def supply():
    r = requests.get("https://stablecoins.llama.fi/stablecoincharts/all", timeout=60)
    r.raise_for_status()
    rows = r.json()
    s = pd.Series({int(x["date"]): float((x.get("totalCirculatingUSD") or {}).get("peggedUSD") or 0) for x in rows})
    s = s[s > 0].sort_index()
    s.index = (s.index // DAY) * DAY + DAY          # usable from the end of that day
    return s[~s.index.duplicated(keep="last")]


def main():
    s = supply()
    ch7 = (s / s.shift(7) - 1) * 100
    ch30 = (s / s.shift(30) - 1) * 100
    APP.mkdir(parents=True, exist_ok=True)
    ok = ch30.dropna().index
    (APP / "stables.json").write_text(json.dumps({"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"),
        "t": [int(x) for x in ok], "c7": [round(float(ch7[x]), 2) for x in ok], "c30": [round(float(ch30[x]), 2) for x in ok],
        "usd_bn": round(float(s.iloc[-1]) / 1e9, 1)}, separators=(",", ":")))
    print("days", len(ok), "supply $bn", round(float(s.iloc[-1]) / 1e9, 1), "7d", round(float(ch7.iloc[-1]), 2), "30d", round(float(ch30.iloc[-1]), 2))
    idx = np.array(ok, dtype=np.int64)
    a7, a30 = ch7[ok].values, ch30[ok].values

    def at(t, arr):
        j = np.searchsorted(idx, t, side="right") - 1
        return float(arr[j]) if j >= 0 else None

    live = {"1D": dict(need=3, tech=2, oi=1, fu=1, fg=1, exit="safer", perDay=2),
            "4H": dict(need=3, tech=0, oi=0, fu=0, fg=0, exit="targets", perDay=0)}
    res, lines = {}, ["# Stablecoin money flow test", "", "Total stablecoin supply from DefiLlama. $1,000 at 1% a trade, max 5 open.", ""]
    for tf in ("1D", "4H"):
        d = json.loads((APP / f"lab_{tf.lower()}.json").read_text())
        cut = d["meta"]["cut"]
        rows = rows_for(d["cols"], live[tf])
        for r in rows:
            r["c7"], r["c30"] = at(r["t"], a7), at(r["t"], a30)
        def agree(r, k, band=0.0):
            v = r[k]
            if v is None:
                return True
            return v > band if r["side"] > 0 else v < -band
        variants = {
            "Now (no stablecoin filter)": lambda r: 1,
            "Longs only while 30-day supply grows, shorts only while it shrinks": lambda r: 1 if agree(r, "c30") else 0,
            "Same on 7-day supply": lambda r: 1 if agree(r, "c7") else 0,
            "Skip longs after a 7-day drop over 1%, shorts after a 7-day rise over 1%":
                lambda r: 0 if r["c7"] is not None and ((r["side"] > 0 and r["c7"] < -1) or (r["side"] < 0 and r["c7"] > 1)) else 1,
            "1.5% when 30-day flow agrees, 0.5% when not": lambda r: 1.5 if agree(r, "c30") else 0.5,
        }
        res[tf] = {}
        lines += [f"## {tf}", "", "| Version | Earlier years | Last year |", "|---|---|---|"]
        for name, f in variants.items():
            a, b = run(rows, 0, cut, f), run(rows, cut, 9e10, f)
            res[tf][name] = {"earlier": a, "last": b}
            lines.append(f"| {name} | ${a['end']:,} ({a['trades']} trades, drop {a['drop']}%) | ${b['end']:,} ({b['trades']} trades, drop {b['drop']}%) |")
            print(tf, name, a, b)
        lines.append("")
    (APP / "stables_test.json").write_text(json.dumps(res, indent=1))
    Path("backtest").mkdir(exist_ok=True)
    Path("backtest/stables.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
