# Importing from brokers and portals

Open the dashboard, click **Import** (top-right of the header), drop in an export file, check the preview, pick a portfolio name and import. The importer:

- auto-detects the source from the file's header row (you can override it in **1. Source**)
- keeps only symbol/ISIN, name, exchange, quantity, cost, date, side, price, amount and currency; everything else (account numbers, names, balances) is discarded
- skips cash, money-market, pending-activity, subtotal/total rows and non-stock rows (futures, forex, dividends)
- writes into your own `holdings.csv` / `transactions.csv` (git-ignored), **replacing only the rows of the portfolio you import into**, and keeps a backup in `.cache/backups/`
- refreshes prices, filings and news for the imported symbols, then updates the dashboard

The import API only runs on your computer (`.\run.ps1 -ServeOnly` or `.\run.ps1`); it isn't available on a static/GitHub Pages deployment. There's also a command line:

```powershell
python -m pipeline.importer path\to\export.csv --portfolio "Fidelity" --dry-run
python -m pipeline.importer export.csv --portfolio "My Broker" --map symbol="Ticker" --map quantity="Qty"
```

## Supported sources

Column layouts follow published sample files and open-source importers. Formats marked **partly verified** may vary between export versions; if detection misses, choose the source manually or use **Generic** and map columns.

| Source | Where to export | File | Imports as | Confidence |
| --- | --- | --- | --- | --- |
| Zerodha Console holdings | Console → Portfolio → Holdings → Download | CSV / XLSX | Holdings (avg price in INR) | Partly verified (columns `Symbol`, `Quantity Available`, `Average Price`) |
| Zerodha Console tradebook | Console → Reports → Tradebook → Equity → Download | CSV | Transactions (equity segment only) | Verified sample header |
| Groww holdings | Stocks → Holdings → Download statement | XLSX / CSV | Holdings; ISINs resolved to NSE symbols via BSE search | Partly verified |
| Groww order history | Reports → Stocks order history | XLSX / CSV | Transactions (cancelled/rejected orders skipped) | Partly verified |
| Google Finance | No native export; use the transactions table copied into CSV or a third-party exporter (`Symbol,Type,Date,Shares,Price,…`) | CSV | Transactions | Partly verified |
| Fidelity | Accounts → Positions → Download | CSV | Holdings (cost basis per share) | Verified sample header |
| Charles Schwab positions | Accounts → Positions → Export | CSV | Holdings | Partly verified |
| Charles Schwab transactions | Accounts → History → Export | CSV | Transactions (buys/sells only) | Verified sample header |
| Robinhood | Account → Reports and statements → Reports → Generate (account activity) | CSV | Transactions (buys/sells only) | Verified sample header |
| Interactive Brokers | Performance & Reports → Statements → Activity → CSV | CSV | Transactions from the `Trades` section (stocks only; side from quantity sign) | Verified sample header; Flex Queries are user-configurable, so use Generic for those |
| Anything else | Any CSV/XLSX table, or JSON (a list of objects, or an object containing one) | CSV / XLSX / JSON | Holdings or transactions (you choose) | Map columns in **2. Column mapping** |

## Holdings vs transactions

- **Holdings** files give quantity and average cost (fast, no dates). XIRR needs dates, so add `first_buy` or `contrib_start` in `holdings.csv` later if you want it.
- **Transactions** files give dated buys and sells. Positions, average cost, first-buy date and exact XIRR are derived from them.

You can import both for the same portfolio; when transactions net to the same quantity as the holdings snapshot, transactions supply the cost and dates.

## Notes

- Indian holdings priced in INR keep their INR average cost; values are converted to USD at the current rate. US positions are in USD.
- Non-USD foreign listings (e.g. IBKR trades in EUR) are imported with their native prices but valued as US tickers, so check those rows.
- Sources are tested with synthetic files shaped like published samples, not real account exports. If a real export doesn't parse, please open an issue with the header row only (no account data).
