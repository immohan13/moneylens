"""Edit portfolios, holdings, transactions and personal (home/vehicles/loans) data from the dashboard.

Everything is written to the user's own git-ignored files (never the *.example samples), with a backup of the
previous version in .cache/backups/ before each change.
"""

import csv
import hashlib
import json
import re
import shutil
import threading
from datetime import date, datetime
from pathlib import Path

import yaml

from . import bse
from .config import OUT, ROOT
from .importer import HOLDINGS_HEADER, TXN_HEADER, VALID_PORTFOLIO

LOCK = threading.Lock()
RESERVED = {"all", "markets", "watchlist", "feed", "cds", "home", "net worth"}  # the app's own tabs
EXCHANGES = {"US", "NSE", "BSE", "FUND", "COMMODITY", "CASH"}
TICKER_PREFIX = {"US": "NYSE", "NSE": "NSE", "BSE": "BOM"}
SYMBOL_RE = re.compile(r"^[A-Za-z0-9.&\-_^=]{1,24}$")


class ManageError(ValueError):
    pass


def _paths(root: Path = ROOT) -> dict[str, Path]:
    return {"holdings": root / "holdings.csv", "transactions": root / "transactions.csv", "personal": root / "personal.yaml", "order": root / "portfolios.json"}


def _read_csv(path: Path, header: list[str]) -> tuple[list[str], list[dict]]:
    if not path.exists():
        return list(header), []
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        cols = list(dict.fromkeys(list(r.fieldnames or []) + header))
        return cols, list(r)


def _backup(path: Path) -> None:
    if path.exists():
        d = path.parent / ".cache" / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, d / path.name)


def _write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
    _backup(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def _txn_id(row: dict) -> str:
    raw = "|".join(str(row.get(k, "")) for k in TXN_HEADER)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def _order(p: dict[str, Path], holdings: list[dict], txns: list[dict]) -> list[str]:
    saved = json.loads(p["order"].read_text(encoding="utf-8")) if p["order"].exists() else []
    seen = [r["portfolio"] for r in holdings] + [r["Portfolio"] for r in txns]
    return list(dict.fromkeys([s for s in saved if isinstance(s, str)] + seen))


def _save_order(p: dict[str, Path], order: list[str]) -> None:
    p["order"].write_text(json.dumps(order, indent=1) + "\n", encoding="utf-8")


def _jsonable(o):
    if isinstance(o, (date, datetime)):
        return o.isoformat()[:10]
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_jsonable(v) for v in o]
    return o


def state(root: Path = ROOT) -> dict:
    p = _paths(root)
    _, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    _, txns = _read_csv(p["transactions"], TXN_HEADER)
    personal = yaml.safe_load(p["personal"].read_text(encoding="utf-8")) if p["personal"].exists() else None
    order = _order(p, holdings, txns)
    return {
        "using_samples": not p["holdings"].exists() and not p["transactions"].exists(),
        "portfolios": [
            {
                "name": n,
                "holdings": [{k: v for k, v in h.items() if v not in (None, "")} for h in holdings if h["portfolio"] == n],
                "transactions": [{"id": _txn_id(t), **t} for t in txns if t["Portfolio"] == n],
            }
            for n in order
        ],
        "personal": _jsonable(personal),
    }


# ---------- portfolios ----------

def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not VALID_PORTFOLIO.match(name):
        raise ManageError("Portfolio name: letters, numbers, spaces and .&()'- only (max 40)")
    return name


def _check_new_name(name: str) -> str:
    name = _check_name(name)
    if name.lower() in RESERVED:
        raise ManageError(f"{name!r} is the name of another tab; pick a different one")
    return name


def portfolio_create(name: str, root: Path = ROOT) -> None:
    p = _paths(root)
    name = _check_new_name(name)
    _, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    _, txns = _read_csv(p["transactions"], TXN_HEADER)
    order = _order(p, holdings, txns)
    if name in order:
        raise ManageError(f"Portfolio {name!r} already exists")
    _save_order(p, order + [name])


def portfolio_rename(old: str, new: str, root: Path = ROOT) -> None:
    p = _paths(root)
    new = _check_name(new) if new.strip() == old else _check_new_name(new)
    hcols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    tcols, txns = _read_csv(p["transactions"], TXN_HEADER)
    order = _order(p, holdings, txns)
    if old not in order:
        raise ManageError(f"No portfolio {old!r}")
    if new != old and new in order:
        raise ManageError(f"Portfolio {new!r} already exists")
    for h in holdings:
        if h["portfolio"] == old:
            h["portfolio"] = new
    for t in txns:
        if t["Portfolio"] == old:
            t["Portfolio"] = new
    if p["holdings"].exists() or holdings:
        _write_csv(p["holdings"], hcols, holdings)
    if p["transactions"].exists() or txns:
        _write_csv(p["transactions"], tcols, txns)
    _save_order(p, [new if n == old else n for n in order])


def portfolio_delete(name: str, root: Path = ROOT) -> None:
    p = _paths(root)
    hcols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    tcols, txns = _read_csv(p["transactions"], TXN_HEADER)
    order = _order(p, holdings, txns)
    if name not in order:
        raise ManageError(f"No portfolio {name!r}")
    if p["holdings"].exists():
        _write_csv(p["holdings"], hcols, [h for h in holdings if h["portfolio"] != name])
    if p["transactions"].exists():
        _write_csv(p["transactions"], tcols, [t for t in txns if t["Portfolio"] != name])
    _save_order(p, [n for n in order if n != name])


def portfolio_reorder(order: list[str], root: Path = ROOT) -> None:
    p = _paths(root)
    hcols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    _, txns = _read_csv(p["transactions"], TXN_HEADER)
    current = _order(p, holdings, txns)
    if sorted(order) != sorted(current):
        raise ManageError("Reorder must list every portfolio exactly once")
    rank = {n: i for i, n in enumerate(order)}
    # Dashboard tab order follows the first appearance of each portfolio in holdings.csv.
    if p["holdings"].exists():
        _write_csv(p["holdings"], hcols, sorted(holdings, key=lambda h: rank.get(h["portfolio"], len(rank))))
    _save_order(p, order)


# ---------- holdings ----------

HOLDING_KEYS = ["symbol", "exchange", "name", "quantity", "avg_cost", "cost_basis_usd", "type", "yf_symbol", "price", "prev_close", "price_date", "news_query", "first_buy", "contrib_start", "proxy"]


def _num_or_blank(v, field: str, positive: bool = True) -> str:
    if v in (None, ""):
        return ""
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ManageError(f"{field} must be a number")
    if positive and x < 0:
        raise ManageError(f"{field} can't be negative")
    return f"{x:.12g}"


def _date_or_blank(v, field: str, fmt: str = "%Y-%m-%d") -> str:
    if v in (None, ""):
        return ""
    try:
        datetime.strptime(str(v), fmt)
    except ValueError:
        raise ManageError(f"{field} must look like {fmt.replace('%Y', 'YYYY').replace('%m', 'MM').replace('%d', 'DD')}")
    return str(v)


def holding_upsert(portfolio: str, data: dict, original: dict | None = None, root: Path = ROOT) -> None:
    p = _paths(root)
    portfolio = _check_name(portfolio)
    sym = str(data.get("symbol") or "").strip().upper()
    exch = str(data.get("exchange") or "US").strip().upper()
    if not SYMBOL_RE.match(sym):
        raise ManageError("Symbol: letters, digits and .&-_^= only")
    if exch not in EXCHANGES:
        raise ManageError(f"Exchange must be one of {', '.join(sorted(EXCHANGES))}")
    qty = _num_or_blank(data.get("quantity"), "Quantity")
    if not qty or float(qty) == 0:
        raise ManageError("Quantity must be greater than zero")
    row = {
        "portfolio": portfolio, "symbol": sym, "exchange": exch, "name": str(data.get("name") or sym).strip()[:80], "quantity": qty,
        "avg_cost": _num_or_blank(data.get("avg_cost"), "Average cost"), "cost_basis_usd": _num_or_blank(data.get("cost_basis_usd"), "Cost basis (USD)"),
        "type": {"FUND": "fund", "COMMODITY": "commodity", "CASH": "fund"}.get(exch, str(data.get("type") or "").strip().lower()),
        "yf_symbol": str(data.get("yf_symbol") or "").strip()[:24], "price": _num_or_blank(data.get("price"), "Price"),
        "prev_close": _num_or_blank(data.get("prev_close"), "Previous close"), "news_query": str(data.get("news_query") or "").strip()[:80],
        "first_buy": _date_or_blank(data.get("first_buy"), "First buy"), "contrib_start": _date_or_blank(data.get("contrib_start"), "Contributions start", "%Y-%m"),
        "proxy": str(data.get("proxy") or "").strip().upper()[:12],
    }
    if exch == "CASH":
        row.update(price=row["price"] or "1", prev_close=row["prev_close"] or row["price"] or "1", avg_cost="", cost_basis_usd=row["cost_basis_usd"] or qty)
    if exch in ("FUND", "CASH") and not row["price"] and not row["yf_symbol"]:
        raise ManageError("Funds without a ticker need a manual price")
    if not row["avg_cost"] and not row["cost_basis_usd"] and exch != "CASH":
        raise ManageError("Enter an average cost or a total cost basis (USD)")
    for field, value in (("yf_symbol", row["yf_symbol"]), ("proxy", row["proxy"])):
        if value and not SYMBOL_RE.match(value):
            raise ManageError(f"{field}: invalid ticker")
    cols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    cols = list(dict.fromkeys(cols + ["first_buy", "price_date"]))
    key = lambda h: (h["portfolio"], (h.get("exchange") or "US").upper(), h["symbol"].upper())  # noqa: E731
    target = (original["portfolio"], original["exchange"].upper(), original["symbol"].upper()) if original else (portfolio, exch, sym)
    new_key = (portfolio, exch, sym)
    if not original and any(key(h) == new_key for h in holdings):
        raise ManageError(f"{sym} is already in {portfolio}; edit it instead")
    if new_key != target and any(key(h) == new_key for h in holdings):
        raise ManageError(f"{sym} is already in {portfolio}")
    if exch == "FUND" and row["price"] and not row["yf_symbol"]:
        # A newly entered price is as of today; an untouched one keeps its date.
        old = next((h for h in holdings if key(h) == target), {})
        same = _num_or_blank(old.get("price"), "Price") == row["price"]
        row["price_date"] = (old.get("price_date") or "") if same else datetime.now().strftime("%Y-%m-%d")
    for i, h in enumerate(holdings):
        if key(h) == target:
            holdings[i] = {**h, **row}
            break
    else:
        if original:
            raise ManageError("Holding not found (it may have been changed elsewhere); reload and try again")
        if any(key(h) == new_key for h in holdings):
            raise ManageError(f"{sym} is already in {portfolio}; edit it instead")
        # Insert after the portfolio's last row so tab order is preserved.
        last = max((i for i, h in enumerate(holdings) if h["portfolio"] == portfolio), default=None)
        holdings.insert(last + 1 if last is not None else len(holdings), row)
    _write_csv(p["holdings"], cols, holdings)
    _, txns = _read_csv(p["transactions"], TXN_HEADER)
    order = _order(p, holdings, txns)
    _save_order(p, order)


def holding_delete(portfolio: str, exchange: str, symbol: str, root: Path = ROOT) -> None:
    p = _paths(root)
    cols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    keep = [h for h in holdings if not (h["portfolio"] == portfolio and (h.get("exchange") or "US").upper() == exchange.upper() and h["symbol"].upper() == symbol.upper())]
    if len(keep) == len(holdings):
        raise ManageError("Holding not found")
    _write_csv(p["holdings"], cols, keep)


# ---------- transactions ----------

def _usd_inr() -> float | None:
    try:
        return float(json.loads((OUT / "portfolio.json").read_text(encoding="utf-8"))["usd_inr"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _adjust_holding(root: Path, portfolio: str, exch: str, sym: str, delta: float, cost_delta: float | None) -> None:
    """Keep a holdings row (if any) in step with added/removed trades so quantity and cost don't drift apart.

    cost_delta is in the stock's own currency (a buy's shares x price); None scales cost with quantity
    (sells), which keeps the average cost unchanged.
    """
    p = _paths(root)
    if not p["holdings"].exists():
        return
    cols, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    for h in holdings:
        if h["portfolio"] == portfolio and (h.get("exchange") or "US").upper() == exch and h["symbol"].upper() == sym:
            old = float(h.get("quantity") or 0)
            q = max(0.0, old + delta)
            h["quantity"] = f"{q:g}"
            if q == 0:
                holdings.remove(h)
            elif h.get("avg_cost"):
                if cost_delta is not None:
                    h["avg_cost"] = f"{max(0.0, old * float(h['avg_cost']) + cost_delta) / q:.4f}"
            elif h.get("cost_basis_usd"):
                basis = float(h["cost_basis_usd"])
                if cost_delta is None:
                    basis = basis * q / old if old else basis
                else:
                    fx = 1.0 if exch == "US" else _usd_inr()
                    if not fx:
                        raise ManageError("USD/INR rate unknown; refresh the dashboard once, then retry")
                    basis += cost_delta / fx
                h["cost_basis_usd"] = f"{max(0.0, basis):.2f}"
            _write_csv(p["holdings"], cols, holdings)
            return


def txn_add(portfolio: str, data: dict, root: Path = ROOT) -> None:
    p = _paths(root)
    portfolio = _check_name(portfolio)
    sym = str(data.get("symbol") or "").strip().upper()
    exch = str(data.get("exchange") or "US").strip().upper()
    side = str(data.get("type") or "").strip().upper()
    if not SYMBOL_RE.match(sym) or exch not in TICKER_PREFIX:
        raise ManageError("Transactions need a listed symbol on US, NSE or BSE")
    if side not in ("BUY", "SELL"):
        raise ManageError("Type must be BUY or SELL")
    d = _date_or_blank(data.get("date"), "Date")
    if not d:
        raise ManageError("Date is required")
    if d > date.today().isoformat():
        raise ManageError("Date can't be in the future")
    shares = _num_or_blank(data.get("shares"), "Shares")
    price = _num_or_blank(data.get("price"), "Price")
    if not shares or float(shares) == 0 or not price:
        raise ManageError("Shares and price are required")
    currency = "INR" if exch in ("NSE", "BSE") else "USD"
    row = {
        "Portfolio": portfolio, "Asset Name": str(data.get("name") or sym).strip()[:80], "Ticker": f"{TICKER_PREFIX[exch]}:{sym}", "Type": side, "Date": d,
        "Shares": shares, "Price Per Share (USD)": price, "Total Cost (USD)": f"{float(shares) * float(price):.2f}", "Currency": currency if currency == "INR" else "",
    }
    cols, txns = _read_csv(p["transactions"], TXN_HEADER)
    txns.append(row)
    _write_csv(p["transactions"], cols, sorted(txns, key=lambda t: (t["Portfolio"], t["Date"]), reverse=False))
    buy = side == "BUY"
    _adjust_holding(root, portfolio, exch, sym, float(shares) * (1 if buy else -1), float(shares) * float(price) if buy else None)
    _, holdings = _read_csv(p["holdings"], HOLDINGS_HEADER)
    _save_order(p, _order(p, holdings, txns))


def txn_delete(txn_id: str, root: Path = ROOT) -> None:
    p = _paths(root)
    cols, txns = _read_csv(p["transactions"], TXN_HEADER)
    hit = next((t for t in txns if _txn_id(t) == txn_id), None)
    if not hit:
        raise ManageError("Transaction not found (it may have been changed elsewhere); reload and try again")
    txns.remove(hit)
    _write_csv(p["transactions"], cols, txns)
    prefix, _, sym = hit["Ticker"].partition(":")
    exch = {"NSE": "NSE", "BOM": "BSE", "BSE": "BSE", "FUND": "FUND"}.get(prefix.upper(), "US")
    buy = hit["Type"].upper() in ("BUY", "BOUGHT")
    if buy or hit["Type"].upper() in ("SELL", "SOLD"):
        shares = float(hit["Shares"] or 0)
        cost = float(hit.get("Total Cost (USD)") or 0) or shares * float(hit.get("Price Per Share (USD)") or 0)
        _adjust_holding(root, hit["Portfolio"], exch, sym.upper(), -shares if buy else shares, -cost if buy else None)


# ---------- personal (home / vehicles / loans / CDs) ----------

def _req_num(d: dict, k: str, label: str, allow_zero: bool = True) -> float:
    try:
        x = float(d.get(k))
    except (TypeError, ValueError):
        raise ManageError(f"{label}: {k.replace('_', ' ')} is required and must be a number")
    if x < 0 or (not allow_zero and x == 0):
        raise ManageError(f"{label}: {k.replace('_', ' ')} must be positive")
    return x


def _value_history(home: dict, saved: dict) -> list[dict]:
    """Past house values. When the estimates change, the previous average is kept as a dated point for the Home chart."""
    points = {_date_or_blank(v.get("date"), "House value date"): _req_num(v, "value", "House value", False) for v in home.get("value_history") or []}
    old = [e for e in saved.get("estimates") or [] if e.get("value")]
    if old:
        taken = max(str(e["as_of"]) for e in old)
        newest = max((str(e.get("as_of") or "") for e in home.get("estimates") or []), default="")
        if newest > taken:
            points[taken] = round(sum(float(e["value"]) for e in old) / len(old), 2)
    return [{"date": d, "value": v} for d, v in sorted(points.items()) if d]


def personal_save(data: dict, root: Path = ROOT) -> None:
    """Validate and write personal.yaml. Accepts {home, vehicles, loans, deposits, depreciation_per_year}."""
    p = _paths(root)
    saved = yaml.safe_load(p["personal"].read_text(encoding="utf-8")) or {} if p["personal"].exists() else {}
    out: dict = {}
    home = data.get("home")
    if home:
        _date_or_blank(home.get("purchase_date"), "Home purchase date")
        out["home"] = {
            "name": str(home.get("name") or "Home")[:60], "purchase_price": _req_num(home, "purchase_price", "Home", False),
            "purchase_date": str(home.get("purchase_date") or ""), "down_payment": _req_num(home, "down_payment", "Home"),
            "estimates": [
                {"source": str(e.get("source") or "Estimate")[:30], "value": _req_num(e, "value", "Home estimate", False), "as_of": _date_or_blank(e.get("as_of"), "Estimate date") or date.today().isoformat()}
                for e in home.get("estimates") or [] if e.get("value") not in (None, "")
            ],
            "monthly_costs": {re.sub(r"[^a-z0-9_]", "_", str(k).lower())[:30]: float(v) for k, v in (home.get("monthly_costs") or {}).items() if v not in (None, "")},
        }
        past = _value_history(home, saved.get("home") or {})
        if past:
            out["home"]["value_history"] = past
    loans, ids = [], set()
    for l in data.get("loans") or []:
        lid = re.sub(r"[^a-z0-9_]", "_", str(l.get("id") or l.get("name") or "loan").lower())[:20] or "loan"
        while lid in ids:
            lid += "_"
        ids.add(lid)
        label = f"Loan {l.get('name') or lid}"
        loans.append({
            "id": lid, "name": str(l.get("name") or lid)[:60], "secures": l.get("secures") if l.get("secures") in ("home", "vehicle") else None,
            "original_amount": _req_num(l, "original_amount", label, False), "rate_pct": _req_num(l, "rate_pct", label),
            "term_months": int(_req_num(l, "term_months", label, False)), "first_payment": _date_or_blank(l.get("first_payment"), f"{label} first payment") or None,
            "payment": _req_num(l, "payment", label, False), "balance": _req_num(l, "balance", label),
            "balance_as_of": _date_or_blank(l.get("balance_as_of"), f"{label} balance date") or date.today().isoformat(),
        })
        if not loans[-1]["first_payment"]:
            raise ManageError(f"{label}: first payment date is required")
    vehicles = []
    for v in data.get("vehicles") or []:
        _date_or_blank(v.get("purchase_date"), "Vehicle purchase date")
        if v.get("loan") and v["loan"] not in ids:
            raise ManageError(f"Vehicle {v.get('name')}: linked loan {v['loan']!r} doesn't exist")
        vehicles.append({"name": str(v.get("name") or "Vehicle")[:60], "purchase_price": _req_num(v, "purchase_price", "Vehicle", False), "purchase_date": str(v.get("purchase_date") or ""), **({"loan": v["loan"]} if v.get("loan") else {})})
    deposits = []
    for d in data.get("deposits") or []:
        label = f"CD {d.get('name') or ''}".strip()
        opened = _date_or_blank(d.get("open_date"), f"{label} open date")
        if not opened:
            raise ManageError(f"{label}: open date is required")
        term = int(_req_num(d, "term_months", label, False))
        if not 1 <= term <= 600:
            raise ManageError(f"{label}: term must be 1 to 600 months")
        deposits.append({
            "name": str(d.get("name") or "CD")[:60], "amount": _req_num(d, "amount", label, False), "rate_pct": _req_num(d, "rate_pct", label),
            "term_months": term, "open_date": opened, "compounding": "daily" if d.get("compounding") == "daily" else "monthly",
        })
    if deposits:
        out["deposits"] = deposits
    if vehicles:
        out["vehicles"] = vehicles
    if loans:
        out["loans"] = [{k: val for k, val in l.items() if val is not None} for l in loans]
    out["depreciation_per_year"] = float(data.get("depreciation_per_year") or 0.15)
    _backup(p["personal"])
    p["personal"].write_text("# Edited from the Money Lens Manage page.\n" + yaml.safe_dump(out, sort_keys=False, allow_unicode=True), encoding="utf-8")


# ---------- symbol search ----------

def search(q: str) -> list[dict]:
    q = (q or "").strip()
    if len(q) < 1 or len(q) > 40:
        return []
    out, seen = [], set()
    try:
        import yfinance as yf

        for x in yf.Search(q, max_results=8, news_count=0).quotes:
            if x.get("quoteType") not in ("EQUITY", "ETF", "MUTUALFUND"):
                continue
            sym = x.get("symbol", "")
            exch = "NSE" if sym.endswith(".NS") else "BSE" if sym.endswith(".BO") else "US" if "." not in sym else None
            if not exch:
                continue
            base = re.sub(r"\.(NS|BO)$", "", sym)
            if (exch, base) in seen:
                continue
            seen.add((exch, base))
            out.append({"symbol": base, "exchange": exch, "name": x.get("shortname") or x.get("longname") or base, "type": x.get("quoteType")})
    except Exception:  # noqa: BLE001
        pass
    if len(out) < 3 and re.match(r"^[A-Za-z0-9 &.-]{2,}$", q):
        try:
            text = bse._get("PeerSmartSearch/w", {"Type": "SS", "text": q})
            names = re.findall(r"liclick\('(\d+)','([^']*)'\)", text or "")
            for span, (code, name) in zip(re.findall(r"<span>(.*?)</span>", text or "", flags=re.S), names):
                f = [x.strip() for x in re.split(r"(?:&nbsp;)+", re.sub(r"<[^>]+>", "", span)) if x.strip()]
                if len(f) >= 3 and ("NSE", f[0]) not in seen:
                    seen.add(("NSE", f[0]))
                    out.append({"symbol": f[0].upper(), "exchange": "NSE", "name": name.title(), "type": "EQUITY"})
        except Exception:  # noqa: BLE001
            pass
    return out[:10]


ACTIONS = {
    "portfolio.create": lambda b, r: portfolio_create(b["name"], root=r),
    "portfolio.rename": lambda b, r: portfolio_rename(b["old"], b["new"], root=r),
    "portfolio.delete": lambda b, r: portfolio_delete(b["name"], root=r),
    "portfolio.reorder": lambda b, r: portfolio_reorder(list(b["order"]), root=r),
    "holding.upsert": lambda b, r: holding_upsert(b["portfolio"], b["holding"], b.get("original"), root=r),
    "holding.delete": lambda b, r: holding_delete(b["portfolio"], b["exchange"], b["symbol"], root=r),
    "txn.add": lambda b, r: txn_add(b["portfolio"], b["txn"], root=r),
    "txn.delete": lambda b, r: txn_delete(b["id"], root=r),
    "personal.save": lambda b, r: personal_save(b["personal"], root=r),
}


def apply(action: str, body: dict, root: Path = ROOT) -> None:
    if action not in ACTIONS:
        raise ManageError(f"Unknown action {action!r}")
    with LOCK:
        try:
            ACTIONS[action](body, root)
        except KeyError as e:
            raise ManageError(f"Missing field {e}")
