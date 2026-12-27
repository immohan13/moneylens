"""The whole pipeline on a made-up household (tests/offline.py), checked against answers worked out by hand."""

import subprocess
import sys

import pytest

from conftest import ROOT
from offline import TABS

FX = 90


@pytest.fixture(scope="module")
def rows(world):
    return {(h["portfolio"], h["symbol"]): h for h in world.data["holdings"]}


def test_every_holding_is_on_its_own_tab_in_the_saved_order(world, rows):
    assert world.data["portfolios"] == TABS
    assert set(rows) == {("US Stocks", "AAPL"), ("US Stocks", "MSFT"), ("India", "RELIANCE"), ("India", "INFY"), ("Parents", "RELIANCE"), ("Retirement", "PLAN-2050"), ("Gold", "GOLD")}


def test_values_costs_and_day_changes(rows):
    expected = {  # value, cost, day change
        ("US Stocks", "AAPL"): (4000, 2000, 40),  # 20 left of 30 after a sale, at average cost
        ("US Stocks", "MSFT"): (2000, 1500, -20),
        ("India", "RELIANCE"): (100 * 2500 / FX, 100 * 2000 / FX, 100 * 25 / FX),
        ("Parents", "RELIANCE"): (50 * 2500 / FX, 50 * 2600 / FX, 50 * 25 / FX),  # same stock, own cost
        ("Gold", "GOLD"): (6000, 5000, 60),
    }
    for key, want in expected.items():
        h = rows[key]
        assert (h["value_usd"], h["cost_usd"], h["day_change_usd"]) == pytest.approx(want), key


def test_every_price_is_from_the_latest_session(rows):
    # The made-up daily list lacks India's last day, like the real one often does.
    assert len({h["price_date"] for h in rows.values()}) == 1 and not any(h["price_late"] for h in rows.values())


def test_stock_with_one_day_of_history_still_has_a_value(rows):
    h = rows["India", "INFY"]
    assert (h["value_usd"], h["day_change_usd"], h["change_1y_pct"]) == (pytest.approx(10 * 1500 / FX), 0, None)


def test_fund_price_moves_on_from_the_day_it_was_typed_in(world, rows):
    h = rows["Retirement", "PLAN-2050"]
    assert h["price"] > 51  # typed in as 50 a month ago; its benchmark has risen since
    assert h["day_change_pct"] == pytest.approx((120 / 118 - 1) * 100)
    values = [p["value"] for p in world.data["value_history"]["Retirement"]]
    assert max(values) - min(values) > values[-1] * 0.1  # used to be a flat line


def test_every_chart_ends_at_the_value_shown_above_it(world, rows):
    for tab, points in world.data["value_history"].items():
        shown = sum(h["value_usd"] for (p, _), h in rows.items() if tab in ("All", p))
        assert points[-1]["value"] == pytest.approx(shown, abs=0.01), tab


def test_contribution_balance_starts_at_what_was_paid_in_and_ends_at_todays_value(world, rows):
    points = world.data["balance_history"]["Retirement"]
    assert list(world.data["balance_history"]) == ["Retirement"]
    assert points[0]["paid"] == 4000 and points[0]["value"] == pytest.approx(4000, rel=0.03)
    assert points[-1]["paid"] == 4450 and points[-1]["value"] == pytest.approx(rows["Retirement", "PLAN-2050"]["value_usd"], abs=0.1)


def test_returns_need_purchase_dates_for_the_whole_tab(world, rows):
    assert rows["US Stocks", "AAPL"]["xirr_pct"] > 0 and rows["US Stocks", "MSFT"]["xirr_pct"] is None
    returns = world.data["portfolio_returns"]
    assert returns["US Stocks"]["xirr_pct"] is None and returns["Retirement"]["xirr_pct"] > 0


def test_dividends_are_reported_but_never_added_to_value_or_gain(world, rows):
    d = world.data["dividends"]
    assert (d["US Stocks"]["received"], d["US Stocks"]["withheld"], d["US Stocks"]["recorded"]) == (34, 6, True)  # from statements, after tax
    assert (d["India"]["received"], d["India"]["recorded"]) == (pytest.approx(100 * 10 / FX, abs=0.01), False)  # rupees converted
    assert d["Parents"]["received"] == pytest.approx(50 * 10 / FX, abs=0.01)
    assert d["All"]["received"] == pytest.approx(34 + 150 * 10 / FX, abs=0.02)
    assert rows["US Stocks", "AAPL"]["gain_usd"] == pytest.approx(2000)


def test_markets(world, rows):
    m = {x["id"]: x for x in world.data["markets"]}
    assert list(m) == ["sp500", "nasdaq", "nifty", "sensex", "gold", "brent", "wti"]
    assert {k: round(v["day_pct"], 2) for k, v in m.items()} == {"sp500": 1.01, "nasdaq": -0.99, "nifty": 1.01, "sensex": -0.99, "gold": 1.01, "brent": -1.14, "wti": 2.5}
    assert len({v["as_of"] for v in m.values()}) == 1  # India's last session is missing from the daily list
    for v in m.values():
        assert v["intraday"]["values"][0] == pytest.approx(v["prev_close"]) and v["intraday"]["values"][-1] == v["price"], v["name"]
    assert (m["sp500"]["intraday"]["times"][0], m["sp500"]["intraday"]["times"][-1]) == ("09:30", "16:00")
    assert (m["nifty"]["intraday"]["times"][0], m["nifty"]["intraday"]["times"][-1]) == ("09:15", "15:30")
    assert m["gold"]["price"] == rows["Gold", "GOLD"]["price"] and m["gold"]["inr_10g"] == round(3000 / 31.1034768 * 10 * FX)
    assert sum(p["value"] for p in world.data["value_history"]["All"][-1:]) == pytest.approx(sum(h["value_usd"] for h in rows.values()), abs=0.01)


def test_exchange_rate_changes(world):
    assert world.data["usd_inr"] == 90
    assert (world.data["usd_inr_change"]["day_pct"], world.data["usd_inr_change"]["year_pct"]) == (pytest.approx(0.5), pytest.approx(12.5))


def test_independent_check_agrees_with_the_pipeline(world):
    run = subprocess.run([sys.executable, "-m", "pipeline.verify"], cwd=ROOT, env=world.env, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
