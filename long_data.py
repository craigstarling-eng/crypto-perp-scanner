"""Long-history test data (his ask 30 Dec: "Run the test as far back as you can go").
Binance USDT-M perp archives on data.binance.vision: daily and 4 hour candles and funding from Jan 2020,
the premium vs spot index, and open interest from Binance's daily metrics files (Sep 2020 for BTC, Dec 2021 for most coins).
Builds the same signal table as lab_data.py, so the app's maths can re-test the bots over 2020-2026.
Writes research/long/lab_1d.json and lab_4h.json. Test only: the app never loads these."""
import concurrent.futures as cf
import io
import os
import json
import re
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import lab_data
from scanner.data import universe
from scanner.signals import compute
from scanner import config as C

ROOT = "https://data.binance.vision/data/futures/um"
LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
OUT = Path(__file__).parent / "research" / "long"
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_connections=64, pool_maxsize=64, max_retries=3))
SIG_TFS = [x for x in os.environ.get("LONG_TFS", "1D,4H").split(",") if x]   # timeframes to find signals on
IV = {"1D": "1d", **{t: t.lower() for t in SIG_TFS}}   # daily always loaded (coin age check)
STEP = {"1D": 86400, "4H": 14400, "8H": 28800, "12H": 43200}


def listing(prefix):
    keys, marker = [], ""
    while True:
        r = S.get(LIST, params={"prefix": prefix, "marker": marker, "max-keys": 1000}, timeout=30)
        ks = re.findall(r"<Key>([^<]+)</Key>", r.text)
        keys += [k for k in ks if k.endswith(".zip")]
        if "<IsTruncated>true</IsTruncated>" not in r.text or not ks:
            return keys
        marker = ks[-1]


def csv_rows(key):
    for a in range(4):
        try:
            r = S.get(LIST + "/" + key, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            txt = z.read(z.namelist()[0]).decode()
            df = pd.read_csv(io.StringIO(txt), header=None)
            if not re.match(r"^-?[\d.]+$", str(df.iloc[0, 0]).strip()):
                df.columns = [str(x).strip() for x in df.iloc[0]]; df = df.iloc[1:]
            return df
        except Exception as e:
            time.sleep(1 + a)
    print("fail", key); return None


def progress(desc):
    """Live count for whoever is watching: a commit status on this run's commit (readable while the job runs)."""
    print(desc, flush=True)
    tok, repo, sha = os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_SHA")
    if tok and repo and sha:
        try:
            S.post(f"https://api.github.com/repos/{repo}/statuses/{sha}", headers={"Authorization": "Bearer " + tok},
                   json={"state": "pending", "context": "long-data", "description": desc[:139]}, timeout=15)
        except Exception:
            pass


def fetch_many(keys, workers=24):
    with cf.ThreadPoolExecutor(workers) as ex:
        return list(ex.map(csv_rows, keys))


def prefixes(prefix):
    out, marker = [], ""
    while True:
        r = S.get(LIST, params={"prefix": prefix, "delimiter": "/", "marker": marker, "max-keys": 1000}, timeout=30)
        ps = re.findall(r"<Prefix>([^<]+)</Prefix>", r.text)[1:] if marker == "" else re.findall(r"<Prefix>([^<]+)</Prefix>", r.text)[1:]
        out += ps
        nm = re.search(r"<NextMarker>([^<]+)</NextMarker>", r.text)
        if "<IsTruncated>true</IsTruncated>" not in r.text or not nm:
            return out
        marker = nm.group(1)


def kl_from(keys):
    parts = [d for d in fetch_many(keys) if d is not None and len(d)]
    if not parts:
        return pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume"])
    out = []
    for d in parts:
        v = d.iloc[:, [0, 1, 2, 3, 4, 5, 7]].copy() if d.shape[1] > 7 else d.iloc[:, :6].assign(qv=0.0)
        v.columns = ["time", "open", "high", "low", "close", "volume", "qv"]
        out.append(v)
    df = pd.concat(out).astype(float)
    t = df["time"].values
    df["time"] = np.where(t > 1e14, t / 1e6, t / 1e3).astype(np.int64)
    return df.drop_duplicates("time").sort_values("time").reset_index(drop=True)


def bn_symbol(base):
    for sym in (base + "USDT", "1000" + base + "USDT", "1000000" + base + "USDT", "1M" + base + "USDT"):
        if listing(f"data/futures/um/monthly/klines/{sym}/1d/")[:1] or listing(f"data/futures/um/daily/klines/{sym}/1d/")[:1]:
            return sym
    return None


def series_keys(kind, sym, iv=None):
    sub = f"{kind}/{sym}/{iv}/" if iv else f"{kind}/{sym}/"
    mk = listing(f"data/futures/um/monthly/{sub}")
    months = {re.search(r"(\d{4}-\d{2})\.zip$", k).group(1) for k in mk}
    dk = [k for k in listing(f"data/futures/um/daily/{sub}") if re.search(r"(\d{4}-\d{2})-\d{2}\.zip$", k).group(1) not in months]
    return mk + dk


CACHE = {}


def load_coin(c):
    sym = c.get("bn") or bn_symbol(c["contract"].split("_")[0])
    if not sym:
        return None
    d = {"sym": sym}
    for tf, iv in IV.items():
        k = kl_from(series_keys("klines", sym, iv))
        k = k[k["time"] + STEP[tf] <= time.time()]
        if len(k):   # drop each coin's first week of trading, so a wild launch candle can't set a range or swell the ATR
            k = k[k["time"] >= k["time"].iloc[0] + 7 * 86400]
        k["dt"] = pd.to_datetime(k["time"], unit="s", utc=True)
        d[tf] = k.reset_index(drop=True)
        p = kl_from(series_keys("premiumIndexKlines", sym, iv))
        d["prem_" + tf] = dict(zip(p["time"], p["close"]))
    fr = [x for x in fetch_many(series_keys("fundingRate", sym)) if x is not None and len(x)]
    if fr:
        f = pd.concat([x.iloc[:, [0, 2]].set_axis(["t", "r"], axis=1) for x in fr]).astype(float)
        d["fu"] = pd.Series(f["r"].values, index=pd.to_datetime(f["t"], unit="ms", utc=True)).sort_index()
    else:
        d["fu"] = pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    # open interest: only the days around each signal (the filter compares today with 3 days back)
    days = set()
    for tf in IV:
        if len(d[tf]) < 250:
            continue
        df = compute(d[tf].copy(), profile=C.TF_PROFILE.get(tf, "standard"))
        m = (df.fresh_long | df.fresh_short).values
        for dt in df.dt[m]:
            for b in range(5):
                days.add((dt.normalize() - pd.Timedelta(days=b)).strftime("%Y-%m-%d"))
    avail = {re.search(r"(\d{4}-\d{2}-\d{2})\.zip$", k).group(1): k for k in listing(f"data/futures/um/daily/metrics/{sym}/")}
    keys = [avail[x] for x in sorted(days) if x in avail]
    oi = {}
    for k, m in zip(keys, fetch_many(keys)):
        if m is None or not len(m) or "sum_open_interest_value" not in m.columns:
            continue
        v = pd.to_numeric(m["sum_open_interest_value"], errors="coerce").dropna()
        if len(v):
            oi[pd.Timestamp(re.search(r"(\d{4}-\d{2}-\d{2})\.zip$", k).group(1), tz="UTC")] = float(v.iloc[-1])
    d["oi"] = pd.Series(oi).sort_index() if oi else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    d["oi_from"] = min(avail) if avail else None
    return d


def _build_chunk(arg):
    ch, cut, ctx = arg
    return lab_data.build(ch, cut, ctx)


SKIP = re.compile(r"^(USDC|BUSD|TUSD|FDUSD|USDP|DAI|USDE|PAXG|XAUT|XAU|XAG|BTCDOM|DEFI|BLUEBIRD|FOOTBALL|BTCST|USD1|RLUSD|PYUSD)USDT$")


def base_of(sym):
    return re.sub(r"^(1000000|1000|1M)", "", sym[:-4])


def main():
    """Point in time universe (his ask: no survivorship): every Binance USDT perp ever listed, delisted ones too,
    ranked each month by trading volume over the 30 days before it. A signal counts only if its coin was top 100 that month."""
    t0 = time.time()
    syms = [p.rstrip("/").split("/")[-1] for p in prefixes("data/futures/um/monthly/klines/")]
    syms = sorted({x for x in syms if x.endswith("USDT") and "_" not in x and not SKIP.match(x)})
    if os.environ.get("LONG_TEST"):   # quick local check on a few coins
        syms = [x for x in syms if x in os.environ["LONG_TEST"].split(",")]
    print(len(syms), "Binance USDT perps ever listed", flush=True)
    vol = {}
    def daily(sym):
        try:
            k = kl_from(series_keys("klines", sym, "1d"))
            return sym, pd.Series(k["qv"].values, index=pd.to_datetime(k["time"], unit="s", utc=True))
        except Exception as e:
            print("vol fail", sym, e); return sym, None
    with cf.ThreadPoolExecutor(6) as ex:
        for q, (sym, v) in enumerate(ex.map(daily, syms)):
            if v is not None and len(v):
                vol[sym] = v
            if q % 50 == 0:
                progress(f"Part 1 of 3: volume history {q} of {len(syms)} perps")
    print("volume history for", len(vol), "perps", round(time.time() - t0), "s", flush=True)
    V = pd.DataFrame(vol).sort_index().fillna(0)
    months = pd.date_range(pd.Timestamp("2020-01-01", tz="UTC"), pd.Timestamp.now(tz="UTC").normalize(), freq="MS")
    top = {}
    for m in months:
        w = V[(V.index < m) & (V.index >= m - pd.Timedelta(days=30))].sum()
        w = w[w > 0].sort_values(ascending=False)
        top[m.strftime("%Y-%m")] = {s_: r + 1 for r, s_ in enumerate(w.index[:100])}
    uni = sorted({s_ for d in top.values() for s_ in d})
    per_year = {y: len({s_ for m, d in top.items() if m.startswith(str(y)) for s_ in d}) for y in range(2020, 2027)}
    print(len(uni), "perps were ever top 100; per year", per_year, flush=True)
    have = []
    def one(sym):
        c = {"contract": sym, "symbol": sym, "bn": sym, "rank": 1}
        try:
            return c, load_coin(c)
        except Exception as e:
            print("coin fail", sym, e); return c, None
    with cf.ThreadPoolExecutor(6) as ex:
        for k, (c, d) in enumerate(ex.map(one, uni)):
            if k % 10 == 0:
                progress(f"Part 2 of 3: full data {k} of {len(uni)} coins")
            if d is None or len(d["1D"]) < 250:
                continue
            CACHE[c["contract"]] = d; have.append(c)
            print(k + 1, c["contract"], "1D from", d["1D"].dt.iloc[0].date(), "OI from", d["oi_from"], "OI days", len(d["oi"]), round(time.time() - t0), "s", flush=True)
    progress(f"Part 3 of 3: finding signals on {len(have)} coins")
    if "BTCUSDT" not in CACHE:
        CACHE["BTCUSDT"] = load_coin({"contract": "BTCUSDT", "bn": "BTCUSDT"})
    CACHE["BTC_USDT"] = CACHE["BTCUSDT"]

    def klines(contract, tf, bars=500, closed_only=True, kind=""):
        d = CACHE[contract]; k = d[tf]
        if kind == "index_price":
            pm = d["prem_" + tf]
            ix = [(t, cl / (1 + pm[t])) for t, cl in zip(k["time"], k["close"]) if t in pm]
            return pd.DataFrame(ix, columns=["time", "close"])
        return k.copy()

    lab_data.klines = klines
    lab_data.open_interest_history = lambda symbol, max_pages=15: CACHE[symbol]["oi"]
    lab_data.funding_history = lambda contract, max_pages=10: CACHE[contract]["fu"]
    lab_data.time.sleep = lambda s: None
    cut = int((pd.Timestamp.utcnow() - pd.Timedelta(days=365)).timestamp())
    import multiprocessing as mp
    ctx = lab_data.context()
    chunks = [have[q::24] for q in range(24) if have[q::24]]
    lab_data.TFS = tuple(SIG_TFS)
    res = {tf: lab_data.empty_cols() for tf in SIG_TFS}
    with mp.get_context("fork").Pool(4) as pool:   # CACHE and the patched data functions carry over by fork
        for q, part in enumerate(pool.imap_unordered(_build_chunk, [(ch, cut, ctx) for ch in chunks])):
            for tf in res:
                for k_, v in part[tf].items():
                    res[tf][k_] += v
            progress(f"Part 3 of 3: signals found for {q + 1} of {len(chunks)} batches of coins")
    OUT.mkdir(parents=True, exist_ok=True)
    for tf, cols in res.items():
        keep = []
        for q in range(len(cols["t"])):   # signal bar's month decides whether the coin was top 100 then
            m = pd.Timestamp(cols["t"][q] - STEP[tf], unit="s", tz="UTC").strftime("%Y-%m")
            r = top.get(m, {}).get(cols["sym"][q])
            if r:
                cols["rank"][q] = r; keep.append(q)
        order = sorted(keep, key=lambda q: cols["t"][q])
        out = {k_: [v[q] for q in order] for k_, v in cols.items()}
        out["sym"] = [base_of(x) for x in out["sym"]]
        yrs = {}
        for t_, s_ in zip(out["t"], out["sym"]):
            yrs.setdefault(pd.Timestamp(t_, unit="s").year, set()).add(s_)
        meta = {"tf": tf, "made": pd.Timestamp.utcnow().isoformat(timespec="minutes"), "cut": cut, "coins": len(have),
                "tech": lab_data.TECH, "exits": lab_data.EXITS, "rows": len(out["t"]), "source": "Binance USDT-M perps, point in time top 100 by volume",
                "top_per_year": per_year, "signal_coins_per_year": {y: len(v) for y, v in sorted(yrs.items())},
                "oi_from": {base_of(c["contract"]): CACHE[c["contract"]]["oi_from"] for c in have}}
        (OUT / f"lab_{tf.lower()}.json").write_text(json.dumps({"meta": meta, "cols": out}, separators=(",", ":")))
        (OUT / "top100_by_month.json").write_text(json.dumps(top))
        print(tf, meta["rows"], "signals", meta["signal_coins_per_year"], flush=True)


if __name__ == "__main__":
    main()
