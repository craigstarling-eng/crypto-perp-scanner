"""Extra free data for filters: Fear & Greed (alternative.me), MEXC funding history, OKX open interest."""
import time

import pandas as pd

from .data import MEXC, _get


def fear_greed() -> pd.Series:
    """Daily index value, indexed by UTC date."""
    d = _get("https://api.alternative.me/fng/", {"limit": 0, "format": "json"})["data"]
    s = pd.Series({pd.Timestamp(int(x["timestamp"]), unit="s", tz="UTC").normalize(): int(x["value"]) for x in d})
    return s.sort_index()


def funding_history(contract: str, max_pages: int = 20) -> pd.Series:
    """Funding rate per settlement, indexed by settle time (UTC)."""
    rows = []
    for page in range(1, max_pages + 1):
        d = _get(f"{MEXC}/funding_rate/history", {"symbol": contract, "page_num": page, "page_size": 1000})
        data = d.get("data") or {}
        lst = data.get("resultList") or []
        rows += [(pd.Timestamp(int(x["settleTime"]), unit="ms", tz="UTC"), float(x["fundingRate"])) for x in lst]
        if not lst or page >= int(data.get("totalPage") or 1):
            break
        time.sleep(0.2)
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series(dict(rows)).sort_index()


def funding_now(contract: str):
    d = _get(f"{MEXC}/funding_rate/{contract}")
    return float((d.get("data") or {}).get("fundingRate") or 0)


def open_interest_history(symbol: str, max_pages: int = 15) -> pd.Series:
    """Daily open interest in USD from OKX's public stats, indexed by UTC date. Empty if not available."""
    inst = f"{symbol}-USDT-SWAP"
    rows, end = [], None
    for _ in range(max_pages):
        params = {"instId": inst, "period": "1D", "limit": 100}
        if end:
            params["end"] = end
        try:
            d = _get("https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history", params, tries=2)
        except Exception:
            break
        data = d.get("data") or []
        if not data:
            break
        for r in data:
            rows.append((pd.Timestamp(int(r[0]), unit="ms", tz="UTC").normalize(), float(r[3] if len(r) > 3 else r[1])))
        end = min(int(r[0]) for r in data)
        if len(data) < 100:
            break
        time.sleep(0.25)
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series(dict(rows)).sort_index()


def perp_premium(contract, tf, t, close):
    """Perp close vs the spot index close for the same candle, in %. None if MEXC doesn't have it."""
    try:
        from .data import klines
        ix = klines(contract, tf, bars=4, kind="index_price")
        row = ix[ix["time"] == int(t)]
        if row.empty or not float(row["close"].iloc[0]):
            return None
        return round((float(close) / float(row["close"].iloc[0]) - 1) * 100, 3)
    except Exception as e:
        print("premium fail", contract, e); return None


def filter_check(sym, contract, side, fg_now, oi_cache={}):
    """Live check of the three keeper filters. Missing data counts as unknown, not a fail."""
    from . import config as C
    out = {"oi_chg": None, "funding": None, "fg": fg_now, "fails": [], "unknown": []}
    try:
        if sym not in oi_cache:
            oi_cache[sym] = open_interest_history(sym, max_pages=1)
        oi = oi_cache[sym]
        if len(oi) >= 4:
            out["oi_chg"] = round((oi.iloc[-1] / oi.iloc[-4] - 1) * 100, 2)
    except Exception as e:
        print("oi fail", sym, e)
    try:
        out["funding"] = funding_now(contract)
    except Exception as e:
        print("funding fail", sym, e)
    L = side == "LONG"
    checks = {
        "OI": None if out["oi_chg"] is None else out["oi_chg"] > C.OI_MIN_CHG,
        "Funding": None if out["funding"] is None else (out["funding"] <= C.FUNDING_MAX if L else out["funding"] >= -C.FUNDING_MAX),
        "F&G": None if fg_now is None else (fg_now <= C.FG_LONG_MAX if L else fg_now >= C.FG_SHORT_MIN),
    }
    for k, v in checks.items():
        if v is None:
            out["unknown"].append(k)
        elif not v:
            out["fails"].append(k)
    out["checks"] = checks
    out["pass"] = not out["fails"]
    return out
