"""Token unlock schedules from DefiLlama's free public dataset (defillama-datasets.llama.fi).
Turns each token's documented emission schedule into one cumulative 'unlocked supply' series by day."""
import numpy as np
import pandas as pd
import requests

BASE = "https://defillama-datasets.llama.fi"
S = requests.Session()
S.headers["User-Agent"] = "crypto-perp-scanner/1.0"


def slug_map():
    """gecko_id -> DefiLlama protocol slug, for tokens that have a documented schedule."""
    d = S.get(f"{BASE}/emissionsIndex", timeout=120).json()
    rows = d.get("data", d) if isinstance(d, dict) else d
    out = {}
    for r in rows:
        gid = r.get("gecko_id") or (r.get("token") or "").replace("coingecko:", "")
        if gid and r.get("protocolSlug"):
            out[gid] = r["protocolSlug"]
    return out


def schedule(slug):
    """Daily cumulative unlocked supply (past and future), UTC-dated. Empty Series if none."""
    d = S.get(f"{BASE}/emissions/{slug}", timeout=60).json()
    block = d.get("documentedData") or d.get("realTimeData") or {}
    series = []
    for cat in block.get("data", []):
        pts = cat.get("data") or []
        if not pts:
            continue
        s = pd.Series({pd.Timestamp(int(p["timestamp"]), unit="s", tz="UTC").normalize(): float(p.get("unlocked") or 0) for p in pts})
        series.append(s.sort_index())
    if not series:
        return pd.Series(dtype=float)
    idx = series[0].index
    for s in series[1:]:
        idx = idx.union(s.index)
    total = sum(s.reindex(idx).ffill().fillna(0) for s in series)
    return total.sort_index()


def ahead_pct(cum: pd.Series, day: pd.Timestamp, days: int = 14):
    """Supply unlocked in the next `days` as % of what's unlocked on `day`, plus the biggest single-day unlock in that window."""
    if cum.empty:
        return None, None, None
    now = cum.asof(day)
    if not np.isfinite(now) or now <= 0:
        return None, None, None
    window = cum[(cum.index > day) & (cum.index <= day + pd.Timedelta(days=days))]
    if window.empty:
        return 0.0, None, None
    jumps = window.diff().fillna(window.iloc[0] - now)
    big = jumps.idxmax()
    return float((window.iloc[-1] - now) / now * 100), big, float(jumps.max() / now * 100)
