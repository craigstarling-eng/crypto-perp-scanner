"""Push alert for major world news that can move markets (his ask 2 Jan: "Add the alert"). Info only, the bots don't use it.
Runs every 15 minutes from its own workflow. Reads the BBC, Guardian and Al Jazeera world feeds and pushes a headline only when:
  - it's about war, invasion, strikes, nuclear threats, coups, martial law, sanctions, tariffs, bank or market failures,
    defaults, states of emergency, assassinations or terror attacks (a strict word list),
  - at least 2 of the 3 feeds carry the same story within 6 hours (matched on the headline's main words),
  - it hasn't been pushed before, and no more than 4 pushes go out in any 24 hours.
Pushes to its own ntfy topic (<NTFY_TOPIC>-world) so it can be muted on its own; tapping opens the app's Today tab.
State (what was sent) is kept in signals/world_alert_state.json."""
import json
import os
import re
import time
from pathlib import Path

import requests

from scanner.news import WORLD_FEEDS, UA, ET, parsedate_to_datetime

STATE = Path(__file__).parent / "signals" / "world_alert_state.json"
TOPIC = os.getenv("NTFY_TOPIC", "trappy-perps-7e9c6e20da1b") + "-world"
APP_URL = "https://craigstarling-eng.github.io/crypto-perp-scanner/#today"
MAX_PER_DAY = 4
WINDOW = 6 * 3600
MAJOR = re.compile(r"\b(war|invasion|invades?|invaded|missiles?|air ?strikes?|strikes? on|bombard\w*|shelling|nuclear|"
                   r"troops (enter|cross|mass)|declares? war|coup|martial law|sanctions?|tariffs?|trade war|embargo|blockade|"
                   r"bank (collapse|failure|run)|banks? (collapses?|fails?)|bailout|default(s|ed)? on|debt crisis|financial crisis|"
                   r"market crash|stocks? (plunge|crash)|state of emergency|assassinat\w*|terror(ist)? attack|attack on)\b", re.I)
STOP = set("the a an of to in on at for and or with by from as is are was were be been after over into amid says say said new us "
           "its it his her their they he she we you this that than more most up down out about how why what who will would "
           "could can may has have had not no".split())


def words(title):
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 2 and w not in STOP}


COMMON_NAMES = {"Live", "Breaking", "News", "Update", "Us", "Uk", "Eu", "Un", "Says", "The", "A", "As", "After", "New"}


def names(title):
    """Capitalised words after the first word (places, people, groups), used to spot the same story told in different words."""
    ws = re.findall(r"[A-Za-z][A-Za-z'-]+", title)[1:]
    return {w.capitalize() for w in ws if w[0].isupper() and w.capitalize() not in COMMON_NAMES}


def fetch():
    items = []
    for name, url in WORLD_FEEDS:
        try:
            root = ET.fromstring(requests.get(url, headers=UA, timeout=20).content)
            for it in root.iter("item"):
                title, link, pub = it.findtext("title"), it.findtext("link"), it.findtext("pubDate")
                if not title or not link or not link.strip().startswith("https://"):
                    continue
                title = re.sub(r"\s+", " ", title).strip()
                try:
                    ts = int(parsedate_to_datetime(pub).timestamp())
                except Exception:
                    continue
                if time.time() - ts > WINDOW:
                    continue
                items.append({"src": name, "title": title, "url": link.strip(), "t": ts, "w": words(title), "n": names(title)})
        except Exception as e:
            print("feed warn", name, e)
    return items


def same_topic(a, b):
    """Same running story: at least 2 names in common (eg Trump + Iran), even if the wording differs."""
    return len(set(a.get("n") or ()) & set(b.get("n") or ())) >= 2


def same_story(a, b):
    if not a["w"] or not b["w"]:
        return False
    common = a["w"] & b["w"]
    return len(common) >= 3 or len(common) / len(a["w"] | b["w"]) >= 0.35


def main():
    st = json.loads(STATE.read_text()) if STATE.exists() else {"sent": []}
    now = time.time()
    st["sent"] = [s for s in st["sent"] if now - s["t"] < 3 * 86400]
    items = fetch()
    print(len(items), "world headlines in the last 6 hours")
    picked = []
    for a in items:
        if not MAJOR.search(a["title"]):
            continue
        others = {b["src"] for b in items if b["src"] != a["src"] and same_story(a, b)}
        if not others:
            continue
        if any(same_story(a, {"w": set(s["w"])}) or (now - s["t"] < 86400 and same_topic(a, s)) for s in st["sent"]):
            continue
        if any(same_story(a, p) or same_topic(a, p) for p in picked):
            continue
        a["also"] = sorted(others)
        picked.append(a)
    sent_24h = sum(1 for s in st["sent"] if now - s["t"] < 86400)
    changed = False
    for a in sorted(picked, key=lambda x: x["t"]):
        if sent_24h >= MAX_PER_DAY:
            print("daily cap reached, holding:", a["title"]); break
        body = f"{a['title']}\n{a['src']}, also on {', '.join(a['also'])}. Info only, the bots don't use it."
        try:
            r = requests.post(f"https://ntfy.sh/{TOPIC}", data=body.encode(), timeout=20,
                              headers={"Title": "World news that may move markets", "Tags": "globe_with_meridians", "Click": APP_URL})
            print("pushed", r.status_code, a["title"])
        except Exception as e:
            print("push fail", e); continue
        st["sent"].append({"t": int(now), "title": a["title"], "w": sorted(a["w"]), "n": sorted(a["n"])})
        sent_24h += 1; changed = True
    if changed or not STATE.exists():
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, indent=1))


if __name__ == "__main__":
    main()
