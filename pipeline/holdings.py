import csv
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .transactions import Position, load_positions

log = logging.getLogger(__name__)

INDIA_EXCHANGES = {"NSE", "BSE"}
QTY_TOLERANCE = 0.01


@dataclass
class Holding:
    portfolio: str
    symbol: str
    exchange: str
    name: str
    quantity: float
    avg_cost: float | None
    cost_basis_usd: float | None
    bse_code: str | None = None
    first_buy: str | None = None
    last_trade: str | None = None
    realized: float = 0.0
    lots: list[dict] = field(default_factory=list)
    source: str = "holdings"
    asset_type: str = "equity"  # equity | commodity | fund
    yf_override: str | None = None
    manual_price: float | None = None
    manual_prev_close: float | None = None
    news_query: str | None = None
    contrib_start: str | None = None  # YYYY-MM: cost spread as equal monthly contributions (401k-style)
    manual_price_date: str | None = None  # day `manual_price` was read; later prices follow `proxy`
    proxy: str | None = None  # Yahoo ticker that moves like a manually priced fund (price updates, history, 1Y return)
    interest: float | None = None  # paid per unit per year, in the holding's currency, every six months from first_buy (gold bonds)
    demerged: str | None = None  # day the price dropped because part of the company was split off into separate shares
    lots_complete: bool = False  # transaction lots net to the held quantity

    @property
    def id(self) -> str:
        """Security identifier, shared by the same stock across portfolios."""
        return f"{self.exchange}-{re.sub(r'[^A-Za-z0-9]', '_', self.symbol)}"

    @property
    def key(self) -> str:
        """Position identifier: one security within one portfolio."""
        return f"{self.portfolio}|{self.id}"

    @property
    def market(self) -> str:
        return "IN" if self.exchange in INDIA_EXCHANGES else "US"

    @property
    def currency(self) -> str:
        return "INR" if self.market == "IN" else "USD"

    @property
    def hours(self) -> str:
        """Whose trading days its price follows. Futures trade on Sunday evenings and holidays, when no US stock does."""
        return "futures" if (self.yf_symbol or "").endswith("=F") else self.market

    @property
    def yf_symbol(self) -> str | None:
        """Yahoo Finance ticker, or None for manually priced holdings (e.g. 401k collective trusts)."""
        if self.yf_override:
            return self.yf_override
        if self.manual_price is not None:
            return None
        if self.exchange == "NSE":
            return f"{self.symbol}.NS"
        if self.exchange == "BSE":
            return f"{self.symbol}.BO"
        return self.symbol

    @property
    def short_name(self) -> str:
        """Company name without legal suffixes, for news search."""
        n = re.sub(r"\b(Ltd|Limited|Inc|Corp|Corporation|Plc|A/S|Holdings|Co)\b\.?", "", self.name, flags=re.I)
        return re.sub(r"\s+", " ", n).strip(" ,.")


def _num(v: str | None) -> float | None:
    v = (v or "").strip().replace(",", "")
    return float(v) if v else None


def load_holdings(path: Path) -> list[Holding]:
    rows: list[Holding] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            symbol = (r.get("symbol") or "").strip()
            if not symbol or symbol.startswith("#"):
                continue
            exchange = (r.get("exchange") or "US").strip().upper()
            if exchange in {"NASDAQ", "NYSE", "NYSEARCA", "AMEX"}:
                exchange = "US"
            bse_code = (r.get("bse_code") or "").strip() or (symbol if exchange == "BSE" and symbol.isdigit() else None)
            rows.append(
                Holding(
                    portfolio=(r.get("portfolio") or "Default").strip(),
                    symbol=symbol,
                    exchange=exchange,
                    name=(r.get("name") or symbol).strip(),
                    quantity=_num(r.get("quantity")) or 0.0,
                    avg_cost=_num(r.get("avg_cost")),
                    cost_basis_usd=_num(r.get("cost_basis_usd")),
                    bse_code=bse_code,
                    asset_type=(r.get("type") or "equity").strip().lower(),
                    yf_override=(r.get("yf_symbol") or "").strip() or None,
                    manual_price=_num(r.get("price")),
                    manual_prev_close=_num(r.get("prev_close")),
                    manual_price_date=(r.get("price_date") or "").strip() or None,
                    news_query=(r.get("news_query") or "").strip() or None,
                    first_buy=(r.get("first_buy") or "").strip() or None,
                    contrib_start=(r.get("contrib_start") or "").strip() or None,
                    proxy=(r.get("proxy") or "").strip() or None,
                    interest=_num(r.get("interest")),
                    demerged=(r.get("demerged") or "").strip() or None,
                )
            )
    return rows


def _from_position(p: Position) -> Holding:
    return Holding(
        portfolio=p.portfolio, symbol=p.symbol, exchange=p.exchange, name=p.name, quantity=round(p.quantity, 6),
        avg_cost=None if p.usd_cost else p.avg_cost, cost_basis_usd=round(p.cost, 2) if p.usd_cost else None,
        bse_code=p.symbol if p.exchange == "BSE" and p.symbol.isdigit() else None,
        first_buy=p.first_buy, last_trade=p.last_trade, realized=round(p.realized, 2), lots=p.lots, source="transactions",
    )


def merge(holdings: list[Holding], positions: list[Position]) -> tuple[list[Holding], list[str]]:
    """Combine the holdings snapshot with positions derived from transactions.

    Transactions win when their net quantity matches the snapshot (or the snapshot lacks the symbol).
    On a quantity mismatch the snapshot is kept, lot dates are still attached, and a warning is returned,
    so an incomplete export never shows wrong position sizes.
    """
    warnings: list[str] = []
    by_key = {(h.portfolio, h.exchange, h.symbol.upper()): h for h in holdings}
    # Fallback for portfolio-name mismatches, only when the symbol is held in exactly one portfolio.
    sym_groups: dict[tuple[str, str], list[Holding]] = {}
    for h in holdings:
        sym_groups.setdefault((h.exchange, h.symbol.upper()), []).append(h)
    by_sym = {k: v[0] for k, v in sym_groups.items() if len(v) == 1}
    out = list(holdings)
    for p in positions:
        h = by_key.get((p.portfolio, p.exchange, p.symbol.upper())) or by_sym.get((p.exchange, p.symbol.upper()))
        if h is None:
            if p.quantity > QTY_TOLERANCE:
                out.append(_from_position(p))
            continue
        h.first_buy, h.last_trade, h.realized, h.lots = p.first_buy, p.last_trade, round(p.realized, 2), p.lots
        if abs(h.quantity - p.quantity) <= QTY_TOLERANCE:
            h.lots_complete = True
            if h.currency != "USD" and h.cost_basis_usd is not None and not p.usd_cost:
                # Keep the snapshot's USD cost (historical FX); local-currency lots only supply dates for XIRR.
                continue
            t = _from_position(p)
            h.avg_cost, h.cost_basis_usd, h.source = t.avg_cost, t.cost_basis_usd, "transactions"
        else:
            warnings.append(f"{p.portfolio}/{p.symbol}: transactions net {p.quantity:g} shares but holdings.csv has {h.quantity:g}; keeping holdings.csv (export incomplete?)")
    out = [h for h in out if h.quantity > QTY_TOLERANCE]
    return out, warnings


def load_closed(transactions_path: Path | None, past_path: Path | None, portfolios: set[str]) -> tuple[list[Holding], list[str]]:
    """What you no longer own, for charts of the past only: positions sold completely in your transactions, and those in
    past_trades.csv (same columns, plus an optional Proxy: a public fund that moved like one without public prices)."""
    out, warnings = [], []
    for path in (transactions_path, past_path):
        if not path or not path.exists():
            continue
        proxies = {}
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if (r.get("Proxy") or "").strip():
                    proxies[(r.get("Ticker") or "").split(":")[-1]] = r["Proxy"].strip()
        for p in load_positions(path):
            if p.quantity > QTY_TOLERANCE:
                if path == past_path:
                    warnings.append(f"{path.name}: {p.symbol} still has {p.quantity:g} shares after its last sale, so it's left out of the charts")
                continue
            if p.portfolio not in portfolios or not all(l["date"] for l in p.lots):
                continue
            h = _from_position(p)
            h.quantity, h.lots_complete, h.proxy = 0.0, True, proxies.get(p.symbol)
            if h.exchange == "FUND":
                h.asset_type, h.manual_price, h.manual_price_date = "fund", p.lots[-1]["price"], p.lots[-1]["date"]
            out.append(h)
    return out, warnings


def load_all(holdings_path: Path, transactions_path: Path | None) -> tuple[list[Holding], list[str]]:
    holdings = load_holdings(holdings_path) if holdings_path.exists() else []
    if transactions_path and transactions_path.exists():
        return merge(holdings, load_positions(transactions_path))
    return holdings, []
