"""Independent check of the generated dashboard data against your files: python -m pipeline.verify

Recomputes the numbers from scratch instead of reusing the pipeline's own functions, so a bug there shows up here.
Prints only problems plus a count; exits 1 if anything is off.
"""

import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import yaml

from .config import HOLDINGS_FILE, OUT, PERSONAL_FILE, TRANSACTIONS_FILE

INDIA = {"NSE", "BSE"}


class Report:
    def __init__(self) -> None:
        self.checks, self.problems = 0, []

    def ok(self, condition, message: str) -> None:
        self.checks += 1
        if not condition:
            self.problems.append(message)

    def near(self, got, want, what: str, tol: float = 0.02) -> None:
        self.ok(got is not None and want is not None and abs(got - want) <= max(tol, abs(want) * 1e-6), f"{what}: dashboard {got}, expected {want}")


def _rows(path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _num(v) -> float:
    return float(v) if v not in (None, "") else 0.0


def _npv(flows: list[tuple[date, float]], rate: float) -> float:
    start = min(d for d, _ in flows)
    return sum(a / (1 + rate) ** ((d - start).days / 365) for d, a in flows)


def _solve(flows: list[tuple[date, float]]) -> float | None:
    lo, hi = -0.9999, 1e4
    if _npv(flows, lo) * _npv(flows, hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if _npv(flows, lo) * _npv(flows, mid) <= 0 else (mid, hi)
    return lo * 100


def check(data: dict, holdings: list[dict], txns: list[dict], personal: dict | None, today: date) -> Report:
    r = Report()
    fx = data["usd_inr"]
    r.ok(50 < fx < 200, f"USD/INR looks wrong: {fx}")
    r.ok(datetime.now(timezone.utc) - datetime.fromisoformat(data["generated_at"]) < timedelta(days=3), f"data is old: {data['generated_at']}")
    shown = {(h["portfolio"], h["exchange"], h["symbol"].upper()): h for h in data["holdings"]}
    r.ok(len(shown) == len(data["holdings"]), "a holding is listed twice in one portfolio")

    # Every row in your files is on the dashboard with the same share count, and nothing extra is.
    net, cost = defaultdict(float), defaultdict(float)
    names = {"NSE": "NSE", "BOM": "BSE", "BSE": "BSE", "FUND": "FUND"}
    dated: dict[tuple, bool] = {}
    for t in sorted(txns, key=lambda t: t["Date"]):
        prefix, _, sym = t["Ticker"].partition(":")
        k, n, total = (t["Portfolio"], names.get(prefix.upper(), "US"), sym.upper()), _num(t["Shares"]), _num(t.get("Total Cost (USD)")) or _num(t["Shares"]) * _num(t["Price Per Share (USD)"])
        dated[k] = dated.get(k, True) and bool(t["Date"])
        if t["Type"].upper() in ("SELL", "SOLD"):
            cost[k] -= cost[k] / net[k] * n if net[k] else 0
            net[k] -= n
        else:
            net[k] += n
            cost[k] += total
    expected = {}
    for h in holdings:
        ex = (h.get("exchange") or "US").upper()
        ex = "US" if ex in ("NASDAQ", "NYSE", "NYSEARCA", "AMEX") else ex
        expected[(h["portfolio"], ex, h["symbol"].upper())] = h
    for k, h in expected.items():
        r.ok(k in shown, f"missing from the dashboard: {k[0]}/{k[2]}")
        if k in shown:
            r.near(shown[k]["quantity"], _num(h["quantity"]), f"{k[0]}/{k[2]} shares", 0.001)
    for k, n in net.items():
        if abs(n) > 0.01:
            r.ok(k in shown, f"trades but no holding: {k[0]}/{k[2]}")
            if k in expected:
                r.near(n, _num(expected[k]["quantity"]), f"{k[0]}/{k[2]} trades vs shares", 0.01)
    r.ok(set(shown) <= set(expected) | set(net), f"unexpected holdings: {sorted(set(shown) - set(expected) - set(net))}")

    # Value, cost, gain and day change per holding.
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for k, h in shown.items():
        who, rate = f"{k[0]}/{k[2]}", fx if k[1] in INDIA else 1.0
        r.ok(h["price"] and h["price"] > 0, f"{who}: no price")
        if not h["price"]:
            continue
        value = h["quantity"] * h["price"] / rate
        r.near(h["value_usd"], value, f"{who} value", 0.05)
        src = expected.get(k, {})
        if k in net and abs(net[k] - h["quantity"]) <= 0.01 and not (k[1] in INDIA and _num(src.get("cost_basis_usd"))):
            want = cost[k] / rate
        elif _num(src.get("cost_basis_usd")):
            want = _num(src["cost_basis_usd"])
        else:
            want = _num(src.get("avg_cost")) * h["quantity"] / rate
        r.ok(want > 0, f"{who}: no cost")
        r.near(h["cost_usd"], want, f"{who} cost", 0.05)
        r.near(h["gain_usd"], value - want, f"{who} gain", 0.1)
        r.near(h["day_change_usd"], h["quantity"] * (h["price"] - h["prev_close"]) / rate, f"{who} day change", 0.05)
        r.ok(abs(h["price"] / h["prev_close"] - 1) < 0.25, f"{who}: price moved {h['price'] / h['prev_close'] - 1:+.0%} in a day; check for a split or bad quote")
        for f in ("value_usd", "cost_usd", "gain_usd"):
            sums[k[0]][f] += h[f]
    r.ok(set(sums) == set(data["portfolios"]), f"tabs {data['portfolios']} don't match portfolios {sorted(sums)}")
    for (p, _, sym), h in shown.items():
        if h["value_usd"] is None:
            continue  # already reported as having no price
        r.near(h["weight_pct"], h["value_usd"] / sums[p]["value_usd"] * 100, f"{p}/{sym} weight", 0.01)

    # Day changes all belong to each market's latest session: a price from an earlier day must not add to today's change.
    def hours(k: tuple) -> str:  # futures (gold) also trade on Sunday evenings and holidays
        return "futures" if (expected.get(k, {}).get("yf_symbol") or "").endswith("=F") else "India" if k[1] in INDIA else "US"

    newest: dict[str, str] = defaultdict(str)
    listed = {k: h for k, h in shown.items() if h.get("price_date") and k[1] != "FUND" and not expected.get(k, {}).get("price")}
    for k, h in listed.items():
        newest[hours(k)] = max(newest[hours(k)], h["price_date"])
    for k, h in shown.items():
        if h.get("price_date") and h["price_date"] < newest[hours(k)]:
            r.ok(abs(h["day_change_usd"] or 0) < 0.005, f"{k[0]}/{k[2]}: counts a change from {h['price_date']}, but its market has traded since")
    for where, day in newest.items():
        if not day:
            continue
        r.ok((today - date.fromisoformat(day)).days <= 5, f"{where} prices stop at {day}")
        late = sum(h["price_date"] < day for k, h in listed.items() if hours(k) == where)
        r.ok(late <= 3 or late <= 0.1 * len(listed), f"{late} {where} prices are older than {day}")

    # The value chart ends at today's value.
    for p, s in {**sums, "All": {"value_usd": sum(s["value_usd"] for s in sums.values())}}.items():
        points = (data.get("value_history") or {}).get(p)
        if points:
            r.near(points[-1]["value"], s["value_usd"], f"{p} chart end", 0.05)

    # So do the other ranges, and the 1-day chart starts at today's value less today's change.
    ranges = data.get("chart_ranges") or {}
    for p, by_range in (ranges.get("value") or {}).items():
        mine = [h for h in shown.values() if p in ("All", h["portfolio"])]
        now = sum(h["value_usd"] or 0 for h in mine)
        for name, points in by_range.items():
            r.near(points[-1]["value"], now, f"{p} {name} chart end", 0.05)
            r.ok([x["date"] for x in points] == sorted({x["date"] for x in points}), f"{p} {name} chart dates are out of order")
        if "1D" in by_range:
            r.near(by_range["1D"][0]["value"], now - sum(h["day_change_usd"] or 0 for h in mine), f"{p} 1-day chart start", 0.05)
    for p, by_range in (ranges.get("balance") or {}).items():
        for name, points in by_range.items():
            r.near(points[-1]["value"], sums[p]["value_usd"], f"{p} {name} balance chart end", 1)
            r.near(points[-1]["paid"], sums[p]["cost_usd"], f"{p} {name} paid in", 1)

    # Contribution accounts: the balance chart ends at today's value and at what was paid in.
    for p, points in (data.get("balance_history") or {}).items():
        r.near(points[-1]["value"], sums[p]["value_usd"], f"{p} balance chart end", 1)
        r.near(points[-1]["paid"], sums[p]["cost_usd"], f"{p} paid in", 1)

    # Prices typed in by hand go out of date; a benchmark only keeps them close.
    for k, h in expected.items():
        if h.get("price") and not h.get("yf_symbol") and k[1] != "CASH":
            when = h.get("price_date")
            if k in shown and k[1] in INDIA and (shown[k].get("price_date") or "") > (when or ""):
                continue  # NSE has a newer price, so the typed-in one isn't used
            r.ok(when and (today - date.fromisoformat(when)).days <= 45, f"{k[0]}/{k[2]}: price {h['price']} was entered {'on ' + when if when else 'without a date'}; update it from your statement")

    # Annualized returns, solved here from the dated trades. A tab gets one only if every holding has dates.
    asof = datetime.fromisoformat(data["generated_at"]).astimezone().date()
    by_tab: dict[str, list] = defaultdict(list)
    for t in txns:
        prefix, _, sym = t["Ticker"].partition(":")
        k = (t["Portfolio"], names.get(prefix.upper(), "US"), sym.upper())
        if t["Date"]:
            sign = 1 if t["Type"].upper() in ("SELL", "SOLD") else -1
            by_tab[k].append((date.fromisoformat(t["Date"]), sign * (_num(t.get("Total Cost (USD)")) or _num(t["Shares"]) * _num(t["Price Per Share (USD)"])) / (fx if k[1] in INDIA else 1.0)))
    for k, h in shown.items():
        if by_tab[k] and dated.get(k) and h.get("xirr_pct") is not None and not h.get("xirr_approx"):
            want = _solve(by_tab[k] + [(asof, h["value_usd"])])
            # Kite's average cost differs from the trade prices by charges, so India rates can drift slightly.
            r.near(h["xirr_pct"], want, f"{k[0]}/{k[2]} XIRR", max(0.05, abs(want or 0) * 0.03 if k[1] in INDIA else 0))
    for p, s in sums.items():
        ret, mine = (data.get("portfolio_returns") or {}).get(p, {}), [k for k in shown if k[0] == p]
        if all(by_tab[k] and dated.get(k) for k in mine):
            flows = [f for k, fs in by_tab.items() if k[0] == p for f in fs]
            r.near(ret.get("xirr_pct"), _solve(flows + [(asof, s["value_usd"])]), f"{p} XIRR", 0.05)

    div = {p: d for p, d in (data.get("dividends") or {}).items()}
    if div:
        for f in ("received", "forward", "pending"):
            r.near(div["All"][f], sum(d[f] for p, d in div.items() if p != "All"), f"dividends {f}", 0.05)

    # Markets: changes and ranges agree with their own charts, and gold is the same price as on your Gold tab.
    for m in data.get("markets") or []:
        r.near(m["day_pct"], (m["price"] / m["prev_close"] - 1) * 100, f"{m['name']} day change", 0.02)
        r.ok(abs(m["day_pct"]) < (12 if m["unit"] == "points" else 20), f"{m['name']}: moved {m['day_pct']:+.1f}% in a day; check for a bad quote")
        r.near(m["values"][-1], m["price"], f"{m['name']} chart end")
        if m["id"] == "usdinr" and not any("Markets:" in w and "USD/INR" in w for w in data.get("warnings") or []):
            r.near(m["price"], fx, "USD/INR on the Markets tab vs the header", 0.0001)
            r.near(m["day_pct"], (data.get("usd_inr_change") or {}).get("day_pct"), "USD/INR day change on the Markets tab vs the header", 0.005)
        for name in ("intraday", "five"):
            if m.get(name):
                times, within = m[name]["times"], m[name]["values"]
                r.near(within[-1], m["price"], f"{m['name']} {name} chart end")
                r.ok(times == sorted(set(times)) and len(times) == len(within), f"{m['name']}: {name} chart times are out of order")
        r.ok(m["dates"] == sorted(set(m["dates"])) and m["dates"][-1] == m["as_of"], f"{m['name']}: chart dates are out of order")
        year_ago = date.fromisoformat(m["as_of"]) - timedelta(days=364)
        year = [v for d, v in zip(m["dates"], m["values"]) if date.fromisoformat(d) >= year_ago]
        r.ok(m["low_52w"] <= min(year) and max(year) <= m["high_52w"], f"{m['name']}: price outside its 52-week range")
        last_year = [v for d, v in zip(m["dates"], m["values"]) if d[:4] < m["as_of"][:4]]
        if last_year:
            r.near(m["ytd_pct"], (m["price"] / last_year[-1] - 1) * 100, f"{m['name']} change this year", 0.05)
        r.ok((today - date.fromisoformat(m["as_of"])).days <= 5, f"{m['name']} stops at {m['as_of']}")
        for k, h in shown.items():
            if m["id"] == "gold" and expected.get(k, {}).get("yf_symbol") == "GC=F" and not h.get("price_late"):
                r.near(h["price"], m["price"], f"{k[0]}/{k[2]} vs the Markets tab")

    # Watched stocks: right day change, and the same price as your holding if you own it.
    listed_ids = [w["id"] for w in data.get("watchlist") or []]
    r.ok(len(listed_ids) == len(set(listed_ids)), "a stock is on the watchlist twice")
    for w in data.get("watchlist") or []:
        if w.get("price") and w.get("prev_close"):
            r.near(w["day_change_pct"], (w["price"] / w["prev_close"] - 1) * 100, f"watchlist {w['symbol']} day change", 0.01)
        for h in data["holdings"]:
            if h.get("id") == w["id"]:
                r.near(w["price"], h["price"], f"watchlist {w['symbol']} vs your holding", 0.0001)

    _check_net_worth(r, data.get("networth"), personal, today)
    return r


def _check_net_worth(r: Report, nw: dict | None, personal: dict | None, today: date) -> None:
    if not personal:
        r.ok(not nw or not (nw["assets"] or nw["liabilities"]), "net worth shown without personal.yaml")
        return
    home, loans, assets = personal.get("home"), personal.get("loans") or [], 0.0
    for key, items in (("loans", loans), ("vehicles", personal.get("vehicles") or []), ("deposits", personal.get("deposits") or [])):
        r.ok(len(nw[key]) == len(items), f"{key}: {len(nw[key])} shown, {len(items)} in personal.yaml")
    for src, got in zip(loans, nw["loans"]):
        r.near(got["balance"], float(src["balance"]), f"{src['name']} balance")
        r.near(got["principal_paid"], float(src["original_amount"]) - float(src["balance"]), f"{src['name']} principal")
        r.near(got["total_paid"], got["principal_paid"] + got["interest_paid"], f"{src['name']} total paid")
        if got["interest_exact"]:
            r.near(got["total_paid"], got["payments_made"] * float(src["payment"]), f"{src['name']} payments", 2)
    if home:
        est = [float(e["value"]) for e in home.get("estimates") or []] or [float(home["purchase_price"])]
        value = sum(est) / len(est)
        owed = sum(float(l["balance"]) for l in loans if l.get("secures") == "home")
        r.near(nw["home"]["value"], value, "home value")
        r.near(nw["home"]["equity"], value - owed, "home equity")
        r.near(nw["home"]["history"][-1]["value"], value, "home chart end")
        assets += value
    for src, got in zip(personal.get("deposits") or [], nw["deposits"]):
        opened, per = date.fromisoformat(str(src["open_date"])), 365 if src.get("compounding") == "daily" else 12
        years = min(max((today - opened).days, 0) / 365.25, src["term_months"] / 12)
        # The dashboard splits the term by calendar days, so allow two days' interest.
        r.near(got["value"], float(src["amount"]) * (1 + float(src["rate_pct"]) / 100 / per) ** (per * years), f"{src['name']} value", float(src["amount"]) * float(src["rate_pct"]) / 100 / 180)
        r.near(got["maturity_value"], float(src["amount"]) * (1 + float(src["rate_pct"]) / 100 / per) ** (per * src["term_months"] / 12), f"{src['name']} at maturity")
        assets += got["value"]
    rate = float(personal.get("depreciation_per_year", 0.15))
    for src, got in zip(personal.get("vehicles") or [], nw["vehicles"]):
        years = (today - date.fromisoformat(str(src["purchase_date"]))).days / 365.25
        r.near(got["value"], float(src["purchase_price"]) * (1 - rate) ** years, f"{src['name']} value", 15)
        assets += got["value"]
    r.near(nw["assets"], assets, "personal assets", 0.05)
    r.near(nw["liabilities"], sum(float(l["balance"]) for l in loans), "liabilities")


def main() -> int:
    data = json.loads((OUT / "portfolio.json").read_text(encoding="utf-8"))
    personal = yaml.safe_load(PERSONAL_FILE.read_text(encoding="utf-8")) if PERSONAL_FILE.exists() else None
    asof = date.fromisoformat(data["networth"]["as_of"]) if data.get("networth") else date.today()
    r = check(data, _rows(HOLDINGS_FILE), _rows(TRANSACTIONS_FILE), personal, asof)
    for path in sorted((OUT / "companies").glob("*.json")):
        c = json.loads(path.read_text(encoding="utf-8"))
        for name in ("values", "intraday", "five"):
            part = (c.get("chart") or {}).get(name)
            if part:
                r.near((part if name == "values" else part["values"])[-1], c["price"], f"{c['symbol']} {name} chart end")
    for p in r.problems:
        print("  ! " + p)
    print(f"Verified {r.checks} numbers: " + ("all correct." if not r.problems else f"{len(r.problems)} need a look."))
    return 1 if r.problems else 0


if __name__ == "__main__":
    sys.exit(main())
