"""Checks which free token unlock sources answer from GitHub, and what they hold. Read-only."""
import json
from pathlib import Path

import requests

S = requests.Session()
S.headers["User-Agent"] = "crypto-perp-scanner/1.0"
CANDIDATES = [
    "https://api.llama.fi/emissions",
    "https://defillama-datasets.llama.fi/emissionsProtocolsList",
    "https://defillama-datasets.llama.fi/emissionsIndex",
    "https://api.llama.fi/emission/arbitrum",
    "https://defillama-datasets.llama.fi/emissions/arbitrum",
    "https://api.coingecko.com/api/v3/coins/arbitrum?localization=false&tickers=false&market_data=true&community_data=false&developer_data=false",
]
out = []
for u in CANDIDATES:
    try:
        r = S.get(u, timeout=30)
        body = r.text[:600]
        out.append({"url": u, "status": r.status_code, "bytes": len(r.content), "start": body})
    except Exception as e:
        out.append({"url": u, "error": repr(e)})
    print(json.dumps(out[-1])[:900])
Path("backtest").mkdir(exist_ok=True)
Path("backtest/unlock_probe.json").write_text(json.dumps(out, indent=1))
