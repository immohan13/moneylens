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


def _held_on(h: Holding, day: str) -> tuple[float, float]:
    """Units held at the end of a day and what they cost, by average cost."""
    units = cost = 0.0
    for lot in sorted((l for l in h.lots if l["date"] <= day), key=lambda l: l["date"]):
        n = float(lot["shares"])
        if lot["type"].upper() in ("SELL", "SOLD"):
            cost -= cost * min(1.0, n / units) if units else 0.0
            units = max(0.0, units - n)
        else:
            units += n
            cost += float(lot.get("total") or n * float(lot["price"]))
    return units, cost


def balance_history(holdings: list[Holding], quotes: dict[str, dict]) -> dict[str, list[dict]]:
    """What a portfolio was really worth, and what its shares had cost, on each date.

    Only for portfolios in dollars with a full record of dated trades for everything in them: without the dates there is
    no telling what was held when. Something sold completely shows only if its trades are in the record.
    """
    by_portfolio: dict[str, list[Holding]] = {}
    for h in holdings:
        by_portfolio.setdefault(h.portfolio, []).append(h)
    out = {}
    for name, hs in by_portfolio.items():
        hists = [(quotes.get(h.id) or {}).get("hist") for h in hs]
        if not all(h.lots_complete and h.currency == "USD" and hist and all(l.get("date") for l in h.lots) for h, hist in zip(hs, hists)):
            continue
        points, latest = [], {}
        for d in sorted(set().union(*hists)):
            value = paid = 0.0
            latest.update({h.id: hist[d] for h, hist in zip(hs, hists) if d in hist})
            for h in hs:
                units, cost = _held_on(h, d)
                if not units:
                    continue  # not bought yet, so a stock that listed later needs no price here
                if h.id not in latest:
                    break
                value += units * latest[h.id]  # a fund's price can be a day or a week behind the stocks'
                paid += cost
            else:
                if paid:
                    points.append({"date": d, "value": round(value, 2), "paid": round(paid, 2)})
        if len(points) > 3:
            out[name] = points
    return out
