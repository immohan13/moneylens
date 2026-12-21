from pipeline.holdings import load_holdings

CSV = (
    "portfolio,symbol,exchange,name,quantity,avg_cost,cost_basis_usd,type,yf_symbol,price,prev_close,news_query\n"
    "P,ABC,NSE,Abc Ltd,1,10,,,,,,\n"
    "K,TRUST-01,FUND,Trust,2,,100,fund,,107.13,106.41,\n"
    "G,GOLD,COMMODITY,Gold,3,3400,,commodity,GC=F,,,gold price\n"
)


def test_manual_and_override_pricing(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text(CSV, encoding="utf-8")
    eq, fund, gold = load_holdings(p)
    assert (eq.yf_symbol, eq.asset_type) == ("ABC.NS", "equity")
    assert (fund.yf_symbol, fund.manual_price, fund.manual_prev_close, fund.currency) == (None, 107.13, 106.41, "USD")
    assert (gold.yf_symbol, gold.news_query, gold.market) == ("GC=F", "gold price", "US")
