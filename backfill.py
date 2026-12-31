"""One-off backfill for the paper bots (his ask 29 Dec): log every fresh 3-of-5 signal on the top 100 since the start
of December, with what each filter said at the time, so the bots can show the trades they would have taken.
The app tags trades from before each bot's start as backfilled. Run it again any time: signals already logged are skipped."""
import os
import sys
import time

import numpy as np
import pandas as pd

from indicators_test import CANDIDATES, supertrend
from lab_data import context, flag
from scanner import bots, config as C
from scanner.data import klines, universe
from scanner.extras import funding_history, open_interest_history
from scanner.signals import compute
from structure_test import structure

START = int(pd.Timestamp("2026-12-01", tz="UTC").timestamp())
BARS = {"1D": 400, "4H": 900, "8H": 600, "12H": 500}
TFS = [x for x in os.environ.get("BF_TFS", "1D,4H").split(",") if x]   # 31 Dec: 8H,12H for the Binance tab bots


def main():
    coins = []
    for _ in range(4):
        coins, _s = universe(top_n=100, save=False)
        if len(coins) >= 50:
            break
        print("coin list short, retrying", len(coins)); time.sleep(60)
    if len(coins) < 50:
        sys.exit("coin list still short")
    for k, c in enumerate(coins):
        c["rank"] = k + 1
    fg, btc_up = context()
    log = bots.load()
    before = len(log)
    frames, extras, added = {}, {}, {t: 0 for t in TFS}
    for tf in TFS:
        step = bots.STEP[tf]
        for c in coins:
            try:
                raw = klines(c["contract"], tf, bars=BARS[tf])
            except Exception as e:
                print("warn", tf, c["symbol"], e); continue
            if len(raw) < 250:
                continue
            df = compute(raw, profile=C.TF_PROFILE.get(tf, "standard"))
            frames[(c["contract"], tf)] = df
            T = df.time.values.astype(int)
            fresh = [(side, i) for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short"))
                     for i in np.flatnonzero(df[col].values) if i >= 200 and START <= int(T[i]) + step <= time.time()]
            fresh = [(s, i) for s, i in fresh if f"{tf}|{c['symbol']}|{s}|{int(T[i]) + step}" not in log]
            if not fresh:
                continue
            cand = {n: tuple(x.fillna(False).values for x in CANDIDATES[n](df)) for n in bots.TECH}
            su, sd = structure(df)
            try:
                ix = klines(c["contract"], tf, bars=BARS[tf], kind="index_price")
                ixc = dict(zip(ix.time.astype(int), ix.close.astype(float)))
            except Exception as e:
                print("index warn", c["symbol"], e); ixc = {}
            if c["symbol"] not in extras:
                try:
                    oi = open_interest_history(c["symbol"], max_pages=2)
                except Exception:
                    oi = pd.Series(dtype=float)
                try:
                    fu = funding_history(c["contract"], max_pages=3)
                except Exception:
                    fu = pd.Series(dtype=float)
                extras[c["symbol"]] = (oi if isinstance(oi.index, pd.DatetimeIndex) else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")),
                                       fu if isinstance(fu.index, pd.DatetimeIndex) else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")))
            oi, fu = extras[c["symbol"]]
            for side, i in fresh:
                L = side == "LONG"
                day = df.dt.iloc[i].normalize()
                o = oi[oi.index <= day] if len(oi) else oi
                f = fu[fu.index <= df.dt.iloc[i] + pd.Timedelta(seconds=step)] if len(fu) else fu
                g = fg[fg.index <= day]
                b = btc_up[btc_up.index <= day]
                ip = ixc.get(int(T[i]))
                ck = {n: bool(cand[n][0 if L else 1][i]) for n in bots.TECH}
                ck["OI"] = None if len(o) < 4 else bool((o.iloc[-1] / o.iloc[-4] - 1) * 100 > C.OI_MIN_CHG)
                ck["Funding"] = None if not len(f) else bool(f.iloc[-1] <= C.FUNDING_MAX if L else f.iloc[-1] >= -C.FUNDING_MAX)
                ck["F&G"] = None if not len(g) else bool(g.iloc[-1] <= C.FG_LONG_MAX if L else g.iloc[-1] >= C.FG_SHORT_MIN)
                ck["_prem"] = round((float(df.close.iloc[i]) / ip - 1) * 100, 3) if ip else None
                btc_ok = None if not len(b) else (bool(b.iloc[-1]) == L)
                cnt = int(df.n_long.iloc[i] if L else df.n_short.iloc[i])
                A = bool(su.iloc[i] if L else sd.iloc[i])
                bots.record(log, tf, c["symbol"], c["contract"], c["rank"], side, df.iloc[:i + 1], ck, A, btc_ok, cnt)
                log[f"{tf}|{c['symbol']}|{side}|{int(T[i]) + step}"]["bf"] = 1
                added[tf] += 1
            time.sleep(0.05)
    print("backfill added", added, "log", before, "->", len(log))

    def get_frame(contract, tf):
        if (contract, tf) in frames:
            return frames[(contract, tf)]
        try:
            raw = klines(contract, tf, bars=BARS[tf])
            frames[(contract, tf)] = compute(raw, profile=C.TF_PROFILE.get(tf, "standard")) if len(raw) >= 80 else None
        except Exception:
            frames[(contract, tf)] = None
        return frames[(contract, tf)]
    bots.update(log, get_frame, supertrend)
    bots.write(log)
    for tf in TFS:
        rs = [r for r in log.values() if r["tf"] == tf and r.get("bf")]
        print(tf, "backfilled", len(rs), "still open", sum(1 for r in rs if len(r["done"]) < len(bots.EXITS)))


if __name__ == "__main__":
    main()
