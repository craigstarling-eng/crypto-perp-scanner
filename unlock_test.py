"""Token unlocks vs the live 1D rule, top 30, last year held back.
Unlock = supply unlocked in the 14 days after the signal, as % of supply unlocked at the signal."""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import CANDIDATES
from liquidity_test import sim
from scanner import config as C
from scanner.data import klines, universe
from scanner.signals import compute
from scanner.unlocks import ahead_pct, schedule, slug_map

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"


def main():
    coins, _ = universe(top_n=30)
    slugs = slug_map()
    print("tokens with schedules:", len(slugs))
    cut = pd.Timestamp.utcnow() - pd.Timedelta(days=365)
    rows, covered = [], []
    for c in coins[:30]:
        slug = slugs.get(c.get("cg_id", ""))
        cum = pd.Series(dtype=float)
        if slug:
            try:
                cum = schedule(slug)
                covered.append(c["symbol"])
            except Exception as e:
                print("schedule warn", c["symbol"], e)
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        for side, fresh, k in (("LONG", df.fresh_long, 0), ("SHORT", df.fresh_short, 1)):
            vote = sum(cand[n][k].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
            s = 1 if side == "LONG" else -1
            for i in np.flatnonzero((fresh & warm & vote).values):
                i = int(i)
                a = df.atr.values[i]
                if not np.isfinite(a):
                    continue
                cl, d = df.close.values[i], C.ATR_STOP_MULT * a
                r = sim(df, i, side, cl - s * d, cl + s * 2 * d, cl + s * 3 * d)
                if r is None:
                    continue
                pct, _, _ = ahead_pct(cum, df.dt.iloc[i].normalize()) if len(cum) else (None, None, None)
                rows.append({"symbol": c["symbol"], "side": side, "dt": df.dt.iloc[i], "time": int(df.time.iloc[i]),
                             "split": r, "unlock14": pct})
        time.sleep(0.2)
    t = pd.DataFrame(rows)
    t["exit_time"] = t["time"]
    known = t[t.unlock14.notna()]
    IS, OOS = t[t.dt < cut], t[t.dt >= cut]
    kIS, kOOS = known[known.dt < cut], known[known.dt >= cut]
    st = lambda x: stats(x, "split") if len(x) else {"trades": 0}
    table = []

    def add(name, a, b, keep=""):
        table.append({"test": name, "IS trades": a.get("trades"), "IS avgR": a.get("avgR"), "IS DD": a.get("maxDD_R"),
                      "OOS trades": b.get("trades"), "OOS avgR": b.get("avgR"), "OOS DD": b.get("maxDD_R"), "keep": keep})
    bi, bo = st(IS), st(OOS)
    add("Live rule, all trades", bi, bo, "baseline")
    kbi, kbo = st(kIS), st(kOOS)
    add("  only coins with unlock data", kbi, kbo)
    for th in (1.0, 2.0):
        bigL = lambda x: x[(x.side == "LONG") & (x.unlock14 >= th)]
        add(f"  longs with {th:g}%+ unlocking in the next 14 days", st(bigL(kIS)), st(bigL(kOOS)))
        bigS = lambda x: x[(x.side == "SHORT") & (x.unlock14 >= th)]
        add(f"  shorts with {th:g}%+ unlocking in the next 14 days", st(bigS(kIS)), st(bigS(kOOS)))
        skip = lambda x: x[~((x.side == "LONG") & (x.unlock14.fillna(0) >= th))]
        a, b = st(skip(IS)), st(skip(OOS))
        ok = a["avgR"] > bi["avgR"] and b["avgR"] > bo["avgR"] and b["maxDD_R"] >= bo["maxDD_R"]
        add(f"Skip longs with {th:g}%+ unlocking in the next 14 days", a, b, "yes" if ok else "")
    keep = [r["test"] for r in table if r["keep"] == "yes"]
    md = ["# Token unlocks vs the live 1D rule (top 30)", "",
          f"Source: DefiLlama's public emissions dataset. Coins with a schedule: {', '.join(covered) or 'none'}.",
          f"Held out: signals since {cut:%Y-%m-%d}.", "", pd.DataFrame(table).to_markdown(index=False), "", f"Kept: {', '.join(keep) or 'none'}"]
    (OUT / "unlocks.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "unlock_test.json").write_text(json.dumps({"rows": table, "keep": keep, "covered": covered, "cut": f"{cut:%Y-%m-%d}"},
                                                     default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print("\n".join(md))


if __name__ == "__main__":
    main()
