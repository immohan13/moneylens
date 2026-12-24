from pathlib import Path

from pipeline.holdings import Holding, merge
from pipeline.transactions import load_positions

HEADER = "Portfolio,Asset Name,Ticker,Type,Date,Shares,Price Per Share (USD),Total Cost (USD)\n"


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "tx.csv"
    p.write_text(HEADER + body, encoding="utf-8")
    return p


def test_average_cost_with_partial_sell(tmp_path):
    p = _write(tmp_path, "USA,X,NASDAQ:XYZ,BUY,2026-01-01,10,10,100\nUSA,X,NASDAQ:XYZ,BUY,2026-02-01,10,20,200\nUSA,X,NASDAQ:XYZ,SELL,2026-03-01,5,30,150\n")
    [pos] = load_positions(p)
    assert pos.quantity == 15
    assert pos.avg_cost == 15
    assert pos.realized == 75
    assert pos.first_buy == "2026-01-01"


def test_rows_sorted_by_date_and_bom_maps_to_bse(tmp_path):
    p = _write(tmp_path, "IN,Y,BOM:500001,SELL,2026-03-01,1,5,5\nIN,Y,BOM:500001,BUY,2026-01-01,4,2,8\n")
    [pos] = load_positions(p)
    assert (pos.exchange, pos.quantity, pos.first_buy) == ("BSE", 3, "2026-01-01")


def test_merge_keeps_snapshot_on_quantity_mismatch(tmp_path):
    p = _write(tmp_path, "USA,A,NYSE:AAA,BUY,2026-01-01,5,10,50\nUSA,B,NYSE:BBB,BUY,2026-01-01,2,10,20\n")
    snap = [
        Holding("USA", "AAA", "US", "A", 5, 99.0, None),
        Holding("USA", "BBB", "US", "B", 7, 11.0, None),
    ]
    out, warnings = merge(snap, load_positions(p))
    a, b = out
    assert (a.avg_cost, a.source) == (10, "transactions")
    assert (b.quantity, b.avg_cost, b.source, b.first_buy) == (7, 11.0, "holdings", "2026-01-01")
    assert len(warnings) == 1 and "BBB" in warnings[0]


def test_merge_adds_new_and_drops_closed_positions(tmp_path):
    p = _write(tmp_path, "USA,N,NYSE:NEW,BUY,2026-01-01,3,10,30\nUSA,C,NYSE:CLS,BUY,2026-01-01,3,10,30\nUSA,C,NYSE:CLS,SELL,2026-02-01,3,12,36\n")
    out, _ = merge([], load_positions(p))
    assert [h.symbol for h in out] == ["NEW"]


def test_untracked_lot_fills_gap_without_inventing_dates(tmp_path):
    p = _write(tmp_path, "USA,X,NYSE:XYZ,BUY,2026-02-01,10,20,200\nUSA,X,NYSE:XYZ,UNTRACKED,,5,,50\n")
    [pos] = load_positions(p)
    assert (pos.quantity, pos.cost, pos.first_buy, pos.last_trade) == (15, 250, "2026-02-01", "2026-02-01")


def test_merge_never_crosses_portfolios_for_shared_symbol(tmp_path):
    p = _write(tmp_path, "Other,A,NYSE:AAA,BUY,2026-01-01,5,10,50\n")
    snap = [Holding("P1", "AAA", "US", "A", 5, 99.0, None), Holding("P2", "AAA", "US", "A", 5, 98.0, None)]
    out, _ = merge(snap, load_positions(p))
    assert [(h.portfolio, h.avg_cost) for h in out] == [("P1", 99.0), ("P2", 98.0), ("Other", 10)]
    assert out[0].key != out[1].key and out[0].id == out[1].id


def test_fund_contributions_supply_dates_and_cost(tmp_path):
    p = _write(tmp_path, "401k,Fund,FUND:TDF,BUY,2026-01-15,2,50,100\n401k,Fund,FUND:TDF,BUY,2026-02-15,1,56,56\n")
    fund = Holding("401k", "TDF", "FUND", "Fund", 3, None, 999.0, manual_price=60.0)
    [h], warnings = merge([fund], load_positions(p))
    assert (h.avg_cost, h.manual_price, h.first_buy, h.lots_complete, warnings) == (52, 60.0, "2026-01-15", True, [])
