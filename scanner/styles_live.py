"""Live signals for the breakout-type trading styles, so paper bots and Go live strategies can follow them.
Rebuilt on every daily scan from the last 400 daily candles already fetched for the top 100, using the same rules as
the Lab backtest (breakout_test.py). Trades still running show their profit so far at the last daily close.
Writes docs/data/live_styles.json. Signals only, nothing is traded."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

FEE = C.FEE_ROUND_TRIP   # fees + slippage
WAIT = 10
KEEP_DAYS = 200
STYLES = {"break20": (20, 10, "break", None), "break55": (55, 20, "break", None),
          "retest20": (20, 10, "retest", None), "pull50": (20, 10, "pull", 0.5)}
OUT = Path(__file__).resolve().parent.parent / "docs" / "data" / "live_styles.json"


def _manage(df, k, s, e, stop, exit_n, fill_at_open=True):
    """Like breakout_test.manage, but a trade that hasn't finished comes back as open with its profit so far."""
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
            return {"R": s * (fill - e) / risk - FEE * e / risk, "j": j, "open": False}
        if j > k and np.isfinite(lo_x[j]) and ((s == 1 and c[j] < lo_x[j]) or (s == -1 and c[j] > hi_x[j])):
            return {"R": s * (c[j] - e) / risk - FEE * e / risk, "j": j, "open": False}
    if end == len(df):
        return {"R": s * (c[-1] - e) / risk - FEE * e / risk, "j": len(df) - 1, "open": True}
    return {"R": s * (c[end - 1] - e) / risk - FEE * e / risk, "j": end - 1, "open": False}


def style_trades(df, n, exit_n, mode, frac):
    h, l, c, o, a, t = (df[k].values for k in ("high", "low", "close", "open", "atr", "time"))
    hi = pd.Series(h).rolling(n).max().shift(1).values
    lo = pd.Series(l).rolling(n).min().shift(1).values
    out, busy_until = [], -1
    last = len(df) - 1
    for b in range(max(n, 30), len(df)):
        if b <= busy_until or not np.isfinite(hi[b]) or not np.isfinite(a[b]):
            continue
        for s in (1, -1):
            lvl = hi[b] if s == 1 else lo[b]
            if not ((s == 1 and c[b] > lvl and c[b - 1] <= hi[b - 1]) or (s == -1 and c[b] < lvl and c[b - 1] >= lo[b - 1])):
                continue
            leg0 = lo[b] if s == 1 else hi[b]
            r = None
            if mode == "break":
                if b == last:      # broke out at the latest close: enters at today's open
                    e = c[b]; stop = e - s * 2 * a[b]
                    out.append({"t": int(t[b]) + 86400, "x": None, "R": 0.0, "side": s, "entry": float(e), "stop": float(stop),
                                "last": float(c[b]), "open": True, "wait": True})
                    busy_until = b
                    break
                k = b + 1; e = o[k]; stop = e - s * 2 * a[b]; et = int(t[k])
                r = _manage(df, k, s, e, stop, exit_n)
            elif mode == "retest":
                for j in range(b + 1, min(b + 1 + WAIT, len(df))):
                    if (s == 1 and c[j] < lvl) or (s == -1 and c[j] > lvl):
                        break
                    if (s == 1 and l[j] <= lvl * 1.005) or (s == -1 and h[j] >= lvl * 0.995):
                        if j == last:
                            e = c[j]; stop = lvl - s * 1.0 * a[j]
                            out.append({"t": int(t[j]) + 86400, "x": None, "R": 0.0, "side": s, "entry": float(e), "stop": float(stop),
                                        "last": float(c[j]), "open": True, "wait": True})
                            busy_until = j
                            break
                        k = j + 1; e = o[k]; stop = lvl - s * 1.0 * a[j]; et = int(t[k])
                        r = _manage(df, k, s, e, stop, exit_n); break
            else:
                peak = c[b]
                for j in range(b + 1, min(b + 1 + WAIT, len(df))):
                    peak = max(peak, h[j - 1]) if s == 1 else min(peak, l[j - 1])
                    lim = peak - s * frac * abs(peak - leg0)
                    if (s == 1 and l[j] <= lim) or (s == -1 and h[j] >= lim):
                        e = min(o[j], lim) if s == 1 else max(o[j], lim)
                        stop = leg0 - s * 0.5 * a[j]
                        et = int(t[j])
                        r = _manage(df, j, s, e, stop, exit_n, fill_at_open=False)
                        break
            if not r:
                continue
            out.append({"t": et,
                        "x": None if r["open"] else int(t[r["j"]]) + 86400, "R": round(float(r["R"]), 3), "side": s,
                        "entry": float(e), "stop": float(stop), "last": float(c[-1]), "open": bool(r["open"]), "wait": False})
            busy_until = r["j"] if not r["open"] else len(df)
            break
    return out


def write(frames, rank_of):
    """frames: {symbol: computed 1D frame}. rank_of: {symbol: market cap rank}."""
    cut = time.time() - KEEP_DAYS * 86400
    res = {}
    for key, (n, xn, mode, frac) in STYLES.items():
        rows = []
        for sym, df in frames.items():
            if df is None or len(df) < 80 or "atr" not in df:
                continue
            try:
                for r in style_trades(df.reset_index(drop=True), n, xn, mode, frac):
                    if r["t"] >= cut:
                        r["sym"] = sym; r["rank"] = rank_of.get(sym, 999); rows.append(r)
            except Exception as e:
                print("style warn", key, sym, e)
        rows.sort(key=lambda r: r["t"])
        res[key] = rows
    OUT.write_text(json.dumps({"meta": {"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "tf": "1D"}, "styles": res},
                              separators=(",", ":")))
    print("styles live:", {k: (len(v), sum(r["open"] for r in v)) for k, v in res.items()})
