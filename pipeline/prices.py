import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from . import bse, nse
from .holdings import Holding

log = logging.getLogger(__name__)

DEFAULT_INR = 92.0  # only if no exchange rate can be found
# Weekly USD/INR closes from the last fetch_quotes call (date -> rate).
FX_HISTORY: dict[str, float] = {}
# USD/INR change vs the previous daily close and vs a year ago, from the same call.
FX_CHANGE: dict[str, float | None] = {}
# The USD/INR quote itself, from the same call.
FX_QUOTE: dict = {}


def clean_rates(s: pd.Series) -> pd.Series:
    """Exchange rates without the source's odd wrong day: one that is over 4% away from the days around it."""
    s = s.dropna()
    wrong = (s / s.rolling(11, center=True, min_periods=1).median() - 1).abs() > 0.04
    wrong.iloc[-1:] = False  # today's has no days after it to compare with
    return s[~wrong]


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


def _live_quote(symbol: str) -> dict | None:
    """Latest trade and the close before it: {date, price, prev_close}."""
    try:
        t = yf.Ticker(symbol)
        t.history(period="1d", auto_adjust=False)
        m = t.get_history_metadata()
        price, prev, when = m.get("regularMarketPrice"), m.get("chartPreviousClose"), m.get("regularMarketTime")
        if not (price and prev and when):
            return None
        when = pd.Timestamp(when, unit="s", tz="UTC") if isinstance(when, (int, float)) else pd.Timestamp(when)
        return {"date": when.tz_convert(m["exchangeTimezoneName"]).strftime("%Y-%m-%d"), "price": float(price), "prev_close": float(prev)}
    except Exception:  # noqa: BLE001
        return None


def live_quotes(symbols: list[str]) -> dict[str, dict]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        return {s: q for s, q in zip(symbols, pool.map(_live_quote, symbols)) if q}


def _with_live(s: pd.Series | None, live: dict | None) -> dict | None:
    """Quote from daily closes, brought up to the latest trade.

    Yahoo's daily list can miss a finished session for hours (India's, during the US day). Without this, the session
    before it would be shown as today's price and day change.
    """
    s = pd.Series(dtype=float, index=pd.DatetimeIndex([])) if s is None else s.dropna()
    if not live or (len(s) and live["date"] < s.index[-1].strftime("%Y-%m-%d")):
        return _quote_from_series(s)
    day = pd.Timestamp(live["date"])
    before = s[s.index < day]
    prev = live["prev_close"]
    # The quote's own previous close becomes today's close some time after futures settle, so prefer the daily list
    # when it has the weekday before. If it doesn't (a holiday, or another missing session), the quote knows better.
    if len(before) and (before.index[-1] == day - pd.offsets.BDay(1) or prev == live["price"]):
        prev = float(before.iloc[-1])
    s = s.copy()
    s.loc[day] = live["price"]
    return {**_quote_from_series(s), "prev_close": prev}


# Exchange suffix of the individual contracts behind Yahoo's front-month futures symbols.
FUTURES = {"GC=F": "CMX", "SI=F": "CMX", "PL=F": "NYM", "CL=F": "NYM", "BZ=F": "NYM"}
MONTH_CODES = "FGHJKMNQUVXZ"


def _contracts(symbol: str, day: pd.Timestamp) -> list[str]:
    """The contracts a front-month price on `day` could belong to, e.g. CL=F in December 2026: CLZ26.NYM, CLF27.NYM, ..."""
    months = [day.to_period("M") + i for i in range(5)]
    return [f"{symbol.removesuffix('=F')}{MONTH_CODES[m.month - 1]}{m.year % 100:02d}.{FUTURES[symbol]}" for m in months]


def contracts_behind(series: dict[str, pd.Series]) -> dict[str, tuple[str, float]]:
    """The very contract each futures price belongs to, and that contract's previous close.

    A front-month series switches to the next contract every month or two, and the two can differ by several percent.
    Across a switch, its own previous close would show that gap as a price move that never happened.
    """
    series = {s: c.dropna() for s, c in series.items() if s in FUTURES and len(c.dropna()) > 1}
    names = {s: _contracts(s, c.index[-1]) for s, c in series.items()}
    if not names:
        return {}
    try:
        close = yf.download(sorted({n for ns in names.values() for n in ns}), period="1mo", interval="1d", auto_adjust=False, progress=False, threads=True)["Close"]
    except Exception as e:  # noqa: BLE001
        log.warning("futures contracts: %s", e)
        return {}
    out = {}
    for s, c in series.items():
        day, before = c.index[-1], c.index[-2]
        if not {day, before} <= set(close.index):
            continue
        # The nearest price, not an equal one: while it trades, it moves between this download and the one before.
        gaps = {n: abs(close[n][day] / c.iloc[-1] - 1) for n in names[s] if n in close and close[n][day] > 0 and close[n][before] > 0}
        nearest = min(gaps, key=gaps.get, default=None)
        if nearest and gaps[nearest] < 0.005:
            out[s] = (nearest, float(close[nearest][before]))
    return out


def latest(symbol: str, s: pd.Series | None, live: dict | None, contract: tuple[str, float] | None = None) -> dict | None:
    """Latest quote of a stock, index or futures symbol from its daily closes and live quote."""
    if symbol in FUTURES and s is not None and len(s.dropna()):
        # The live quote can already be for the next contract, so it's only used for a session the daily list lacks.
        if not live or live["date"] <= s.dropna().index[-1].strftime("%Y-%m-%d"):
            q = _quote_from_series(s)
            return {**q, "prev_close": contract[1], "contract": contract[0]} if contract else q
    return _with_live(s, live)


def settle_day_changes(quotes: dict[str, dict], markets: dict[str, str], known: dict[str, str] | None = None) -> None:
    """Count a day change only for prices from their market's latest session.

    Funds are priced hours after the close, some stocks don't trade every day and some prices are typed in. Their last
    change belongs to an earlier day, so until a new price arrives their change for the latest day is zero.
    """
    latest = dict(known or {})  # sessions known to have happened even if no price here is from them
    for hid, q in quotes.items():
        if q.get("as_of") and q["source"] != "manual":
            latest[markets[hid]] = max(latest.get(markets[hid], ""), q["as_of"])
    for hid, q in quotes.items():
        q["late"] = bool(q.get("as_of")) and q["as_of"] < latest.get(markets[hid], "")
        if q["late"]:
            q["prev_close"] = q["price"]


def join_demergers(close: pd.DataFrame, holdings: list[Holding]) -> pd.DataFrame:
    """Scale prices from before a demerger so they join up with the ones after it.

    The drop on that day isn't a loss: the value moved into new shares, which are holdings of their own.
    """
    close = close.copy()
    for symbol, day in {h.yf_symbol: h.demerged for h in holdings if h.demerged and h.yf_symbol in close}.items():
        s = close[symbol].dropna()
        before, after = s[s.index < day], s[s.index >= day]
        if len(before) and len(after):
            close[symbol] = close[symbol].astype(float).where(close.index >= day, close[symbol] * float(after.iloc[0]) / float(before.iloc[-1]))
    return close


def intraday(symbols: list[str]) -> dict[str, pd.DataFrame]:
    """5-minute opens, closes and volumes of the last few sessions, by symbol, in UTC."""
    if not symbols:
        return {}
    try:
        df = yf.download(symbols, period="5d", interval="5m", auto_adjust=False, progress=False, threads=True)
        df.index = df.index.tz_convert("UTC")  # it comes in the first symbol's own time zone
        return {s: pd.DataFrame({k: df[k][s] for k in ("Open", "Close", "Volume")}).dropna(subset=["Open", "Close"]) for s in symbols if s in df["Close"]}
    except Exception as e:  # noqa: BLE001
        log.warning("no prices within the day: %s", e)
        return {}


def _completed_days(s: pd.Series) -> pd.Series:
    """Drop today's bar until the US market has closed: funds are priced once a day, after the close."""
    now = datetime.now(ZoneInfo("America/New_York"))
    return s if now.hour >= 16 else s[s.index.strftime("%Y-%m-%d") < now.strftime("%Y-%m-%d")]


def _extend(adjusted: pd.Series, close: pd.Series, live: dict | None) -> pd.Series:
    """A benchmark's daily series with its latest session added from the live quote when the daily list lacks it."""
    adjusted, close = adjusted.dropna(), close.dropna()
    if not live or not len(adjusted) or not len(close) or live["date"] <= adjusted.index[-1].strftime("%Y-%m-%d"):
        return adjusted
    if abs(live["price"] - float(close.iloc[-1])) < 0.005:
        return adjusted  # a mutual fund's quote carries this morning's date but still last evening's price
    adjusted = adjusted.copy()
    adjusted.loc[pd.Timestamp(live["date"])] = float(adjusted.iloc[-1]) * live["price"] / float(close.iloc[-1])
    return adjusted


def known_prices(holdings: list[Holding], fund: Holding) -> dict[str, float]:
    """A fund's real prices on the days it was bought."""
    return {l["date"]: float(l["price"]) for o in holdings if o.id == fund.id for l in o.lots if l.get("date") and l.get("price")}


def track_proxy(proxy: pd.Series, known: dict[str, float], price: float, price_date: str | None) -> dict | None:
    """Quote of a fund with no public feed, estimated by `track_series`."""
    s = track_series(proxy, known, price, price_date)
    q = _quote_from_series(s) if s is not None else None
    if q and not price_date:
        q.pop("prev_close")
    return q


def track_series(proxy: pd.Series, known: dict[str, float], price: float, price_date: str | None) -> pd.Series | None:
    """Estimate daily prices of a fund with no public feed from a benchmark that moves like it.

    `known` holds the fund's real prices on contribution days. The result passes through those and through
    `price` on `price_date`; the benchmark only fills the days between and after. Without a `price_date` the
    entered price is taken as current.
    """
    s = _completed_days(proxy.dropna())
    if len(s) < 2:
        return None
    anchors = {**known, (price_date or s.index[-1].strftime("%Y-%m-%d")): price}
    ratios: dict[pd.Timestamp, float] = {}
    for d, p in sorted(anchors.items()):
        i = s.index.searchsorted(pd.Timestamp(d), side="right") - 1
        if i >= 0:
            ratios[s.index[i]] = p / float(s.iloc[i])
    if not ratios:
        return None
    ratio = pd.Series(ratios).reindex(s.index).interpolate(method="time", limit_direction="both")
    return s * ratio


def fetch_quotes(holdings: list[Holding]) -> tuple[dict[str, dict], float]:
    """Return ({holding.id: quote}, usd_inr)."""
    # NSE takes the longest, so it answers while the others are read.
    with ThreadPoolExecutor(max_workers=1) as pool:
        asked = pool.submit(nse.quotes, sorted({h.symbol for h in holdings if h.exchange == "NSE"}))
        return _fetch_quotes(holdings, asked.result)


def _fetch_quotes(holdings: list[Holding], nse_quotes) -> tuple[dict[str, dict], float]:
    symbols = sorted({h.yf_symbol for h in holdings if h.yf_symbol} | {h.proxy for h in holdings if h.proxy} | {"INR=X"})
    df = yf.download(symbols, period="1y", interval="1d", auto_adjust=False, progress=False, threads=True)
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]].rename(columns={"Close": symbols[0]})

    close = join_demergers(close, holdings)

    # Total return for benchmarks: a fund that reinvests its dividends doesn't drop on ex-dates.
    adjusted = df["Adj Close"] if isinstance(df.columns, pd.MultiIndex) and "Adj Close" in df.columns.get_level_values(0) else close

    usd_inr = None
    FX_HISTORY.clear()
    FX_CHANGE.clear()
    FX_QUOTE.clear()
    if "INR=X" in close and close["INR=X"].dropna().size:
        usd_inr = float(close["INR=X"].dropna().iloc[-1])
        FX_HISTORY.update(_weekly(close["INR=X"].dropna()))
        fx = _quote_from_series(close["INR=X"])
        if fx:
            FX_QUOTE.update(fx)
            FX_CHANGE.update(day_pct=_pct(fx["price"], fx["prev_close"]), year_pct=fx["change_1y_pct"])

    quotes: dict[str, dict] = {}
    live = live_quotes(sorted({s for h in holdings for s in (h.yf_symbol, h.proxy) if s}))
    on_nse = nse_quotes()
    sessions = [q["date"] for s, q in live.items() if s.endswith((".NS", ".BO"))] + [q["date"] for q in on_nse.values()]
    newest_in = max([*sessions, _bse_session(holdings)])
    contract = contracts_behind({h.yf_symbol: close[h.yf_symbol] for h in holdings if h.yf_symbol in FUTURES and h.yf_symbol in close})
    for h in holdings:
        exchange = on_nse.get(h.symbol) if h.exchange == "NSE" else None
        if h.manual_price is not None and not h.yf_symbol and exchange and exchange["date"] >= (h.manual_price_date or ""):
            # Gold bonds and the like: not on Yahoo, but traded on NSE. The typed-in price is only a fallback.
            quotes[h.id] = _from_exchange(exchange)
            continue
        if h.manual_price is not None and not h.yf_symbol:
            quotes[h.id] = {"price": h.manual_price, "prev_close": h.manual_prev_close or h.manual_price, "as_of": h.manual_price_date, "spark": [], "source": "manual"}
            if h.proxy and h.proxy in adjusted:
                tracked = track_proxy(_extend(adjusted[h.proxy], close[h.proxy], live.get(h.proxy)), known_prices(holdings, h), h.manual_price, h.manual_price_date)
                if tracked:
                    quotes[h.id].update(tracked, change_1y_proxy=h.proxy, source="manual")
            continue
        q = latest(h.yf_symbol, close[h.yf_symbol] if h.yf_symbol in close else None, live.get(h.yf_symbol), contract.get(h.yf_symbol))
        if exchange and q and exchange["date"] == q["as_of"] and abs(exchange["price"] / q["price"] - 1) > MISMATCH:
            q["mismatch"] = q["price"]  # the exchange's own price wins; `behind` reports it
        if exchange and (q is None or q["as_of"] < exchange["date"] or "mismatch" in q):
            q = {**(q or {}), **_from_exchange(exchange), "spark": (q or {}).get("spark", [])}
        if h.market == "IN" and (q is None or q["as_of"] < newest_in):
            b = _bse_quote(h)
            if b and (q is None or (b["as_of"] or "") > q["as_of"]):
                q = {**(q or {}), **b, "spark": (q or b)["spark"]}
        if q is None:
            log.warning("no price for %s (%s)", h.symbol, h.yf_symbol)
            continue
        q["source"] = q.get("source", "yahoo")
        quotes[h.id] = q
    settle_day_changes(quotes, {h.id: h.hours for h in holdings}, {"IN": newest_in})
    return quotes, usd_inr or DEFAULT_INR


# NSE reports the last trade and Yahoo the official close, which differ by up to about 1%. More than this is a wrong price.
MISMATCH = 0.03


def _from_exchange(x: dict) -> dict:
    return {"price": x["price"], "prev_close": x["prev_close"], "as_of": x["date"], "spark": [], "source": "nse"}


def _bse_session(holdings: list[Holding]) -> str:
    """India's latest session according to BSE, so a gap in Yahoo's data can't go unnoticed. Empty if BSE doesn't answer."""
    for h in [h for h in holdings if h.market == "IN" and h.asset_type == "equity"][:3]:
        q = _bse_quote(h)
        if q and q["as_of"]:
            return q["as_of"]
    return ""


def fill_from_last_time(quotes: dict[str, dict], holdings: list[Holding], load) -> list[str]:
    """Use the last known price for a holding no source answered for, so it can't drop out of your total. Returns warnings.

    `load(holding id)` gives the quote saved by the previous refresh, or None.
    """
    out = []
    for h in {h.id: h for h in holdings}.values():
        if h.id in quotes:
            continue
        old = load(h.id)
        if old and old.get("price"):
            quotes[h.id] = {**old, "prev_close": old["price"], "late": True, "spark": old.get("spark") or []}
            out.append(f"{h.symbol}: no source has a price right now. Showing the last one, {old['price']:,.2f}{' from ' + old['as_of'] if old.get('as_of') else ''}.")
        else:
            out.append(f"{h.symbol}: no price found, so it isn't counted in your totals.")
    return out


def behind(quotes: dict[str, dict], holdings: list[Holding]) -> list[str]:
    """Warnings for the dashboard: prices older than their market's latest session, and prices two sources disagree on."""
    names = {h.id: h.symbol for h in holdings}
    out = [f"{names[i]}: Yahoo says {q['mismatch']:,.2f} but NSE says {q['price']:,.2f}. Showing NSE's." for i, q in quotes.items() if "mismatch" in q]
    for market, label in (("US", "US"), ("IN", "India")):
        listed = {h.id for h in holdings if h.market == market and h.manual_price is None and h.id in quotes}
        old = [i for i in listed if quotes[i]["late"]]
        if len(old) > max(3, 0.1 * len(listed)):
            day = max(quotes[i]["as_of"] for i in old)
            out.append(f"{len(old)} of {len(listed)} {label} prices are still from {day}. They're left out of today's change; refresh again later.")
    return out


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
    try:
        as_of = datetime.strptime(data["Header"]["Ason"].split("|")[0].strip(), "%d %b %y").strftime("%Y-%m-%d")
    except (KeyError, ValueError, AttributeError):
        as_of = None
    return {"price": price, "prev_close": prev, "as_of": as_of, "spark": [], "source": "bse"}
