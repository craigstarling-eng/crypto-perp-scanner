"""Web research round (29 Dec, his ask): ideas from Into the Cryptoverse (Benjamin Cowen's free charts) and from
trend-following research, plus CPI release days. Each one is tested as a filter on the live 1D rule
(2 of 4 trend filters, OI/funding/F&G, perp premium skip, size by volatility, safer exit), with 0.2% fees and slippage.
$1,000 at 1% a trade, max 5 open, earlier years vs the held-back last year.
BTC history back to 2011 comes from Bitstamp's free public API (MEXC only goes back a few years)."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from backtest import HISTORY
from ideas_test import sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from factors_test import index_klines, run
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"


def bitstamp_btc():
    rows, start = [], int(pd.Timestamp("2011-09-01", tz="UTC").timestamp())
    while True:
        r = requests.get("https://www.bitstamp.net/api/v2/ohlc/btcusd/", params={"step": 86400, "limit": 1000, "start": start}, timeout=30).json()
        d = (r.get("data") or {}).get("ohlc") or []
        if not d:
            break
        rows += d
        last = int(d[-1]["timestamp"])
        if len(d) < 1000 or last >= time.time() - 2 * 86400:
            break
        start = last + 86400
        time.sleep(0.3)
    df = pd.DataFrame(rows).drop_duplicates("timestamp")
    df["t"] = pd.to_datetime(df.timestamp.astype(int), unit="s", utc=True).dt.normalize()
    return df.set_index("t").close.astype(float).sort_index()


def cowen(btc):
    """Daily BTC gauges, each known at that day's close."""
    days = (btc.index - pd.Timestamp("2009-01-03", tz="UTC")).days.values.astype(float)
    sma350 = btc.rolling(350).mean()   # 50-week average
    raw = (np.log(btc) - np.log(sma350)) * days ** 0.395   # the common open-source version of his simplified risk metric
    risk = (raw - raw.expanding(365).min()) / (raw.expanding(365).max() - raw.expanding(365).min())
    w = btc.resample("W-SUN").last()
    band_sma, band_ema = w.rolling(20).mean(), w.ewm(span=21, adjust=False).mean()
    band = pd.concat([band_sma, band_ema], axis=1).max(axis=1).reindex(btc.index, method="ffill")
    band_lo = pd.concat([band_sma, band_ema], axis=1).min(axis=1).reindex(btc.index, method="ffill")
    slope50 = (sma350 - sma350.shift(7)) / btc   # time derivative of the 50-week average, divided by price
    # log regression: ln(price) on ln(days since genesis), fitted only on data up to each year (no peeking) - refit yearly
    reg = pd.Series(np.nan, index=btc.index)
    for yr in range(2015, btc.index[-1].year + 1):
        m = btc.index < pd.Timestamp(f"{yr}-01-01", tz="UTC")
        if m.sum() < 700:
            continue
        b, a = np.polyfit(np.log(days[m]), np.log(btc.values[m]), 1)
        sd = np.std(np.log(btc.values[m]) - (a + b * np.log(days[m])))
        sel = btc.index.year == yr
        reg[sel] = (np.log(btc.values[sel]) - (a + b * np.log(days[sel]))) / sd
    return pd.DataFrame({"risk": risk, "above_band": btc > band, "below_band": btc < band_lo, "slope50": slope50, "reg_z": reg})


def cpi_days():
    try:
        t = requests.get("https://alfred.stlouisfed.org/release/downloaddates?rid=10&ff=txt", timeout=30).text
        ds = pd.to_datetime([x.strip() for x in t.splitlines() if len(x.strip()) == 10 and x.strip()[4] == "-"], errors="coerce")
        return set(d.date() for d in ds if pd.notna(d))
    except Exception as e:
        print("cpi warn", e); return set()


def main():
    btc = bitstamp_btc()
    print("BTC days from Bitstamp:", len(btc), btc.index[0].date(), "to", btc.index[-1].date())
    cw = cowen(btc)
    now = cw.iloc[-1]
    print("today: risk", round(float(now.risk), 2), "| above bull band", bool(now.above_band), "| 50w slope", round(float(now.slope50) * 1e3, 3), "| log-reg z", round(float(now.reg_z), 2))
    cpi = cpi_days()
    print("CPI release dates:", len(cpi))
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    cache, rows = {}, []
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        if not (L.any() or S.any()):
            continue
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        idx = index_klines(c["contract"], HISTORY["1D"])
        roc30 = (df.close / df.close.shift(30) - 1).values
        roc90 = (df.close / df.close.shift(90) - 1).values
        sma20 = df.close.rolling(20).mean()
        above20 = ((df.close > sma20) & (sma20 > sma20.shift(5))).values
        below20 = ((df.close < sma20) & (sma20 < sma20.shift(5))).values
        ap = (df.atr / df.close).values
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i); day = df.dt.iloc[i].normalize()
                if not extras_ok(c["symbol"], c["contract"], side, day, fg, cache):
                    continue
                if idx is not None and day in idx.index and idx[day] > 0:
                    pr = float(df.close.iloc[i] / idx[day] - 1) * 100
                    if (pr > C.PREM_MAX["1D"]) if side == "LONG" else (pr < -C.PREM_MAX["1D"]):
                        continue
                res = sim(df, st_dir, i, side, "be1_half2_st")
                if res is None:
                    continue
                g, j, e, risk = res
                t_in = int(df.time.iloc[i]) + 86400
                b = cw.loc[day] if day in cw.index else None
                rows.append({"s": c["symbol"], "side": side, "t": t_in, "x": int(df.time.iloc[j]) + 86400, "R": g - C.FEE_ROUND_TRIP * e / risk,
                             "stop_pct": risk / e, "vm": float(np.clip(C.VOL_SIZE_MED / ap[i], 0.5, 2)) if ap[i] > 0 else 1.0,
                             "risk": None if b is None or pd.isna(b.risk) else float(b.risk),
                             "above_band": None if b is None else bool(b.above_band), "below_band": None if b is None else bool(b.below_band),
                             "slope50": None if b is None or pd.isna(b.slope50) else float(b.slope50),
                             "reg_z": None if b is None or pd.isna(b.reg_z) else float(b.reg_z),
                             "roc30": float(roc30[i]) if np.isfinite(roc30[i]) else None, "roc90": float(roc90[i]) if np.isfinite(roc90[i]) else None,
                             "sma20": bool(above20[i]) if side == "LONG" else bool(below20[i]),
                             "cpi": (pd.Timestamp(t_in, unit="s").date() in cpi) or ((pd.Timestamp(t_in, unit="s") + pd.Timedelta(days=1)).date() in cpi)})
    rows.sort(key=lambda r: r["t"])
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    IS, OOS = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
    print("signals", len(rows))
    out = []
    vs = lambda t: t["vm"]
    L_ = lambda r: r["side"] == "LONG"

    def test(group, name, f=lambda r: True):
        a, b = run([r for r in IS if f(r)], vs), run([r for r in OOS if f(r)], vs)
        out.append({"group": group, "test": name, "earlier": a, "last_year": b})
        print(f"[{group}] {name} | earlier: {a} | last year: {b}")

    test("base", "Live daily rule filters, premium skip, size by volatility (no best-2-a-day cap)")
    for hi in (0.5, 0.6, 0.7):
        test("cowen risk", f"Longs only while BTC risk is under {hi}", lambda r, hi=hi: not L_(r) or r["risk"] is None or r["risk"] < hi)
    test("cowen risk", "Longs under 0.6 risk, shorts over 0.4", lambda r: r["risk"] is None or (r["risk"] < 0.6 if L_(r) else r["risk"] > 0.4))
    test("cowen band", "Longs only above the bull market support band, shorts only below it",
         lambda r: r["above_band"] is None or (r["above_band"] if L_(r) else r["below_band"]))
    test("cowen band", "Skip longs below the bull market support band", lambda r: r["above_band"] is None or not L_(r) or not r["below_band"])
    test("cowen slope", "Longs only while BTC's 50-week average is rising, shorts while falling",
         lambda r: r["slope50"] is None or ((r["slope50"] > 0) == L_(r)))
    test("cowen logreg", "Skip longs when BTC is more than 1 band above its log regression line",
         lambda r: r["reg_z"] is None or not L_(r) or r["reg_z"] < 1)
    test("cowen logreg", "Longs only when BTC is below its log regression line", lambda r: r["reg_z"] is None or not L_(r) or r["reg_z"] < 0)
    test("momentum", "Coin's own 30-day return agrees with the trade", lambda r: r["roc30"] is None or ((r["roc30"] > 0) == L_(r)))
    test("momentum", "Coin's own 90-day return agrees with the trade", lambda r: r["roc90"] is None or ((r["roc90"] > 0) == L_(r)))
    test("momentum", "Price on the right side of a rising/falling 20-day average", lambda r: r["sma20"])
    test("macro", "Skip entries on or the day before a CPI release", lambda r: not r["cpi"])
    OUT.mkdir(exist_ok=True)
    (OUT / "web_ideas.json").write_text(json.dumps({"cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "today": {k: (None if pd.isna(v) else (bool(v) if isinstance(v, (bool, np.bool_)) else float(v))) for k, v in now.items()},
                                                    "signals": len(rows), "rows": out}, indent=1, default=str))


if __name__ == "__main__":
    main()
