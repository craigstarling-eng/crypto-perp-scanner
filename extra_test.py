"""Three more tests (his "All three", 2 Jan). Research only, the app never loads this.
Takes the signals in research/long/lab_*.json (Binance perps from 2020, point in time top 100), re-downloads the candles
(with Binance's taker buy volume), and adds columns so the app's maths can re-test the same bots:
  ATR trailing stop (Chandelier): like "safer" (stop to entry at 1x risk, half off at 2x), but the rest is closed by a stop
    trailing the best close since entry by m x ATR instead of a Supertrend flip: ch2, ch3. ch3f trails the whole trade (no half off).
  Taker volume: tb1 = taker buy share of volume on the signal candle, tb5 = over the last 5 candles (0.5 = even).
  RSI and MACD: sg = which of the 5 signals agree (RSI 1, MACD 2, EMA 4, BB 8, VOL 16); rs = RSI value; mc = 1 if the MACD line
    is on the trade's side of its signal line, mz = 1 if it's also on the trade's side of zero.
Writes research/extra/lab_<tf>.json and research/extra/check.json."""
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
from scanner.indicators import macd
from scanner.signals import compute, NAMES

SRC = Path(__file__).parent / "research" / "long"
OUT = Path(__file__).parent / "research" / "extra"
CH = [("ch2", 2.0, True), ("ch3", 3.0, True), ("ch3f", 3.0, False)]


def klines_tb(keys):
    parts = [d for d in L.fetch_many(keys) if d is not None and len(d)]
    if not parts:
        return pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume", "tbv"])
    out = []
    for d in parts:
        v = d.iloc[:, [0, 1, 2, 3, 4, 5, 9]].copy()
        v.columns = ["time", "open", "high", "low", "close", "volume", "tbv"]
        out.append(v)
    df = pd.concat(out).astype(float)
    t = df["time"].values
    df["time"] = np.where(t > 1e14, t / 1e6, t / 1e3).astype(np.int64)
    return df.drop_duplicates("time").sort_values("time").reset_index(drop=True)


def sim_ch(df, i, side, m, half_off):
    o, h, l, c, a = (df[x].values for x in ("open", "high", "low", "close", "atr"))
    N = len(df)
    if i + 1 >= N or not np.isfinite(a[i]):
        return None
    s = 1 if side == "LONG" else -1
    stop = c[i] - s * C.ATR_STOP_MULT * a[i]
    e = o[i + 1]
    risk = s * (e - stop)
    if risk <= 0:
        return None
    R = lambda px: s * (px - e) / risk
    frac, got, cur, half, peak = 1.0, 0.0, stop, False, e
    end = min(i + 1 + 60, N)
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            return got + frac * R(fill), j
        if s * (fav - (e + s * risk)) >= 0 and s * (e - cur) > 0:
            cur = e
        if half_off and not half and s * (fav - (e + s * 2 * risk)) >= 0:
            got += 0.5 * R(e + s * 2 * risk); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
        peak = max(peak, c[j]) if s == 1 else min(peak, c[j])
        if np.isfinite(a[j]):
            cand = peak - s * m * a[j]
            if s * (cand - cur) > 0:
                cur = cand
    if end == N and end - (i + 1) < 60:
        return None
    return got + frac * R(c[end - 1]), end - 1


def coin(sym, tf, sigs):
    k = klines_tb(L.series_keys("klines", sym, tf.lower()))
    k = k[k["time"] + L.STEP[tf] <= time.time()]
    if len(k):
        k = k[k["time"] >= k["time"].iloc[0] + 7 * 86400]
    k["dt"] = pd.to_datetime(k["time"], unit="s", utc=True)
    k = k.reset_index(drop=True)
    if len(k) < 250:
        return sym, {}, 0, 0
    df = compute(k.copy(), profile=C.TF_PROFILE.get(tf, "standard"))
    P = {"fast": (8, 17, 9), "standard": (12, 26, 9), "slow": (19, 39, 9)}[C.TF_PROFILE.get(tf, "standard")]
    m, ms = macd(df["close"], *P)
    m, ms = m.values, ms.values
    vol, tbv = df["volume"].values, df["tbv"].values
    tb = np.where(vol > 0, tbv / np.where(vol > 0, vol, 1), np.nan)
    tb5 = pd.Series(tbv).rolling(5).sum().values / np.where(pd.Series(vol).rolling(5).sum().values > 0, pd.Series(vol).rolling(5).sum().values, np.nan)
    pos = {int(t): q for q, t in enumerate(df.time.values)}
    res, ok, cntok = {}, 0, 0
    for row, t0, side, cnt in sigs:
        i = pos.get(int(t0) - L.STEP[tf])
        if i is None:
            continue
        sd = "LONG" if side > 0 else "SHORT"
        got = {}
        for name, mult, ho in CH:
            r = sim_ch(df, i, sd, mult, ho)
            if r is None:
                break
            got[name] = (round(float(r[0]), 3), int(df.time.iloc[r[1]]) + L.STEP[tf] - int(t0))
        else:
            p = "L_" if side > 0 else "S_"
            sg = sum((1 << q) for q, n in enumerate(NAMES) if bool(df[p + n].iloc[i]))
            n_here = int(df.n_long.iloc[i] if side > 0 else df.n_short.iloc[i])
            cntok += n_here == cnt
            got["sg"] = sg
            got["rs"] = round(float(df.rsi.iloc[i]), 1) if np.isfinite(df.rsi.iloc[i]) else None
            got["mc"] = int(side * (m[i] - ms[i]) > 0)
            got["mz"] = int(side * (m[i] - ms[i]) > 0 and side * m[i] > 0)
            got["tb1"] = round(float(tb[i]), 4) if np.isfinite(tb[i]) else None
            got["tb5"] = round(float(tb5[i]), 4) if np.isfinite(tb5[i]) else None
            res[row] = got; ok += 1
    return sym, res, ok, cntok


def main():
    tfs = sys.argv[1:] or ["1D", "4H", "8H", "12H"]
    top = json.loads((SRC / "top100_by_month.json").read_text())
    full = {L.base_of(s): s for d in top.values() for s in d}
    OUT.mkdir(parents=True, exist_ok=True)
    checks = json.loads((OUT / "check.json").read_text()) if (OUT / "check.json").exists() else {}
    names = [c[0] for c in CH]
    for tf in tfs:
        t0 = time.time()
        d = json.loads((SRC / f"lab_{tf.lower()}.json").read_text())
        c = d["cols"]
        by = {}
        for q, (t, sym, side, cnt) in enumerate(zip(c["t"], c["sym"], c["side"], c["cnt"])):
            by.setdefault(sym, []).append((q, t, side, cnt))
        allres, nok, ncnt = {}, 0, 0
        with cf.ThreadPoolExecutor(4) as ex:
            futs = [ex.submit(coin, full.get(b, b + "USDT"), tf, sigs) for b, sigs in by.items()]
            for z, f in enumerate(cf.as_completed(futs)):
                try:
                    sym, res, ok, cntok = f.result()
                except Exception as e:
                    print("fail", e, flush=True); continue
                allres.update(res); nok += ok; ncnt += cntok
                if z % 25 == 0:
                    print(tf, z, "of", len(futs), "coins", round(time.time() - t0), "s", flush=True)
        keep = sorted(allres)
        out = {k_: [v[q] for q in keep] for k_, v in c.items()}
        for nm in names:
            out["R_" + nm] = [allres[q][nm][0] for q in keep]
            out["x_" + nm] = [allres[q][nm][1] for q in keep]
        for nm in ("sg", "rs", "mc", "mz", "tb1", "tb5"):
            out[nm] = [allres[q][nm] for q in keep]
        meta = dict(d["meta"], rows=len(keep), exits=d["meta"]["exits"] + names, extra_made=pd.Timestamp.utcnow().isoformat(timespec="minutes"))
        (OUT / f"lab_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": out}, separators=(",", ":")))
        checks[tf] = {"rows_before": len(c["t"]), "rows_after": len(keep), "signal_count_matches": ncnt / max(1, nok)}
        (OUT / "check.json").write_text(json.dumps(checks, indent=1))
        print(tf, "done", checks[tf], round(time.time() - t0), "s", flush=True)


if __name__ == "__main__":
    main()
