"""Indicator settings per timeframe. Three matched profiles (fast 9/21, standard 20/50, slow 50/200 family),
plain 3 of 5, top 30. Held-out period: last 365 days on 1D, last 180 on 4H, last 90 on 1H.
A profile replaces standard only if it beats it on both the earlier data and the held-out period."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import make_sim, trades_for
from scanner.data import klines, universe
from scanner.signals import PROFILES, compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
HOLD = {"1D": 365, "4H": 180, "1H": 90}


def main():
    coins, _ = universe(top_n=30)
    rows, best = [], {}
    for tf in ("1D", "4H", "1H"):
        raws = {}
        for c in coins[:30]:
            try:
                r = klines(c["contract"], tf, bars=HISTORY[tf])
                if len(r) >= 300:
                    raws[c["symbol"]] = r
            except Exception as e:
                print("warn", c["symbol"], tf, e)
        cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=HOLD[tf])).timestamp())
        res = {}
        for prof in PROFILES:
            tr = []
            for sym, raw in raws.items():
                df = compute(raw, profile=prof)
                warm = pd.Series(range(len(df)), index=df.index) >= 200
                tr += trades_for(df, make_sim(df), df.fresh_long & warm, df.fresh_short & warm, sym)
            t = pd.DataFrame(tr)
            i_s, o_s = stats(t[t.time < cut], "split"), stats(t[t.time >= cut], "split")
            res[prof] = (i_s, o_s)
            rows.append({"tf": tf, "profile": prof, "settings": json.dumps(PROFILES[prof]), "IS trades": i_s["trades"], "IS avgR": i_s["avgR"],
                         "IS DD": i_s["maxDD_R"], "OOS trades": o_s["trades"], "OOS avgR": o_s["avgR"], "OOS DD": o_s["maxDD_R"]})
            print(rows[-1])
        si, so = res["standard"]
        pick = "standard"
        for prof in ("fast", "slow"):
            i_s, o_s = res[prof]
            if i_s["avgR"] > si["avgR"] and o_s["avgR"] > so["avgR"] and o_s["trades"] >= 20 and \
                    o_s["avgR"] > res[pick][1]["avgR"]:
                pick = prof
        best[tf] = pick
    for r in rows:
        r["chosen"] = "yes" if best[r["tf"]] == r["profile"] else ""
    md = ["# Indicator settings per timeframe (plain 3 of 5, top 30)", "",
          "Held out: last 365 days (1D), 180 (4H), 90 (1H). Standard stays unless another profile beats it on both periods.", "",
          pd.DataFrame(rows).to_markdown(index=False), "", "Chosen: " + ", ".join(f"{k} {v}" for k, v in best.items())]
    (OUT / "params.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "params.json").write_text(json.dumps({"rows": rows, "chosen": best, "profiles": PROFILES}, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
