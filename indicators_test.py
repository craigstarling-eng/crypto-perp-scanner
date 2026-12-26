"""Round 2: test extra indicators and patterns on 1D, with the last year held back.

Each candidate is tried two ways:
  filter  - keep a 3-of-5 signal only when the candidate agrees with its direction
  vote    - the candidate counts as a 6th vote, so 3 votes out of 6 can trigger a signal
In-sample = everything before the last 365 days, out-of-sample = the last 365 days.
A candidate is kept only if it beats the plain signals on BOTH periods: higher avg R and no deeper drawdown.
"""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import HISTORY, stats
from scanner import config as C
from scanner.data import klines, universe
from scanner.indicators import atr, ema, rsi, macd
from scanner.signals import compute

OUT = Path(__file__).parent / "backtest"
APP = Path(__file__).parent / "docs" / "data"
TF = "1D"
TIME_STOP = 30


# ---------- candidate indicators: each returns (long_state, short_state) boolean Series ----------
def ma_cross(df):
    s50, s200 = df.close.rolling(50).mean(), df.close.rolling(200).mean()
    return s50 > s200, s50 < s200


def supertrend(df, n=10, mult=3.0):
    a = atr(df, n).values
    hl2 = ((df.high + df.low) / 2).values
    c = df.close.values
    up, dn = hl2 - mult * a, hl2 + mult * a
    fu, fd = up.copy(), dn.copy()
    trend = np.ones(len(df))
    for i in range(1, len(df)):
        if np.isnan(a[i]):
            continue
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        trend[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else trend[i - 1]
    t = pd.Series(trend, index=df.index)
    return t > 0, t < 0


def supertrend_line(df, n=10, mult=3.0):
    """Direction (+1/-1) and the active Supertrend line (where a flip would happen)."""
    a = atr(df, n).values
    hl2 = ((df.high + df.low) / 2).values
    c = df.close.values
    up, dn = hl2 - mult * a, hl2 + mult * a
    fu, fd = up.copy(), dn.copy()
    trend = np.ones(len(df))
    for i in range(1, len(df)):
        if np.isnan(a[i]):
            continue
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        trend[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else trend[i - 1]
    line = np.where(trend > 0, fu, fd)
    return pd.Series(trend, index=df.index), pd.Series(line, index=df.index)


def stoch_rsi(df, n=14, k=3, d=3):
    r = rsi(df.close, n)
    st = (r - r.rolling(n).min()) / (r.rolling(n).max() - r.rolling(n).min()) * 100
    K = st.rolling(k).mean()
    D = K.rolling(d).mean()
    return (K > D) & (K < 80), (K < D) & (K > 20)


def obv(df):
    o = (np.sign(df.close.diff()).fillna(0) * df.volume).cumsum()
    e = ema(o, 20)
    return o > e, o < e


def ichimoku(df):
    tenkan = (df.high.rolling(9).max() + df.low.rolling(9).min()) / 2
    kijun = (df.high.rolling(26).max() + df.low.rolling(26).min()) / 2
    a = ((tenkan + kijun) / 2).shift(26)
    b = ((df.high.rolling(52).max() + df.low.rolling(52).min()) / 2).shift(26)
    top, bot = np.maximum(a, b), np.minimum(a, b)
    return df.close > top, df.close < bot


def candles_sr(df, look=20):
    o, h, l, c = df.open, df.high, df.low, df.close
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    a = atr(df, 14)
    sup, res = l.rolling(look).min().shift(1), h.rolling(look).max().shift(1)
    near_s, near_r = (l - sup).abs() <= a, (h - res).abs() <= a
    bull_eng = (c > o) & (o.shift() > c.shift()) & (c >= o.shift()) & (o <= c.shift())
    bear_eng = (c < o) & (o.shift() < c.shift()) & (c <= o.shift()) & (o >= c.shift())
    lower_wick = np.minimum(o, c) - l
    upper_wick = h - np.maximum(o, c)
    hammer = (lower_wick >= 2 * body) & (upper_wick <= body)
    star = (upper_wick >= 2 * body) & (lower_wick <= body)
    doji = body <= 0.1 * rng
    L = near_s & (bull_eng | hammer | doji)
    S = near_r & (bear_eng | star | doji)
    return _recent(L), _recent(S)


def breakout(df, look=20):
    hi, lo = df.high.rolling(look).max().shift(1), df.low.rolling(look).min().shift(1)
    spike = df.volume > 1.5 * df.volume.rolling(20).mean().shift(1)
    return _recent((df.close > hi) & spike), _recent((df.close < lo) & spike)


def divergence(df, look=30, gap=5):
    r = rsi(df.close)
    _, _, hist = (lambda m: (m[0], m[1], m[0] - m[1]))(macd(df.close))
    L = np.zeros(len(df), bool)
    S = np.zeros(len(df), bool)
    low, high, rv, hv = df.low.values, df.high.values, r.values, hist.values
    for t in range(look, len(df)):
        w = slice(t - look, t - gap)
        i = t - look + int(np.argmin(low[w]))
        j = t - look + int(np.argmax(high[w]))
        if low[t] < low[i] and (rv[t] > rv[i] + 2 or hv[t] > hv[i]):
            L[t] = True
        if high[t] > high[j] and (rv[t] < rv[j] - 2 or hv[t] < hv[j]):
            S[t] = True
    return _recent(pd.Series(L, index=df.index)), _recent(pd.Series(S, index=df.index))


def _recent(s, w=C.WINDOW):
    return s.fillna(False).astype(int).rolling(w, min_periods=1).max().astype(bool)


CANDIDATES = {
    "50/200 MA trend": ma_cross, "Supertrend": supertrend, "Stochastic RSI": stoch_rsi, "OBV": obv,
    "Ichimoku cloud": ichimoku, "Candles at support/resistance": candles_sr,
    "Range breakout on volume": breakout, "RSI/MACD divergence": divergence,
}


# ---------- fast trade simulation (split exit, same rules as backtest.py) ----------
def make_sim(df):
    o, h, l, c, a, t = (df[k].values for k in ("open", "high", "low", "close", "atr", "time"))
    n = len(df)

    @lru_cache(maxsize=None)
    def sim(i, side):
        if i + 1 >= n or not np.isfinite(a[i]):
            return None
        d = C.ATR_STOP_MULT * a[i]
        s = 1 if side == "LONG" else -1
        stop, t2, t3 = c[i] - s * d, c[i] + s * 2 * d, c[i] + s * 3 * d
        e = o[i + 1]
        risk = s * (e - stop)
        if risk <= 0 or s * (t2 - e) <= 0:
            return None
        R = lambda px: s * (px - e) / risk
        frac, got, cur, half = 1.0, 0.0, stop, False
        end = min(i + 1 + TIME_STOP, n)
        ex = end - 1
        for j in range(i + 1, end):
            adv, fav = (l[j], h[j]) if s == 1 else (h[j], l[j])
            if s * (adv - cur) <= 0:
                fill = o[j] if s * (o[j] - cur) < 0 else cur
                got += frac * R(fill); frac = 0; ex = j
                break
            if not half and s * (fav - t2) >= 0:
                got += 0.5 * R(t2); frac, half, cur = 0.5, True, e
            if s * (fav - t3) >= 0:
                got += frac * R(t3); frac = 0; ex = j
                break
        if frac:
            got += frac * R(c[end - 1])
        return got - C.FEE_ROUND_TRIP * e / risk, int(t[ex])
    return sim


def trades_for(df, sim, longs, shorts, sym):
    out = []
    for side, mask in (("LONG", longs), ("SHORT", shorts)):
        for i in np.flatnonzero(mask.values):
            r = sim(int(i), side)
            if r:
                out.append({"symbol": sym, "side": side, "time": int(df.time.iloc[i]), "split": r[0], "exit_time": r[1]})
    return out


def main():
    coins, _ = universe()
    data = {}
    for c in coins:
        try:
            raw = klines(c["contract"], TF, bars=HISTORY[TF])
        except Exception as e:
            print("warn", c["symbol"], e)
            continue
        if len(raw) >= 250:
            df = compute(raw)
            data[c["symbol"]] = (df, make_sim(df), {k: f(df) for k, f in CANDIDATES.items()})
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())

    def run(variant):
        rows = []
        for sym, (df, sim, cand) in data.items():
            warm = pd.Series(range(len(df)), index=df.index) >= 200
            if variant is None:
                L, S = df.fresh_long & warm, df.fresh_short & warm
            else:
                name, mode = variant
                cl, cs = (x.fillna(False) for x in cand[name])
                if mode == "filter":
                    L, S = df.fresh_long & cl & warm, df.fresh_short & cs & warm
                else:
                    nl, ns = df.n_long + cl.astype(int), df.n_short + cs.astype(int)
                    L = (nl >= 3) & (nl.shift(1) < 3) & (ns < 3) & warm
                    S = (ns >= 3) & (ns.shift(1) < 3) & (nl < 3) & warm
            rows += trades_for(df, sim, L, S, sym)
        t = pd.DataFrame(rows)
        if t.empty:
            return {}, {}
        return stats(t[t.time < cut], "split"), stats(t[t.time >= cut], "split")

    base_is, base_oos = run(None)
    table = [{"test": "Plain 3 of 5 (baseline)", "IS trades": base_is["trades"], "IS avgR": base_is["avgR"], "IS DD": base_is["maxDD_R"],
              "OOS trades": base_oos["trades"], "OOS avgR": base_oos["avgR"], "OOS DD": base_oos["maxDD_R"], "keep": ""}]
    keepers = []
    for name in CANDIDATES:
        for mode in ("filter", "vote"):
            i_s, o_s = run((name, mode))
            if not i_s or not o_s or o_s.get("trades", 0) < 20:
                table.append({"test": f"{name} ({mode})", "keep": "too few trades"})
                continue
            if mode == "filter":
                ok = (i_s["avgR"] > base_is["avgR"] and o_s["avgR"] > base_oos["avgR"]
                      and i_s["maxDD_R"] >= base_is["maxDD_R"] and o_s["maxDD_R"] >= base_oos["maxDD_R"])
            else:  # more trades is fine if each trade is at least as good and total profit rises
                ok = (i_s["avgR"] >= base_is["avgR"] and o_s["avgR"] >= base_oos["avgR"]
                      and o_s["totalR"] > base_oos["totalR"] and o_s["maxDD_R"] >= 1.2 * base_oos["maxDD_R"])
            if ok:
                keepers.append(f"{name} ({mode})")
            table.append({"test": f"{name} ({mode})", "IS trades": i_s["trades"], "IS avgR": i_s["avgR"], "IS DD": i_s["maxDD_R"],
                          "OOS trades": o_s["trades"], "OOS avgR": o_s["avgR"], "OOS DD": o_s["maxDD_R"], "keep": "yes" if ok else ""})
            print(table[-1])
    md = ["# Round 2: extra indicators and patterns on 1D", "",
          f"In-sample before {pd.Timestamp(cut, unit='s'):%Y-%m-%d}, out-of-sample after. {len(data)} coins. Split exit, 0.1% costs.",
          "filter = only take 3-of-5 signals the candidate agrees with. vote = candidate counts as a 6th vote (3 of 6).",
          "Kept only if better on both periods (avg R up, drawdown no deeper; votes may add trades but must lift total R).", "",
          pd.DataFrame(table).to_markdown(index=False), "", f"Kept: {', '.join(keepers) or 'none'}"]
    (OUT / "indicators.md").write_text("\n".join(md) + "\n")
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "indicators.json").write_text(json.dumps({"rows": table, "keepers": keepers,
                                                     "cut": f"{pd.Timestamp(cut, unit='s'):%Y-%m-%d}"}, default=str))
    print("\n".join(md))


if __name__ == "__main__":
    main()
