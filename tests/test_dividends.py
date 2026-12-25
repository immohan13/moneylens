from datetime import date

from pipeline.dividends import summarize
from pipeline.holdings import Holding

TODAY = date(2026, 12, 24)


def _holding(portfolio, symbol, qty, exchange="US", lots=None):
    h = Holding(portfolio, symbol, exchange, symbol, qty, 10.0, None)
    if lots:
        h.lots, h.lots_complete, h.first_buy = [{"date": d, "type": t, "shares": s, "price": 10} for d, t, s in lots], True, min(d for d, _, _ in lots)
    return h


def test_estimates_use_shares_held_on_each_ex_date():
    h = _holding("P", "AAA", 15, lots=[("2026-01-10", "BUY", 10), ("2026-06-01", "BUY", 10), ("2026-08-01", "SELL", 5)])
    per = {h.id: {"2025-12-30": 9.0, "2026-03-01": 1.0, "2026-06-01": 1.0, "2026-09-01": 1.0, "2026-12-10": 1.0}}
    d = summarize([h], per, [], {}, 80.0, TODAY)["P"]
    # Not owned in Dec 2025; bought on the ex-date in June doesn't count; December isn't paid yet.
    assert (d["received"], d["pending"], d["estimated"]) == (10 + 10 + 15, 15, 35)
    assert d["forward"] == 13 * 15 and d["since"] == "2026-03-31"


def test_statement_payments_win_over_estimates_and_keep_withholding():
    h = _holding("P", "AAA", 10, lots=[("2026-01-10", "BUY", 10)])
    recorded = [{"portfolio": "P", "symbol": "AAA", "date": date(2026, 4, 5), "amount": 10.0, "withheld": 2.5}, {"portfolio": "P", "symbol": "SOLD", "date": date(2026, 6, 1), "amount": 4.0, "withheld": 0.0}]
    d = summarize([h], {h.id: {"2026-03-20": 1.0, "2026-10-01": 1.0}}, recorded, {}, 80.0, TODAY)
    assert d["P"]["received"] == 7.5 + 4 + 7.5  # recorded net + sold stock + October estimated after the same 25% tax
    assert (d["P"]["withheld"], d["P"]["estimated"], d["P"]["forward"], d["P"]["recorded"]) == (2.5, 7.5, 15, True)
    assert d["All"]["received"] == 19


def test_holdings_without_dates_cover_last_12_months_in_usd():
    h = _holding("IN", "BBB", 100, exchange="NSE")
    d = summarize([h], {h.id: {"2025-06-01": 50.0, "2026-06-01": 8.0}}, [], {}, 80.0, TODAY)["IN"]
    assert (d["received"], d["since"]) == (10, None)


def test_xirr_with_dividends_is_higher():
    h = _holding("P", "AAA", 10, lots=[("2025-12-24", "BUY", 10)])
    flows = {h.key: ([(date(2025, 12, 24), -100.0), (TODAY, 100.0)], False)}
    assert abs(summarize([h], {h.id: {"2026-06-01": 1.0}}, [], flows, 80.0, TODAY)["P"]["xirr_pct"] - 10.6) < 0.5


def test_gold_bond_interest_is_paid_every_six_months_from_issue():
    from datetime import date

    from pipeline.dividends import interest_payments, summarize
    from pipeline.holdings import Holding

    bond = Holding("Gold", "BOND", "NSE", "Gold bond", 10, 4000.0, None, asset_type="commodity", first_buy="2024-08-31", interest=90.0)
    today = date(2026, 3, 1)
    assert list(interest_payments(bond, today).values()) == [45.0] * 3  # Feb and Aug 2025, Feb 2026
    d = summarize([bond], {}, [], {}, 90.0, today)["Gold"]
    assert (d["received"], d["forward"], d["since"], d["recorded"]) == (15.0, 10.0, "2025-02-28", False)
    assert interest_payments(Holding("Gold", "BAR", "COMMODITY", "Bar", 1, 1.0, None), today) == {}
