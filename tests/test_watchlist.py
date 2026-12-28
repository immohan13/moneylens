from datetime import date

import pytest

from pipeline import manage, serve, watchlist

STOCK = {"symbol": "amzn", "exchange": "US", "name": "Amazon.com,  Inc"}


def test_add_and_remove(tmp_path):
    assert watchlist.load(tmp_path) == []
    added = watchlist.add(tmp_path, STOCK, date(2026, 6, 1))
    assert added == {"symbol": "AMZN", "exchange": "US", "name": "Amazon.com, Inc", "added": "2026-06-01", "id": "US-AMZN"}
    watchlist.add(tmp_path, {"symbol": "AMZN", "exchange": "NSE", "name": "Same letters, another company"})
    assert [r["id"] for r in watchlist.load(tmp_path)] == ["US-AMZN", "NSE-AMZN"]
    with pytest.raises(ValueError, match="already"):
        watchlist.add(tmp_path, STOCK)
    watchlist.remove(tmp_path, "US-AMZN")
    assert [r["id"] for r in watchlist.load(tmp_path)] == ["NSE-AMZN"]
    with pytest.raises(ValueError, match="isn't on"):
        watchlist.remove(tmp_path, "US-AMZN")
    assert list((tmp_path / ".cache" / "backups").rglob("watchlist.csv"))


@pytest.mark.parametrize("bad", [{}, {"symbol": "", "exchange": "US"}, {"symbol": "../x", "exchange": "US"}, {"symbol": "=1+1", "exchange": "US"}, {"symbol": "AAA", "exchange": "LSE"}])
def test_only_real_looking_stocks_can_be_added(tmp_path, bad):
    with pytest.raises(ValueError):
        watchlist.add(tmp_path, bad)
    assert not (tmp_path / "watchlist.csv").exists()


def test_list_has_a_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(watchlist, "MAX_STOCKS", 1)
    watchlist.add(tmp_path, STOCK)
    with pytest.raises(ValueError, match="remove one"):
        watchlist.add(tmp_path, {**STOCK, "symbol": "BBB"})


def test_change_since_added_starts_at_that_days_close():
    chart = {"dates": ["2026-06-11", "2026-06-12", "2026-06-15"], "values": [90.0, 100.0, 110.0]}
    assert watchlist.since_added(chart, 110.0, "2026-06-12") == pytest.approx(10)
    assert watchlist.since_added(chart, 110.0, "2026-06-14") == pytest.approx(10)  # a Sunday: from Friday's close
    assert watchlist.since_added(chart, 110.0, "2020-01-01") is None and watchlist.since_added(None, 110.0, "2026-06-12") is None


def test_a_new_stock_has_its_own_numbers_right_away(monkeypatch):
    q = {"price": 110.0, "prev_close": 100.0, "as_of": "2026-06-15", "spark": [1, 2], "change_1m_pct": 3.0, "high_52w": 120.0, "hist": {"2026-06-05": 90.0, "2026-06-12": 100.0}}
    monkeypatch.setattr(watchlist.prices, "fetch_quotes", lambda hs: ({hs[0].id: q}, 90))
    row = {"symbol": "AMZN", "exchange": "US", "name": "Amazon", "added": "2026-06-15"}
    got = watchlist.quick_row(row)
    assert (got["price"], got["day_change_pct"], got["since_added_pct"], got["change_1m_pct"], got["currency"]) == (110.0, pytest.approx(10), 0, 3.0, "USD")
    assert watchlist.quick_row({**row, "added": "2026-06-12"})["since_added_pct"] == pytest.approx(10)
    monkeypatch.setattr(watchlist.prices, "fetch_quotes", lambda hs: ({}, 90))
    assert watchlist.quick_row(row) is None


def test_a_portfolio_cannot_take_the_name_of_an_app_tab(tmp_path):
    (tmp_path / "holdings.csv").write_text("portfolio,symbol,exchange,name,quantity,avg_cost\nMine,AAPL,US,Apple,1,1\n", encoding="utf-8")
    for name in ("Watchlist", "markets", " All "):
        with pytest.raises(manage.ManageError, match="another tab"):
            manage.portfolio_create(name, root=tmp_path)
        with pytest.raises(manage.ManageError, match="another tab"):
            manage.portfolio_rename("Mine", name, root=tmp_path)


def test_a_stock_added_during_a_refresh_gets_its_turn(monkeypatch, tmp_path):
    ran = []
    site = serve.Site("", tmp_path, tmp_path, tmp_path)

    def rebuild(s, symbols):
        ran.append(symbols)
        if len(ran) == 1:
            serve._start_or_queue(site, ["AMZN"])  # added while the first one runs
        assert site.job["state"] == "running"
        return {"state": "done", "message": ""}

    monkeypatch.setattr(serve, "_rebuild", rebuild)
    site.job["state"] = "running"
    serve._refresh(site, [])
    assert ran == [[], ["AMZN"]] and site.job["state"] == "done"
