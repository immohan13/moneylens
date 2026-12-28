"""Aggregate a Google-Finance-style transaction export into positions (average-cost method)."""

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

EXCHANGE_MAP = {
    "NASDAQ": "US", "NYSE": "US", "NYSEARCA": "US", "NYSEAMERICAN": "US", "AMEX": "US", "BATS": "US",
    "NSE": "NSE", "BOM": "BSE", "BSE": "BSE", "FUND": "FUND",  # FUND: 401k/529 contributions into a manually priced fund
}
BUY_TYPES = {"BUY", "BOUGHT"}
SELL_TYPES = {"SELL", "SOLD"}
# Shares held but missing from the export (e.g. older buys). Undated; cost comes from the Total column.
UNTRACKED_TYPES = {"UNTRACKED", "OPENING"}


@dataclass
class Position:
    portfolio: str
    symbol: str
    exchange: str
    name: str
    quantity: float = 0.0
    cost: float = 0.0
    realized: float = 0.0
    first_buy: str | None = None
    last_trade: str | None = None
    lots: list[dict] = field(default_factory=list)
    usd_cost: bool = False

    @property
    def avg_cost(self) -> float | None:
        return self.cost / self.quantity if self.quantity > 1e-9 else None


def _num(v: str | None) -> float:
    v = re.sub(r"[^0-9.\-]", "", v or "")
    return float(v) if v else 0.0


def _col(row: dict, *prefixes: str) -> str:
    for k, v in row.items():
        if k and any(k.strip().lower().startswith(p) for p in prefixes):
            return (v or "").strip()
    return ""


def _parse_ticker(raw: str) -> tuple[str, str]:
    raw = raw.strip()
    m = re.search(r"\[?([A-Z]+):([^\]\s(]+)", raw)  # "NASDAQ:MSFT" or a markdown link "[NASDAQ:MSFT](...)"
    if m:
        return m.group(2), EXCHANGE_MAP.get(m.group(1), "US")
    return raw, "US"


def load_positions(path: Path) -> list[Position]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        price_header = next((h for h in reader.fieldnames or [] if h.lower().startswith("price")), "")
        rows = list(reader)

    trades = []
    for r in rows:
        ttype = _col(r, "type").upper()
        ticker = _col(r, "ticker", "symbol")
        if not ticker or ttype not in BUY_TYPES | SELL_TYPES | UNTRACKED_TYPES:
            continue
        symbol, exchange = _parse_ticker(ticker)
        shares = abs(_num(_col(r, "shares", "quantity")))
        price = _num(_col(r, "price"))
        total = abs(_num(_col(r, "total"))) or shares * price
        # Optional Currency column; otherwise the price header decides (e.g. "Price Per Share (USD)").
        currency = (_col(r, "currency") or ("USD" if "(USD)" in price_header.upper() else "")).upper()
        trades.append((_col(r, "date"), ttype, _col(r, "portfolio") or "Default", symbol, exchange, _col(r, "asset", "name") or symbol, shares, price, total, currency))

    positions: dict[tuple[str, str, str], Position] = {}
    for date, ttype, portfolio, symbol, exchange, name, shares, price, total, currency in sorted(trades, key=lambda t: t[0]):
        key = (portfolio, exchange, symbol)
        p = positions.setdefault(key, Position(portfolio, symbol, exchange, name, usd_cost=currency == "USD" and exchange in {"NSE", "BSE"}))
        p.last_trade = date or p.last_trade
        if ttype in BUY_TYPES | UNTRACKED_TYPES:
            p.quantity += shares
            p.cost += total
            if ttype in BUY_TYPES:
                p.first_buy = p.first_buy or date
        else:
            avg = p.avg_cost or 0.0
            sold = min(shares, p.quantity)
            p.realized += total - avg * sold
            p.quantity -= sold
            p.cost -= avg * sold
        p.lots.append({"date": date, "type": ttype, "shares": shares, "price": price, "total": total})
    return list(positions.values())
