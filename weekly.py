"""Weekly self-check. Re-tests the live 1D rule on fresh data and reads the paper trade log.
Report only: it never changes any setting. Writes docs/data/health.json and sends one push."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from backtest import HISTORY, stats
from indicators_test import CANDIDATES, make_sim, trades_for
from scanner import config as C
from scanner.data import klines, universe
from scanner.export import APP_URL
from scanner.signals import compute

ROOT = Path(__file__).parent
APP = ROOT / "docs" / "data"
REFERENCE = {"plain_1y": 0.146, "live_1y": 0.229}   # round 3 out-of-sample, whole top 100 (Dec 2026)


def pct(r):
    from scanner import config as _C
    return f"{r*_C.RISK_PCT:+.2f}%"


def main():
    coins, _ = universe(top_n=C.TOP_N)
    now = pd.Timestamp.utcnow()
    cut1y, cut90 = int((now - pd.Timedelta(days=365)).timestamp()), int((now - pd.Timedelta(days=90)).timestamp())
    plain, live, per_filter = [], [], {n: [] for n in C.TECH_FILTERS}
    for k, c in enumerate(coins):
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        sim = make_sim(df)
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        L, S = df.fresh_long & warm, df.fresh_short & warm
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        plain += trades_for(df, sim, L, S, c["symbol"])
        cl = sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        cs = sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        live += trades_for(df, sim, L & cl, S & cs, c["symbol"])
        for n in C.TECH_FILTERS:
            per_filter[n] += trades_for(df, sim, L & cand[n][0], S & cand[n][1], c["symbol"])

    def window(rows, since):
        t = pd.DataFrame(rows)
        return stats(t[t.time >= since], "split") if len(t) else {"trades": 0}

    p1, l1, l90 = window(plain, cut1y), window(live, cut1y), window(live, cut90)
    filt = {n: window(r, cut1y) for n, r in per_filter.items()}
    flags = []
    if l1.get("trades", 0) and l1["avgR"] < REFERENCE["live_1y"] / 2:
        flags.append(f"Live rule's last year averages {pct(l1['avgR'])} of account a trade, under half the {pct(REFERENCE['live_1y'])} it tested at.")
    if l90.get("trades", 0) >= 10 and l90["avgR"] < 0:
        flags.append(f"Last 90 days are losing: {pct(l90['avgR'])} of account a trade over {l90['trades']} trades.")
    if l1.get("trades", 0) and p1.get("trades", 0) and l1["avgR"] <= p1["avgR"]:
        flags.append("The trend filters aren't beating the plain signals over the last year.")
    for n, s in filt.items():
        if s.get("trades", 0) and p1.get("trades", 0) and s["avgR"] <= p1["avgR"]:
            flags.append(f"{n} on its own isn't beating the plain signals over the last year.")
    paper = {}
    pf = APP / "paper.json"
    if pf.exists():
        paper = json.loads(pf.read_text()).get("summary", {})
        p1d = paper.get("1D|passed", {})
        if p1d.get("closed", 0) >= 10 and (p1d.get("avgR") or 0) < 0:
            flags.append(f"Paper trades on 1D alerts that passed the filters are losing: {pct(p1d['avgR'])} a trade over {p1d['closed']}.")
    verdict = "Edge holding" if not flags else "Worth a look"
    health = {"run": datetime.now(timezone.utc).isoformat(timespec="minutes"), "verdict": verdict, "flags": flags,
              "plain_1y": p1, "live_1y": l1, "live_90d": l90, "filters_1y": filt, "paper": paper, "reference": REFERENCE}
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "health.json").write_text(json.dumps(health, default=lambda o: o.item() if hasattr(o, "item") else None))
    md = [f"# Weekly self-check {datetime.now(timezone.utc):%Y-%m-%d}", "", f"**{verdict}**", ""] + [f"- {f}" for f in flags] + [
        "", f"Live rule, last year: {l1}", f"Live rule, last 90 days: {l90}", f"Plain 3 of 5, last year: {p1}", "",
        "Per filter, last year:"] + [f"- {n}: {s}" for n, s in filt.items()] + ["", f"Paper trades: {json.dumps(paper)}"]
    (ROOT / "backtest" / "weekly.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))

    topic = os.getenv("NTFY_TOPIC")
    if topic:
        f = lambda s: f"{pct(s['avgR'])} a trade over {s['trades']}" if s.get("trades") else "no trades"
        body = (f"Live 1D rule, last year: {f(l1)}. Last 90 days: {f(l90)}.\n"
                + ("\n".join(flags) if flags else "Nothing fading. No settings changed, this is a report only."))
        try:
            requests.post(f"https://ntfy.sh/{topic}-1d", data=body.encode(), timeout=20,
                          headers={"Title": f"1D WEEKLY CHECK: {verdict}", "Tags": "clipboard", "Click": APP_URL})
        except requests.RequestException as e:
            print("ntfy error", e)


if __name__ == "__main__":
    main()
