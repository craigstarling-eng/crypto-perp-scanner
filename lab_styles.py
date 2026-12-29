"""Trading style presets for the app's backtest lab: daily breakout styles (from the breakout tests) on the top 100,
(1 hour dropped 29 Dec). Each trade: entry time, exit time, result after fees and slippage
 in multiples of the risk, side, coin rank. Writes docs/data/lab_styles.json."""
import json
import time
from pathlib import Path

import pandas as pd

from backtest import HISTORY
from breakout_test import breakout_trades
from scanner.data import klines, universe
from scanner.signals import compute

APP = Path(__file__).parent / "docs" / "data"
STYLES = [("break20", "Breakout: new 20-day high or low", 20, 10, "break", None),
          ("break55", "Breakout: new 55-day high or low", 55, 20, "break", None),
          ("retest20", "Breakout retest: wait for price to come back to the level", 20, 10, "retest", None),
          ("pull50", "Breakout pullback: limit order 50% back down the move", 20, 10, "pull", 0.5)]


def main():
    coins, _ = universe(top_n=100, save=False)
    rank = {c["symbol"]: k + 1 for k, c in enumerate(coins)}
    data = {}
    for c in coins:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e); continue
        if len(raw) >= 250:
            data[c["symbol"]] = compute(raw)
        time.sleep(0.05)
    out = {"made": pd.Timestamp.utcnow().isoformat(timespec="minutes"),
           "cut": int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp()), "styles": {}}
    for key, name, n, xn, mode, frac in STYLES:
        tr = []
        for sym, df in data.items():
            tr += breakout_trades(df, sym, n, xn, mode, frac)
        tr.sort(key=lambda r: r["t"])
        out["styles"][key] = {"name": name, "tf": "1D",
                              "t": [r["t"] for r in tr], "x": [r["x_R"] - r["t"] for r in tr], "R": [round(r["R"], 3) for r in tr],
                              "side": [1 if r["side"] == "LONG" else -1 for r in tr], "rank": [rank.get(r["s"], 999) for r in tr]}
        print(key, len(tr))
    (APP / "lab_styles.json").write_text(json.dumps(out, separators=(",", ":")))


if __name__ == "__main__":
    main()
