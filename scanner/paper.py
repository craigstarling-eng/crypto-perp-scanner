"""Paper trade tracker. Every alert in signals/history.csv becomes a paper trade:
enter at the next candle's open, stop and targets from the alert, half off at TP1 then stop to entry,
rest at TP2, out at the close after 30 candles. Same rules as the backtest. Nothing is ever traded."""
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config as C

ROOT = Path(__file__).resolve().parent.parent
PAPER = ROOT / "docs" / "data" / "paper.json"
TIME_STOP = 30


def _key(r):
    return f"{r['time_utc']}|{r['tf']}|{r['symbol']}|{r['side']}"


def resolve(df: pd.DataFrame, t0: int, step: int, side: str, stop: float, tp1: float, tp2: float):
    """df: candles (time, open, high, low, close), oldest first, closed only. t0 = signal candle open time."""
    after = df[df["time"] >= t0 + step].reset_index(drop=True)
    if after.empty:
        return {"status": "waiting"}
    s = 1 if side == "LONG" else -1
    e = float(after.loc[0, "open"])
    risk = s * (e - stop)
    if risk <= 0:
        return {"status": "skipped", "note": "opened past the stop", "entry": e}
    if s * (tp1 - e) <= 0:
        return {"status": "skipped", "note": "opened past TP1", "entry": e}
    R = lambda px: s * (px - e) / risk
    frac, got, cur, half = 1.0, 0.0, stop, False
    n = min(len(after), TIME_STOP)
    for j in range(n):
        b = after.loc[j]
        adv, fav = (b["low"], b["high"]) if s == 1 else (b["high"], b["low"])
        if s * (adv - cur) <= 0:
            fill = b["open"] if s * (b["open"] - cur) < 0 else cur
            got += frac * R(fill)
            reason = "TP1 then breakeven" if half else ("breakeven" if cur == e else "stop")
            return _done(got, e, risk, reason, int(b["time"]) + step)
        if C.BE_AT_R and s * (fav - (e + s * C.BE_AT_R * risk)) >= 0 and s * (e - cur) > 0:
            cur = e  # stop to entry at 1R
        if not half and s * (fav - tp1) >= 0:
            got += 0.5 * R(tp1)
            frac, half, cur = 0.5, True, e
        if s * (fav - tp2) >= 0:
            got += frac * R(tp2)
            return _done(got, e, risk, "TP2", int(b["time"]) + step)
    last = after.loc[n - 1]
    if len(after) >= TIME_STOP:
        got += frac * R(last["close"])
        return _done(got, e, risk, "time stop", int(last["time"]) + step)
    open_r = got + frac * R(last["close"])
    return {"status": "open", "entry": e, "R_now": round(open_r - C.FEE_ROUND_TRIP * e / risk, 2),
            "half_off": half, "bars": n, "last": float(last["close"])}


def _done(got, e, risk, reason, t):
    r = got - C.FEE_ROUND_TRIP * e / risk
    return {"status": "win" if r > 0.05 else "loss" if r < -0.05 else "flat", "entry": e, "R": round(r, 2),
            "exit": reason, "closed": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="minutes")}


def update(history_csv: Path, get_frame, symbols_contract: dict):
    """get_frame(contract, tf) -> candles DataFrame or None."""
    book = json.loads(PAPER.read_text()) if PAPER.exists() else {"trades": {}}
    trades = book["trades"]
    rows = list(csv.DictReader(history_csv.open())) if history_csv.exists() else []
    for r in rows:
        k = _key(r)
        if k not in trades:
            blocked = _limit_hit(trades, r["tf"], r["time_utc"][:10])
            trades[k] = {"time_utc": r["time_utc"], "tf": r["tf"], "symbol": r["symbol"], "side": r["side"],
                         "count": r.get("count"), "stop": float(r["stop"]), "tp1": float(r["tp1"]), "tp2": float(r["tp2"]),
                         "plan_entry": float(r["entry"]), "passed": r.get("passed", "") != "0", "status": "waiting"}
            if blocked:
                trades[k].update({"status": "skipped", "note": blocked})
    for k, t in trades.items():
        if t["status"] not in ("waiting", "open"):
            continue
        contract = symbols_contract.get(t["symbol"], f"{t['symbol']}_USDT")
        df = get_frame(contract, t["tf"])
        if df is None or df.empty:
            continue
        t0 = int(pd.Timestamp(t["time_utc"], tz="UTC").timestamp())
        step = C.TF_SECONDS[t["tf"]]
        if df["time"].min() > t0 + step:
            continue  # not enough history in this frame; try again with a longer fetch next time
        t.update(resolve(df, t0, step, t["side"], t["stop"], t["tp1"], t["tp2"]))
    book["summary"] = summarise(trades)
    book["updated"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    PAPER.parent.mkdir(parents=True, exist_ok=True)
    PAPER.write_text(json.dumps(book, separators=(",", ":")))
    return book


def _limit_hit(trades, tf, day):
    """Stop-for-the-day rules, per timeframe: too many open, or too much lost on that UTC day."""
    same = [t for t in trades.values() if t["tf"] == tf]
    if sum(t["status"] in ("open", "waiting") for t in same) >= C.MAX_OPEN:
        return f"skipped: {C.MAX_OPEN} {tf} trades already open"
    lost = sum(t["R"] for t in same if "R" in t and (t.get("closed") or "")[:10] == day)
    if lost <= -C.DAILY_LOSS_R:
        return f"skipped: {tf} daily loss limit ({lost:+.1f}R) hit"
    return ""


def summarise(trades):
    out = {}
    for tf in ["All"] + C.TIMEFRAMES:
        for only_passed in (False, True):
            rs = [t for t in trades.values() if (tf == "All" or t["tf"] == tf) and (t["passed"] or not only_passed)]
            closed = [t for t in rs if "R" in t]
            key = f"{tf}{'|passed' if only_passed else ''}"
            out[key] = {"alerts": len(rs), "open": sum(t["status"] == "open" for t in rs), "closed": len(closed),
                        "wins": sum(t["R"] > 0.05 for t in closed),
                        "avgR": round(sum(t["R"] for t in closed) / len(closed), 3) if closed else None,
                        "totalR": round(sum(t["R"] for t in closed), 2)}
    return out
