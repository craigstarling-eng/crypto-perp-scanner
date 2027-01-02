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
    from . import config as _C
    for tf in tfs:
        if tf not in _C.PUSH_TFS:
            continue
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
                try:
                    from scanner.security import flag_for
                    warn = flag_for(x["sym"], int(__import__("time").time()))
                except Exception:
                    warn = ""
                blocks.append((f"⚠ {warn}\n" if warn else "") + f"{i}. {p['side']} {x['sym']} {p['count']}/5 (score {x['score']})\n"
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


def daily_summary(paper_path=None, risk_pct=1.0, sent_path=None, now=None):
    """One push after the daily scan (about 11:10am Sydney): how the live rule's paper trades did in the last 24 hours.
    Real trades and the user's own bots live on their phone, so they can't be in here. Skips if nothing is open or changed,
    and sends at most once per UTC day."""
    import json
    import time as _t
    from pathlib import Path as _P
    import pandas as pd
    base = os.getenv("NTFY_TOPIC")
    root = _P(__file__).resolve().parent.parent
    paper_path = paper_path or root / "docs" / "data" / "paper.json"
    sent_path = sent_path or root / "signals" / "daily_push.txt"
    now = now or _t.time()
    day = _t.strftime("%Y-%m-%d", _t.gmtime(now))
    if sent_path.exists() and sent_path.read_text().strip() == day:
        return None
    try:
        trades = json.loads(_P(paper_path).read_text()).get("trades", {})
    except Exception as e:
        print("daily summary: no paper file", e)
        return None
    closed, opened = [], []
    for t in trades.values():
        if not t.get("passed") or t.get("status") == "skipped":
            continue
        if "R" in t and t.get("closed"):
            try:
                ct = pd.Timestamp(t["closed"]).timestamp()
            except Exception:
                continue
            if now - ct <= 86400:
                closed.append(t)
        elif t.get("status") == "open":
            opened.append(t)
    if not closed and not opened:
        return None
    pct = lambda R: R * risk_pct
    lines = []
    if closed:
        tot = sum(pct(t["R"]) for t in closed)
        lines.append(f"Closed in the last 24h: {len(closed)}, {'+' if tot >= 0 else ''}{tot:.2f}% of account at {risk_pct:g}% a trade")
        for t in closed[:6]:
            lines.append(f"  {t['tf']} {t['side'].lower()} {t['symbol']}: {'+' if t['R'] >= 0 else ''}{pct(t['R']):.2f}% ({t.get('exit', 'closed')})")
    if opened:
        tot = sum(pct(t.get("R_now", 0) or 0) for t in opened)
        lines.append(f"Still open: {len(opened)}, {'+' if tot >= 0 else ''}{tot:.2f}% of account right now")
        for t in sorted(opened, key=lambda x: -(x.get("R_now") or 0))[:6]:
            lines.append(f"  {t['tf']} {t['side'].lower()} {t['symbol']}: {'+' if (t.get('R_now') or 0) >= 0 else ''}{pct(t.get('R_now') or 0):.2f}%")
    lines.append("Paper trades from the scanner alerts. Your real trades and your own bots are in the app.")
    body = "\n".join(lines)
    title = "DAILY: " + (f"{len(closed)} closed, " if closed else "") + f"{len(opened)} open"
    if base:
        try:
            r = requests.post(f"https://ntfy.sh/{base}-1d", data=body.encode(),
                              headers={"Title": title, "Priority": "low", "Tags": "memo", "Click": APP_URL}, timeout=20)
            print("daily summary ntfy", r.status_code)
            sent_path.parent.mkdir(parents=True, exist_ok=True)
            sent_path.write_text(day)
        except Exception as e:
            print("daily summary push error", e)
    return title, body
