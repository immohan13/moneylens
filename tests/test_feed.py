import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from pipeline import accounts, config, feed
from pipeline.holdings import Holding

NOW = datetime.now(timezone.utc)
KNOWN = {t: {"name": n, "sp500": True, "nasdaq100": t == "PEP", "cik": c} for t, n, c in (("PEP", "PepsiCo", 77476), ("DOW", "Dow", 1), ("TGT", "Target", 2), ("V", "Visa", 3))}


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat(timespec="seconds")


@pytest.mark.parametrize("name,short", [("Alphabet Inc. (Class A)", "Alphabet"), ("The Coca-Cola Company", "Coca-Cola"), ("Apple Inc. Common Stock", "Apple"), ("Dow Inc.", "Dow"), ("Co", "Co"), ("Procter &amp; Gamble", "Procter & Gamble")])
def test_company_names_without_their_legal_endings(name, short):
    assert feed.short_name(name) == short


@pytest.mark.parametrize("title,found", [
    ("PepsiCo raises prices", ["PEP"]), ("What PepsiCo's rivals do", ["PEP"]), ("A deal (PEP) to watch", ["PEP"]), ("PEP Stock slips", ["PEP"]),
    ("Dow falls 200 points as traders wait", []), ("Dow Inc. cuts jobs", ["DOW"]), ("Chemicals maker (DOW) cuts jobs", ["DOW"]),
    ("Target Opens Stores", ["TGT"]), ("Fed misses its target", []), ("Five v. four", []), ("Visa and Target team up", ["TGT", "V"]),
])
def test_headlines_are_matched_to_the_companies_they_name(title, found):
    assert sorted(feed.about(title, list(KNOWN), KNOWN)) == sorted(found)


def test_same_story_appears_once_with_all_its_companies():
    items = [{"title": "Big Deal!", "tickers": ["A"], "published": ago(1)}, {"title": "big deal", "tickers": ["B"], "published": ago(2)}, {"title": "Old", "tickers": ["A"], "published": ago(24 * 8)}, {"title": "Undated", "tickers": ["A"], "published": None}]
    assert [(i["title"], i["tickers"]) for i in feed._merge(items)] == [("Big Deal!", ["A", "B"])]


def test_filings_say_what_they_are_about(monkeypatch):
    entry = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>8-K - PEPSICO INC (0000077476) (Filer)</title><link href="https://www.sec.gov/x"/>
      <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; x &lt;br&gt;Item 2.02: Results of Operations and Financial Condition&lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary><updated>2026-06-12T10:00:00-05:00</updated></entry>
      <entry><title>8-K - SOMEONE ELSE (0000000099) (Filer)</title><link href="https://www.sec.gov/y"/></entry></feed>"""
    monkeypatch.setattr(feed, "_get", lambda url, agent="": SimpleNamespace(text=entry))
    got = feed._filings(KNOWN)
    assert [(i["title"], i["tickers"], i["kind"], i["published"]) for i in got] == [("PepsiCo filing: Results of Operations and Financial Condition", ["PEP"], "filing", "2026-06-12T15:00:00+00:00")]


def test_market_feed_is_shared_kept_and_survives_an_outage(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE", tmp_path)
    monkeypatch.setattr(feed, "companies", lambda: KNOWN)
    asked = []

    def story(title):
        def answer(batch, known):
            asked.append(batch)
            return [{"title": title, "url": "u", "source": "s", "published": ago(1), "tickers": [batch[0]], "kind": "news"}]
        return answer

    monkeypatch.setattr(feed, "_nasdaq", lambda c, k: [])
    monkeypatch.setattr(feed, "_filings", lambda k: 1 / 0)
    monkeypatch.setattr(feed, "_yahoo", story("One"))
    assert [i["title"] for i in feed.market()["items"]] == ["One"]
    before = len(asked)
    assert feed.market()["items"] and len(asked) == before  # fresh enough: nobody asks again
    monkeypatch.setattr(feed, "FRESH_MINUTES", 0)
    monkeypatch.setattr(feed, "_yahoo", story("Two"))
    assert sorted(i["title"] for i in feed.market()["items"]) == ["One", "Two"]  # earlier ones stay for a week
    monkeypatch.setattr(feed, "_yahoo", lambda b, k: 1 / 0)
    assert len(feed.market()["items"]) == 2


def test_each_person_sees_which_stories_are_about_their_companies(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE", tmp_path)
    config.cache_put("feed", "companies", KNOWN)
    shared = {"updated": ago(0), "items": [{"title": "PepsiCo raises prices", "url": "u1", "source": "s", "published": ago(1), "tickers": ["PEP"], "kind": "news"}, {"title": "Visa grows", "url": "u2", "source": "s", "published": ago(2), "tickers": ["V"], "kind": "news"}]}
    pep, tcs = Holding("P", "PEP", "US", "PepsiCo Inc", 1, None, None), Holding("P", "TCS", "NSE", "Tata Consultancy Services Ltd", 1, None, None)
    news = [{"title": "TCS wins a deal", "url": "u3", "source": "ET", "published": ago(3)}, {"title": "Visa Grows", "url": "u4", "source": "ET", "published": ago(4)}]
    out = feed.build(shared, [(pep, []), (tcs, news)])
    got = {i["title"]: (i["ids"], i["lists"]) for i in out["items"]}
    assert got == {"PepsiCo raises prices": (["US-PEP"], ["sp500", "nasdaq100"]), "Visa grows": (["NSE-TCS"], ["sp500"]), "TCS wins a deal": (["NSE-TCS"], [])}
    assert out["names"]["TCS"] == "Tata Consultancy Services" and all("ids" not in i for i in shared["items"])  # nothing personal in the shared copy
    assert {i["title"]: i["ids"] for i in feed.build(shared, [])["items"]} == {"PepsiCo raises prices": [], "Visa grows": []}


def test_accounts_with_only_a_home_or_watchlist_are_refreshed_too(tmp_path):
    def home(name, **files):
        folder = tmp_path / name
        folder.mkdir()
        for f, text in {"holdings.csv": "portfolio,symbol\n", "personal.yaml": "{}\n", **{k.replace("_", "."): v for k, v in files.items()}}.items():
            (folder / f).write_text(text, encoding="utf-8")
        return accounts._has_something(folder)

    assert not home("new")
    assert home("owner_of_a_home", personal_yaml=json.dumps({"home": {"name": "Home"}}))
    assert home("watcher", watchlist_csv="symbol,exchange\nPEP,US\n") and home("investor", holdings_csv="portfolio,symbol\nP,PEP\n")
