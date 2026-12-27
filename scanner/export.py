"""Writes the JSON the phone app reads (docs/data) and sends ntfy push alerts."""
import csv
import json
import math
import os
from pathlib import Path

import requests

from . import config as C
from .signals import NAMES, PROFILES

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
APP_URL = os.getenv("APP_URL", "https://craigstarling-eng.github.io/crypto-perp-scanner/")


def _plain(o):
    """json default: turn numpy scalars (bool_, float64, int64) into plain Python values."""
    return o.item() if hasattr(o, "item") else str(o)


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
    (DATA / f"state_{tf}.json").write_text(json.dumps({"tf": tf, "coins": out}, separators=(",", ":"), default=_plain))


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
        "settings": {"max_lev": C.MAX_LEVERAGE, "atr_mult": C.ATR_STOP_MULT, "min_signals": C.MIN_SIGNALS,
                     "ntfy": os.getenv("NTFY_TOPIC", ""),
                     "profiles": {tf: {"name": C.TF_PROFILE.get(tf, "standard"), **PROFILES[C.TF_PROFILE.get(tf, "standard")]} for tf in C.TIMEFRAMES}},
        "latest": latest, "recent": recent, "stats": stats,
    }
    f.write_text(json.dumps(payload, separators=(",", ":"), default=_plain))


def send_ntfy(found, tfs):
    """One ntfy topic per timeframe (<topic>-1d, -4h, -1h). Subscribe in the ntfy app to the ones you want."""
    base = os.getenv("NTFY_TOPIC")
    if not base:
        print("(ntfy not set up)")
        return
    for tf in tfs:
        mine = [x for x in found if x["tf"] == tf]
        if mine:
            top = mine[:5]
            title = f"{tf}: " + (f"{mine[0]['p']['side'].lower()} {mine[0]['sym']}" if len(mine) == 1 else f"{len(mine)} setups, top {mine[0]['p']['side'].lower()} {mine[0]['sym']}")

            def px(v):
                return f"{v:,.2f}" if v >= 10 else f"{v:.4f}" if v >= 0.01 else f"{v:.8f}".rstrip("0")
            blocks = []
            for i, x in enumerate(top, 1):
                p = x["p"]
                ex = ("Exit on Supertrend flip" if p.get("exit") == "supertrend" else f"Half off at {px(p['tp1'])}, rest on Supertrend flip" if p.get("exit") == "safer" else f"TP1 {px(p['tp1'])} · TP2 {px(p['tp2'])}")
                blocks.append(f"{i}. {p['side']} {x['sym']} {p['count']}/5 (score {x['score']})\n"
                              f"Entry {px(p['entry'])} · Stop {px(p['stop'])} ({p['stop_pct']*100:.1f}%)\n"
                              f"{ex} · up to {p['leverage']}x")
            if len(mine) > 5:
                blocks.append(f"+{len(mine) - 5} more in the app")
            body = "\n\n".join(blocks)
            prio = "high" if any(x["p"]["count"] >= 4 for x in mine) else "default"
            tags = "chart_with_upwards_trend"
        elif tf == "1D":
            title, body, prio, tags = "1D: nothing today", "No daily setups passed today. Check the app for any that were filtered out.", "low", "zzz"
        else:
            continue
        try:
            r = requests.post(f"https://ntfy.sh/{base}-{tf.lower()}", data=body.encode(),
                              headers={"Title": title, "Priority": prio, "Tags": tags, "Click": APP_URL}, timeout=20)
            print(f"ntfy {tf} {r.status_code}")
        except requests.RequestException as e:
            print(f"ntfy error: {e}")
