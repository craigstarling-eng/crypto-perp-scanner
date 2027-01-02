"""Free news and macro dates for the app's Today tab. Headlines from the public RSS feeds of CoinDesk, Cointelegraph
and Decrypt; FOMC meeting dates from the Federal Reserve's calendar page; CPI release dates from the US Bureau of Labor
Statistics schedule. Info only, not used by any rule. Writes docs/data/news.json at most every 2 hours."""
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "docs" / "data" / "news.json"
UA = {"User-Agent": "Mozilla/5.0 (perp-scanner news reader)"}
FEEDS = [("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
         ("Cointelegraph", "https://cointelegraph.com/rss"),
         ("Decrypt", "https://decrypt.co/feed")]
# World news that moves markets (his ask 2 Jan: "War political conflicts crisises"): free world feeds, kept only when the
# headline is about war, conflict, sanctions, tariffs, coups, unrest, emergencies or big bank and market failures. Info only.
WORLD_FEEDS = [("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
               ("The Guardian", "https://www.theguardian.com/world/rss"),
               ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml")]
WORLD_WORDS = re.compile(r"\b(war|wars|warfare|invasion|invade[sd]?|missile|missiles|airstrikes?|air strikes?|strikes? on|drone attack|bombing|shelling|"
                         r"troops|military|ceasefire|truce|nuclear|conflict|clashes|insurgents?|militants?|rebels?|coup|martial law|"
                         r"sanction(s|ed)?|tariffs?|trade war|embargo|blockade|crisis|crises|collapse[sd]?|default(s|ed)?|bank run|bailout|"
                         r"recession|emergency|state of emergency|unrest|riots?|protests?|uprising|assassinat\w*|hostages?|terror\w*|"
                         r"escalat\w*|mobilis\w*|mobiliz\w*|annex\w*|impeach\w*|snap election|government (falls|collapses)|shutdown)\b", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"])}


def headlines():
    out = []
    for name, url in FEEDS:
        try:
            root = ET.fromstring(requests.get(url, headers=UA, timeout=20).content)
            for it in root.iter("item"):
                title, link, pub = it.findtext("title"), it.findtext("link"), it.findtext("pubDate")
                if not title or not link or not link.startswith("https://"):
                    continue
                try:
                    ts = int(parsedate_to_datetime(pub).timestamp())
                except Exception:
                    ts = int(time.time())
                out.append({"src": name, "title": re.sub(r"\s+", " ", title).strip()[:200], "url": link.strip(), "t": ts})
        except Exception as e:
            print("news feed warn", name, e)
    out.sort(key=lambda x: -x["t"])
    return out[:30]


def world():
    out, seen = [], set()
    for name, url in WORLD_FEEDS:
        try:
            root = ET.fromstring(requests.get(url, headers=UA, timeout=20).content)
            for it in root.iter("item"):
                title, link, pub = it.findtext("title"), it.findtext("link"), it.findtext("pubDate")
                desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
                if not title or not link or not link.strip().startswith("https://"):
                    continue
                title = re.sub(r"\s+", " ", title).strip()
                if not WORLD_WORDS.search(title + " " + desc):
                    continue
                k = re.sub(r"[^a-z0-9 ]", "", title.lower())[:60]
                if k in seen:
                    continue
                seen.add(k)
                try:
                    ts = int(parsedate_to_datetime(pub).timestamp())
                except Exception:
                    ts = int(time.time())
                out.append({"src": name, "title": title[:200], "url": link.strip(), "t": ts})
        except Exception as e:
            print("world feed warn", name, e)
    out.sort(key=lambda x: -x["t"])
    return out[:15]


def fomc_dates():
    """Meeting end days from federalreserve.gov, eg 'January 27-28' under a '2027 FOMC Meetings' heading."""
    try:
        html = requests.get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", headers=UA, timeout=20).text
        days = []
        for year_block in re.split(r'(?=<h4><a id="\d+">)', html):
            y = re.search(r'(\d{4}) FOMC Meetings', year_block)
            if not y:
                continue
            for mon, d in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([A-Za-z/]+)</strong>.*?fomc-meeting__date[^>]*>([\d\-\*]+)', year_block, re.S):
                m = MONTHS.get(mon.split("/")[-1])
                last = re.findall(r"\d+", d)
                if m and last:
                    days.append(f"{y.group(1)}-{m:02d}-{int(last[-1]):02d}")
        return sorted(set(days))
    except Exception as e:
        print("fomc warn", e); return []


# BLS's 2027 CPI schedule (bls.gov/schedule/news_release/cpi.htm, read 29 Dec 2026), used when the live calendar is blocked.
CPI_2027 = ["2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12", "2027-06-10",
            "2027-07-14", "2027-08-11", "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10"]


def cpi_dates():
    """Upcoming CPI release days from the BLS iCal schedule, or the saved 2027 list."""
    got = _cpi_live()
    return got or CPI_2027


def _cpi_live():
    try:
        ics = requests.get("https://www.bls.gov/schedule/news_release/bls.ics", headers=UA, timeout=20).text
        out = []
        for ev in ics.split("BEGIN:VEVENT")[1:]:
            if "Consumer Price Index" in ev:
                d = re.search(r"DTSTART[^:]*:(\d{8})", ev)
                if d:
                    s = d.group(1); out.append(f"{s[:4]}-{s[4:6]}-{s[6:]}")
        return sorted(set(out))
    except Exception as e:
        print("cpi warn", e); return []


def update(force=False):
    if not force and OUT.exists():
        try:
            if time.time() - json.loads(OUT.read_text()).get("ts", 0) < 7200:
                return
        except Exception:
            pass
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    data = {"ts": int(time.time()), "news": headlines(), "world": world(),
            "fomc": [d for d in fomc_dates() if d >= today][:4], "cpi": [d for d in cpi_dates() if d >= today][:4]}
    if OUT.exists() and not data["news"]:
        data["news"] = json.loads(OUT.read_text()).get("news", [])
    if OUT.exists() and not data["world"]:
        data["world"] = json.loads(OUT.read_text()).get("world", [])
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    print("news:", len(data["news"]), "headlines |", len(data["world"]), "world | next FOMC", data["fomc"][:1], "| next CPI", data["cpi"][:1])


if __name__ == "__main__":
    update(force=True)
