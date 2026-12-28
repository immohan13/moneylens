import pytest

from pipeline.history import balance_history, value_history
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


def test_chart_ends_at_the_dashboards_own_value():
    h = Holding("P", "AAA", "NSE", "A", 10, None, None)
    hist = {"2026-01-02": 100.0, "2026-01-09": 100.0, "2026-01-16": 100.0, "2026-01-23": 100.0}
    points = value_history([h], {h.id: {"hist": hist}}, {"2026-01-02": 90.0}, {h.key: 11.5})["P"]
    assert [p["value"] for p in points] == [11.11, 11.11, 11.11, 11.5]  # today's exchange rate and price, not the week's


def test_balance_history_counts_only_units_bought_so_far():
    lots = [{"date": "2026-01-01", "type": "BUY", "shares": 10, "price": 5.0}, {"date": "2026-01-14", "type": "BUY", "shares": 10, "price": 6.0}]
    fund = Holding("Plan", "FND", "FUND", "F", 20, None, 110.0, asset_type="fund", lots=lots, lots_complete=True)
    stock = Holding("P", "AAA", "US", "A", 1, None, None)
    hist = {"2026-01-02": 5.0, "2026-01-09": 5.5, "2026-01-16": 6.0, "2026-01-23": 7.0}
    out = balance_history([fund, stock], {fund.id: {"hist": hist}, stock.id: {"hist": hist}})
    assert list(out) == ["Plan"]
    assert [(p["value"], p["paid"]) for p in out["Plan"]] == [(50.0, 50.0), (55.0, 50.0), (120.0, 110.0), (140.0, 110.0)]


def test_past_value_counts_only_shares_held_then():
    # Today's 30 shares were never worth 30 x 100: on the day of that price there were only 10.
    lots = [{"date": "2026-01-01", "type": "BUY", "shares": 10, "price": 90.0}, {"date": "2026-01-14", "type": "SELL", "shares": 5, "price": 60.0}, {"date": "2026-01-20", "type": "BUY", "shares": 25, "price": 40.0, "total": 1001.0}]
    stock = Holding("P", "AAA", "US", "A", 30, None, None, lots=lots, lots_complete=True)
    undated = Holding("Q", "BBB", "US", "B", 30, None, None)
    rupees = Holding("R", "CCC", "NSE", "C", 30, None, None, lots=lots, lots_complete=True)
    hist = {"hist": {"2025-12-26": 120.0, "2026-01-02": 100.0, "2026-01-09": 95.0, "2026-01-16": 60.0, "2026-01-23": 40.0}}
    out = balance_history([stock, undated, rupees], {h.id: hist for h in (stock, undated, rupees)})
    assert list(out) == ["P"]  # the others don't have what it takes
    assert [(p["date"], p["value"], p["paid"]) for p in out["P"]] == [("2026-01-02", 1000.0, 900.0), ("2026-01-09", 950.0, 900.0), ("2026-01-16", 300.0, 450.0), ("2026-01-23", 1200.0, 1451.0)]


def test_balance_carries_a_funds_last_price_into_a_new_week():
    lots = [{"date": "2026-01-01", "type": "BUY", "shares": 1, "price": 10.0}]
    fund, stock = (Holding("P", s, "US", s, 1, None, None, lots=lots, lots_complete=True) for s in ("FND", "AAA"))
    weeks = {"2026-01-02": 10.0, "2026-01-09": 11.0, "2026-01-16": 12.0, "2026-01-23": 13.0}
    out = balance_history([fund, stock], {fund.id: {"hist": weeks}, stock.id: {"hist": {**weeks, "2026-01-30": 20.0}}})
    assert out["P"][-1] == {"date": "2026-01-30", "value": 33.0, "paid": 20.0}


def test_fund_price_follows_its_benchmark_after_the_day_it_was_read():
    import pandas as pd

    from pipeline.prices import track_proxy

    proxy = pd.Series([100.0, 110.0, 120.0, 126.0], index=pd.to_datetime(["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05"]))
    q = track_proxy(proxy, {"2026-03-02": 20.0}, 24.0, "2026-03-04")
    assert (round(q["price"], 4), round(q["prev_close"], 4)) == (25.2, 24.0)  # +5% like the benchmark
    assert round(q["spark"][0], 4) == 20.0  # and through the real price paid on Mar 2
    assert round(track_proxy(proxy, {}, 24.0, None)["price"], 4) == 24.0  # undated prices are taken as current


def test_single_close_still_gives_a_price():
    import pandas as pd

    from pipeline.prices import _quote_from_series

    q = _quote_from_series(pd.Series([None, 370.0], index=pd.to_datetime(["2026-12-23", "2026-12-24"])))
    assert (q["price"], q["prev_close"], q["change_1y_pct"], q["hist"]) == (370.0, 370.0, None, {"2026-12-25": 370.0})
    assert _quote_from_series(pd.Series([None], index=pd.to_datetime(["2026-12-24"]), dtype=float)) is None


def test_session_missing_from_the_daily_list_comes_from_the_live_quote():
    import pandas as pd

    from pipeline.prices import _with_live

    daily = pd.Series([90.0, 100.0, None], index=pd.to_datetime(["2026-12-22", "2026-12-23", "2026-12-24"]))
    live = {"date": "2026-12-24", "price": 97.0, "prev_close": 100.0}
    q = _with_live(daily, live)
    assert (q["price"], q["prev_close"], q["as_of"]) == (97.0, 100.0, "2026-12-24")  # a fall, not the day before's rise
    stale = {"date": "2024-07-24", "price": 50.0, "prev_close": 49.0}
    assert (_with_live(daily, stale)["price"], _with_live(daily, None)["price"]) == (100.0, 100.0)
    assert _with_live(None, live)["price"] == 97.0 and _with_live(None, None) is None


def test_previous_close_survives_the_evening_rollover_and_missing_days():
    import pandas as pd

    from pipeline.prices import _with_live

    daily = pd.Series([90.0, 100.0, 104.0], index=pd.to_datetime(["2026-12-22", "2026-12-23", "2026-12-24"]))
    rolled = {"date": "2026-12-24", "price": 104.0, "prev_close": 104.0}  # gold, hours after it settled
    assert _with_live(daily, rolled)["prev_close"] == 100.0
    gap = {"date": "2026-12-24", "price": 104.0, "prev_close": 101.0}
    assert _with_live(daily.drop(pd.Timestamp("2026-12-23")), gap)["prev_close"] == 101.0  # not the close from two days earlier


def test_only_the_latest_session_counts_as_todays_change():
    from pipeline.prices import settle_day_changes

    def quote(as_of, source="yahoo"):
        return {"price": 110.0, "prev_close": 100.0, "as_of": as_of, "source": source}

    quotes = {"us": quote("2026-12-24"), "fund": quote("2026-12-23", "manual"), "in": quote("2026-12-23"), "bond": quote("2026-12-10", "manual"), "undated": quote(None, "manual")}
    settle_day_changes(quotes, {"us": "US", "fund": "US", "in": "IN", "bond": "IN", "undated": "US"})
    change = {k: q["price"] - q["prev_close"] for k, q in quotes.items()}
    assert change == {"us": 10.0, "fund": 0.0, "in": 10.0, "bond": 0.0, "undated": 10.0}  # each market keeps its own calendar
    assert [k for k, q in quotes.items() if q["late"]] == ["fund", "bond"]


@pytest.mark.parametrize("bse_works", [True, False])
def test_india_when_live_quotes_fail(monkeypatch, bse_works):
    import pandas as pd

    from pipeline import prices

    held = [Holding("P", f"S{i}", "NSE", "S", 1, 1.0, None) for i in range(5)] + [Holding("P", "AAA", "US", "A", 1, 1.0, None)]
    days = pd.to_datetime(["2026-12-22", "2026-12-23", "2026-12-24"])
    table = {("Close", h.yf_symbol): [90.0, 100.0, None if h.market == "IN" else 101.0] for h in held} | {("Close", "INR=X"): [90.0] * 3}
    monkeypatch.setattr(prices.yf, "download", lambda *a, **k: pd.DataFrame(table, index=days))
    monkeypatch.setattr(prices, "live_quotes", lambda symbols: {})
    monkeypatch.setattr(prices.nse, "quotes", lambda symbols: {})
    monkeypatch.setattr(prices, "_bse_session", lambda holdings: "2026-12-24")  # BSE says the market traded
    fresh = {"price": 97.0, "prev_close": 100.0, "as_of": "2026-12-24", "spark": [], "source": "bse"}
    monkeypatch.setattr(prices, "_bse_quote", lambda h: dict(fresh) if bse_works else None)
    quotes, _ = prices.fetch_quotes(held)
    changes = {quotes[h.id]["price"] - quotes[h.id]["prev_close"] for h in held if h.market == "IN"}
    warnings = prices.behind(quotes, held)
    if bse_works:
        assert changes == {-3.0} and warnings == []
    else:
        assert changes == {0.0}  # never the day before's +10
        assert len(warnings) == 1 and "5 of 5 India prices are still from 2026-12-23" in warnings[0]


def test_nse_checks_yahoo_fills_its_gaps_and_prices_gold_bonds(monkeypatch):
    import pandas as pd

    from pipeline import prices

    ok, wrong, missing = (Holding("P", s, "NSE", s, 1, 1.0, None) for s in ("OK", "WRONG", "MISSING"))
    bond = Holding("P", "BOND-GB", "NSE", "Gold bond", 1, 1.0, None, asset_type="commodity", manual_price=50.0, manual_price_date="2026-12-01")
    days = pd.to_datetime(["2026-12-23", "2026-12-24"])
    table = {("Close", "OK.NS"): [100.0, 102.0], ("Close", "WRONG.NS"): [100.0, 51.0], ("Close", "MISSING.NS"): [100.0, None], ("Close", "INR=X"): [90.0, 90.0]}
    monkeypatch.setattr(prices.yf, "download", lambda *a, **k: pd.DataFrame(table, index=days))
    monkeypatch.setattr(prices, "live_quotes", lambda symbols: {})
    monkeypatch.setattr(prices, "_bse_session", lambda holdings: "")
    answers = {"OK": 102.6, "WRONG": 102.0, "MISSING": 97.0, "BOND-GB": 60.0}
    monkeypatch.setattr(prices.nse, "quotes", lambda symbols: {s: {"date": "2026-12-24", "price": answers[s], "prev_close": 100.0} for s in symbols})
    held = [ok, wrong, missing, bond]
    q, _ = prices.fetch_quotes(held)
    assert [q[h.id]["price"] for h in held] == [102.0, 102.0, 97.0, 60.0]  # small gaps keep Yahoo's official close
    assert not any(x["late"] for x in q.values())
    assert prices.behind(q, held) == ["WRONG: Yahoo says 51.00 but NSE says 102.00. Showing NSE's."]

    monkeypatch.setattr(prices.nse, "quotes", lambda symbols: {})
    assert prices.fetch_quotes([ok, bond])[0][bond.id]["price"] == 50.0  # NSE down: back to the typed-in price


def test_nse_quote_reading_and_giving_up_during_an_outage(monkeypatch):
    import json
    from types import SimpleNamespace

    from pipeline import nse

    asked = []

    def post(url, json: dict, **_):
        name = json["params"]["arguments"]["symbol"]
        asked.append(name)
        stock = {"symbol": name, "lastTradedPrice": 12455.0, "preClosePrice": 12312.54, "latestTimestamp": "2026-12-24 16:00:28"}
        body = dumps({"result": {"content": [{"type": "text", "text": dumps({"stock": stock})}]}})
        return SimpleNamespace(text=f"event: message\ndata: {body}\n", raise_for_status=lambda: None)

    dumps = json.dumps
    monkeypatch.setattr(nse.requests, "post", post)
    assert nse.quotes(["BOND-GB"]) == {"BOND-GB": {"date": "2026-12-24", "price": 12455.0, "prev_close": 12312.54}}
    assert asked == ["BOND"]

    def down(*a, **k):
        asked.append("x")
        raise nse.requests.ConnectionError

    asked.clear()
    monkeypatch.setattr(nse.requests, "post", down)
    assert nse.quotes([f"S{i}" for i in range(60)]) == {} and len(asked) < 12


def test_gifted_stock_joins_the_balance_chart_from_the_day_it_arrives():
    fund = Holding("Plan", "FND", "FUND", "F", 10, None, 50.0, asset_type="fund", lots=[{"date": "2026-01-01", "type": "BUY", "shares": 10, "price": 5.0}], lots_complete=True)
    gift = Holding("Plan", "GFT", "US", "G", 2, None, 40.0, lots=[{"date": "2026-01-20", "type": "BUY", "shares": 2, "price": 20.0}], lots_complete=True)
    weeks = ["2026-01-02", "2026-01-09", "2026-01-16", "2026-01-23"]
    quotes = {fund.id: {"hist": dict.fromkeys(weeks, 5.0)}, gift.id: {"hist": dict.fromkeys(weeks[2:], 25.0)}}  # it listed in week 3
    points = balance_history([fund, gift], quotes)["Plan"]
    assert [(p["value"], p["paid"]) for p in points] == [(50.0, 50.0)] * 3 + [(100.0, 90.0)]
    trades = Holding("Stocks", "GFT", "US", "G", 2, None, 40.0, lots=gift.lots, lots_complete=True)
    assert "Stocks" not in balance_history([trades], quotes)  # an ordinary stock tab keeps its usual chart


def test_benchmark_of_a_fund_is_brought_up_to_date_like_a_stock():
    import pandas as pd

    from pipeline.prices import _extend

    days = pd.to_datetime(["2026-12-22", "2026-12-23", "2026-12-24"])
    close, adjusted = pd.Series([99.0, 100.0, None], index=days), pd.Series([49.5, 50.0, None], index=days)
    s = _extend(adjusted, close, {"date": "2026-12-24", "price": 101.0, "prev_close": 100.0})
    assert (s.index[-1].strftime("%Y-%m-%d"), s.iloc[-1]) == ("2026-12-24", 50.5)
    same = _extend(adjusted, close, {"date": "2026-12-24", "price": 100.0, "prev_close": 99.0})  # last evening's price, today's date
    assert same.index[-1] == days[1]
    assert _extend(adjusted, close, None).index[-1] == days[1]


def test_holding_without_any_price_keeps_its_last_one():
    from pipeline.prices import fill_from_last_time

    held = [Holding("P", s, "BSE", s, 10, 1.0, None) for s in ("500001", "500002", "500003")]
    quotes = {held[0].id: {"price": 5.0}}
    saved = {held[1].id: {"price": 40.0, "prev_close": 39.0, "as_of": "2026-12-23", "source": "bse"}}
    warnings = fill_from_last_time(quotes, held, saved.get)
    q = quotes[held[1].id]
    assert (q["price"], q["prev_close"], q["late"], q["as_of"]) == (40.0, 40.0, True, "2026-12-23")  # counted, but no change today
    assert held[2].id not in quotes and quotes[held[0].id] == {"price": 5.0}
    assert ["500002" in warnings[0] and "from 2026-12-23" in warnings[0], "500003" in warnings[1] and "isn't counted" in warnings[1]] == [True, True]


def test_bse_quote_is_tried_again_after_an_error_page(monkeypatch):
    from pipeline import bse

    answers = iter([ValueError("error page"), {"CurrRate": {}}])

    def get(*_):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(bse, "_get", get)
    monkeypatch.setattr(bse.time, "sleep", lambda s: None)
    assert bse.quote("500001") == {"CurrRate": {}}
