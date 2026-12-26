"""Market structure and range trading, 1D, top 30, last year held back.
1. Market structure: last two confirmed swing highs AND lows rising (uptrend) or falling (downtrend).
   Tested as a filter on the live rule, and as a 5th trend filter in the "any 2" vote.
2. Range trading, a separate setup: coin is sideways (last 30 candles inside a band under 3.5 ATR wide and
   ADX under 20). Long when price closes in the bottom 15% of the range after touching the low, short at the top 15%.
   Stop half an ATR outside the range, target the range middle (half off) then the far side."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import CANDIDATES
from liquidity_test import pivots, sim
from scanner import config as C
from scanner.data import klines, universe
from scanner.indicators import adx
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
K = 3
import os
RANGE_W = float(os.getenv("RANGE_W", "3.5"))      # first run 3.5 ATR / ADX 20 found only 6 trades; rerun looser
RANGE_ADX = float(os.getenv("RANGE_ADX", "20"))


def structure(df):
    ph, pl = pivots(df)
    h, l = df.high.values, df.low.values
    up = np.zeros(len(df), bool)
    dn = np.zeros(len(df), bool)
    for i in range(len(df)):
        js = np.arange(max(0, i - 150), i - K + 1)
        if len(js) == 0:
            continue
        hs, ls = h[js[ph[js]]], l[js[pl[js]]]
        if len(hs) >= 2 and len(ls) >= 2:
            up[i] = hs[-1] > hs[-2] and ls[-1] > ls[-2]
            dn[i] = hs[-1] < hs[-2] and ls[-1] < ls[-2]
    return pd.Series(up, index=df.index), pd.Series(dn, index=df.index)


def main():
    coins, _ = universe(top_n=30)
    cut = pd.Timestamp.utcnow() - pd.Timedelta(days=365)
    trend_rows, range_rows = [], []
    for c in coins[:30]:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        su, sd = structure(df)
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        votes_l = sum(cand[n][0].astype(int) for n in C.TECH_FILTERS)
        votes_s = sum(cand[n][1].astype(int) for n in C.TECH_FILTERS)
        a = df.atr.values
        for side, fresh, vote, ms, ms_vote in (("LONG", df.fresh_long, votes_l, su, votes_l + su.astype(int)),
                                               ("SHORT", df.fresh_short, votes_s, sd, votes_s + sd.astype(int))):
            s = 1 if side == "LONG" else -1
            for i in np.flatnonzero((fresh & warm).values):
                i = int(i)
                if not np.isfinite(a[i]):
                    continue
                cl = df.close.values[i]
                d = C.ATR_STOP_MULT * a[i]
                r = sim(df, i, side, cl - s * d, cl + s * 2 * d, cl + s * 3 * d)
                if r is None:
                    continue
                trend_rows.append({"dt": df.dt.iloc[i], "time": int(df.time.iloc[i]), "split": r,
                                   "live": bool(vote.iloc[i] >= C.TECH_MIN_AGREE), "ms": bool(ms.iloc[i]),
                                   "vote5": bool(ms_vote.iloc[i] >= C.TECH_MIN_AGREE)})
        # range trading
        ax = adx(df).values
        hi30, lo30 = df.high.rolling(30).max().shift(1).values, df.low.rolling(30).min().shift(1).values
        o, h, l, cc = df.open.values, df.high.values, df.low.values, df.close.values
        last_i = -10
        for i in range(200, len(df) - 1):
            if not (np.isfinite(hi30[i]) and np.isfinite(a[i]) and np.isfinite(ax[i])):
                continue
            width = hi30[i] - lo30[i]
            if width > RANGE_W * a[i] or ax[i] >= RANGE_ADX or i - last_i < 5:
                continue
            pos = (cc[i] - lo30[i]) / width
            side = None
            if l[i] <= lo30[i] + 0.1 * width and pos <= 0.15 and cc[i] > o[i]:
                side, stop, t1, t2 = "LONG", lo30[i] - 0.5 * a[i], lo30[i] + 0.5 * width, hi30[i] - 0.1 * width
            elif h[i] >= hi30[i] - 0.1 * width and pos >= 0.85 and cc[i] < o[i]:
                side, stop, t1, t2 = "SHORT", hi30[i] + 0.5 * a[i], lo30[i] + 0.5 * width, lo30[i] + 0.1 * width
            if side is None:
                continue
            r = sim(df, i, side, stop, t1, t2, limit=20)
            if r is not None:
                range_rows.append({"dt": df.dt.iloc[i], "time": int(df.time.iloc[i]), "split": r, "symbol": c["symbol"], "side": side})
                last_i = i
    t = pd.DataFrame(trend_rows)
    t["exit_time"] = t["time"]
    IS, OOS = t[t.dt < cut], t[t.dt >= cut]
    st = lambda x: stats(x, "split") if len(x) else {"trades": 0}
    table = []

    def add(name, a, b, keep):
        table.append({"test": name, "IS trades": a.get("trades"), "IS avgR": a.get("avgR"), "IS DD": a.get("maxDD_R"),
                      "OOS trades": b.get("trades"), "OOS avgR": b.get("avgR"), "OOS DD": b.get("maxDD_R"), "keep": keep})
    bi, bo = st(IS[IS.live]), st(OOS[OOS.live])
    add("Live rule (any 2 of 4 trend filters)", bi, bo, "baseline")
    for name, mi, mo in (("Live rule + market structure must agree", IS[IS.live & IS.ms], OOS[OOS.live & OOS.ms]),
                         ("Market structure as a 5th trend filter (any 2 of 5)", IS[IS.vote5], OOS[OOS.vote5]),
                         ("Plain 3 of 5 + market structure only", IS[IS.ms], OOS[OOS.ms])):
        a, b = st(mi), st(mo)
        ok = b.get("trades", 0) >= 20 and a["avgR"] > bi["avgR"] and b["avgR"] > bo["avgR"] and b["maxDD_R"] >= bo["maxDD_R"] * 1.1
        add(name, a, b, "yes" if ok else "")
    rt = pd.DataFrame(range_rows)
    if len(rt):
        rt["exit_time"] = rt["time"]
        a, b = st(rt[rt.dt < cut]), st(rt[rt.dt >= cut])
        ok = a.get("trades", 0) >= 30 and b.get("trades", 0) >= 20 and a["avgR"] > 0.05 and b["avgR"] > 0.05
        add(f"Range trading (range under {RANGE_W:g} ATR, ADX under {RANGE_ADX:g})", a, b, "yes" if ok else "")
    keep = [r["test"] for r in table if r["keep"] == "yes"]
    md = ["# Market structure and range trading (1D, top 30)", "", f"Held out: signals since {cut:%Y-%m-%d}.",
          "Range trading is judged on its own: it needs a positive average on both periods.", "",
          pd.DataFrame(table).to_markdown(index=False), "", f"Kept: {', '.join(keep) or 'none'}"]
    (OUT / "structure.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "structure.json").write_text(json.dumps({"rows": table, "keep": keep, "cut": f"{cut:%Y-%m-%d}"},
                                                   default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print("\n".join(md))


if __name__ == "__main__":
    main()
