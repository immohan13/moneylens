"""What was sold still counts in what a tab was worth back then, and never in what it's worth now."""

import pandas as pd
import pytest

from pipeline import ranges
from pipeline.holdings import Holding, load_closed

HEAD = "Portfolio,Asset Name,Ticker,Type,Date,Shares,Price Per Share (USD),Total Cost (USD),Currency,Proxy\n"
DAYS = pd.bdate_range("2026-01-01", "2026-06-12")


def _write(path, *rows):
    path.write_text(HEAD + "".join(r + "\n" for r in rows), encoding="utf-8")
    return path


def test_only_what_was_sold_completely_counts_as_closed(tmp_path):
    txns = _write(tmp_path / "transactions.csv", "P,Kept,US:KEPT,BUY,2026-01-05,10,1,10,USD,", "P,Gone,US:GONE,BUY,2026-01-05,10,1,10,USD,", "P,Gone,US:GONE,SELL,2026-02-05,10,2,20,USD,")
    past = _write(tmp_path / "past_trades.csv", "P,Plan,FUND:PLAN,BUY,2026-01-05,3,10,30,USD,SPY", "P,Plan,FUND:PLAN,SELL,2026-03-05,3,20,60,USD,SPY", "P,Half,US:HALF,BUY,2026-01-05,3,10,30,USD,", "Old tab,Gone,US:X,BUY,2026-01-05,1,1,1,USD,", "Old tab,Gone,US:X,SELL,2026-01-06,1,1,1,USD,")
    closed, warnings = load_closed(txns, past, {"P"})
    assert [(h.symbol, h.quantity, h.proxy, h.manual_price) for h in closed] == [("GONE", 0.0, None, None), ("PLAN", 0.0, "SPY", 20.0)]
    assert len(warnings) == 1 and "HALF" in warnings[0]
    assert load_closed(None, tmp_path / "missing.csv", {"P"}) == ([], [])


def _balance(closed, close, **more):
    """P holds one share of NOW since May, worth 100."""
    now = Holding("P", "NOW1", "US", "Now", 1, None, None, lots=[{"date": "2026-05-01", "type": "BUY", "shares": 1, "price": 90.0}], lots_complete=True)
    prices = pd.DataFrame({"NOW1": pd.Series(100.0, index=DAYS), **close})
    daily = {now.id: prices["NOW1"]}
    _, balance, _ = ranges.long_ranges([now], daily, prices, {now.key: 100.0}, closed, **more)
    return {p["date"]: (p["value"], p["paid"]) for p in balance["P"]["1Y"]}


def _sold(symbol="GONE", exchange="US", **more):
    lots = [{"date": "2026-02-02", "type": "BUY", "shares": 10, "price": 40.0}, {"date": "2026-04-01", "type": "SELL", "shares": 10, "price": 60.0}]
    return Holding("P", symbol, exchange, symbol, 0.0, None, None, lots=lots, lots_complete=True, **more)


def test_sold_stock_counts_only_while_it_was_held():
    b = _balance([_sold()], {"GONE": pd.Series(50.0, index=DAYS)})
    assert "2026-01-30" not in b and b["2026-02-02"] == (500.0, 400.0) == b["2026-03-31"]
    assert "2026-04-01" not in b  # nothing held in April
    assert b["2026-05-01"] == b["2026-06-12"] == (100.0, 90.0)  # today is what it would be without it


def test_shares_sold_before_a_split_are_counted_in_todays_shares():
    splits = pd.Series([0.0, 4.0], index=pd.to_datetime(["2026-03-02", "2026-06-01"]))
    adjusted = ranges._with_splits(_sold(), splits)
    assert [l["shares"] for l in adjusted.lots] == [40.0, 40.0]
    b = _balance([adjusted], {"GONE": pd.Series(12.5, index=DAYS)})  # 50 before a 4-for-1 split
    assert b["2026-03-31"] == (500.0, 400.0)
    assert [l["shares"] for l in ranges._with_splits(_sold(), pd.Series([2.0], index=pd.to_datetime(["2026-01-15"]))).lots] == [10.0, 10.0]
    assert ranges._with_splits(_sold(), None).lots[0]["shares"] == 10


def test_a_delisted_stock_is_priced_between_its_trades():
    b = _balance([_sold()], {})
    assert b["2026-02-02"][0] == 400.0 and 480 < b["2026-03-03"][0] < 520 and b["2026-03-31"][0] == pytest.approx(600, abs=5)


def test_an_old_401k_fund_follows_its_benchmark_between_real_prices():
    plan = _sold("PLAN", "FUND", proxy="SPY", manual_price=60.0, manual_price_date="2026-04-01")
    spy = pd.DataFrame({"SPY": pd.Series(range(100, 100 + len(DAYS)), index=DAYS, dtype=float)})
    b = _balance([plan], {}, adjusted=spy)
    assert b["2026-02-02"] == (pytest.approx(400), 400.0) and b["2026-03-31"][0] == pytest.approx(600, abs=8)
