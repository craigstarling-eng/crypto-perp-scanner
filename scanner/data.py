"""Public market data only: CoinGecko for the top coins, MEXC USDT perps for candles.
No API keys, no exchange account, nothing that can place a trade."""
import json
import os
import time
from pathlib import Path

import pandas as pd
import requests

from . import config as C

CG = "https://api.coingecko.com/api/v3"
MEXC = "https://contract.mexc.com/api/v1/contract"
S = requests.Session()
S.headers["User-Agent"] = "crypto-perp-scanner/1.0"
if os.getenv("COINGECKO_API_KEY"):
    S.headers["x-cg-demo-api-key"] = os.environ["COINGECKO_API_KEY"]


def _get(url, params=None, tries=4):
    for i in range(tries):
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 429:
                time.sleep(10 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def excluded_ids() -> set:
    ids = set()
    for cat in C.EXCLUDE_CATEGORIES:
        try:
            for page in (1, 2):
                rows = _get(f"{CG}/coins/markets", {"vs_currency": "usd", "category": cat, "per_page": 250, "page": page})
                ids |= {x["id"] for x in rows}
                if len(rows) < 250:
                    break
                time.sleep(2)
        except Exception as e:  # a missing category shouldn't kill the run
            print(f"warn: category {cat} failed: {e}")
        time.sleep(2)
    return ids


def mexc_contracts() -> dict:
    data = _get(f"{MEXC}/detail")["data"]
    out = {}
    for d in data:
        if d.get("quoteCoin") == "USDT" and d.get("settleCoin") == "USDT" and d.get("state", 0) == 0:
            out[d["symbol"]] = {
                "max_lev": int(d.get("maxLeverage") or 200),
                "mmr": float(d.get("maintenanceMarginRate") or C.DEFAULT_MMR),
            }
    return out


CACHE = Path(__file__).resolve().parent.parent / "signals" / "universe.json"


def universe(top_n: int = C.TOP_N, max_age_h: float = 0):
    """Top coins by market cap, stablecoins/wrapped/gold out, that have a MEXC USDT perp.
    Returns (list of dicts, list of skipped symbols with no perp).
    With max_age_h > 0 a saved list younger than that is reused (saves the hourly runs time)."""
    if max_age_h and CACHE.exists():
        saved = json.loads(CACHE.read_text())
        if time.time() - saved["ts"] < max_age_h * 3600 and len(saved["coins"]) >= top_n:
            return saved["coins"][:top_n], saved["skipped"]
    bad_ids = excluded_ids()
    contracts = mexc_contracts()
    rows = _get(f"{CG}/coins/markets", {"vs_currency": "usd", "order": "market_cap_desc", "per_page": 120, "page": 1})
    picked, skipped = [], []
    for x in rows:
        sym = x["symbol"].upper()
        if x["id"] in bad_ids or sym in C.EXCLUDE_SYMBOLS:
            continue
        contract = f"{sym}_USDT"
        if contract not in contracts:
            skipped.append(sym)
            continue
        picked.append({"symbol": sym, "contract": contract, "rank": x.get("market_cap_rank"), **contracts[contract]})
        if len(picked) >= top_n:
            break
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps({"ts": time.time(), "coins": picked, "skipped": skipped}, indent=1))
    return picked, skipped


def klines(contract: str, tf: str, bars: int = 500, closed_only: bool = True) -> pd.DataFrame:
    """Candles oldest first. Pages back in chunks so the backtest can pull long history."""
    step = C.TF_SECONDS[tf]
    end = int(time.time())
    frames = []
    need = bars
    while need > 0:
        chunk = min(need, 1000)
        start = end - chunk * step
        d = _get(f"{MEXC}/kline/{contract}", {"interval": C.TF_INTERVAL[tf], "start": start, "end": end})
        data = d.get("data") or {}
        if not data or not data.get("time"):
            break
        vol = data.get("amount") or data.get("vol")
        f = pd.DataFrame({"time": data["time"], "open": data["open"], "high": data["high"],
                          "low": data["low"], "close": data["close"], "volume": vol})
        frames.append(f)
        if len(f) < chunk * 0.5:  # ran out of history
            break
        need -= len(f)
        end = int(f["time"].min()) - 1
        time.sleep(0.15)
    if not frames:
        return pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume"])
    df = pd.concat(frames).drop_duplicates("time").sort_values("time").reset_index(drop=True)
    df = df.astype({"open": float, "high": float, "low": float, "close": float, "volume": float})
    if closed_only:
        df = df[df["time"] + step <= time.time()]
    df["dt"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.reset_index(drop=True)
