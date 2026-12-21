from datetime import date

from pipeline.networth import loan_status, payments_made, vehicle_value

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
