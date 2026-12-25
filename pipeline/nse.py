"""Latest prices from NSE's official MCP server (https://mcp.nseindia.in), used to check and back up Yahoo's.

Free, needs no login, 1-3 minutes delayed, and meant for information only, not commercial use. Only stock symbols are sent.
After the market closes it still reports the last trade, which can differ slightly from the official close.
"""

import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import requests

log = logging.getLogger(__name__)

URL = "https://mcp.nseindia.in/cmmkt/mcp"
MAX_FAILURES = 5  # then stop asking, so an outage doesn't hold up a refresh


def _body(r: requests.Response) -> dict:
    text = r.text
    if not text.lstrip().startswith("{"):  # server-sent events
        text = [line[5:] for line in text.splitlines() if line.startswith("data:")][-1]
    return json.loads(text)


def _quote(symbol: str) -> dict:
    # Zerodha adds the series to some symbols (e.g. a gold bond's -GB); NSE's own symbols don't have it.
    name = re.sub(r"-(EQ|BE|BZ|SM|ST|GB|IV)$", "", symbol)
    r = requests.post(
        URL, timeout=10, headers={"Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "cm_get_stock_quote", "arguments": {"symbol": name}}},
    )
    r.raise_for_status()
    s = json.loads(_body(r)["result"]["content"][0]["text"])["stock"]
    price, prev = float(s["lastTradedPrice"]), float(s["preClosePrice"])
    if s["symbol"].upper() != name.upper() or price <= 0 or prev <= 0:
        raise ValueError("unusable quote")
    return {"date": s["latestTimestamp"][:10], "price": price, "prev_close": prev}


def quotes(symbols: list[str]) -> dict[str, dict]:
    """{symbol: {date, price, prev_close}} for the symbols NSE answers for."""
    failures, lock = [0], threading.Lock()

    def one(symbol: str) -> dict | None:
        if failures[0] >= MAX_FAILURES:
            return None
        try:
            return _quote(symbol)
        except Exception as e:  # noqa: BLE001
            with lock:
                failures[0] += 1
            log.debug("NSE quote for %s: %s", symbol, e)
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        found = {s: q for s, q in zip(symbols, pool.map(one, symbols)) if q}
    if len(found) < len(symbols):
        log.info("NSE answered for %d of %d symbols", len(found), len(symbols))
    return found
