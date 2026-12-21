"""Weekly value of today's holdings over the past year (what the current portfolio would have been worth)."""

from .holdings import Holding


def value_history(holdings: list[Holding], quotes: dict[str, dict], fx: dict[str, float], current_usd: dict[str, float]) -> dict[str, list[dict]]:
    """Per-portfolio weekly USD value series, plus "All".

    Uses current quantities (not past trades) so it shows how the current mix performed, not account history.
    Holdings without price history (e.g. manually priced funds) are held flat at today's value.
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
        for key in (h.portfolio, "All"):
            acc = out.setdefault(key, [0.0] * len(weeks))
            for i, v in enumerate(series):
                acc[i] += v
    return {k: [{"date": d, "value": round(v, 2)} for d, v in zip(weeks, vals)] for k, vals in out.items()}
