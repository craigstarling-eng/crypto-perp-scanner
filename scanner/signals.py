"""The 3-of-5 rule.

Each indicator gives a long and a short trigger. An indicator counts towards a setup
if it fired within the last WINDOW candles and still holds on the latest candle.
A setup is "fresh" on the candle where the count first reaches MIN_SIGNALS.

  RSI  long: RSI(14) crosses up through 30 or 50, and is still between 30 and 70
  MACD long: MACD line crosses above its signal line, and is still above it
  EMA  long: EMA20 crosses above EMA50, or price reclaims EMA20 while EMA20 > EMA50;
             still needs EMA20 > EMA50 and close > EMA20
  BB   long: close back above the lower band after closing below it, or a squeeze
             breakout (close above the upper band after tight bands); still needs close > lower band
  VOL  long: a green candle on volume 1.5x the 20-candle average
Shorts are the mirror image.
"""
import math
import pandas as pd

from . import config as C
from .indicators import atr, bollinger, ema, macd, rsi

NAMES = ["RSI", "MACD", "EMA", "BB", "VOL"]


def _prev(x):
    return x.shift(1) if isinstance(x, pd.Series) else x


def _cross_up(a, b):
    return (a > b) & (_prev(a) <= _prev(b))


def _cross_down(a, b):
    return (a < b) & (_prev(a) >= _prev(b))


PROFILES = {
    # matched sets: every indicator uses a similar lookback within a profile
    "fast": {"ema": (9, 21), "rsi": 9, "macd": (8, 17, 9), "bb": 14, "vol": 14},
    "standard": {"ema": (20, 50), "rsi": 14, "macd": (12, 26, 9), "bb": 20, "vol": 20},
    "slow": {"ema": (50, 200), "rsi": 21, "macd": (19, 39, 9), "bb": 30, "vol": 30},
}


def compute(df: pd.DataFrame, window: int = C.WINDOW, min_signals: int = C.MIN_SIGNALS, profile: str = "standard") -> pd.DataFrame:
    """Adds indicator columns, per-indicator active flags, counts and fresh-signal flags."""
    P = PROFILES[profile]
    df = df.copy()
    c, o, v = df["close"], df["open"], df["volume"]

    r = rsi(c, P["rsi"])
    m, ms = macd(c, *P["macd"])
    e20, e50, e200 = ema(c, P["ema"][0]), ema(c, P["ema"][1]), ema(c, 200)
    lo, mid, up = bollinger(c, P["bb"])
    bw = (up - lo) / mid
    squeeze = (bw <= bw.rolling(120, min_periods=60).quantile(0.2)).shift(1, fill_value=False)
    vol_ma = v.rolling(P["vol"]).mean().shift(1)
    spike = v > 1.5 * vol_ma

    fire = {
        "RSI": (_cross_up(r, 30) | _cross_up(r, 50), _cross_down(r, 70) | _cross_down(r, 50)),
        "MACD": (_cross_up(m, ms), _cross_down(m, ms)),
        "EMA": (_cross_up(e20, e50) | (_cross_up(c, e20) & (e20 > e50)),
                _cross_down(e20, e50) | (_cross_down(c, e20) & (e20 < e50))),
        "BB": (_cross_up(c, lo) | (_cross_up(c, up) & squeeze),
               _cross_down(c, up) | (_cross_down(c, lo) & squeeze)),
        "VOL": (spike & (c > o), spike & (c < o)),
    }
    hold = {
        "RSI": ((r > 30) & (r < 70), (r > 30) & (r < 70)),
        "MACD": (m > ms, m < ms),
        "EMA": ((e20 > e50) & (c > e20), (e20 < e50) & (c < e20)),
        "BB": (c > lo, c < up),
        "VOL": (pd.Series(True, index=df.index), pd.Series(True, index=df.index)),
    }

    long_cols, short_cols = [], []
    for n in NAMES:
        fl, fs = fire[n]
        hl, hs = hold[n]
        df[f"L_{n}"] = fl.fillna(False).astype(int).rolling(window, min_periods=1).max().astype(bool) & hl.fillna(False)
        df[f"S_{n}"] = fs.fillna(False).astype(int).rolling(window, min_periods=1).max().astype(bool) & hs.fillna(False)
        long_cols.append(f"L_{n}")
        short_cols.append(f"S_{n}")

    df["n_long"] = df[long_cols].sum(axis=1)
    df["n_short"] = df[short_cols].sum(axis=1)
    df["rsi"], df["ema20"], df["ema50"], df["ema200"] = r, e20, e50, e200
    df["atr"] = atr(df, C.ATR_LEN)

    warm = pd.Series(range(len(df)), index=df.index) >= 60  # need history before trusting indicators
    df["fresh_long"] = warm & (df["n_long"] >= min_signals) & (df["n_long"].shift(1) < min_signals) & (df["n_short"] < min_signals)
    df["fresh_short"] = warm & (df["n_short"] >= min_signals) & (df["n_short"].shift(1) < min_signals) & (df["n_long"] < min_signals)
    df["active_long"] = warm & (df["n_long"] >= min_signals) & (df["n_short"] < min_signals)
    df["active_short"] = warm & (df["n_short"] >= min_signals) & (df["n_long"] < min_signals)
    return df


def leverage_for(stop_pct: float, mmr: float = C.DEFAULT_MMR, exch_max: int = 200) -> int:
    """Highest leverage that keeps isolated liquidation at least LIQ_BUFFER x the stop away."""
    lev = math.floor(1 / (C.LIQ_BUFFER * stop_pct + mmr))
    return max(1, min(lev, C.MAX_LEVERAGE, exch_max))


def trade_plan(row, side: str, mmr: float = C.DEFAULT_MMR, exch_max: int = 200) -> dict:
    entry = float(row["close"])
    dist = C.ATR_STOP_MULT * float(row["atr"])
    sgn = 1 if side == "LONG" else -1
    stop = entry - sgn * dist
    stop_pct = dist / entry
    lev = leverage_for(stop_pct, mmr, exch_max)
    liq = entry * (1 - sgn * (1 / lev - mmr))
    risk_amt = C.ACCOUNT_SIZE * C.RISK_PCT / 100
    notional = risk_amt / stop_pct
    prefix = "L_" if side == "LONG" else "S_"
    return {
        "side": side,
        "count": int(row["n_long"] if side == "LONG" else row["n_short"]),
        "fired": [n for n in NAMES if bool(row[prefix + n])],
        "entry": entry,
        "stop": stop,
        "stop_pct": stop_pct,
        "tp1": entry + sgn * C.TARGETS_R[0] * dist,
        "tp2": entry + sgn * C.TARGETS_R[1] * dist,
        "leverage": lev,
        "liq": liq,
        "notional": notional,
        "margin": notional / lev,
        "above_200": bool(entry > row["ema200"]) if not math.isnan(row["ema200"]) else None,
        "rsi": float(row["rsi"]),
    }
