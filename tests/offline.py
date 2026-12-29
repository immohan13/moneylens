"""A made-up household and market, so the whole pipeline can run offline with known answers.

Run as a script (`python tests/offline.py <home> <out> <cache>`) it builds the dashboard data with every network call replaced.
"""

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

TODAY = date.today()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


# Yahoo ticker -> (price a year ago, previous close, last price). None: only the last price exists (new or tiny listing).
MARKET = {
    "AAPL": (100, 198, 200),
    "MSFT": (500, 404, 400),
    "AMZN": (100, 110, 121),
    "RELIANCE.NS": (2000, 2475, 2500),
    "INFY.NS": (None, None, 1500),
    "GC=F": (2000, 2970, 3000),
    "SPY": (100, 118, 120),
    "INR=X": (80, 90 / 1.005, 90),
    "^GSPC": (5000, 5940, 6000),
    "^IXIC": (20000, 20200, 20000),
    "^NSEI": (20000, 24750, 25000),
    "^BSESN": (100000, 121200, 120000),
    "BZ=F": (60, 90, 87),
    "CL=F": (50, 80, 82),
}
# Brent's front-month price has just switched to a cheaper contract, which itself fell only from 88.
CONTRACTS = {"BZ": (60, 88, 87)}
DIVIDENDS = {"RELIANCE.NS": {ago(100): 10.0}}
TABS = ["US Stocks", "India", "Parents", "Retirement", "Gold"]

FILES = {
    "holdings.csv": f"""portfolio,symbol,exchange,name,quantity,avg_cost,cost_basis_usd,type,yf_symbol,price,prev_close,price_date,news_query,contrib_start,proxy
Gold,GOLD,COMMODITY,Gold (1 oz bars),2,2500,,commodity,GC=F,,,,,,
US Stocks,AAPL,US,Apple Inc,20,,2000,,,,,,,,
US Stocks,MSFT,US,Microsoft Corp,5,,1500,,,,,,,,
India,RELIANCE,NSE,Reliance Industries Ltd,100,2000,,,,,,,,,
India,INFY,NSE,Infosys Ltd,10,1000,,,,,,,,,
Parents,RELIANCE,NSE,Reliance Industries Ltd,50,2600,,,,,,,,,
Retirement,PLAN-2050,FUND,Target Date 2050 Trust with a fairly long name,110,,4450,fund,,50,,{ago(30)},,,SPY
""",
    "transactions.csv": f"""Portfolio,Asset Name,Ticker,Type,Date,Shares,Price Per Share (USD),Total Cost (USD),Currency
US Stocks,Apple Inc,NASDAQ:AAPL,BUY,{ago(400)},30,100,3000,USD
US Stocks,Apple Inc,NASDAQ:AAPL,SELL,{ago(200)},10,150,1500,USD
Retirement,Target Date 2050 Trust,FUND:PLAN-2050,BUY,{ago(300)},100,40,4000,USD
Retirement,Target Date 2050 Trust,FUND:PLAN-2050,BUY,{ago(100)},10,45,450,USD
""",
    "watchlist.csv": f"symbol,exchange,name,added\nAMZN,US,Amazon.com Inc,{TODAY}\nAAPL,US,Apple Inc,{ago(500)}\n",
    "dividends.csv": f"Portfolio,Symbol,Date,Amount (USD),Withheld (USD)\nUS Stocks,AAPL,{ago(30)},40,6\n",
    "portfolios.json": json.dumps(TABS),
    "personal.yaml": f"""home:
  name: Home
  purchase_price: 500000
  purchase_date: {ago(500)}
  down_payment: 100000
  estimates:
    - {{source: Redfin, value: 480000, as_of: {ago(5)}}}
    - {{source: Zillow, value: 470000, as_of: {ago(5)}}}
  monthly_costs: {{hoa: 300}}
vehicles:
  - {{name: 2024 Family Sedan 2.5 S AWD Premium, purchase_price: 30000, purchase_date: {ago(365)}, loan: car}}
loans:
  - {{id: mortgage, name: Mortgage, secures: home, original_amount: 400000, rate_pct: 6.0, term_months: 360, first_payment: {ago(450)}, payment: 2398.20, balance: 393500, balance_as_of: {ago(5)}}}
  - {{id: car, name: Car loan, secures: vehicle, original_amount: 20000, rate_pct: 4.0, term_months: 60, first_payment: {ago(330)}, payment: 368.33, balance: 16500, balance_as_of: {ago(5)}}}
deposits:
  - {{name: Sample certificate, amount: 10000, rate_pct: 4.0, term_months: 24, open_date: {ago(365)}, compounding: monthly}}
""",
}


def write_home(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    for name, text in FILES.items():
        (home / name).write_text(text, encoding="utf-8")


def _within_day(symbols):
    """5-minute prices of the last five sessions: flat at the previous close, then going to the last price on the last day."""
    import numpy as np
    import pandas as pd

    days = [(pd.Timestamp(TODAY) - pd.offsets.BDay(n)).strftime("%Y-%m-%d") for n in (5, 4, 3, 2, 1)]
    table = {}
    for s in symbols:
        opens, closes, zone = ("09:15", "15:25", "Asia/Kolkata") if s in ("^NSEI", "^BSESN") or s.endswith(".NS") else ("09:30", "15:55", "America/New_York")
        _, prev, last = MARKET.get(s) or CONTRACTS[s[:2]]
        prev = prev or last
        if s == "BZ=F":
            prev, last = prev - 10, last - 10  # as happens for real: already the next contract
        sessions = [pd.date_range(f"{day} {opens}", f"{day} {closes}", freq="5min", tz=zone).tz_convert("UTC") for day in days]
        times = sessions[0].append(sessions[1:])
        path = np.append(np.full(len(times) - len(sessions[-1]), float(prev)), np.linspace(prev, last, len(sessions[-1]) + 1))
        table["Open", s], table["Close", s] = pd.Series(path[:-1], index=times), pd.Series(path[1:], index=times)
        table["Volume", s] = pd.Series(1000, index=times)
    return pd.DataFrame(table).tz_convert("Asia/Kolkata")  # Yahoo's come in the time zone of whichever symbol is first


def _download(symbols, period="1y", actions=False, interval="1d", **_):
    """Stand-in for yfinance.download: straight-line prices ending on the last weekday before today."""
    import numpy as np
    import pandas as pd

    symbols = [symbols] if isinstance(symbols, str) else list(symbols)
    if interval == "5m":
        return _within_day(symbols)
    end = pd.Timestamp(TODAY) - pd.offsets.BDay(1)
    days = pd.bdate_range(end - pd.DateOffset(years=12 if period == "max" else int(period[0])), end)
    table = {}
    for s in symbols:
        # Gold's and WTI's contracts are unknown here, as when Yahoo has no data for them.
        first, prev, last = MARKET.get(s) or CONTRACTS.get(s[:2], (None, None, np.nan))
        # Flat until a year ago, so every period agrees on the price then.
        flat = max(0, days.searchsorted(end - pd.DateOffset(years=1), side="right") - 1)
        prices = np.full(len(days), np.nan) if first is None else np.concatenate([np.full(flat, float(first)), np.linspace(first, prev, len(days) - 1 - flat), [last]])
        prices[-1] = last
        table["Close", s] = table["Adj Close", s] = prices
        table["Volume", s] = np.full(len(days), 50000)
        if actions:
            paid = {np.datetime64(pd.offsets.BDay().rollback(pd.Timestamp(d)), "ns"): v for d, v in DIVIDENDS.get(s, {}).items()}
            table["Dividends", s] = [paid.get(np.datetime64(d, "ns"), 0.0) for d in days]
    df = pd.DataFrame(table, index=days)
    # As happens for real: Yahoo's daily list can lack the latest session, for Indian stocks and for US benchmarks.
    df.loc[days[-1], [c for c in df.columns if c[1].endswith((".NS", "SPY", "^NSEI", "^BSESN")) and c[0] != "Dividends"]] = np.nan
    return df


def _live(symbols):
    import pandas as pd

    day = (pd.Timestamp(TODAY) - pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    return {s: {"date": day, "price": float(MARKET[s][2]), "prev_close": float(MARKET[s][1] or MARKET[s][2])} for s in symbols}


def _feed():
    """The shared market feed: two companies this household owns or watches, one it doesn't, and one filing."""
    from datetime import datetime, timezone

    from pipeline import config

    now = datetime.now(timezone.utc)
    known = {"AAPL": ("Apple", True, True), "AMZN": ("Amazon", True, True), "PEP": ("PepsiCo", False, True), "XOM": ("Exxon Mobil", True, False)}
    config.cache_put("feed", "companies", {t: {"name": n, "sp500": s, "nasdaq100": q, "cik": 1} for t, (n, s, q) in known.items()})
    rows = [("Apple opens a store", ["AAPL"], "news"), ("Amazon and Apple agree", ["AMZN", "AAPL"], "news"), ("PepsiCo raises prices", ["PEP"], "news"), ("Exxon Mobil filing: Results of Operations", ["XOM"], "filing")]
    items = [{"title": t, "url": f"https://example.com/{i}", "source": "example.com", "published": (now - timedelta(hours=i + 1)).isoformat(), "tickers": k, "kind": kind} for i, (t, k, kind) in enumerate(rows)]
    return {"updated": now.isoformat(), "items": items}


def main(home: str, out: str, cache: str) -> int:
    os.environ.update(MONEYLENS_HOME=home, MONEYLENS_OUT=out)
    from pipeline import config

    config.CACHE = Path(cache)
    import requests
    import yfinance as yf

    from pipeline import build, prices

    def offline(*args, **kwargs):
        raise AssertionError(f"unexpected network call: {args[1:3]}")

    requests.Session.request = offline
    yf.download = _download
    prices.live_quotes = _live
    prices._bse_session = lambda holdings: ""
    prices.nse.quotes = lambda symbols: {}
    build.feed.market = _feed
    build.find_documents = lambda h: ([], [], [])
    build.fetch_news = lambda h: []
    return build.main(["--no-docs", "--no-ai"])


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sys.exit(main(*sys.argv[1:]))
