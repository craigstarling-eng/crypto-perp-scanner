"""Fib extension profit targets vs the current exits (his ask 2 Jan: "Run the test"). Research only, the app never loads this.
Takes the signals already in research/long/lab_*.json (Binance perps from 2020, point in time top 100), re-downloads only the
candles, and adds new exit columns next to the existing ones, so the app's own maths can re-test each bot with a fib exit.

Swing for a long: lowest low and highest high over the last N bars up to the signal bar. Extension level = low + k x (high - low)
(shorts mirrored). If the level is less than 1x the risk beyond entry (price already past it), the usual 2x risk target is used.
Exits added, for N in 20, 50, 100:
  f127_N  like "safer", but half off at the 1.272 extension instead of 2x risk
  f162_N  like "safer", but half off at the 1.618 extension
  f162x_N all out at the 1.618 extension (stop to entry at 1x risk, Supertrend flip or stop closes it earlier)
Writes research/fib/lab_<tf>.json (same layout as research/long) and research/fib/check.json (how well the rebuilt
candles reproduce the stored "safer" results)."""
import concurrent.futures as cf
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import long_data as L
from indicators_test import supertrend
from scanner import config as C
from scanner.signals import compute

SRC = Path(__file__).parent / "research" / ("fib" if __import__("os").environ.get("FIB_SET") == "fixed" else "long")
OUT = Path(__file__).parent / "research" / "fib"
NS = (20, 50, 100)
FIB = [(f"f127_{n}", 1.272, n, False) for n in NS] + [(f"f162_{n}", 1.618, n, False) for n in NS] + [(f"f162x_{n}", 1.618, n, True) for n in NS]
# 3x test (his "Run the 3x test", 2 Jan): like "safer" but half off at a fixed multiple of the risk (k = None, n = multiple)
FIXED = [("h2", None, 2.0, False), ("h25", None, 2.5, False), ("h3", None, 3.0, False), ("h4", None, 4.0, False)]
import os as _os
if _os.environ.get("FIB_SET") == "fixed":
    FIB = FIXED


def sim_fib(df, st_dir, i, side, k, n, full):
    o, h, l, c, a = (df[x].values for x in ("open", "high", "low", "close", "atr"))
    N = len(df)
    if i + 1 >= N or not np.isfinite(a[i]) or (k is not None and i - n + 1 < 0):
        return None
    s = 1 if side == "LONG" else -1
    stop = c[i] - s * C.ATR_STOP_MULT * a[i]
    e = o[i + 1]
    risk = s * (e - stop)
    if risk <= 0:
        return None
    R = lambda px: s * (px - e) / risk
    if k is None:
        lvl = e + s * n * risk
    else:
        lo, hi = l[i - n + 1:i + 1].min(), h[i - n + 1:i + 1].max()
        lvl = lo + k * (hi - lo) if s == 1 else hi - k * (hi - lo)
        if R(lvl) < 1:
            lvl = e + s * 2 * risk
    frac, got, cur, half = 1.0, 0.0, stop, False
    end = min(i + 1 + 60, N)
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            return got + frac * R(fill), j
        if s * (fav - (e + s * risk)) >= 0 and s * (e - cur) > 0:
            cur = e
        if not half and s * (fav - lvl) >= 0:
            if full:
                return got + frac * R(lvl), j
            got += 0.5 * R(lvl); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
        if st_dir[j] == -s:
            return got + frac * R(c[j]), j
    if end == N and end - (i + 1) < 60:
        return None
    return got + frac * R(c[end - 1]), end - 1


def safer_check(df, st_dir, i, side):
    import lab_data
    r = lab_data.sim(df, st_dir, i, side, "safer")
    return None if r is None else r[0]


def coin(sym, tf, sigs):
    """sigs: list of (row index, t0, side). Returns {row: {exit: (R, x)}} and safer check pairs."""
    iv = tf.lower()
    k = L.kl_from(L.series_keys("klines", sym, iv))
    k = k[k["time"] + L.STEP[tf] <= time.time()]
    if len(k):
        k = k[k["time"] >= k["time"].iloc[0] + 7 * 86400]
    k["dt"] = pd.to_datetime(k["time"], unit="s", utc=True)
    k = k.reset_index(drop=True)
    if len(k) < 250:
        return sym, {}, []
    df = compute(k.copy(), profile=C.TF_PROFILE.get(tf, "standard"))
    up, dn = supertrend(df)
    st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
    pos = {int(t): q for q, t in enumerate(df.time.values)}
    res, chk = {}, []
    for row, t0, side, r_safer in sigs:
        i = pos.get(int(t0) - L.STEP[tf])
        if i is None:
            continue
        sd = "LONG" if side > 0 else "SHORT"
        got = {}
        for name, kk, n, full in FIB:
            r = sim_fib(df, st_dir, i, sd, kk, n, full)
            if r is None:
                break
            got[name] = (round(float(r[0]), 3), int(df.time.iloc[r[1]]) + L.STEP[tf] - int(t0))
        else:
            res[row] = got
        sc = safer_check(df, st_dir, i, sd)
        if sc is not None:
            chk.append((r_safer, round(float(sc), 3)))
    return sym, res, chk


def main():
    tfs = sys.argv[1:] or ["1D", "4H", "8H", "12H"]
    top = json.loads((Path(__file__).parent / "research" / "long" / "top100_by_month.json").read_text())
    full = {L.base_of(s): s for d in top.values() for s in d}
    OUT.mkdir(parents=True, exist_ok=True)
    checks = json.loads((OUT / "check.json").read_text()) if (OUT / "check.json").exists() else {}
    for tf in tfs:
        t0 = time.time()
        d = json.loads((SRC / f"lab_{tf.lower()}.json").read_text())
        c = d["cols"]
        by = {}
        for q, (t, sym, side) in enumerate(zip(c["t"], c["sym"], c["side"])):
            by.setdefault(sym, []).append((q, t, side, c["R_safer"][q]))
        allres, allchk = {}, []
        with cf.ThreadPoolExecutor(4) as ex:
            futs = [ex.submit(coin, full.get(b, b + "USDT"), tf, sigs) for b, sigs in by.items()]
            for z, f in enumerate(cf.as_completed(futs)):
                try:
                    sym, res, chk = f.result()
                except Exception as e:
                    print("fail", e, flush=True); continue
                allres.update(res); allchk += chk
                if z % 25 == 0:
                    print(tf, z, "of", len(futs), "coins", round(time.time() - t0), "s", flush=True)
        keep = sorted(allres)
        out = {k_: [v[q] for q in keep] for k_, v in c.items()}
        for name, *_ in FIB:
            out["R_" + name] = [allres[q][name][0] for q in keep]
            out["x_" + name] = [allres[q][name][1] for q in keep]
        meta = dict(d["meta"], rows=len(keep), exits=d["meta"]["exits"] + [f[0] for f in FIB], fib_made=pd.Timestamp.utcnow().isoformat(timespec="minutes"))
        (OUT / f"lab_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": out}, separators=(",", ":")))
        diff = np.array([abs(a - b) for a, b in allchk]) if allchk else np.array([1.0])
        checks[tf] = {"rows_before": len(c["t"]), "rows_after": len(keep), "safer_checked": len(allchk),
                      "safer_match_within_0.05R": float((diff <= 0.05).mean()), "safer_mean_abs_diff_R": float(diff.mean())}
        (OUT / "check.json").write_text(json.dumps(checks, indent=1))
        print(tf, "done", checks[tf], round(time.time() - t0), "s", flush=True)


if __name__ == "__main__":
    main()
