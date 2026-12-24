"""Import portfolio exports from brokers and finance portals into holdings.csv / transactions.csv.

Each source is a Profile: a header signature used for auto-detection plus column aliases per field.
Anything unrecognized falls back to the "generic" profile, where the user maps columns explicitly.
Only the mapped fields are kept; everything else in the file (account numbers, names, etc.) is dropped.

CLI:  python -m pipeline.importer <file> --portfolio "Name" [--portal zerodha_holdings] [--dry-run]
"""

import argparse
import base64
import csv
import io
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .config import ROOT

HOLDING_FIELDS = ["symbol", "isin", "name", "exchange", "quantity", "avg_cost", "cost_total", "currency"]
TXN_FIELDS = ["date", "side", "symbol", "isin", "name", "exchange", "quantity", "price", "amount", "currency"]
REQUIRED = {"holdings": [["symbol", "isin"], ["quantity"]], "transactions": [["symbol", "isin"], ["date"], ["side"], ["quantity"]]}

BUY_WORDS = {"buy", "b", "bot", "bought", "purchase", "buy to open", "reinvestment", "reinvest shares"}
SELL_WORDS = {"sell", "s", "sld", "sold", "sale", "sell to close"}


def norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


@dataclass
class Profile:
    key: str
    label: str
    kind: str  # holdings | transactions
    signature: list[str]  # normalized headers that must all be present
    cols: dict[str, list[str]]  # field -> header aliases (any spelling; normalized on compare)
    market: str = "US"  # US | IN (default exchange/currency)
    side_map: dict[str, str] = field(default_factory=dict)  # extra raw side value -> BUY/SELL
    skip_side: bool = False  # rows whose side isn't buy/sell are ignored (dividends, fees...)
    section: str | None = None  # IBKR-style multi-section CSV: section name to read
    include: dict[str, list[str]] = field(default_factory=dict)  # column alias -> allowed values (case-insensitive)
    exclude: dict[str, str] = field(default_factory=dict)  # column alias -> regex of values to drop
    signed_qty: bool = False  # buy/sell given by quantity sign (no side column)
    side_re: dict[str, str] = field(default_factory=dict)  # regex on the side text -> BUY/SELL, for descriptive actions
    month_first: bool = False  # dates like 05-06-2026 mean May 6


# Column layouts follow published samples/importers (see docs/importing.md for sources and confidence).
PROFILES: list[Profile] = [
    Profile(
        "zerodha_tradebook", "Zerodha Console tradebook", "transactions", ["symbol", "isin", "tradedate", "tradetype"],
        {"symbol": ["symbol"], "isin": ["isin"], "date": ["trade_date"], "exchange": ["exchange"], "side": ["trade_type"], "quantity": ["quantity"], "price": ["price"]},
        market="IN", include={"segment": ["EQ"]},
    ),
    Profile(
        "zerodha_holdings", "Zerodha Console holdings", "holdings", ["symbol", "quantityavailable", "averageprice"],
        {"symbol": ["Symbol"], "isin": ["ISIN"], "quantity": ["Quantity Available"], "avg_cost": ["Average Price"]},
        market="IN",
    ),
    Profile(
        "groww_orders", "Groww order history", "transactions", ["stockname", "isin", "type", "quantity"],
        {"name": ["Stock name"], "symbol": ["Symbol"], "isin": ["ISIN"], "side": ["Type"], "quantity": ["Quantity"], "amount": ["Value"], "exchange": ["Exchange"], "date": ["Execution date and time"]},
        market="IN", exclude={"Order status": r"cancel|reject|fail"},
    ),
    Profile(
        "groww_holdings", "Groww holdings statement", "holdings", ["stockname", "isin", "quantity"],
        {"name": ["Stock Name"], "isin": ["ISIN"], "quantity": ["Quantity"], "avg_cost": ["Average buy price", "Average Buy Price"], "cost_total": ["Buy value", "Buy Value"]},
        market="IN",
    ),
    Profile(
        "fidelity_positions", "Fidelity positions", "holdings", ["accountnumber", "symbol", "description", "quantity", "lastprice"],
        {"symbol": ["Symbol"], "name": ["Description"], "quantity": ["Quantity"], "avg_cost": ["Cost Basis Per Share", "Average Cost Basis"], "cost_total": ["Cost Basis Total", "Cost Basis"]},
    ),
    Profile(
        "fidelity_history", "Fidelity account history", "transactions", ["rundate", "action", "symbol", "quantity", "price"],
        {"date": ["Run Date"], "side": ["Action"], "symbol": ["Symbol"], "name": ["Description"], "quantity": ["Quantity"], "price": ["Price ($)", "Price"], "amount": ["Amount ($)", "Amount"]},
        skip_side=True, month_first=True,
        # Stock awards and ESPP arrive as deposits whose amount is their taxable value, i.e. their cost.
        side_re={r"^(YOU BOUGHT|REINVESTMENT|CONVERSION SHARES DEPOSITED)\b": "BUY", r"^YOU SOLD\b": "SELL"},
        # Options are listed as "-XLU260814C46"; money market funds are the cash balance.
        exclude={"Symbol": r"^-|^(SPAXX|FDRXX|FZFXX|SPRXX|FCASH)\b", "Description": r"money market|^cash$"},
    ),
    Profile(
        "schwab_positions", "Charles Schwab positions", "holdings", ["symbol", "description", "qtyquantity"],
        {"symbol": ["Symbol"], "name": ["Description"], "quantity": ["Qty (Quantity)", "Quantity"], "cost_total": ["Cost Basis"]},
    ),
    Profile(
        "schwab_transactions", "Charles Schwab transactions", "transactions", ["date", "action", "symbol", "feescomm"],
        {"date": ["Date"], "side": ["Action"], "symbol": ["Symbol"], "name": ["Description"], "quantity": ["Quantity"], "price": ["Price"], "amount": ["Amount"]},
        skip_side=True,
    ),
    Profile(
        "robinhood_activity", "Robinhood account activity", "transactions", ["activitydate", "instrument", "transcode", "quantity"],
        {"date": ["Activity Date"], "symbol": ["Instrument"], "name": ["Description"], "side": ["Trans Code"], "quantity": ["Quantity"], "price": ["Price"], "amount": ["Amount"]},
        skip_side=True,
    ),
    Profile(
        "ibkr_trades", "Interactive Brokers activity statement (trades)", "transactions", ["symbol", "datetime", "quantity", "tprice"],
        {"symbol": ["Symbol"], "date": ["Date/Time"], "quantity": ["Quantity"], "price": ["T. Price"], "amount": ["Proceeds"], "currency": ["Currency"]},
        section="Trades", include={"Asset Category": ["Stocks"]}, signed_qty=True,
    ),
    Profile(
        "google_finance", "Google Finance transactions", "transactions", ["type", "date", "shares"],
        {"symbol": ["Ticker", "Symbol"], "name": ["Asset Name"], "date": ["Date"], "side": ["Type"], "quantity": ["Shares"], "price": ["Price Per Share (USD)", "Price"], "amount": ["Total Cost (USD)", "Total"], "currency": ["Currency"]},
    ),
]
GENERIC = Profile("generic", "Generic CSV/JSON (map columns)", "holdings", [], {})
BY_KEY = {p.key: p for p in PROFILES + [GENERIC]}


# ---------- reading ----------

def _rows_from_bytes(data: bytes, filename: str) -> list[list[str]]:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        # Some exports (e.g. Zerodha Console) store a stale 1x1 sheet dimension, which truncates read-only reads.
        ws.reset_dimensions()
        return [["" if c is None else (c.isoformat()[:10] if isinstance(c, (datetime, date)) else str(c)) for c in row] for row in ws.iter_rows(values_only=True)]
    text = data.decode("utf-8-sig", errors="replace")
    if name.endswith(".json") or text.lstrip().startswith(("{", "[")):
        return _rows_from_json(json.loads(text))
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect)]


def _rows_from_json(obj) -> list[list[str]]:
    if isinstance(obj, dict):
        lists = [v for v in obj.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        obj = max(lists, key=len) if lists else [obj]
    if not isinstance(obj, list):
        raise ValueError("JSON must be a list of objects, or an object containing one")
    headers: list[str] = []
    for o in obj:
        for k in o:
            if k not in headers:
                headers.append(k)
    return [headers] + [["" if o.get(h) is None else str(o.get(h)) for h in headers] for o in obj]


def _extract_section(rows: list[list[str]], section: str) -> list[list[str]] | None:
    """IBKR-style CSV: rows like 'Trades,Header,...' / 'Trades,Data,...'."""
    head, body = None, []
    for r in rows:
        if len(r) > 2 and r[0] == section:
            if r[1] == "Header" and head is None:
                head = r[2:]
            elif r[1] == "Data" and head is not None:
                rec = dict(zip(head, r[2:]))
                if rec.get("DataDiscriminator", "Order") in ("Order", "Trade", ""):
                    body.append(r[2:])
    return [head] + body if head else None


def _find_header(rows: list[list[str]], profile: Profile | None) -> int:
    """Index of the header row: first row (within the first 40) that satisfies the signature, else first wide row."""
    for i, r in enumerate(rows[:40]):
        n = {norm(c) for c in r}
        if profile and profile.signature and all(s in n for s in profile.signature):
            return i
    for i, r in enumerate(rows[:40]):
        if sum(1 for c in r if c.strip()) >= 2:
            return i
    return 0


def detect(rows: list[list[str]]) -> Profile:
    for p in PROFILES:
        if p.section:
            if any(len(r) > 1 and r[0] == p.section and r[1] == "Header" for r in rows[:500]):
                sec = _extract_section(rows, p.section)
                if sec and all(s in {norm(c) for c in sec[0]} for s in p.signature):
                    return p
            continue
        for r in rows[:40]:
            n = {norm(c) for c in r}
            if all(s in n for s in p.signature):
                return p
    return GENERIC


# ---------- parsing values ----------

def num(v) -> float | None:
    s = str(v or "").strip()
    if s in ("", "--", "-", "n/a", "N/A", "NA"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^0-9.\-eE]", "", s)
    if s in ("", "-", "."):
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return -abs(x) if neg else x


DATE_FORMATS = ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d, %H:%M:%S", "%Y%m%d", "%m/%d/%Y", "%m/%d/%y", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%Y/%m/%d"]


def parse_date(v: str, month_first: bool = False) -> str | None:
    s = re.sub(r"\s+as of.*$", "", str(v or "").strip(), flags=re.I)
    if not s:
        return None
    # Full value first, then just the date part ("2026-01-05, 10:30:00", "13-12-2026 10:15 AM", ISO timestamps).
    for candidate in (s, s.split("T")[0], s.split(" ")[0].rstrip(",")):
        for f in (["%m-%d-%Y", "%m-%d-%y"] if month_first else []) + DATE_FORMATS:
            try:
                return datetime.strptime(candidate, f).date().isoformat()
            except ValueError:
                pass
    return None


def parse_side(v: str, extra: dict[str, str], patterns: dict[str, str] | None = None) -> str | None:
    s = str(v or "").strip().lower()
    for rx, side in (patterns or {}).items():
        if re.search(rx, s, re.I):
            return side
    if s.upper() in extra:
        return extra[s.upper()]
    if s in BUY_WORDS:
        return "BUY"
    if s in SELL_WORDS:
        return "SELL"
    return None


CASH_PAT = re.compile(r"\*\*|^cash|pending activity|account total|^total|money market|^-+$", re.I)


# ---------- main entry ----------

@dataclass
class ImportResult:
    portal: str
    portal_label: str
    kind: str
    columns: list[str]
    mapping: dict[str, str]
    records: list[dict]
    warnings: list[str]
    skipped: int
    needs_mapping: bool

    def to_json(self, preview: int | None = 50) -> dict:
        d = self.__dict__.copy()
        d["total"] = len(self.records)
        d["records"] = self.records[:preview] if preview else self.records
        d["fields"] = HOLDING_FIELDS if self.kind == "holdings" else TXN_FIELDS
        d["profiles"] = [{"key": p.key, "label": p.label, "kind": p.kind} for p in PROFILES + [GENERIC]]
        return d


def auto_mapping(profile: Profile, headers: list[str]) -> dict[str, str]:
    by_norm = {norm(h): h for h in headers if h}
    out = {}
    for f, aliases in profile.cols.items():
        for a in aliases:
            if norm(a) in by_norm:
                out[f] = by_norm[norm(a)]
                break
    return out


GUESS = {
    "symbol": ["symbol", "ticker", "tradingsymbol", "scrip", "instrument", "stocksymbol", "code"],
    "isin": ["isin"],
    "name": ["name", "description", "stockname", "company", "security", "assetname", "instrumentname"],
    "exchange": ["exchange", "market"],
    "quantity": ["quantity", "qty", "shares", "units", "quantityavailable", "holdings"],
    "avg_cost": ["avgcost", "averagecost", "averageprice", "avgprice", "costpershare", "buyprice", "averagebuyprice", "averagecostbasis"],
    "cost_total": ["costbasis", "costbasistotal", "totalcost", "investedvalue", "buyvalue", "invested"],
    "currency": ["currency", "ccy"],
    "date": ["date", "tradedate", "transactiondate", "activitydate", "orderdate"],
    "side": ["type", "side", "action", "transactiontype", "tradetype", "buysell", "transcode"],
    "price": ["price", "tradeprice", "tprice", "rate"],
    "amount": ["amount", "total", "value", "netamount", "proceeds"],
}


def guess_mapping(headers: list[str], kind: str) -> dict[str, str]:
    fields = HOLDING_FIELDS if kind == "holdings" else TXN_FIELDS
    by_norm = {norm(h): h for h in headers if h}
    out = {}
    for f in fields:
        hit = next((by_norm[g] for g in GUESS.get(f, []) if g in by_norm), None)
        if hit:
            out[f] = hit
    return out


def parse_file(data: bytes, filename: str, portal: str | None = None, mapping: dict[str, str] | None = None, kind: str | None = None) -> ImportResult:
    rows = _rows_from_bytes(data, filename)
    profile = BY_KEY.get(portal) if portal and portal != "auto" else detect(rows)
    if profile is None:
        raise ValueError(f"Unknown portal {portal!r}")
    warnings: list[str] = []
    if profile.section:
        rows = _extract_section(rows, profile.section) or rows
    h = _find_header(rows, profile)
    headers = [c.strip() for c in rows[h]] if rows else []
    body = rows[h + 1 :]
    kind = kind or profile.kind
    if profile is GENERIC:
        use = dict(mapping) if mapping else guess_mapping(headers, kind)
    else:
        use = {**auto_mapping(profile, headers), **(mapping or {})}
    use = {f: c for f, c in use.items() if c in headers}
    missing = [alts for alts in REQUIRED[kind] if not any(a in use for a in alts) and not (alts == ["side"] and profile.signed_qty)]
    needs_mapping = bool(missing)
    if needs_mapping:
        warnings.append("Map these fields to columns: " + ", ".join(" or ".join(a) for a in missing))

    idx = {f: headers.index(c) for f, c in use.items()}
    get = lambda r, f: (r[idx[f]].strip() if f in idx and idx[f] < len(r) and r[idx[f]] is not None else "")  # noqa: E731
    hnorm = {norm(h): i for i, h in enumerate(headers)}
    include = {hnorm[norm(c)]: {v.lower() for v in vals} for c, vals in profile.include.items() if norm(c) in hnorm}
    exclude = {hnorm[norm(c)]: re.compile(rx, re.I) for c, rx in profile.exclude.items() if norm(c) in hnorm}
    records, skipped = [], 0
    if not needs_mapping:
        for r in body:
            if not any(str(c).strip() for c in r):
                continue
            cell = lambda i: str(r[i]).strip() if i < len(r) else ""  # noqa: E731
            if any(cell(i).lower() not in ok for i, ok in include.items()) or any(rx.search(cell(i)) for i, rx in exclude.items()):
                skipped += 1
                continue
            sym, isin, name = get(r, "symbol"), get(r, "isin").upper(), get(r, "name")
            if CASH_PAT.search(sym or name or "") and not isin:
                skipped += 1
                continue
            if not sym and not isin:
                skipped += 1
                continue
            qty = num(get(r, "quantity"))
            if qty is None or qty == 0:
                skipped += 1
                continue
            rec = {"symbol": sym, "isin": isin, "name": name or sym, "exchange": get(r, "exchange").upper(), "currency": get(r, "currency").upper()}
            if kind == "holdings":
                rec.update(quantity=abs(qty), avg_cost=num(get(r, "avg_cost")), cost_total=num(get(r, "cost_total")))
                if rec["avg_cost"] is None and rec["cost_total"] is not None and rec["quantity"]:
                    rec["avg_cost"] = abs(rec["cost_total"]) / rec["quantity"]
            else:
                d = parse_date(get(r, "date"), profile.month_first)
                side = parse_side(get(r, "side"), profile.side_map, profile.side_re) if "side" in idx else ("BUY" if qty > 0 else "SELL")
                if side is None:
                    skipped += 1
                    if profile.side_re:
                        # Shares moved without a trade (transfer, split, stock award): the share count will need checking.
                        warnings.append(f"{sym}: {abs(qty):g} shares on {get(r, 'date')} weren't a buy or sell ({' '.join(get(r, 'side').split()[:2]).title()}); not imported")
                    elif not profile.skip_side:
                        warnings.append(f"Unrecognized buy/sell value {get(r, 'side')!r}; row skipped")
                    continue
                if d is None:
                    skipped += 1
                    warnings.append(f"Unrecognized date {get(r, 'date')!r}; row skipped")
                    continue
                price = num(get(r, "price"))
                amount = num(get(r, "amount"))
                if price is None and amount is not None:
                    price = abs(amount) / abs(qty)
                rec.update(date=d, side=side, quantity=abs(qty), price=abs(price) if price is not None else None, amount=abs(amount) if amount is not None else (abs(qty) * price if price else None))
            records.append(rec)
    # Collapse duplicate warnings.
    warnings = list(dict.fromkeys(warnings))[:20]
    return ImportResult(profile.key, profile.label, kind, headers, use, records, warnings, skipped, needs_mapping)


# ---------- conversion + writing ----------

INDIA_PROFILES = {p.key for p in PROFILES if p.market == "IN"}


def _resolve_in(rec: dict, portal: str, warnings: list[str]) -> tuple[str, str] | None:
    """(symbol, exchange) for an Indian listing; resolves ISIN-only rows via BSE search."""
    sym, exch = rec["symbol"], rec["exchange"] if rec["exchange"] in ("NSE", "BSE") else "NSE"
    if sym and not sym.isdigit():
        return re.sub(r"-(EQ|BE|BZ)$", "", sym.upper()), exch
    if sym.isdigit():
        return sym, "BSE"
    from . import bse

    try:
        text = bse._get("PeerSmartSearch/w", {"Type": "SS", "text": rec["isin"]})
    except Exception:  # noqa: BLE001
        text = ""
    for span in re.findall(r"<span>(.*?)</span>", text or "", flags=re.S):
        f = [x.strip() for x in re.split(r"(?:&nbsp;)+", re.sub(r"<[^>]+>", "", span)) if x.strip()]
        if len(f) >= 3 and f[1].upper() == rec["isin"]:
            return f[0].upper(), "NSE"
    warnings.append(f"Couldn't resolve ISIN {rec['isin']} ({rec['name']}); skipped")
    return None


def _us_symbol(sym: str) -> tuple[str, str]:
    m = re.match(r"^([A-Z]+):(.+)$", sym.strip().upper())
    if m:
        ex = {"NSE": "NSE", "BOM": "BSE", "BSE": "BSE"}.get(m.group(1), "US")
        return m.group(2), ex
    return sym.strip().upper(), "US"


def to_rows(result: ImportResult, portfolio: str) -> tuple[list[dict], list[dict], list[str]]:
    warnings: list[str] = []
    india = result.portal in INDIA_PROFILES
    holdings, txns = [], []
    for rec in result.records:
        if india or (rec["isin"] and not rec["symbol"]):
            r = _resolve_in(rec, result.portal, warnings)
            if not r:
                continue
            sym, exch = r
        else:
            sym, exch = _us_symbol(rec["symbol"])
        if result.kind == "holdings":
            holdings.append({"portfolio": portfolio, "symbol": sym, "exchange": exch, "name": rec["name"], "quantity": f"{rec['quantity']:g}", "avg_cost": f"{rec['avg_cost']:.4f}" if rec["avg_cost"] else ""})
        else:
            currency = rec["currency"] or ("INR" if exch in ("NSE", "BSE") else "")
            ticker = f"{'BOM' if exch == 'BSE' else exch if exch == 'NSE' else 'NYSE'}:{sym}"
            txns.append({
                "Portfolio": portfolio, "Asset Name": rec["name"], "Ticker": ticker, "Type": rec["side"], "Date": rec["date"],
                "Shares": f"{rec['quantity']:g}", "Price Per Share (USD)": f"{rec['price']:.4f}" if rec["price"] is not None else "",
                "Total Cost (USD)": f"{rec['amount']:.2f}" if rec["amount"] is not None else "", "Currency": currency,
            })
    return holdings, txns, list(dict.fromkeys(warnings))


HOLDINGS_HEADER = ["portfolio", "symbol", "exchange", "name", "quantity", "avg_cost", "cost_basis_usd", "type", "yf_symbol", "price", "prev_close", "news_query", "contrib_start", "proxy"]
TXN_HEADER = ["Portfolio", "Asset Name", "Ticker", "Type", "Date", "Shares", "Price Per Share (USD)", "Total Cost (USD)", "Currency"]


def _replace_portfolio(path: Path, header: list[str], key: str, portfolio: str, new_rows: list[dict]) -> int:
    rows, cols = [], list(header)
    if path.exists():
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = list(dict.fromkeys(list(reader.fieldnames or []) + header))
            rows = [r for r in reader if (r.get(key) or "").strip() != portfolio]
    rows += new_rows
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    return len(new_rows)


def commit(holdings: list[dict], txns: list[dict], portfolio: str, root: Path = ROOT) -> dict:
    """Write rows into the user's own files (never the *.example files), replacing that portfolio's rows."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = root / ".cache" / "backups" / stamp
    written = {}
    for name, header, key, rows in (("holdings.csv", HOLDINGS_HEADER, "portfolio", holdings), ("transactions.csv", TXN_HEADER, "Portfolio", txns)):
        if not rows:
            continue
        path = root / name
        if path.exists():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup / name)
        written[name] = _replace_portfolio(path, header, key, portfolio, rows)
    return {"written": written, "backup": str(backup) if backup.exists() else None}


def decode_upload(payload: dict) -> bytes:
    data = base64.b64decode(payload.get("data") or "", validate=False)
    if len(data) > 15 * 1024 * 1024:
        raise ValueError("File too large (15 MB max)")
    return data


VALID_PORTFOLIO = re.compile(r"^[\w .&()'-]{1,40}$")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--portfolio", required=True)
    ap.add_argument("--portal", default="auto", choices=["auto"] + list(BY_KEY))
    ap.add_argument("--kind", choices=["holdings", "transactions"], help="For generic files")
    ap.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN", help="Column mapping override, repeatable")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if not VALID_PORTFOLIO.match(args.portfolio):
        ap.error("portfolio name: letters, numbers, spaces and .&()'- only, max 40 chars")
    mapping = dict(m.split("=", 1) for m in args.map)
    res = parse_file(args.file.read_bytes(), args.file.name, args.portal, mapping or None, args.kind)
    print(f"Detected: {res.portal_label} ({res.kind}); {len(res.records)} rows, {res.skipped} skipped")
    for w in res.warnings:
        print("  !", w)
    if res.needs_mapping:
        print("Columns found:", ", ".join(res.columns))
        print('Re-run with --map, e.g. --map symbol="Ticker" --map quantity="Qty"')
        return 2
    holdings, txns, warns = to_rows(res, args.portfolio)
    for w in warns:
        print("  !", w)
    for r in (holdings or txns)[:10]:
        print("  ", r)
    if args.dry_run:
        print("Dry run: nothing written.")
        return 0
    out = commit(holdings, txns, args.portfolio)
    print("Written:", out["written"], "backup:", out["backup"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
