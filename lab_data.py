"""Data for the app's backtest lab. Every past fresh 3-of-5 signal on the top 100 (1D: about 4 years, 4H: about 2),
with what each filter said at the time and how four exit styles would have ended. The app then re-tests any mix
of settings on the phone. Public market data only. Writes docs/data/lab_1d.json and lab_4h.json (column lists)."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY
from indicators_test import CANDIDATES, supertrend
from scanner import config as C
from scanner.data import klines, universe
from scanner.extras import fear_greed, funding_history, open_interest_history
from scanner.signals import compute
from structure_test import structure

APP = Path(__file__).parent / "docs" / "data"
STEP = {"1D": 86400, "4H": 14400, "8H": 28800, "12H": 43200}
TFS = ("1D", "4H")   # timeframes build() makes; the long-history test can add 8H/12H
EXITS = ["st", "safer", "targets", "trail"]
TECH = ["Supertrend", "OBV", "Ichimoku cloud", "Range breakout on volume"]


def sim(df, st_dir, i, side, style):
    """Gross result in multiples of the risk, exit bar, and cost per 0.1% fee in the same units."""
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
    first = 1.5 if style == "trail" else 2.0
    end = min(i + 1 + 60, n)
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            return got + frac * R(fill), j, 0.001 * e / risk
        if style in ("safer", "targets") and s * (fav - tgt(1)) >= 0 and s * (e - cur) > 0:
            cur = e
        if style != "st" and not half and s * (fav - tgt(first)) >= 0:
            got += 0.5 * R(tgt(first)); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
        if style == "targets" and s * (fav - tgt(3)) >= 0:
            return got + frac * R(tgt(3)), j, 0.001 * e / risk
        peak = max(peak, c[j]) if s == 1 else min(peak, c[j])
        if style == "trail" and half and np.isfinite(a[j]):
            cand = peak - s * 2 * a[j]
            if s * (cand - cur) > 0:
                cur = cand
        if style in ("st", "safer") and st_dir[j] == -s:
            return got + frac * R(c[j]), j, 0.001 * e / risk
    if end == n and end - (i + 1) < 60:
        return None
    return got + frac * R(c[end - 1]), end - 1, 0.001 * e / risk


def flag(ok):
    return 2 if ok is None else int(bool(ok))


def main():
    coins = []
    for attempt in range(4):   # CoinGecko's free tier can refuse when two jobs run at once
        coins, _ = universe(top_n=100, save=False)
        if len(coins) >= 50:
            break
        print("coin list came back short, retrying", len(coins)); time.sleep(60)
    if len(coins) < 50:
        raise SystemExit("coin list still short, keeping the old Lab data")
    for k, c in enumerate(coins):
        c["rank"] = k + 1
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    allcols = build(coins, cut)
    for tf, cols in allcols.items():
        write(tf, cols, cut, len(coins))


def context():
    fg = fear_greed()
    btc_d = compute(klines("BTC_USDT", "1D", bars=HISTORY["1D"]))
    btc_up = pd.Series((btc_d.close > btc_d.close.ewm(span=200, adjust=False).mean()).values, index=btc_d.dt.dt.normalize())
    return fg, btc_up


def empty_cols():
    cols = {k: [] for k in ("t", "sym", "rank", "side", "cnt", "tv", "oi", "fu", "fg", "A", "btc", "vr", "ap", "pr")}
    for ex in EXITS:
        cols["R_" + ex], cols["x_" + ex] = [], []
    cols["fee"] = []
    return cols


def write(tf, cols, cut, n_coins):
    order = np.argsort(cols["t"], kind="stable")
    out = {k: [v[q] for q in order] for k, v in cols.items()}
    meta = {"tf": tf, "made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "cut": cut, "coins": n_coins,
            "tech": TECH, "exits": EXITS, "rows": len(out["t"])}
    APP.mkdir(parents=True, exist_ok=True)
    if meta["rows"] < 500:
        print(tf, meta["rows"], "signals, too few, keeping the old file"); return False
    (APP / f"lab_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": out}, separators=(",", ":")))
    try:   # tiny file the app checks on open, so it only downloads the big Lab files when they've changed or are needed
        lm_p = APP / "lab_meta.json"
        lm = json.loads(lm_p.read_text()) if lm_p.exists() else {"made": {}}
        lm.setdefault("made", {})[tf] = meta["made"]
        lm_p.write_text(json.dumps(lm))
    except Exception as e:
        print("lab meta warn", e)
    print(tf, meta["rows"], "signals"); return True


def build(coins, cut, ctx=None, deadline=None):
    """Signals for the given coins (each has a "rank"). Stops early at deadline (epoch s); returns cols and how many coins were done."""
    fg, btc_up = ctx or context()
    extras = {}
    res = {}
    for tf in TFS:
        cols = res[tf] = empty_cols()
        for c in coins:
            k = c["rank"] - 1
            try:
                raw = klines(c["contract"], tf, bars=HISTORY.get(tf, HISTORY["1D"]))
            except Exception as e:
                print("warn", tf, c["symbol"], e); continue
            if len(raw) < 250:
                continue
            df = compute(raw, profile=C.TF_PROFILE.get(tf, "standard"))
            warm = pd.Series(range(len(df)), index=df.index) >= 200
            cand = {n: tuple(x.fillna(False).values for x in CANDIDATES[n](df)) for n in TECH}
            up, dn = supertrend(df)
            st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
            su, sd = structure(df)
            vr = (df.volume / df.volume.shift(1).rolling(20).mean()).values
            ap = (df.atr / df.close).values   # ATR as a share of price, for size-by-volatility
            try:   # perp premium vs the spot index at the signal close, for the crowding filter
                ix = klines(c["contract"], tf, bars=HISTORY.get(tf, HISTORY["1D"]), kind="index_price")
                ixc = dict(zip(ix.time.astype(int), ix.close.astype(float)))
            except Exception as e:
                print("index warn", c["symbol"], e); ixc = {}
            if c["symbol"] not in extras:
                try:
                    oi = open_interest_history(c["symbol"])
                except Exception:
                    oi = pd.Series(dtype=float)
                try:
                    fu = funding_history(c["contract"], max_pages=10)
                except Exception:
                    fu = pd.Series(dtype=float)
                extras[c["symbol"]] = (oi if isinstance(oi.index, pd.DatetimeIndex) else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")),
                                       fu if isinstance(fu.index, pd.DatetimeIndex) else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")))
            oi, fu = extras[c["symbol"]]
            for side, m in (("LONG", df.fresh_long & warm), ("SHORT", df.fresh_short & warm)):
                L = side == "LONG"
                for i in np.flatnonzero(m.values):
                    i = int(i)
                    outs = [sim(df, st_dir, i, side, ex) for ex in EXITS]
                    if any(o_ is None for o_ in outs):
                        continue
                    t0 = int(df.time.iloc[i]) + STEP[tf]
                    day = df.dt.iloc[i].normalize()
                    o = oi[oi.index <= day] if len(oi) else oi
                    oi_ok = None if len(o) < 4 else (o.iloc[-1] / o.iloc[-4] - 1) * 100 > C.OI_MIN_CHG
                    f = fu[fu.index <= df.dt.iloc[i] + pd.Timedelta(seconds=STEP[tf])] if len(fu) else fu
                    fu_ok = None if not len(f) else (f.iloc[-1] <= C.FUNDING_MAX if L else f.iloc[-1] >= -C.FUNDING_MAX)
                    g = fg[fg.index <= day]
                    fg_ok = None if not len(g) else (g.iloc[-1] <= C.FG_LONG_MAX if L else g.iloc[-1] >= C.FG_SHORT_MIN)
                    b = btc_up[btc_up.index <= day]
                    btc_ok = None if not len(b) else (bool(b.iloc[-1]) == L)
                    tv = sum((1 << q) for q, n in enumerate(TECH) if cand[n][0 if L else 1][i])
                    cnt = int(df.n_long.iloc[i] if L else df.n_short.iloc[i])
                    cols["t"].append(t0); cols["sym"].append(c["symbol"]); cols["rank"].append(k + 1); cols["side"].append(1 if L else -1)
                    cols["cnt"].append(cnt); cols["tv"].append(tv); cols["oi"].append(flag(oi_ok)); cols["fu"].append(flag(fu_ok))
                    cols["fg"].append(flag(fg_ok)); cols["A"].append(int(bool(su.iloc[i] if L else sd.iloc[i])))
                    cols["btc"].append(flag(btc_ok)); cols["vr"].append(round(float(vr[i]), 2) if np.isfinite(vr[i]) else None)
                    cols["ap"].append(round(float(ap[i]), 4) if np.isfinite(ap[i]) else None)
                    ip = ixc.get(int(df.time.iloc[i]))
                    cols["pr"].append(round((float(df.close.iloc[i]) / ip - 1) * 100, 3) if ip else None)
                    for ex, (g_, j, fee) in zip(EXITS, outs):
                        cols["R_" + ex].append(round(g_, 3)); cols["x_" + ex].append(int(df.time.iloc[j]) + STEP[tf] - t0)
                    cols["fee"].append(round(fee, 4))
            time.sleep(0.05)
    return res


PARTS = APP / "lab_parts"


def monthly_step(budget_s=150, per_step=6):
    """Monthly rescan, a few coins at a time inside the hourly scan (its job has a 10 minute limit).
    Runs when the Lab data is from an earlier month; once every coin is done it rewrites lab_1d/lab_4h,
    and the app picks a fresh top 10 for each timeframe from them. Returns a short status line."""
    month = pd.Timestamp.utcnow().strftime("%Y-%m")
    f1 = APP / "lab_1d.json"
    if f1.exists() and json.loads(f1.read_text())["meta"]["made"][:7] == month:
        fs = APP / "lab_styles.json"
        if fs.exists() and json.loads(fs.read_text()).get("made", "")[:7] == month:
            return None
        import lab_styles
        lab_styles.main()
        return "monthly rescan: breakout styles rebuilt"
    PARTS.mkdir(parents=True, exist_ok=True)
    st_f = PARTS / "state.json"
    st = json.loads(st_f.read_text()) if st_f.exists() else {}
    if st.get("month") != month:
        coins, _ = universe(top_n=100, save=False)
        if len(coins) < 50:
            return f"monthly rescan: coin list short ({len(coins)}), will retry next hour"
        for p_ in PARTS.glob("part_*.json"):
            p_.unlink()
        st = {"month": month, "cut": int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp()),
              "coins": [{k: c[k] for k in ("symbol", "contract")} | {"rank": i + 1} for i, c in enumerate(coins)], "next": 0}
    t_end = time.time() + budget_s
    ctx = None
    while st["next"] < len(st["coins"]) and time.time() < t_end:
        chunk = st["coins"][st["next"]:st["next"] + per_step]
        ctx = ctx or context()
        res = build(chunk, st["cut"], ctx)
        (PARTS / f"part_{st['next']:03d}.json").write_text(json.dumps(res, separators=(",", ":")))
        st["next"] += len(chunk)
        st_f.write_text(json.dumps(st))
    if st["next"] < len(st["coins"]):
        return f"monthly rescan: {st['next']} of {len(st['coins'])} coins done"
    merged = {tf: empty_cols() for tf in ("1D", "4H")}
    for p_ in sorted(PARTS.glob("part_*.json")):
        part = json.loads(p_.read_text())
        for tf in merged:
            for k in merged[tf]:
                merged[tf][k] += part[tf][k]
    ok = all(write(tf, merged[tf], st["cut"], len(st["coins"])) for tf in merged)
    for p_ in PARTS.glob("part_*.json"):
        p_.unlink()
    st_f.unlink()
    return "monthly rescan: Lab data rebuilt" if ok else "monthly rescan: too few signals, kept the old data"


if __name__ == "__main__":
    main()
