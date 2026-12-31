"""Security watch for the app's Today tab (his ask 31 Dec, "Build all 3"). Free sources only, info only:
it never changes a signal, a bot or the alert rule.
1. Hacks: DefiLlama's public hacks list (api.llama.fi/hacks), last 30 days, plus security headlines picked out of the
   news feeds the app already reads. Each hack is matched to top 100 coins by its protocol name and its chains.
2. Strange moves: each hourly run checks every top 100 coin's last closed 1 hour candles on MEXC for a hard drop on
   very heavy volume, the way exploits often show up (thresholds in RULES below). Moves that only follow Bitcoin are skipped.
3. Push: one ntfy push per coin (or per hack) a day, and only when it touches a coin with an open signal or bot trade.
Writes docs/data/security.json; remembers what it pushed in signals/security_state.json."""
import json
import os
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "security.json"
STATE = ROOT / "signals" / "security_state.json"
UA = {"User-Agent": "Mozilla/5.0 (perp-scanner security watch)"}
APP_URL = "https://craigstarling-eng.github.io/crypto-perp-scanner/#today"

# Strange-move thresholds, chosen to keep false alarms low (a normal alt moves 1-3% an hour).
RULES = {"drop1h": -8.0,     # last closed 1 hour candle down 8% or more...
         "vol1h": 5.0,       # ...on at least 5x the coin's average hourly volume over the day before
         "drop3h": -15.0,    # or down 15% or more over the last 3 hours...
         "vol3h": 3.0,       # ...on at least 3x normal volume
         "btc_mult": 3.0}    # and at least 3x Bitcoin's own move, so market-wide sell-offs don't count
SEC_WORDS = re.compile(r"\b(hack(ed|er|ers)?|exploit(ed)?|drain(ed|er)?|stolen|theft|attack(er|ed)?|breach|rug ?pull|phish(ing)?|compromised|vulnerab)", re.I)
CHAINS = {"ethereum": "ETH", "bsc": "BNB", "binance": "BNB", "bnb chain": "BNB", "bnb": "BNB", "solana": "SOL", "arbitrum": "ARB",
          "optimism": "OP", "polygon": "POL", "avalanche": "AVAX", "base": None, "tron": "TRX", "sui": "SUI", "aptos": "APT",
          "near": "NEAR", "cardano": "ADA", "ton": "TON", "bitcoin": "BTC", "fantom": "FTM", "sonic": "S", "cosmos": "ATOM",
          "polkadot": "DOT", "hyperliquid": "HYPE", "hyperliquid l1": "HYPE", "starknet": "STRK", "mantle": "MNT", "xrpl": "XRP", "ripple": "XRP"}


def _load(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def hacks():
    try:
        r = requests.get("https://api.llama.fi/hacks", headers=UA, timeout=30)
        r.raise_for_status()
        rows = r.json()
    except Exception as e:
        print("hacks warn", e); return None
    cut = time.time() - 30 * 86400
    out = []
    for h in rows if isinstance(rows, list) else []:
        t = h.get("date") or 0
        t = t / 1000 if t > 1e12 else t
        if t < cut:
            continue
        ch = h.get("chain") or []
        out.append({"t": int(t), "name": str(h.get("name") or "")[:60], "chains": [str(c)[:30] for c in (ch if isinstance(ch, list) else [ch])][:5],
                    "usd": float(h.get("amount") or 0), "how": str(h.get("technique") or h.get("classification") or "")[:60],
                    "kind": str(h.get("targetType") or "")[:30]})
    out.sort(key=lambda x: -x["t"])
    return out[:20]


def match_coins(h, coins):
    """Top 100 symbols a hack touches: its protocol's own coin, or a chain's coin (an exploit on Solana flags SOL)."""
    n = re.sub(r"[^a-z0-9]", "", h["name"].lower())
    hit = set()
    for c in coins:
        cg = (c.get("cg_id") or "").lower()
        if n and (cg.replace("-", "") == n or cg.startswith(re.sub(r"[^a-z0-9-]", "", h["name"].lower().replace(" ", "-")) + "-") or c["symbol"].lower() == n):
            hit.add(c["symbol"])
    # A chain's own coin only counts when the chain itself was hit, or a single-chain hack of $50m+ on it.
    # Small protocol hacks on Solana or Ethereum don't move SOL or ETH, and flagging them would mean daily false alarms.
    syms = {c["symbol"] for c in coins}
    big_one_chain = len(h["chains"]) == 1 and h.get("usd", 0) >= 50e6
    if h.get("kind", "").lower() in ("chain", "blockchain", "bridge") or big_one_chain:
        for ch in h["chains"]:
            s = CHAINS.get(ch.lower())
            if s and s in syms:
                hit.add(s)
    return sorted(hit)


def strange_moves(coins, klines):
    def moves(contract):
        k = klines(contract, "1H", bars=30)
        if k is None or len(k) < 27:
            return None
        o, c, v = k["open"].astype(float).values, k["close"].astype(float).values, k["volume"].astype(float).values
        base = v[-27:-3].mean() if v[-27:-3].mean() > 0 else None
        return {"r1": float((c[-1] / o[-1] - 1) * 100), "r3": float((c[-1] / o[-3] - 1) * 100), "v1": float(v[-1] / base) if base else 0.0,
                "v3": float(v[-3:].sum() / (3 * base)) if base else 0.0, "t": int(k["time"].iloc[-1]), "px": float(c[-1])}
    btc = moves("BTC_USDT") or {"r1": 0, "r3": 0}
    out = []
    for c in coins:
        if c["symbol"] == "BTC":
            continue
        try:
            m = moves(c["contract"])
        except Exception as e:
            print("move warn", c["symbol"], e); m = None
        time.sleep(0.05)
        if not m:
            continue
        a = m["r1"] <= RULES["drop1h"] and m["v1"] >= RULES["vol1h"] and m["r1"] <= RULES["btc_mult"] * min(btc["r1"], -0.1)
        b = m["r3"] <= RULES["drop3h"] and m["v3"] >= RULES["vol3h"] and m["r3"] <= RULES["btc_mult"] * min(btc["r3"], -0.1)
        if a or b:
            out.append({"sym": c["symbol"], "t": m["t"], "r1": round(m["r1"], 1), "r3": round(m["r3"], 1),
                        "volx": round(m["v1"] if a else m["v3"], 1), "px": m["px"], "btc1": round(btc["r1"], 1)})
    return out


WARN_WINDOW = 72 * 3600   # a signal or trade gets the exploit warning if its coin had an alarm or hack in the 72 hours before it


def flag_for(sym, t, data=None):
    """Why a signal or trade on sym at time t (epoch s) should be checked first, or "" if nothing in the window."""
    data = data if data is not None else _load(OUT, {})
    for a in data.get("alarms") or []:
        if a["sym"] == sym and t - WARN_WINDOW <= a["t"] <= t + 3600:
            return f"Possible exploit move: check before trading ({sym} fell {abs(min(a['r1'], a['r3'])):.0f}% on {a['volx']:.0f}x volume)"
    for h in data.get("hacks") or []:
        if sym in (h.get("coins") or []) and t - WARN_WINDOW <= h["t"] <= t + 3600:
            return f"Possible exploit: check before trading (DefiLlama lists a hack of {h['name']})"
    return ""


def open_coins():
    """Coins with an open signal or bot trade: live rule paper trades, the bot log, and signals from the last 2 days."""
    s = set()
    p = _load(ROOT / "docs" / "data" / "paper.json", {})
    for t in (p.get("trades") or {}).values():
        if t.get("status") in ("open", "waiting"):
            s.add(t.get("symbol"))
    for r in _load(ROOT / "signals" / "live_signals.json", {}).values():
        if len(r.get("done") or {}) < 4 and time.time() - r.get("t", 0) < 45 * 86400:
            s.add(r.get("sym"))
    st = _load(ROOT / "docs" / "data" / "setups.json", {})
    for x in st.get("latest") or []:
        s.add(x.get("sym"))
    s.discard(None)
    return s


def push(title, body):
    base = os.getenv("NTFY_TOPIC")
    if not base:
        print("(ntfy not set up)", title); return
    try:
        r = requests.post(f"https://ntfy.sh/{base}-1d", data=body.encode(), timeout=20,
                          headers={"Title": title.encode("ascii", "ignore").decode(), "Priority": "high", "Tags": "warning", "Click": APP_URL})
        print("security push", r.status_code, title)
    except requests.RequestException as e:
        print("security push error", e)


def run(coins, klines):
    now = int(time.time())
    old = _load(OUT, {})
    state = _load(STATE, {"pushed": {}})
    state["pushed"] = {k: v for k, v in state.get("pushed", {}).items() if now - v < 7 * 86400}
    hk = old.get("hacks") or []
    if now - old.get("hacks_ts", 0) > 7200:
        got = hacks()
        if got is not None:
            hk, old["hacks_ts"] = got, now
    for h in hk:
        h["coins"] = match_coins(h, coins)
    news = _load(ROOT / "docs" / "data" / "news.json", {}).get("news") or []
    sec = [n for n in news if SEC_WORDS.search(n.get("title", ""))][:8]
    moves = strange_moves(coins, klines)
    alarms = [a for a in (old.get("alarms") or []) if now - a["t"] < 7 * 86400]
    for a in moves:
        if not any(x["sym"] == a["sym"] and x["t"] == a["t"] for x in alarms):
            alarms.append(a)
    alarms.sort(key=lambda x: -x["t"])
    mine = open_coins()
    for a in moves:
        k = "move|" + a["sym"]
        if a["sym"] in mine and now - state["pushed"].get(k, 0) > 86400:
            push(f"Check before trading: {a['sym']}",
                 f"{a['sym']} fell {abs(min(a['r1'], a['r3'])):.0f}% in {'an hour' if a['r1'] <= RULES['drop1h'] else '3 hours'} on {a['volx']:.0f}x its usual volume. "
                 f"That can mean a hack or a big sell-off. You have an open signal or bot trade on it, so check the news before you trade it.")
            state["pushed"][k] = now
    for h in hk:
        k = "hack|" + h["name"] + "|" + str(h["t"])
        hit = [s for s in h["coins"] if s in mine]
        if hit and now - h["t"] < 2 * 86400 and k not in state["pushed"]:
            usd = f"${h['usd']/1e6:.1f}m" if h["usd"] >= 1e6 else f"${h['usd']:,.0f}" if h["usd"] else "an unknown amount"
            push(f"Hack reported: check {', '.join(hit)}",
                 f"DefiLlama lists a hack of {h['name']} ({', '.join(h['chains'][:3]) or 'chain not given'}), {usd}. "
                 f"You have an open signal or bot trade on {', '.join(hit)}, so check before trading.")
            state["pushed"][k] = now
    data = {"ts": now, "hacks_ts": old.get("hacks_ts", 0), "rules": RULES, "warn_h": WARN_WINDOW // 3600, "alarms": alarms[:30], "hacks": hk, "sec_news": sec, "mine": sorted(mine)}
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    STATE.write_text(json.dumps(state))
    print("security:", len(moves), "strange moves now,", len(alarms), "in 48h,", len(hk), "hacks in 30 days,", len(sec), "security headlines")
