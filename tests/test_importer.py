import csv
import json

from pipeline import importer
from pipeline.importer import commit, parse_file, to_rows

ZERODHA_TRADEBOOK = """symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time,expiry_date
INFY,INE009A01021,2025-06-12,NSE,EQ,EQ,buy,false,10.000000,1450.50,1,2,2025-06-12T09:20:01,
INFY,INE009A01021,2025-07-01,NSE,EQ,EQ,sell,false,4.000000,1500.00,3,4,2025-07-01T10:00:00,
NIFTY25JUNFUT,,2025-06-12,NFO,FO,,buy,false,50,22000,5,6,2025-06-12T09:21:00,2025-06-26
"""

FIDELITY = """Account Number,Account Name,Symbol,Description,Quantity,Last Price,Last Price Change,Current Value,Today's Gain/Loss Dollar,Today's Gain/Loss Percent,Total Gain/Loss Dollar,Total Gain/Loss Percent,Percent Of Account,Cost Basis,Cost Basis Per Share,Type
X12345678,Individual,SPAXX**,HELD IN MONEY MARKET,,,,$1000.00,,,,,10%,,,Cash
X12345678,Individual,AAPL,APPLE INC,10,$190.00,+$1.00,$1900.00,+$10.00,+0.53%,+$100.00,+5.56%,90%,"$1,800.00",$180.00,Margin

"The data and information in this spreadsheet is provided to you solely for your use."
"Date downloaded Dec-20-2026 4:00 p.m ET"
"""

ROBINHOOD = """Activity Date,Process Date,Settle Date,Instrument,Description,Trans Code,Quantity,Price,Amount
1/5/2026,1/5/2026,1/6/2026,MSFT,"Microsoft
CUSIP: 594918104",Buy,2,$400.00,"($800.00)"
2/1/2026,2/1/2026,2/1/2026,MSFT,Cash Div: R/D 2026-01-20,CDIV,,,$1.66
3/2/2026,3/2/2026,3/3/2026,MSFT,Microsoft,Sell,1,$420.00,$420.00

,,,,,,,,,"The data provided is for informational purposes only."
"""

IBKR = """Statement,Header,Field Name,Field Value
Statement,Data,Period,"January 1, 2026 - December 31, 2026"
Trades,Header,DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,C. Price,Proceeds,Comm/Fee,Basis,Realized P/L,MTM P/L,Code
Trades,Data,Order,Stocks,USD,AAPL,"2026-01-05, 10:30:00",10,180,181,-1800,-1,1801,0,10,O
Trades,Data,Order,Stocks,USD,AAPL,"2026-03-05, 11:00:00",-4,200,199,800,-1,-720.4,78.6,-4,C
Trades,SubTotal,,Stocks,USD,AAPL,,6,,,-1000,-2,1080.6,78.6,6,
Trades,Data,Order,Forex,USD,EUR.USD,"2026-01-05, 10:00:00",1000,1.1,1.1,-1100,0,,0,0,
"""

SCHWAB_TXN = """"Transactions  for account XXXX-1234 as of 12/20/2026"
"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"
"12/01/2026 as of 11/30/2026","Buy","NVDA","NVIDIA CORP","5","$120.00","","-$600.00"
"12/02/2026","Qualified Dividend","NVDA","NVIDIA CORP","","","","$0.10"
"Transactions Total","","","","","","","-$599.90"
"""


def b(s: str) -> bytes:
    return s.encode("utf-8")


def test_zerodha_tradebook_keeps_equity_only():
    r = parse_file(b(ZERODHA_TRADEBOOK), "tradebook.csv")
    assert r.portal == "zerodha_tradebook" and r.skipped == 1
    assert [(x["side"], x["quantity"], x["date"]) for x in r.records] == [("BUY", 10, "2025-06-12"), ("SELL", 4, "2025-07-01")]
    _, txns, _ = to_rows(r, "India")
    assert txns[0]["Ticker"] == "NSE:INFY" and txns[0]["Currency"] == "INR"


def test_zerodha_holdings_xlsx_with_stale_dimension():
    import io
    import re
    import zipfile

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Equity"
    for row in (["Client ID", "AB1234"], ["Summary"], [], ["Symbol", "ISIN", "Sector", "Quantity Available", "Quantity Discrepant", "Average Price", "Previous Closing Price"],
                ["INFY", "INE009A01021", "IT", 10, 0, 1500.5, 1600], ["TCS", "INE467B01029", "IT", 2, 0, 3000, 3100]):
        ws.append(row)
    raw = io.BytesIO()
    wb.save(raw)
    # Zerodha Console files declare a 1x1 sheet; read-only openpyxl trusts that unless dimensions are reset.
    src, out = zipfile.ZipFile(io.BytesIO(raw.getvalue())), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1"', data)
            z.writestr(item, data)

    r = parse_file(out.getvalue(), "holdings-AB1234.xlsx")
    assert r.portal == "zerodha_holdings"
    assert [(x["symbol"], x["quantity"]) for x in r.records] == [("INFY", 10), ("TCS", 2)]


def test_fidelity_skips_cash_and_footer():
    r = parse_file(b(FIDELITY), "Portfolio_Positions.csv")
    assert r.portal == "fidelity_positions"
    assert [(x["symbol"], x["quantity"], x["avg_cost"]) for x in r.records] == [("AAPL", 10, 180.0)]
    holdings, _, _ = to_rows(r, "Brokerage")
    assert holdings == [{"portfolio": "Brokerage", "symbol": "AAPL", "exchange": "US", "name": "APPLE INC", "quantity": "10", "avg_cost": "180.0000"}]


def test_robinhood_parentheses_and_dividends():
    r = parse_file(b(ROBINHOOD), "activity.csv")
    assert r.portal == "robinhood_activity"
    assert [(x["side"], x["quantity"], x["amount"], x["date"]) for x in r.records] == [("BUY", 2, 800.0, "2026-01-05"), ("SELL", 1, 420.0, "2026-03-02")]
    assert not r.warnings


def test_ibkr_section_signed_quantities_stocks_only():
    r = parse_file(b(IBKR), "U1234567_activity.csv")
    assert r.portal == "ibkr_trades"
    assert [(x["side"], x["quantity"], x["date"]) for x in r.records] == [("BUY", 10, "2026-01-05"), ("SELL", 4, "2026-03-05")]


def test_schwab_transactions_preamble_as_of_and_total():
    r = parse_file(b(SCHWAB_TXN), "schwab.csv")
    assert r.portal == "schwab_transactions"
    assert [(x["symbol"], x["date"], x["price"]) for x in r.records] == [("NVDA", "2026-12-01", 120.0)]


def test_generic_json_guesses_columns():
    data = json.dumps({"positions": [{"ticker": "AAPL", "qty": 3, "avgPrice": 150}, {"ticker": "MSFT", "qty": 1, "avgPrice": 300}]})
    r = parse_file(b(data), "export.json")
    assert r.portal == "generic" and not r.needs_mapping
    assert [(x["symbol"], x["quantity"], x["avg_cost"]) for x in r.records] == [("AAPL", 3, 150.0), ("MSFT", 1, 300.0)]


def test_generic_needs_mapping_then_accepts_it():
    data = "Stock,Units Held\nAAPL,4\n"
    assert parse_file(b(data), "x.csv").needs_mapping
    r = parse_file(b(data), "x.csv", mapping={"symbol": "Stock", "quantity": "Units Held"})
    assert [(x["symbol"], x["quantity"]) for x in r.records] == [("AAPL", 4)]


def test_isin_only_rows_resolve_via_bse(monkeypatch):
    groww = "Stock Name,ISIN,Quantity,Average buy price,Buy value\nInfosys,INE009A01021,5,1400,7000\n"
    monkeypatch.setattr(importer, "_resolve_in", lambda rec, portal, w: ("INFY", "NSE"))
    r = parse_file(b(groww), "Stocks_Holdings.csv")
    holdings, _, _ = to_rows(r, "Groww")
    assert r.portal == "groww_holdings" and holdings[0]["symbol"] == "INFY" and holdings[0]["avg_cost"] == "1400.0000"


def test_commit_replaces_only_that_portfolio(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "CACHE", tmp_path / ".cache")
    (tmp_path / "holdings.csv").write_text("portfolio,symbol,exchange,name,quantity,avg_cost\nKeep,AAA,US,A,1,10\nBrokerage,OLD,US,Old,1,10\n", encoding="utf-8")
    out = commit([{"portfolio": "Brokerage", "symbol": "NEW", "exchange": "US", "name": "New", "quantity": "2", "avg_cost": "5"}], [], "Brokerage", root=tmp_path)
    rows = list(csv.DictReader(open(tmp_path / "holdings.csv", encoding="utf-8")))
    assert [(r["portfolio"], r["symbol"]) for r in rows] == [("Keep", "AAA"), ("Brokerage", "NEW")]
    assert out["backup"] and (tmp_path / ".cache" / "backups").exists()


def test_fidelity_history_month_first_dates_and_only_stock_trades():
    text = """

Run Date,Action,Symbol,Description,Type,Price ($),Quantity,Commission ($),Fees ($),Accrued Interest ($),Amount ($),Cash Balance ($),Settlement Date
05-06-2026,YOU BOUGHT APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,190.5,10,"","","",-1905,100,05-07-2026
06/08/2026,YOU SOLD APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,200,-4,"","","",800,900,06/09/2026
06-05-2026,REINVESTMENT VANGUARD S&P 500 ETF (VOO) (Cash),VOO,VANGUARD S&P 500 ETF,Cash,512.4,0.034,"","","",-17.42,49881.36,""
06-05-2026,DIVIDEND RECEIVED VANGUARD S&P 500 ETF (VOO) (Cash),VOO,VANGUARD S&P 500 ETF,Cash,"",0,"","","",17.42,49898.78,""
06-30-2026,REINVESTMENT FIDELITY GOVERNMENT MONEY MARKET (SPAXX) (Cash),SPAXX,FIDELITY GOVERNMENT MONEY MARKET,Cash,1,3.2,"","","",-3.2,1,""
07-14-2026,YOU SOLD OPENING TRANSACTION CALL (XLU) (Cash), -XLU260814C46,CALL (XLU) AUG 14 26 $46,Cash,0.72,-1,0.65,0.02,"",71.33,1,07-15-2026
08-31-2026,CONVERSION SHARES DEPOSITED MICROSOFT CORP (MSFT) (Cash),MSFT,MICROSOFT CORP,Cash,"",2,"","","",1000,1,""
07-15-2026,TRANSFERRED FROM VS X12345678 (MSFT) (Cash),MSFT,MICROSOFT CORP,Cash,"",25,"","","",0,1,""

"The data and information in this spreadsheet is provided to you solely for your use."
"""
    r = parse_file(b(text), "History_for_Account_X12345678.csv")
    assert r.portal == "fidelity_history"
    assert [(x["date"], x["side"], x["symbol"], x["quantity"], x["price"]) for x in r.records] == [
        ("2026-05-06", "BUY", "AAPL", 10, 190.5), ("2026-06-08", "SELL", "AAPL", 4, 200), ("2026-06-05", "BUY", "VOO", 0.034, 512.4), ("2026-08-31", "BUY", "MSFT", 2, 500),
    ]
    assert len(r.warnings) == 1 and r.warnings[0].startswith("MSFT: 25 shares") and "X12345678" not in r.warnings[0]
