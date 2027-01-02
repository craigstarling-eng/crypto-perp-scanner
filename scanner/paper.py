"""Paper trade tracker. Every alert in signals/history.csv becomes a paper trade:
enter at the next candle's open, stop and targets from the alert, half off at TP1 then stop to entry,
rest at TP2, out at the close after 30 candles. Same rules as the backtest. Nothing is ever traded."""
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import os

import numpy as np
import pandas as pd
import requests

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


def resolve_st(df: pd.DataFrame, st_dir, t0: int, step: int, side: str, stop: float):
    """Supertrend exit: hard stop, else out at the close of the first candle where Supertrend points the other way."""
    idx = df.index[df["time"] >= t0 + step]
    if len(idx) == 0:
        return {"status": "waiting"}
    s = 1 if side == "LONG" else -1
    first = idx[0]
    e = float(df.loc[first, "open"])
    risk = s * (e - stop)
    if risk <= 0:
        return {"status": "skipped", "note": "opened past the stop", "entry": e}
    R = lambda px: s * (px - e) / risk
    n = min(len(idx), C.ST_TIME_STOP)
    for j in idx[:n]:
        b = df.loc[j]
        adv = b["low"] if s == 1 else b["high"]
        if s * (adv - stop) <= 0:
            fill = b["open"] if s * (b["open"] - stop) < 0 else stop
            return _done(R(fill), e, risk, "stop", int(b["time"]) + step)
        if st_dir[j] == -s:
            return _done(R(b["close"]), e, risk, "Supertrend flip", int(b["time"]) + step)
    last = df.loc[idx[n - 1]]
    if len(idx) >= C.ST_TIME_STOP:
        return _done(R(last["close"]), e, risk, "time stop", int(last["time"]) + step)
    return {"status": "open", "entry": e, "R_now": round(R(last["close"]) - C.FEE_ROUND_TRIP * e / risk, 2),
            "bars": n, "last": float(last["close"])}


def resolve_safer(df: pd.DataFrame, st_dir, t0: int, step: int, side: str, stop: float, tp1: float):
    """Safer exit: hard stop; stop to entry once up the risk; half off at TP1; Supertrend flip closes the rest."""
    idx = df.index[df["time"] >= t0 + step]
    if len(idx) == 0:
        return {"status": "waiting"}
    s = 1 if side == "LONG" else -1
    first = idx[0]
    e = float(df.loc[first, "open"])
    risk = s * (e - stop)
    if risk <= 0:
        return {"status": "skipped", "note": "opened past the stop", "entry": e}
    if s * (tp1 - e) <= 0:
        return {"status": "skipped", "note": "opened past TP1", "entry": e}
    R = lambda px: s * (px - e) / risk
    frac, got, cur, half, be = 1.0, 0.0, stop, False, False
    n = min(len(idx), C.ST_TIME_STOP)
    for j in idx[:n]:
        b = df.loc[j]
        adv, fav = (b["low"], b["high"]) if s == 1 else (b["high"], b["low"])
        if s * (adv - cur) <= 0:
            fill = b["open"] if s * (b["open"] - cur) < 0 else cur
            reason = "TP1 then breakeven" if half else ("breakeven" if be else "stop")
            out = _done(got + frac * R(fill), e, risk, reason, int(b["time"]) + step)
            out.update({"half_off": half, "be": be}); return out
        if s * (fav - (e + s * risk)) >= 0 and not be:
            cur, be = e, True
        if not half and s * (fav - tp1) >= 0:
            got += 0.5 * R(tp1); frac, half = 0.5, True
            cur, be = e, True
        if st_dir[j] == -s:
            out = _done(got + frac * R(b["close"]), e, risk, "Supertrend flip", int(b["time"]) + step)
            out.update({"half_off": half, "be": be}); return out
    last = df.loc[idx[n - 1]]
    if len(idx) >= C.ST_TIME_STOP:
        out = _done(got + frac * R(last["close"]), e, risk, "time stop", int(last["time"]) + step)
        out.update({"half_off": half, "be": be}); return out
    return {"status": "open", "entry": e, "R_now": round(got + frac * R(last["close"]) - C.FEE_ROUND_TRIP * e / risk, 2),
            "half_off": half, "be": be, "bars": n, "last": float(last["close"])}


def _done(got, e, risk, reason, t):
    r = got - C.FEE_ROUND_TRIP * e / risk
    return {"status": "win" if r > 0.05 else "loss" if r < -0.05 else "flat", "entry": e, "R": round(r, 2),
            "exit": reason, "closed": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="minutes")}


def update(history_csv: Path, get_frame, symbols_contract: dict, cg_ids: dict = None):
    """get_frame(contract, tf) -> candles DataFrame or None."""
    book = json.loads(PAPER.read_text()) if PAPER.exists() else {"trades": {}}
    trades = book["trades"]
    exits, steps = [], []
    rows = list(csv.DictReader(history_csv.open())) if history_csv.exists() else []
    for r in rows:
        k = _key(r)
        if k not in trades:
            blocked = _limit_hit(trades, r["tf"], r["time_utc"][:10])
            trades[k] = {"time_utc": r["time_utc"], "tf": r["tf"], "symbol": r["symbol"], "side": r["side"],
                         "count": r.get("count"), "stop": float(r["stop"]), "tp1": float(r["tp1"]), "tp2": float(r["tp2"]),
                         "plan_entry": float(r["entry"]), "passed": r.get("passed", "") != "0", "status": "waiting",
                         "exit_rule": C.EXIT_MODE.get(r["tf"], "targets"), "mult": float(r.get("size_mult") or 1)}
            if blocked:
                trades[k].update({"status": "skipped", "note": blocked})
    _enforce_max_open(trades)
    for k, t in trades.items():
        if t["status"] not in ("waiting", "open"):
            continue
        t.setdefault("exit_rule", C.EXIT_MODE.get(t["tf"], "targets"))
        if cg_ids and t["symbol"] in cg_ids:
            t["cg_id"] = cg_ids[t["symbol"]]
        contract = symbols_contract.get(t["symbol"], f"{t['symbol']}_USDT")
        df = get_frame(contract, t["tf"])
        if df is None or df.empty:
            continue
        t0 = int(pd.Timestamp(t["time_utc"], tz="UTC").timestamp())
        step = C.TF_SECONDS[t["tf"]]
        if df["time"].min() > t0 + step:
            continue  # not enough history in this frame; try again with a longer fetch next time
        was = t["status"]
        if t.get("exit_rule") in ("supertrend", "safer"):
            from indicators_test import supertrend
            up, dn = supertrend(df)
            st_dir = pd.Series(np.where(up, 1, np.where(dn, -1, 0)), index=df.index)
            had_be, had_half = bool(t.get("be")), bool(t.get("half_off"))
            if t["exit_rule"] == "safer":
                t.update(resolve_safer(df, st_dir, t0, step, t["side"], t["stop"], t["tp1"]))
                if t["passed"] and t["status"] in ("open", "win", "loss", "flat"):
                    if t.get("be") and not had_be and not t.get("half_off"):
                        steps.append((t, "be"))
                    if t.get("half_off") and not had_half:
                        steps.append((t, "half"))
            else:
                t.update(resolve_st(df, st_dir, t0, step, t["side"], t["stop"]))
            if t["status"] == "open":
                from indicators_test import supertrend_line
                _, line = supertrend_line(df)
                t["st_line"] = float(line.iloc[-1])
            if was in ("open", "waiting") and "R" in t and t.get("exit") in ("Supertrend flip", "time stop") and t["passed"]:
                exits.append(t)
        else:
            t.update(resolve(df, t0, step, t["side"], t["stop"], t["tp1"], t["tp2"]))
        m = float(t.get("mult") or 1)   # size by volatility: results scale with the size taken
        if m != 1:
            if "R" in t and was in ("open", "waiting"):
                t["R_raw"] = t["R"]; t["R"] = round(t["R"] * m, 2)
            if "R_now" in t and t["status"] == "open":
                t["R_now"] = round(t["R_now"] * m, 2)
        if t["status"] == "waiting" and t0 + step <= datetime.now(timezone.utc).timestamp():
            _fill_from_forming(t, contract, t0 + step)
    book["exits_sent"] = book.get("exits_sent", [])
    fresh = [t for t in exits if _key(t) not in book["exits_sent"]]
    if fresh:
        _push_exits(fresh)
        book["exits_sent"] = (book["exits_sent"] + [_key(t) for t in fresh])[-500:]
    fresh_steps = [(t, k) for t, k in steps if f"{_key(t)}|{k}" not in book["exits_sent"]]
    if fresh_steps:
        _push_steps(fresh_steps)
        book["exits_sent"] = (book["exits_sent"] + [f"{_key(t)}|{k}" for t, k in fresh_steps])[-500:]
    book["summary"] = summarise(trades)
    book["updated"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    PAPER.parent.mkdir(parents=True, exist_ok=True)
    PAPER.write_text(json.dumps(book, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return book


def _push_steps(items):
    """Pushes for the safer exit's two in-trade steps: stop to entry, and half off at TP1."""
    topic = os.getenv("NTFY_TOPIC")
    for t, kind in items:
        if kind == "be":
            title, body = (f"{t['tf']} PAPER STOP TO ENTRY: {t['symbol']} {t['side'].lower()}",
                           f"{t['symbol']} {t['tf']} {t['side'].lower()} is up what you risked. Move the stop to your entry ({t.get('entry')}).")
        else:
            title, body = (f"{t['tf']} PAPER TAKE HALF: {t['symbol']} {t['side'].lower()}",
                           f"{t['symbol']} {t['tf']} {t['side'].lower()} hit TP1 ({t['tp1']:.6g}). Take half off, stop stays at entry, "
                           f"the rest closes on the Supertrend flip.")
        print("step:", body)
        if not topic or t["tf"] not in C.PUSH_TFS or C.ALERT_SOURCE != "live":
            continue
        try:
            from .export import APP_URL
            requests.post(f"https://ntfy.sh/{topic}-{t['tf'].lower()}", data=body.encode(), timeout=20,
                          headers={"Title": title, "Priority": "high", "Tags": "bell", "Click": APP_URL})
        except requests.RequestException as e:
            print("step push error", e)


def _push_exits(trades):
    """One push per exit at the candle close, to that timeframe's ntfy topic. Signals only, you close the trade."""
    topic = os.getenv("NTFY_TOPIC")
    for t in trades:
        why = "Supertrend flipped" if t["exit"] == "Supertrend flip" else "60-candle time limit"
        body = f"Close {t['side'].lower()} {t['symbol']} {t['tf']}: {why} at the close ({t['R']*C.RISK_PCT:+.1f}% of account on paper, ${t['R']*C.RISK_PCT*C.ACCOUNT_SIZE/100:+.0f})."
        print("exit:", body)
        if not topic or t["tf"] not in C.PUSH_TFS or C.ALERT_SOURCE != "live":
            continue
        try:
            from .export import APP_URL
            requests.post(f"https://ntfy.sh/{topic}-{t['tf'].lower()}", data=body.encode(), timeout=20,
                          headers={"Title": f"{t['tf']} PAPER EXIT: {t['symbol']} {t['side'].lower()}", "Priority": "high",
                                   "Tags": "rotating_light", "Click": APP_URL})
        except requests.RequestException as e:
            print("exit push error", e)


def _fill_from_forming(t, contract, entry_time):
    """The entry candle has opened but not closed yet: the trade is in at its open price.
    Shows it as open with the live result; the stop and exit get checked once that candle closes."""
    try:
        from .data import klines
        live = klines(contract, t["tf"], bars=3, closed_only=False)
    except Exception as e:
        print("forming candle fetch failed", t["symbol"], e)
        return
    row = live[live["time"] == entry_time]
    if row.empty:
        return
    e, last = float(row["open"].iloc[0]), float(live["close"].iloc[-1])
    s = 1 if t["side"] == "LONG" else -1
    risk = s * (e - t["stop"])
    if risk <= 0:
        t.update({"status": "skipped", "note": "opened past the stop", "entry": e})
        return
    t.update({"status": "open", "entry": e, "last": last, "bars": 0,
              "R_now": round(s * (last - e) / risk - C.FEE_ROUND_TRIP * e / risk, 2)})


def _enforce_max_open(trades):
    """Never more than MAX_OPEN open or waiting per timeframe: the newest extras are marked skipped."""
    for tf in {t["tf"] for t in trades.values()}:
        live = sorted([t for t in trades.values() if t["tf"] == tf and t["status"] in ("open", "waiting")],
                      key=lambda t: t["time_utc"])
        for t in live[C.MAX_OPEN:]:
            t.update({"status": "skipped", "note": f"skipped: {C.MAX_OPEN} {tf} trades already open"})
            for f in ("R_now", "entry", "half_off", "bars", "last", "st_line"):
                t.pop(f, None)


def _limit_hit(trades, tf, day):
    """Stop-for-the-day rules, per timeframe: too many open, or too much lost on that UTC day."""
    same = [t for t in trades.values() if t["tf"] == tf]
    if sum(t["status"] in ("open", "waiting") for t in same) >= C.MAX_OPEN:
        return f"skipped: {C.MAX_OPEN} {tf} trades already open"
    lost = sum(t["R"] for t in same if "R" in t and (t.get("closed") or "")[:10] == day)
    if lost <= -C.DAILY_LOSS_R:
        return f"skipped: {tf} daily loss limit ({lost*C.RISK_PCT:+.1f}% of account) hit"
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
