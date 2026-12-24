from datetime import date

from pipeline.networth import add_months, deposit_status, home_history, loan_status, payments_made, vehicle_value

# Synthetic 30-year loan: $400k at 6%, 29 on-schedule payments (Aug 2024 - Dec 2026).
MORTGAGE = {"id": "m", "name": "M", "original_amount": 400000, "rate_pct": 6.0, "term_months": 360, "first_payment": "2024-08-01",
            "payment": 2398.20, "balance": 387606.27, "balance_as_of": "2026-12-19"}


def test_payments_made_counts_due_dates():
    assert payments_made(date(2024, 8, 1), date(2026, 12, 19)) == 29
    assert payments_made(date(2025, 1, 9), date(2026, 12, 8)) == 23
    assert payments_made(date(2025, 1, 9), date(2024, 12, 31)) == 0


def test_on_schedule_mortgage_is_exact():
    s = loan_status(MORTGAGE, date(2026, 12, 19))
    assert s["interest_exact"] and s["extra_principal"] == 0
    assert s["principal_paid"] == 12393.73
    assert abs(s["interest_paid"] + s["principal_paid"] - 29 * 2398.20) < 0.05


def test_prepaid_loan_estimates_less_interest_than_schedule():
    car = {**MORTGAGE, "original_amount": 30000, "rate_pct": 4.0, "term_months": 60, "first_payment": "2025-01-09", "payment": 552.50, "balance": 15000.00}
    s = loan_status(car, date(2026, 12, 19))
    scheduled = loan_status({**car, "balance": 19201.84}, date(2026, 12, 19))
    assert not s["interest_exact"] and s["extra_principal"] > 3000
    assert 0 < s["interest_paid"] < scheduled["interest_paid"]


def test_vehicle_depreciation():
    assert vehicle_value(20000, date(2024, 1, 1), date(2026, 1, 1), 0.15) == round(20000 * 0.85 ** (731 / 365.25), 2)


def test_home_history_ends_at_todays_figures_and_marks_interpolated_values():
    home = {"purchase_price": 500000, "purchase_date": "2024-06-01", "down_payment": 100000, "value_history": [{"date": "2025-06-01", "value": 520000}],
            "estimates": [{"value": 510000, "as_of": "2026-12-01"}]}
    pts = home_history(home, 510000, MORTGAGE, date(2026, 12, 19))
    s = loan_status(MORTGAGE, date(2026, 12, 19))
    assert pts[0] == {"date": "2024-06-01", "value": 500000, "known": True, "equity_paid": 100000, "interest": 0}
    assert (pts[-1]["value"], pts[-1]["interest"]) == (510000, s["interest_paid"])
    assert abs(pts[-1]["equity_paid"] - 100000 - s["principal_paid"]) < 1
    assert {p["date"] for p in pts if p["known"]} == {"2024-06-01", "2025-06-01", "2026-12-01"}
    mid = next(p for p in pts if p["date"] == "2024-12-01")
    assert 500000 < mid["value"] < 520000 and not mid["known"]


def test_cd_accrues_until_maturity():
    cd = {"name": "CD", "amount": 10000, "rate_pct": 6.0, "term_months": 24, "open_date": "2025-01-31"}
    assert add_months(date(2025, 1, 31), 1) == date(2025, 2, 28)
    s = deposit_status(cd, date(2026, 1, 31))
    assert s["maturity_date"] == "2027-01-31" and abs(s["maturity_value"] - 10000 * 1.005**24) < 0.01
    assert abs(s["value"] - 10000 * 1.005**12) < 0.01 and s["apy_pct"] == 6.17
    late = deposit_status(cd, date(2028, 1, 1))
    assert late["matured"] and late["value"] == s["maturity_value"] and late["days_left"] == 0
    assert deposit_status(cd, date(2024, 1, 1))["value"] == 10000
