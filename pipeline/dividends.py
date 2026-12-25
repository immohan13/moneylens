"""Dividends per portfolio: received to date, declared but unpaid, and expected over the next 12 months.

Payments listed in dividends.csv (from broker statements) are exact. Anything after them, or for portfolios without
statements, is estimated as dividend per share x shares held on the ex-date. Holdings without purchase dates are
estimated for the last 12 months only, at today's share count. Dividends are reported beside value and gain, never in them.
"""

import csv
import logging
from datetime import date, timedelta
from pathlib import Path

from . import bse, returns
from .config import HOME, cache_get, cache_put
from .holdings import Holding
from .networth import add_months

log = logging.getLogger(__name__)

PAY_DAYS = 30  # typical gap between ex-date and payment
YEAR = timedelta(days=365)


def load_recorded(path: Path = HOME / "dividends.csv") -> list[dict]:
    """Rows of dividends.csv: Portfolio, Symbol, Date, Amount (USD), Withheld (USD: tax and ADR fees)."""
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [
            {"portfolio": r["Portfolio"], "symbol": r["Symbol"].upper(), "date": date.fromisoformat(r["Date"]), "amount": float(r["Amount (USD)"] or 0), "withheld": float(r.get("Withheld (USD)") or 0)}
            for r in csv.DictReader(f)
        ]


def _tickers(h: Holding) -> list[str]:
    """Yahoo symbols to try. Yahoo doesn't know BSE scrip codes, so those use the exchange's ticker."""
    if h.exchange != "BSE" or not h.symbol.isdigit():
        return [h.yf_symbol] if h.yf_symbol else []
    cached = cache_get("bse_ticker", h.symbol)
    if cached is None:
        try:
            name = (bse._get("ComHeadernew/w", {"quotetype": "EQ", "scripcode": h.symbol, "seriesid": ""}) or {}).get("SecurityId")
        except Exception:  # noqa: BLE001
            return []
        cached = {"ticker": name}
        cache_put("bse_ticker", h.symbol, cached)
    return [f"{cached['ticker']}.NS", f"{cached['ticker']}.BO"] if cached["ticker"] else []


def fetch_per_share(holdings: list[Holding]) -> dict[str, dict[str, float]]:
    """{holding.id: {ex-date: dividend per share}} for the last three years."""
    import yfinance as yf

    wanted = {h.id: _tickers(h) for h in holdings if h.asset_type == "equity"}
    tickers = sorted({t for ts in wanted.values() for t in ts})
    known = cache_get("dividends", "per_share", 20) or {}
    missing = [t for t in tickers if t not in known]
    if missing:
        try:
            table = yf.download(missing, period="3y", actions=True, auto_adjust=False, progress=False)["Dividends"]
            for t in missing:
                s = table[t].dropna() if t in table else []
                known[t] = {d.strftime("%Y-%m-%d"): round(float(v), 4) for d, v in s[s > 0].items()} if len(s) else {}
            cache_put("dividends", "per_share", known)
        except Exception as e:  # noqa: BLE001
            log.warning("dividend history unavailable: %s", e)
    return {hid: next((known[t] for t in ts if known.get(t)), {}) for hid, ts in wanted.items()}


def interest_payments(h: Holding, today: date) -> dict[str, float]:
    """{ex-date: interest per unit} for a bond that pays every six months from its issue date, like the payouts of a stock."""
    if not (h.interest and h.first_buy):
        return {}
    out, issued, k = {}, date.fromisoformat(h.first_buy), 1
    while (paid := add_months(issued, 6 * k)) <= today:
        out[(paid - timedelta(days=PAY_DAYS)).isoformat()] = h.interest / 2
        k += 1
    return out


def _shares_before(h: Holding, ex: date) -> float | None:
    """Shares owned going into the ex-date, or None when purchase dates are unknown."""
    if not (h.lots and h.lots_complete):
        return h.quantity if h.first_buy and h.first_buy < ex.isoformat() else 0.0 if h.first_buy else None
    return sum(float(x["shares"]) * (-1 if x["type"] in ("SELL", "SOLD") else 1) for x in h.lots if not x.get("date") or x["date"] < ex.isoformat())


def summarize(holdings: list[Holding], per_share: dict[str, dict[str, float]], recorded: list[dict], flows: dict, usd_inr: float, today: date) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in dict.fromkeys(h.portfolio for h in holdings):
        hs = [h for h in holdings if h.portfolio == p]
        rec = [r for r in recorded if r["portfolio"] == p]
        through = max((r["date"] for r in rec), default=None)
        paid = [(r["date"], r["symbol"], r["amount"] - r["withheld"]) for r in rec]
        estimated: list[tuple[date, str, float]] = []
        pending = forward = 0.0
        undated = False
        for h in hs:
            mine = [r for r in rec if r["symbol"] == h.symbol.upper()]
            gross = sum(r["amount"] for r in mine)
            keep = (1 - sum(r["withheld"] for r in mine) / gross if gross else 1.0) / (usd_inr if h.currency == "INR" else 1.0)
            for ex_s, per in (interest_payments(h, today) or per_share.get(h.id, {})).items():
                ex = date.fromisoformat(ex_s)
                recent = ex > today - YEAR
                if recent:
                    forward += per * h.quantity * keep
                shares = _shares_before(h, ex)
                if shares is None:
                    if not recent:
                        continue
                    shares, undated = h.quantity, True
                pay = ex + timedelta(days=PAY_DAYS)
                if shares <= 0 or (through and (pay <= through or any(r["date"] >= ex for r in mine))):
                    continue
                if pay <= today:
                    estimated.append((pay, h.symbol.upper(), per * shares * keep))
                else:
                    pending += per * shares * keep
        got = paid + estimated
        if not got and not pending and not forward:
            continue
        with_div = []
        for h in hs:
            f = flows.get(h.key)
            # Payments on shares sold before today's lots were bought belong to an earlier position.
            with_div.append(f and ([*f[0], *((d, a) for d, s, a in got if s == h.symbol.upper() and (not h.first_buy or d.isoformat() > h.first_buy))], f[1]))
        out[p] = {
            "received": round(sum(a for _, _, a in got), 2), "withheld": round(sum(r["withheld"] for r in rec), 2),
            "since": None if undated else min((d for d, _, _ in got), default=today).isoformat(),
            "recorded": bool(rec), "estimated": round(sum(a for _, _, a in estimated), 2), "as_of": today.isoformat(),
            "pending": round(pending, 2), "forward": round(forward, 2), "xirr_pct": returns.summarize(with_div, today)["xirr_pct"],
        }
    if out:
        total = {k: round(sum(v[k] for v in out.values()), 2) for k in ("received", "withheld", "estimated", "pending", "forward")}
        out["All"] = {**total, "since": None, "recorded": any(v["recorded"] for v in out.values()), "as_of": today.isoformat(), "xirr_pct": None}
    return out
