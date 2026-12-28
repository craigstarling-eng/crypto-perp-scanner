"""Builds docs/data/regime.json (market view per day from BTC's daily chart). The 1D scan refreshes it too."""
import json
from pathlib import Path

from backtest import HISTORY
from scanner.data import klines
from scanner.regime import to_json

if __name__ == "__main__":
    d = to_json(klines("BTC_USDT", "1D", bars=HISTORY["1D"]))
    (Path(__file__).parent / "docs" / "data" / "regime.json").write_text(json.dumps(d, separators=(",", ":")))
    print("now:", d["now"], "| days:", d["counts"])
