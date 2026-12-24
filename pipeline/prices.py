import logging

import pandas as pd
import yfinance as yf

from . import bse
from .holdings import Holding

log = logging.getLogger(__name__)

# Weekly USD/INR closes from the last fetch_quotes call (date -> rate).
FX_HISTORY: dict[str, float] = {}
# USD/INR change vs the previous daily close and vs a year ago, from the same call.
FX_CHANGE: dict[str, float | None] = {}


def _quote_from_series(s: pd.Series) -> dict | None:
    s = s.dropna()
    if s.empty:
        return None
    last_year = s.tail(252)
    spark = s.tail(90)
    step = max(1, len(spark) // 45)
    return {
        "price": float(s.iloc[-1]),
        # Yahoo keeps only the latest close for some small listings (e.g. NSE SME stocks); their day change shows as zero.
        "prev_close": float(s.iloc[-2] if len(s) > 1 else s.iloc[-1]),
        "as_of": s.index[-1].strftime("%Y-%m-%d"),
        "high_52w": float(last_year.max()),
        "low_52w": float(last_year.min()),
        "change_1m_pct": _pct(s.iloc[-1], s.iloc[-22]) if len(s) > 22 else None,
        "change_ytd_pct": _ytd(s),
        # Needs ~a full year of history; recently listed stocks get None rather than a partial-period figure.
        "change_1y_pct": _pct(s.iloc[-1], s.iloc[0]) if (s.index[-1] - s.index[0]).days >= 350 else None,
        "spark": [round(float(x), 4) for x in spark.iloc[::step]],
        "hist": _weekly(s),
    }


def _weekly(s: pd.Series) -> dict[str, float]:
    """Week-ending closes for the last year, keyed by ISO date (for the portfolio value chart)."""
    w = s.tail(260).resample("W-FRI").last().dropna()
    return {d.strftime("%Y-%m-%d"): round(float(v), 4) for d, v in w.items()}


def _pct(a: float, b: float) -> float | None:
    return float((a / b - 1) * 100) if b else None


def _ytd(s: pd.Series) -> float | None:
    this_year = s[s.index.year == s.index[-1].year]
    prior = s[s.index.year < s.index[-1].year]
    base = prior.iloc[-1] if len(prior) else (this_year.iloc[0] if len(this_year) else None)
    return _pct(s.iloc[-1], base) if base is not None else None


def fetch_quotes(holdings: list[Holding]) -> tuple[dict[str, dict], float]:
    """Return ({holding.id: quote}, usd_inr)."""
    symbols = sorted({h.yf_symbol for h in holdings if h.yf_symbol} | {h.proxy for h in holdings if h.proxy} | {"INR=X"})
    df = yf.download(symbols, period="1y", interval="1d", auto_adjust=False, progress=False, threads=True)
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]].rename(columns={"Close": symbols[0]})

    usd_inr = None
    FX_HISTORY.clear()
    FX_CHANGE.clear()
    if "INR=X" in close and close["INR=X"].dropna().size:
        usd_inr = float(close["INR=X"].dropna().iloc[-1])
        FX_HISTORY.update(_weekly(close["INR=X"].dropna()))
        fx = _quote_from_series(close["INR=X"])
        if fx:
            FX_CHANGE.update(day_pct=_pct(fx["price"], fx["prev_close"]), year_pct=fx["change_1y_pct"])

    quotes: dict[str, dict] = {}
    for h in holdings:
        if h.manual_price is not None and not h.yf_symbol:
            quotes[h.id] = {"price": h.manual_price, "prev_close": h.manual_prev_close or h.manual_price, "as_of": None, "spark": [], "source": "manual"}
            if h.proxy and h.proxy in close:
                pq = _quote_from_series(close[h.proxy])
                if pq and pq.get("change_1y_pct") is not None:
                    quotes[h.id].update(change_1y_pct=pq["change_1y_pct"], change_1y_proxy=h.proxy, proxy_hist=pq["hist"])
            continue
        q = _quote_from_series(close[h.yf_symbol]) if h.yf_symbol in close else None
        if q is None and h.market == "IN":
            q = _bse_quote(h)
        if q is None:
            log.warning("no price for %s (%s)", h.symbol, h.yf_symbol)
            continue
        q["source"] = q.get("source", "yahoo")
        quotes[h.id] = q
    return quotes, usd_inr or 92.0


def _bse_quote(h: Holding) -> dict | None:
    code = bse.resolve_code(h)
    if not code:
        return None
    data = bse.quote(code)
    if not data:
        return None
    try:
        price = float(data["CurrRate"]["LTP"].replace(",", ""))
        prev = float(data["Header"]["PrevClose"].replace(",", ""))
    except (KeyError, ValueError, AttributeError):
        return None
    return {"price": price, "prev_close": prev, "as_of": None, "spark": [], "source": "bse"}
