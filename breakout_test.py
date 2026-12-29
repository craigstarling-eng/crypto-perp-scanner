"""Breakout strategies on the daily chart, top 100 coins with MEXC USDT perps, as a possible second strategy.
All: enter at the next daily open, 2 ATR hard stop, exit on a close through the opposite N-day channel, 60-day limit,
0.1% costs, $1,000 at 1% a trade, profits reinvested, max 5 open, held-back last year vs earlier years.
A. 20-day breakout, 10-day exit.  B. 55-day breakout, 20-day exit.
C. Retest: after the breakout, wait up to 10 days for price to come back to the broken level and hold it, enter next open.
D. Pullback: after the breakout, limit order at 38%, 50% or 62% back down the breakout leg, stop under the leg's start.
Also: how far breakouts really pull back, and the best breakout version combined with the live rule."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from ideas_test import run, sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
FEE = C.FEE_ROUND_TRIP   # fees + slippage
WAIT = 10


def manage(df, k, s, e, stop, exit_n, fill_at_open=True):
    """Trade entered at bar k (price e). Returns (R, exit bar index) or None if still open."""
    h, l, c, o = df.high.values, df.low.values, df.close.values, df.open.values
    risk = s * (e - stop)
    if risk <= 0:
        return None
    lo_x = pd.Series(l).rolling(exit_n).min().shift(1).values
    hi_x = pd.Series(h).rolling(exit_n).max().shift(1).values
    end = min(k + 60, len(df))
    for j in range(k, end):
        adv = l[j] if s == 1 else h[j]
        if s * (adv - stop) <= 0:
            fill = o[j] if (j > k or fill_at_open) and s * (o[j] - stop) < 0 else stop
            return s * (fill - e) / risk - FEE * e / risk, j
        if j > k and np.isfinite(lo_x[j]) and ((s == 1 and c[j] < lo_x[j]) or (s == -1 and c[j] > hi_x[j])):
            return s * (c[j] - e) / risk - FEE * e / risk, j
    if end == len(df):
        return None
    return s * (c[end - 1] - e) / risk - FEE * e / risk, end - 1


def breakout_trades(df, sym, n, exit_n, mode="break", frac=None, depths=None):
    h, l, c, o, a, t = (df[k].values for k in ("high", "low", "close", "open", "atr", "time"))
    hi = pd.Series(h).rolling(n).max().shift(1).values
    lo = pd.Series(l).rolling(n).min().shift(1).values
    out, busy_until = [], -1
    for b in range(max(n, 30), len(df) - 2):
        if b <= busy_until or not np.isfinite(hi[b]) or not np.isfinite(a[b]):
            continue
        for s in (1, -1):
            lvl = hi[b] if s == 1 else lo[b]
            if not ((s == 1 and c[b] > lvl and c[b - 1] <= hi[b - 1]) or (s == -1 and c[b] < lvl and c[b - 1] >= lo[b - 1])):
                continue
            leg0 = lo[b] if s == 1 else hi[b]            # start of the breakout leg: the opposite side of the range
            if depths is not None:                        # how far it pulls back within WAIT days
                seg_h, seg_l = h[b:b + WAIT + 1], l[b:b + WAIT + 1]
                if len(seg_h) > 2:
                    pk = int(np.argmax(seg_h) if s == 1 else np.argmin(seg_l))
                    peak = seg_h[pk] if s == 1 else seg_l[pk]
                    after = seg_l[pk:] if s == 1 else seg_h[pk:]
                    back = (peak - after.min()) if s == 1 else (after.max() - peak)
                    depths.append(back / abs(peak - leg0) if abs(peak - leg0) > 0 else np.nan)
            if mode == "break":
                k = b + 1; e = o[k]; stop = e - s * 2 * a[b]
                r = manage(df, k, s, e, stop, exit_n)
            elif mode == "retest":
                r = None
                for j in range(b + 1, min(b + 1 + WAIT, len(df) - 1)):
                    if (s == 1 and c[j] < lvl) or (s == -1 and c[j] > lvl):
                        break                              # closed back inside the range: skip
                    if (s == 1 and l[j] <= lvl * 1.005) or (s == -1 and h[j] >= lvl * 0.995):
                        k = j + 1; e = o[k]; stop = lvl - s * 1.0 * a[j]
                        r = manage(df, k, s, e, stop, exit_n); break
            else:                                          # pullback limit
                r = None; peak = c[b]
                for j in range(b + 1, min(b + 1 + WAIT, len(df) - 1)):
                    peak = max(peak, h[j - 1]) if s == 1 else min(peak, l[j - 1])
                    lim = peak - s * frac * abs(peak - leg0)
                    if (s == 1 and l[j] <= lim) or (s == -1 and h[j] >= lim):
                        e = min(o[j], lim) if s == 1 else max(o[j], lim)
                        stop = leg0 - s * 0.5 * a[j]
                        r = manage(df, j, s, e, stop, exit_n, fill_at_open=False); break
            if r is None:
                continue
            R, x = r
            out.append({"s": sym, "side": "LONG" if s == 1 else "SHORT", "t": int(t[b]) + 86400, "x_R": int(t[x]) + 86400, "R": R})
            busy_until = x
    return out


def main():
    coins, _ = universe(top_n=100, save=False)
    fg = fear_greed()
    data, cache, live = {}, {}, []
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = compute(raw); data[c["symbol"]] = df
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i)
                if not extras_ok(c["symbol"], c["contract"], side, df.dt.iloc[i].normalize(), fg, cache):
                    continue
                res = sim(df, st_dir, i, side, "be1_half2_st")
                if res is None:
                    continue
                g, j, e, risk = res
                live.append({"s": c["symbol"], "side": side, "t": int(df.time.iloc[i]) + 86400,
                             "x_R": int(df.time.iloc[j]) + 86400, "R": g - FEE * e / risk})
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    res, depths, sets = [], [], {}
    variants = [("A. 20-day breakout, 10-day exit", 20, 10, "break", None),
                ("B. 55-day breakout, 20-day exit", 55, 20, "break", None),
                ("C. 20-day breakout, enter on the retest", 20, 10, "retest", None),
                ("C. 55-day breakout, enter on the retest", 55, 20, "retest", None)]
    for f in (0.382, 0.5, 0.618):
        variants.append((f"D. 20-day breakout, limit at {round(f*100)}% pullback", 20, 10, "pull", f))
    for name, n, xn, mode, frac in variants:
        tr = []
        for sym, df in data.items():
            tr += breakout_trades(df, sym, n, xn, mode, frac, depths if (name.startswith("A.")) else None)
        tr.sort(key=lambda r: r["t"]); sets[name] = tr
        a, b = run([r for r in tr if r["t"] < cut], "R"), run([r for r in tr if r["t"] >= cut], "R")
        res.append({"test": name, "signals": len(tr), "first": a, "held_back": b}); print(name, "| first:", a, "| held back:", b)
    live.sort(key=lambda r: r["t"])
    a, b = run([r for r in live if r["t"] < cut], "R"), run([r for r in live if r["t"] >= cut], "R")
    res.append({"test": "Live rule (safer exit) for comparison", "first": a, "held_back": b}); print("Live rule | first:", a, "| held back:", b)
    d = np.array([x for x in depths if np.isfinite(x)])
    pull = {"breakouts": int(len(d)), "median_pullback%": round(float(np.median(d)) * 100), "never_reached_38%": round(float((d < 0.382).mean()) * 100),
            "reached_50%": round(float((d >= 0.5).mean()) * 100), "reached_62%": round(float((d >= 0.618).mean()) * 100),
            "went_past_100%": round(float((d >= 1).mean()) * 100)}
    print("pullbacks after 20-day breakouts (within 10 days, share of the breakout leg):", pull)
    # combined: live rule + best breakout version on the first period, max 5 open each side (10 total)
    best = max([v for v in res if v["test"][0] in "ABCD"], key=lambda v: v["first"]["profit"])
    C.MAX_OPEN = 10
    comb = sorted(live + sets[best["test"]], key=lambda r: r["t"])
    a, b = run([r for r in comb if r["t"] < cut], "R"), run([r for r in comb if r["t"] >= cut], "R")
    C.MAX_OPEN = 5
    both = sum(1 for r in sets[best["test"]] if any(q["s"] == r["s"] and q["side"] == r["side"] and abs(q["t"] - r["t"]) <= 5 * 86400 for q in live))
    res.append({"test": f"Combined: live rule + {best['test'][3:]}", "first": a, "held_back": b, "overlap": both})
    print("Combined with", best["test"], "| first:", a, "| held back:", b, "| same coin and side within 5 days:", both)
    OUT.mkdir(exist_ok=True)
    (OUT / "breakout.json").write_text(json.dumps({"cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "rows": res, "pullbacks": pull}, indent=1, default=str))


if __name__ == "__main__":
    main()
