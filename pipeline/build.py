"""Build the dashboard data: python -m pipeline.build [--only SYM ...] [--no-docs] [--no-ai] [--workers N]"""

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from . import bse, dividends, extract, feed, history, markets, networth, prices, ranges, returns, sec, watchlist
from .config import HOLDINGS_FILE, HOME, OUT, PAST_TRADES_FILE, TRANSACTIONS_FILE, write_json
from .holdings import Holding, load_all, load_closed
from .insights import LLM, ai_priority, company_insight, portfolio_digest, write_insights
from .news import fetch_news
from .prices import fetch_quotes

log = logging.getLogger("pipeline")

DOC_LABELS = {
    "transcript": "Earnings call transcript",
    "results": "Quarterly results",
    "presentation": "Investor presentation",
    "annual": "Annual report",
    "quarterly": "Quarterly report",
    "earnings": "Earnings release",
}


def find_documents(h: Holding) -> tuple[list[dict], list[dict], list[str]]:
    docs, filings, notes = [], [], []
    if h.asset_type == "commodity":
        return docs, filings, ["Commodity holding: no filings or transcripts. Value uses the front-month COMEX futures price, which can differ slightly from spot and dealer buyback prices."]
    if h.asset_type == "fund":
        return docs, filings, ["Fund without a public price feed: price comes from the price column in holdings.csv. Update it from your plan statement."]
    if h.market == "IN":
        code = bse.resolve_code(h)
        if not code:
            return docs, filings, [f"No BSE scrip code found for {h.symbol}; add a bse_code column to holdings.csv"]
        latest: dict[str, dict] = {}
        for a in sorted(bse.announcements(code), key=lambda a: a["date"], reverse=True):
            kind = bse.classify(a)
            if kind in ("transcript", "results", "presentation"):
                if kind not in latest and a["url"]:
                    latest[kind] = a
            elif kind:
                filings.append({"kind": kind, "date": a["date"], "category": a["category"], "subcategory": a["subcategory"], "title": a["headline"] or a["title"], "url": a["url"]})
        for kind in ("transcript", "presentation", "results"):
            if kind in latest:
                a = latest[kind]
                docs.append({"kind": kind, "title": DOC_LABELS[kind], "date": a["date"], "url": a["url"], "source": "BSE"})
        if "transcript" not in latest:
            notes.append("No earnings call transcript filed on BSE in the last ~6 months")
        reports = bse.annual_reports(code)
        if reports:
            docs.append({"kind": "annual", "title": f"{DOC_LABELS['annual']} {reports[0]['year']}", "date": str(reports[0]["year"]), "url": reports[0]["url"], "source": "BSE"})
    else:
        cik = sec.cik_for(h.symbol)
        if not cik:
            return docs, filings, [f"{h.symbol} not found in SEC EDGAR"]
        found = sec.latest_filings(cik)
        for kind in ("earnings", "quarterly", "annual"):
            if kind in found:
                f = found[kind]
                docs.append({"kind": kind, "title": f"{DOC_LABELS[kind]} ({f['form']})", "date": f["date"], "url": f["url"], "source": "SEC"})
        notes.append("US call transcripts aren't freely published; using the 8-K earnings release and 10-Q/10-K instead")
    return docs, filings[:25], notes


def position_metrics(h: Holding, q: dict | None, usd_inr: float, total_value: float | None = None) -> dict:
    rate = 1.0 if h.currency == "USD" else usd_inr
    m = {"price": None, "prev_close": None, "value_usd": None, "day_change_usd": None, "day_change_pct": None, "cost_usd": None, "gain_usd": None, "gain_pct": None, "price_date": None, "price_late": False}
    if h.cost_basis_usd is not None:
        m["cost_usd"] = h.cost_basis_usd
    elif h.avg_cost is not None:
        m["cost_usd"] = h.avg_cost * h.quantity / rate
    m["avg_cost_local"] = h.avg_cost if h.avg_cost is not None else (m["cost_usd"] * rate / h.quantity if m["cost_usd"] and h.quantity else None)
    m["avg_cost_approx"] = h.avg_cost is None and h.currency != "USD"
    if not q:
        return m
    m.update(price=q["price"], prev_close=q["prev_close"], price_date=q.get("as_of"), price_late=q.get("late", False))
    m["value_usd"] = q["price"] * h.quantity / rate
    m["day_change_usd"] = (q["price"] - q["prev_close"]) * h.quantity / rate
    m["day_change_pct"] = (q["price"] / q["prev_close"] - 1) * 100 if q["prev_close"] else None
    if m["cost_usd"]:
        m["gain_usd"] = m["value_usd"] - m["cost_usd"]
        m["gain_pct"] = m["gain_usd"] / m["cost_usd"] * 100
    return m


def combine(hs: list[Holding], ms: list[dict], grand_total: float) -> dict:
    """Aggregate one security's positions across portfolios."""
    def total(k: str):
        vals = [m[k] for m in ms]
        return sum(vals) if all(v is not None for v in vals) else None

    qty_total = sum(h.quantity for h in hs)
    c = {
        "price": ms[0]["price"], "prev_close": ms[0]["prev_close"], "price_date": ms[0]["price_date"], "price_late": ms[0]["price_late"], "day_change_pct": ms[0]["day_change_pct"],
        "quantity": qty_total, "value_usd": total("value_usd"), "day_change_usd": total("day_change_usd"), "cost_usd": total("cost_usd"),
        "avg_cost_approx": any(m["avg_cost_approx"] for m in ms),
    }
    c["gain_usd"] = c["value_usd"] - c["cost_usd"] if c["value_usd"] is not None and c["cost_usd"] else None
    c["gain_pct"] = c["gain_usd"] / c["cost_usd"] * 100 if c["gain_usd"] is not None else None
    c["weight_pct"] = c["value_usd"] / grand_total * 100 if c["value_usd"] and grand_total else None
    costs = [(m["avg_cost_local"], h.quantity) for h, m in zip(hs, ms)]
    c["avg_cost_local"] = sum(a * q for a, q in costs) / qty_total if qty_total and all(a is not None for a, _ in costs) else None
    return c


def process(h: Holding, q: dict | None, metrics: dict, taste: dict, llm: LLM, with_docs: bool) -> dict:
    t0 = time.time()
    errors: list[str] = []
    try:
        docs, filings, notes = find_documents(h)
    except Exception as e:  # noqa: BLE001
        docs, filings, notes = [], [], []
        errors.append(f"documents: {e}")
    for d in docs:
        # Quick mode (no downloads) still uses text extracted on earlier runs.
        d["snippets"] = extract.snippets_for(d, taste, cached_only=not with_docs)
        if not d["snippets"] and with_docs:
            d["note"] = "Couldn't extract text (scanned PDF, too large, or download blocked); open the original."
    try:
        news = fetch_news(h)
    except Exception as e:  # noqa: BLE001
        news = []
        errors.append(f"news: {e}")

    context = {k: round(v, 2) if isinstance(v, float) else v for k, v in metrics.items() if k in ("price", "day_change_pct", "gain_pct", "weight_pct")}
    if q:
        context.update({k: round(q[k], 2) for k in ("high_52w", "low_52w", "change_1m_pct", "change_ytd_pct") if q.get(k) is not None})
    company = {"name": h.name, "symbol": h.symbol, "exchange": h.exchange, "context": context}
    insight = company_insight(llm, taste, company, docs, filings, news)
    log.info("%-12s docs=%d snippets=%d news=%d filings=%d (%.0fs)", h.symbol, len(docs), sum(len(d.get("snippets", [])) for d in docs), len(news), len(filings), time.time() - t0)
    return {"docs": docs, "filings": filings, "news": news, "insight": insight, "notes": notes, "errors": errors}


def _saved(holding_id: str) -> dict:
    """What the previous refresh stored for a company."""
    path = OUT / "companies" / f"{holding_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _last_quote(holding_id: str) -> dict | None:
    return _saved(holding_id).get("quote")


def _tab_order(names: list[str]) -> list[str]:
    """Saved order from portfolios.json (Manage page), then first appearance in holdings.csv."""
    present = list(dict.fromkeys(names))
    saved_path = HOME / "portfolios.json"
    saved = json.loads(saved_path.read_text(encoding="utf-8")) if saved_path.exists() else []
    return [n for n in saved if n in present] + [n for n in present if n not in saved]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", nargs="*", help="Only process these symbols (others keep their previous data)")
    ap.add_argument("--no-docs", action="store_true", help="Skip downloading transcripts/reports (fast refresh of prices + news)")
    ap.add_argument("--no-ai", action="store_true", help="Use keyword fallback even if an LLM is configured")
    ap.add_argument("--ai-new", type=int, metavar="N", help="AI only for up to N stocks: new results first, then those without an insight")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("yfinance", "httpx", "openai", "urllib3", "pypdf"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)

    holdings, warnings = load_all(HOLDINGS_FILE, TRANSACTIONS_FILE)
    for w in warnings:
        log.warning(w)
    if not holdings:
        log.info("no holdings yet: building the rest (net worth, watchlist, markets, feed)")
    market_feed = ThreadPoolExecutor(max_workers=1).submit(feed.market)  # can take half a minute, so alongside the rest
    taste = extract.load_taste()
    llm = LLM(disabled=args.no_ai)
    # With --ai-new, everything is built without AI first; `writer` then handles the few stocks that need it.
    writer, llm = (llm, LLM(disabled=True)) if args.ai_new and llm.enabled else (None, llm)
    keep_ai = args.no_ai or args.ai_new is not None
    log.info("%d holdings, AI: %s", len(holdings), f"{writer.label}, for new results at the end" if writer else llm.label)

    watched = watchlist.load(HOME)
    owned = {h.id for h in holdings}
    followed = [h for h in map(watchlist.holding, watched) if h.id not in owned]  # the rest are handled as holdings

    quotes, usd_inr = fetch_quotes(holdings + followed)
    warnings += prices.fill_from_last_time(quotes, holdings, _last_quote) + prices.behind(quotes, holdings)
    prices.fill_from_last_time(quotes, followed, _last_quote)
    securities: dict[str, list[Holding]] = {}
    for h in holdings:
        securities.setdefault(h.id, []).append(h)
    log.info("prices: %d/%d securities, USD/INR %.2f", len(quotes), len(owned) + len(followed), usd_inr)

    metrics = {h.key: position_metrics(h, quotes.get(h.id), usd_inr) for h in holdings}
    totals: dict[str, float] = {}
    for h in holdings:
        totals[h.portfolio] = totals.get(h.portfolio, 0.0) + (metrics[h.key]["value_usd"] or 0.0)
    for h in holdings:
        v = metrics[h.key]["value_usd"]
        metrics[h.key]["weight_pct"] = v / totals[h.portfolio] * 100 if v and totals[h.portfolio] else None
    grand_total = sum(totals.values())
    combined = {sid: combine(hs, [metrics[h.key] for h in hs], grand_total) for sid, hs in securities.items()}

    today = datetime.now().date()
    flows = {
        h.key: returns.position_flows(h.lots if h.lots_complete else [], h.first_buy, metrics[h.key]["cost_usd"], metrics[h.key]["value_usd"], today, h.contrib_start)
        for h in holdings
    }
    for h in holdings:
        metrics[h.key].update(returns.summarize([flows[h.key]], today))
    for sid, hs in securities.items():
        combined[sid].update(returns.summarize([flows[h.key] for h in hs], today))
    portfolio_returns = {p: returns.summarize([flows[h.key] for h in holdings if h.portfolio == p], today) for p in totals}
    portfolio_returns["All"] = returns.summarize(list(flows.values()), today)

    def one_year(keys_vals: list[tuple[float | None, float | None]]) -> tuple[float | None, float]:
        """Value-weighted 1Y price return over holdings with a full year of prices, and the share of value covered."""
        total = sum(v or 0 for v, _ in keys_vals)
        have = [(v, c) for v, c in keys_vals if v is not None and c is not None]
        now = sum(v for v, _ in have)
        ago = sum(v / (1 + c / 100) for v, c in have)
        if not ago or not total:
            return None, 0.0
        return round((now / ago - 1) * 100, 2), round(now / total * 100, 1)

    for h in holdings:
        metrics[h.key]["change_1y_pct"] = (quotes.get(h.id) or {}).get("change_1y_pct")
    for sid, hs in securities.items():
        combined[sid]["change_1y_pct"] = (quotes.get(sid) or {}).get("change_1y_pct")
        if (quotes.get(sid) or {}).get("change_1y_proxy"):
            combined[sid]["change_1y_proxy"] = quotes[sid]["change_1y_proxy"]
    pairs = {h.key: (metrics[h.key]["value_usd"], metrics[h.key]["change_1y_pct"]) for h in holdings}
    for p in totals:
        portfolio_returns[p]["change_1y_pct"], portfolio_returns[p]["change_1y_coverage"] = one_year([pairs[h.key] for h in holdings if h.portfolio == p])
        proxies = sorted({(quotes.get(h.id) or {}).get("change_1y_proxy") for h in holdings if h.portfolio == p} - {None})
        if proxies:
            portfolio_returns[p]["change_1y_proxy"] = ", ".join(proxies)
    portfolio_returns["All"]["change_1y_pct"], portfolio_returns["All"]["change_1y_coverage"] = one_year(list(pairs.values()))

    everything = {**securities, **{h.id: [h] for h in followed}}
    for h in followed:
        m = position_metrics(h, quotes.get(h.id), usd_inr)
        combined[h.id] = {**combine([h], [m], 0), **returns.summarize([], today), "change_1y_pct": (quotes.get(h.id) or {}).get("change_1y_pct")}

    only = {s.upper() for s in args.only} if args.only else None
    companies_dir = OUT / "companies"
    companies_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    recent = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%d")

    results: dict[str, dict] = {}
    todo = [hs[0] for hs in everything.values() if not only or hs[0].symbol.upper() in only]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(process, h, quotes.get(h.id), combined[h.id], taste, llm, not args.no_docs): h for h in todo}
        for fut in as_completed(futs):
            h = futs[fut]
            try:
                results[h.id] = fut.result()
            except Exception as e:  # noqa: BLE001
                log.exception("failed %s", h.symbol)
                results[h.id] = {"docs": [], "filings": [], "news": [], "insight": None, "notes": [], "errors": [str(e)]}

    written: dict[str, dict] = {}
    if writer and not args.no_docs:
        waiting = []
        for sid, r in results.items():
            h = everything[sid][0]
            rank = ai_priority(h.asset_type, _saved(sid).get("insight"), r["docs"], writer.labels)
            if rank is not None:
                company = {"id": sid, "name": h.name, "symbol": h.symbol, "exchange": h.exchange, "context": combined[sid]}
                waiting.append((rank, -(combined[sid]["value_usd"] or 0), company, r))
        waiting.sort(key=lambda w: w[:2])
        written = write_insights(writer, taste, [(c, r) for _, _, c, r in waiting], args.ai_new, today.isoformat())

    current_usd = {h.key: metrics[h.key]["value_usd"] or 0.0 for h in holdings}
    closed, closed_warnings = load_closed(TRANSACTIONS_FILE, PAST_TRADES_FILE, set(totals))
    chart_ranges, price_charts, chart_warnings = ranges.build(holdings, quotes, current_usd, followed, closed)
    warnings += closed_warnings + chart_warnings

    rows, security_rows, researched, own_news = [], [], {}, []
    since = {r["id"]: r["added"] for r in watched}
    for sid, hs in everything.items():
        h0, q = hs[0], quotes.get(sid)
        path = companies_dir / f"{sid}.json"
        if sid in results:
            r = results[sid]
            prev = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if args.no_docs and prev:  # keep previously extracted documents
                r["docs"] = prev.get("documents", r["docs"])
            prev_insight = prev.get("insight") or {}
            if keep_ai and prev_insight.get("mode") == "ai":  # keep the last AI analysis instead of downgrading to keywords
                r["insight"] = prev_insight
            elif (r["insight"] or {}).get("mode") == "ai":
                r["insight"]["as_of"] = today.isoformat()
            r["insight"] = written.get(sid, r["insight"])
        elif path.exists():
            prev = json.loads(path.read_text(encoding="utf-8"))
            r = {"docs": prev.get("documents", []), "insight": prev.get("insight")} | {k: prev.get(k, []) for k in ("filings", "news", "notes", "errors")}
        else:
            r = {"docs": [], "filings": [], "news": [], "insight": None, "notes": [], "errors": []}

        own_news.append((h0, r["news"]))
        security = {"id": sid, "symbol": h0.symbol, "name": h0.name, "exchange": h0.exchange, "market": h0.market, "currency": h0.currency}
        positions = [
            {"portfolio": h.portfolio, "quantity": h.quantity, "first_buy": h.first_buy, "last_trade": h.last_trade, "cost_source": h.source,
             "realized_usd": h.realized if h.currency == "USD" else None, **metrics[h.key]}
            for h in hs if sid in owned
        ]
        first_buys = [h.first_buy for h in hs if h.first_buy]
        detail = security | combined[sid] | {
            "first_buy": min(first_buys) if first_buys else None, "positions": positions, "watching": since.get(sid), "quote": q, "chart": price_charts.get(sid), "chart_proxy": h0.proxy if h0.proxy and not h0.yf_symbol else None,
            "lots": sorted(({**lot, "portfolio": h.portfolio} for h in hs for lot in h.lots), key=lambda lot: lot["date"]),
            "generated_at": now, "documents": r["docs"], "filings": r["filings"], "news": r["news"],
            "insight": r["insight"], "notes": r["notes"], "errors": r["errors"],
        }
        write_json(path, detail)

        ins = r["insight"] or {}
        research = {
            "spark": (q or {}).get("spark", []),
            "insight": {k: ins.get(k) for k in ("headline", "sentiment", "thesis_change", "red_flags", "mode")} if ins else None,
            "latest_doc": max((d["date"] for d in r["docs"] if d.get("date")), default=None), "news_count": len(r["news"]),
            "new_docs": [{"kind": d["kind"], "title": d["title"], "date": d["date"]} for d in r["docs"] if d["kind"] != "annual" and (d.get("date") or "") >= recent],
            "new_insider": [{"date": f["date"], "title": f["title"]} for f in r["filings"] if f["kind"] == "insider" and f["date"] >= recent],
            "sec_return": {k: combined[sid].get(k) for k in ("xirr_pct", "holding_days", "xirr_approx", "change_1y_pct", "change_1y_proxy")},
        }
        researched[sid] = security | combined[sid] | research
        if sid not in owned:
            continue
        security_rows.append(researched[sid])
        for h, pos in zip(hs, positions):
            rows.append(security | {"key": h.key} | pos | research)

    for stale in companies_dir.glob("*.json"):
        if stale.stem not in everything:
            stale.unlink()

    saved = OUT / "portfolio.json"
    previous = json.loads(saved.read_text(encoding="utf-8")).get("markets", []) if saved.exists() else []
    held = {h.yf_symbol: quotes[h.id] for h in holdings if h.yf_symbol and h.id in quotes and not quotes[h.id].get("late")}
    if prices.FX_QUOTE:
        held["INR=X"] = prices.FX_QUOTE  # the rate everything else is converted at
    market_rows, market_warnings = markets.build(held, usd_inr, previous)
    warnings += market_warnings
    fx_change = dict(prices.FX_CHANGE)
    for m in market_rows:
        if m["id"] == "usdinr" and m["price"] == round(usd_inr, 4):
            fx_change["year_pct"] = markets.year_change(m)  # so the header and the chart agree

    digest = portfolio_digest(llm, taste, security_rows)
    portfolio = {
        "generated_at": now,
        "usd_inr": round(usd_inr, 4),
        "usd_inr_change": fx_change,
        "ai_model": llm.label,
        "taste": {k: t["label"] for k, t in taste["topics"].items()},
        "warnings": warnings,
        "digest": digest,
        "portfolios": _tab_order([h.portfolio for h in holdings]),
        "portfolio_returns": portfolio_returns,
        "networth": networth.build(),
        "dividends": dividends.summarize(holdings, dividends.fetch_per_share(holdings), dividends.load_recorded(), flows, usd_inr, today),
        "value_history": history.value_history(holdings, {i: q for i, q in quotes.items() if i in owned}, prices.FX_HISTORY, current_usd),
        "chart_ranges": chart_ranges,
        "balance_history": history.balance_history(holdings, quotes),
        "markets": market_rows,
        "watchlist": [
            {k: researched[r["id"]].get(k) for k in ("id", "symbol", "name", "exchange", "market", "currency", "price", "prev_close", "price_date", "price_late", "day_change_pct", "change_1y_pct", "spark", "insight", "latest_doc")}
            | {k: (quotes.get(r["id"]) or {}).get(k) for k in ("change_1m_pct", "change_ytd_pct", "high_52w", "low_52w")}
            | {"added": r["added"], "owned": r["id"] in owned, "since_added_pct": watchlist.since_added(price_charts.get(r["id"]), researched[r["id"]].get("price"), r["added"])}
            for r in watched
        ],
        "holdings": rows,
    }
    try:
        feed.write(feed.build(market_feed.result(timeout=120), own_news))
    except Exception as e:  # noqa: BLE001
        log.warning("feed: %s", e)
    write_json(OUT / "portfolio.json", portfolio)
    log.info("wrote %s (%d holdings)", OUT / "portfolio.json", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
