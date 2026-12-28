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
    value, _, coverage = ranges.long_ranges([old, new], quotes, close, close, {old.key: 40.0, new.key: 60.0})
    assert value["P"]["Max"][0]["date"][:4] == "2018" and coverage["P"]["Max"] == 100
    value, _, coverage = ranges.long_ranges([old, new], quotes, close, close, {old.key: 60.0, new.key: 40.0})
    assert value["P"]["Max"][0]["date"][:4] == "2010" and coverage["P"] == {"1M": 100, "5Y": 100, "Max": 60}


def test_long_periods_have_evenly_spaced_points():
    h = Holding("P", "OLD", "US", "Old", 1, None, None)
    close = pd.DataFrame({"OLD": _daily("2010-01-01", "2026-06-12", 40)})
    value, _, _ = ranges.long_ranges([h], {h.id: {"price": 40.0, "as_of": "2026-06-12"}}, close, close, {h.key: 40.0})
    gaps = {k: pd.Series(pd.to_datetime([p["date"] for p in v])).diff().dt.days.iloc[2:] for k, v in value["P"].items()}
    assert gaps["1M"].max() <= 4 and gaps["5Y"].max() <= 9 and 26 <= gaps["Max"].iloc[:-1].min() <= gaps["Max"].max() <= 35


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
    bars = {"AAA": pd.DataFrame({"Open": [10.0, 11.0, 12.0], "Close": [11.0, 12.0, 13.0]}, index=index)}
    quotes = {a.id: {"price": 13.0, "prev_close": 9.0, "as_of": "2026-06-12"}, b.id: {"price": 50.0, "prev_close": 40.0, "as_of": "2026-06-12"}}
    points = ranges.one_day([a, b], quotes, bars, {a.key: 13.0, b.key: 50.0})["P"]
    assert points == [{"date": f"2026-06-12T13:{m}Z", "value": v} for m, v in (("30", 49.0), ("35", 51.0), ("40", 52.0), ("45", 63.0))]
    assert ranges.one_day([b], quotes, {}, {b.key: 50.0}) == {}


def test_a_failed_download_keeps_the_dashboard_and_says_so(monkeypatch):
    def down(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(ranges.yf, "download", down)
    h = Holding("P", "AAA", "US", "A", 1, None, None)
    out, warnings = ranges.build([h], {h.id: {"price": 1.0, "prev_close": 1.0, "as_of": "2026-06-12"}}, {h.key: 1.0})
    assert out == {"value": {}, "balance": {}, "coverage": {}} and len(warnings) == 1
