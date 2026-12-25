"""Weekly value of today's holdings over the past year (what the current portfolio would have been worth)."""

from .holdings import Holding


def value_history(holdings: list[Holding], quotes: dict[str, dict], fx: dict[str, float], current_usd: dict[str, float]) -> dict[str, list[dict]]:
    """Per-portfolio weekly USD value series, plus "All".

    Uses current quantities (not past trades) so it shows how the current mix performed, not account history.
    Holdings without price history (e.g. funds with neither a public price nor a benchmark) are held flat at today's value.
    """
    weeks = sorted({d for q in quotes.values() for d in (q.get("hist") or {})})
    if len(weeks) < 4:
        return {}
    fx_weeks = sorted(fx)

    def rate_at(d: str, last: list[float]) -> float:
        while fx_weeks and last[1] < len(fx_weeks) and fx_weeks[last[1]] <= d:
            last[0] = fx[fx_weeks[last[1]]]
            last[1] += 1
        return last[0]

    out: dict[str, list[float]] = {}
    for h in holdings:
        hist = (quotes.get(h.id) or {}).get("hist") or {}
        series, price = [], None
        fx_state = [next(iter(fx.values()), 92.0), 0]
        first = min(hist) if hist else None
        for d in weeks:
            rate = rate_at(d, fx_state) if h.currency == "INR" else 1.0
            if d in hist:
                price = hist[d]
            if price is None:
                # Before the first available close (recent listings), back-fill with the first close.
                price = hist[first] if first else None
            series.append(price * h.quantity / rate if price is not None else current_usd.get(h.key, 0.0))
        # The last point is today: use the dashboard's own value, so rounding or a slightly different source can't make them differ.
        series[-1] = current_usd.get(h.key, series[-1])
        for key in (h.portfolio, "All"):
            acc = out.setdefault(key, [0.0] * len(weeks))
            for i, v in enumerate(series):
                acc[i] += v
    return {k: [{"date": d, "value": round(v, 2)} for d, v in zip(weeks, vals)] for k, vals in out.items()}


def balance_history(holdings: list[Holding], quotes: dict[str, dict]) -> dict[str, list[dict]]:
    """Weekly balance and money paid in, for accounts of regular contributions (401k, 529).

    Uses the units held on each date, so it matches a plan statement's balance chart. Included are portfolios that hold
    a fund and have a full record of dated purchases for everything in them, so a gifted stock doesn't hide the chart.
    """
    by_portfolio: dict[str, list[Holding]] = {}
    for h in holdings:
        by_portfolio.setdefault(h.portfolio, []).append(h)
    out = {}
    for name, hs in by_portfolio.items():
        hists = [(quotes.get(h.id) or {}).get("hist") for h in hs]
        if not any(h.exchange == "FUND" for h in hs) or not all(h.lots_complete and hist and all(l.get("date") for l in h.lots) for h, hist in zip(hs, hists)):
            continue
        points = []
        for d in sorted(set().union(*hists)):
            value = paid = 0.0
            priced = True
            for h, hist in zip(hs, hists):
                held = [(-1 if lot["type"] in ("SELL", "SOLD") else 1, lot) for lot in h.lots if lot["date"] <= d]
                if not held:
                    continue  # not bought yet, so a stock that listed later needs no price here
                if d not in hist:
                    priced = False
                    break
                value += sum(sign * float(lot["shares"]) for sign, lot in held) * hist[d]
                paid += sum(sign * float(lot["shares"]) * float(lot["price"]) for sign, lot in held)
            if not priced:
                continue
            if paid:
                points.append({"date": d, "value": round(value, 2), "paid": round(paid, 2)})
        if len(points) > 3:
            out[name] = points
    return out
