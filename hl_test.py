"""Hyperliquid HIP-3 perps (stocks, indexes, commodities run by outside builders): does the live rule hold up there?
Public data only (api.hyperliquid.xyz/info). No account, no trading.
1D: fresh 3 of 5 + any 2 of the 4 trend filters + funding not crowded (open interest has no free history here,
Fear & Greed is a crypto index, so both are left out). Exit on Supertrend flip with the hard ATR stop.
4H: slow settings, plain 3 of 5, stop to entry once up the risk, half at TP1, rest at TP2.
Max 5 open per timeframe, $1,000 at 1% a trade, profits reinvested. Fees tested at 0.1% and 0.2% round trip."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from indicators_test import CANDIDATES, supertrend
from scanner import config as C
from scanner import paper
from scanner.signals import compute, trade_plan

API = "https://api.hyperliquid.xyz/info"
OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
STEP = {"1D": 86400, "4H": 14400}
IV = {"1D": "1d", "4H": "4h"}
WARM = 60   # these markets are young, so start once the slowest indicator (52 bars) has data


def post(body, tries=4):
    for k in range(tries):
        try:
            r = requests.post(API, json=body, timeout=30)
            if r.status_code == 429:
                time.sleep(2 + 3 * k); continue
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if k == tries - 1:
                raise
            time.sleep(1 + k)


def markets():
    dexes = [d for d in (post({"type": "perpDexs"}) or []) if d and d.get("name")]
    out = []
    for d in dexes:
        try:
            meta = post({"type": "metaAndAssetCtxs", "dex": d["name"]})
        except Exception as e:
            print("meta fail", d["name"], e); continue
        uni, ctx = meta[0]["universe"], meta[1]
        for a, c in zip(uni, ctx):
            if a.get("isDelisted"):
                continue
            px = float(c.get("markPx") or 0)
            out.append({"dex": d["name"], "dex_full": d.get("fullName") or d["name"], "coin": a["name"],
                        "oi_usd": float(c.get("openInterest") or 0) * px, "vol_usd": float(c.get("dayNtlVlm") or 0)})
        time.sleep(0.2)
    return out


def candles(coin, tf):
    end = int(time.time() * 1000)
    rows, start = [], end - 5000 * STEP[tf] * 1000
    d = post({"type": "candleSnapshot", "req": {"coin": coin, "interval": IV[tf], "startTime": start, "endTime": end}}) or []
    for x in d:
        rows.append((int(x["t"]) // 1000, float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), float(x["v"]) * float(x["c"])))
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"]).drop_duplicates("time").sort_values("time")
    df = df[df["time"] + STEP[tf] <= time.time()].reset_index(drop=True)
    df["dt"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df


def funding(coin, since_ms):
    rows, start = [], since_ms
    for _ in range(20):
        d = post({"type": "fundingHistory", "coin": coin, "startTime": start}) or []
        if not d:
            break
        rows += [(pd.Timestamp(int(x["time"]), unit="ms", tz="UTC"), float(x["fundingRate"])) for x in d]
        if len(d) < 500:
            break
        start = int(d[-1]["time"]) + 1
        time.sleep(0.2)
    if not rows:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    return pd.Series(dict(rows)).sort_index()


def run(trades):
    ev = []
    for k, t in enumerate(trades):
        ev += [(t["t"], 1, k), (t["x"], 0, k)]
    ev.sort(key=lambda e: (e[0], e[1]))
    bal = peak = 1000.0; dd = 0.0; stake = {}
    for ts, kind, k in ev:
        if kind:
            stake[k] = bal * 0.01; continue
        bal += stake[k] * trades[k]["R"]; peak = max(peak, bal); dd = min(dd, bal / peak - 1)
    n = len(trades)
    return {"trades": n, "win%": round(100 * sum(t["R"] > 0.05 for t in trades) / n, 1) if n else None,
            "avg_pct": round(float(np.mean([t["R"] for t in trades])), 3) if n else None,
            "end": round(bal, 2), "profit": round(bal - 1000, 2), "worst_drop%": round(dd * 100, 1)}


def main():
    mk = markets()
    print(len(mk), "HIP-3 markets on", len({m["dex"] for m in mk}), "builders")
    frames = {}
    hist = []
    for m in mk:
        for tf in ("1D", "4H"):
            try:
                df = candles(m["coin"], tf)
            except Exception as e:
                print("candle fail", m["coin"], tf, e); continue
            if len(df) > WARM + 5:
                frames[(m["coin"], tf)] = df
        d1 = frames.get((m["coin"], "1D"))
        hist.append({**m, "since": str(d1.dt.iloc[0].date()) if d1 is not None else None,
                     "days": int(len(d1)) if d1 is not None else 0})
        time.sleep(0.15)
    fund = {}
    out = {"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "markets": hist, "results": {}}
    for fee in (0.001, 0.002):
        C.FEE_ROUND_TRIP = fee
        for tf in ("1D", "4H"):
            cands = []
            for (coin, t_), df in frames.items():
                if t_ != tf:
                    continue
                d = compute(df, profile=C.TF_PROFILE.get(tf, "standard"))
                warm = pd.Series(range(len(d)), index=d.index) >= WARM
                L, S = d.fresh_long & warm, d.fresh_short & warm
                st_dir = None
                if tf == "1D":
                    cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](d)) for n in C.TECH_FILTERS}
                    L = L & (sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
                    S = S & (sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE)
                    up, dn = supertrend(d)
                    st_dir = pd.Series(np.where(up, 1, np.where(dn, -1, 0)), index=d.index)
                for side, msk in (("LONG", L), ("SHORT", S)):
                    for i in np.flatnonzero(msk.values):
                        i = int(i); row = d.iloc[i]
                        if tf == "1D":
                            if coin not in fund:
                                try:
                                    fund[coin] = funding(coin, int(d.time.iloc[0]) * 1000)
                                except Exception:
                                    fund[coin] = pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
                            f = fund[coin][fund[coin].index <= row["dt"] + pd.Timedelta(days=1)]
                            if len(f) and not (f.iloc[-1] <= C.FUNDING_MAX if side == "LONG" else f.iloc[-1] >= -C.FUNDING_MAX):
                                continue
                        p = trade_plan(row, side)
                        t0 = int(row["time"])
                        r = (paper.resolve_st(d, st_dir, t0, STEP[tf], side, p["stop"]) if st_dir is not None
                             else paper.resolve(d, t0, STEP[tf], side, p["stop"], p["tp1"], p["tp2"]))
                        if r.get("status") not in ("win", "loss", "flat"):
                            continue
                        cands.append({"s": coin, "d": side[0], "t": t0 + STEP[tf],
                                      "x": int(pd.Timestamp(r["closed"]).timestamp()), "R": r["R"]})
            cands.sort(key=lambda x: x["t"])
            taken, open_ = [], []
            for tr in cands:
                open_ = [o for o in open_ if o["x"] > tr["t"]]
                if len(open_) >= C.MAX_OPEN:
                    continue
                open_.append(tr); taken.append(tr)
            key = f"{tf}|fee{fee*100:.1f}%"
            res = run(taken)
            res["signals"] = len(cands)
            res["since"] = pd.Timestamp(taken[0]["t"], unit="s").strftime("%Y-%m-%d") if taken else None
            if fee == 0.001:
                res["by_market"] = pd.Series([t["s"] for t in taken]).value_counts().head(15).to_dict() if taken else {}
                out.setdefault("trades", {})[tf] = taken
            out["results"][key] = res
            print(key, {k: v for k, v in res.items() if k != "by_market"})
    OUT.mkdir(exist_ok=True); APP.mkdir(parents=True, exist_ok=True)
    (OUT / "hyperliquid.json").write_text(json.dumps(out, indent=1, default=str))
    (APP / "hl.json").write_text(json.dumps(out, separators=(",", ":"), default=str))
    days = sorted(h["days"] for h in hist)
    print("history days: median", days[len(days) // 2] if days else 0, "max", days[-1] if days else 0)
    for h in sorted(hist, key=lambda h: -h["vol_usd"])[:25]:
        print(h["dex"], h["coin"], h["since"], h["days"], round(h["vol_usd"] / 1e6, 1), "M/day")


if __name__ == "__main__":
    main()
