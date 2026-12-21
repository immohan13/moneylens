from datetime import date

from pipeline.returns import position_flows, summarize, xirr


def test_xirr_one_year_doubling():
    assert abs(xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), 200)]) - 1.0) < 1e-4


def test_xirr_needs_both_signs():
    assert xirr([(date(2025, 1, 1), -100)]) is None


def test_position_flows_exact_and_approx():
    today = date(2026, 1, 1)
    lots = [{"date": "2025-01-01", "type": "BUY", "shares": 10, "price": 10}]
    flows, approx = position_flows(lots, "2025-01-01", 100, 110, today)
    assert not approx and flows == [(date(2025, 1, 1), -100.0), (today, 110)]
    flows, approx = position_flows(lots + [{"date": "", "type": "UNTRACKED", "shares": 5, "price": 10}], "2025-01-01", 150, 165, today)
    assert approx and flows[1] == (date(2025, 1, 1), -50.0)
    assert position_flows([], None, 100, 110, today) is None


def test_contrib_start_spreads_cost_monthly():
    flows, approx = position_flows([], None, 300, 330, date(2026, 3, 20), contrib_start="2026-01")
    assert approx and [cf for _, cf in flows] == [-100, -100, -100, 330]
    assert flows[0][0] == date(2026, 1, 15)


def test_local_currency_lots_rescaled_to_usd_cost():
    lots = [{"date": "2025-01-01", "type": "BUY", "shares": 10, "price": 900}, {"date": "2025-07-01", "type": "BUY", "shares": 10, "price": 900}]
    flows, approx = position_flows(lots, "2025-01-01", 200, 220, date(2026, 1, 1))
    assert not approx and [cf for _, cf in flows] == [-100, -100, 220]


def test_summary_requires_dates_for_all_positions():
    today = date(2026, 1, 1)
    dated = position_flows([], "2025-01-01", 100, 110, today)
    assert summarize([dated, None], today)["xirr_pct"] is None
    s = summarize([dated], today)
    assert s["holding_days"] == 365 and s["xirr_approx"] and abs(s["xirr_pct"] - 10.0) < 0.01
