"""The dollar in rupees, stock indexes, gold and oil for the markets strip and the Markets tab. For information only: never part of your totals."""

import logging

import pandas as pd
import yfinance as yf

from . import prices
from .ranges import session

log = logging.getLogger(__name__)

# id, name, Yahoo symbol, group, unit
MARKETS = [
    ("usdinr", "USD/INR", "INR=X", "Currency", "rupees"),
    ("sp500", "S&P 500", "^GSPC", "US", "points"),
    ("nasdaq", "Nasdaq", "^IXIC", "US", "points"),
    ("nifty", "Nifty 50", "^NSEI", "India", "points"),
    ("sensex", "Sensex", "^BSESN", "India", "points"),
    ("gold", "Gold", "GC=F", "Commodities", "ounce"),
    ("brent", "Brent oil", "BZ=F", "Commodities", "barrel"),
    ("wti", "WTI oil", "CL=F", "Commodities", "barrel"),
]
GRAMS_PER_OUNCE = 31.1034768
TIMEZONES = {"Currency": "Europe/London", "US": "America/New_York", "India": "Asia/Kolkata", "Commodities": "America/New_York"}


def _intraday(bars: pd.DataFrame | None, timezone: str, q: dict, digits: int = 2) -> dict | None:
    """The latest session in the exchange's own time, for the 1-day chart."""
    s = session(bars, timezone, q)
    if s is None:
        return None
    times = s.index.tz_convert(timezone).strftime("%H:%M")
    # A step that ends at midnight still belongs to this day.
    return {"times": [times[0], *("23:59" if t == "00:00" else t for t in times[1:])], "values": [round(v, digits) for v in s]}


def _summary(s: pd.Series, q: dict, digits: int = 2) -> dict:
    """Numbers and chart points for one market, from its daily closes and its latest quote."""
    day = pd.Timestamp(q["as_of"])
    s = s[s.index < day].copy()
    s.loc[day] = q["price"]
    year = s[s.index >= day - pd.DateOffset(years=1)]
    older = s[s.index < day - pd.DateOffset(years=1, days=7)]
    recent = older.index >= day - pd.DateOffset(years=5, days=7)
    weekly, monthly = older[recent], older[~recent]
    weekly = weekly[~weekly.index.to_period("W").duplicated(keep="last")]
    monthly = monthly[~monthly.index.to_period("M").duplicated(keep="last")]
    points = pd.concat([monthly, weekly, s[s.index >= day - pd.DateOffset(years=1, days=7)]])
    return {
        "price": round(float(q["price"]), digits),
        "prev_close": round(float(q["prev_close"]), digits),
        "day_pct": prices._pct(q["price"], q["prev_close"]),
        "ytd_pct": prices._ytd(s),
        "high_52w": round(float(year.max()), digits),
        "low_52w": round(float(year.min()), digits),
        "as_of": q["as_of"],
        # Daily for the last year, weekly for five, monthly before that.
        "dates": [d.strftime("%Y-%m-%d") for d in points.index],
        "values": [round(float(v), digits) for v in points],
    }


def year_change(m: dict) -> float | None:
    """Change over a year as its chart shows it: from the last price on or before the same day a year ago."""
    start = (pd.Timestamp(m["as_of"]) - pd.DateOffset(years=1)).strftime("%Y-%m-%d")
    before = [v for d, v in zip(m["dates"], m["values"]) if d <= start]
    return prices._pct(m["price"], before[-1]) if before else None


def build(held: dict[str, dict], usd_inr: float, previous: list[dict]) -> tuple[list[dict], list[str]]:
    """(markets, warnings). `held` has the quotes already used for your holdings, by Yahoo symbol, so gold can't differ
    between tabs. `previous` is the last refresh's result, used for a market that can't be updated now."""
    symbols = [m[2] for m in MARKETS]
    try:
        close = yf.download(symbols, period="max", interval="1d", auto_adjust=False, progress=False, threads=True)["Close"]
        live = prices.live_quotes(symbols)
        series = {s: close[s].dropna() for s in symbols if s in close}
        if "INR=X" in series:
            series["INR=X"] = prices.clean_rates(series["INR=X"])
        contract = prices.contracts_behind(series)
        # Within the day, Yahoo's front-month symbols can already follow the next contract.
        traded = {s: contract[s][0] if s in contract else s for s in symbols}
        bars = prices.intraday(sorted(traded.values()))
    except Exception as e:  # noqa: BLE001
        log.warning("markets: %s", e)
        series, live, contract, traded, bars = {}, {}, {}, {}, {}

    before, out, stale = {m["id"]: m for m in previous}, [], []
    for mid, name, symbol, group, unit in MARKETS:
        try:
            q = held.get(symbol) or prices.latest(symbol, series.get(symbol), live.get(symbol), contract.get(symbol))
            if not q or symbol not in series:
                raise ValueError("no price")
            digits = 4 if group == "Currency" else 2
            m = {"id": mid, "name": name, "group": group, "unit": unit, **_summary(series[symbol], q, digits), "intraday": _intraday(bars.get(traded[symbol]), TIMEZONES[group], q, digits)}
        except Exception as e:  # noqa: BLE001
            log.warning("markets: %s: %s", name, e)
            stale.append(name)
            if mid not in before:
                continue
            m = before[mid]
        if mid == "gold":
            m = {**m, "inr_10g": round(m["price"] / GRAMS_PER_OUNCE * 10 * usd_inr)}
        out.append(m)
    return out, [f"Markets: couldn't update {', '.join(stale)}. Any price shown is from the date next to it."] if stale else []
