"""2-day, 3-day and weekly charts (29 Dec, his ask), with 0.2% fees and slippage, $1,000 at 1% a trade, max 5 open.
(a) The live daily rule's signals run on 2D, 3D and weekly candles as timeframes of their own.
(b) The live daily rule, only taking trades that agree with the 3D or weekly Supertrend (last finished candle, no peeking).
Candle times: MEXC daily candles open 00:00 UTC; weekly candles come straight from MEXC's Week1 klines;
MEXC has no 2D or 3D candles, so those are built from its daily candles, counted from 1 Jan 1970 like most charts."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from ideas_test import sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from factors_test import run
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
DAY = 86400


def resample(raw, days):
    g = (raw.time // (days * DAY)) * (days * DAY)
    df = raw.groupby(g).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), volume=("volume", "sum"), n=("time", "size"))
    df = df[df.n == days].drop(columns="n").reset_index().rename(columns={"time": "time"})
    df["time"] = df["time"].astype(int)
    df["dt"] = pd.to_datetime(df.time, unit="s", utc=True)
    return df


def signals(df, warm_n):
    warm = pd.Series(range(len(df)), index=df.index) >= warm_n
    cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
    L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
    S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
    return L, S


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    cache = {}
    trades = {k: [] for k in ("1D", "2D", "3D", "1W", "1D+3D", "1D+1W")}
    bars = {k: 0 for k in ("1D", "2D", "3D", "1W")}
    week_days = set()
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
            wraw = klines(c["contract"], "1W", bars=260)
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        week_days |= set(pd.to_datetime(wraw.time, unit="s", utc=True).dt.day_name())
        frames = {"1D": (compute(raw), DAY, 200), "2D": (compute(resample(raw, 2)), 2 * DAY, 150), "3D": (compute(resample(raw, 3)), 3 * DAY, 120)}
        if len(wraw) >= 80:
            frames["1W"] = (compute(wraw), 7 * DAY, 60)
        htf_dir = {}
        for k in ("3D", "1W"):
            if k in frames:
                df_, per, _ = frames[k]
                up, dn = supertrend(df_)
                htf_dir[k] = (df_.time.values + per, np.where(up.values, 1, np.where(dn.values, -1, 0)))
        for k, (df, per, warm_n) in frames.items():
            bars[k] += len(df)
            L, S = signals(df, warm_n)
            up, dn = supertrend(df)
            st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
            for side, m in (("LONG", L), ("SHORT", S)):
                for i in np.flatnonzero(m.values):
                    i = int(i); close_t = int(df.time.iloc[i]) + per
                    day = pd.Timestamp(close_t - DAY, unit="s", tz="UTC").normalize()
                    if not extras_ok(c["symbol"], c["contract"], side, day, fg, cache):
                        continue
                    res = sim(df, st_dir, i, side, "be1_half2_st")
                    if res is None:
                        continue
                    g, j, e, risk = res
                    t = {"s": c["symbol"], "side": side, "t": close_t, "x": int(df.time.iloc[j]) + per, "R": g - C.FEE_ROUND_TRIP * e / risk, "stop_pct": risk / e}
                    trades[k].append(t)
                    if k == "1D":
                        s = 1 if side == "LONG" else -1
                        for h in ("3D", "1W"):
                            if h in htf_dir:
                                ends, dirs = htf_dir[h]
                                q = np.searchsorted(ends, close_t, side="right") - 1
                                if q >= 0 and dirs[q] == s:
                                    trades["1D+" + h].append(t)
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    print("MEXC weekly candles open on:", sorted(week_days))
    print("candles per coin set:", bars)
    names = {"1D": "Daily (live rule signals, no best-2 cap)", "2D": "2-day chart", "3D": "3-day chart", "1W": "Weekly chart",
             "1D+3D": "Daily, only when the 3-day Supertrend agrees", "1D+1W": "Daily, only when the weekly Supertrend agrees"}
    out = []
    for k, rows in trades.items():
        rows.sort(key=lambda r: r["t"])
        a, b = run([r for r in rows if r["t"] < cut]), run([r for r in rows if r["t"] >= cut])
        out.append({"test": names[k], "earlier": a, "last_year": b})
        print(f"{names[k]} | earlier: {a} | last year: {b}")
    OUT.mkdir(exist_ok=True)
    (OUT / "htf.json").write_text(json.dumps({"cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "week_open_day": sorted(week_days), "bars": bars, "rows": out}, indent=1, default=str))


if __name__ == "__main__":
    main()
