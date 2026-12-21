"""Latest news per holding: Google News RSS (both markets) plus Yahoo Finance headlines."""

import logging
import urllib.parse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import yfinance as yf

from .config import cache_get, cache_put, sha
from .holdings import Holding

log = logging.getLogger(__name__)


def _gnews(h: Holding, days: int) -> list[dict]:
    base = h.news_query or f'"{h.short_name}" (stock OR shares OR results OR earnings)'
    q = f"{base} when:{days}d"
    loc = "hl=en-IN&gl=IN&ceid=IN:en" if h.market == "IN" else "hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&{loc}")
    out = []
    for e in feed.entries[:25]:
        try:
            ts = parsedate_to_datetime(e.published).astimezone(timezone.utc).isoformat()
        except (AttributeError, TypeError, ValueError):
            ts = None
        source = (e.get("source") or {}).get("title", "")
        title = e.title.rsplit(" - ", 1)[0] if source and e.title.endswith(source) else e.title
        out.append({"title": title, "url": e.link, "source": source, "published": ts})
    return out


def _yahoo(h: Holding) -> list[dict]:
    try:
        items = yf.Ticker(h.yf_symbol).news or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in items[:15]:
        c = it.get("content") or it
        url = ((c.get("canonicalUrl") or {}).get("url")) or c.get("link")
        if not c.get("title") or not url:
            continue
        out.append({"title": c["title"], "url": url, "source": (c.get("provider") or {}).get("displayName", "Yahoo Finance"), "published": c.get("pubDate"), "summary": c.get("summary")})
    return out


def _relevant(item: dict, h: Holding) -> bool:
    text = (item["title"] + " " + (item.get("summary") or "")).lower()
    first = h.short_name.split()[0].lower()
    return h.symbol.lower() in text or first in text or h.short_name.lower() in text


def fetch_news(h: Holding, days: int = 14, limit: int = 12) -> list[dict]:
    if h.asset_type != "equity" and not h.news_query:
        return []
    key = sha(h.id, h.news_query or "", datetime.now().strftime("%Y%m%d%H"))
    cached = cache_get("news", key)
    if cached is not None:
        return cached
    seen, out = set(), []
    yahoo = _yahoo(h) if h.asset_type == "equity" else []
    for item in _gnews(h, days) + yahoo:
        norm = item["title"].lower()[:80]
        if norm in seen or not _relevant(item, h):
            continue
        seen.add(norm)
        out.append(item)
    out.sort(key=lambda i: i.get("published") or "", reverse=True)
    out = out[:limit]
    cache_put("news", key, out)
    return out
