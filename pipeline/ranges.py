"""Chart data for 1 day, 1 month, 5 years and the longest useful period, next to the 1-year charts of history.py.

Like those, value charts show what the shares held today were worth, not account history. Every range ends at the value
on the dashboard, and the 1-day chart starts at that value less today's change.
"""

import logging

import pandas as pd
import yfinance as yf

from . import prices
from .history import balance_history
from .holdings import Holding

log = logging.getLogger(__name__)

TIMEZONES = {"US": "America/New_York", "IN": "Asia/Kolkata"}


def _daily(holdings: list[Holding], quotes: dict[str, dict], close: pd.DataFrame, adjusted: pd.DataFrame) -> dict[str, pd.Series]:
    """{holding id: daily prices, as far back as they go, ending at the dashboard's price}."""
    out = {}
    for h in holdings:
        q = quotes.get(h.id)
        if h.id in out or not q or not q.get("as_of"):
            continue
        if h.yf_symbol:
            s = close[h.yf_symbol].dropna() if h.yf_symbol in close else None
        elif h.proxy and h.proxy in adjusted:
            s = prices.track_series(adjusted[h.proxy], prices.known_prices(holdings, h), h.manual_price, h.manual_price_date)
        else:
            s = None
        if s is None or s.empty:
            continue
        day = pd.Timestamp(q["as_of"])
        s = s[s.index < day].copy()
        s.loc[day] = q["price"]
        out[h.id] = s
    return out


def _last_of_each(index: pd.DatetimeIndex, period: str, start: pd.Timestamp) -> pd.DatetimeIndex:
    index = index[index >= start]
    return index[~index.to_period(period).duplicated(keep="last")].union(index[:1])


def _on_or_before(index: pd.DatetimeIndex, day: pd.Timestamp) -> pd.Timestamp:
    return index[max(0, index.searchsorted(day, side="right") - 1)]


def long_ranges(holdings: list[Holding], quotes: dict[str, dict], close: pd.DataFrame, adjusted: pd.DataFrame, current_usd: dict[str, float]) -> tuple[dict, dict, dict]:
    """(value, balance, coverage) per tab for 1M, 5Y and Max. Coverage is the share of today's value that already had a
    price when the range starts; the rest is held at its first price."""
    daily = _daily(holdings, quotes, close, adjusted)
    if not daily:
        return {}, {}, {}
    table = pd.DataFrame(daily).sort_index()
    first = {i: s.index[0] for i, s in daily.items()}
    table = table.ffill().bfill()
    index, today = table.index, table.index[-1]
    fx = prices.clean_rates(close["INR=X"]) if "INR=X" in close else pd.Series(dtype=float)
    fx = fx.reindex(fx.index.union(index)).ffill().bfill().reindex(index) if len(fx) else pd.Series(prices.DEFAULT_INR, index=index)

    value, coverage = {}, {}
    for tab in ["All", *dict.fromkeys(h.portfolio for h in holdings)]:
        mine = [h for h in holdings if tab in ("All", h.portfolio)]
        worth = {h.key: current_usd.get(h.key) or 0.0 for h in mine}
        total = sum(worth.values())
        listed = sorted((first[h.id], worth[h.key]) for h in mine if h.id in first)
        if not listed or not total:
            continue
        series = sum(
            table[h.id] * h.quantity / (fx if h.currency == "INR" else 1.0) if h.id in table else pd.Series(worth[h.key], index=index)
            for h in mine
        )
        series.iloc[-1] = total

        def covered(day: pd.Timestamp) -> float:
            return sum(w for d, w in listed if d <= day) / total

        # The longest range starts once half of today's value was listed. Before that it would mostly be a flat guess.
        longest = next((d for d, _ in listed if covered(d) >= 0.5), listed[0][0])
        rows = {
            "1M": index[index >= _on_or_before(index, today - pd.DateOffset(months=1))],
            "5Y": _last_of_each(index, "W", max(longest, _on_or_before(index, today - pd.DateOffset(years=5)))),
            "Max": _last_of_each(index, "M", longest),
        }
        value[tab] = {k: [{"date": d.strftime("%Y-%m-%d"), "value": round(float(series[d]), 2)} for d in ds] for k, ds in rows.items() if len(ds) > 3}
        coverage[tab] = {k: round(covered(rows[k][0] + pd.Timedelta(days=7)) * 100) for k in value[tab]}

    balance: dict[str, dict] = {}
    bought = [l["date"] for h in holdings for l in h.lots if l.get("date")]
    opened = pd.Timestamp(min(bought)) if bought else today
    for k, ds in {
        "1M": index[index >= _on_or_before(index, today - pd.DateOffset(months=1))],
        "5Y": _last_of_each(index, "W", _on_or_before(index, today - pd.DateOffset(years=5))),
        "Max": _last_of_each(index, "M", _on_or_before(index, opened)),
    }.items():
        hist = {i: {"hist": {d.strftime("%Y-%m-%d"): float(table[i][d]) for d in ds}} for i in daily}
        for tab, points in balance_history(holdings, hist).items():
            balance.setdefault(tab, {})[k] = points
    return value, balance, coverage


def session(bars: pd.DataFrame | None, timezone: str, q: dict) -> pd.Series | None:
    """5-minute prices of the day a quote is from: the opening price, then each step's close, ending at the quote's price.

    None if there are no such prices, or if they are far from the quote's (such as another month's futures contract).
    """
    if bars is None:
        return None
    bars = bars.dropna()
    bars = bars[bars.index.tz_convert(timezone).strftime("%Y-%m-%d") == q["as_of"]]
    if len(bars) < 3 or abs(bars["Close"].iloc[-1] / q["price"] - 1) > 0.02:
        return None
    times = bars.index[:1].append(bars.index + pd.Timedelta(minutes=5))
    return pd.Series([float(bars["Open"].iloc[0]), *(float(v) for v in bars["Close"].iloc[:-1]), float(q["price"])], index=times)


def one_day(holdings: list[Holding], quotes: dict[str, dict], bars: dict[str, pd.DataFrame], current_usd: dict[str, float]) -> dict[str, list[dict]]:
    """Value through each market's latest session, per tab. Markets that trade at different hours follow one another."""
    sessions = {}
    for h in holdings:
        q = quotes.get(h.id)
        if q and h.yf_symbol and h.id not in sessions and not q.get("late"):
            s = session(bars.get(q.get("contract") or h.yf_symbol), TIMEZONES[h.market], q)
            if s is not None:
                sessions[h.id] = s
    out = {}
    for tab in ["All", *dict.fromkeys(h.portfolio for h in holdings)]:
        mine = [h for h in holdings if tab in ("All", h.portfolio)]
        traded = [h for h in mine if h.id in sessions]
        if not traded:
            continue
        times = pd.DatetimeIndex(sorted(set().union(*(sessions[h.id].index for h in traded))))
        closes = {m: max(sessions[h.id].index[-1] for h in traded if h.hours == m) for m in {h.hours for h in traded}}
        total = pd.Series(0.0, index=times)
        for h in mine:
            q, now = quotes.get(h.id), current_usd.get(h.key) or 0.0
            if not q or not q.get("price"):
                continue
            before = now * (q.get("prev_close") or q["price"]) / q["price"]
            if h.id in sessions:
                s = sessions[h.id] / q["price"] * now
                s.iloc[0] = before if s.index[0] == times[0] else s.iloc[0]  # the chart starts at the previous close
                total += s.reindex(times).ffill().fillna(before)
            else:  # priced once a day, or no prices within it: the change arrives at its market's close
                total += pd.Series([now if t >= closes.get(h.hours, times[-1]) else before for t in times], index=times)
        out[tab] = [{"date": t.strftime("%Y-%m-%dT%H:%MZ"), "value": round(float(v), 2)} for t, v in total.items()]
    return out


def build(holdings: list[Holding], quotes: dict[str, dict], current_usd: dict[str, float]) -> tuple[dict, list[str]]:
    """({"value": {tab: {range: points}}, "balance": ..., "coverage": ...}, warnings)."""
    symbols = sorted({s for h in holdings for s in (h.yf_symbol or h.proxy,) if s} | {"INR=X"})
    out, warnings = {"value": {}, "balance": {}, "coverage": {}}, []
    try:
        df = yf.download(symbols, period="max", interval="1d", auto_adjust=False, progress=False, threads=True)
        close = prices.join_demergers(df["Close"], holdings)
        out["value"], out["balance"], out["coverage"] = long_ranges(holdings, quotes, close, df["Adj Close"], current_usd)
    except Exception as e:  # noqa: BLE001
        log.warning("charts: %s", e)
        warnings.append("Charts: only 1 year is available right now; the price history for longer periods couldn't be read.")
    bars = prices.intraday(sorted({quotes[h.id].get("contract") or h.yf_symbol for h in holdings if h.yf_symbol and h.id in quotes}))
    for tab, points in one_day(holdings, quotes, bars, current_usd).items():
        out["value"].setdefault(tab, {})["1D"] = points
    return out, warnings
