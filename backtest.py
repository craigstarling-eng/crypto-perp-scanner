"""Backtest the 3-of-5 rule per timeframe on the current top 30.

Rules tested, same as the live alert:
  - Enter at the next candle's open after a fresh signal.
  - Stop 1.5 x ATR(14) from the signal close, targets at 2R and 3R.
  - Three exit styles: all out at 2R, all out at 3R, and half at 2R then stop to entry, rest at 3R.
  - If a candle touches both stop and target, count the stop (worst case).
  - Time stop after 30 candles, out at the close.
  - 0.1% of position knocked off each trade for fees and slippage. Funding ignored.
Results are in R (1R = the amount you risk). At 1% risk per trade, 1R = 1% of the account.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from scanner import config as C
from scanner.data import klines, universe
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
HISTORY = {"1D": 1500, "4H": 4400, "1H": 8760}   # about 4 years, 2 years, 1 year
TIME_STOP = 30


def simulate(df: pd.DataFrame, i: int, side: str):
    """Signal on candle i. Returns dict of R results per exit style, or None if skipped."""
    if i + 1 >= len(df):
        return None
    sig = df.iloc[i]
    dist = C.ATR_STOP_MULT * sig["atr"]
    if not np.isfinite(dist) or dist <= 0:
        return None
    sgn = 1 if side == "LONG" else -1
    stop = sig["close"] - sgn * dist
    t2 = sig["close"] + sgn * C.TARGETS_R[0] * dist
    t3 = sig["close"] + sgn * C.TARGETS_R[1] * dist
    entry = df.iloc[i + 1]["open"]
    risk = sgn * (entry - stop)
    if risk <= 0 or sgn * (t2 - entry) <= 0:
        return None  # gapped through the stop or the first target before we could get in
    cost = C.FEE_ROUND_TRIP * entry / risk

    def R(px):
        return sgn * (px - entry) / risk

    res = {}
    for style in ("2R", "3R", "split"):
        open_frac, realised, cur_stop, took_half = 1.0, 0.0, stop, False
        end = min(i + 1 + TIME_STOP, len(df))
        exit_j = end - 1
        for j in range(i + 1, end):
            bar = df.iloc[j]
            hi, lo, op = bar["high"], bar["low"], bar["open"]
            adverse = lo if side == "LONG" else hi
            favour = hi if side == "LONG" else lo
            # stop first (worst case)
            if sgn * (adverse - cur_stop) <= 0:
                fill = op if sgn * (op - cur_stop) < 0 else cur_stop  # gap through stop fills at open
                realised += open_frac * R(fill)
                open_frac = 0
                exit_j = j
                break
            target = t2 if style == "2R" else t3
            if style == "split" and not took_half and sgn * (favour - t2) >= 0:
                realised += 0.5 * R(t2)
                open_frac, took_half, cur_stop = 0.5, True, entry
            if sgn * (favour - target) >= 0:
                realised += open_frac * R(target)
                open_frac = 0
                exit_j = j
                break
        if open_frac > 0:
            realised += open_frac * R(df.iloc[end - 1]["close"])
        res[style] = realised - cost
    res["exit_time"] = int(df.iloc[exit_j]["time"])
    return res


def stats(t: pd.DataFrame, col: str) -> dict:
    if t.empty:
        return {"trades": 0}
    r = t.sort_values("exit_time")[col]
    eq = r.cumsum()
    dd = (eq - eq.cummax()).min()
    # longest losing streak
    streak = mx = 0
    for x in r:
        streak = streak + 1 if x <= 0 else 0
        mx = max(mx, streak)
    return {"trades": len(r), "win%": round(100 * (r > 0).mean(), 1), "avgR": round(r.mean(), 3),
            "totalR": round(r.sum(), 1), "maxDD_R": round(dd, 1), "worst_streak": mx,
            "PF": round(r[r > 0].sum() / -r[r <= 0].sum(), 2) if (r <= 0).any() else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", nargs="*", default=C.TIMEFRAMES)
    args = ap.parse_args()

    coins, skipped = universe()
    OUT.mkdir(exist_ok=True)
    lines = ["# Backtest: 3 of 5 indicators, top 30 on MEXC perps", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Coins: {' '.join(c['symbol'] for c in coins)}", ""]
    if skipped:
        lines += [f"No MEXC perp so not included: {' '.join(skipped)}", ""]
    all_trades = []
    app_tables = {}
    for tf in args.tf:
        frames = {}
        for c in coins:
            try:
                df = klines(c["contract"], tf, bars=HISTORY[tf])
                if len(df) >= 150:
                    frames[c["symbol"]] = df
            except Exception as e:
                print(f"warn {c['symbol']} {tf}: {e}")
            time.sleep(0.2)
        first = min((d["dt"].iloc[0] for d in frames.values()), default=None)
        lines += [f"## {tf}", "", f"{len(frames)} coins, data from {first:%Y-%m-%d} (newer coins start later)" if first is not None else "no data", ""]

        table = []
        for k in (2, 3, 4, 5):
            trades = []
            for sym, raw in frames.items():
                df = compute(raw, min_signals=k)
                for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
                    for i in np.flatnonzero(df[col].values):
                        r = simulate(df, int(i), side)
                        if r:
                            cnt = int(df.iloc[i]["n_long" if side == "LONG" else "n_short"])
                            trades.append({"tf": tf, "k": k, "symbol": sym, "side": side, "count": cnt,
                                           "signal_time": int(df.iloc[i]["time"]), **r})
            t = pd.DataFrame(trades)
            if k == C.MIN_SIGNALS:
                all_trades.append(t)
            for style in ("split", "2R", "3R"):
                s = stats(t, style) if not t.empty else {"trades": 0}
                table.append({"rule": f"{k} of 5", "exit": style, **s})
            if k == C.MIN_SIGNALS and not t.empty:
                for side in ("LONG", "SHORT"):
                    s = stats(t[t.side == side], "split")
                    table.append({"rule": f"3 of 5 {side.lower()}s only", "exit": "split", **s})
        lines.append(pd.DataFrame(table).to_markdown(index=False))
        app_tables[tf] = {"from": f"{first:%Y-%m-%d}" if first is not None else None, "coins": len(frames), "rows": table}
        lines.append("")

    lines += ["Exit styles: split = half off at 2R, stop to entry, rest at 3R. 2R/3R = all out there.",
              "maxDD_R = worst peak-to-trough run in R, trades ordered by exit time, all trades taken.",
              "Caveats: current top 30 only (coins that died are missing, which flatters longs),",
              "stop counted first when a candle hits both, funding not included."]
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    app = Path(__file__).parent / "docs" / "data"
    app.mkdir(parents=True, exist_ok=True)
    (app / "backtest.json").write_text(json.dumps({"run": f"{pd.Timestamp.utcnow():%Y-%m-%d}", "tables": app_tables},
                                                  default=lambda o: o.item() if hasattr(o, "item") else None))
    if all_trades:
        t = pd.concat(all_trades)
        t.to_csv(OUT / "trades.csv", index=False)
        # Average R per timeframe / side / signal count, used to rank live alerts.
        st = {}
        for (tf, side, cnt), g in t.groupby(["tf", "side", "count"]):
            st[f"{tf}|{side}|{cnt}"] = {"n": len(g), "avgR": round(float(g["split"].mean()), 3)}
        for (tf, side), g in t.groupby(["tf", "side"]):
            st[f"{tf}|{side}"] = {"n": len(g), "avgR": round(float(g["split"].mean()), 3)}
        (OUT / "stats.json").write_text(json.dumps(st, indent=1))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
