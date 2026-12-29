"""Headlines and filings about S&P 500 and Nasdaq-100 companies, plus everything you own or watch, for the Feed tab.

The market part is the same for everyone on this computer, so it's fetched once and shared (.cache/feed); which of it is
about your own companies is worked out per person. Only titles are kept, with a link to the original.
"""

import csv
import html
import io
import json
import logging
import re
import threading
import time
from calendar import timegm
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from . import config, sec
from .holdings import Holding

log = logging.getLogger(__name__)

SP500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
NASDAQ100 = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"
YAHOO = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={}&region=US&lang=en-US"
NASDAQ = "https://www.nasdaq.com/feed/rssoutbound?category={}"
FILINGS = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb=&owner=include&count=100&output=atom"

FRESH_MINUTES = 30
KEEP_DAYS = 7
MAX_ITEMS = 1200
BATCH = 5  # companies per Yahoo request; it answers with about 20 headlines whatever the number
_LOCK = threading.Lock()

# Legal endings and share classes, so "Alphabet Inc. (Class A)" is found as "Alphabet".
SUFFIX = re.compile(r"[\s,]+(\(.*\)|Inc\.?|Corp(oration|\.)?|Company|Co\.?|Companies|Ltd\.?|Limited|plc|N\.?V\.?|S\.?A\.?|Holdings?|Group|Incorporated|Class [A-C]|Common Stock|Common Shares|Ordinary Shares|American Depositary Shares|&)$", re.I)


# Company names that are everyday words in headlines ("Dow falls 200 points"): these need more than the bare word.
AMBIGUOUS = {"News", "Dow", "Block", "Match", "Ball", "Gap", "Fox", "Key"}


def _get(url: str, agent: str = config.BROWSER_UA) -> requests.Response:
    r = requests.get(url, headers={"User-Agent": agent, "Accept": "*/*"}, timeout=25)
    r.raise_for_status()
    return r


def short_name(name: str) -> str:
    name = re.sub(r"^The\s+", "", html.unescape(name).strip())
    while True:
        cut = SUFFIX.sub("", name).strip(" ,.")
        if cut == name or len(cut) < 2:
            return name
        name = cut


def companies() -> dict[str, dict]:
    """{ticker: {name, sp500, nasdaq100, cik}}, from lists refreshed weekly. The last good copy is used if a list can't be read."""
    old = config.cache_get("feed", "companies") or {}
    if config.cache_get("feed", "companies", max_age_hours=24 * 7):
        return old
    out: dict[str, dict] = {}
    try:
        for r in csv.DictReader(io.StringIO(_get(SP500).text)):
            out[r["Symbol"].replace(".", "-")] = {"name": short_name(r["Security"]), "sp500": True, "nasdaq100": False, "cik": int(r["CIK"])}
        for r in _get(NASDAQ100).json()["data"]["data"]["rows"]:
            t = r["symbol"].strip().replace(".", "-").replace("/", "-")
            out.setdefault(t, {"name": short_name(r["companyName"]), "sp500": False, "cik": int(sec.cik_for(t) or 0)})["nasdaq100"] = True
        if len(out) < 400:
            raise ValueError(f"only {len(out)} companies")
    except Exception as e:  # noqa: BLE001
        log.warning("feed: company lists: %s", e)
        return old
    config.cache_put("feed", "companies", out)
    return out


def _when(e) -> str | None:
    t = e.get("published_parsed") or e.get("updated_parsed")
    return datetime.fromtimestamp(timegm(t), timezone.utc).isoformat(timespec="seconds") if t else None


def about(text: str, tickers: list[str], known: dict[str, dict]) -> list[str]:
    """Which of these companies a headline names, by name or ticker. Capitals count: "Target" is a shop, "target" isn't."""
    out = []
    for t in tickers:
        name = known[t]["name"]
        by_ticker = rf"\({re.escape(t)}\)|\${re.escape(t)}(?![A-Za-z])" + (rf"|(?<![A-Za-z.]){re.escape(t)}(?![A-Za-z.])" if len(t) > 2 and t.capitalize() not in AMBIGUOUS else "")
        by_name = rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])"
        if name in AMBIGUOUS:
            by_name += r"(?=,? (Inc|Corp|Group|Stock|Shares|Company)\b)"
        if re.search(rf"{by_name}|{by_ticker}", text):
            out.append(t)
    return out


def _yahoo(batch: list[str], known: dict[str, dict]) -> list[dict]:
    out = []
    for e in feedparser.parse(_get(YAHOO.format(",".join(batch))).text).entries:
        found = about(e.title, batch, known) or (batch if len(batch) == 1 else [])
        if found and e.get("link"):
            host = re.sub(r"^https?://(www\.)?|/.*$", "", e.link)
            out.append({"title": html.unescape(e.title), "url": e.link, "source": host, "published": _when(e), "tickers": found, "kind": "news"})
    return out


def _nasdaq(category: str, known: dict[str, dict]) -> list[dict]:
    out = []
    for e in feedparser.parse(_get(NASDAQ.format(category)).text).entries:
        tagged = dict.fromkeys(t.strip().replace(".", "-") for t in str(e.get("nasdaq_tickers") or "").split(","))
        found = [t for t in tagged if t in known]
        if found and e.get("link"):
            out.append({"title": html.unescape(e.title), "url": e.link, "source": "nasdaq.com", "published": _when(e), "tickers": found, "kind": "news"})
    return out


def _filings(known: dict[str, dict]) -> list[dict]:
    by_cik: dict[int, list[str]] = {}
    for t, c in known.items():
        if c.get("cik"):
            by_cik.setdefault(c["cik"], []).append(t)
    out = []
    for e in feedparser.parse(_get(FILINGS, config.SEC_USER_AGENT).text).entries:
        m = re.search(r"\((\d{10})\)", e.title)
        found = by_cik.get(int(m[1])) if m else None
        if found:
            what = [html.unescape(w).strip() for w in re.findall(r"Item \d+\.\d+:\s*([^<\n]+)", e.get("summary", ""))]
            what = [w for w in what if w != "Financial Statements and Exhibits"] or ["Update"]
            out.append({"title": f"{known[found[0]]['name']} filing: {'; '.join(what)}", "url": e.link, "source": "SEC 8-K", "published": _when(e), "tickers": found, "kind": "filing"})
    return out


def _merge(items: list[dict]) -> list[dict]:
    """Newest first, one entry per story, with the companies of its copies put together."""
    since = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    seen: dict[str, dict] = {}
    for i in sorted(items, key=lambda i: i.get("published") or "", reverse=True):
        if not (i.get("published") or "") >= since:
            continue
        key = re.sub(r"\W+", " ", i["title"].lower()).strip()
        if key in seen:
            seen[key]["tickers"] = list(dict.fromkeys([*seen[key]["tickers"], *i["tickers"]]))
        else:
            seen[key] = dict(i)
    return list(seen.values())


def market() -> dict:
    """The shared part: {"updated": time, "items": [...]}. Fetched again when it's over half an hour old."""
    with _LOCK:
        saved = config.cache_get("feed", "market") or {"updated": None, "items": []}
        if config.cache_get("feed", "market", max_age_hours=FRESH_MINUTES / 60):
            return saved
        known = companies()
        if not known:
            return saved
        tickers = sorted(known)
        jobs = [lambda b=tickers[i : i + BATCH]: _yahoo(b, known) for i in range(0, len(tickers), BATCH)]
        jobs += [lambda c=c: _nasdaq(c, known) for c in ("Stocks", "Earnings", "Technology", "Markets")] + [lambda: _filings(known)]
        failed = [0]

        def run(job) -> list[dict]:
            if failed[0] >= 10:  # a source is refusing: leave it alone until next time
                return []
            try:
                return job()
            except Exception as e:  # noqa: BLE001
                failed[0] += 1
                log.debug("feed: %s", e)
                return []

        t0 = time.time()
        with ThreadPoolExecutor(max_workers=8) as pool:
            new = [i for part in pool.map(run, jobs) for i in part]
        if not new:
            log.warning("feed: no source answered; showing the earlier headlines")
            return saved
        out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "items": _merge(new + saved["items"])[:MAX_ITEMS]}
        config.cache_put("feed", "market", out)
        log.info("feed: %d headlines kept, %d fetched, %d failed requests (%.0fs)", len(out["items"]), len(new), failed[0], time.time() - t0)
        return out


def build(shared: dict, own: list[tuple[Holding, list[dict]]]) -> dict:
    """The feed for one person. `own` has their holdings and watched stocks, each with its own news.

    An item's `ids` are the companies of theirs it's about; the page works out which tab or list those are on."""
    known = config.cache_get("feed", "companies") or {}
    by_ticker = {h.symbol.replace(".", "-"): h.id for h, _ in own if h.exchange == "US"}
    items = [dict(i) for i in shared["items"]]
    for h, news in own:
        ticker = h.symbol.replace(".", "-") if h.exchange == "US" else h.symbol
        items += [{"title": n["title"], "url": n["url"], "source": n.get("source") or "", "published": n.get("published"), "tickers": [ticker], "kind": "news", "from": h.id} for n in news]
    ids: dict[str, list[str]] = {}
    merged = _merge(items)
    # A story about one of yours can have been merged into the market's copy of it, so look at every copy.
    for i in items:
        if i.get("from"):
            ids.setdefault(re.sub(r"\W+", " ", i["title"].lower()).strip(), []).append(i["from"])
    out = []
    for i in merged:
        mine = [by_ticker[t] for t in i["tickers"] if t in by_ticker] + ids.get(re.sub(r"\W+", " ", i["title"].lower()).strip(), [])
        i.pop("from", None)
        lists = [k for k in ("sp500", "nasdaq100") if any(known.get(t, {}).get(k) for t in i["tickers"])]
        out.append({**i, "ids": list(dict.fromkeys(mine)), "lists": lists})
    names = {t: known[t]["name"] for i in out for t in i["tickers"] if t in known}
    names |= {h.symbol.replace(".", "-") if h.exchange == "US" else h.symbol: h.short_name for h, _ in own if h.symbol not in names}
    return {"updated": shared["updated"], "names": names, "items": out}


def write(feed: dict) -> None:
    path = config.OUT / "feed.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(feed, ensure_ascii=False) + "\n", encoding="utf-8")
    config.replace_file(tmp, path)
