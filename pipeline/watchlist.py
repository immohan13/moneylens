"""Stocks you follow without owning them: watchlist.csv (symbol, exchange, name, added), edited from the Watchlist tab.

They get prices, charts, news and filings like holdings do, but never count towards any total.
"""

import csv
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from .holdings import Holding

FIELDS = ["symbol", "exchange", "name", "added"]
EXCHANGES = ("US", "NSE", "BSE")
MAX_STOCKS = 100
SYMBOL = re.compile(r"^[A-Z0-9.&\-_^]{1,24}$")


def _file(home: Path) -> Path:
    return home / "watchlist.csv"


def load(home: Path) -> list[dict]:
    path = _file(home)
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{k: (r.get(k) or "").strip() for k in FIELDS} for r in csv.DictReader(f)]
    return [{**r, "id": holding(r).id} for r in rows if r["symbol"] and r["exchange"] in EXCHANGES]


def _save(home: Path, rows: list[dict]) -> None:
    path = _file(home)
    if path.exists():
        kept = home / ".cache" / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
        kept.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, kept / path.name)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def add(home: Path, stock: dict, today: date | None = None) -> dict:
    """Raises ValueError with a message to show."""
    symbol, exchange = str(stock.get("symbol") or "").strip().upper(), str(stock.get("exchange") or "").strip().upper()
    if not SYMBOL.match(symbol) or exchange not in EXCHANGES:
        raise ValueError("Pick a US, NSE or BSE stock from the search")
    rows = load(home)
    if any((r["symbol"].upper(), r["exchange"]) == (symbol, exchange) for r in rows):
        raise ValueError(f"{symbol} is already on your watchlist")
    if len(rows) >= MAX_STOCKS:
        raise ValueError(f"A watchlist can hold {MAX_STOCKS} stocks; remove one first")
    row = {"symbol": symbol, "exchange": exchange, "name": " ".join(str(stock.get("name") or symbol).split())[:80], "added": (today or date.today()).isoformat()}
    _save(home, [*rows, row])
    return {**row, "id": holding(row).id}


def remove(home: Path, stock_id: str) -> None:
    rows = load(home)
    left = [r for r in rows if r["id"] != stock_id]
    if len(left) == len(rows):
        raise ValueError("That stock isn't on your watchlist any more")
    _save(home, left)


def holding(row: dict) -> Holding:
    """As a holding of nothing, so it goes through the same steps as the real ones."""
    return Holding("", row["symbol"], row["exchange"], row["name"] or row["symbol"], 0.0, None, None, bse_code=row["symbol"] if row["exchange"] == "BSE" and row["symbol"].isdigit() else None)


def since_added(chart: dict | None, price: float | None, added: str) -> float | None:
    """Change since the close of the day it was added (or the last one before it)."""
    before = [v for d, v in zip((chart or {}).get("dates", []), (chart or {}).get("values", [])) if d <= added]
    return (price / before[-1] - 1) * 100 if price and before and before[-1] else None
