"""Market view per day from BTC's daily chart: bull, bear, ranging, crash or wild (choppy, big swings).
Used by the Lab's Market view picker. Rules, checked in this order:
  crash  : BTC down 20%+ over 30 days, or 30%+ below its 60-day high
  bull   : above its 200-day average and up 10%+ over 60 days
  bear   : below its 200-day average and down 10%+ over 60 days
  wild   : none of those, and 30-day swings in the top quarter of the last year
  ranging: everything else"""
import numpy as np
import pandas as pd


def labels(df: pd.DataFrame) -> pd.DataFrame:
    c = df.close.astype(float)
    ema200 = c.ewm(span=200, adjust=False).mean()
    r30, r60 = c / c.shift(30) - 1, c / c.shift(60) - 1
    dd60 = c / c.rolling(60, min_periods=20).max() - 1
    vol = np.log(c).diff().rolling(30).std() * np.sqrt(365)
    volp = vol.rolling(365, min_periods=120).apply(lambda w: (w[:-1] < w[-1]).mean(), raw=True)
    lab = []
    for i in range(len(c)):
        if i < 200 or not np.isfinite(r60.iloc[i]):
            lab.append(None); continue
        if r30.iloc[i] <= -0.20 or dd60.iloc[i] <= -0.30:
            lab.append("crash")
        elif c.iloc[i] > ema200.iloc[i] and r60.iloc[i] >= 0.10:
            lab.append("bull")
        elif c.iloc[i] < ema200.iloc[i] and r60.iloc[i] <= -0.10:
            lab.append("bear")
        elif np.isfinite(volp.iloc[i]) and volp.iloc[i] >= 0.75:
            lab.append("wild")
        else:
            lab.append("ranging")
    return pd.DataFrame({"time": df.time.astype(int), "label": lab, "r60": r60, "r30": r30, "above200": c > ema200, "volp": volp, "close": c})


def to_json(df: pd.DataFrame) -> dict:
    L = labels(df).dropna(subset=["label"])
    # a day's label applies to trades entered the next day, so key it by the next day's open
    t = [int(x) + 86400 for x in L.time]
    last = L.iloc[-1]
    return {"t": t, "r": list(L.label), "now": {"label": last.label, "r60": round(float(last.r60) * 100, 1), "r30": round(float(last.r30) * 100, 1),
            "above200": bool(last.above200), "volp": round(float(last.volp) * 100) if np.isfinite(last.volp) else None, "btc": float(last.close)},
            "counts": {k: int((L.label == k).sum()) for k in ("bull", "bear", "ranging", "crash", "wild")}}
