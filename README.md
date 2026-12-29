# <img src="web/app/icon.svg" width="40" alt="" /> Money Lens

A personal finance dashboard for US and Indian (NSE/BSE) investors. It's like Google Finance, plus the research Google Finance doesn't give you: taste-ranked snippets from earnings call transcripts, quarterly results, investor presentations and annual reports; exchange filings (including insider/promoter disclosures); latest news; XIRR and 1-year returns; allocation, heatmap and value charts; a home and net-worth view with loan amortization; and optional AI insights (including fully local models).

No server required: a Python pipeline writes JSON, and a static Next.js app renders it.

```mermaid
flowchart LR
    H[holdings.csv + transactions.csv] --> P[pipeline.build]
    Y[Yahoo Finance prices] --> P
    B[BSE filings: transcripts, results, annual reports, SAST] --> P
    S[SEC EDGAR: 8-K earnings, 10-Q, 10-K/20-F] --> P
    N[Google News RSS + Yahoo news] --> P
    T[taste.yaml] --> P
    L[Optional LLM] --> P
    P --> J[web/public/data/*.json]
    J --> W[Next.js static dashboard]
```

> [!NOTE]
> This is a personal hobby project, built for fun and not for profit. It isn't affiliated with any broker or data provider, and nothing it shows is financial advice.

## Quick start (manual, local)

Prerequisites: Python 3.12+ and Node.js 20+.

```powershell
git clone https://github.com/immohan13/moneylens.git
cd moneylens
cd web; npm ci; cd ..          # one-time web dependencies
copy .env.example .env         # optional: AI provider, SEC_USER_AGENT
.\run.ps1                      # full refresh + build, then serves http://127.0.0.1:3000
.\run.ps1 -ServeOnly           # just serve the last build
.\run.ps1 -Demo                # also build a sample-data demo at /demo, to show the app without showing your data
.\run.ps1 -Quick               # prices + news only (seconds instead of minutes)
.\run.ps1 -Only AAPL,INFY
```

Out of the box it runs on the sample files (`*.example.csv`, `*.example.yaml`). To use your own data:

- **Manage** (header button): create, rename, reorder and delete portfolios; add stocks (symbol search across US, NSE and BSE), gold/commodities, funds/401k with a manual price, and cash; record dated buys and sells; and enter your home, loans and vehicles. Then click **Refresh dashboard**.
- **Import**: drop in an export from Zerodha, Groww, Google Finance, Fidelity, Schwab, Robinhood, Interactive Brokers or any CSV/JSON (see [docs/importing.md](docs/importing.md)).
- **Connect Zerodha** (on the Import page): read holdings through Zerodha's official Kite MCP server, compare, then save. Read-only; see [docs/importing.md](docs/importing.md#connect-zerodha-no-file-needed).
- Or edit `holdings.csv`, `transactions.csv`, `personal.yaml` and `taste.yaml` next to the samples (same format).

The first time you open it, create an account; it takes over the files in this folder. Everyone else needs an invite link from you (**Your account > Invite family**) and sees only their own portfolio. Email and password work right away; "Continue with Google" needs a free client ID. See [docs/sign-in.md](docs/sign-in.md).

Your files take priority over the samples and are git-ignored. Manage and Import write to them through a small API that only runs on your computer (`.\run.ps1` / `.\run.ps1 -ServeOnly`, bound to 127.0.0.1); each change keeps a backup in `.cache/backups/`.

The first full run downloads every transcript and annual report (roughly 15 minutes for 60 holdings). Extracted text and AI results are cached in `.cache/`, so later runs only process new filings.

> [!NOTE]
> Only the one-time `npm ci` in `web/` needs npm registry access. `run.ps1` invokes Next.js with `node` directly and serves with Python's `http.server`, so it never calls npm, npx or the registry (`web/.npmrc` also disables npm's update check). If your device blocks the public npm registry, point npm at your organization's approved feed before that first install.

## Your data

| File | Purpose |
| --- | --- |
| `holdings.csv` | Snapshot: `portfolio,symbol,exchange,name,quantity,avg_cost,cost_basis_usd`. `exchange` is `US`, `NSE` or `BSE` (BSE uses the numeric scrip code). Use `avg_cost` in the stock's currency or `cost_basis_usd`. Optional `bse_code` column for NSE symbols the BSE lookup can't resolve. Tabs appear in the order portfolios first appear in this file. Optional columns for non-stock holdings: `type` (`equity`, `commodity`, `fund`), `yf_symbol` (Yahoo ticker override, e.g. `GC=F` for gold), `price` / `prev_close` (manual price for funds with no public feed, such as 401k collective trusts), `price_date` (the day you read that price) with `proxy` (a public fund that moves like it, which then keeps the price current and fills in its chart) and `news_query`. For bonds that pay interest, `interest` is the yearly amount per unit, paid every six months from `first_buy`; it shows on the Dividends card. If a company split part of itself off into new shares, put that day in `demerged` (YYYY-MM-DD) so charts and 1-year returns don't show the drop as a loss. For XIRR on holdings without a transaction history, add `first_buy` (YYYY-MM-DD, treated as one purchase) or `contrib_start` (YYYY-MM, cost spread as equal monthly contributions); both are marked approximate. |
| `transactions.csv` | Google Finance transaction export (`Portfolio,Asset Name,Ticker,Type,Date,Shares,Price…,Total…`). When its net share count matches the snapshot it supplies the exact average cost, first-buy date and lot history; otherwise the snapshot wins and a warning is shown. Add an undated `UNTRACKED` row (shares + total cost) for older buys missing from the export. |
| `dividends.csv` | Optional dividends from your broker statements: `Portfolio,Symbol,Date,Amount (USD),Withheld (USD)`. Later or missing payments are estimated from dividend history and the shares held on each ex-date. Shown on each portfolio's Dividends card, never in value or gain. |
| `taste.yaml` | What you care about. Topics and keywords rank snippets; `profile` steers the AI. |
| `personal.yaml` | Optional home, vehicles, loans and CDs for the Home, CDs and Net worth tabs (principal/interest paid to date via amortization, CD interest accrued to date). See `personal.example.yaml`. |

Your own `holdings.csv`, `transactions.csv`, `personal.yaml`, `taste.yaml`, `portfolios.json`, `accounts.json`, `dividends.csv`, `.env`, other people's accounts in `users/` and the generated `web/public/data/` are git-ignored because they contain your positions and personal details. Only the `*.example.*` samples are committed.

### Privacy guard

`run.ps1` turns on the bundled git hooks the first time it runs. To do it yourself:

```powershell
git config core.hooksPath .githooks
```

`pre-commit` blocks any commit that stages a personal file or adds a portfolio name, ticker, company name or `personal.yaml` value taken from your own data files, an exact amount from them (share counts, costs, balances, totals), a broker export, statement or screenshot, or anything shaped like a login token, API key, password, private key, email address, phone number, tax id or account number. `pre-push` re-checks every commit that isn't on a remote yet. The term list is built from your files at check time, so the checker itself contains none of your data. Audit the whole history any time with `python -m pipeline.privacy_check --history`.

GitHub runs the same check, plus the tests, on every push and pull request (`.github/workflows/checks.yml`). It can't see your files, so there it relies on the file and pattern rules only; the hooks are what stop your own names and amounts, before anything leaves your computer.

## AI insights

Any OpenAI-compatible endpoint works. Set `LLM_MODEL`, `LLM_API_KEY` and (if not OpenAI) `LLM_BASE_URL` in `.env`; see `.env.example` for Gemini, Azure AI Foundry and Ollama examples. Without them the app still works and shows keyword-ranked snippets.

Each company gets one LLM call (headline, sentiment, thesis-change flag, key points with verbatim quotes, red flags, what to watch) plus one portfolio-level briefing. Quotes the model returns are checked against the source snippets and dropped if they don't match verbatim.

## Sources and limits

- **India:** BSE corporate announcements provide earnings call transcripts (filed under SEBI LODR Reg. 30), results, investor presentations and SAST/insider disclosures. Annual reports come from BSE's annual report listing. Scanned PDFs can't be text-extracted; the original link is always shown.
- **US:** SEC EDGAR provides the latest 8-K earnings release (exhibit 99.1), 10-Q and 10-K/20-F. Full call transcripts for US companies aren't freely published, so they aren't included.
- **Markets:** USD/INR (on the Markets tab and in the header), the S&P 500, Nasdaq, Nifty 50, Sensex, gold, Brent and WTI above the tabs and on the Markets tab, updated with each refresh. Every chart has the same periods: 1D (5-minute steps), 5D, 1M, 6M, YTD, 1Y, 5Y and MAX; while a market is open, 1D shows the whole trading day. Stock pages also show volume.
- **Sold stocks:** anything bought and sold completely in `transactions.csv` still counts in what that tab was worth back then. Older trades that aren't there can go in `past_trades.csv` (same columns, plus an optional `Proxy`: a public fund that moved like one without public prices). They only affect that chart, never your totals or gains.
- **Feed:** a week of headlines and SEC filings (8-K) about S&P 500 and Nasdaq-100 companies, plus the news of everything you own or watch. Filter it by your portfolios, your watchlist or an index. It's checked at most every half hour, from Yahoo Finance's and Nasdaq's public feeds and SEC EDGAR, and keeps only titles and links.
- **Watchlist:** search for US, NSE or BSE stocks on the Watchlist tab and pick them to follow. They get prices, charts, filings and news like your holdings, but never count towards your totals. The list is `watchlist.csv` (`symbol,exchange,name,added`), which stays on your computer.
- **Portfolio chart:** the same periods for each tab. A tab in dollars whose holdings all have dated trades shows what it was really worth on each day, next to what the shares had cost. The others don't have enough to know what you held in the past, so apart from 1D they show the percent change of today's shares. Max starts once half of today's value was listed. Gold and oil are front-month futures; their day change always compares the same contract, because the switch from one month's contract to the next can look like a move of several percent.
- **Prices:** Yahoo Finance via `yfinance` (end-of-day plus last trade), with BSE quotes as a fallback. Opening or reloading a page also fetches new prices in the background if they're more than 2 minutes old, and an open page does so by itself every 5 minutes while the US or Indian market is open (hourly otherwise); news, filings and AI insights wait for a full refresh. Indian prices are also checked against NSE's official [MCP server](https://mcp.nseindia.in), which fills gaps, prices gold bonds and wins when the two differ by more than 3%. Yahoo's and BSE's are unofficial endpoints and NSE's data is for information only, so all of this suits personal use, not a commercial service.

## Running it automatically

| Option | Cost | Notes |
| --- | --- | --- |
| Manual: `.\run.ps1` | Free | Simplest; data is as fresh as your last run. |
| Windows Task Scheduler running `.\run.ps1 -NoServe` | Free | Machine must be on. View with `.\run.ps1 -ServeOnly`. |
| GitHub Actions (`.github/workflows/refresh.yml`) | Free for private repos within included minutes | Runs on demand (add a `schedule` trigger in a private copy for daily runs). Put the CSVs in the `HOLDINGS_CSV` / `TRANSACTIONS_CSV` secrets and the key in `LLM_API_KEY`; the workflow refuses to run with those secrets on a public repo, because anyone can download its artifacts. The built site is uploaded as a run artifact; view it locally with `python -m http.server --directory <unzipped folder>`. |
| GitHub Pages (set repo variable `DEPLOY_PAGES=true`) | Free | Zero-click viewing, but Pages sites are public on Free/Pro plans even for private repos; only use with data you're comfortable exposing. |

> [!WARNING]
> Keep this project outside OneDrive/SharePoint. Python and Node dependencies ship `.pem` certificate bundles that trigger data-loss-prevention alerts, and your holdings are personal data.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q tests
.\.venv\Scripts\python -m pipeline.verify    # recompute your dashboard's numbers independently and list any that are off
```

`run.ps1` runs `pipeline.verify` after every refresh.

The tests run before every push (`.githooks/pre-push`) and on GitHub for every push and pull request, and a failure stops the push or merge. They need no network and never read your files:

- `tests/test_pipeline.py` builds the dashboard data for a made-up household (`tests/offline.py`) and compares it with answers worked out by hand.
- `tests/test_auth.py` tries to reach one person's data as someone else, or signed out, in every way we could think of.
- `tests/test_pages.py` opens that dashboard in a real browser (Edge on Windows, Chrome elsewhere) and checks every tab: totals, charts, readable text in both themes, phone width, focus outlines, and no requests to other sites.

When you fix a bug, add a test that fails without the fix.

## Credits

The app is MIT-licensed. It bundles the [Inter](https://rsms.me/inter/) typeface under the [SIL Open Font License 1.1](web/public/licenses/Inter-OFL.txt).
