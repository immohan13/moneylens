import base64
import hashlib
import json
import urllib.parse

import pytest

from pipeline import kite, manage


class Resp:
    def __init__(self, body, status=200, headers=None, sse=False):
        text = json.dumps(body) if body is not None else ""
        self.content = (f": ping\n\nevent: message\ndata: {text}\n\n" if sse else text).encode()
        self.status_code, self.headers = status, {"Content-Type": "text/event-stream" if sse else "application/json", **(headers or {})}

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise kite.requests.HTTPError(str(self.status_code))


class FakeKite:
    """Stands in for mcp.kite.trade: registration, token exchange and tool calls."""

    def __init__(self, holdings, positions=(), user="AB1234"):
        self.user = user
        self.data = {"holdings": holdings, "positions": list(positions)}
        self.calls, self.token_form, self.expired = [], None, False

    def post(self, url, json=None, data=None, **_):
        if url.endswith("/register"):
            return Resp({"client_id": "cid"}, 201)
        if url.endswith("/token"):
            self.token_form = data
            return Resp({"access_token": "tok"})
        if self.expired:
            return Resp({}, 401)
        method = json["method"]
        if method == "initialize":
            return Resp({"jsonrpc": "2.0", "id": json["id"], "result": {"protocolVersion": "2025-06-18"}}, headers={"Mcp-Session-Id": "s1"})
        if method != "tools/call":
            return Resp(None, 202)
        args = json["params"]["arguments"]
        self.calls.append((json["params"]["name"], args["mode"]))
        if args["mode"] in self.data:
            rows = self.data[args["mode"]][args["from"] : args["from"] + 2]  # small server pages
            out = {"data": rows, "pagination": {"has_more": args["from"] + 2 < len(self.data[args["mode"]])}}
        else:
            out = {"user_id": self.user, "user_shortname": "Test", "email": "x@example.com"}
        return Resp({"jsonrpc": "2.0", "id": json["id"], "result": {"content": [{"type": "text", "text": "{}"}], "structuredContent": out}}, sse=True)


def h(sym, qty, avg, exchange="NSE", **kw):
    kw.setdefault("isin", f"INE{sym}")
    return {"tradingsymbol": sym, "exchange": exchange, "quantity": qty, "t1_quantity": 0, "collateral_quantity": 0, "average_price": avg, **kw}


@pytest.fixture
def connect(monkeypatch, tmp_path):
    def go(fake, conn=None):
        monkeypatch.setattr(kite.requests, "post", fake.post)
        monkeypatch.setattr(kite.requests.Session, "post", lambda self, url, **kw: fake.post(url, **kw))
        conn = conn or kite.Connection(tmp_path / "accounts.json")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(conn.start(4321)).query))
        conn.finish({"state": q["state"], "code": "abc"})
        return conn, q

    return go


def test_login_uses_pkce_and_single_use_state(connect):
    fake = FakeKite([h("INFY", 10, 1500), h("TCS", 2, 3000), h("WIPRO", 5, 300)])
    conn, q = connect(fake)
    [acc] = conn.status()["accounts"]
    assert (acc["id"], acc["signed_in"], acc["holdings"]) == ("AB1234", True, 3)  # 3 rows = 2 pages
    digest = hashlib.sha256(fake.token_form["code_verifier"].encode()).digest()
    assert q["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert q["redirect_uri"] == fake.token_form["redirect_uri"] == "http://127.0.0.1:4321/callback/kite"
    with pytest.raises(kite.KiteError):
        conn.finish({"state": q["state"], "code": "again"})
    conn.start(4321)
    with pytest.raises(kite.KiteError):
        conn.finish({"state": "forged", "code": "abc"})
    assert conn.status()["accounts"]  # a forged callback can't disturb the session


def test_trading_tools_are_never_sent(connect):
    fake = FakeKite([])
    conn, _ = connect(fake)
    before = list(fake.calls)
    for tool, mode in (("orders", "place"), ("gtt", "place"), ("alerts", "create"), ("portfolio", "margins")):
        with pytest.raises(kite.KiteError):
            conn.accounts["AB1234"].client.call(tool, mode)
    assert fake.calls == before


def test_combine_counts_t1_pledged_and_todays_trades():
    holdings = [h("AAA", 10, 100, t1_quantity=5, collateral_quantity=5), h("BBB", 7, 50), h("GOLDBOND", 1, 1, exchange="MCX")]
    positions = [
        {"tradingsymbol": "AAA", "exchange": "NSE", "product": "CNC", "view": "net", "quantity": 20, "average_price": 200},
        {"tradingsymbol": "AAA", "exchange": "NSE", "product": "CNC", "view": "day", "quantity": 20, "average_price": 200},
        {"tradingsymbol": "BBB", "exchange": "NSE", "product": "CNC", "view": "net", "quantity": -3, "average_price": 60},
        {"tradingsymbol": "CCC", "exchange": "NSE", "product": "MIS", "view": "net", "quantity": 9, "average_price": 10},
    ]
    rows, warnings = kite.combine(holdings, positions)
    assert [(r["symbol"], r["quantity"], r["avg_cost"], r["today"]) for r in rows] == [("AAA", 40, 150, 20), ("BBB", 7, 50, 0)]
    assert len(warnings) == 1 and "BBB" in warnings[0]


def test_preview_then_commit(connect, tmp_path, monkeypatch):
    (tmp_path / "holdings.csv").write_text(
        "portfolio,symbol,exchange,name,quantity,avg_cost,cost_basis_usd,news_query\n"
        "P,SAME,NSE,Same Ltd,10,,111.00,q\nP,MORE,NSE,More Ltd,10,,100.00,\nP,LESS,NSE,Less Ltd,10,,100.00,\n"
        "P,GONE,NSE,Gone Ltd,4,,40.00,\nP,KEPT,NSE,Kept Ltd,4,,40.00,\nP,500001,BSE,Bse Only Ltd,3,,30.00,\nP,AAPL,US,Apple,1,150,,\nOTHER,MORE,NSE,More Ltd,99,,9.00,\n",
        encoding="utf-8",
    )
    (tmp_path / "transactions.csv").write_text(
        ",".join(manage.TXN_HEADER) + "\nP,Gone Ltd,NSE:GONE,BUY,2026-01-02,4,10,40,INR\nOTHER,Gone Ltd,NSE:GONE,BUY,2026-01-02,1,10,10,INR\n", encoding="utf-8"
    )
    monkeypatch.setattr(kite, "_bse_isin", lambda code: "INEBSE")
    fake = FakeKite([h("SAME", 10, 9), h("MORE-BE", 15, 90), h("LESS", 5, 80), h("BSEONLY", 3, 7, isin="INEBSE"), h("FRESH", 2, 20)])
    conn, _ = connect(fake)

    items = conn.preview("P", ["AB1234"], root=tmp_path)["items"]
    assert {i["symbol"]: i["status"] for i in items} == {"FRESH": "new", "MORE": "changed", "LESS": "changed", "GONE": "missing", "KEPT": "missing", "SAME": "same", "500001": "same"}

    assert set(conn.commit("P", {"GONE", "SAME"}, root=tmp_path)) == {"FRESH", "MORE", "LESS", "GONE"}  # only `missing` rows can be removed
    _, rows = manage._read_csv(tmp_path / "holdings.csv", manage.HOLDINGS_HEADER)
    got = {(r["portfolio"], r["symbol"]): (r["quantity"], r["avg_cost"], r["cost_basis_usd"]) for r in rows}
    assert got == {
        ("P", "SAME"): ("10", "", "111.00"), ("P", "MORE"): ("15", "90.0000", ""), ("P", "LESS"): ("5", "", "50.00"), ("P", "KEPT"): ("4", "", "40.00"),
        ("P", "500001"): ("3", "", "30.00"), ("P", "AAPL"): ("1", "150", ""), ("OTHER", "MORE"): ("99", "", "9.00"), ("P", "FRESH"): ("2", "20.0000", ""),
    }
    _, txns = manage._read_csv(tmp_path / "transactions.csv", manage.TXN_HEADER)
    assert [t["Portfolio"] for t in txns] == ["OTHER"]
    with pytest.raises(kite.KiteError):
        conn.commit("P", set(), root=tmp_path)  # each preview is applied at most once


def test_saved_holdings_survive_restart_and_expiry_without_the_token(connect, tmp_path):
    fake = FakeKite([h("INFY", 1, 1)])
    conn, _ = connect(fake)
    saved = (tmp_path / "accounts.json").read_text(encoding="utf-8")
    assert "INFY" in saved and "tok" not in saved and "example.com" not in saved

    fake.expired = True
    p = conn.preview("P", ["AB1234"], root=tmp_path)
    assert [i["symbol"] for i in p["items"]] == ["INFY"] and "expired" in p["warnings"][0]

    again = kite.Connection(tmp_path / "accounts.json")
    assert not again.status()["accounts"][0]["signed_in"]
    assert [i["symbol"] for i in again.preview("P", ["AB1234"], root=tmp_path)["items"]] == ["INFY"]
    again.logout("AB1234")
    assert again.status()["accounts"]  # signing out keeps the data
    again.logout("AB1234", forget=True)
    assert json.loads((tmp_path / "accounts.json").read_text(encoding="utf-8")) == {}


def test_account_from_holdings_file(connect, tmp_path):
    conn, _ = connect(FakeKite([h("INFY", 10, 1000)]))
    csv_file = b"Symbol,ISIN,Quantity,Average Price\nINFY,INEINFY,5,1600\nTCS,INETCS,2,3000\n"
    conn.add_file("Other broker", kite.importer.parse_file(csv_file, "x.csv"))
    items = conn.preview("P", ["AB1234", "Other broker"], root=tmp_path)["items"]
    assert {i["symbol"]: (i["quantity"], i["avg_cost"]) for i in items} == {"INFY": (15, 1200), "TCS": (2, 3000)}
    with pytest.raises(kite.KiteError):
        conn.add_file("AB1234", kite.importer.parse_file(csv_file, "x.csv"))
    trades = b"symbol,isin,trade_date,exchange,segment,trade_type,quantity,price\nINFY,INEINFY,2026-01-02,NSE,EQ,buy,5,1600\n"
    with pytest.raises(kite.KiteError, match="trade history"):
        conn.add_file("Trades", kite.importer.parse_file(trades, "t.csv"))


def test_portfolio_combines_several_accounts(connect, tmp_path, monkeypatch):
    (tmp_path / "holdings.csv").write_text("portfolio,symbol,exchange,name,quantity,avg_cost\nP,INFY,NSE,Infosys,15,1400\nP,TCS,NSE,TCS,2,3000\n", encoding="utf-8")
    conn, _ = connect(FakeKite([h("INFY", 10, 1000)]))
    fake_a = conn.accounts["AB1234"].rows
    one = conn.preview("P", ["AB1234"], root=tmp_path)
    assert one["fewer"] == 2  # INFY down, TCS missing: looks like part of the portfolio is elsewhere
    second = FakeKite([h("INFY", 5, 1600), h("TCS", 2, 3000)], user="CD5678")
    monkeypatch.setattr(kite.Account, "refresh", lambda self, real=kite.Account.refresh: setattr(self, "rows", fake_a) if self.id == "AB1234" else real(self))
    connect(second, conn)
    both = conn.preview("P", ["AB1234", "CD5678"], root=tmp_path)
    assert (both["fewer"], {i["symbol"]: (i["status"], i["quantity"], i["avg_cost"]) for i in both["items"]}) == (0, {"INFY": ("same", 15, 1200), "TCS": ("same", 2, 3000)})
    conn.logout("CD5678", forget=True)
    assert [a["id"] for a in conn.status()["accounts"]] == ["AB1234"]


def test_stock_bought_on_bse_uses_nse_symbol_when_dual_listed(monkeypatch):
    monkeypatch.setattr(kite, "cache_get", lambda *a, **k: None)
    monkeypatch.setattr(kite, "cache_put", lambda *a, **k: None)
    monkeypatch.setattr(kite, "_bse_code", lambda isin: {"INEDUAL": "500001", "INEONLY": "500002", "INECLASH": "500003"}[isin])
    closes = {"DUAL.NS": 101.0, "500001.BO": 100.0, "500002.BO": 50.0, "CLASH.NS": 900.0, "500003.BO": 50.0}
    monkeypatch.setattr(kite, "_last_close", closes.get)
    rows = [{"symbol": s, "exchange": "BSE", "isin": f"INE{s}", "quantity": 1.0, "avg_cost": 1.0, "today": 0.0} for s in ("DUAL", "ONLY", "CLASH")]
    assert {(i["symbol"], i["exchange"]) for i in kite.plan(rows, [])} == {("DUAL", "NSE"), ("500002", "BSE"), ("500003", "BSE")}


def test_stock_listed_by_bse_code_is_not_added_a_second_time(monkeypatch):
    monkeypatch.setattr(kite, "_bse_isin", lambda code: None)
    monkeypatch.setattr(kite, "_bse_code", lambda isin: None)
    held = [{"symbol": "DUAL", "exchange": "NSE", "name": "Dual Ltd", "quantity": "10", "bse_code": "500001"}]
    accounts = [[{"symbol": "500001", "exchange": "BSE", "isin": "INEDUAL", "quantity": 10.0, "avg_cost": 100.0, "today": 0.0}], [{"symbol": "500001", "exchange": "BSE", "isin": "INEDUAL", "quantity": 5.0, "avg_cost": 160.0, "today": 0.0}]]
    items = kite.plan(kite.merge_accounts(accounts), held)
    assert [(i["symbol"], i["exchange"], i["status"], i["quantity"], i["avg_cost"]) for i in items] == [("DUAL", "NSE", "changed", 15.0, 120.0)]


def test_gold_bond_kept_in_another_tab_is_not_added_again(tmp_path):
    (tmp_path / "holdings.csv").write_text("portfolio,symbol,exchange,name,quantity,avg_cost,type\nP,INFY,NSE,Infosys,10,1000,\nGold,BOND-GB,NSE,Gold bond,5,4000,commodity\n", encoding="utf-8")
    conn = kite.Connection(tmp_path / "accounts.json")
    rows = [{"symbol": s, "exchange": "NSE", "isin": "", "quantity": q, "avg_cost": 1000.0, "today": 0.0} for s, q in (("INFY", 10.0), ("BOND-GB", 5.0))]
    conn.accounts["A"] = kite.Account("A", "file", rows, [], "2026-01-01T00:00")
    p = conn.preview("P", ["A"], root=tmp_path)
    assert [(i["symbol"], i["status"]) for i in p["items"]] == [("INFY", "same")] and p["warnings"] == []
    rows[1]["quantity"] = 8.0
    conn.accounts["A"] = kite.Account("A", "file", rows, [], "2026-01-01T00:00")
    p = conn.preview("P", ["A"], root=tmp_path)
    assert len(p["items"]) == 1 and "hold 8 but your Gold tab has 5" in p["warnings"][0]
