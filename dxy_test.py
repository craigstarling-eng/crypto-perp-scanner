"""DXY (US dollar index) ideas on BTC, $1,000 at 1% a trade, profits reinvested, 0.1% fees, judged on the held-back
last year. Dollar prices are free daily closes (Yahoo DX-Y.NYB, FRED broad dollar index if that fails).
1. Daily flip: dollar up on the day -> short BTC for the next day, dollar down -> long. 1.5 ATR hard stop.
2. Slow: long BTC while the dollar is below its 50-day average, short while above. Re-enter the next day if stopped.
3. Filter: the scanner's own 1D signals (live rule, safer exit), longs only when the dollar is below its 50-day
   average, shorts only when above. On BTC alone and on the whole top 100."""
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from backtest import HISTORY
from ideas_test import run, sim
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
FEE = 0.001
COL = "be1_half2_st|0.001"


def dollar():
    try:
        r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB",
                         params={"range": "10y", "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        j = r.json()["chart"]["result"][0]
        s = pd.Series(j["indicators"]["quote"][0]["close"],
                      index=pd.to_datetime(j["timestamp"], unit="s", utc=True).normalize()).dropna()
        s = s[~s.index.duplicated(keep="last")]
        if len(s) > 500:
            return s, "DXY (Yahoo)"
    except Exception as e:
        print("yahoo failed", e)
    r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": "DTWEXBGS"}, timeout=30)
    d = pd.read_csv(io.StringIO(r.text))
    d.columns = ["date", "v"]
    d = d[d.v != "."]
    return pd.Series(d.v.astype(float).values, index=pd.to_datetime(d.date, utc=True)), "Broad dollar index (FRED)"


def day_trade(btc, i, side, hold_to):
    """Enter at the open after bar i, hard stop 1.5 ATR, out at the open of bar hold_to (or the stop)."""
    o, h, l, c, a = (btc[k].values for k in ("open", "high", "low", "close", "atr"))
    if hold_to >= len(btc) or not np.isfinite(a[i]):
        return None
    s = 1 if side == "LONG" else -1
    e = o[i + 1]; stop = e - s * C.ATR_STOP_MULT * a[i]; risk = s * (e - stop)
    for j in range(i + 1, hold_to):
        adv = l[j] if s == 1 else h[j]
        if s * (adv - stop) <= 0:
            fill = o[j] if s * (o[j] - stop) < 0 else stop
            return s * (fill - e) / risk - FEE * e / risk, j + 1
    return s * (o[hold_to] - e) / risk - FEE * e / risk, hold_to


def main():
    dxy, src = dollar()
    print("dollar data:", src, dxy.index[0].date(), "to", dxy.index[-1].date(), len(dxy), "days")
    sma = dxy.rolling(50).mean()
    chg = dxy.diff()
    btc = compute(klines("BTC_USDT", "1D", bars=HISTORY["1D"]))
    day = btc.dt.dt.normalize()
    asof = lambda ser, d: (ser[ser.index <= d].iloc[-1] if (ser.index <= d).any() else np.nan)
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    T = btc.time.values
    res = []

    def report(name, trades):
        IS, OOS = [t for t in trades if t["t"] < cut], [t for t in trades if t["t"] >= cut]
        a, b = run(IS, "R"), run(OOS, "R")
        res.append({"test": name, "first": a, "held_back": b}); print(name, "| first:", a, "| held back:", b)

    # 1. daily flip, only on days with a fresh dollar close for that date
    tr = []
    for i in range(200, len(btc) - 2):
        d = day.iloc[i]
        if d not in chg.index or not np.isfinite(chg.loc[d]) or chg.loc[d] == 0:
            continue
        side = "SHORT" if chg.loc[d] > 0 else "LONG"
        r = day_trade(btc, i, side, i + 2)
        if r:
            tr.append({"t": int(T[i + 1]), "x_R": int(T[min(r[1], len(T) - 1)]), "R": r[0]})
    report("1. Daily flip: dollar up, short BTC; dollar down, long", tr)

    # 2. regime: dollar vs its 50-day average
    reg = np.array([np.sign(asof(sma, d) - asof(dxy, d)) if np.isfinite(asof(sma, d)) else 0 for d in day])  # +1 = dollar below avg = long
    tr, i = [], 200
    while i < len(btc) - 2:
        if reg[i] == 0:
            i += 1; continue
        j = i + 1
        while j < len(btc) - 1 and reg[j] == reg[i]:
            j += 1
        r = day_trade(btc, i, "LONG" if reg[i] > 0 else "SHORT", min(j + 1, len(btc) - 1))
        if r is None:
            break
        tr.append({"t": int(T[i + 1]), "x_R": int(T[min(r[1], len(T) - 1)]), "R": r[0]})
        i = max(r[1] - 1, i + 1) if r[1] <= j else j
    report("2. Slow: long BTC while the dollar is under its 50-day average, short above", tr)

    # 3. filter on the scanner's own signals
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    cache, sig = {}, []
    for c in coins:
        try:
            raw = btc if c["symbol"] == "BTC" else klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) < 250:
            continue
        df = raw if c["symbol"] == "BTC" else compute(raw)
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        L = df.fresh_long & warm & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        S = df.fresh_short & warm & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i); d = df.dt.iloc[i].normalize()
                if not extras_ok(c["symbol"], c["contract"], side, d, fg, cache):
                    continue
                rr = sim(df, st_dir, i, side, "be1_half2_st")
                if rr is None:
                    continue
                g, j, e, risk = rr
                s_, a_ = asof(sma, d), asof(dxy, d)
                sig.append({"s": c["symbol"], "t": int(df.time.iloc[i]) + 86400, "x_be1_half2_st": int(df.time.iloc[j]) + 86400,
                            COL: g - FEE * e / risk,
                            "ok": None if not np.isfinite(s_) else bool((a_ < s_) == (side == "LONG"))})
    sig.sort(key=lambda r: r["t"])
    for name, rows in (("BTC", [r for r in sig if r["s"] == "BTC"]), ("top 100", sig)):
        IS, OOS = [t for t in rows if t["t"] < cut], [t for t in rows if t["t"] >= cut]
        for lab, f in (("scanner signals as they are", lambda r: True), ("with the dollar filter", lambda r: r["ok"] is not False)):
            a, b = run([t for t in IS if f(t)], COL), run([t for t in OOS if f(t)], COL)
            nm = f"3. {name}: {lab}"
            res.append({"test": nm, "first": a, "held_back": b}); print(nm, "| first:", a, "| held back:", b)
    hold = btc[btc.time >= cut]
    print("BTC buy and hold over the held-back year:", round((hold.close.iloc[-1] / hold.open.iloc[0] - 1) * 100, 1), "%")
    OUT.mkdir(exist_ok=True)
    (OUT / "dxy.json").write_text(json.dumps({"source": src, "cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "rows": res}, indent=1, default=str))


if __name__ == "__main__":
    main()
