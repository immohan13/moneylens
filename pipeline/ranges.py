"""Chart data for every period from 1 day to the longest useful one, for each tab and each holding.

Value charts show what the shares held today were worth, not account history. Every range ends at the value
on the dashboard, and the 1-day chart starts at that value less today's change.
"""

import logging
from dataclasses import replace
from datetime import datetime

import pandas as pd
import yfinance as yf

from . import prices
from .history import balance_history, held_on
from .holdings import Holding

log = logging.getLogger(__name__)

TIMEZONES = {"US": "America/New_York", "IN": "Asia/Kolkata", "futures": "America/New_York"}
CLOSES = {"US": "16:00", "IN": "15:30"}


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


def _with_splits(h: Holding, splits: pd.Series | None) -> Holding:
    """Prices from the past are given in today's shares, so shares traded before a split are counted that way too."""
    splits = splits[splits > 0] if splits is not None else pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    lots = []
    for l in h.lots:
        shares, price, times = float(l["shares"]), float(l["price"]), float(splits[splits.index > pd.Timestamp(l["date"])].prod())
        lots.append({**l, "shares": shares * times, "price": price / times, "total": float(l.get("total") or shares * price)})
    return replace(h, lots=lots)


def _closed_prices(closed: list[Holding], close: pd.DataFrame, adjusted: pd.DataFrame, index: pd.DatetimeIndex) -> dict[str, pd.Series]:
    """Daily prices of what was sold, on the given days."""
    out = {}
    for h in closed:
        if h.id in out:
            continue
        if h.proxy and h.proxy in adjusted:
            s = prices.track_series(adjusted[h.proxy], prices.known_prices(closed, h), h.manual_price, h.manual_price_date)
        else:
            s = close[h.yf_symbol].dropna() if h.yf_symbol and h.yf_symbol in close else None
        if s is None or s.empty:  # no longer listed: a straight line between the prices it was traded at
            traded = pd.Series({pd.Timestamp(l["date"]): float(l.get("total") or 0) / float(l["shares"]) or float(l["price"]) for l in h.lots})
            s = traded.reindex(traded.index.union(index)).interpolate(method="time")
        out[h.id] = s.reindex(s.index.union(index)).ffill().bfill().reindex(index)
    return out


def _last_of_each(index: pd.DatetimeIndex, period: str, start: pd.Timestamp) -> pd.DatetimeIndex:
    index = index[index >= start]
    return index[~index.to_period(period).duplicated(keep="last")].union(index[:1])


def thin(s: pd.Series, day: pd.Timestamp) -> pd.Series:
    """Daily prices for the last year, weekly for five and monthly before that."""
    recent = s[s.index >= day - pd.DateOffset(years=1, days=7)]
    older = s[s.index < day - pd.DateOffset(years=1, days=7)]
    five = older.index >= day - pd.DateOffset(years=5, days=7)
    weekly, monthly = older[five], older[~five]
    return pd.concat([monthly[~monthly.index.to_period("M").duplicated(keep="last")], weekly[~weekly.index.to_period("W").duplicated(keep="last")], recent])


def until(hours: str, as_of: str, now: datetime | None = None) -> pd.Timestamp | None:
    """When the session a price is from ends, if it's still going on."""
    if hours not in CLOSES:
        return None
    zone = TIMEZONES[hours]
    now, close = pd.Timestamp(now) if now else pd.Timestamp.now(tz="UTC"), pd.Timestamp(f"{as_of} {CLOSES[hours]}", tz=zone)
    return close if now.tz_convert(zone).strftime("%Y-%m-%d") == as_of and now < close else None


def _on_or_before(index: pd.DatetimeIndex, day: pd.Timestamp) -> pd.Timestamp:
    return index[max(0, index.searchsorted(day, side="right") - 1)]


def _rates(close: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
    """USD/INR on each of the days."""
    fx = prices.clean_rates(close["INR=X"]) if "INR=X" in close else pd.Series(dtype=float)
    return fx.reindex(fx.index.union(index)).ffill().bfill().reindex(index) if len(fx) else pd.Series(prices.DEFAULT_INR, index=index)


def long_ranges(holdings: list[Holding], daily: dict[str, pd.Series], close: pd.DataFrame, current_usd: dict[str, float], closed: list[Holding] = (), adjusted: pd.DataFrame | None = None) -> tuple[dict, dict, dict]:
    """(value, balance, coverage) per tab for 1M, 1Y, 5Y and MAX. Coverage is the share of today's value that already had a
    price when the range starts; the rest is held at its first price."""
    if not daily:
        return {}, {}, {}
    table = pd.DataFrame(daily).sort_index()
    first = {i: s.index[0] for i, s in daily.items()}
    table = table.ffill().bfill()
    index, today = table.index, table.index[-1]
    fx = _rates(close, index)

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
            "1Y": index[index >= _on_or_before(index, today - pd.DateOffset(years=1))],
            "5Y": _last_of_each(index, "W", max(longest, _on_or_before(index, today - pd.DateOffset(years=5)))),
            "MAX": _last_of_each(index, "M", longest),
        }
        value[tab] = {k: [{"date": d.strftime("%Y-%m-%d"), "value": round(float(series[d]), 2)} for d in ds] for k, ds in rows.items() if len(ds) > 3}
        coverage[tab] = {k: round(covered(rows[k][0] + pd.Timedelta(days=7)) * 100) for k in value[tab]}

    balance: dict[str, dict] = {}
    past = _closed_prices(closed, close, adjusted if adjusted is not None else close, index)
    held_prices = {**past, **{i: table[i] for i in daily}}
    bought = [l["date"] for h in [*holdings, *closed] for l in h.lots if l.get("date")]
    opened = pd.Timestamp(min(bought)) if bought else today
    for k, ds in {
        "5D": index[-6:],
        "1M": index[index >= _on_or_before(index, today - pd.DateOffset(months=1))],
        "1Y": index[index >= _on_or_before(index, today - pd.DateOffset(years=1))],
        "5Y": _last_of_each(index, "W", _on_or_before(index, today - pd.DateOffset(years=5))),
        "MAX": _last_of_each(index, "M", _on_or_before(index, opened)),
    }.items():
        hist = {i: {"hist": {d.strftime("%Y-%m-%d"): float(s[d]) for d in ds}} for i, s in held_prices.items()}
        for tab, points in balance_history([*holdings, *closed], hist).items():
            balance.setdefault(tab, {})[k] = points
    return value, balance, coverage


def session(bars: pd.DataFrame | None, timezone: str, q: dict, hours: str = "") -> pd.Series | None:
    """5-minute prices of the day a quote is from: the opening price, then each step's close, ending at the quote's price.

    None if there are no such prices, or if they are far from the quote's (such as another month's futures contract).
    """
    if bars is None:
        return None
    day = pd.Timestamp(q["as_of"], tz=timezone)
    # A futures trading day starts at 6 PM the evening before.
    bars = bars[(bars.index >= day - pd.Timedelta(hours=6 if hours == "futures" else 0)) & (bars.index < day + pd.DateOffset(days=1))]
    if len(bars) < 3 or abs(bars["Close"].iloc[-1] / q["price"] - 1) > 0.02:
        return None
    times = bars.index[:1].append(bars.index + pd.Timedelta(minutes=5))
    return pd.Series([float(bars["Open"].iloc[0]), *(float(v) for v in bars["Close"].iloc[:-1]), float(q["price"])], index=times)


def several_days(bars: pd.DataFrame | None, timezone: str, q: dict, days: int = 5) -> pd.DataFrame | None:
    """Prices (and volume) every 15 minutes over the last few trading days up to the quote's, ending at its price."""
    if bars is None:
        return None
    local = bars.index.tz_convert(timezone)
    bars = bars[local.strftime("%Y-%m-%d") <= q["as_of"]]
    if len(bars) < 3 or abs(bars["Close"].iloc[-1] / q["price"] - 1) > 0.02:
        return None
    dates = pd.Series(bars.index.tz_convert(timezone).strftime("%Y-%m-%d"), index=bars.index)
    bars = bars[dates.isin(sorted(set(dates))[-days:])]
    out = bars.groupby(bars.index.floor("15min")).agg({"Open": "first", "Close": "last", "Volume": "sum"})
    out.index = out.index + pd.Timedelta(minutes=15)
    out.iloc[-1, out.columns.get_loc("Close")] = float(q["price"])
    return out


def _wall(times: pd.DatetimeIndex, timezone: str) -> list[str]:
    return list(times.tz_convert(timezone).strftime("%Y-%m-%dT%H:%M"))


def price_chart(s: pd.Series, volume: pd.Series | None, bars: pd.DataFrame | None, timezone: str, hours: str, q: dict, digits: int = 2) -> dict:
    """Everything one price chart needs. Times within a day are the exchange's own, without a zone."""
    points = thin(s, s.index[-1])
    out = {"dates": [d.strftime("%Y-%m-%d") for d in points.index], "values": [round(float(v), digits) for v in points], "intraday": None, "five": None}
    if volume is not None:
        year = points.index[points.index >= s.index[-1] - pd.DateOffset(years=1, days=7)]
        out["volumes"] = [0] * (len(points) - len(year)) + [int(v) for v in volume.reindex(year).fillna(0)]
    day, five = session(bars, timezone, q, hours), several_days(bars, timezone, q)
    if day is not None:
        out["intraday"] = {"times": _wall(day.index, timezone), "values": [round(v, digits) for v in day]}
        end = until(hours, q["as_of"])
        if end is not None:
            out["intraday"]["until"] = end.strftime("%Y-%m-%dT%H:%M")
        if volume is not None:
            out["intraday"]["volumes"] = [0, *(int(v) for v in bars["Volume"].reindex(day.index[1:] - pd.Timedelta(minutes=5)).fillna(0))]
    if five is not None:
        # From the close before the first of these days, so the change shown covers all of them.
        first = five.index[0] - pd.Timedelta(minutes=15)
        before = s[s.index < pd.Timestamp(first.tz_convert(timezone).date())]
        start = float(before.iloc[-1]) if len(before) else float(five["Open"].iloc[0])
        out["five"] = {"times": _wall(five.index.insert(0, first), timezone), "values": [round(float(v), digits) for v in (start, *five["Close"])]}
        if volume is not None:
            out["five"]["volumes"] = [0, *(int(v) for v in five["Volume"].fillna(0))]
    return out


def five_days(holdings: list[Holding], quotes: dict[str, dict], bars: dict[str, pd.DataFrame], daily: dict[str, pd.Series], close: pd.DataFrame, current_usd: dict[str, float], dated: set[str] = frozenset(), closed: list[Holding] = ()) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Value over the last five trading days, per tab, for tabs with something that traded through the day.

    First of today's shares; then, for the `dated` tabs, of the shares really held on each day, with what those had cost."""
    recent = {}
    for h in holdings:
        q = quotes.get(h.id)
        if q and q.get("as_of") and h.yf_symbol and h.id not in recent:
            f = several_days(bars.get(q.get("contract") or h.yf_symbol), TIMEZONES[h.hours], q)
            if f is not None:
                recent[h.id] = f["Close"]
    out, really = {}, {}
    for tab in ["All", *dict.fromkeys(h.portfolio for h in holdings)]:
        mine = [h for h in holdings if tab in ("All", h.portfolio) and current_usd.get(h.key)]
        traded = [h for h in mine if h.id in recent]
        if not traded:
            continue
        # Count the days stocks traded on; gold also trades on Sunday evenings.
        counted = [h for h in traded if h.hours != "futures"] or traded
        local = {d: h for h in counted for d in recent[h.id].index.tz_convert(TIMEZONES[h.hours]).strftime("%Y-%m-%d")}
        first_day = sorted(local)[-5:][0]
        start = min(t for h in counted for t in recent[h.id].index if t.tz_convert(TIMEZONES[h.hours]).strftime("%Y-%m-%d") >= first_day)
        times = pd.DatetimeIndex(sorted({t for h in traded for t in recent[h.id].index if t >= start}))
        times = times.insert(0, start - pd.Timedelta(minutes=15))
        days = pd.DatetimeIndex(times.tz_convert("UTC").date)
        fx = _rates(close, days.unique().sort_values()).reindex(days).to_numpy()
        total, held, paid = (pd.Series(0.0, index=times) for _ in range(3))
        for h in mine:
            now, s = current_usd[h.key], daily.get(h.id)
            if s is None and h.id not in recent:
                total += now
                held += now
                continue
            zone = TIMEZONES[h.hours]
            before = s[s.index < pd.Timestamp(first_day)] if s is not None else []
            base = float(before.iloc[-1]) if len(before) else float((s if s is not None else recent[h.id]).iloc[0])
            if h.id in recent:
                p = recent[h.id]
            else:  # one price a day, known at the close
                p = s[s.index >= pd.Timestamp(first_day)]
                p.index = pd.DatetimeIndex([pd.Timestamp(f"{d.date()} {CLOSES.get(h.hours, '16:00')}", tz=zone) for d in p.index]).tz_convert("UTC")
            series = p[p.index >= times[0]].reindex(times.union(p.index[p.index >= times[0]])).ffill().reindex(times).fillna(base)
            total += series.to_numpy() * h.quantity / (fx if h.currency == "INR" else 1.0)
            if tab in dated:
                on = times.tz_convert(zone).strftime("%Y-%m-%d")
                owned = {d: held_on(h, d) for d in set(on)}
                owned["before"] = held_on(h, (pd.Timestamp(first_day) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
                units = [owned["before" if i == 0 else d] for i, d in enumerate(on)]
                held += series.to_numpy() * [u for u, _ in units]
                paid += [c for _, c in units]
        total.iloc[-1] = held.iloc[-1] = sum(current_usd[h.key] for h in mine)
        out[tab] = [{"date": t.strftime("%Y-%m-%dT%H:%MZ"), "value": round(float(v), 2)} for t, v in total.items()]
        # Something sizeable sold within these days has no prices through the day here; the daily points include it.
        sold = sum(held_on(h, first_day)[1] for h in closed if h.portfolio == tab)
        if tab in dated and sold < 0.001 * total.iloc[-1]:
            really[tab] = [{**p, "value": round(float(v), 2), "paid": round(float(c), 2)} for p, v, c in zip(out[tab], held, paid)]
    return out, really


def one_day(holdings: list[Holding], quotes: dict[str, dict], bars: dict[str, pd.DataFrame], current_usd: dict[str, float]) -> dict[str, list[dict]]:
    """Value through each market's latest session, per tab. Markets that trade at different hours follow one another."""
    sessions = {}
    for h in holdings:
        q = quotes.get(h.id)
        if q and h.yf_symbol and h.id not in sessions and not q.get("late"):
            s = session(bars.get(q.get("contract") or h.yf_symbol), TIMEZONES[h.hours], q, h.hours)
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


def build(holdings: list[Holding], quotes: dict[str, dict], current_usd: dict[str, float], followed: list[Holding] = (), closed: list[Holding] = ()) -> tuple[dict, dict[str, dict], list[str]]:
    """({"value": {tab: {range: points}}, "balance": ..., "coverage": ..., "until": ...}, {holding id: price chart}, warnings).

    `followed` are stocks that aren't owned: they get a price chart and nothing else. `closed` were sold: they only
    count in what a tab was worth in the past."""
    priced = [*holdings, *followed]
    symbols = sorted({s for h in [*priced, *closed] for s in (h.yf_symbol or h.proxy,) if s} | {"INR=X"})
    out, companies, warnings = {"value": {}, "balance": {}, "coverage": {}, "until": {}, "sold": sorted({h.portfolio for h in closed})}, {}, []
    daily, close, volume = {}, pd.DataFrame(), pd.DataFrame()
    bars = prices.intraday(sorted({quotes[h.id].get("contract") or h.yf_symbol for h in priced if h.yf_symbol and h.id in quotes}))
    try:
        df = yf.download(symbols, period="max", interval="1d", auto_adjust=False, actions=True, progress=False, threads=True)
        splits = df["Stock Splits"] if "Stock Splits" in df.columns.get_level_values(0) else {}
        closed = [_with_splits(h, splits[h.yf_symbol] if h.yf_symbol in splits else None) for h in closed]
        close, volume = prices.join_demergers(df["Close"], holdings), df["Volume"]
        daily = _daily(priced, quotes, close, df["Adj Close"])
        owned = {h.id for h in holdings}
        out["value"], out["balance"], out["coverage"] = long_ranges(holdings, {i: s for i, s in daily.items() if i in owned}, close, current_usd, closed, df["Adj Close"])
    except Exception as e:  # noqa: BLE001
        log.warning("charts: %s", e)
        warnings.append("Charts: only some periods are available right now; the longer price history couldn't be read.")
    for tab, points in one_day(holdings, quotes, bars, current_usd).items():
        out["value"].setdefault(tab, {})["1D"] = points
    if daily:
        value, balance = five_days(holdings, quotes, bars, daily, close, current_usd, set(out["balance"]), closed)
        for name, tabs in (("value", value), ("balance", balance)):
            for tab, points in tabs.items():
                out[name].setdefault(tab, {})["5D"] = points
    for h in priced:
        q = quotes.get(h.id)
        if h.id in daily and h.id not in companies:
            stock = h.asset_type == "equity" and h.yf_symbol in volume
            companies[h.id] = price_chart(daily[h.id], volume[h.yf_symbol] if stock else None, bars.get(q.get("contract") or h.yf_symbol), TIMEZONES[h.hours], h.hours, q)
        end = until(h.hours, q["as_of"]) if q and q.get("as_of") else None
        if end is not None and h.portfolio:
            for tab in ("All", h.portfolio):
                out["until"][tab] = max(out["until"].get(tab, ""), end.tz_convert("UTC").strftime("%Y-%m-%dT%H:%MZ"))
    return out, companies, warnings
