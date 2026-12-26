"""Five ideas on the live 1D rule, top 100, judged on the held-back last year. $1,000 at 1% a trade,
profits reinvested, max 5 open. Live rule = fresh 3 of 5 + any 2 of 4 trend filters + OI, funding, Fear & Greed.
1. BTC trend: longs only with BTC above its 200-day EMA, shorts only below.
2. Exits: Supertrend flip (live) vs half off early then Supertrend or an ATR trail on the rest.
3. A-setups (market structure agrees) at 2% vs the rest at 1%, only if they win more on the first period.
4. Fees: 0.1% round trip (market orders + slippage, what we use) vs 0.05% (limit entry) vs 0.02% (limit both ends).
5. Coins that made money with the rule on the first period only."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from indicators_test import CANDIDATES, supertrend
from live_backtest import extras_ok
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed
from scanner.signals import compute
from structure_test import structure

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
EXITS = ["st", "half2_st", "half15_trail", "be1_half2_st"]
FEES = [0.001, 0.0005, 0.0002]


def sim(df, st_dir, i, side, style):
    """Returns (gross R, exit index, entry, risk). Fees are taken off later so each fee level reuses the same path."""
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
    tgt = lambda r: e + s * r * risk
    frac, got, cur, half, peak = 1.0, 0.0, stop, False, e
    first_tp = 1.5 if style == "half15_trail" else 2.0
    end = min(i + 1 + C.ST_TIME_STOP, n)
    if end - (i + 1) < C.ST_TIME_STOP and end == n:
        pass
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            return got + frac * R(fill), j, e, risk
        if style == "be1_half2_st" and s * (fav - tgt(1)) >= 0 and s * (e - cur) > 0:
            cur = e
        if style != "st" and not half and s * (fav - tgt(first_tp)) >= 0:
            got += 0.5 * R(tgt(first_tp)); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
        peak = max(peak, c[j]) if s == 1 else min(peak, c[j])
        if style == "half15_trail" and half and np.isfinite(a[j]):
            cand = peak - s * 2 * a[j]
            if s * (cand - cur) > 0:
                cur = cand
        if style in ("st", "half2_st", "be1_half2_st") and st_dir[j] == -s:
            return got + frac * R(c[j]), j, e, risk
    if end == n and end - (i + 1) < C.ST_TIME_STOP:
        return None  # still open
    return got + frac * R(c[end - 1]), end - 1, e, risk


def run(trades, col, risk_fn=lambda t: 1.0):
    ev = []
    for k, t in enumerate(trades):
        ev += [(t["t"], 1, k), (t["x_" + col.split("|")[0]], 0, k)]
    ev.sort(key=lambda z: (z[0], z[1]))
    bal = peak = 1000.0; dd = 0.0; stake = {}; open_ = set(); taken = []
    for ts, kind, k in ev:
        if kind:
            if len(open_) >= C.MAX_OPEN:
                continue
            stake[k] = bal * risk_fn(trades[k]) / 100; open_.add(k); taken.append(k); continue
        if k in open_:
            bal += stake[k] * trades[k][col]; open_.discard(k); peak = max(peak, bal); dd = min(dd, bal / peak - 1)
    rs = [trades[k][col] for k in taken]
    n = len(rs)
    return {"trades": n, "win%": round(100 * sum(r > 0.05 for r in rs) / n, 1) if n else None,
            "avg%": round(float(np.mean(rs)) if n else 0, 3), "end": round(bal), "profit": round(bal - 1000),
            "worst_drop%": round(dd * 100, 1)}


def main():
    coins, _ = universe(top_n=100)
    fg = fear_greed()
    btc = compute(klines("BTC_USDT", "1D", bars=HISTORY["1D"]))
    btc_up = pd.Series((btc.close > btc.close.ewm(span=200, adjust=False).mean()).values, index=btc.dt.dt.normalize())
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
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        su, sd = structure(df)
        for side, m in (("LONG", L), ("SHORT", S)):
            for i in np.flatnonzero(m.values):
                i = int(i); day = df.dt.iloc[i].normalize()
                if not extras_ok(c["symbol"], c["contract"], side, day, fg, cache):
                    continue
                r = {"s": c["symbol"], "side": side, "t": int(df.time.iloc[i]) + 86400,
                     "btc_up": bool(btc_up.get(day, np.nan)) if day in btc_up.index else None,
                     "A": bool(su.iloc[i] if side == "LONG" else sd.iloc[i])}
                ok = True
                for ex in EXITS:
                    res = sim(df, st_dir, i, side, ex)
                    if res is None:
                        ok = False; break
                    g, j, e, risk = res
                    r["x_" + ex] = int(df.time.iloc[j]) + 86400
                    for fee in FEES:
                        r[f"{ex}|{fee}"] = g - fee * e / risk
                if ok:
                    rows.append(r)
    rows.sort(key=lambda r: r["t"])
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    IS, OOS = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
    base = "st|0.001"
    res = []

    def add(test, sub_is, sub_oos, col=base, rf=lambda t: 1.0, note=""):
        a, b = run(sub_is, col, rf), run(sub_oos, col, rf)
        res.append({"test": test, "first": a, "held_back": b, "note": note})
        print(test, "| first:", a, "| held back:", b)

    add("Live rule as it is", IS, OOS)
    f = lambda rs: [r for r in rs if r["btc_up"] is None or (r["btc_up"] == (r["side"] == "LONG"))]
    add("1. BTC trend filter", f(IS), f(OOS))
    for ex, name in (("half2_st", "Half off at 2x risk, Supertrend on the rest"),
                     ("half15_trail", "Half off at 1.5x risk, 2 ATR trail on the rest"),
                     ("be1_half2_st", "Stop to entry at 1x, half off at 2x, Supertrend on the rest")):
        add("2. " + name, IS, OOS, col=f"{ex}|0.001")
    a_is = [r for r in IS if r["A"]]; n_is = [r for r in IS if not r["A"]]
    ai, ni = run(a_is, base), run(n_is, base)
    a_better = (ai["avg%"] or 0) > (ni["avg%"] or 0) and (ai["win%"] or 0) > (ni["win%"] or 0)
    add("3a. A-setups only (for comparison)", a_is, [r for r in OOS if r["A"]])
    add("3b. Rest only (for comparison)", n_is, [r for r in OOS if not r["A"]])
    add("3. A-setups at 2%, the rest at 1%", IS, OOS, rf=lambda t: 2.0 if t["A"] else 1.0,
        note="A-setups beat the rest on the first period" if a_better else "A-setups did NOT beat the rest on the first period")
    for fee, name in ((0.0005, "limit order to get in (0.05%)"), (0.0002, "limit orders both ends (0.02%)")):
        add("4. Fees: " + name, IS, OOS, col=f"st|{fee}")
    per = pd.DataFrame([{"s": r["s"], "R": r[base]} for r in IS]).groupby("s")["R"].agg(["mean", "count"]) if IS else None
    good = set(per[(per["count"] >= 3) & (per["mean"] > 0)].index) if per is not None else set()
    add(f"5. Only coins that made money on the first period ({len(good)} coins)", [r for r in IS if r["s"] in good],
        [r for r in OOS if r["s"] in good], note="first-period result is flattered by picking the winners")
    out = {"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"),
           "cut": pd.Timestamp(cut, unit="s").strftime("%Y-%m-%d"), "rows": res, "good_coins": sorted(good)}
    OUT.mkdir(exist_ok=True)
    (OUT / "ideas.json").write_text(json.dumps(out, indent=1, default=str))
    (APP / "ideas.json").write_text(json.dumps(out, separators=(",", ":"), default=str))


if __name__ == "__main__":
    main()
