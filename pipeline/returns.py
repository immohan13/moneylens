"""Money-weighted annualized return (XIRR) from dated cash flows."""

from datetime import date


def xirr(flows: list[tuple[date, float]]) -> float | None:
    """Annual rate r with sum(cf / (1+r)^(days/365)) == 0. Outflows negative, inflows positive."""
    flows = [(d, cf) for d, cf in flows if cf]
    if len(flows) < 2 or not any(cf > 0 for _, cf in flows) or not any(cf < 0 for _, cf in flows):
        return None
    t0 = min(d for d, _ in flows)
    ts = [((d - t0).days / 365.0, cf) for d, cf in flows]

    def npv(r: float) -> float:
        return sum(cf / (1 + r) ** t for t, cf in ts)

    lo, hi = -0.9999, 1e4
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):  # bisection: robust for the mixed-sign flows here
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-7:
            break
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def position_flows(lots: list[dict], first_buy: str | None, cost: float | None, value: float | None, today: date, contrib_start: str | None = None) -> tuple[list[tuple[date, float]], bool] | None:
    """Cash flows for one position, or None if dates are missing.

    Returns (flows, approx). Dated lots give exact flows. A `contrib_start` month spreads the cost as equal
    monthly contributions up to today; otherwise a known first-buy date plus total cost is treated as a single
    purchase. Both of those are approximate.
    """
    if value is None:
        return None
    if contrib_start and cost:
        y, m = (int(x) for x in contrib_start[:7].split("-"))
        months = []
        while (y, m) <= (today.year, today.month):
            months.append(date(y, m, 15) if date(y, m, 15) <= today else today)
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if months:
            return [(d, -cost / len(months)) for d in months] + [(today, value)], True
    dated = [l for l in lots if l.get("date")]
    if dated:
        # Undated (UNTRACKED) lots are placed at the first dated buy, so the result is approximate.
        anchor = first_buy or min(l["date"] for l in dated)
        flows = []
        for l in lots:
            amt = float(l["shares"]) * float(l["price"])
            flows.append((date.fromisoformat(l.get("date") or anchor), amt if l["type"] in ("SELL", "SOLD") else -amt))
        # Lots may be in local currency (INR) while value is USD: rescale buys to the USD cost basis,
        # keeping each lot's dated share of the total.
        buys = -sum(cf for _, cf in flows if cf < 0)
        if cost and buys and all(cf < 0 for _, cf in flows) and abs(buys - cost) / cost > 0.02:
            flows = [(d, cf * cost / buys) for d, cf in flows]
        return flows + [(today, value)], len(dated) < len(lots)
    if first_buy and cost:
        return [(date.fromisoformat(first_buy), -cost), (today, value)], True
    return None


def summarize(flow_sets: list[tuple[list[tuple[date, float]], bool] | None], today: date) -> dict:
    """Combine positions; all must have dates, otherwise no XIRR."""
    if not flow_sets or any(f is None for f in flow_sets):
        return {"xirr_pct": None, "holding_days": None, "xirr_approx": False}
    flows = [cf for fs, _ in flow_sets for cf in fs]
    first = min(d for d, cf in flows if cf < 0) if any(cf < 0 for _, cf in flows) else None
    r = xirr(flows)
    return {
        "xirr_pct": round(r * 100, 2) if r is not None else None,
        "holding_days": (today - first).days if first else None,
        "xirr_approx": any(a for _, a in flow_sets),
    }
