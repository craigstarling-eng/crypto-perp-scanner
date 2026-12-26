"""Round 4: exits and risk, on the live 1D rule (3 of 5 + any 2 of the 4 trend filters), top 30, last year held back.
1. Exit styles  2. Cap on same-direction open trades  3. Skipping US CPI / Fed decision days
4. Token unlock data (free source check)  5. Long/short ratio as a crowding filter (free source check)"""
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from indicators_test import CANDIDATES, supertrend
from scanner import config as C
from scanner.data import _get, klines, universe
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"

# FOMC decision days (second day of each meeting), from the Fed's published calendars.
FOMC = """2023-02-01 2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13
2024-01-31 2024-03-20 2024-05-01 2024-06-12 2024-07-31 2024-09-18 2024-11-07 2024-12-18
2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10
2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09""".split()


def cpi_dates():
    """US CPI release dates from the BLS archive page. Empty list if it can't be read."""
    try:
        import requests
        html = requests.get("https://www.bls.gov/bls/news-release/cpi.htm", timeout=30,
                            headers={"User-Agent": "Mozilla/5.0 (research script)"}).text
        found = re.findall(r"(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (20\d\d)", html)
        ds = sorted({pd.Timestamp(f"{m} {d} {y}").strftime("%Y-%m-%d") for m, d, y in found})
        return [d for d in ds if d >= "2022-06-01"]
    except Exception as e:
        print("cpi fetch failed", e)
        return []


def sim(df, st_dir, i, side, style):
    """Exit styles, all with the same entry (next open) and initial stop (1.5 ATR)."""
    o, h, l, c, a = (df[k].values for k in ("open", "high", "low", "close", "atr"))
    n = len(df)
    if i + 1 >= n or not np.isfinite(a[i]):
        return None
    d = C.ATR_STOP_MULT * a[i]
    s = 1 if side == "LONG" else -1
    stop0 = c[i] - s * d
    e = o[i + 1]
    risk = s * (e - stop0)
    if risk <= 0:
        return None
    R = lambda px: s * (px - e) / risk
    tgt = lambda r: e + s * r * risk
    frac, got, cur, half, peak = 1.0, 0.0, stop0, False, e
    limit = 30 if style in ("split", "full2", "be1_split") else 60
    end = min(i + 1 + limit, n)
    for j in range(i + 1, end):
        adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
        if s * (adv - cur) <= 0:
            fill = o[j] if s * (o[j] - cur) < 0 else cur
            got += frac * R(fill)
            frac = 0
            break
        if style == "full2" and s * (fav - tgt(2)) >= 0:
            got += R(tgt(2)); frac = 0; break
        if style in ("split", "be1_split", "half2_trail") and not half and s * (fav - tgt(2)) >= 0:
            got += 0.5 * R(tgt(2)); frac, half = 0.5, True
            cur = e if s * (e - cur) > 0 else cur
        if style == "be1_split" and s * (fav - tgt(1)) >= 0 and s * (e - cur) > 0:
            cur = e
        if style in ("split", "be1_split") and s * (fav - tgt(3)) >= 0:
            got += frac * R(tgt(3)); frac = 0; break
        # trailing styles update the stop at the close of each bar
        peak = max(peak, c[j]) if s == 1 else min(peak, c[j])
        if style in ("trail_atr", "half2_trail") and np.isfinite(a[j]) and s * (fav - tgt(1)) >= 0:
            cand = peak - s * 2 * a[j]
            if s * (cand - cur) > 0:
                cur = cand
        if style == "trail_st" and st_dir[j] != s:
            got += frac * R(c[j]); frac = 0; break
    if frac:
        got += frac * R(c[end - 1])
    return got - C.FEE_ROUND_TRIP * e / risk


def main():
    coins, _ = universe(top_n=30)
    cut = pd.Timestamp.utcnow() - pd.Timedelta(days=365)
    cpis = cpi_dates()
    events = set(FOMC) | set(cpis)
    print("CPI dates found:", len(cpis), "| FOMC:", len(FOMC))
    ev_ts = pd.DatetimeIndex(sorted(pd.Timestamp(e, tz="UTC") for e in events))
    rows = []
    for c in coins[:30]:
        try:
            raw = klines(c["contract"], "1D", bars=HISTORY["1D"])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) < 250:
            continue
        df = compute(raw)
        stl, sts = supertrend(df)
        st_dir = np.where(stl.values, 1, np.where(sts.values, -1, 0))
        cand = {n: tuple(x.fillna(False) for x in CANDIDATES[n](df)) for n in C.TECH_FILTERS}
        warm = pd.Series(range(len(df)), index=df.index) >= 200
        cl = sum(cand[n][0].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        cs = sum(cand[n][1].astype(int) for n in C.TECH_FILTERS) >= C.TECH_MIN_AGREE
        for side, mask in (("LONG", df.fresh_long & warm & cl), ("SHORT", df.fresh_short & warm & cs)):
            for i in np.flatnonzero(mask.values):
                i = int(i)
                day = df.dt.iloc[i]
                entry = (day + pd.Timedelta(days=1)).normalize()
                near = bool(len(ev_ts)) and bool((np.abs((ev_ts - entry).days) <= 1).any())
                r = {"symbol": c["symbol"], "side": side, "dt": day, "time": int(df.time.iloc[i]), "near_event": near}
                for style in ("split", "full2", "be1_split", "trail_atr", "half2_trail", "trail_st"):
                    r[style] = sim(df, st_dir, i, side, style)
                rows.append(r)
        time.sleep(0.1)
    t = pd.DataFrame(rows).dropna(subset=["split"])
    t["exit_time"] = t["time"]  # order by signal time for drawdown
    IS, OOS = t[t.dt < cut], t[t.dt >= cut]

    def st(x, col="split"):
        return stats(x, col) if len(x) else {"trades": 0}

    table = []
    base_i, base_o = st(IS), st(OOS)

    def add(name, i_s, o_s, keep):
        table.append({"test": name, "IS trades": i_s.get("trades"), "IS avgR": i_s.get("avgR"), "IS totalR": i_s.get("totalR"),
                      "IS DD": i_s.get("maxDD_R"), "OOS trades": o_s.get("trades"), "OOS avgR": o_s.get("avgR"),
                      "OOS totalR": o_s.get("totalR"), "OOS DD": o_s.get("maxDD_R"), "keep": keep})

    add("Current exit: half at 2R, stop to entry, rest at 3R", base_i, base_o, "baseline")
    names = {"full2": "All out at 2R", "be1_split": "Stop to entry at 1R, then half 2R / rest 3R",
             "trail_atr": "Trail 2 ATR behind the best close after 1R", "half2_trail": "Half at 2R, trail the rest 2 ATR",
             "trail_st": "Exit when Supertrend flips"}
    exit_keep = []
    for col, nm in names.items():
        a, b = st(IS, col), st(OOS, col)
        ok = a["avgR"] > base_i["avgR"] and b["avgR"] > base_o["avgR"] and b["maxDD_R"] >= base_o["maxDD_R"] * 1.1
        add(nm, a, b, "yes" if ok else "")
        if ok:
            exit_keep.append(nm)

    # correlation cap: walk signals in time order, skip if N same-direction trades already open (approx 10-day hold)
    def capped(x, cap, hold_days=10):
        x = x.sort_values("dt")
        open_ = []
        keep = []
        for _, r in x.iterrows():
            open_ = [(d, sd) for d, sd in open_ if (r["dt"] - d).days < hold_days]
            if sum(sd == r["side"] for _, sd in open_) >= cap:
                keep.append(False)
                continue
            open_.append((r["dt"], r["side"]))
            keep.append(True)
        return x[keep]
    cap_keep = []
    for cap in (3, 5):
        a, b = st(capped(IS, cap)), st(capped(OOS, cap))
        ok = b.get("maxDD_R", -999) > base_o["maxDD_R"] and b.get("avgR", -9) >= base_o["avgR"] - 0.03
        add(f"Max {cap} same-direction trades open", a, b, "yes" if ok else "")
        if ok:
            cap_keep.append(cap)
    # event days
    ev_keep = False
    if cpis:
        a, b = st(IS[~IS.near_event]), st(OOS[~OOS.near_event])
        ev_keep = a["avgR"] > base_i["avgR"] and b["avgR"] > base_o["avgR"]
        add("Skip entries within a day of CPI or Fed days", a, b, "yes" if ev_keep else "")
        a2, b2 = st(IS[IS.near_event]), st(OOS[OOS.near_event])
        add("  (only the trades near CPI/Fed days)", a2, b2, "")
    else:
        a, b = st(IS[~IS.near_event]), st(OOS[~OOS.near_event])
        add("Skip entries within a day of Fed days (CPI dates not readable)", a, b, "")

    # free source checks
    unlock_note = "no free source"
    try:
        d = _get("https://api.llama.fi/emissions", tries=2)
        unlock_note = f"DefiLlama emissions answered with {len(d) if isinstance(d, list) else 'data'} entries"
    except Exception as e:
        unlock_note = f"DefiLlama emissions not reachable ({type(e).__name__})"
    ls_note = "not tested"
    try:
        d = _get("https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio-contract",
                 {"instId": "BTC-USDT-SWAP", "period": "1D", "limit": 100}, tries=2)
        rows_ls = d.get("data") or []
        if rows_ls:
            first = pd.Timestamp(int(rows_ls[-1][0]), unit="ms").strftime("%Y-%m-%d")
            ls_note = f"OKX long/short history: {len(rows_ls)} days back to {first} per request"
        else:
            ls_note = "OKX long/short: empty"
    except Exception as e:
        ls_note = f"OKX long/short not reachable ({type(e).__name__})"

    md = ["# Round 4: exits and risk (live 1D rule, top 30)", "",
          f"Out-of-sample = signals since {cut:%Y-%m-%d}. CPI dates read: {len(cpis)}. FOMC dates: {len(FOMC)}.",
          "Drawdown ordered by signal date.", "", pd.DataFrame(table).to_markdown(index=False), "",
          f"Token unlocks: {unlock_note}", f"Long/short ratio: {ls_note}",
          f"Kept exits: {', '.join(exit_keep) or 'none'}. Kept caps: {cap_keep or 'none'}. Skip CPI/Fed days: {ev_keep}"]
    (OUT / "risk.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "risk.json").write_text(json.dumps({"rows": table, "unlocks": unlock_note, "long_short": ls_note,
                                               "exit_keep": exit_keep, "cap_keep": cap_keep, "event_keep": ev_keep,
                                               "cut": f"{cut:%Y-%m-%d}"}, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print("\n".join(md))


if __name__ == "__main__":
    main()
