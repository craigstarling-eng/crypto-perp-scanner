"""Backtest of the rule the app actually alerts on, per timeframe, using the paper tracker's own exit code.
1D: fresh 3 of 5 + any 2 of the 4 trend filters + OI rising, funding not crowded, Fear & Greed (missing data passes),
    Supertrend-flip exit with the hard stop. 4H (slow settings) and 1H: plain 3 of 5, stop to entry once up the risk,
    half at TP1, rest at TP2. Max 5 open per timeframe, like the app. Writes docs/data/live.json with every taken trade
    so the app can turn it into % and $ at the user's own % per trade."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from indicators_test import CANDIDATES, supertrend
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed, funding_history, open_interest_history
from scanner.paper import resolve, resolve_safer, resolve_st
from scanner.signals import compute, trade_plan

APP = Path(__file__).parent / "docs" / "data"
STEP = {"1D": 86400, "4H": 14400, "1H": 3600}


def tz(x):
    if not len(x) or not isinstance(x.index, pd.DatetimeIndex):
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    return x


def extras_ok(sym, contract, side, day, fg, cache):
    if sym not in cache:
        try:
            oi = tz(open_interest_history(sym))
        except Exception:
            oi = tz(pd.Series(dtype=float))
        try:
            fu = tz(funding_history(contract, max_pages=10))
        except Exception:
            fu = tz(pd.Series(dtype=float))
        cache[sym] = (oi, fu)
    oi, fu = cache[sym]
    L = side == "LONG"
    o = oi[oi.index <= day]
    if len(o) >= 4 and not (o.iloc[-1] / o.iloc[-4] - 1) * 100 > C.OI_MIN_CHG:
        return False
    f = fu[fu.index <= day + pd.Timedelta(days=1)]
    if len(f) and not (f.iloc[-1] <= C.FUNDING_MAX if L else f.iloc[-1] >= -C.FUNDING_MAX):
        return False
    g = fg[fg.index <= day]
    if len(g) and not (g.iloc[-1] <= C.FG_LONG_MAX if L else g.iloc[-1] >= C.FG_SHORT_MIN):
        return False
    return True


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    cache, out = {}, {"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "tfs": {}}
    for tf in ("1D", "4H", "1H"):
        cands = []
        for c in coins:
            try:
                raw = klines(c["contract"], tf, bars=HISTORY[tf])
            except Exception as e:
                print("warn", tf, c["symbol"], e)
                continue
            if len(raw) < 250:
                continue
            df = compute(raw, profile=C.TF_PROFILE.get(tf, "standard"))
            warm = pd.Series(range(len(df)), index=df.index) >= 200
            L, S = df.fresh_long & warm, df.fresh_short & warm
            st_dir = None
            if tf == "1D":
                cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
                L = L & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
                S = S & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
            if C.EXIT_MODE.get(tf) in ("supertrend", "safer"):
                up, dn = supertrend(df)
                st_dir = pd.Series(np.where(up, 1, np.where(dn, -1, 0)), index=df.index)
            for side, m in (("LONG", L), ("SHORT", S)):
                for i in np.flatnonzero(m.values):
                    i = int(i)
                    row = df.iloc[i]
                    if tf == "1D" and not extras_ok(c["symbol"], c["contract"], side, row["dt"].normalize(), fg, cache):
                        continue
                    p = trade_plan(row, side)
                    t0 = int(row["time"])
                    if st_dir is not None and C.EXIT_MODE.get(tf) == "safer":
                        r = resolve_safer(df, st_dir, t0, STEP[tf], side, p["stop"], p["tp1"])
                    elif st_dir is not None:
                        r = resolve_st(df, st_dir, t0, STEP[tf], side, p["stop"])
                    else:
                        r = resolve(df, t0, STEP[tf], side, p["stop"], p["tp1"], p["tp2"])
                    if r.get("status") not in ("win", "loss", "flat"):
                        continue
                    cands.append({"s": c["symbol"], "d": side[0], "t": t0 + STEP[tf],
                                  "x": int(pd.Timestamp(r["closed"]).timestamp()), "R": r["R"]})
            time.sleep(0.05)
        cands.sort(key=lambda x: x["t"])
        taken, open_ = [], []
        for tr in cands:
            open_ = [o for o in open_ if o["x"] > tr["t"]]
            if len(open_) >= C.MAX_OPEN:
                continue
            open_.append(tr)
            taken.append(tr)
        out["tfs"][tf] = {"rule": ("3 of 5 + 2 of 4 trend filters + OI, funding, Fear & Greed; stop to entry once up the risk, half off at TP1, rest on Supertrend flip"
                                   if tf == "1D" else "Plain 3 of 5; stop to entry once up the risk, half at TP1, rest at TP2"),
                          "since": pd.Timestamp(taken[0]["t"], unit="s").strftime("%Y-%m-%d") if taken else None,
                          "trades": taken}
        R = np.array([t["R"] for t in taken]) if taken else np.array([0.0])
        print(tf, len(cands), "signals,", len(taken), "taken, avg", round(R.mean(), 3), "win", round((R > 0.05).mean() * 100, 1))
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "live.json").write_text(json.dumps(out, separators=(",", ":")))


if __name__ == "__main__":
    main()
