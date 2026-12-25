import copy
from datetime import date, datetime, timedelta, timezone

from pipeline.verify import check

HOLDINGS = [{"portfolio": "P", "symbol": "AAA", "exchange": "US", "quantity": "10", "avg_cost": "", "cost_basis_usd": ""}]
TXNS = [
    {"Portfolio": "P", "Ticker": "NASDAQ:AAA", "Type": "BUY", "Date": "2025-01-10", "Shares": "20", "Price Per Share (USD)": "50", "Total Cost (USD)": "1000"},
    {"Portfolio": "P", "Ticker": "NASDAQ:AAA", "Type": "SELL", "Date": "2025-06-10", "Shares": "10", "Price Per Share (USD)": "60", "Total Cost (USD)": "600"},
]
NOW = datetime.now(timezone.utc)


def _data():
    holding = {"portfolio": "P", "symbol": "AAA", "exchange": "US", "quantity": 10.0, "price": 70.0, "prev_close": 69.0, "value_usd": 700.0, "cost_usd": 500.0, "gain_usd": 200.0, "day_change_usd": 10.0, "weight_pct": 100.0, "xirr_pct": None}
    return {"usd_inr": 90.0, "generated_at": NOW.isoformat(), "portfolios": ["P"], "holdings": [holding], "networth": None}


def _problems(change=None):
    d = copy.deepcopy(_data())
    d["portfolio_returns"] = {"P": {"xirr_pct": RATE}}
    if change:
        change(d)
    return check(d, HOLDINGS, TXNS, None, date.today()).problems


def _rate():
    from pipeline.returns import xirr

    return xirr([(date(2025, 1, 10), -1000.0), (date(2025, 6, 10), 600.0), (NOW.astimezone().date(), 700.0)]) * 100


RATE = _rate()


def test_correct_numbers_pass():
    assert _problems() == []


def test_changes_from_an_earlier_day_are_reported():
    def problems(day_change, price_date):
        d = _data()
        d["portfolio_returns"] = {"P": {"xirr_pct": RATE}}
        today, h = date.today().isoformat(), d["holdings"][0]
        other = {**h, "symbol": "BBB", "price_date": today}
        h.update(price_date=price_date, day_change_usd=day_change, prev_close=70.0 - day_change / 10)
        d["holdings"].append(other)
        return [p for p in check(d, HOLDINGS, TXNS, None, date.today()).problems if "has traded since" in p]

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert len(problems(10.0, yesterday)) == 1
    assert problems(0.0, yesterday) == [] and problems(10.0, date.today().isoformat()) == []


def test_old_or_undated_hand_entered_prices_are_reported():
    def problems(price_date):
        rows = [{**HOLDINGS[0], "price": "70", "price_date": price_date}]
        return check({**_data(), "portfolio_returns": {"P": {"xirr_pct": RATE}}}, rows, TXNS, None, date.today()).problems

    assert problems((date.today() - timedelta(days=10)).isoformat()) == []
    assert "update it from your statement" in problems((date.today() - timedelta(days=60)).isoformat())[0]
    assert "without a date" in problems("")[0]


def test_each_kind_of_error_is_reported():
    for change in (
        lambda d: d["holdings"].clear(),
        lambda d: d["holdings"].append({**d["holdings"][0], "symbol": "EXTRA"}),
        lambda d: d["holdings"][0].update(quantity=11.0),
        lambda d: d["holdings"][0].update(value_usd=701.0),
        lambda d: d["holdings"][0].update(cost_usd=1000.0),
        lambda d: d["holdings"][0].update(gain_usd=201.0),
        lambda d: d["portfolios"].append("Ghost"),
        lambda d: d["portfolio_returns"]["P"].update(xirr_pct=RATE + 0.2),
    ):
        assert _problems(change)


def test_missing_price_is_reported_not_a_crash():
    problems = _problems(lambda d: d["holdings"][0].update(price=None, prev_close=None, value_usd=None, day_change_usd=None, gain_usd=None, weight_pct=None))
    assert any("no price" in p for p in problems)
