"""Live signal log for the app's paper bots.

Every fresh 3-of-5 signal on 1D and 4H (passed the filters or not) is logged with what each filter said, in the
same shape as the Lab data. Each hour the log is brought up to date: how each of the four exit styles has done so
far, or how it ended. The app then runs each deployed strategy over the signals that came after its deploy time,
so a bot never sees a signal from before it started. Paper only, nothing is ever traded."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "signals" / "live_signals.json"
APP = ROOT / "docs" / "data"
STEP = {"1D": 86400, "4H": 14400, "8H": 28800, "12H": 43200}   # 8H/12H for the Binance tab paper bots only (no alerts)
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


SG_TFS = ("4H", "8H")   # 2 Jan: "RSI must agree" paper lists (his "Add the RSI list") need which of the 5 signals agreed
SG_FILL_PER_RUN = 20    # old signals get it filled in a few coins per hourly run, so the scan stays inside its time limit
SG_FILL_SECONDS = 40    # and never more than this much time per run


def sig_mask(df, i, side):
    """Which of the 5 signals agreed on candle i: RSI 1, MACD 2, EMA 4, BB 8, VOL 16. None if the frame has no signal columns."""
    from .signals import NAMES
    p = "L_" if (side == "LONG" or side == 1) else "S_"
    if p + NAMES[0] not in df.columns:
        return None
    return int(sum((1 << q) for q, n in enumerate(NAMES) if bool(df[p + n].iloc[i])))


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
                "ap": round(float(last["atr"] / last["close"]), 4) if last["close"] else None, "pr": checks.get("_prem"),
                "stop": float(last["close"] - (1 if side == "LONG" else -1) * C.ATR_STOP_MULT * last["atr"]),
                "sg": sig_mask(df, len(df) - 1, side)}


_LIVE = {}


def _forming(contract, tf):
    if (contract, tf) not in _LIVE:
        try:
            from .data import klines
            _LIVE[(contract, tf)] = klines(contract, tf, bars=3, closed_only=False)
        except Exception as e:
            print("bot forming candle fetch failed", contract, e)
            _LIVE[(contract, tf)] = None
    return _LIVE[(contract, tf)]


def _fill_forming(r, df, i, side, st_dir):
    live = _forming(r["contract"], r["tf"])
    if live is None or not len(live):
        return False
    row = live[live["time"] == r["t"]]
    if row.empty:
        return False
    ext = pd.concat([df, row[["time", "open", "high", "low", "close", "volume"]]], ignore_index=True).ffill()
    sd = np.append(st_dir, st_dir[-1])
    e = float(row["open"].iloc[0])
    risk = abs(e - (df.close.values[i] - r["side"] * C.ATR_STOP_MULT * df.atr.values[i]))
    r["fee"] = round(0.001 * e / risk, 4) if risk > 0 else 0.0
    r["entry"] = e
    r["last"] = float(row["close"].iloc[0])
    r["wait"] = False
    r["bars"] = 0
    for ex in EXITS:
        if ex in r["done"]:
            continue
        state, R, tx, inf = sim_live(ext, sd, i, side, ex)
        r.setdefault("info", {})[ex] = {k: (round(v, 8) if isinstance(v, float) else v) for k, v in inf.items()} if inf else {}
        r["out"][ex] = round(R, 3)          # never final from a candle still forming
    return True


def update(log, get_frame, supertrend):
    """Bring every logged signal up to date. get_frame(contract, tf) returns the computed candle frame or None."""
    now = time.time()
    for key in [k for k, v in log.items() if now - v["t"] > KEEP_DAYS * 86400]:
        log.pop(key)
    fetched = set()
    for key, r in log.items():
        if r.get("sg") is None and r["tf"] in SG_TFS and now - r["t"] < 90 * 86400:
            fk = (r["contract"], r["tf"])
            if fk in fetched or (len(fetched) < SG_FILL_PER_RUN and time.time() - now < SG_FILL_SECONDS):
                fetched.add(fk)
                try:
                    f = get_frame(r["contract"], r["tf"])
                    if f is not None and len(f):
                        ix = np.flatnonzero(f.time.values == r["t"] - STEP[r["tf"]])
                        if len(ix):
                            r["sg"] = sig_mask(f, int(ix[0]), r["side"])
                except Exception as e:
                    print("sg fill warn", key, e)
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
        if e is None and np.isfinite(df.atr.values[i]):
            # The entry candle has opened but not closed: the trade is in at its open price. Show it as open with the
            # result so far; exits only become final once that candle closes and the closed-candle check runs.
            if _fill_forming(r, df, i, side, st_dir):
                continue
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
    for tf in STEP:
        rs = sorted((r for r in log.values() if r["tf"] == tf), key=lambda r: r["t"])
        cols = {k: [r.get(k) for r in rs] for k in ("t", "sym", "rank", "side", "cnt", "tv", "oi", "fu", "fg", "A", "btc", "vr", "ap", "pr", "entry", "last", "stop")}
        cols["fee"] = [r.get("fee", 0.0) for r in rs]
        cols["st_ok"] = [int(bool(r.get("st_ok"))) for r in rs]
        cols["bars"] = [r.get("bars") for r in rs]
        cols["sg"] = [r.get("sg") for r in rs]
        for ex in EXITS:   # trade-by-trade detail only while that exit is still open (the app shows it on open trades only); keeps the file small
            cols["I_" + ex] = [(r.get("info") or {}).get(ex) if ex not in r["done"] else None for r in rs]
        cols["wait"] = [int(bool(r.get("wait"))) if len(r["done"]) < len(EXITS) else 0 for r in rs]
        for ex in EXITS:
            cols["R_" + ex] = [r["done"][ex][0] if ex in r["done"] else None for r in rs]
            cols["x_" + ex] = [r["done"][ex][1] if ex in r["done"] else None for r in rs]
            cols["N_" + ex] = [r["out"].get(ex) if ex not in r["done"] else None for r in rs]
        meta = {"tf": tf, "made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "rows": len(rs), "exits": EXITS, "tech": TECH}
        (APP / f"live_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": cols}, separators=(",", ":"),
                                                               default=lambda o: o.item() if hasattr(o, "item") else str(o)))


def _score(r):
    pc = bin(r["tv"]).count("1")
    return 10 * r["cnt"] + 10 * r["A"] + 5 * (r["btc"] == 1) + 15 * (r["oi"] == 1 and r["fu"] == 1 and r["fg"] == 1) + 5 * pc


def _series(name):
    try:
        return json.loads((APP / name).read_text())
    except Exception:
        return None


def _at(series, key, t):
    if not series or not series.get("t"):
        return None
    import bisect
    j = bisect.bisect_right(series["t"], t) - 1
    return series[key][j] if j >= 0 else None


def matches(cfg, r, br=None, st=None):
    """Same filters as the app's rowsFor, for one logged signal (perDay handled by the caller)."""
    if r["tf"] != cfg["tf"] or r["cnt"] < cfg["need"] or r["rank"] > cfg["coins"]:
        return False
    if cfg["dir"] != "both" and (cfg["dir"] == "long") != (r["side"] > 0):
        return False
    if bin(r["tv"]).count("1") < cfg["tech"]:
        return False
    if (cfg["oi"] and r["oi"] == 0) or (cfg["fu"] and r["fu"] == 0) or (cfg["fg"] and r["fg"] == 0):
        return False
    if cfg["A"] and not r["A"]:
        return False
    if cfg.get("btc") and r["btc"] == 0:
        return False
    if cfg.get("vol") and not ((r.get("vr") or 0) >= cfg["vol"]):
        return False
    if cfg.get("prem") and r.get("pr") is not None and ((r["side"] > 0 and r["pr"] > cfg["prem"]) or (r["side"] < 0 and r["pr"] < -cfg["prem"])):
        return False
    if cfg.get("wkd") and datetime.fromtimestamp(r["t"], timezone.utc).weekday() >= 5:
        return False
    if cfg.get("stab"):
        v = _at(st, "c7" if cfg["stab"] == 7 else "c30", r["t"])
        if v is not None and ((r["side"] > 0 and v <= 0) or (r["side"] < 0 and v >= 0)):
            return False
    if cfg.get("mkt"):
        m = _at(br, "pct", r["t"])
        if m is not None and ((r["side"] > 0 and m < cfg["mkt"]) or (r["side"] < 0 and m > 100 - cfg["mkt"])):
            return False
    return _score(r) >= (cfg.get("minScore") or 0)


def push_strategies(log, new_keys, base, app_url):
    """Push new signals for each ready-made search strategy to its own ntfy topic (<base>-b<tid>).
    Only the phones subscribed to that topic (via the app's Go live button) get them."""
    import requests
    top = _series("top_bots.json")
    if not base or not top or not new_keys:
        return
    br, st = _series("breadth.json"), _series("stables.json")
    for b in top.get("top", []):
        cfg, tid = b["cfg"], b.get("tid")
        if not tid:
            continue
        hits = []
        for k in new_keys:
            r = log.get(k)
            if not r or time.time() - r["t"] > STEP[r["tf"]] * 1.2 or not matches(cfg, r, br, st):
                continue
            if cfg.get("perDay"):
                day = [x for x in log.values() if x["tf"] == r["tf"] and x["t"] // 86400 == r["t"] // 86400 and matches(cfg, x, br, st)]
                day.sort(key=lambda x: (-_score(x), x["rank"]))
                if r not in day[:cfg["perDay"]]:
                    continue
            hits.append(r)
        if not hits:
            continue
        lines = []
        for r in hits:
            side = "LONG" if r["side"] > 0 else "SHORT"
            px = r.get("last") or 0
            stp = r.get("stop")
            lines.append(f"{side} {r['sym']} {r['tf']} · entry about {px:.6g}" + (f" · stop {stp:.6g}" if stp else ""))
        first = hits[0]
        title = f"{first['tf']} BOT {b.get('name', tid)}: " + (f"{'long' if first['side'] > 0 else 'short'} {first['sym']}" if len(hits) == 1 else f"{len(hits)} signals")
        try:
            rq = requests.post(f"https://ntfy.sh/{base}-b{tid}", data="\n".join(lines).encode(),
                               headers={"Title": title, "Tags": "robot", "Click": app_url}, timeout=20)
            print("bot push", tid, rq.status_code)
        except Exception as e:
            print("bot push error", e)
