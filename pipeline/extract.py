"""Turn filings (PDF/HTML) into text and taste-ranked snippets."""

import io
import logging
import os
import re
from collections import Counter

import yaml
from bs4 import BeautifulSoup
from pypdf import PdfReader

from . import bse, sec
from .config import CACHE, TASTE_FILE, sha

log = logging.getLogger(__name__)

MAX_PAGES = {"annual": int(os.getenv("ANNUAL_MAX_PAGES", "150")), "results": 20, "presentation": 40}
BOILERPLATE = re.compile(r"forward[- ]looking statement|safe harbo|disclaimer|registered office|\bCIN\b|e-?mail\s*:|www\.|page \d+ of|undue reliance|table of contents", re.I)
# Hypothetical risk-factor and accounting-policy language ("could adversely affect", "in accordance with Ind AS…") is rarely news.
HEDGED = re.compile(r"\b(may|could|might|can)\b(?:\s+\w+){0,3}\s+(adversely|harm|discourage|negatively|materially|cause|result in|affect)|\bfactors that\b|\brisks? and uncertaint|\bthere can be no assurance\b|\bfrom time to time\b|\bin accordance with (?:ind ?as|ifrs|u\.?s\.? gaap|asc)\b|\baccounting polic|\bthe company applies\b", re.I)
NUMBER = re.compile(r"\d[\d,.]*\s*(%|percent|bps|basis points|crore|cr\b|lakh|million|billion|mn\b|bn\b)|(?:₹|\$|Rs\.?\s?|INR\s?|USD\s?)\d", re.I)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(₹$])")
# Bullet glyphs, private-use icon-font characters and replacement chars that PDF extraction leaves behind.
GLYPHS = re.compile(r"[\ufffd\uf000-\uf8ff\u2022\u2023\u2043\u25a0-\u25ff\u2610-\u2612\u27a2\u2794]+")


def load_taste() -> dict:
    raw = TASTE_FILE.read_text(encoding="utf-8") if TASTE_FILE.exists() else ""
    data = yaml.safe_load(raw) or {}
    topics = {}
    for key, t in (data.get("topics") or {}).items():
        kws = [str(k) for k in t.get("keywords", [])]
        if not kws:
            continue
        topics[key] = {
            "label": t.get("label", key),
            "weight": float(t.get("weight", 1)),
            "pattern": re.compile(r"\b(" + "|".join(re.escape(k) for k in kws) + r")\b", re.I),
        }
    return {"profile": (data.get("profile") or "").strip(), "topics": topics, "hash": sha(raw)}


def pdf_text(data: bytes, max_pages: int | None = None) -> str:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except Exception as e:  # noqa: BLE001
        log.warning("unreadable PDF: %s", e)
        return ""
    parts = []
    for i, page in enumerate(reader.pages):
        if max_pages and i >= max_pages:
            break
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts)


def html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "table", "ix:header"]):
        tag.decompose()
    return soup.get_text(" ")


def document_text(doc: dict, cached_only: bool = False) -> str:
    """Download and extract a document, caching the text by URL."""
    path = CACHE / "text" / f"{sha(doc['url'])}.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    if cached_only:
        return ""
    if "sec.gov" in doc["url"]:
        html = sec.fetch_text(doc["url"])
        text = html_text(html) if html else ""
    else:
        data = bse.download(doc["url"])
        text = pdf_text(data, MAX_PAGES.get(doc["kind"])) if data else ""
    text = re.sub(r"-\s*\n\s*(?=[a-z])", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return text


def _ok(s: str) -> bool:
    words = s.split()
    if not 8 <= len(words) <= 110:
        return False
    letters = sum(c.isalpha() for c in s)
    return letters / max(len(s), 1) > 0.6


def snippets(text: str, taste: dict, limit: int = 15) -> list[dict]:
    text = re.sub(r"\s+", " ", GLYPHS.sub(". ", text))
    text = re.sub(r"(\s*\.\s*){2,}", ". ", text)
    sents = [s.strip(" .") + "." if not s.rstrip().endswith((".", "!", "?")) else s.strip() for s in SENT_SPLIT.split(text) if s.strip(" .")]
    scored = []
    for i, s in enumerate(sents):
        if not _ok(s):
            continue
        tags, score = [], 0.0
        for key, t in taste["topics"].items():
            hits = {m.group(1).lower() for m in t["pattern"].finditer(s)}
            if hits:
                tags.append(key)
                score += t["weight"] * min(len(hits), 3)
        if not tags:
            continue
        if NUMBER.search(s):
            score += 1.5
        if BOILERPLATE.search(s):
            score -= 6
        if HEDGED.search(s):
            score -= 3.5
        if score > 0:
            scored.append((score, i, tags))
    scored.sort(key=lambda x: (-x[0], x[1]))

    picked, covered, per_tag = [], set(), Counter()
    for score, i, tags in scored:
        if len(picked) >= limit:
            break
        if i in covered:
            continue
        lead = max(tags, key=lambda k: taste["topics"][k]["weight"])
        if per_tag[lead] >= max(3, limit // 3):
            continue
        body = sents[i]
        covered.add(i)
        nxt = i + 1
        if len(body) < 180 and nxt < len(sents) and nxt not in covered and _ok(sents[nxt]) and not BOILERPLATE.search(sents[nxt]):
            body = f"{body} {sents[nxt]}"
            covered.add(nxt)
        picked.append({"text": body[:700], "tags": tags, "score": round(score, 1)})
        per_tag[lead] += 1
    return picked


def snippets_for(doc: dict, taste: dict, limit: int = 15, cached_only: bool = False) -> list[dict]:
    try:
        text = document_text(doc, cached_only)
    except Exception as e:  # noqa: BLE001
        log.warning("extract failed %s: %s", doc.get("url"), e)
        return []
    return snippets(text, taste, limit) if text else []
