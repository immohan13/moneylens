"""BSE India public APIs: scrip lookup, quotes, corporate announcements, annual reports."""

import logging
import re
import threading
import time
from datetime import datetime, timedelta

import requests

from .config import BROWSER_UA, cache_get, cache_put
from .holdings import Holding

log = logging.getLogger(__name__)

API = "https://api.bseindia.com/BseIndiaAPI/api"
ATTACH_LIVE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
ATTACH_HIS = "https://www.bseindia.com/xml-data/corpfiling/AttachHis/"

_session = requests.Session()
_session.headers.update({"User-Agent": BROWSER_UA, "Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"})
_lock = threading.Lock()
_last_call = 0.0

# Routine filings that rarely carry investment-relevant information.
NOISE_SUBCATEGORIES = {
    "Closure of Trading Window",
    "Newspaper Publication",
    "Certificate under Reg. 74 (5) of SEBI (DP) Regulations, 2018",
    "Allotment of ESOP / ESPS",
    "Record Date",
    "Board Meeting",
    "Analyst / Investor Meet",
    "Compliances-Reg. 39 (3) - Details of Loss of Certificate / Duplicate Certificate",
    "Trading Window",
}


def _get(path: str, params: dict, timeout: int = 30):
    global _last_call
    with _lock:
        wait = 0.35 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
    r = _session.get(f"{API}/{path}", params=params, timeout=timeout)
    r.raise_for_status()
    return r.json() if r.text.strip() else None


def resolve_code(h: Holding) -> str | None:
    if h.bse_code:
        return h.bse_code
    cached = cache_get("bse_codes", h.symbol.replace("&", "_"))
    if cached:
        h.bse_code = cached["code"]
        return h.bse_code
    try:
        text = _get("PeerSmartSearch/w", {"Type": "SS", "text": h.symbol})
    except Exception as e:  # noqa: BLE001
        log.warning("BSE lookup failed for %s: %s", h.symbol, e)
        return None
    for span in re.findall(r"<span>(.*?)</span>", text or "", flags=re.S):
        fields = [f.strip() for f in re.split(r"(?:&nbsp;)+", re.sub(r"<[^>]+>", "", span)) if f.strip()]
        if len(fields) < 3:
            continue
        sym, code = fields[0], fields[-1]
        if sym.upper() == h.symbol.upper() and code.isdigit():
            cache_put("bse_codes", h.symbol.replace("&", "_"), {"code": code})
            h.bse_code = code
            return code
    return None


def quote(code: str) -> dict | None:
    for attempt in range(3):  # it sometimes answers with an error page, then works a moment later
        try:
            return _get("getScripHeaderData/w", {"Debtflag": "", "scripcode": code, "seriesid": ""})
        except Exception as e:  # noqa: BLE001
            error = e
            time.sleep(attempt + 1)
    log.warning("BSE quote failed for %s: %s", code, error)
    return None


def announcements(code: str, days: int = 200, max_pages: int = 8) -> list[dict]:
    key = f"{code}-{datetime.now():%Y%m%d%H}"
    cached = cache_get("bse_ann", key)
    if cached is not None:
        return cached
    start = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
    end = datetime.now().strftime("%Y%m%d")
    items: list[dict] = []
    for page in range(1, max_pages + 1):
        data = _get(
            "AnnSubCategoryGetData/w",
            {"pageno": page, "strCat": -1, "strPrevDate": start, "strScrip": code, "strSearch": "P", "strToDate": end, "strType": "C", "subcategory": -1},
        )
        table = (data or {}).get("Table") or []
        for a in table:
            att = a.get("ATTACHMENTNAME") or ""
            items.append(
                {
                    "date": (a.get("NEWS_DT") or a.get("DT_TM") or "")[:10],
                    "category": (a.get("CATEGORYNAME") or "").strip(),
                    "subcategory": (a.get("SUBCATNAME") or "").strip(),
                    "title": (a.get("NEWSSUB") or "").strip(),
                    "headline": (a.get("HEADLINE") or "").strip(),
                    "attachment": att,
                    "url": f"{ATTACH_LIVE}{att}" if att else None,
                }
            )
        if len(table) < 50:
            break
    cache_put("bse_ann", key, items)
    return items


def classify(a: dict) -> str | None:
    text = f"{a['subcategory']} {a['title']} {a['headline']}".lower()
    if "transcript" in text:
        return "transcript"
    if a["category"] == "Result" or "financial results" in text:
        return "results"
    if "investor presentation" in text:
        return "presentation"
    if re.search(r"sast|reg\. 29|reg\. 31|pledge|encumbrance|promoter", text):
        return "insider"
    if a["subcategory"] in NOISE_SUBCATEGORIES:
        return None
    return "update"


def annual_reports(code: str) -> list[dict]:
    try:
        data = _get("AnnualReport_New/w", {"scripcode": code})
    except Exception as e:  # noqa: BLE001
        log.warning("BSE annual report lookup failed for %s: %s", code, e)
        return []
    rows = (data or {}).get("Table") or []
    out = [{"year": r.get("Year"), "url": r.get("PDFDownload")} for r in rows if r.get("PDFDownload")]
    return sorted(out, key=lambda r: str(r["year"]), reverse=True)


def download(url: str, max_mb: int = 60) -> bytes | None:
    candidates = [url]
    if url.startswith(ATTACH_LIVE):
        candidates.append(url.replace(ATTACH_LIVE, ATTACH_HIS))
    for u in candidates:
        try:
            r = _session.get(u, timeout=120, stream=True)
            if r.status_code != 200:
                continue
            buf = bytearray()
            for chunk in r.iter_content(1 << 16):
                buf.extend(chunk)
                if len(buf) > max_mb * 1024 * 1024:
                    log.warning("skipping %s: larger than %d MB", u, max_mb)
                    return None
            if buf[:4] == b"%PDF":
                return bytes(buf)
        except requests.RequestException as e:
            log.warning("download failed %s: %s", u, e)
    return None
