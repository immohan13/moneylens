"""Home, vehicles and loans: amortization-based principal/interest paid to date and net worth."""

from datetime import date

import yaml

from .config import PERSONAL_FILE


def _d(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def payments_made(first_payment: date, as_of: date) -> int:
    """Number of monthly payment dates from first_payment up to and including as_of."""
    if as_of < first_payment:
        return 0
    months = (as_of.year - first_payment.year) * 12 + as_of.month - first_payment.month
    return months + (1 if as_of.day >= first_payment.day else 0)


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

    sched, interest_sched, path = p0, 0.0, [p0]
    for _ in range(n):
        i = sched * r
        interest_sched += i
        sched = max(0.0, sched + i - pay)
        path.append(sched)
    extra = max(0.0, sched - balance)
    interest = sum(r * max(0.0, path[k] - extra * k / n) for k in range(n)) if n else 0.0
    exact = abs(sched - balance) < 1.0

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

    return {
        "as_of": today.isoformat(), "home": home, "vehicles": vehicles, "loans": loans, "depreciation_per_year": dep,
        "assets": round((home["value"] if home else 0) + sum(v["value"] for v in vehicles), 2),
        "liabilities": round(sum(l["balance"] for l in loans), 2),
    }
