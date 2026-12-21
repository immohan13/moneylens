"""SEC EDGAR: annual/quarterly reports and earnings press releases for US-listed holdings."""

import logging
import threading
import time

import requests

from .config import SEC_USER_AGENT, cache_get, cache_put

log = logging.getLogger(__name__)

_session = requests.Session()
_session.headers.update({"User-Agent": SEC_USER_AGENT, "Accept-Encoding": "gzip, deflate"})
_lock = threading.Lock()
_last_call = 0.0

ANNUAL_FORMS = ("10-K", "20-F", "40-F")
QUARTERLY_FORMS = ("10-Q",)


def _get(url: str, as_json: bool = True):
    global _last_call
    with _lock:  # SEC fair-access policy: max 10 requests/second
        wait = 0.15 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
    r = _session.get(url, timeout=60)
    r.raise_for_status()
    return r.json() if as_json else r.text


def cik_for(ticker: str) -> str | None:
    mapping = cache_get("sec", "company_tickers", max_age_hours=24 * 7)
    if mapping is None:
        raw = _get("https://www.sec.gov/files/company_tickers.json")
        mapping = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in raw.values()}
        cache_put("sec", "company_tickers", mapping)
    return mapping.get(ticker.upper())


def _doc_url(cik: str, accession: str, doc: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{doc}"


def latest_filings(cik: str) -> dict:
    """Latest annual report, quarterly report and earnings release (8-K item 2.02, exhibit 99.1)."""
    sub = cache_get("sec_sub", cik, max_age_hours=12)
    if sub is None:
        sub = _get(f"https://data.sec.gov/submissions/CIK{cik}.json")["filings"]["recent"]
        cache_put("sec_sub", cik, sub)

    out: dict = {}
    for i, form in enumerate(sub["form"]):
        meta = {"form": form, "date": sub["filingDate"][i], "accession": sub["accessionNumber"][i]}
        if form in ANNUAL_FORMS and "annual" not in out:
            out["annual"] = {**meta, "url": _doc_url(cik, meta["accession"], sub["primaryDocument"][i])}
        elif form in QUARTERLY_FORMS and "quarterly" not in out:
            out["quarterly"] = {**meta, "url": _doc_url(cik, meta["accession"], sub["primaryDocument"][i])}
        elif form == "8-K" and "2.02" in (sub["items"][i] or "") and "earnings" not in out:
            ex = _earnings_exhibit(cik, meta["accession"])
            out["earnings"] = {**meta, "url": ex or _doc_url(cik, meta["accession"], sub["primaryDocument"][i])}
        if len(out) == 3:
            break
    return out


def _earnings_exhibit(cik: str, accession: str) -> str | None:
    try:
        idx = _get(_doc_url(cik, accession, "index.json"))
    except requests.RequestException:
        return None
    names = [it["name"] for it in idx.get("directory", {}).get("item", [])]
    for n in names:
        low = n.lower()
        if low.endswith((".htm", ".html")) and ("ex99" in low or "ex-99" in low or "exhibit99" in low):
            return _doc_url(cik, accession, n)
    return None


def fetch_text(url: str) -> str | None:
    try:
        return _get(url, as_json=False)
    except requests.RequestException as e:
        log.warning("SEC fetch failed %s: %s", url, e)
        return None
