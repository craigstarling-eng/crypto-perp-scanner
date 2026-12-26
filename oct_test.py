"""October 2026 on the live 1D rule, starting from $1,000.
Rule: fresh 3 of 5, any 2 of the 4 trend filters, open interest rising over 3 days, funding not crowded,
Fear & Greed on the right side. Enter next daily open, 1.5 ATR hard stop, close on a Supertrend flip
(60 day limit), 0.1% costs. Max 5 open at once, same as the app. Sized as a % of the balance at entry."""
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
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
START, END = pd.Timestamp("2026-10-01", tz="UTC"), pd.Timestamp("2026-10-31", tz="UTC")


def st_trade(df, st_dir, i, side):
    o, h, l, c, a = (df[k].values for k in ("open", "high", "low", "close", "atr"))
    n = len(df)
    if i + 1 >= n or not np.isfinite(a[i]):
        return None
    s = 1 if side == "LONG" else -1
    stop = c[i] - s * C.ATR_STOP_MULT * a[i]
    e = o[i + 1]
    risk = s * (e - stop)
    if risk <= 0:
        return None
    R = lambda px: s * (px - e) / risk
    end = min(i + 1 + C.ST_TIME_STOP, n)
    for j in range(i + 1, end):
        adv = l[j] if s == 1 else h[j]
        if s * (adv - stop) <= 0:
            fill = o[j] if s * (o[j] - stop) < 0 else stop
            return R(fill) - C.FEE_ROUND_TRIP * e / risk, j, "stop", True
        if st_dir[j] != s:
            return R(c[j]) - C.FEE_ROUND_TRIP * e / risk, j, "Supertrend flip", True
    done = end < n or (end - (i + 1)) >= C.ST_TIME_STOP
    return R(c[end - 1]) - C.FEE_ROUND_TRIP * e / risk, end - 1, "time limit" if done else "still open", done


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    sigs = []
    for k, c in enumerate(coins):
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        stl, sts = supertrend(df)
        st_dir = np.where(stl.values, 1, np.where(sts.values, -1, 0))
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cl = sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        cs = sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        inwin = (df.dt >= START) & (df.dt <= END)
        picks = [(s, i) for s, m in (("LONG", df.fresh_long & warm & cl & inwin), ("SHORT", df.fresh_short & warm & cs & inwin))
                 for i in np.flatnonzero(m.values)]
        if not picks:
            continue
        try:
            oi = open_interest_history(c["symbol"])
        except Exception:
            oi = pd.Series(dtype=float)
        try:
            fu = funding_history(c["contract"], max_pages=3)
        except Exception:
            fu = pd.Series(dtype=float)
        def tz(x):
            if not len(x) or not isinstance(x.index, pd.DatetimeIndex):
                return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
            return x
        oi, fu = tz(oi), tz(fu)
        for side, i in picks:
            i = int(i)
            day = df.dt.iloc[i].normalize()
            L = side == "LONG"
            o = oi[oi.index <= day]
            oi_ok = None if len(o) < 4 else (o.iloc[-1] / o.iloc[-4] - 1) * 100 > C.OI_MIN_CHG
            f = fu[fu.index <= day + pd.Timedelta(days=1)]
            fr = None if not len(f) else float(f.iloc[-1])
            fu_ok = None if fr is None else (fr <= C.FUNDING_MAX if L else fr >= -C.FUNDING_MAX)
            g = fg[fg.index <= day]
            gv = None if not len(g) else int(g.iloc[-1])
            fg_ok = None if gv is None else (gv <= C.FG_LONG_MAX if L else gv >= C.FG_SHORT_MIN)
            if False in (oi_ok, fu_ok, fg_ok):
                continue
            t = st_trade(df, st_dir, i, side)
            if t is None:
                continue
            r, j, why, done = t
            sigs.append({"symbol": c["symbol"], "rank": k + 1, "side": side,
                         "entry_day": str((day + pd.Timedelta(days=1)).date()), "exit_day": str(df.dt.iloc[j].date()),
                         "R": round(r, 3), "exit": why, "closed": done,
                         "unknown": [n for n, v in (("OI", oi_ok), ("Funding", fu_ok), ("F&G", fg_ok)) if v is None]})
        time.sleep(0.1)
    sigs.sort(key=lambda x: (x["entry_day"], x["rank"]))
    out = {"window": "2026-10-01 to 2026-10-31 (signal days)", "signals": len(sigs), "runs": {}}
    for pct in (1, 2, 5):
        bal, open_, taken, skipped, curve = 1000.0, [], [], 0, []
        events = sorted(set([s["entry_day"] for s in sigs] + [s["exit_day"] for s in sigs]))
        for d in events:
            for tr in [t for t in open_ if t["exit_day"] <= d]:
                bal += tr["stake"] * tr["R"]
                open_.remove(tr)
            for s in [s for s in sigs if s["entry_day"] == d]:
                if len(open_) >= C.MAX_OPEN:
                    skipped += 1
                    continue
                tr = dict(s, stake=bal * pct / 100)
                open_.append(tr)
                taken.append(tr)
            curve.append(bal)
        for tr in open_:
            bal += tr["stake"] * tr["R"]
        wins = int(sum(t["R"] > 0.05 for t in taken))
        losses = int(sum(t["R"] < -0.05 for t in taken))
        peak, dd, b = 1000.0, 0.0, 1000.0
        for v in curve + [bal]:
            peak = max(peak, v); dd = min(dd, v / peak - 1)
        out["runs"][f"{pct}%"] = {"trades": len(taken), "wins": wins, "losses": losses, "skipped_max_open": skipped,
                                  "end_balance": round(bal, 2), "profit": round(bal - 1000, 2),
                                  "worst_drop_pct": round(dd * 100, 1),
                                  "still_open": sum(not t["closed"] for t in taken),
                                  "trades_list": [{k: t[k] for k in ("symbol", "side", "entry_day", "exit_day", "exit", "R", "closed")} | {"usd": round(t["stake"] * t["R"], 2)} for t in taken]}
    OUT.mkdir(exist_ok=True)
    (OUT / "oct2026.json").write_text(json.dumps(out, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(json.dumps({k: {x: y for x, y in v.items() if x != "trades_list"} for k, v in out["runs"].items()}, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    for t in out["runs"]["1%"]["trades_list"]:
        print(t)


if __name__ == "__main__":
    main()
