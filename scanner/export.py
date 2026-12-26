"""Writes the JSON the phone app reads (docs/data) and sends ntfy push alerts."""
import csv
import json
import math
import os
from pathlib import Path

import requests

from . import config as C
from .signals import NAMES

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
APP_URL = os.getenv("APP_URL", "https://craigstarling-eng.github.io/crypto-perp-scanner/")


def _num(x):
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else x


def write_state(tf, coins, frame):
    """Snapshot of all coins on one timeframe: indicator counts for the board."""
    out = []
    for c in coins:
        df = frame(c, tf)
        if df is None or len(df) < 2:
            continue
        last, prev = df.iloc[-1], df.iloc[-2]
        out.append({
            "sym": c["symbol"], "rank": c.get("rank"), "price": _num(last["close"]),
            "chg": _num((last["close"] / prev["close"] - 1) * 100),
            "nL": int(last["n_long"]), "nS": int(last["n_short"]),
            "L": [n for n in NAMES if bool(last["L_" + n])], "S": [n for n in NAMES if bool(last["S_" + n])],
            "rsi": _num(last["rsi"]),
            "above200": bool(last["close"] > last["ema200"]),
            "t": int(last["time"]),
        })
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"state_{tf}.json").write_text(json.dumps({"tf": tf, "coins": out}, separators=(",", ":")))


def write_setups(found, now, tfs, history_csv: Path, stats):
    DATA.mkdir(parents=True, exist_ok=True)
    f = DATA / "setups.json"
    prev = json.loads(f.read_text()) if f.exists() else {}
    latest = prev.get("latest", [])
    if found:
        latest = [{
            "score": x["score"], "sym": x["sym"], "tf": x["tf"], "agree": x["agree"], "bt": x["bt"],
            "time": now.isoformat(timespec="minutes"),
            **{k: (_num(v) if isinstance(v, float) else v) for k, v in x["p"].items()},
        } for x in found]
        # keep setups from other timeframes that are still recent, replace this run's timeframes
        keep = [s for s in prev.get("latest", []) if s["tf"] not in tfs]
        latest = sorted(latest + keep, key=lambda s: -s["score"])[:20]
    else:
        latest = [s for s in latest if s["tf"] not in tfs]
    recent = []
    if history_csv.exists():
        with history_csv.open() as h:
            recent = list(csv.DictReader(h))[-80:][::-1]
    payload = {
        "updated": now.isoformat(timespec="minutes"), "scanned": tfs, "alert_tfs": C.ALERT_TFS,
        "settings": {"max_lev": C.MAX_LEVERAGE, "atr_mult": C.ATR_STOP_MULT, "min_signals": C.MIN_SIGNALS},
        "latest": latest, "recent": recent, "stats": stats,
    }
    f.write_text(json.dumps(payload, separators=(",", ":")))


def send_ntfy(found, tfs):
    topic = os.getenv("NTFY_TOPIC")
    if not topic:
        print("(ntfy not set up)")
        return
    if found:
        top = found[:5]
        title = f"{len(found)} perp setup{'s' if len(found) > 1 else ''} ({', '.join(tfs)})"
        lines = [f"{i}. {x['p']['side']} {x['sym']} {x['tf']} {x['p']['count']}/5 · score {x['score']} · up to {x['p']['leverage']}x"
                 for i, x in enumerate(top, 1)]
        if len(found) > 5:
            lines.append(f"+{len(found) - 5} more in the app")
        body, prio = "\n".join(lines), "high" if any(x["p"]["count"] >= 4 for x in found) else "default"
        tags = "chart_with_upwards_trend"
    else:
        title, body, prio, tags = "Daily close scanned", "No 3-of-5 setups today.", "low", "zzz"
    try:
        r = requests.post(f"https://ntfy.sh/{topic}", data=body.encode(),
                          headers={"Title": title, "Priority": prio, "Tags": tags, "Click": APP_URL}, timeout=20)
        print(f"ntfy {r.status_code}")
    except requests.RequestException as e:
        print(f"ntfy error: {e}")
