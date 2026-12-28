import pandas as pd
import pytest

from pipeline import prices, ranges
from pipeline.holdings import Holding


def _daily(start, end, value):
    return pd.Series(float(value), index=pd.bdate_range(start, end))


def test_longest_period_starts_when_half_the_value_was_listed():
    old, new = Holding("P", "OLD", "US", "Old", 1, None, None), Holding("P", "NEW", "US", "New", 1, None, None)
    close = pd.DataFrame({"OLD": _daily("2010-01-01", "2026-06-12", 40), "NEW": _daily("2018-01-01", "2026-06-12", 60)})
    quotes = {h.id: {"price": p, "as_of": "2026-06-12"} for h, p in ((old, 40.0), (new, 60.0))}
    value, _, coverage = ranges.long_ranges([old, new], ranges._daily([old, new], quotes, close, close), close, {old.key: 40.0, new.key: 60.0})
    assert value["P"]["MAX"][0]["date"][:4] == "2018" and coverage["P"]["MAX"] == 100
    value, _, coverage = ranges.long_ranges([old, new], ranges._daily([old, new], quotes, close, close), close, {old.key: 60.0, new.key: 40.0})
    assert value["P"]["MAX"][0]["date"][:4] == "2010" and coverage["P"] == {"1M": 100, "1Y": 100, "5Y": 100, "MAX": 60}


def test_long_periods_have_evenly_spaced_points():
    h = Holding("P", "OLD", "US", "Old", 1, None, None)
    close = pd.DataFrame({"OLD": _daily("2010-01-01", "2026-06-12", 40)})
    value, _, _ = ranges.long_ranges([h], ranges._daily([h], {h.id: {"price": 40.0, "as_of": "2026-06-12"}}, close, close), close, {h.key: 40.0})
    gaps = {k: pd.Series(pd.to_datetime([p["date"] for p in v])).diff().dt.days.iloc[2:] for k, v in value["P"].items()}
    assert gaps["1M"].max() <= 4 and gaps["5Y"].max() <= 9 and 26 <= gaps["MAX"].iloc[:-1].min() <= gaps["MAX"].max() <= 35


def test_a_demerger_is_not_a_loss():
    # 100 falls to 40 when part of the company becomes shares of its own.
    parent = Holding("P", "PARENT", "US", "Parent", 1, None, None, demerged="2026-06-10")
    close = pd.DataFrame({"PARENT": [90.0, 100.0, 40.0, 42.0], "OTHER": [1.0, 2.0, 3.0, 4.0]}, index=pd.to_datetime(["2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11"]))
    joined = prices.join_demergers(close, [parent])
    assert joined["PARENT"].tolist() == [36.0, 40.0, 40.0, 42.0] and joined["OTHER"].tolist() == [1.0, 2.0, 3.0, 4.0]
    assert close["PARENT"].iloc[0] == 90.0


def test_gold_trading_on_a_sunday_leaves_todays_change_of_stocks_alone():
    gold = Holding("Gold", "GOLD", "COMMODITY", "Gold", 1, None, None, yf_override="GC=F")
    stock = Holding("P", "AAA", "US", "A", 1, None, None)
    quotes = {gold.id: {"price": 110.0, "prev_close": 100.0, "as_of": "2026-06-14", "source": "yahoo"}, stock.id: {"price": 11.0, "prev_close": 10.0, "as_of": "2026-06-12", "source": "yahoo"}}
    prices.settle_day_changes(quotes, {h.id: h.hours for h in (gold, stock)})
    assert quotes[stock.id]["prev_close"] == 10.0 and not quotes[stock.id]["late"]


def test_one_day_chart_adds_a_change_without_prices_at_the_close():
    a, b = Holding("P", "AAA", "US", "A", 1, None, None), Holding("P", "BBB", "US", "B", 1, None, None)
    index = pd.to_datetime(["2026-06-12 13:30", "2026-06-12 13:35", "2026-06-12 13:40"], utc=True)
    bars = {"AAA": pd.DataFrame({"Open": [10.0, 11.0, 12.0], "Close": [11.0, 12.0, 13.0], "Volume": [5, 6, 7]}, index=index)}
    quotes = {a.id: {"price": 13.0, "prev_close": 9.0, "as_of": "2026-06-12"}, b.id: {"price": 50.0, "prev_close": 40.0, "as_of": "2026-06-12"}}
    points = ranges.one_day([a, b], quotes, bars, {a.key: 13.0, b.key: 50.0})["P"]
    assert points == [{"date": f"2026-06-12T13:{m}Z", "value": v} for m, v in (("30", 49.0), ("35", 51.0), ("40", 52.0), ("45", 63.0))]
    assert ranges.one_day([b], quotes, {}, {b.key: 50.0}) == {}


def test_a_failed_download_keeps_the_dashboard_and_says_so(monkeypatch):
    def down(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(ranges.yf, "download", down)
    h = Holding("P", "AAA", "US", "A", 1, None, None)
    out, companies, warnings = ranges.build([h], {h.id: {"price": 1.0, "prev_close": 1.0, "as_of": "2026-06-12"}}, {h.key: 1.0})
    assert out["value"] == {} and companies == {} and len(warnings) == 1


def _bars(*days):
    """Bars of 5 minutes, three to a day, from 9:30 in New York."""
    index = pd.DatetimeIndex([pd.Timestamp(f"{d} {t}", tz="America/New_York") for d in days for t in ("09:30", "09:35", "09:45")]).tz_convert("UTC")
    n = len(index)
    return pd.DataFrame({"Open": [100.0 + i for i in range(n)], "Close": [101.0 + i for i in range(n)], "Volume": [10] * n}, index=index)


def test_price_chart_has_every_period_in_the_exchanges_time():
    bars = _bars("2026-06-10", "2026-06-11", "2026-06-12")
    daily = _daily("2015-01-01", "2026-06-12", 95)
    daily.iloc[-1] = 109.5
    c = ranges.price_chart(daily, pd.Series(1000, index=daily.index), bars, "America/New_York", "US", {"price": 109.5, "as_of": "2026-06-12"})
    assert c["intraday"] == {"times": ["2026-06-12T09:30", "2026-06-12T09:35", "2026-06-12T09:40", "2026-06-12T09:50"], "values": [106.0, 107.0, 108.0, 109.5], "volumes": [0, 10, 10, 10]}
    assert c["five"]["times"] == ["2026-06-10T09:30", "2026-06-10T09:45", "2026-06-10T10:00", "2026-06-11T09:45", "2026-06-11T10:00", "2026-06-12T09:45", "2026-06-12T10:00"]
    assert c["five"]["values"][0] == 95.0 and c["five"]["values"][-1] == 109.5  # from the close before the first day
    assert c["five"]["volumes"] == [0, 20, 10, 20, 10, 20, 10]
    assert c["values"][-1] == 109.5 and len(c["dates"]) == len(c["values"]) == len(c["volumes"]) and c["volumes"][-1] == 1000


def test_axis_covers_the_whole_day_only_while_the_market_is_open():
    assert ranges.until("IN", "2026-06-12", pd.Timestamp("2026-06-12 10:30", tz="Asia/Kolkata")) == pd.Timestamp("2026-06-12 15:30", tz="Asia/Kolkata")
    assert ranges.until("IN", "2026-06-12", pd.Timestamp("2026-06-12 15:30", tz="Asia/Kolkata")) is None
    assert ranges.until("US", "2026-06-12", pd.Timestamp("2026-06-13 10:30", tz="America/New_York")) is None
    assert ranges.until("futures", "2026-06-12", pd.Timestamp("2026-06-12 10:30", tz="America/New_York")) is None


def test_a_futures_day_starts_the_evening_before():
    index = pd.DatetimeIndex([pd.Timestamp(t, tz="America/New_York") for t in ("2026-06-11 16:00", "2026-06-11 18:00", "2026-06-11 23:00", "2026-06-12 09:00")]).tz_convert("UTC")
    bars = pd.DataFrame({"Open": [1.0, 2.0, 3.0, 4.0], "Close": [1.0, 2.0, 3.0, 4.0], "Volume": 0}, index=index)
    q = {"price": 4.0, "as_of": "2026-06-12"}
    assert ranges.session(bars, "America/New_York", q, "futures").tolist() == [2.0, 2.0, 3.0, 4.0]
    assert ranges.session(bars, "America/New_York", q, "US") is None


def test_five_day_value_starts_at_the_close_before_and_ends_at_todays_value():
    a, b = Holding("P", "AAA", "US", "A", 2, None, None), Holding("P", "BBB", "US", "B", 1, None, None)
    quotes = {a.id: {"price": 109.0, "as_of": "2026-06-12"}, b.id: {"price": 50.0, "as_of": "2026-06-12"}}
    daily = {a.id: pd.Series([95.0, 103.0, 106.0, 109.0], index=pd.to_datetime(["2026-06-09", "2026-06-10", "2026-06-11", "2026-06-12"])), b.id: pd.Series([40.0, 50.0], index=pd.to_datetime(["2026-06-09", "2026-06-12"]))}
    bars = {"AAA": _bars("2026-06-10", "2026-06-11", "2026-06-12")}
    value, balance = ranges.five_days([a, b], quotes, bars, daily, pd.DataFrame(), {a.key: 218.0, b.key: 50.0})
    points = value["P"]
    assert points[0] == {"date": "2026-06-10T13:30Z", "value": 2 * 95.0 + 40.0} and balance == {}
    assert points[-1]["value"] == 268.0 and points[-2]["value"] == 2 * 108.0 + 40.0


def test_five_day_balance_counts_shares_from_the_day_they_were_bought():
    lots = [{"date": "2026-01-05", "type": "BUY", "shares": 1, "price": 50.0}, {"date": "2026-06-12", "type": "BUY", "shares": 1, "price": 107.0}]
    a = Holding("P", "AAA", "US", "A", 2, None, None, lots=lots, lots_complete=True)
    daily = {a.id: pd.Series([95.0, 103.0, 106.0, 109.0], index=pd.to_datetime(["2026-06-09", "2026-06-10", "2026-06-11", "2026-06-12"]))}
    args = ([a], {a.id: {"price": 109.0, "as_of": "2026-06-12"}}, {"AAA": _bars("2026-06-10", "2026-06-11", "2026-06-12")}, daily, pd.DataFrame(), {a.key: 218.0}, {"P"})
    points = ranges.five_days(*args)[1]["P"]
    assert len(points) == 7  # several a day, not one
    assert (points[0]["value"], points[0]["paid"]) == (95.0, 50.0) and points[4]["paid"] == 50.0
    assert [(p["value"], p["paid"]) for p in points[5:]] == [(2 * 108.0, 157.0), (218.0, 157.0)]
    sold = Holding("P", "GONE", "US", "G", 0, None, None, lots=[{"date": "2026-01-05", "type": "BUY", "shares": 9, "price": 50.0}, {"date": "2026-06-11", "type": "SELL", "shares": 9, "price": 60.0}], lots_complete=True)
    assert ranges.five_days(*args, [sold])[1] == {}  # the daily points include it
