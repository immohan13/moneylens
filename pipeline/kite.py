"""Read-only Zerodha sync through the official Kite MCP server (https://mcp.kite.trade).

The user signs in on Kite's own page (OAuth + PKCE); this app never sees the password. The access token lives in memory
only and is never written anywhere. Fetched holdings are saved to accounts.json (git-ignored), so an account needs a new
sign-in only to pick up new trades. Accounts at other brokers can be added from a holdings file, and a portfolio can be
compared with any combination of accounts. The Kite server also offers tools that
can place orders, GTTs and alerts; READ_ONLY lists the only calls this client will ever send.
"""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests

from . import bse, importer, manage
from .config import ROOT, cache_get, cache_put

BASE = "https://mcp.kite.trade"
MCP_URL = f"{BASE}/mcp"
PROTOCOL = "2025-06-18"
TIMEOUT = 30
LOGIN_TTL = 600
PAGE = 500
READ_ONLY = {("portfolio", "profile"), ("portfolio", "holdings"), ("portfolio", "positions"), ("session", "logout")}
INDIA = {"NSE", "BSE"}


class KiteError(RuntimeError):
    pass


def _message(resp: requests.Response) -> dict:
    """JSON-RPC message from a plain JSON or event-stream response."""
    text = resp.content.decode("utf-8", errors="replace")
    if "text/event-stream" not in resp.headers.get("Content-Type", ""):
        return json.loads(text)
    for event in re.split(r"\r?\n\r?\n", text):
        data = "\n".join(line[5:].lstrip() for line in event.splitlines() if line.startswith("data:"))
        if data:
            msg = json.loads(data)
            if "result" in msg or "error" in msg:
                return msg
    raise KiteError("Empty response from Zerodha")


class McpClient:
    def __init__(self, token: str):
        self.http = requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
        self._id = 0
        self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "Money Lens", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body: dict) -> requests.Response:
        for attempt in (1, 2):
            try:
                r = self.http.post(MCP_URL, json=body, timeout=TIMEOUT, allow_redirects=False)
                break
            except requests.RequestException as e:
                # An idle keep-alive connection may have been dropped. Every call is read-only, so repeating it is safe.
                if attempt == 2 or not isinstance(e, requests.ConnectionError):
                    raise KiteError(f"Couldn't reach Zerodha ({type(e).__name__})") from None
        if r.status_code == 401:
            raise KiteError("Zerodha login expired; connect again")
        if r.status_code >= 300:
            raise KiteError(f"Zerodha returned HTTP {r.status_code}")
        if r.headers.get("Mcp-Session-Id"):
            self.http.headers["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
        return r

    def _rpc(self, method: str, params: dict) -> dict:
        self._id += 1
        msg = _message(self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}))
        if "error" in msg:
            raise KiteError(str(msg["error"].get("message") or "Zerodha request failed")[:200])
        if method == "initialize":
            self.http.headers["MCP-Protocol-Version"] = msg["result"].get("protocolVersion", PROTOCOL)
        return msg["result"]

    def call(self, tool: str, mode: str, **args) -> dict:
        if (tool, mode) not in READ_ONLY:
            raise KiteError(f"Blocked: {tool}/{mode} is not a read-only call")
        res = self._rpc("tools/call", {"name": tool, "arguments": {"mode": mode, **args}})
        text = next((c.get("text", "") for c in res.get("content") or [] if c.get("type") == "text"), "")
        if res.get("isError"):
            raise KiteError(text[:200] or "Zerodha request failed")
        data = res.get("structuredContent")
        if data is None:
            try:
                data = json.loads(text)
            except ValueError:
                raise KiteError("Unexpected response from Zerodha") from None
        return data if isinstance(data, dict) else {"data": data}

    def call_all(self, tool: str, mode: str) -> list[dict]:
        rows: list[dict] = []
        while True:
            d = self.call(tool, mode, **{"from": len(rows), "limit": PAGE})
            page = d.get("data") or []
            rows += page
            if not page or not (d.get("pagination") or {}).get("has_more"):
                return rows


# ---------- holdings ----------

def combine(holdings: list[dict], positions: list[dict]) -> tuple[list[dict], list[str]]:
    """Demat holdings (settled + T1 + pledged) plus delivery buys made today, which Kite still reports as positions."""
    out: dict[str, dict] = {}
    warnings: list[str] = []
    for h in holdings:
        if (h.get("exchange") or "").upper() not in INDIA:
            continue
        qty = sum(float(h.get(k) or 0) for k in ("quantity", "t1_quantity", "collateral_quantity"))
        sym = h["tradingsymbol"].upper()
        out[sym] = {"symbol": sym, "exchange": h["exchange"].upper(), "isin": h.get("isin") or "", "quantity": qty, "avg_cost": float(h.get("average_price") or 0), "today": 0.0}
        if h.get("discrepancy"):
            warnings.append(f"{sym}: Zerodha has no reliable average price for this holding; check its cost")
    for p in positions:
        if p.get("view") != "net" or p.get("product") != "CNC" or (p.get("exchange") or "").upper() not in INDIA:
            continue
        sym, qty = p["tradingsymbol"].upper(), float(p.get("quantity") or 0)
        if qty > 0:
            r = out.setdefault(sym, {"symbol": sym, "exchange": p["exchange"].upper(), "isin": "", "quantity": 0.0, "avg_cost": 0.0, "today": 0.0})
            total = r["quantity"] + qty
            r["avg_cost"] = (r["quantity"] * r["avg_cost"] + qty * float(p.get("average_price") or 0)) / total
            r["quantity"], r["today"] = total, r["today"] + qty
        elif qty < 0:
            warnings.append(f"{sym}: {-qty:g} shares sold today; sync again tomorrow to confirm the final count")
    return [r for r in out.values() if r["quantity"] > 0], warnings


def _bse_code(isin: str) -> str | None:
    if not isin:
        return None
    try:
        text = bse._get("PeerSmartSearch/w", {"Type": "SS", "text": isin}) or ""
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r"liclick\('(\d{6})'", text)
    return m.group(1) if m and isin in text else None


def _bse_isin(code: str) -> str | None:
    cached = cache_get("bse_isin", code)
    if cached:
        return cached["isin"]
    try:
        isin = (bse._get("ComHeadernew/w", {"quotetype": "EQ", "scripcode": code, "seriesid": ""}) or {}).get("ISIN")
    except Exception:  # noqa: BLE001
        return None
    if isin:
        cache_put("bse_isin", code, {"isin": isin})
    return isin


def _last_close(ticker: str) -> float | None:
    import yfinance as yf

    try:
        hist = yf.Ticker(ticker).history(period="1mo")
        return float(hist["Close"].iloc[-1]) if len(hist) else None
    except Exception:  # noqa: BLE001
        return None


def _on_nse(symbol: str, code: str) -> bool:
    """Whether a stock held via BSE also trades on NSE under the same symbol (prices must agree, so it's the same company)."""
    cached = cache_get("nse_listed", code)
    if cached:
        return cached["nse"]
    nse, bse_price = _last_close(f"{symbol}.NS"), _last_close(f"{code}.BO") or _last_close(f"{symbol}.BO")
    if nse is None and bse_price is None:
        return False  # lookup failed or not traded: don't remember
    listed = bool(nse and bse_price and abs(nse / bse_price - 1) < 0.1)
    cache_put("nse_listed", code, {"nse": listed})
    return listed


def merge_accounts(accounts: list[list[dict]]) -> list[dict]:
    """Add up the same stock across accounts, with a share-weighted average cost."""
    out: dict[str, dict] = {}
    for r in (r for rows in accounts for r in rows):
        sym = re.sub(r"-(EQ|BE|BZ)$", "", r["symbol"])
        o = out.get(r["isin"] or sym) or out.get(sym)
        if o is None:
            o = out[sym] = {**r, "symbol": sym}
            if r["isin"]:
                out[r["isin"]] = o
            continue
        total = o["quantity"] + r["quantity"]
        o["avg_cost"] = (o["quantity"] * o["avg_cost"] + r["quantity"] * r["avg_cost"]) / total
        o["quantity"], o["today"] = total, o["today"] + r["today"]
    return list({id(o): o for o in out.values()}.values())


def plan(rows: list[dict], existing: list[dict]) -> list[dict]:
    """Compare Zerodha rows with a portfolio's holdings.csv rows. Status: new | changed | same | missing."""
    india = {h["symbol"].upper(): h for h in existing if (h.get("exchange") or "").upper() in INDIA}
    # Rows stored by BSE scrip code are the same stock Zerodha may list under its NSE symbol.
    by_isin = {_bse_isin(s): s for s in india if s.isdigit()}
    # The other way round: an account may list by scrip code what the portfolio holds under its NSE symbol.
    by_code = {h["bse_code"].strip(): s for s, h in india.items() if (h.get("bse_code") or "").strip()}
    matched, items = set(), []
    for r in rows:
        sym, exch = re.sub(r"-(EQ|BE|BZ)$", "", r["symbol"]), r["exchange"]
        if sym not in india and sym in by_code:
            sym = by_code[sym]
        if sym not in india and r["isin"]:
            stored = by_isin.get(r["isin"])
            code = _bse_code(r["isin"]) if exch == "BSE" and not stored else None
            if code and _on_nse(sym, code):
                exch = "NSE"  # one identity across portfolios, whichever exchange it was bought on
            else:
                # BSE-only stocks are stored by scrip code, which prices and filings need.
                sym = stored or code or sym
        old = india.get(sym)
        if old:
            matched.add(sym)
        old_qty = float(old.get("quantity") or 0) if old else None
        status = "new" if old is None else "same" if abs(old_qty - r["quantity"]) < 0.01 else "changed"
        items.append({
            "symbol": sym, "exchange": old["exchange"].upper() if old else exch, "name": (old or {}).get("name") or r["symbol"], "status": status,
            "old_quantity": old_qty, "quantity": r["quantity"], "avg_cost": round(r["avg_cost"], 4), "today": r["today"],
        })
    items += [
        {"symbol": s, "exchange": h["exchange"].upper(), "name": h.get("name") or s, "status": "missing", "old_quantity": float(h.get("quantity") or 0), "quantity": None, "avg_cost": None, "today": 0.0}
        for s, h in india.items() if s not in matched
    ]
    rank = {"new": 0, "changed": 1, "missing": 2, "same": 3}
    return sorted(items, key=lambda i: (rank[i["status"]], i["symbol"]))


def apply(portfolio: str, items: list[dict], remove: set[str], root: Path = ROOT) -> list[str]:
    """Write new/changed rows, and drop `missing` ones the user ticked. Other columns and unchanged rows stay as they are."""
    p = manage._paths(root)
    portfolio = manage._check_name(portfolio)
    cols, holdings = manage._read_csv(p["holdings"], manage.HOLDINGS_HEADER)
    by = {i["symbol"]: i for i in items}
    touched, out = [], []
    for h in holdings:
        i = by.get(h["symbol"].upper()) if h["portfolio"] == portfolio and (h.get("exchange") or "").upper() in INDIA else None
        if i and i["status"] == "missing" and i["symbol"] in remove:
            touched.append(i["symbol"])
            continue
        if i and i["status"] == "changed":
            old, new = i["old_quantity"], i["quantity"]
            h["quantity"] = f"{new:g}"
            if new < old and h.get("cost_basis_usd"):
                # A sale keeps the average cost, so the USD basis (at historical FX) just scales down.
                h["cost_basis_usd"] = f"{float(h['cost_basis_usd']) * new / old:.2f}"
            elif i["avg_cost"]:
                h["avg_cost"], h["cost_basis_usd"] = f"{i['avg_cost']:.4f}", ""
            touched.append(i["symbol"])
        out.append(h)
    for i in items:
        if i["status"] == "new":
            out.append({"portfolio": portfolio, "symbol": i["symbol"], "exchange": i["exchange"], "name": i["name"], "quantity": f"{i['quantity']:g}", "avg_cost": f"{i['avg_cost']:.4f}" if i["avg_cost"] else ""})
            touched.append(i["symbol"])
    if touched:
        manage._write_csv(p["holdings"], cols, out)
        tcols, txns = manage._read_csv(p["transactions"], manage.TXN_HEADER)
        # The pipeline rebuilds a position from its trades, so a removed holding must lose its trades too.
        gone = {f"{x}:{s}" for s in remove & set(touched) for x in ("NSE", "BOM", "BSE")}
        keep = [t for t in txns if t["Portfolio"] != portfolio or t["Ticker"].upper() not in gone]
        if len(keep) < len(txns):
            manage._write_csv(p["transactions"], tcols, keep)
        manage._save_order(p, manage._order(p, out, keep))
    return touched


# ---------- accounts ----------

class Account:
    """Holdings of one brokerage account. `client` is set only while signed in to Zerodha."""

    def __init__(self, id: str, source: str = "zerodha", rows=(), warnings=(), synced: str = "", client: McpClient | None = None):
        self.id, self.source, self.rows, self.warnings, self.synced, self.client = id, source, list(rows), list(warnings), synced, client

    def refresh(self) -> None:
        self.rows, self.warnings = combine(self.client.call_all("portfolio", "holdings"), self.client.call_all("portfolio", "positions"))
        self.synced = datetime.now().isoformat(timespec="minutes")


def file_rows(result: importer.ImportResult) -> tuple[list[dict], list[str]]:
    """Rows for an account whose broker only offers a holdings file."""
    if result.kind != "holdings":
        raise KiteError("This is a trade history file; an account needs a holdings file")
    if result.needs_mapping or not result.records:
        raise KiteError("Couldn't find the symbol/ISIN and quantity columns in this file")
    rows, warnings = [], []
    for rec in result.records:
        r = importer._resolve_in(rec, result.portal, warnings)
        if r:
            rows.append({"symbol": r[0], "exchange": r[1], "isin": rec["isin"], "quantity": rec["quantity"], "avg_cost": rec["avg_cost"] or 0.0, "today": 0.0})
    return rows, warnings


class Connection:
    """Accounts by id. Holdings are saved to `store` (git-ignored) so they survive restarts; tokens never are."""

    def __init__(self, store: Path) -> None:
        self.lock = threading.Lock()
        self.store = store
        self.pending: dict | None = None
        self.plans: dict[str, list[dict]] = {}
        self.error = ""
        try:
            saved = json.loads(store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.accounts = {k: Account(k, v["source"], v["rows"], v["warnings"], v["synced"]) for k, v in saved.items()}

    def _save(self) -> None:
        data = {a.id: {"source": a.source, "synced": a.synced, "warnings": a.warnings, "rows": a.rows} for a in self.accounts.values()}
        tmp = self.store.with_name(self.store.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        tmp.replace(self.store)

    def status(self) -> dict:
        accounts = [{"id": a.id, "source": a.source, "signed_in": a.client is not None, "synced": a.synced, "holdings": len(a.rows)} for a in list(self.accounts.values())]
        return {"accounts": accounts, "error": self.error}

    def add_file(self, name: str, result: importer.ImportResult) -> None:
        if not importer.VALID_PORTFOLIO.match(name):
            raise KiteError("Account name: letters, numbers, spaces and .&()'- only (max 40)")
        rows, warnings = file_rows(result)
        with self.lock:
            if name in self.accounts and self.accounts[name].source != "file":
                raise KiteError(f"{name} is a Zerodha account; pick another name")
            self.accounts[name] = Account(name, "file", rows, warnings, datetime.now().isoformat(timespec="minutes"))
            self.plans = {}
            self._save()

    def start(self, port: int) -> str:
        """Register this app and return the Zerodha sign-in URL."""
        redirect = f"http://127.0.0.1:{port}/callback/kite"
        try:
            r = requests.post(f"{BASE}/register", json={"client_name": "Money Lens (local, read-only)", "redirect_uris": [redirect], "grant_types": ["authorization_code"], "response_types": ["code"], "token_endpoint_auth_method": "none"}, timeout=TIMEOUT)
            r.raise_for_status()
            client_id = r.json()["client_id"]
        except (requests.RequestException, KeyError, ValueError) as e:
            raise KiteError(f"Couldn't start the Zerodha login ({type(e).__name__})") from None
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        with self.lock:
            self.error = ""
            self.pending = {"state": state, "verifier": verifier, "client_id": client_id, "redirect": redirect, "at": time.time()}
        return f"{BASE}/authorize?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256", "resource": MCP_URL,
        })

    def finish(self, query: dict[str, str]) -> None:
        """Handle the browser redirect: check state, swap the code for a token, read the account."""
        with self.lock:
            p = self.pending
            if not p or time.time() - p["at"] > LOGIN_TTL or not secrets.compare_digest(query.get("state", "").encode(), p["state"].encode()):
                raise KiteError("This login link is invalid or expired; connect again")
            self.pending = None
            try:
                if query.get("error") or not query.get("code"):
                    raise KiteError("Zerodha login was cancelled")
                try:
                    r = requests.post(f"{BASE}/token", data={
                        "grant_type": "authorization_code", "code": query["code"], "redirect_uri": p["redirect"],
                        "client_id": p["client_id"], "code_verifier": p["verifier"], "resource": MCP_URL,
                    }, timeout=TIMEOUT)
                    r.raise_for_status()
                    token = r.json()["access_token"]
                except (requests.RequestException, KeyError, ValueError) as e:
                    raise KiteError(f"Zerodha login failed ({type(e).__name__})") from None
                client = McpClient(token)
                user = str(client.call("portfolio", "profile").get("user_id") or "")
                if not user:
                    raise KiteError("Zerodha didn't say which account this is; connect again")
                account = Account(user, client=client)
                account.refresh()
                self.accounts[user] = account
                self.plans = {}
                self._save()
            except KiteError as e:
                self.error = str(e)
                raise

    def preview(self, portfolio: str, ids: list[str], root: Path = ROOT) -> dict:
        with self.lock:
            chosen = [self.accounts[i] for i in dict.fromkeys(ids) if i in self.accounts]
            if not chosen:
                raise KiteError("Select at least one account")
            warnings = []
            for acc in chosen:
                if acc.client:
                    try:
                        acc.refresh()
                    except KiteError as e:
                        if "expired" in str(e):
                            acc.client = None
                        warnings.append(f"{acc.id}: {e}. Using the holdings saved {acc.synced.replace('T', ' ')}")
                warnings += [f"{acc.id}: {w}" for w in acc.warnings]
            self._save()
            _, holdings = manage._read_csv(manage._paths(root)["holdings"], manage.HOLDINGS_HEADER)
            here = [h for h in holdings if h["portfolio"] == portfolio]
            # Gold bonds may be kept in another tab, e.g. with other gold; adding them here too would count them twice.
            elsewhere = {h["symbol"].upper(): h for h in holdings if h["portfolio"] != portfolio and h.get("type") == "commodity"}
            for h in here:
                elsewhere.pop(h["symbol"].upper(), None)
            merged = merge_accounts([a.rows for a in chosen])
            for r in merged:
                h = elsewhere.get(r["symbol"])
                if h and abs(float(h["quantity"]) - r["quantity"]) > 0.01:
                    warnings.append(f"{r['symbol']}: these accounts hold {r['quantity']:g} but your {h['portfolio']} tab has {float(h['quantity']):g}; change it there")
            items = plan([r for r in merged if r["symbol"] not in elsewhere], here)
            fewer = sum(i["status"] == "missing" or (i["status"] == "changed" and i["quantity"] < i["old_quantity"]) for i in items)
            self.plans = {portfolio: items}
            return {"portfolio": portfolio, "accounts": [a.id for a in chosen], "items": items, "warnings": warnings, "fewer": fewer}

    def commit(self, portfolio: str, remove: set[str], root: Path = ROOT) -> list[str]:
        """Apply exactly what was previewed, once."""
        with self.lock:
            items = self.plans.pop(portfolio, None)
            if items is None:
                raise KiteError("Preview this portfolio first")
            return apply(portfolio, items, remove, root)

    def logout(self, account_id: str, forget: bool = False) -> None:
        """End the Zerodha session. The saved holdings stay unless `forget`."""
        with self.lock:
            acc = self.accounts.get(account_id)
            self.plans, self.error = {}, ""
            if not acc:
                return
            client, acc.client = acc.client, None
            if forget:
                del self.accounts[account_id]
                self._save()
            if client:
                try:
                    client.call("session", "logout")
                except KiteError:
                    pass


CONNECTION = Connection(ROOT / "accounts.json")
