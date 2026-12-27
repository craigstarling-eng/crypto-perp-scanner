"""Live signal log for the app's paper bots.

Every fresh 3-of-5 signal on 1D and 4H (passed the filters or not) is logged with what each filter said, in the
same shape as the Lab data. Each hour the log is brought up to date: how each of the four exit styles has done so
far, or how it ended. The app then runs each deployed strategy over the signals that came after its deploy time,
so a bot never sees a signal from before it started. Paper only, nothing is ever traded."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "signals" / "live_signals.json"
APP = ROOT / "docs" / "data"
STEP = {"1D": 86400, "4H": 14400}
EXITS = ["st", "safer", "targets", "trail"]
TECH = ["Supertrend", "OBV", "Ichimoku cloud", "Range breakout on volume"]
MAX_BARS = 60
KEEP_DAYS = 400


def sim_live(df, st_dir, i, side, style):
    """Same rules as lab_data.sim, but a trade still running comes back as open with its result so far.
    Returns (state, R, exit_time, info) with state 'wait' (no entry candle yet), 'open' or 'done'.
    info: stage (0 nothing yet, 1 stop at entry, 2 half taken), stop level now, events [(time, text)]."""
    o, h, l, c, a = (df[k].values for k in ("open", "high", "low", "close", "atr"))
    n = len(df)
    if not np.isfinite(a[i]):
        return "done", 0.0, None, {}
    if i + 1 >= n:
        return "wait", 0.0, None, {"stage": 0, "events": []}
    s = 1 if side == "LONG" else -1
    stop = c[i] - s * C.ATR_STOP_MULT * a[i]
    e = o[i + 1]
    risk = s * (e - stop)
    if risk <= 0:
        return "done", 0.0, None, {}
    R = lambda px: s * (px - e) / risk
    tgt = lambda r: e + s * r * risk
    frac, got, cur, half, peak = 1.0, 0.0, stop, False, e
    first = 1.5 if style == "trail" else 2.0
    end = min(i + 1 + MAX_BARS, n)
    T = df.time.values
    ev = [(int(T[i + 1]), f"Entered at {e:.6g}, stop {stop:.6g}")]
    info = lambda: {"stage": 2 if half else (1 if s * (cur - e) >= 0 else 0), "stop": float(cur), "events": ev,
                    "tp1": float(tgt(first)), "be": float(tgt(1)), "entry": float(e)}
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            ev.append((int(T[j]), f"Closed at {fill:.6g} ({'stop at entry' if half or s * (cur - e) >= 0 else 'stop'})"))
            return "done", got + frac * R(fill), int(T[j]), info()
        if style in ("safer", "targets") and s * (fav - tgt(1)) >= 0 and s * (e - cur) > 0:
            cur = e; ev.append((int(T[j]), "Up what was risked, stop moved to entry"))
        if style != "st" and not half and s * (fav - tgt(first)) >= 0:
            got += 0.5 * R(tgt(first)); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
            ev.append((int(T[j]), f"Took half at {tgt(first):.6g}"))
        if style == "targets" and s * (fav - tgt(3)) >= 0:
            ev.append((int(T[j]), f"Closed the rest at {tgt(3):.6g}"))
            return "done", got + frac * R(tgt(3)), int(T[j]), info()
        peak = max(peak, c[j]) if s == 1 else min(peak, c[j])
        if style == "trail" and half and np.isfinite(a[j]):
            cand = peak - s * 2 * a[j]
            if s * (cand - cur) > 0:
                cur = cand
        if style in ("st", "safer") and st_dir[j] == -s:
            ev.append((int(T[j]), f"Supertrend flipped, closed at {c[j]:.6g}"))
            return "done", got + frac * R(c[j]), int(T[j]), info()
    if end - (i + 1) >= MAX_BARS:
        ev.append((int(T[end - 1]), "Time limit reached, closed"))
        return "done", got + frac * R(c[end - 1]), int(T[end - 1]), info()
    return "open", got + frac * R(c[n - 1]), None, info()


def load():
    try:
        return json.loads(LOG.read_text())
    except Exception:
        return {}


def flag(ok):
    return 2 if ok is None else int(bool(ok))


def record(log, tf, sym, contract, rank, side, df, checks, A, btc_ok, cnt):
    """Log one fresh signal from the latest closed candle. checks: filter name -> True/False/None."""
    last = df.iloc[-1]
    t0 = int(last["time"]) + STEP[tf]
    key = f"{tf}|{sym}|{side}|{t0}"
    if key in log:
        return
    vol = df.volume
    prev = vol.shift(1).rolling(20).mean().iloc[-1]
    vr = float(vol.iloc[-1] / prev) if prev and np.isfinite(prev) and prev > 0 else None
    tv = sum((1 << q) for q, nm in enumerate(TECH) if checks.get(nm))
    log[key] = {"tf": tf, "sym": sym, "contract": contract, "t": t0, "rank": rank, "side": 1 if side == "LONG" else -1,
                "cnt": int(cnt), "tv": tv, "oi": flag(checks.get("OI")), "fu": flag(checks.get("Funding")),
                "fg": flag(checks.get("F&G")), "A": int(bool(A)), "btc": flag(btc_ok),
                "vr": round(vr, 2) if vr is not None else None, "done": {}, "out": {},
                "stop": float(last["close"] - (1 if side == "LONG" else -1) * C.ATR_STOP_MULT * last["atr"])}


def update(log, get_frame, supertrend):
    """Bring every logged signal up to date. get_frame(contract, tf) returns the computed candle frame or None."""
    now = time.time()
    for key in [k for k, v in log.items() if now - v["t"] > KEEP_DAYS * 86400]:
        log.pop(key)
    for key, r in log.items():
        if len(r["done"]) == len(EXITS):
            continue
        df = get_frame(r["contract"], r["tf"])
        if df is None or not len(df):
            continue
        idx = np.flatnonzero(df.time.values == r["t"] - STEP[r["tf"]])
        if not len(idx):
            continue
        i = int(idx[0])
        up, dn = supertrend(df)
        st_dir = np.where(up.values, 1, np.where(dn.values, -1, 0))
        side = "LONG" if r["side"] > 0 else "SHORT"
        e = df.open.values[i + 1] if i + 1 < len(df) else None
        if e is not None and np.isfinite(df.atr.values[i]):
            risk = abs(e - (df.close.values[i] - r["side"] * C.ATR_STOP_MULT * df.atr.values[i]))
            r["fee"] = round(0.001 * e / risk, 4) if risk > 0 else 0.0
            r["entry"] = float(e)
        r["last"] = float(df.close.values[-1])
        for ex in EXITS:
            if ex in r["done"]:
                continue
            state, R, tx, inf = sim_live(df, st_dir, i, side, ex)
            r.setdefault("info", {})[ex] = {k: (round(v, 8) if isinstance(v, float) else v) for k, v in inf.items()} if inf else {}
            r["st_ok"] = bool(st_dir[-1] == r["side"])
            r["bars"] = int(len(df) - 1 - i)
            if state == "done":
                r["done"][ex] = [round(R, 3), (tx + STEP[r["tf"]] - r["t"]) if tx else 0]
                r["out"].pop(ex, None)
            else:
                r["out"][ex] = round(R, 3)
                r["wait"] = state == "wait"


def write(log):
    """Docs data for the app: one file per timeframe, in the Lab's column layout plus live fields."""
    APP.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    for tf in ("1D", "4H"):
        rs = sorted((r for r in log.values() if r["tf"] == tf), key=lambda r: r["t"])
        cols = {k: [r.get(k) for r in rs] for k in ("t", "sym", "rank", "side", "cnt", "tv", "oi", "fu", "fg", "A", "btc", "vr", "entry", "last", "stop")}
        cols["fee"] = [r.get("fee", 0.0) for r in rs]
        cols["st_ok"] = [int(bool(r.get("st_ok"))) for r in rs]
        cols["bars"] = [r.get("bars") for r in rs]
        for ex in EXITS:
            cols["I_" + ex] = [(r.get("info") or {}).get(ex) for r in rs]
        cols["wait"] = [int(bool(r.get("wait"))) if len(r["done"]) < len(EXITS) else 0 for r in rs]
        for ex in EXITS:
            cols["R_" + ex] = [r["done"][ex][0] if ex in r["done"] else None for r in rs]
            cols["x_" + ex] = [r["done"][ex][1] if ex in r["done"] else None for r in rs]
            cols["N_" + ex] = [r["out"].get(ex) if ex not in r["done"] else None for r in rs]
        meta = {"tf": tf, "made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "rows": len(rs), "exits": EXITS, "tech": TECH}
        (APP / f"live_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": cols}, separators=(",", ":"),
                                                               default=lambda o: o.item() if hasattr(o, "item") else str(o)))
