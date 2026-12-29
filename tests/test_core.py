import numpy as np
import pandas as pd

from scanner import config as C
from scanner.signals import compute, leverage_for, trade_plan
import backtest


def walk(n=600, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.02, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.02, n))
    vol = rng.uniform(1e6, 3e6, n)
    t = np.arange(n) * 86400 + 1_600_000_000
    return pd.DataFrame({"time": t, "open": open_, "high": high, "low": low, "close": close, "volume": vol})


def test_counts_and_fresh():
    df = compute(walk())
    assert df["n_long"].between(0, 5).all() and df["n_short"].between(0, 5).all()
    assert df["fresh_long"].sum() > 0 and df["fresh_short"].sum() > 0
    # fresh means the count just reached 3
    fl = df[df["fresh_long"]]
    assert (fl["n_long"] >= 3).all()
    assert not (df["fresh_long"] & df["fresh_short"]).any()
    assert not df["fresh_long"].iloc[:60].any()


def test_leverage_cap_and_liq_past_stop():
    assert leverage_for(0.001) == C.MAX_LEVERAGE == 20
    assert leverage_for(0.04) == 15
    assert leverage_for(0.10) == 6
    assert leverage_for(0.5) == 1
    assert leverage_for(0.01, exch_max=10) == 10
    df = compute(walk())
    row = df[df["fresh_long"]].iloc[0]
    p = trade_plan(row, "LONG", mmr=0.005)
    assert p["liq"] < p["stop"] < p["entry"] < p["tp1"] < p["tp2"]
    assert (p["entry"] - p["liq"]) >= 1.4 * (p["entry"] - p["stop"])
    row = df[df["fresh_short"]].iloc[0]
    p = trade_plan(row, "SHORT", mmr=0.005)
    assert p["liq"] > p["stop"] > p["entry"] > p["tp1"] > p["tp2"]


def _flat(n, px=100.0):
    return pd.DataFrame({"time": np.arange(n) * 86400, "open": px, "high": px + 1, "low": px - 1,
                         "close": px, "volume": 1.0, "atr": 2.0})


def test_simulate_win_and_loss():
    # long signal at bar 0, close 100, stop dist 3 -> stop 97, 2R 106, 3R 109
    df = _flat(40)
    df.loc[2, "high"] = 110  # hits both targets on bar 2
    r = backtest.simulate(df, 0, "LONG")
    cost = C.FEE_ROUND_TRIP * 100 / 3
    assert abs(r["2R"] - (2 - cost)) < 1e-9
    assert abs(r["3R"] - (3 - cost)) < 1e-9
    assert abs(r["split"] - (2.5 - cost)) < 1e-9
    df = _flat(40)
    df.loc[2, "low"] = 90
    r = backtest.simulate(df, 0, "LONG")
    assert abs(r["2R"] - (-1 - cost)) < 1e-9
    # split: half at 2R then back to entry = +1R
    df = _flat(40)
    df.loc[2, "high"] = 107
    df.loc[3, "low"] = 95
    r = backtest.simulate(df, 0, "LONG")
    assert abs(r["split"] - (1 - cost)) < 1e-9
    assert abs(r["3R"] - (-1 - cost)) < 1e-9
    # short mirror
    df = _flat(40)
    df.loc[2, "low"] = 90
    r = backtest.simulate(df, 0, "SHORT")
    assert abs(r["3R"] - (3 - cost)) < 1e-9


def test_alert_text_reads_ok():
    import scan
    df = compute(walk())
    row = df[df["fresh_long"]].iloc[0]
    txt = scan.alert_text("SOL", "4H", trade_plan(row, "LONG"), ["1D"], "BTC 4H is above its 50 EMA")
    assert "LONG SOL · 4H" in txt and "Also lined up on 1D" in txt and "x (liq" in txt
    print(txt)


def test_score_orders_sensibly():
    import scan
    base = {"count": 3, "side": "LONG", "above_200": True}
    s3, _ = scan.score(base, "1D", [], True, {})
    s4, _ = scan.score({**base, "count": 4}, "1D", [], True, {})
    s3a, _ = scan.score(base, "1D", ["4H"], True, {})
    s3bad, _ = scan.score({**base, "above_200": False}, "1D", [], False, {})
    assert s4 > s3 and s3a > s3 > s3bad
    st = {"1D|LONG|3": {"n": 50, "avgR": 0.25}}
    s3bt, bt = scan.score(base, "1D", [], True, st)
    assert bt == 0.25 and s3bt == s3 + 5


def test_filter_check_and_line(monkeypatch):
    import pandas as pd
    import scan
    from scanner import extras
    monkeypatch.setattr(extras, "open_interest_history", lambda s, max_pages=1: pd.Series([100, 101, 102, 110.0]))
    monkeypatch.setattr(extras, "funding_now", lambda c: 0.00005)
    f = extras.filter_check("SOL", "SOL_USDT", "LONG", 40, {})
    assert f["pass"] and f["oi_chg"] == 10.0 and not f["unknown"]
    f2 = extras.filter_check("SOL", "SOL_USDT", "LONG", 80, {})
    assert not f2["pass"] and f2["fails"] == ["F&G"]
    assert "Fear & Greed 80 ✗" in scan.filter_line(f2)


def test_export_handles_numpy(tmp_path):
    import numpy as np
    from datetime import datetime, timezone
    import scanner.export as X
    X.DATA = tmp_path
    p = {"side": "LONG", "count": 3, "fired": ["RSI"], "entry": 1.0, "stop": 0.9, "stop_pct": 0.1, "tp1": 1.2, "tp2": 1.3,
         "leverage": 6, "liq": 0.85, "notional": 100.0, "margin": 16.0, "above_200": True, "rsi": 50.0,
         "filters": {"oi_chg": np.float64(2.0), "checks": {"OI": np.bool_(True)}, "pass": np.bool_(True)}}
    X.write_setups([{"score": 40, "sym": "X", "tf": "1D", "agree": [], "bt": None, "p": p}],
                   datetime.now(timezone.utc), ["1D"], tmp_path / "none.csv", {})
    assert (tmp_path / "setups.json").exists()


def test_paper_resolve():
    import pandas as pd
    from scanner.paper import resolve
    step = 3600
    base = dict(open=100.0, high=101.0, low=99.0, close=100.0)
    df = pd.DataFrame([{**base, "time": i * step} for i in range(40)])
    # long, stop 97, tp1 106, tp2 109; bar 2 hits tp1, bar 3 back to entry -> +1R
    df.loc[2, "high"] = 107
    df.loc[3, "low"] = 95
    r = resolve(df, 0, step, "LONG", 97, 106, 109)
    assert r["status"] == "win" and abs(r["R"] - (1 - C.FEE_ROUND_TRIP * 100 / 3)) < 0.01 and r["exit"] == "TP1 then breakeven"
    df2 = pd.DataFrame([{**base, "time": i * step} for i in range(5)])
    r2 = resolve(df2, 0, step, "LONG", 97, 106, 109)
    assert r2["status"] == "open" and r2["bars"] == 4
    df3 = df2.copy(); df3.loc[1, "low"] = 96
    assert resolve(df3, 0, step, "LONG", 97, 106, 109)["status"] == "loss"


def test_paper_limits():
    from scanner import paper
    trades = {f"k{i}": {"tf": "1H", "status": "open"} for i in range(5)}
    assert "already open" in paper._limit_hit(trades, "1H", "2026-12-26")
    assert paper._limit_hit(trades, "1D", "2026-12-26") == ""
    lost = {f"k{i}": {"tf": "1D", "status": "loss", "R": -1.05, "closed": "2026-12-26T03:00"} for i in range(3)}
    assert "daily loss" in paper._limit_hit(lost, "1D", "2026-12-26")
    assert paper._limit_hit(lost, "1D", "2026-12-27") == ""


def test_depth_walls(monkeypatch):
    from scanner import data
    book = {"data": {"bids": [[99.9, 100, 1], [99.0, 5000, 1], [90.0, 9999, 1]], "asks": [[100.1, 100, 1], [101.0, 3000, 1]]}}
    monkeypatch.setattr(data, "_get", lambda url, params=None, tries=4: book)
    w = data.depth_walls("X_USDT", 0.01)
    assert w["bids"][0]["px"] == 99.0 and w["asks"][0]["px"] == 101.0
    assert all(b["pct"] > -5 for b in w["bids"])  # the 90.0 bid is outside the 5% band


def test_paper_supertrend_exit():
    import pandas as pd
    from scanner.paper import resolve_st
    step = 86400
    base = dict(open=100.0, high=101.0, low=99.0, close=100.0)
    df = pd.DataFrame([{**base, "time": i * step} for i in range(20)])
    df.loc[3, "close"] = 104.0
    st = pd.Series([1] * 20)
    st[3] = -1  # flips against a long on bar 3
    r = resolve_st(df, st, 0, step, "LONG", 97)
    assert r["exit"] == "Supertrend flip" and r["R"] > 1.2
    st2 = pd.Series([1] * 5)
    r2 = resolve_st(df.iloc[:5], st2, 0, step, "LONG", 97)
    assert r2["status"] == "open"
    df3 = df.copy(); df3.loc[2, "low"] = 96
    assert resolve_st(df3, st, 0, step, "LONG", 97)["exit"] == "stop"


def test_enforce_max_open():
    from scanner import paper
    tr = {str(i): {"tf": "1H", "status": "open", "time_utc": f"2026-12-26T0{i}:00"} for i in range(8)}
    tr["d"] = {"tf": "1D", "status": "open", "time_utc": "2026-12-20T00:00"}
    paper._enforce_max_open(tr)
    assert sum(t["status"] == "open" for t in tr.values() if t["tf"] == "1H") == 5
    assert tr["7"]["status"] == "skipped" and tr["0"]["status"] == "open" and tr["d"]["status"] == "open"


def test_resolve_safer_half_then_flip():
    import pandas as pd
    from scanner import paper
    step = 86400
    # entry 100, stop 90 (risk 10), TP1 120. Bar 2 hits 112 (stop to entry), bar 3 hits 121 (half off at 120), bar 4 flips at 115.
    df = pd.DataFrame({"time": [0, step, 2 * step, 3 * step, 4 * step],
                       "open": [100, 100, 105, 115, 118], "high": [101, 104, 112, 121, 119],
                       "low": [99, 99, 104, 114, 114], "close": [100, 103, 110, 118, 115]})
    st = pd.Series([1, 1, 1, 1, -1])
    r = paper.resolve_safer(df, st, 0, step, "LONG", 90.0, 120.0)
    assert r["status"] == "win" and r["exit"] == "Supertrend flip" and r["half_off"] and r["be"]
    assert abs(r["R"] - (0.5 * 2.0 + 0.5 * 1.5 - 0.001 * 100 / 10)) < 0.02


def test_sim_live_matches_lab_sim():
    import numpy as np, pandas as pd
    from lab_data import sim
    from scanner.bots import sim_live
    rng = np.random.default_rng(3)
    n = 300
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    df = pd.DataFrame({"time": np.arange(n) * 86400, "open": np.r_[c[0], c[:-1]], "close": c,
                       "high": c * 1.02, "low": c * 0.98, "atr": c * 0.03})
    st = np.where(np.r_[0, np.diff(c)] >= 0, 1, -1)
    checked = 0
    for i in range(10, 200, 7):
        for side in ("LONG", "SHORT"):
            for ex in ("st", "safer", "targets", "trail"):
                a = sim(df, st, i, side, ex)
                b = sim_live(df, st, i, side, ex)
                if a is None:
                    continue
                assert b[0] == "done" and abs(a[0] - b[1]) < 1e-9 and int(df.time.iloc[a[1]]) == b[2]
                checked += 1
    assert checked > 50
    state, R, _, _i = sim_live(df.iloc[:12], st, 10, "LONG", "st")
    assert state in ("open", "done")
    assert sim_live(df.iloc[:11], st, 10, "LONG", "st")[0] == "wait"


def test_styles_live_matches_backtest():
    import numpy as np
    import pandas as pd
    from breakout_test import breakout_trades
    from scanner import styles_live as L
    from scanner.signals import compute
    n = 300; rng = np.random.default_rng(1); p = 100 * np.exp(np.cumsum(rng.normal(0.002, 0.03, n)))
    t = (1700000000 // 86400 * 86400) + np.arange(n) * 86400
    df = pd.DataFrame({"time": t, "open": p * (1 + rng.normal(0, 0.005, n)), "high": p * 1.02, "low": p * 0.98, "close": p,
                       "volume": rng.uniform(1e6, 2e6, n)})
    df["dt"] = pd.to_datetime(df.time, unit="s", utc=True)
    c = compute(df)
    for key, (a, b, m, f) in L.STYLES.items():
        live = [r for r in L.style_trades(c, a, b, m, f) if not r["open"]]
        bt = breakout_trades(c, "X", a, b, m, f)
        assert [round(r["R"], 3) for r in live[:len(bt)]] == [round(r["R"], 3) for r in bt][:len(live)], key


def test_bot_fills_from_forming_candle(monkeypatch):
    import numpy as np
    import pandas as pd
    from scanner import bots
    from scanner.signals import compute
    n = 120; rng = np.random.default_rng(3); p = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n + 1)))
    import time as _tm
    t = int(_tm.time()) // 14400 * 14400 - (n - 1) * 14400 + np.arange(n + 1) * 14400
    full = pd.DataFrame({"time": t, "open": p, "high": p * 1.01, "low": p * 0.99, "close": p * 1.002, "volume": 1e6})
    full["dt"] = pd.to_datetime(full.time, unit="s", utc=True)
    df = compute(full.iloc[:n].copy())
    bots._LIVE.clear()
    monkeypatch.setattr(bots, "_forming", lambda c, tf: full.iloc[n - 1:])
    r = {"contract": "X_USDT", "tf": "4H", "t": int(t[n]), "side": 1, "done": {}, "out": {}}
    up = pd.Series([True] * n); dn = pd.Series([False] * n)
    bots.update({"k": r}, lambda c, tf: df, lambda d: (up.reindex(range(len(d)), fill_value=True), dn.reindex(range(len(d)), fill_value=False)))
    assert r["entry"] == float(full.open.iloc[n]) and r["wait"] is False and r["out"]


def test_premium_and_weekend_match():
    from scanner import bots
    base = {"tf": "1D", "need": 3, "coins": 100, "dir": "both", "tech": 0, "oi": 0, "fu": 0, "fg": 0, "A": 0}
    r = {"tf": "1D", "cnt": 3, "rank": 5, "side": 1, "tv": 0, "oi": 1, "fu": 1, "fg": 1, "A": 0, "btc": None, "t": 1798502400, "pr": 0.3}
    assert bots.matches(base, r)
    assert not bots.matches(dict(base, prem=0.1), r)
    assert bots.matches(dict(base, prem=0.1), dict(r, pr=None))
    assert bots.matches(dict(base, prem=0.1), dict(r, side=-1, pr=0.3))
    sat = 1798934400  # a Sunday, UTC
    assert not bots.matches(dict(base, wkd=1), dict(r, t=sat, pr=None))
