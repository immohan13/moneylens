from pipeline.history import value_history
from pipeline.holdings import Holding


def test_value_history_converts_inr_and_holds_unpriced_flat():
    us = Holding("P", "AAA", "US", "A", 2, None, None)
    inr = Holding("P", "BBB", "NSE", "B", 10, None, None)
    fund = Holding("Q", "FND", "FUND", "F", 1, None, 50.0)
    quotes = {
        us.id: {"hist": {"2026-01-02": 10.0, "2026-01-09": 11.0, "2026-01-16": 12.0, "2026-01-23": 13.0}},
        inr.id: {"hist": {"2026-01-09": 100.0, "2026-01-16": 100.0, "2026-01-23": 200.0}},
        fund.id: {},
    }
    fx = {"2026-01-02": 100.0, "2026-01-16": 50.0}
    h = value_history([us, inr, fund], quotes, fx, {fund.key: 50.0})
    # BBB back-fills its first close before listing; FX switches from 100 to 50 on Jan 16.
    assert [p["value"] for p in h["P"]] == [30.0, 32.0, 44.0, 66.0]
    assert [p["value"] for p in h["Q"]] == [50.0] * 4
    assert h["All"][-1]["value"] == 116.0
