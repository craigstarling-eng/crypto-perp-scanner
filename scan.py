"""Live scan. Run just after a candle close. Picks timeframes from the UTC hour:
every hour 1H, every 4th hour 4H, 00 UTC the daily. Alerts only, never trades."""
import argparse
import csv
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from scanner import config as C
from scanner.data import klines, universe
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
    tfs = ["1H"]
    if now.hour % 4 == 0:
        tfs.append("4H")
    if now.hour == 0:
        tfs.append("1D")
    return tfs


def alert_text(sym, tf, p, agree, btc_note):
    dot = "🟢" if p["side"] == "LONG" else "🔴"
    lines = [
        f"{dot} {p['side']} {sym} · {tf} · {p['count']}/5",
        f"Signals: {', '.join(p['fired'])}",
        f"Entry: ~{fmt(p['entry'])}",
        f"Stop: {fmt(p['stop'])} ({p['stop_pct']*100:.1f}% away)",
        f"TP1 (2R): {fmt(p['tp1'])}",
        f"TP2 (3R): {fmt(p['tp2'])}",
        f"Leverage: up to {p['leverage']}x (liq ~{fmt(p['liq'])})",
        f"Size at {C.RISK_PCT:g}% risk on ${C.ACCOUNT_SIZE:,.0f}: ${p['notional']:,.0f} position, ${p['margin']:,.0f} margin",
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
    lines.append("Plan: half off at TP1, stop to entry, rest at TP2.")
    return "\n".join(lines)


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

    coins, skipped = universe()
    print(f"{len(coins)} coins: {' '.join(c['symbol'] for c in coins)}")
    if skipped:
        print(f"no MEXC perp, skipped: {' '.join(skipped)}")

    cache = {}

    def frame(c, tf):
        key = (c["contract"], tf)
        if key not in cache:
            try:
                df = klines(c["contract"], tf, bars=400)
                cache[key] = compute(df) if len(df) >= 80 else None
            except Exception as e:
                print(f"warn: {c['symbol']} {tf}: {e}")
                cache[key] = None
            time.sleep(0.1)
        return cache[key]

    btc = next((c for c in coins if c["symbol"] == "BTC"), None)
    alerts, rows = [], []
    for tf in tfs:
        btc_note = ""
        if btc is not None:
            b = frame(btc, tf)
            if b is not None:
                last = b.iloc[-1]
                btc_note = f"BTC {tf} is {'above' if last['close'] > last['ema50'] else 'below'} its 50 EMA"
        for c in coins:
            df = frame(c, tf)
            if df is None:
                continue
            last = df.iloc[-1]
            for side, col in (("LONG", "fresh_long"), ("SHORT", "fresh_short")):
                if not bool(last[col]):
                    continue
                p = trade_plan(last, side, c["mmr"], c["max_lev"])
                agree = []
                for other in C.TIMEFRAMES:
                    if other == tf:
                        continue
                    o = frame(c, other)
                    if o is not None and bool(o.iloc[-1]["active_long" if side == "LONG" else "active_short"]):
                        agree.append(other)
                note = btc_note if c["symbol"] != "BTC" else ""
                alerts.append(alert_text(c["symbol"], tf, p, agree, note))
                rows.append({"time_utc": f"{last['dt']:%Y-%m-%d %H:%M}", "tf": tf, "symbol": c["symbol"],
                             "side": side, "count": p["count"], "signals": " ".join(p["fired"]),
                             "entry": p["entry"], "stop": p["stop"], "tp1": p["tp1"], "tp2": p["tp2"],
                             "leverage": p["leverage"], "agree": " ".join(agree)})

    OUT.mkdir(exist_ok=True)
    header = f"Perp scan {now:%d %b %H:%M} UTC ({', '.join(tfs)})"
    if alerts:
        body = header + f"\n{len(alerts)} setup(s)\n\n" + "\n\n".join(alerts)
    else:
        body = header + "\nNo 3-of-5 setups."
    body += "\n\nSignals only, not advice. You place every trade yourself."
    print("\n" + body)

    if rows:
        hist = OUT / "history.csv"
        new = not hist.exists()
        with hist.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            if new:
                w.writeheader()
            w.writerows(rows)
    for tf in tfs:
        (OUT / f"latest_{tf}.md").write_text(
            f"# Latest {tf} scan\n\n```\n" + "\n\n".join([a for a in alerts if f" · {tf} · " in a]) + "\n```\n"
            if any(f" · {tf} · " in a for a in alerts) else f"# Latest {tf} scan\n\nNo setups on the last {tf} candle.\n")

    # Hourly runs with nothing found stay quiet. The daily close always reports.
    if alerts or "1D" in tfs:
        send_telegram(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
