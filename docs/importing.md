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

## Connect Zerodha (no file needed)

**Import → Connect Zerodha** reads your holdings through Zerodha's official [Kite MCP server](https://mcp.kite.trade) (free, no API key).

1. Click **Connect Zerodha**, check that the consent page names *Money Lens (local, read-only)* and returns to `127.0.0.1`, then sign in on Kite's own page.
2. Pick a portfolio, tick every account that belongs to it, and click **Compare**. New, changed and missing stocks are listed; nothing is saved yet.
3. Click **Save**. Unchanged rows keep everything. Stocks that aren't in the account stay unless you tick **Remove**, which also deletes their saved trades. A backup goes to `.cache/backups/`.

Good to know:

- **Read-only.** The Kite server also has tools that place orders, GTTs and alerts. Money Lens has a fixed list of read calls (`READ_ONLY` in `pipeline/kite.py`) and refuses anything else.
- **Private.** Data goes from Zerodha to this computer and isn't sent to an AI model. Fetched holdings are saved in `accounts.json` (git-ignored, blocked by the pre-commit check). Your password is only ever typed on Kite's page, and the login token stays in memory and is never written to disk.
- **Sign in once.** Saved holdings survive restarts. Sign in again only to pick up new trades.
- **Several accounts.** Click **Sign in to Zerodha** again for each one (log out at kite.zerodha.com first if it reuses the same login). For a broker without a connection, such as Paytm Money, give it a name and choose its holdings file. Ticked accounts are added together; if the total is lower than the portfolio, you must confirm that no account is missing before saving.
- **No trade dates.** Kite only exposes today's trades, so XIRR still needs a Console tradebook import.
- **Costs.** When shares increase, the average price comes from Zerodha in INR and is converted at the current rate. When shares decrease, the existing USD cost is scaled down.
- **Same-day trades.** Delivery buys made today are included. Same-day sells are only flagged, so sync again the next day.

## Market data in AI chat (NSE MCP)

`.vscode/mcp.json` registers NSE's two official MCP servers, so Copilot Chat (agent mode) can answer questions such as "what splits or bonuses has INFY had?" in this workspace. They need no login and hold only public market data: `nse-bhavcopy` is end-of-day history, and `nse-market` is current-day data delayed 1 to 3 minutes. The dashboard itself doesn't use them.

NSE provides this data for information only: no commercial use and no AI training ([NSE MCP page](https://www.nse.in/nse-mcp)). Prices aren't adjusted for splits or bonuses.

> [!WARNING]
>
> The Kite server is deliberately not in `.vscode/mcp.json`. Adding `https://mcp.kite.trade/mcp` to an AI client shares your holdings with that AI and gives it order tools. Orders need your approval by default, but Zerodha says [GTT and alert changes don't go through that approval](https://mcp.kite.trade/reference/order-approvals/).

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
| Fidelity history | Accounts & Trade → Portfolio → one account → Activity & Orders → History → Download as CSV (about a year per file, up to 5 years back) | CSV | Transactions: stock and fund buys, sells and reinvestments. Options and money market rows are skipped; transfers, splits and stock awards are listed as warnings | Published sample |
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
