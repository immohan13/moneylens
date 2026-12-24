"""Read-only Zerodha sync through the official Kite MCP server (https://mcp.kite.trade).

The user signs in on Kite's own page (OAuth + PKCE); this app never sees the password. The access token and the
fetched holdings live in memory only, so restarting the server disconnects. The Kite server also offers tools that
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
from pathlib import Path

import requests

from . import bse, manage
from .config import ROOT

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
        self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "MoneyLens", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body: dict) -> requests.Response:
        try:
            r = self.http.post(MCP_URL, json=body, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as e:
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


def plan(rows: list[dict], existing: list[dict]) -> list[dict]:
    """Compare Zerodha rows with a portfolio's holdings.csv rows. Status: new | changed | same | missing."""
    india = {h["symbol"].upper(): h for h in existing if (h.get("exchange") or "").upper() in INDIA}
    matched, items = set(), []
    for r in rows:
        sym, exch = re.sub(r"-(EQ|BE|BZ)$", "", r["symbol"]), r["exchange"]
        if sym not in india and exch == "BSE":
            # BSE-only stocks are stored by scrip code, which prices and filings need.
            sym = _bse_code(r["isin"]) or sym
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


# ---------- login + session (one at a time, in memory) ----------

class Connection:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.pending: dict | None = None
        self.client: McpClient | None = None
        self.account: dict | None = None
        self.rows: list[dict] = []
        self.warnings: list[str] = []
        self.plans: dict[str, list[dict]] = {}
        self.error = ""

    def status(self) -> dict:
        return {"connected": self.client is not None, "account": self.account, "holdings": len(self.rows), "error": self.error}

    def _reset(self) -> None:
        self.client, self.account, self.rows, self.warnings, self.plans = None, None, [], [], {}

    def start(self, port: int) -> str:
        """Register this app and return the Zerodha sign-in URL."""
        redirect = f"http://127.0.0.1:{port}/callback/kite"
        try:
            r = requests.post(f"{BASE}/register", json={"client_name": "MoneyLens (local, read-only)", "redirect_uris": [redirect], "grant_types": ["authorization_code"], "response_types": ["code"], "token_endpoint_auth_method": "none"}, timeout=TIMEOUT)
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
            self._reset()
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
                self.client = McpClient(token)
                self._load()
            except KiteError as e:
                self._reset()
                self.error = str(e)
                raise

    def _load(self) -> None:
        profile = self.client.call("portfolio", "profile")
        self.account = {"id": profile.get("user_id") or "", "name": profile.get("user_shortname") or profile.get("user_name") or ""}
        self.rows, self.warnings = combine(self.client.call_all("portfolio", "holdings"), self.client.call_all("portfolio", "positions"))

    def preview(self, portfolio: str, root: Path = ROOT) -> dict:
        with self.lock:
            if not self.client:
                raise KiteError("Connect to Zerodha first")
            try:
                self._load()
            except KiteError as e:
                self._reset()
                self.error = str(e)
                raise
            _, holdings = manage._read_csv(manage._paths(root)["holdings"], manage.HOLDINGS_HEADER)
            items = plan(self.rows, [h for h in holdings if h["portfolio"] == portfolio])
            self.plans = {portfolio: items}
            return {"portfolio": portfolio, "account": self.account, "items": items, "warnings": self.warnings}

    def commit(self, portfolio: str, remove: set[str], root: Path = ROOT) -> list[str]:
        """Apply exactly what was previewed, once."""
        with self.lock:
            items = self.plans.pop(portfolio, None)
            if items is None:
                raise KiteError("Preview this portfolio first")
            return apply(portfolio, items, remove, root)

    def logout(self) -> None:
        with self.lock:
            client = self.client
            self._reset()
            self.error = ""
            if client:
                try:
                    client.call("session", "logout")
                except KiteError:
                    pass


CONNECTION = Connection()
