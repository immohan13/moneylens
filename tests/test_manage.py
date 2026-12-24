import csv
from datetime import date

import pytest
import yaml

from pipeline import manage
from pipeline.manage import ManageError


@pytest.fixture
def root(tmp_path):
    return tmp_path


def rows(path):
    return list(csv.DictReader(open(path, encoding="utf-8")))


def test_create_add_holding_rename_reorder_delete(root):
    manage.portfolio_create("Brokerage", root=root)
    manage.portfolio_create("Retirement", root=root)
    assert [p["name"] for p in manage.state(root)["portfolios"]] == ["Brokerage", "Retirement"]

    manage.holding_upsert("Retirement", {"symbol": "vti", "exchange": "US", "quantity": "10", "avg_cost": "200"}, root=root)
    manage.holding_upsert("Brokerage", {"symbol": "AAPL", "exchange": "US", "quantity": "5", "avg_cost": "150"}, root=root)
    with pytest.raises(ManageError):
        manage.holding_upsert("Brokerage", {"symbol": "AAPL", "exchange": "US", "quantity": "1", "avg_cost": "1"}, root=root)
    # Edit in place via `original`.
    manage.holding_upsert("Brokerage", {"symbol": "AAPL", "exchange": "US", "quantity": "7", "avg_cost": "150"}, original={"portfolio": "Brokerage", "exchange": "US", "symbol": "AAPL"}, root=root)

    manage.portfolio_rename("Brokerage", "Taxable", root=root)
    manage.portfolio_reorder(["Taxable", "Retirement"], root=root)
    h = rows(root / "holdings.csv")
    assert [(r["portfolio"], r["symbol"], r["quantity"]) for r in h] == [("Taxable", "AAPL", "7"), ("Retirement", "VTI", "10")]

    manage.portfolio_delete("Retirement", root=root)
    assert [p["name"] for p in manage.state(root)["portfolios"]] == ["Taxable"]
    assert (root / ".cache" / "backups").exists()


def test_validation_rejects_bad_input(root):
    for bad in ({"symbol": "../x", "quantity": "1", "avg_cost": "1"}, {"symbol": "AAPL", "quantity": "0", "avg_cost": "1"},
                {"symbol": "AAPL", "quantity": "-2", "avg_cost": "1"}, {"symbol": "AAPL", "quantity": "1"}, {"symbol": "FND", "exchange": "FUND", "quantity": "1", "cost_basis_usd": "5"}):
        with pytest.raises(ManageError):
            manage.holding_upsert("P", bad, root=root)
    with pytest.raises(ManageError):
        manage.portfolio_create("<script>", root=root)


def test_special_assets(root):
    manage.holding_upsert("Gold", {"symbol": "GOLD", "exchange": "COMMODITY", "quantity": "3", "avg_cost": "2400", "yf_symbol": "GC=F"}, root=root)
    manage.holding_upsert("401k", {"symbol": "TDF2050", "exchange": "FUND", "quantity": "100", "cost_basis_usd": "9000", "price": "95", "contrib_start": "2024-01", "proxy": "spy"}, root=root)
    manage.holding_upsert("Cash", {"symbol": "USD", "exchange": "CASH", "quantity": "5000"}, root=root)
    h = {r["symbol"]: r for r in rows(root / "holdings.csv")}
    assert h["GOLD"]["type"] == "commodity" and h["TDF2050"]["type"] == "fund" and h["TDF2050"]["proxy"] == "SPY"
    assert (h["USD"]["price"], h["USD"]["cost_basis_usd"]) == ("1", "5000")


def test_transactions_keep_holding_quantity_in_sync(root):
    manage.holding_upsert("P", {"symbol": "AAPL", "exchange": "US", "quantity": "5", "avg_cost": "150"}, root=root)
    manage.txn_add("P", {"symbol": "AAPL", "exchange": "US", "type": "BUY", "date": "2026-01-02", "shares": "3", "price": "160"}, root=root)
    assert rows(root / "holdings.csv")[0]["quantity"] == "8"
    assert rows(root / "holdings.csv")[0]["avg_cost"] == "153.7500"  # (5*150 + 3*160) / 8
    t = manage.state(root)["portfolios"][0]["transactions"][0]
    assert (t["Ticker"], t["Total Cost (USD)"]) == ("NYSE:AAPL", "480.00")
    manage.txn_delete(t["id"], root=root)
    assert (rows(root / "holdings.csv")[0]["quantity"], rows(root / "holdings.csv")[0]["avg_cost"]) == ("5", "150.0000")
    with pytest.raises(ManageError):
        manage.txn_add("P", {"symbol": "AAPL", "exchange": "US", "type": "HOLD", "date": "2026-01-02", "shares": "1", "price": "1"}, root=root)
    with pytest.raises(ManageError):
        manage.txn_add("P", {"symbol": "AAPL", "exchange": "US", "type": "BUY", "date": "2999-01-01", "shares": "1", "price": "1"}, root=root)


def test_inr_trades_update_usd_cost_basis(root, monkeypatch):
    monkeypatch.setattr(manage, "_usd_inr", lambda: 80.0)
    manage.holding_upsert("India", {"symbol": "INFY", "exchange": "NSE", "quantity": "10", "cost_basis_usd": "200"}, root=root)
    manage.txn_add("India", {"symbol": "INFY", "exchange": "NSE", "type": "BUY", "date": "2026-01-02", "shares": "10", "price": "1600"}, root=root)
    h = rows(root / "holdings.csv")[0]
    assert (h["quantity"], h["cost_basis_usd"]) == ("20", "400.00")  # + 16000 INR / 80
    manage.txn_add("India", {"symbol": "INFY", "exchange": "NSE", "type": "SELL", "date": "2026-01-03", "shares": "5", "price": "2000"}, root=root)
    h = rows(root / "holdings.csv")[0]
    assert (h["quantity"], h["cost_basis_usd"]) == ("15", "300.00")  # average cost unchanged by a sale


def test_inr_transaction_currency(root):
    manage.txn_add("India", {"symbol": "INFY", "exchange": "NSE", "type": "BUY", "date": "2026-01-02", "shares": "10", "price": "1500"}, root=root)
    t = rows(root / "transactions.csv")[0]
    assert (t["Ticker"], t["Currency"]) == ("NSE:INFY", "INR")


def test_personal_save_round_trip(root):
    manage.personal_save({
        "home": {"name": "Home", "purchase_price": 500000, "purchase_date": "2024-06-01", "down_payment": 100000,
                 "estimates": [{"source": "Zillow", "value": 510000, "as_of": "2026-12-01"}], "monthly_costs": {"HOA": 300}},
        "loans": [{"name": "Car loan", "secures": "vehicle", "original_amount": 30000, "rate_pct": 4, "term_months": 60, "first_payment": "2024-02-15", "payment": 552.5, "balance": 14000}],
        "vehicles": [{"name": "Sedan", "purchase_price": 30000, "purchase_date": "2024-01-15", "loan": "car_loan"}],
    }, root=root)
    saved = yaml.safe_load((root / "personal.yaml").read_text(encoding="utf-8"))
    assert saved["loans"][0]["id"] == "car_loan" and saved["vehicles"][0]["loan"] == "car_loan"
    assert saved["home"]["monthly_costs"] == {"hoa": 300.0}
    with pytest.raises(ManageError):
        manage.personal_save({"vehicles": [{"name": "X", "purchase_price": 1, "purchase_date": "2024-01-01", "loan": "missing"}]}, root=root)


def test_personal_save_keeps_cds_and_records_past_house_values(root):
    home = {"name": "Home", "purchase_price": 500000, "purchase_date": "2024-06-01", "down_payment": 100000,
            "estimates": [{"source": "A", "value": 510000, "as_of": "2026-01-01"}, {"source": "B", "value": 520000, "as_of": "2026-01-05"}]}
    cd = {"name": "CD", "amount": 10000, "rate_pct": 4, "term_months": 12, "open_date": "2026-01-01"}
    manage.personal_save({"home": home, "deposits": [cd]}, root=root)
    load = lambda: yaml.safe_load((root / "personal.yaml").read_text(encoding="utf-8"))  # noqa: E731
    assert "value_history" not in load()["home"] and load()["deposits"][0]["compounding"] == "monthly"

    home["estimates"] = [{"source": "A", "value": 530000, "as_of": "2026-06-01"}]
    manage.personal_save({"home": home, "deposits": [cd]}, root=root)
    assert load()["home"]["value_history"] == [{"date": "2026-01-05", "value": 515000.0}]
    with pytest.raises(ManageError):
        manage.personal_save({"deposits": [{**cd, "open_date": ""}]}, root=root)


def test_new_fund_price_is_dated_today_and_an_untouched_one_keeps_its_date(root):
    fund = {"symbol": "TDF2050", "exchange": "FUND", "quantity": "567.8912", "cost_basis_usd": "9000", "price": "95"}
    manage.holding_upsert("401k", fund, root=root)
    path, today = root / "holdings.csv", date.today().isoformat()

    def row():
        return next(r for r in csv.DictReader(path.open(encoding="utf-8")) if r["symbol"] == "TDF2050")

    assert (row()["price_date"], row()["quantity"]) == (today, "567.8912")
    path.write_text(path.read_text(encoding="utf-8").replace(today, "2026-01-02"), encoding="utf-8")
    original = {"portfolio": "401k", "exchange": "FUND", "symbol": "TDF2050"}
    manage.holding_upsert("401k", {**fund, "quantity": "570"}, original, root=root)
    assert row()["price_date"] == "2026-01-02"
    manage.holding_upsert("401k", {**fund, "price": "97.5"}, original, root=root)
    assert row()["price_date"] == today
