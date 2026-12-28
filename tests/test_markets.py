import pandas as pd
import pytest

from pipeline import markets, prices

DAYS = pd.to_datetime(["2026-06-10", "2026-06-11", "2026-06-12"])


def test_switching_futures_contracts_is_not_a_price_move(monkeypatch):
    # The front-month series goes from July's contract (100) to August's (96), which itself rose from 95.
    front = pd.Series([99.0, 100.0, 96.0], index=DAYS)
    contracts = pd.DataFrame({("Close", "CLN26.NYM"): [99.0, 100.0, 101.0], ("Close", "CLQ26.NYM"): [94.0, 95.0, 96.0]}, index=DAYS)
    monkeypatch.setattr(prices.yf, "download", lambda *a, **k: contracts)
    prev = prices.contracts_behind({"CL=F": front, "AAPL": front})
    assert prev == {"CL=F": ("CLQ26.NYM", 95.0)}
    # The live quote may already be for yet another contract; the same day's daily close is used instead.
    q = prices.latest("CL=F", front, {"date": "2026-06-12", "price": 91.0, "prev_close": 92.0}, prev["CL=F"])
    assert (q["price"], q["prev_close"]) == (96.0, 95.0)
    newer = prices.latest("CL=F", front, {"date": "2026-06-15", "price": 97.0, "prev_close": 96.0}, prev["CL=F"])
    assert (newer["price"], newer["prev_close"], newer["as_of"]) == (97.0, 96.0, "2026-06-15")


def test_unknown_contract_falls_back_to_the_series(monkeypatch):
    front = pd.Series([99.0, 100.0, 96.0], index=DAYS)

    def down(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(prices.yf, "download", down)
    assert prices.contracts_behind({"GC=F": front}) == {}
    assert prices.latest("GC=F", front, None, None)["prev_close"] == 100.0


def test_markets_keep_their_last_known_prices_when_the_source_is_down(monkeypatch):
    def down(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(markets.yf, "download", down)
    old = {"id": "nifty", "name": "Nifty 50", "price": 20000.0, "as_of": "2026-06-12"}
    rows, warnings = markets.build({}, 90, [old])
    assert rows == [old] and len(warnings) == 1 and "Nifty 50" in warnings[0]
    assert markets.build({}, 90, [])[0] == []


def test_one_day_chart_covers_only_the_latest_session_and_ends_at_the_price_shown():
    index = pd.to_datetime(["2026-06-11 19:55", "2026-06-12 13:30", "2026-06-12 13:35", "2026-06-12 13:40"], utc=True)
    bars = pd.DataFrame({"Open": [90.0, 100.0, 101.0, 102.0], "Close": [91.0, 101.0, 102.0, 102.9]}, index=index)
    q = {"price": 103.0, "as_of": "2026-06-12"}
    assert markets._intraday(bars, "America/New_York", q) == {"times": ["09:30", "09:35", "09:40", "09:45"], "values": [100.0, 101.0, 102.0, 103.0]}
    assert markets._intraday(bars, "America/New_York", {**q, "price": 110.0}) is None  # another contract's prices
    assert markets._intraday(bars, "America/New_York", {**q, "as_of": "2026-06-15"}) is None  # nothing for that day
    late = bars.set_axis(pd.to_datetime(["2026-06-11 19:55", "2026-06-12 04:00", "2026-06-13 03:50", "2026-06-13 03:55"], utc=True))
    assert markets._intraday(late, "America/New_York", q)["times"] == ["00:00", "00:05", "23:55", "23:59"]


def test_a_wrong_exchange_rate_is_dropped_but_a_real_slide_stays():
    days = pd.bdate_range("2026-01-01", periods=30)
    rates = pd.Series(50.0, index=days)
    rates.iloc[10] = 52.5
    slide = pd.Series([50.0] * 10 + [52.5] * 20, index=days)
    assert prices.clean_rates(rates).tolist() == [50.0] * 29
    assert prices.clean_rates(slide).tolist() == slide.tolist()
    rates.iloc[-1] = 53.0
    assert prices.clean_rates(rates).iloc[-1] == 53.0  # today's rate always counts


def test_year_change_starts_on_or_before_the_same_day_a_year_ago():
    m = {"as_of": "2026-06-14", "price": 110.0, "dates": ["2025-06-12", "2025-06-13", "2025-06-16", "2026-06-14"], "values": [90.0, 100.0, 105.0, 110.0]}
    assert markets.year_change(m) == pytest.approx(10)
    assert markets.year_change({**m, "dates": m["dates"][2:], "values": m["values"][2:]}) is None


def test_summary_ranges_use_the_right_period():
    days = pd.bdate_range("2024-01-01", "2026-06-12")
    s = pd.Series(100.0, index=days)
    s.loc["2024-06-03"] = 500.0  # over a year ago: not part of the 52-week range
    s.loc["2025-12-31"] = 80.0
    m = markets._summary(s, {"price": 120.0, "prev_close": 100.0, "as_of": "2026-06-12"})
    assert (m["high_52w"], m["low_52w"], m["day_pct"], m["ytd_pct"]) == (120.0, 80.0, pytest.approx(20), pytest.approx(50))
    assert m["dates"] == sorted(set(m["dates"])) and m["values"][-1] == 120.0
