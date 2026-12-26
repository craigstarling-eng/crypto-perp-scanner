"""Liquidity levels on the live 1D rule (3 of 5 + any 2 trend filters), top 30, last year held back.
Stop clusters come from confirmed swing highs/lows (3 candles each side, only known 3 candles later, so no peeking).
Equal highs/lows = two or more swing points within a quarter ATR of each other.
Estimated liquidation zones use volume as a stand-in for new positions over the last 30 candles at 10x, 25x and 50x."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import CANDIDATES
from scanner import config as C
from scanner.data import klines, universe
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
K = 3


def sim(df, i, side, stop, tp1, tp2, limit=30):
    o, h, l, c = (df[k].values for k in ("open", "high", "low", "close"))
    n = len(df)
    if i + 1 >= n:
        return None
    s = 1 if side == "LONG" else -1
    e = o[i + 1]
    risk = s * (e - stop)
    if risk <= 0 or s * (tp1 - e) <= 0 or s * (tp2 - tp1) < 0:
        return None
    R = lambda px: s * (px - e) / risk
    frac, got, cur, half = 1.0, 0.0, stop, False
    end = min(i + 1 + limit, n)
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            got += frac * R(o[j] if s * (o[j] - cur) < 0 else cur); frac = 0; break
        if not half and s * (fav - tp1) >= 0:
            got += 0.5 * R(tp1); frac, half, cur = 0.5, True, e
        if s * (fav - tp2) >= 0:
            got += frac * R(tp2); frac = 0; break
    if frac:
        got += frac * R(c[end - 1])
    return got - C.FEE_ROUND_TRIP * e / risk


def pivots(df):
    h, l = df.high.values, df.low.values
    ph, pl = np.zeros(len(df), bool), np.zeros(len(df), bool)
    for j in range(K, len(df) - K):
        ph[j] = h[j] == h[j - K:j + K + 1].max()
        pl[j] = l[j] == l[j - K:j + K + 1].min()
    return ph, pl


def levels_before(df, ph, pl, i, look=120):
    """Swing highs/lows confirmed by candle i (pivot index j <= i-K)."""
    lo = max(0, i - look)
    js = np.arange(lo, i - K + 1)
    return df.high.values[js[ph[js]]], df.low.values[js[pl[js]]]


def cluster(levels, atr):
    """Prices with at least one other swing point within atr/4 (equal highs or lows)."""
    out = []
    for p in levels:
        if (np.abs(levels - p) <= atr / 4).sum() >= 2:
            out.append(p)
    return np.array(out)


def liq_weights(df, i, entry, side, risk):
    """Volume-weighted estimated liquidation prices of positions opened in the last 30 candles."""
    k0 = max(0, i - 30)
    closes, vols = df.close.values[k0:i + 1], df.volume.values[k0:i + 1]
    s = 1 if side == "LONG" else -1
    toward, against = 0.0, 0.0
    for L in (10, 25, 50):
        long_liq, short_liq = closes * (1 - 1 / L), closes * (1 + 1 / L)
        opp, same = (short_liq, long_liq) if s == 1 else (long_liq, short_liq)
        dist_opp, dist_same = s * (opp - entry) / risk, s * (same - entry) / risk
        toward += vols[(dist_opp >= 1) & (dist_opp <= 4)].sum()
        against += vols[(dist_same <= 0) & (dist_same >= -1.2)].sum()
    return toward, against


def main():
    coins, _ = universe(top_n=30)
    cut = pd.Timestamp.utcnow() - pd.Timedelta(days=365)
    rows = []
    for c in coins[:30]:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        ph, pl = pivots(df)
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cl = sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        cs = sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        for side, mask in (("LONG", df.fresh_long & warm & cl), ("SHORT", df.fresh_short & warm & cs)):
            s = 1 if side == "LONG" else -1
            for i in np.flatnonzero(mask.values):
                i = int(i)
                a = df.atr.values[i]
                if i + 1 >= len(df) or not np.isfinite(a):
                    continue
                cl_, e = df.close.values[i], df.open.values[i + 1]
                d = C.ATR_STOP_MULT * a
                stop = cl_ - s * d
                r = {"symbol": c["symbol"], "side": side, "dt": df.dt.iloc[i], "time": int(df.time.iloc[i])}
                r["base"] = sim(df, i, side, stop, cl_ + s * 2 * d, cl_ + s * 3 * d)
                highs, lows = levels_before(df, ph, pl, i)
                behind = lows if s == 1 else highs      # liquidity on the stop side
                ahead = highs if s == 1 else lows       # liquidity on the target side
                # B: stop just past the nearest swing point behind entry (within 3 ATR)
                cands = behind[(s * (e - behind) > 0) & (np.abs(e - behind) <= 3 * a)]
                if len(cands):
                    lvl = cands.max() if s == 1 else cands.min()
                    st2 = lvl - s * 0.25 * a
                    rk = s * (e - st2)
                    r["stop_past"] = sim(df, i, side, st2, e + s * 2 * rk, e + s * 3 * rk)
                else:
                    r["stop_past"] = r["base"]
                # C: final target into the nearest equal highs/lows ahead, if 2R to 8R away
                rk = s * (e - stop)
                eq = cluster(ahead, a)
                pool = eq if len(eq) else ahead
                tgt = pool[(s * (pool - e) >= 2 * rk) & (s * (pool - e) <= 8 * rk)] if rk > 0 else np.array([])
                t2 = (tgt.min() if s == 1 else tgt.max()) - s * 0.1 * a if len(tgt) else cl_ + s * 3 * d
                r["target_liq"] = sim(df, i, side, stop, cl_ + s * 2 * d, max(t2, cl_ + 2 * d) if s == 1 else min(t2, cl_ - 2 * d))
                # D: skip if equal highs/lows sit between entry and the 2R target (a wall in the way)
                wall = eq[(s * (eq - e) > 0) & (s * (eq - (cl_ + s * 2 * d)) < 0)] if len(eq) else []
                r["no_wall"] = len(wall) == 0
                # E: estimated liquidation magnet
                if rk > 0:
                    tw, ag = liq_weights(df, i, e, side, rk)
                    r["magnet"] = tw > ag
                else:
                    r["magnet"] = False
                rows.append(r)
    t = pd.DataFrame(rows).dropna(subset=["base"])
    t["exit_time"] = t["time"]
    IS, OOS = t[t.dt < cut], t[t.dt >= cut]
    st = lambda x, col="base": stats(x.dropna(subset=[col]), col) if len(x) else {"trades": 0}
    bi, bo = st(IS), st(OOS)
    table = []

    def add(name, a, b, kind):
        if kind == "baseline":
            keep = "baseline"
        else:
            keep = "yes" if (a.get("trades", 0) and b.get("trades", 0) >= 20 and a["avgR"] > bi["avgR"] and b["avgR"] > bo["avgR"]
                             and b["maxDD_R"] >= bo["maxDD_R"] * (1.1 if kind == "exit" else 1.0)) else ""
        table.append({"test": name, "IS trades": a.get("trades"), "IS avgR": a.get("avgR"), "IS DD": a.get("maxDD_R"),
                      "OOS trades": b.get("trades"), "OOS avgR": b.get("avgR"), "OOS DD": b.get("maxDD_R"), "keep": keep})
        return keep == "yes"

    add("Live rule as it is (1.5 ATR stop, 2R/3R)", bi, bo, "baseline")
    k1 = add("Stop just past the nearest swing low/high", st(IS, "stop_past"), st(OOS, "stop_past"), "exit")
    k2 = add("Final target into the nearest equal highs/lows", st(IS, "target_liq"), st(OOS, "target_liq"), "exit")
    k3 = add("Skip if equal highs/lows sit before TP1", st(IS[IS.no_wall]), st(OOS[OOS.no_wall]), "filter")
    k4 = add("Only when estimated liquidations pull toward the target", st(IS[IS.magnet]), st(OOS[OOS.magnet]), "filter")
    keep = [n for n, k in zip(["stop past swing", "target into liquidity", "skip wall before TP1", "liquidation magnet"], [k1, k2, k3, k4]) if k]
    md = ["# Liquidity levels (live 1D rule, top 30)", "", f"Held out: signals since {cut:%Y-%m-%d}.", "",
          pd.DataFrame(table).to_markdown(index=False), "", f"Kept: {', '.join(keep) or 'none'}"]
    (OUT / "liquidity.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "liquidity.json").write_text(json.dumps({"rows": table, "keep": keep, "cut": f"{cut:%Y-%m-%d}"},
                                                   default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print("\n".join(md))


if __name__ == "__main__":
    main()
