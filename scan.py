"""Live scan. Run just after a candle close. Picks timeframes from the UTC hour:
every hour 1H, every 4th hour 4H, 00 UTC the daily. Alerts only, never trades."""
import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from scanner import config as C
from scanner.data import depth_walls, klines, universe
from indicators_test import CANDIDATES
from liquidity_test import liq_weights
from structure_test import structure
from scanner.extras import fear_greed, filter_check, perp_premium
from scanner.export import send_ntfy, write_setups, write_state
from scanner.paper import update as paper_update
from scanner import bots
from indicators_test import supertrend
from scanner.signals import compute, trade_plan

ROOT = Path(__file__).parent
OUT = ROOT / "signals"


def fmt(p: float) -> str:
    if p >= 1000:
        return f"${p:,.0f}"
    if p >= 10:
        return f"${p:,.2f}"
    if p >= 1:
        return f"${p:,.3f}"
    if p >= 0.01:
        return f"${p:.4f}"
    return f"${p:.8f}".rstrip("0")


def due_timeframes(now: datetime):
    tfs = []
    if now.hour % 4 == 0:
        tfs.append("4H")
    if now.hour == 0:
        tfs.append("1D")
    return tfs


def filter_line(fl):
    if not fl:
        return ""
    bits = []
    if fl["oi_chg"] is not None:
        bits.append(f"OI {fl['oi_chg']:+.1f}% (3d) {'✓' if fl['checks']['OI'] else '✗'}")
    if fl["funding"] is not None:
        bits.append(f"funding {fl['funding']*100:.3f}% {'✓' if fl['checks']['Funding'] else '✗'}")
    if fl["fg"] is not None:
        bits.append(f"Fear & Greed {fl['fg']} {'✓' if fl['checks']['F&G'] else '✗'}")
    for k, v in fl["checks"].items():
        if k.startswith("Tech"):
            yes = [n.split()[0] for n, ok in fl["checks"].items() if n in C.TECH_FILTERS and ok]
            bits.append(f"trend filters {k[5:]} {'✓' if v else '✗'}" + (f" ({', '.join(yes)})" if yes else ""))
    return "Filters: " + ", ".join(bits) if bits else ""


def alert_text(sym, tf, p, agree, btc_note):
    dot = "🟢" if p["side"] == "LONG" else "🔴"
    lines = [
        f"{dot} {p['side']} {sym} · {tf} · {p['count']}/5",
        f"Signals: {', '.join(p['fired'])}",
        f"Entry: ~{fmt(p['entry'])}",
        f"Stop: {fmt(p['stop'])} ({p['stop_pct']*100:.1f}% away)",
        *([f"Exit: close at the {tf} close when Supertrend flips (you'll get a push)"] if p.get("exit") == "supertrend"
          else [f"TP1: {fmt(p['tp1'])} (take half off)", f"Then: close the rest when Supertrend flips (you'll get pushes)"] if p.get("exit") == "safer"
          else [f"TP1: {fmt(p['tp1'])}", f"TP2: {fmt(p['tp2'])}"]),
        f"Leverage: up to {p['leverage']}x (liq ~{fmt(p['liq'])})",
        f"Size at {p.get('risk_pct', C.RISK_PCT):g}% risk{' (sized for how jumpy it is)' if p.get('size_mult', 1) != 1 else ''} on ${C.ACCOUNT_SIZE:,.0f}: ${p['notional']:,.0f} position, ${p['margin']:,.0f} margin",
    ]
    notes = []
    if p["above_200"] is not None:
        with_trend = p["above_200"] == (p["side"] == "LONG")
        notes.append(("With" if with_trend else "Against") + " the 200 EMA trend")
    if agree:
        notes.append("Also lined up on " + " and ".join(agree))
    if btc_note:
        notes.append(btc_note)
    if notes:
        lines.append(". ".join(notes) + ".")
    if p.get("filters"):
        lines.append(filter_line(p["filters"]))
    if p.get("unlock"):
        u = p["unlock"]
        lines.append(f"Heads up: {u['pct14']:.1f}% more supply unlocks in the next 14 days" + (f" (biggest on {u['big_day']})." if u.get("big_day") else "."))
    if p.get("structure"):
        lines.append("A-setup: market structure agrees (" + ("higher highs and higher lows)." if p["side"] == "LONG" else "lower highs and lower lows)."))
    if p.get("magnet"):
        lines.append("Estimated liquidations sit toward the target.")
    lines.append("Plan: hard stop as above, close when Supertrend flips. No fixed target." if p.get("exit") == "supertrend"
                 else "Plan: stop to entry once up what you risked, half off at TP1, close the rest when Supertrend flips." if p.get("exit") == "safer"
                 else "Plan: stop to entry once up what you risked, half off at TP1, rest at TP2.")
    return "\n".join(lines)


def refresh_unlocks(coins, force=False):
    """Next-14-day unlocks per coin, refreshed once a day into docs/data/unlocks.json."""
    f = ROOT / "docs" / "data" / "unlocks.json"
    old = json.loads(f.read_text()) if f.exists() else {}
    if old and not force and time.time() - old.get("_ts", 0) < 26 * 3600:
        return old
    try:
        from scanner.unlocks import ahead_pct, schedule, slug_map
        slugs = slug_map()
        out = {"_ts": time.time()}
        today = pd.Timestamp.utcnow().normalize()
        for c in coins:
            slug = slugs.get(c.get("cg_id", ""))
            if not slug:
                continue
            try:
                pct, big_day, big_pct = ahead_pct(schedule(slug), today)
            except Exception as e:
                print("unlock warn", c["symbol"], e)
                continue
            if pct is not None:
                out[c["symbol"]] = {"pct14": round(pct, 2), "big_day": big_day.strftime("%Y-%m-%d") if big_day is not None else None,
                                    "big_pct": round(big_pct, 2) if big_pct is not None else None}
            time.sleep(0.2)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out, separators=(",", ":")))
        print(f"unlocks: {len(out) - 1} coins with schedules")
        return out
    except Exception as e:
        print("unlock refresh failed", e)
        return old


def load_stats():
    f = ROOT / "backtest" / "stats.json"
    return json.loads(f.read_text()) if f.exists() else {}


def score(p, tf, agree, btc_up, stats):
    """Higher is better. Points: signals 3/4/5 = 30/40/50, +10 per other timeframe that agrees,
    +5 with the 200 EMA trend, +5 with BTC's direction, and the backtest's average R
    for this timeframe/side/count x 20 (capped at +/-10). Needs 20+ past trades to count."""
    pts = 10 * p["count"] + 10 * len(agree)
    if p.get("magnet"):
        pts += 5
    if p.get("structure"):
        pts += 10  # market structure agreeing tested best of all on 1D (structure_test.py)
    fl = p.get("filters")
    if fl:
        pts += 15 if fl["pass"] and not fl["unknown"] else -5 * len(fl["fails"])
    if p["above_200"] is not None and p["above_200"] == (p["side"] == "LONG"):
        pts += 5
    if btc_up is not None and btc_up == (p["side"] == "LONG"):
        pts += 5
    st = stats.get(f"{tf}|{p['side']}|{p['count']}") or stats.get(f"{tf}|{p['side']}")
    bt = None
    if st and st["n"] >= 20:
        bt = st["avgR"]
        pts += max(-10, min(10, 20 * bt))
    return round(pts), bt


def send_telegram(text: str):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("(telegram not set up, printing only)")
        return
    for i in range(0, len(text), 3800):
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": text[i:i + 3800], "disable_web_page_preview": True}, timeout=30)
        if not r.ok:
            print(f"telegram error {r.status_code}: {r.text[:200]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", nargs="*", help="override timeframes, eg --tf 1D 4H")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    tfs = args.tf or due_timeframes(now)
    print(f"{now:%Y-%m-%d %H:%M} UTC, scanning {tfs}")

    coins, skipped = universe(max_age_h=0 if "1D" in tfs else 26)
    print(f"{len(coins)} coins: {' '.join(c['symbol'] for c in coins)}")
    if skipped:
        print(f"no MEXC perp, skipped: {' '.join(skipped)}")

    cache = {}

    def frame(c, tf):
        key = (c["contract"], tf)
        if key not in cache:
            try:
                df = klines(c["contract"], tf, bars=400)
                cache[key] = compute(df, profile=C.TF_PROFILE.get(tf, "standard")) if len(df) >= 80 else None
            except Exception as e:
                print(f"warn: {c['symbol']} {tf}: {e}")
                cache[key] = None
            time.sleep(0.1)
        return cache[key]

    btc = next((c for c in coins if c["symbol"] == "BTC"), None)
    stats = load_stats()
    unlocks = refresh_unlocks(coins, force="1D" in tfs)
    fg_now = None
    if C.FILTERS_ON:
        try:
            fg_now = int(fear_greed().iloc[-1])
        except Exception as e:
            print("fear greed fail", e)
    found, rows = [], []
    botlog = bots.load()
    keys_before = set(botlog)
    btc_200 = None
    if btc is not None:
        bd = frame(btc, "1D")
        if bd is not None and not pd.isna(bd.iloc[-1]["ema200"]):
            btc_200 = bool(bd.iloc[-1]["close"] > bd.iloc[-1]["ema200"])
    rank_of = {c["symbol"]: k + 1 for k, c in enumerate(coins)}
    for tf in [t for t in tfs if t in C.ALERT_TFS]:
        btc_note, btc_up = "", None
        if btc is not None:
            b = frame(btc, tf)
            if b is not None:
                last = b.iloc[-1]
                btc_up = bool(last["close"] > last["ema50"])
                btc_note = f"BTC {tf} is {'above' if btc_up else 'below'} its 50 EMA"
        for c in coins:
            df = frame(c, tf)
            if df is None:
                continue
            last = df.iloc[-1]
            for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
                if not bool(last[col]):
                    continue
                p = trade_plan(last, side, c["mmr"], c["max_lev"])
                p["exit"] = C.EXIT_MODE.get(tf, "targets")
                if C.VOL_SIZE.get(tf) and last["close"]:
                    ap = float(last["atr"]) / float(last["close"])
                    lo, hi = C.VOL_SIZE_RANGE
                    m = round(min(hi, max(lo, C.VOL_SIZE_MED / ap)), 2) if ap > 0 else 1.0
                    p.update({"size_mult": m, "risk_pct": round(C.RISK_PCT * m, 2), "notional": p["notional"] * m, "margin": p["margin"] * m})
                u = unlocks.get(c["symbol"])
                if u and (u.get("pct14") or 0) >= C.UNLOCK_WARN_PCT:
                    p["unlock"] = u
                if C.FILTERS_ON and tf in C.FILTER_TFS:
                    fl = filter_check(c["symbol"], c["contract"], side, fg_now)
                    agree_n = 0
                    for name in C.TECH_FILTERS:
                        ls, ss = CANDIDATES[name](df)
                        ok = bool((ls if side == "LONG" else ss).fillna(False).iloc[-1])
                        fl["checks"][name] = ok
                        agree_n += ok
                    if C.TECH_FILTERS:
                        tech_ok = agree_n >= C.TECH_MIN_AGREE
                        fl["checks"][f"Tech {agree_n}/{len(C.TECH_FILTERS)}"] = tech_ok
                        if not tech_ok:
                            fl["fails"].append("Tech")
                    if C.PREM_MAX.get(tf):
                        pr = perp_premium(c["contract"], tf, last["time"], last["close"])
                        fl["premium"] = pr
                        ok = None if pr is None else (pr <= C.PREM_MAX[tf] if side == "LONG" else pr >= -C.PREM_MAX[tf])
                        fl["checks"]["Premium"] = ok
                        if ok is None:
                            fl["unknown"].append("Premium")
                        elif not ok:
                            fl["fails"].append("Premium")
                    fl["pass"] = not fl["fails"]
                    p["filters"] = fl
                    try:
                        su, sd = structure(df.tail(220).reset_index(drop=True))
                        p["structure"] = bool((su if side == "LONG" else sd).iloc[-1])
                    except Exception as e:
                        print("structure warn", e)
                    try:
                        tw, ag = liq_weights(df, len(df) - 1, p["entry"], side, p["entry"] * p["stop_pct"])
                        p["magnet"] = bool(tw > ag)
                    except Exception as e:
                        print("magnet warn", e)
                agree = []
                for other in C.TIMEFRAMES:
                    if other == tf:
                        continue
                    o = frame(c, other)
                    if o is not None and bool(o.iloc[-1]["active_long" if side == "LONG" else "active_short"]):
                        agree.append(other)
                note = btc_note if c["symbol"] != "BTC" else ""
                pts, bt = score(p, tf, agree, btc_up if c["symbol"] != "BTC" else None, stats)
                found.append({"score": pts, "sym": c["symbol"], "tf": tf, "p": p, "agree": agree,
                              "text": alert_text(c["symbol"], tf, p, agree, note), "bt": bt})
                rows.append({"time_utc": f"{last['dt']:%Y-%m-%d %H:%M}", "tf": tf, "symbol": c["symbol"],
                             "side": side, "count": p["count"], "signals": " ".join(p["fired"]),
                             "entry": p["entry"], "stop": p["stop"], "tp1": p["tp1"], "tp2": p["tp2"],
                             "leverage": p["leverage"], "agree": " ".join(agree), "score": pts,
                             "passed": "0" if (p.get("filters") and not p["filters"]["pass"]) else "1",
                             "size_mult": p.get("size_mult", 1)})
                if tf in bots.STEP:
                    try:
                        ck = dict((p.get("filters") or {}).get("checks", {}))
                        ck["_prem"] = (p.get("filters") or {}).get("premium")
                        for name in bots.TECH:
                            if name not in ck:
                                ls, ss = CANDIDATES[name](df)
                                ck[name] = bool((ls if side == "LONG" else ss).fillna(False).iloc[-1])
                        A = p.get("structure")
                        if A is None:
                            su, sd = structure(df.tail(220).reset_index(drop=True))
                            A = bool((su if side == "LONG" else sd).iloc[-1])
                        bots.record(botlog, tf, c["symbol"], c["contract"], rank_of[c["symbol"]], side, df, ck, A,
                                    None if btc_200 is None else btc_200 == (side == "LONG"), p["count"])
                    except Exception as e:
                        print("bot log warn", c["symbol"], e)

    OUT.mkdir(exist_ok=True)
    found.sort(key=lambda x: -x["score"])
    for tf_, n_best in C.BEST_PER_DAY.items():
        ok = [x for x in found if x["tf"] == tf_ and x["p"].get("filters") and x["p"]["filters"]["pass"]]
        for k, x in enumerate(ok):
            fl = x["p"]["filters"]
            fl["checks"][f"Best {n_best} today"] = k < n_best
            if k >= n_best:
                fl["fails"].append(f"Best {n_best}"); fl["pass"] = False
                for r in rows:
                    if (r["tf"], r["symbol"], r["side"]) == (tf_, x["sym"], x["p"]["side"]):
                        r["passed"] = "0"
    top = found[:10]
    alerts = [f"#{i} · score {x['score']}\n" + x["text"] for i, x in enumerate(top, 1)]
    header = f"Perp scan {now:%d %b %H:%M} UTC ({', '.join(tfs)})"
    if top:
        ranking = [f"{i}. {x['p']['side']} {x['sym']} {x['tf']} · {x['p']['count']}/5"
                   + (f" +{'/'.join(x['agree'])}" if x["agree"] else "") + f" · {x['score']}"
                   for i, x in enumerate(top, 1)]
        extra = f" (showing best 10 of {len(found)})" if len(found) > 10 else ""
        body = (header + f"\nTop setups{extra}:\n" + "\n".join(ranking) + "\n\n" + "\n\n".join(alerts)
                + "\n\nScore: 10 per indicator, +10 per other timeframe agreeing, +5 with the 200 EMA, "
                  "+5 with BTC, plus up to +/-10 from the backtest record.")
    else:
        body = header + "\nNo 3-of-5 setups."
    body += "\n\nSignals only, not advice. You place every trade yourself."
    print("\n" + body)

    hist = OUT / "history.csv"
    old_rows = list(csv.DictReader(hist.open())) if hist.exists() else []
    seen = {(r["time_utc"], r["tf"], r["symbol"], r["side"]) for r in old_rows}
    fresh_rows = [r for r in rows if (r["time_utc"], r["tf"], r["symbol"], r["side"]) not in seen]
    if fresh_rows:
        fields = list(rows[0].keys())
        with hist.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for r in old_rows:
                r.pop(None, None)
                w.writerow({k: r.get(k, "") for k in fields})
            w.writerows(fresh_rows)
    for tf in tfs:
        (OUT / f"latest_{tf}.md").write_text(
            f"# Latest {tf} scan\n\n```\n" + "\n\n".join(f"score {x['score']}\n{x['text']}" for x in found if x["tf"] == tf) + "\n```\n"
            if any(x["tf"] == tf for x in found) else f"# Latest {tf} scan\n\nNo setups on the last {tf} candle.\n")

    # Phone app data
    for tf in tfs:
        write_state(tf, coins, frame)

    # Order book walls for coins with setups and the top 10 (live info for coin pages, not scored)
    try:
        dfile = ROOT / "docs" / "data" / "depth.json"
        depth = json.loads(dfile.read_text()) if dfile.exists() else {}
        want = {x["sym"] for x in found} | {c["symbol"] for c in coins[:10]}
        for c in coins:
            if c["symbol"] in want:
                try:
                    w = depth_walls(c["contract"], c.get("csize", 1))
                    if w:
                        depth[c["symbol"]] = w
                except Exception as e:
                    print("depth warn", c["symbol"], e)
                time.sleep(0.1)
        dfile.write_text(json.dumps(depth, separators=(",", ":")))
    except Exception as e:
        print("depth error", e)

    # Paper trades: reuse this run's candles, fetch more only for open trades on other timeframes
    by_contract = {c["contract"]: c for c in coins}
    extra = {}

    def paper_frame(contract, tf):
        c = by_contract.get(contract)
        if c is not None and (contract, tf) in cache and cache[(contract, tf)] is not None:
            return cache[(contract, tf)]
        if (contract, tf) not in extra:
            try:
                extra[(contract, tf)] = klines(contract, tf, bars=400)
            except Exception as e:
                print(f"paper warn {contract} {tf}: {e}")
                extra[(contract, tf)] = None
        return extra[(contract, tf)]
    try:
        book = paper_update(OUT / "history.csv", paper_frame, {c["symbol"]: c["contract"] for c in coins},
                            {c["symbol"]: c.get("cg_id") for c in coins if c.get("cg_id")})
        print("paper:", book["summary"].get("All"))
    except Exception as e:
        print(f"paper tracker error: {e}")
    # Market trend gauge for the app: share of the top 100 above their own 200-day average, once per daily close
    if "1D" in tfs:
        try:
            bfile = Path(__file__).parent / "docs" / "data" / "breadth.json"
            br = json.loads(bfile.read_text()) if bfile.exists() else {"t": [], "pct": []}
            ups, n, tkey = 0, 0, None
            for c in coins:
                d1 = cache.get((c["contract"], "1D"))
                if d1 is None or len(d1) < 220 or pd.isna(d1.iloc[-1]["ema200"]):
                    continue
                n += 1; ups += bool(d1.iloc[-1]["close"] > d1.iloc[-1]["ema200"])
                tkey = int(d1.iloc[-1]["time"]) + 86400
            if n >= 20 and tkey and (not br["t"] or tkey > br["t"][-1]):
                br["t"].append(tkey); br["pct"].append(round(100 * ups / n, 1))
                br["made"] = now.isoformat(timespec="minutes")
                bfile.write_text(json.dumps(br, separators=(",", ":")))
                print("market trend:", br["pct"][-1], "% above 200-day")
        except Exception as e:
            print("breadth warn", e)
        try:   # market view per day for the Lab's Market view picker
            from scanner.regime import to_json as regime_json
            rg = regime_json(klines("BTC_USDT", "1D", bars=1500))
            (Path(__file__).parent / "docs" / "data" / "regime.json").write_text(json.dumps(rg, separators=(",", ":")))
            print("market view now:", rg["now"]["label"])
        except Exception as e:
            print("regime warn", e)

    # Stablecoin supply for the app's Lab switch and paper bots, once per daily close
    if "1D" in tfs:
        try:
            from stable_test import supply
            sp = supply()
            c7, c30 = (sp / sp.shift(7) - 1) * 100, (sp / sp.shift(30) - 1) * 100
            ok = c30.dropna().index
            (Path(__file__).parent / "docs" / "data" / "stables.json").write_text(json.dumps({"made": now.isoformat(timespec="minutes"),
                "t": [int(x) for x in ok], "c7": [round(float(c7[x]), 2) for x in ok], "c30": [round(float(c30[x]), 2) for x in ok],
                "usd_bn": round(float(sp.iloc[-1]) / 1e9, 1)}, separators=(",", ":")))
        except Exception as e:
            print("stables warn", e)

    # 8 hour and 12 hour signals for the Binance tab's paper bots (his "Add them", 31 Dec). Logged only, never alerted.
    # Checked at the run after each candle closes (and the next hour, in case one is missed), last 3 closed candles.
    for tf, hrs in (("8H", 8), ("12H", 12)):
        if now.hour % hrs not in (0, 1) and not os.getenv("BOT_TFS_NOW"):
            continue
        added = 0
        for c in coins:
            try:
                raw = klines(c["contract"], tf, bars=400)
                if raw is None or len(raw) < 230:
                    continue
                df = compute(raw, profile=C.TF_PROFILE.get(tf, "standard"))
                extra[("bot", c["contract"], tf)] = df
                for back in (0, 1, 2):
                    sub = df.iloc[:len(df) - back] if back else df
                    last = sub.iloc[-1]
                    for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
                        if not bool(last[col]):
                            continue
                        key = f"{tf}|{c['symbol']}|{side}|{int(last['time']) + bots.STEP[tf]}"
                        if key in botlog:
                            continue
                        ck = {}
                        if back == 0:   # live filters only make sense for the candle that just closed
                            fl = filter_check(c["symbol"], c["contract"], side, fg_now)
                            ck = dict(fl.get("checks", {}))
                            ck["_prem"] = perp_premium(c["contract"], tf, last["time"], last["close"])
                        for name in bots.TECH:
                            ls, ss = CANDIDATES[name](sub)
                            ck[name] = bool((ls if side == "LONG" else ss).fillna(False).iloc[-1])
                        su, sd = structure(sub.tail(220).reset_index(drop=True))
                        A = bool((su if side == "LONG" else sd).iloc[-1])
                        cnt = int(last["n_long"] if side == "LONG" else last["n_short"])
                        bots.record(botlog, tf, c["symbol"], c["contract"], rank_of[c["symbol"]], side, sub, ck, A,
                                    None if (back or btc_200 is None) else btc_200 == (side == "LONG"), cnt)
                        added += 1
            except Exception as e:
                print("bot log", tf, "warn", c["symbol"], e)
            time.sleep(0.05)
        print("bot log:", tf, "added", added)

    # Bot log self-heal: pick up fresh signals from the two candles before the latest one, in case a run was missed
    # or two runs overlapped. Filters that need live data (OI, funding, Fear & Greed) count as unknown for these.
    for tf in [t for t in tfs if t in bots.STEP]:
        for c in coins:
            df = cache.get((c["contract"], tf))
            if df is None or len(df) < 230:
                continue
            for back in (1, 2):
                sub = df.iloc[:len(df) - back]
                last = sub.iloc[-1]
                for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
                    if not bool(last[col]):
                        continue
                    key = f"{tf}|{c['symbol']}|{side}|{int(last['time']) + bots.STEP[tf]}"
                    if key in botlog:
                        continue
                    try:
                        ck = {}
                        for name in bots.TECH:
                            ls, ss = CANDIDATES[name](sub)
                            ck[name] = bool((ls if side == "LONG" else ss).fillna(False).iloc[-1])
                        su, sd = structure(sub.tail(220).reset_index(drop=True))
                        A = bool((su if side == "LONG" else sd).iloc[-1])
                        cnt = int(last["n_long"] if side == "LONG" else last["n_short"])
                        bots.record(botlog, tf, c["symbol"], c["contract"], rank_of[c["symbol"]], side, sub, ck, A, None, cnt)
                        print("bot log: added missed", key)
                    except Exception as e:
                        print("bot log heal warn", c["symbol"], e)

    # Paper bots: bring the live signal log up to date for every logged signal still running
    try:
        def bot_frame(contract, tf):
            if (contract, tf) in cache and cache[(contract, tf)] is not None:
                return cache[(contract, tf)]
            raw = paper_frame(contract, tf)
            if raw is None or len(raw) < 80:
                return None
            key = ("bot", contract, tf)
            if key not in extra:
                extra[key] = compute(raw, profile=C.TF_PROFILE.get(tf, "standard"))
            return extra[key]
        bots.update(botlog, bot_frame, supertrend)
        bots.write(botlog)
        try:
            from scanner.export import APP_URL
            bots.push_strategies(botlog, set(botlog) - keys_before, os.getenv("NTFY_TOPIC"), APP_URL)
        except Exception as e:
            print("bot push warn", e)
        if C.ALERT_SOURCE == "bots":
            try:
                from scanner.export import APP_URL
                bots.push_alert_bots(botlog, set(botlog) - keys_before, os.getenv("NTFY_TOPIC"), APP_URL + "#today")
            except Exception as e:
                print("alert bots warn", e)
        print("bot log:", len(botlog), "signals")
    except Exception as e:
        print(f"bot log error: {e}")
    # Breakout-type trading styles: rebuilt from the daily candles so their paper bots and Go live strategies can follow them
    if "1D" in tfs:
        try:
            from scanner import styles_live
            styles_live.write({c["symbol"]: frame(c, "1D") for c in coins}, rank_of)
        except Exception as e:
            print(f"styles live error: {e}")
    write_setups(found, now, tfs, OUT / "history.csv", stats)

    try:   # security watch (hacks, strange moves) before the pushes, so a new signal on a coin mid-exploit carries a warning
        from scanner.security import run as security_run
        security_run(coins, klines)
    except Exception as e:
        print("security error", e)

    # Push: ntfy gets every timeframe on its own topic. Telegram only gets TELEGRAM_TFS (default daily).
    # 1D setups that fail a tested filter still show in the app but don't push.
    new_keys = {(r["tf"], r["symbol"], r["side"]) for r in fresh_rows}
    if C.ALERT_SOURCE == "live":   # 2 Jan: alerts now come from the #1 Binance bots (bots.push_alert_bots); "live" brings these back
        send_ntfy([x for x in found if (x["tf"], x["sym"], x["p"]["side"]) in new_keys
                   and not (x["p"].get("filters") and not x["p"]["filters"]["pass"])], tfs)
    if "1D" in tfs and C.ALERT_SOURCE == "live":
        try:
            from scanner.export import daily_summary
            daily_summary()
        except Exception as e:
            print("daily summary error", e)
    tg = [x for x in top if x["tf"] in C.TELEGRAM_TFS]
    if C.TELEGRAM_ON and (tg or "1D" in tfs):
        tg_alerts = [f"#{i} · score {x['score']}\n" + x["text"] for i, x in enumerate(tg, 1)]
        tg_body = (header + (f"\n{len(tg)} setup(s)\n\n" + "\n\n".join(tg_alerts) if tg else "\nNo 3-of-5 setups on " + "/".join(C.TELEGRAM_TFS) + ".")
                   + "\n\nSignals only, not advice. You place every trade yourself.")
        send_telegram(tg_body)
    try:   # free news headlines and macro dates for the Today tab, every 2 hours
        from scanner.news import update as news_update
        news_update()
    except Exception as e:
        print("news error", e)
    try:   # monthly rescan: rebuild the Lab's test data a few coins per hourly run; the app then re-picks the top 10 bots
        from lab_data import monthly_step
        msg = monthly_step(budget_s=150)
        if msg:
            print(msg)
        if msg == "monthly rescan: Lab data rebuilt" and os.getenv("NTFY_TOPIC"):
            import requests
            from scanner.export import APP_URL
            requests.post(f"https://ntfy.sh/{os.getenv('NTFY_TOPIC')}-1d", timeout=20, headers={"Title": "Monthly rescan done", "Tags": "repeat", "Click": APP_URL + "#model"},
                          data="Fresh test data is in. Open the app and it re-picks the top 10 daily and 4 hour bots. The Model tab shows what changed and any suggested changes to your alert rule.".encode())
    except Exception as e:
        print("monthly rescan error", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
