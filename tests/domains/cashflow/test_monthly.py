from decimal import Decimal


def test_monthly_cashflow_uses_the_cashflow_scope(ledger):
    response = ledger.client.get("/api/v1/cashflow", params=ledger.period)

    assert response.status_code == 200
    body = response.json()
    # Ignored, deleted and last-year rows excluded, like the views.
    assert Decimal(body["total_expenses"]) == Decimal("4480.00")
    assert Decimal(body["total_income"]) == Decimal("20.00")
    assert set(body["monthly_data"][0]) == {"month", "income", "expenses", "savings"}


def test_account_cashflow_reports_card_spending_apart(ledger):
    params = {**ledger.period, "account_id": ledger.account["id"]}
    response = ledger.client.get("/api/v1/cashflow", params=params)

    assert response.status_code == 200
    body = response.json()
    # Account totals stay cash-only: the card purchase is not in them.
    assert Decimal(body["total_expenses"]) == Decimal("480.00")
    assert Decimal(body["net_cashflow"]) == Decimal("-460.00")
    assert Decimal(body["card_spending"]) == Decimal("4000.00")


def test_card_spending_is_only_reported_for_an_account(ledger):
    response = ledger.client.get("/api/v1/cashflow", params=ledger.period)

    assert response.status_code == 200
    assert response.json()["card_spending"] is None
