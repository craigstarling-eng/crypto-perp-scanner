"""Dump test (his ask 31 Dec, "Test it after"): did sharp dumps on huge volume give an edge, shorting them or buying
the bounce? Test only, nothing goes live.
Data: Binance USDT perps, hourly candles, from Jan 2020, every coin while it was in that month's top 100 by volume
(research/long/top100_by_month.json, dead coins included). Same rules as the app's strange-move alarm (scanner/security.py):
1 hour down 8%+ on 5x the prior day's average hourly volume, or 3 hours down 15%+ on 3x, and at least 3x Bitcoin's move.
One event per coin per 72 hours.
Trades: entry at the open one hour after the alarm candle closes (time to see the push and act), or at the next open
for the 'fast' case. Stop 10% from entry, checked on hourly highs and lows. Closed at 1, 3 or 7 days. 0.2% fees and
slippage. Sized so the stop costs 1% of the account (a 10% position), compounding from $1,000.
Delisted: the coin's candles stop before the 7 days are up (and not because the data ends today)."""
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import long_data as L
from scanner.security import RULES

OUT = Path(__file__).parent / "research" / "long"
FEE, STOP, RISK = 0.002, 0.10, 0.01
HOLDS = {"1 day": 24, "3 days": 72, "7 days": 168}


def months_after(m, n=1):
    y, mo = map(int, m.split("-")); out = []
    for _ in range(n):
        mo += 1
        if mo > 12:
            y, mo = y + 1, 1
        out.append(f"{y}-{mo:02d}")
    return out


def hourly(sym, months, cur):
    keys = [f"data/futures/um/monthly/klines/{sym}/1h/{sym}-1h-{m}.zip" for m in months if m != cur]
    if cur in months:
        keys += [k for k in L.listing(f"data/futures/um/daily/klines/{sym}/1h/") if f"-1h-{cur}-" in k]
    return L.kl_from(keys)


def alarms(df, btc):
    if len(df) < 30:
        return []
    o, c, v, t = df.open.values, df.close.values, df.volume.values, df.time.values
    b = btc.set_index("time")
    bo, bc = b.open.reindex(t).values, b.close.reindex(t).values
    out, last = [], -1e18
    for i in range(27, len(df)):
        if t[i] - t[i - 26] != 26 * 3600:      # need 27 straight hours
            continue
        base = v[i - 26:i - 2].mean()
        if base <= 0:
            continue
        r1, r3 = c[i] / o[i] - 1, c[i] / o[i - 2] - 1
        b1 = bc[i] / bo[i] - 1 if bo[i] == bo[i] else 0.0
        b3 = bc[i] / bo[i - 2] - 1 if bo[i - 2] == bo[i - 2] and bc[i] == bc[i] else 0.0
        a = r1 * 100 <= RULES["drop1h"] and v[i] / base >= RULES["vol1h"] and r1 <= RULES["btc_mult"] * min(b1, -0.001)
        z = r3 * 100 <= RULES["drop3h"] and v[i - 2:i + 1].mean() / base >= RULES["vol3h"] and r3 <= RULES["btc_mult"] * min(b3, -0.001)
        if (a or z) and t[i] - last >= 72 * 3600:
            out.append({"i": i, "t": int(t[i]) + 3600, "r": round(min(r1, r3) * 100, 1), "volx": round(max(v[i], v[i - 2:i + 1].mean()) / base, 1)})
            last = t[i]
    return out


def trade(df, i0, side, hold):
    """Entry at candle i0's open; stop 10%; exit at the close hold hours later. Returns (% of account, delisted)."""
    o, h, l, c, t = df.open.values, df.high.values, df.low.values, df.close.values, df.time.values
    if i0 >= len(df):
        return None, True
    e = o[i0]; stop = e * (1 - STOP) if side > 0 else e * (1 + STOP)
    end_t = t[i0] + hold * 3600
    j = i0
    while j < len(df) and t[j] < end_t:
        if side > 0 and l[j] <= stop:
            x = min(stop, o[j]); break
        if side < 0 and h[j] >= stop:
            x = max(stop, o[j]); break
        j += 1
    else:
        j -= 1
        x = c[j]
    ret = side * (x / e - 1) - FEE
    ran_out = j >= len(df) - 1 and t[-1] + 3600 < end_t      # candles stop before the hold is up (not a stop-out)
    return ret * (RISK / STOP), ran_out


def summary(rs):
    rs = [r for r in rs if r is not None]
    if not rs:
        return {"n": 0}
    eq, peak, dd = 1000.0, 1000.0, 0.0
    for r in rs:
        eq *= 1 + r; peak = max(peak, eq); dd = max(dd, 1 - eq / peak)
    return {"n": len(rs), "win": round(100 * np.mean([r > 0 for r in rs])), "avg": round(100 * np.mean(rs), 3),
            "end": round(eq), "dd": round(100 * dd, 1)}


def main():
    t0 = time.time()
    top = json.loads((OUT / "top100_by_month.json").read_text())
    cur = time.strftime("%Y-%m", time.gmtime())
    by = {}
    for m, d in top.items():
        for s in d:
            by.setdefault(s, set()).add(m)
    L.progress(f"dump test: {len(by)} coins")
    allm = sorted({m for ms in by.values() for m in ms} | {cur})
    btc = hourly("BTCUSDT", allm, cur)
    try:
        hk = requests.get("https://api.llama.fi/hacks", timeout=60).json()
    except Exception as e:
        print("hacks warn", e); hk = []
    hk_t = {}
    for h in hk:
        n = re.sub(r"[^a-z0-9]", "", str(h.get("name", "")).lower())
        if n:
            hk_t.setdefault(n, []).append((h.get("date") or 0) / (1000 if (h.get("date") or 0) > 1e12 else 1))
    events = []
    for k, (sym, ms) in enumerate(sorted(by.items())):
        if L.SKIP.match(sym) or sym == "BTCUSDT":
            continue
        need = sorted(set(ms) | {x for m in ms for x in months_after(m)})
        need = [m for m in need if m <= cur]
        df = hourly(sym, need, cur)
        if len(df) < 30:
            continue
        df = df[df.time >= df.time.iloc[0] + 7 * 86400].reset_index(drop=True)   # skip launch week
        base = L.base_of(sym).lower()
        for a in alarms(df, btc):
            if time.strftime("%Y-%m", time.gmtime(a["t"] - 3600)) not in ms:
                continue
            ev = {"sym": sym, "t": a["t"], "drop": a["r"], "volx": a["volx"],
                  "hack": any(abs(x - a["t"]) < 3 * 86400 for n, xs in hk_t.items() if base and (n == base or n.startswith(base)) for x in xs)}
            for side, nm in ((-1, "short"), (1, "bounce")):
                for hn, hh in HOLDS.items():
                    for lag, ln in ((1, "late"), (0, "fast")):
                        r, dl = trade(df, a["i"] + 1 + lag, side, hh)
                        ev[f"{nm}|{hn}|{ln}"] = r
                        if nm == "bounce" and hn == "7 days" and ln == "late":
                            ev["delisted"] = bool(dl and a["t"] + 168 * 3600 < time.time() - 2 * 86400 and not L.listing(f"data/futures/um/daily/klines/{sym}/1h/{sym}-1h-{time.strftime('%Y-%m-%d', time.gmtime(a['t'] + 9 * 86400))}"))
            events.append(ev)
        if k % 25 == 0:
            L.progress(f"dump test: {k}/{len(by)} coins, {len(events)} dumps, {int(time.time()-t0)}s")
    events.sort(key=lambda e: e["t"])
    res = {"events": len(events), "rules": RULES, "stop": STOP, "fee": FEE, "made": int(time.time())}
    for key in [k for k in (events[0] if events else {}) if "|" in k]:
        res[key] = summary([e[key] for e in events])
        res[key + "|hack"] = summary([e[key] for e in events if e["hack"]])
    yrs = {}
    for e in events:
        y = time.strftime("%Y", time.gmtime(e["t"]))
        yrs.setdefault(y, {"n": 0, "short": [], "bounce": []})
        yrs[y]["n"] += 1; yrs[y]["short"].append(e["short|3 days|late"]); yrs[y]["bounce"].append(e["bounce|3 days|late"])
    res["years"] = {y: {"n": v["n"], "short": summary(v["short"]), "bounce": summary(v["bounce"])} for y, v in yrs.items()}
    res["delisted"] = sum(e.get("delisted", False) for e in events)
    res["hack_matched"] = sum(e["hack"] for e in events)
    res["biggest"] = sorted(events, key=lambda e: e["drop"])[:15]
    (OUT / "dump_test.json").write_text(json.dumps(res, indent=1, default=float))
    for k, v in res.items():
        if "|" in k and not k.endswith("|hack"):
            print(k, v)
    print("years", json.dumps(res["years"])); print("events", len(events), "delisted", res["delisted"], "hack", res["hack_matched"])
    L.progress(f"dump test done: {len(events)} dumps")


if __name__ == "__main__":
    main()
