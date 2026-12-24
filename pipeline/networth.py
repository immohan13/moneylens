"""Home, vehicles, loans and CDs: amortization-based principal/interest paid to date, accrued CD interest and net worth."""

from datetime import date

import yaml

from .config import PERSONAL_FILE


def _d(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
    return date(y, m, min(d.day, last))


def payments_made(first_payment: date, as_of: date) -> int:
    """Number of monthly payment dates from first_payment up to and including as_of."""
    if as_of < first_payment:
        return 0
    months = (as_of.year - first_payment.year) * 12 + as_of.month - first_payment.month
    return months + (1 if as_of.day >= first_payment.day else 0)


def loan_path(loan: dict, today: date) -> tuple[list[float], list[float], float]:
    """(balance, cumulative interest) after 0..n payments, and the extra principal paid beyond the schedule.

    Extra principal is assumed to have been paid evenly over time, so the path ends at the lender's balance.
    """
    p0, r, pay = float(loan["original_amount"]), float(loan["rate_pct"]) / 1200, float(loan["payment"])
    n = payments_made(_d(loan["first_payment"]), _d(loan.get("balance_as_of", today)))
    sched = [p0]
    for _ in range(n):
        sched.append(max(0.0, sched[-1] * (1 + r) - pay))
    extra = max(0.0, sched[-1] - float(loan["balance"]))
    balances = [max(0.0, b - extra * k / n) if n else b for k, b in enumerate(sched)]
    interest = [0.0]
    for k in range(n):
        interest.append(interest[-1] + r * balances[k])
    return balances, interest, extra


def loan_status(loan: dict, today: date) -> dict:
    """Principal/interest paid to date.

    Principal paid is exact (original minus the lender's balance). Interest follows the amortization
    schedule; when the balance is below schedule (extra principal paid), the extra is assumed to have been
    paid evenly over time, so interest is an estimate rather than the lender's figure.
    """
    p0 = float(loan["original_amount"])
    r = float(loan["rate_pct"]) / 100 / 12
    pay = float(loan["payment"])
    n = payments_made(_d(loan["first_payment"]), _d(loan.get("balance_as_of", today)))
    balance = float(loan["balance"])

    balances, interest_path, extra = loan_path(loan, today)
    interest = interest_path[-1]
    exact = abs(balances[-1] + extra - balance) < 1.0

    remaining, b = 0, balance
    while b > 0.005 and remaining < 1000:
        b = b * (1 + r) - pay
        remaining += 1
    y, m = divmod(_d(loan.get("balance_as_of", today)).month - 1 + remaining, 12)
    payoff = date(_d(loan.get("balance_as_of", today)).year + y, m + 1, 1)
    return {
        "id": loan["id"], "name": loan["name"], "secures": loan.get("secures"), "rate_pct": float(loan["rate_pct"]),
        "original_amount": p0, "balance": balance, "balance_as_of": str(loan.get("balance_as_of", today)), "payment": pay,
        "payments_made": n, "term_months": int(loan["term_months"]),
        "principal_paid": round(p0 - balance, 2), "interest_paid": round(interest, 2), "interest_exact": exact,
        "extra_principal": round(extra, 2), "total_paid": round(p0 - balance + interest, 2),
        "remaining_payments": remaining, "payoff": payoff.isoformat()[:7],
    }


def vehicle_value(price: float, bought: date, today: date, rate: float) -> float:
    years = max(0.0, (today - bought).days / 365.25)
    return round(price * (1 - rate) ** years, 2)


def home_history(h: dict, value: float, loan: dict | None, today: date) -> list[dict]:
    """House value, equity paid in (down payment + principal) and interest paid, at purchase, each payment and today.

    House values are known only at purchase, at past estimates (`value_history`) and at the current estimates;
    points between those are interpolated and marked known=False.
    """
    bought = _d(h["purchase_date"])
    known = {bought: float(h["purchase_price"])}
    known.update({_d(v["date"]): float(v["value"]) for v in h.get("value_history") or []})
    dates = [_d(e["as_of"]) for e in h.get("estimates") or []]
    if dates:
        known[max(dates)] = value
    knots = sorted((d, v) for d, v in known.items() if d <= today)

    def value_at(d: date) -> float:
        for (d0, v0), (d1, v1) in zip(knots, knots[1:]):
            if d0 <= d <= d1:
                return v0 + (v1 - v0) * (d - d0).days / (d1 - d0).days
        return knots[-1][1]

    balances, interest = [0.0], [0.0]
    paid_on: list[date] = []
    if loan:
        balances, interest, _ = loan_path(loan, today)
        paid_on = [add_months(_d(loan["first_payment"]), k) for k in range(len(balances) - 1)]
    out = []
    for d in sorted({bought, today, *paid_on, *(k for k, _ in knots)}):
        if d < bought:
            continue
        k = sum(p <= d for p in paid_on)
        out.append({
            "date": d.isoformat(), "value": round(value_at(d), 2), "known": d in known,
            "equity_paid": round(float(h.get("down_payment") or 0) + balances[0] - balances[k], 2), "interest": round(interest[k], 2),
        })
    return out


def deposit_status(d: dict, today: date) -> dict:
    """CD value with interest reinvested. `rate_pct` is the nominal annual rate, compounded monthly or daily."""
    amount, rate, term = float(d["amount"]), float(d["rate_pct"]) / 100, int(d["term_months"])
    opened, per_year = _d(d["open_date"]), 365 if d.get("compounding") == "daily" else 12
    matures = add_months(opened, term)
    total_days = (matures - opened).days

    def value_on(day: date) -> float:
        years = term / 12 * min(max((day - opened).days, 0), total_days) / total_days
        return amount * (1 + rate / per_year) ** (per_year * years)

    points = {add_months(opened, k) for k in range(term + 1)} | ({today} if opened < today < matures else set())
    value, final = value_on(today), value_on(matures)
    return {
        "name": d["name"], "amount": amount, "rate_pct": float(d["rate_pct"]), "apy_pct": round(((1 + rate / per_year) ** per_year - 1) * 100, 2),
        "compounding": "daily" if per_year == 365 else "monthly", "term_months": term, "open_date": opened.isoformat(), "maturity_date": matures.isoformat(),
        "matured": today >= matures, "days_left": max(0, (matures - today).days), "progress": round(min(max((today - opened).days / total_days, 0), 1), 4),
        "value": round(value, 2), "interest_earned": round(value - amount, 2),
        "maturity_value": round(final, 2), "maturity_interest": round(final - amount, 2),
        "history": [{"date": p.isoformat(), "value": round(value_on(p), 2)} for p in sorted(points)],
    }


def build(today: date | None = None) -> dict | None:
    if not PERSONAL_FILE.exists():
        return None
    data = yaml.safe_load(PERSONAL_FILE.read_text(encoding="utf-8")) or {}
    today = today or date.today()
    loans = [loan_status(l, today) for l in data.get("loans") or []]
    by_id = {l["id"]: l for l in loans}

    home = None
    if data.get("home"):
        h = data["home"]
        ests = h.get("estimates") or []
        value = sum(e["value"] for e in ests) / len(ests) if ests else float(h["purchase_price"])
        mortgage = next((l for l in loans if l["secures"] == "home"), None)
        costs = dict(h.get("monthly_costs") or {})
        if mortgage:
            costs = {"mortgage": mortgage["payment"], **costs}
        home = {
            "name": h["name"], "purchase_price": float(h["purchase_price"]), "purchase_date": str(h["purchase_date"]),
            "down_payment": float(h.get("down_payment") or 0), "value": round(value, 2),
            "estimates": [{**e, "as_of": str(e["as_of"])} for e in ests],
            "change_since_purchase": round(value - float(h["purchase_price"]), 2),
            "equity": round(value - (mortgage["balance"] if mortgage else 0), 2),
            "equity_at_purchase_price": round(float(h["purchase_price"]) - (mortgage["balance"] if mortgage else 0), 2),
            "mortgage": mortgage["id"] if mortgage else None,
            "monthly_costs": costs, "monthly_total": round(sum(costs.values()), 2),
            "history": home_history(h, value, next((l for l in data.get("loans") or [] if mortgage and l["id"] == mortgage["id"]), None), today),
        }

    dep = float(data.get("depreciation_per_year", 0.15))
    vehicles = []
    for v in data.get("vehicles") or []:
        val = vehicle_value(float(v["purchase_price"]), _d(v["purchase_date"]), today, dep)
        loan = by_id.get(v.get("loan"))
        vehicles.append({
            "name": v["name"], "purchase_price": float(v["purchase_price"]), "purchase_date": str(v["purchase_date"]),
            "value": val, "loan": v.get("loan"), "equity": round(val - (loan["balance"] if loan else 0), 2),
        })

    deposits = [deposit_status(d, today) for d in data.get("deposits") or []]
    return {
        "as_of": today.isoformat(), "deposits": deposits, "home": home, "vehicles": vehicles, "loans": loans, "depreciation_per_year": dep,
        "assets": round((home["value"] if home else 0) + sum(v["value"] for v in vehicles) + sum(d["value"] for d in deposits), 2),
        "liabilities": round(sum(l["balance"] for l in loans), 2),
    }
