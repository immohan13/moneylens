"""Stock indexes, gold and oil for the markets strip and the Markets tab. For information only: never part of your totals."""

import logging

import pandas as pd
import yfinance as yf

from . import prices

log = logging.getLogger(__name__)

# id, name, Yahoo symbol, group, unit
MARKETS = [
    ("sp500", "S&P 500", "^GSPC", "US", "points"),
    ("nasdaq", "Nasdaq", "^IXIC", "US", "points"),
    ("nifty", "Nifty 50", "^NSEI", "India", "points"),
    ("sensex", "Sensex", "^BSESN", "India", "points"),
    ("gold", "Gold", "GC=F", "Commodities", "ounce"),
    ("brent", "Brent oil", "BZ=F", "Commodities", "barrel"),
    ("wti", "WTI oil", "CL=F", "Commodities", "barrel"),
]
GRAMS_PER_OUNCE = 31.1034768
TIMEZONES = {"US": "America/New_York", "India": "Asia/Kolkata", "Commodities": "America/New_York"}


def _intraday(bars: pd.DataFrame | None, timezone: str, q: dict) -> dict | None:
    """The latest session in 5-minute steps, in the exchange's own time, ending at the price shown. None if there's no data for it."""
    if bars is None:
        return None
    bars = bars.dropna()
    bars = bars[bars.index.tz_convert(timezone).strftime("%Y-%m-%d") == q["as_of"]]
    # A big gap to the price shown means these belong to something else, such as another month's contract.
    if len(bars) < 3 or abs(bars["Close"].iloc[-1] / q["price"] - 1) > 0.02:
        return None
    start = bars.index.tz_convert(timezone)
    ends = (start + pd.Timedelta(minutes=5)).strftime("%H:%M")
    values = [float(bars["Open"].iloc[0]), *(float(v) for v in bars["Close"].iloc[:-1]), float(q["price"])]
    # A bar that ends at midnight still belongs to this day.
    return {"times": [start[0].strftime("%H:%M"), *("23:59" if t == "00:00" else t for t in ends)], "values": [round(v, 2) for v in values]}


def _bars(symbols: list[str]) -> dict[str, pd.DataFrame]:
    try:
        df = yf.download(symbols, period="5d", interval="5m", auto_adjust=False, progress=False, threads=True)
        return {s: pd.DataFrame({"Open": df["Open"][s], "Close": df["Close"][s]}) for s in symbols if s in df["Close"]}
    except Exception as e:  # noqa: BLE001
        log.warning("markets: no prices within the day: %s", e)
        return {}


def _summary(s: pd.Series, q: dict) -> dict:
    """Numbers and chart points for one market, from its daily closes and its latest quote."""
    day = pd.Timestamp(q["as_of"])
    s = s[s.index < day].copy()
    s.loc[day] = q["price"]
    year = s[s.index >= day - pd.DateOffset(years=1)]
    older = s[s.index < day - pd.DateOffset(years=1, days=7)]
    weekly = older[~older.index.to_period("W").duplicated(keep="last")]
    points = pd.concat([weekly, s[s.index >= day - pd.DateOffset(years=1, days=7)]])
    return {
        "price": round(float(q["price"]), 2),
        "prev_close": round(float(q["prev_close"]), 2),
        "day_pct": prices._pct(q["price"], q["prev_close"]),
        "ytd_pct": prices._ytd(s),
        "high_52w": round(float(year.max()), 2),
        "low_52w": round(float(year.min()), 2),
        "as_of": q["as_of"],
        # Daily for the last year, weekly before that.
        "dates": [d.strftime("%Y-%m-%d") for d in points.index],
        "values": [round(float(v), 2) for v in points],
    }


def build(held: dict[str, dict], usd_inr: float, previous: list[dict]) -> tuple[list[dict], list[str]]:
    """(markets, warnings). `held` has the quotes already used for your holdings, by Yahoo symbol, so gold can't differ
    between tabs. `previous` is the last refresh's result, used for a market that can't be updated now."""
    symbols = [m[2] for m in MARKETS]
    try:
        close = yf.download(symbols, period="5y", interval="1d", auto_adjust=False, progress=False, threads=True)["Close"]
        live = prices.live_quotes(symbols)
        series = {s: close[s].dropna() for s in symbols if s in close}
        contract = prices.contracts_behind(series)
        # Within the day, Yahoo's front-month symbols can already follow the next contract.
        traded = {s: contract[s][0] if s in contract else s for s in symbols}
        bars = _bars(sorted(traded.values()))
    except Exception as e:  # noqa: BLE001
        log.warning("markets: %s", e)
        series, live, contract, traded, bars = {}, {}, {}, {}, {}

    before, out, stale = {m["id"]: m for m in previous}, [], []
    for mid, name, symbol, group, unit in MARKETS:
        try:
            q = held.get(symbol) or prices.latest(symbol, series.get(symbol), live.get(symbol), contract.get(symbol))
            if not q or symbol not in series:
                raise ValueError("no price")
            m = {"id": mid, "name": name, "group": group, "unit": unit, **_summary(series[symbol], q), "intraday": _intraday(bars.get(traded[symbol]), TIMEZONES[group], q)}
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
