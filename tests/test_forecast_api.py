from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import expenses.app as app_main
from expenses.api.common import get_db
from expenses.db.models import Transaction, TransactionType
from expenses.infra.fx_rates import FxQuote


def _add_months(base: date, months: int) -> date:
    month_index = (base.year * 12) + (base.month - 1) + months
    year = month_index // 12
    month = (month_index % 12) + 1
    return date(year, month, 1)


def _create_category(
    client: TestClient, headers: dict[str, str], name: str, txn_type: str
) -> int:
    response = client.post(
        "/api/categories",
        headers=headers,
        json={"name": name, "type": txn_type, "order": 0},
    )
    assert response.status_code == 200
    return int(response.json()["id"])


def _create_transaction(
    client: TestClient,
    headers: dict[str, str],
    *,
    txn_date: date,
    txn_type: str,
    amount_cents: int,
    category_id: int,
    title: str,
) -> int:
    occurred_at = datetime.combine(txn_date, datetime.min.time()).replace(hour=12)
    response = client.post(
        "/api/transactions",
        headers=headers,
        json={
            "date": txn_date.isoformat(),
            "occurred_at": occurred_at.isoformat(),
            "type": txn_type,
            "amount_cents": amount_cents,
            "category_id": category_id,
            "title": title,
            "tags": [],
        },
    )
    assert response.status_code == 200
    return int(response.json()["id"])


def _create_recurring_rule(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str,
    txn_type: str,
    category_id: int,
    amount_cents: int,
    next_occurrence: date,
    currency_code: str = "EUR",
    anchor_date: date | None = None,
    interval_unit: str = "month",
    end_date: date | None = None,
) -> int:
    response = client.post(
        "/api/recurring",
        headers=headers,
        json={
            "name": name,
            "type": txn_type,
            "currency_code": currency_code,
            "amount_cents": amount_cents,
            "category_id": category_id,
            "anchor_date": (anchor_date or next_occurrence).isoformat(),
            "interval_unit": interval_unit,
            "interval_count": 1,
            "next_occurrence": next_occurrence.isoformat(),
            "end_date": end_date.isoformat() if end_date else None,
            "auto_post": True,
            "skip_weekends": False,
            "month_day_policy": "snap_to_end",
        },
    )
    assert response.status_code == 200
    return int(response.json()["id"])


def test_forecast_modes_include_expected_series(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    today = date.today()
    next_month = _add_months(today.replace(day=1), 1)
    salary_id = _create_category(api_client, csrf_headers, "Salary", "income")
    rent_id = _create_category(api_client, csrf_headers, "Rent", "expense")
    groceries_id = _create_category(api_client, csrf_headers, "Groceries", "expense")

    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Salary",
        txn_type="income",
        category_id=salary_id,
        amount_cents=300_000,
        next_occurrence=next_month,
    )
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=rent_id,
        amount_cents=120_000,
        next_occurrence=next_month,
    )

    for offset in (1, 2, 3):
        month_start = _add_months(today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month_start.replace(day=7),
            txn_type="expense",
            amount_cents=30_000,
            category_id=groceries_id,
            title=f"Groceries {offset}",
        )

    recurring_response = api_client.get("/api/forecast?horizon=3&mode=recurring")
    assert recurring_response.status_code == 200
    recurring_payload = recurring_response.json()
    assert recurring_payload["horizon"] == 3
    assert recurring_payload["mode"] == "recurring"
    assert len(recurring_payload["months"]) == 3

    full_response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert full_response.status_code == 200
    full_payload = full_response.json()
    assert full_payload["mode"] == "full"
    assert len(full_payload["months"]) == 3

    recurring_first = recurring_payload["months"][0]
    full_first = full_payload["months"][0]
    assert recurring_first["projected_income_cents"] == 300_000
    assert recurring_first["projected_expenses_cents"] == 120_000
    assert (
        full_first["projected_expenses_cents"]
        > recurring_first["projected_expenses_cents"]
    )
    assert full_first["breakdown"]["variable_estimates"]
    assert isinstance(full_payload["summary"]["months_until_negative"], int | None)


def test_forecast_rejects_invalid_query_params(api_client: TestClient) -> None:
    response = api_client.get("/api/forecast?horizon=4")
    assert response.status_code == 400
    response = api_client.get("/api/forecast?mode=bad")
    assert response.status_code == 400


def test_forecast_usd_uses_resolved_quotes(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2025, 1, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    next_month = _add_months(fixed_today.replace(day=1), 1)
    rent_id = _create_category(api_client, csrf_headers, "USD Rent", "expense")
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="USD Rent",
        txn_type="expense",
        category_id=rent_id,
        amount_cents=15_000,
        next_occurrence=next_month,
        currency_code="USD",
    )

    def fake_resolve(
        self, on_dates, *, allow_stale_cache=False, allow_static_fallback=False
    ):
        return {
            on_date: FxQuote(
                provider="ecb",
                base="USD",
                quote="EUR",
                rate=Decimal("0.9"),
                rate_date=fixed_today,
                fetched_at=datetime(2025, 1, 15, tzinfo=timezone.utc),
                source="cache_exact",
            )
            for on_date in on_dates
        }

    monkeypatch.setattr(
        "expenses.infra.fx_rates.FxRateService.resolve_usd_to_eur_quotes",
        fake_resolve,
    )

    response = api_client.get("/api/forecast?horizon=3&mode=recurring")
    assert response.status_code == 200
    payload = response.json()
    first_month = payload["months"][0]
    assert first_month["projected_expenses_cents"] == 13_500
    assert first_month["breakdown"]["recurring_rules"]
    assert first_month["breakdown"]["recurring_rules"][0]["amount_cents"] == 13_500


def test_forecast_scenario_applies_modifications(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    today = date.today()
    next_month = _add_months(today.replace(day=1), 1)
    month_after_next = _add_months(today.replace(day=1), 2)

    salary_id = _create_category(api_client, csrf_headers, "Salary", "income")
    rent_id = _create_category(api_client, csrf_headers, "Rent", "expense")
    groceries_id = _create_category(api_client, csrf_headers, "Groceries", "expense")

    salary_rule_id = _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Salary",
        txn_type="income",
        category_id=salary_id,
        amount_cents=250_000,
        next_occurrence=next_month,
    )
    rent_rule_id = _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=rent_id,
        amount_cents=110_000,
        next_occurrence=next_month,
    )

    for offset in range(1, 10):
        month_start = _add_months(today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month_start.replace(day=6),
            txn_type="expense",
            amount_cents=20_000,
            category_id=groceries_id,
            title=f"Groceries {offset}",
        )

    payload = {
        "horizon": 6,
        "modifications": [
            {"type": "remove_rule", "rule_id": rent_rule_id},
            {
                "type": "modify_rule",
                "rule_id": salary_rule_id,
                "new_amount_cents": 300_000,
                "effective_month": next_month.isoformat()[:7],
            },
            {
                "type": "one_time",
                "name": "Vacation",
                "tx_type": "expense",
                "amount_cents": 80_000,
                "month": month_after_next.isoformat()[:7],
            },
            {
                "type": "adjust_category",
                "category_id": groceries_id,
                "new_monthly_cents": 5_000,
            },
            {
                "type": "add_rule",
                "name": "Side gig",
                "tx_type": "income",
                "amount_cents": 30_000,
                "interval": "monthly",
            },
        ],
    }
    response = api_client.post(
        "/api/forecast/scenario?mode=full",
        headers=csrf_headers,
        json=payload,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["horizon"] == 6
    assert data["mode"] == "full"
    assert len(data["baseline"]["months"]) == 6
    assert len(data["months"]) == 6
    assert len(data["impact"]["monthly_delta"]) == 6
    assert len(data["impact"]["by_modification"]) == 5
    assert all("monthly_delta" in row for row in data["impact"]["by_modification"])
    assert data["impact"]["final_delta_cents"] > 0
    for baseline_month, scenario_month, delta in zip(
        data["baseline"]["months"],
        data["months"],
        data["impact"]["monthly_delta"],
        strict=True,
    ):
        assert (
            scenario_month["end_balance_p10_cents"]
            - baseline_month["end_balance_p10_cents"]
            == delta["delta_end_balance_cents"]
        )
        assert (
            scenario_month["end_balance_p90_cents"]
            - baseline_month["end_balance_p90_cents"]
            == delta["delta_end_balance_cents"]
        )


def test_forecast_scenario_is_stateless_and_validates_inputs(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    today = date.today()
    next_month = _add_months(today.replace(day=1), 1)
    expense_id = _create_category(api_client, csrf_headers, "Rent", "expense")
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=expense_id,
        amount_cents=100_000,
        next_occurrence=next_month,
    )

    rules_before = api_client.get("/api/recurring").json()["rules"]
    txns_before = api_client.get("/api/transactions?period=all").json()["items"]

    response = api_client.post(
        "/api/forecast/scenario?mode=full",
        headers=csrf_headers,
        json={
            "horizon": 3,
            "modifications": [
                {"type": "remove_rule", "rule_id": 999_999},
            ],
        },
    )
    assert response.status_code == 400

    response = api_client.post(
        "/api/forecast/scenario?mode=full",
        headers=csrf_headers,
        json={"horizon": 3, "modifications": []},
    )
    assert response.status_code == 200

    rules_after = api_client.get("/api/recurring").json()["rules"]
    txns_after = api_client.get("/api/transactions?period=all").json()["items"]
    assert len(rules_before) == len(rules_after)
    assert len(txns_before) == len(txns_after)


def test_forecast_includes_remaining_current_month_recurring_cash_flow(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    salary_id = _create_category(api_client, csrf_headers, "Salary", "income")
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Salary",
        txn_type="income",
        category_id=salary_id,
        amount_cents=100_000,
        next_occurrence=date(2026, 7, 25),
    )

    response = api_client.get("/api/forecast?horizon=3&mode=recurring")
    assert response.status_code == 200
    payload = response.json()
    assert payload["current_month_net_cents"] == 100_000
    assert payload["months"][0]["projected_income_cents"] == 100_000
    assert payload["months"][0]["end_balance_cents"] == 200_000


def test_forecast_reports_intra_month_negative_balance_before_payday(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 1, 31)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    salary_id = _create_category(api_client, csrf_headers, "Salary", "income")
    rent_id = _create_category(api_client, csrf_headers, "Rent", "expense")
    _create_transaction(
        api_client,
        csrf_headers,
        txn_date=fixed_today,
        txn_type="income",
        amount_cents=50_000,
        category_id=salary_id,
        title="Opening balance",
    )
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=rent_id,
        amount_cents=100_000,
        next_occurrence=date(2026, 2, 1),
    )
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Salary",
        txn_type="income",
        category_id=salary_id,
        amount_cents=200_000,
        next_occurrence=date(2026, 2, 25),
    )

    response = api_client.get("/api/forecast?horizon=3&mode=recurring")
    assert response.status_code == 200
    payload = response.json()
    first_month = payload["months"][0]
    assert first_month["end_balance_cents"] == 150_000
    assert first_month["minimum_balance_cents"] == -50_000
    assert first_month["crosses_negative"] is True
    assert payload["summary"]["months_until_negative"] == 1


def test_forecast_keeps_non_recurring_remainder_in_recurring_category(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    housing_id = _create_category(api_client, csrf_headers, "Housing", "expense")
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=housing_id,
        amount_cents=100_000,
        next_occurrence=date(2026, 8, 1),
        anchor_date=date(2026, 1, 1),
    )
    for offset in range(1, 7):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=5),
            txn_type="expense",
            amount_cents=120_000,
            category_id=housing_id,
            title=f"Housing {offset}",
        )

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    first_month = response.json()["months"][0]
    assert first_month["projected_expenses_cents"] == 120_000
    assert first_month["breakdown"]["variable_estimates"] == [
        {
            "category_id": housing_id,
            "name": "Housing",
            "icon": None,
            "amount_cents": 20_000,
        }
    ]


def test_forecast_keeps_manual_spend_alongside_auto_posted_rule(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    housing_id = _create_category(api_client, csrf_headers, "Housing", "expense")
    rule_id = _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Rent",
        txn_type="expense",
        category_id=housing_id,
        amount_cents=100_000,
        next_occurrence=date(2026, 8, 1),
        anchor_date=date(2026, 1, 1),
    )
    for offset in range(1, 7):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=12),
            txn_type="expense",
            amount_cents=20_000,
            category_id=housing_id,
            title=f"Repairs {offset}",
        )

    override = app_main.app.dependency_overrides[get_db]
    db_gen = override()
    db = next(db_gen)
    try:
        for offset in range(1, 7):
            month = _add_months(fixed_today.replace(day=1), -offset)
            db.add(
                Transaction(
                    user_id=1,
                    date=month,
                    occurred_at=datetime.combine(month, datetime.min.time()),
                    type=TransactionType.expense,
                    is_reimbursement=False,
                    amount_cents=100_000,
                    category_id=housing_id,
                    title="Rent",
                    origin_rule_id=rule_id,
                    occurrence_date=month,
                )
            )
        db.commit()
    finally:
        db_gen.close()

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    first_month = response.json()["months"][0]
    assert first_month["projected_expenses_cents"] == 120_000
    assert first_month["breakdown"]["variable_estimates"] == [
        {
            "category_id": housing_id,
            "name": "Housing",
            "icon": None,
            "amount_cents": 20_000,
        }
    ]


def test_forecast_removes_usd_recurring_payments_from_variable_history(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    rent_id = _create_category(api_client, csrf_headers, "USD Rent History", "expense")
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="USD Rent",
        txn_type="expense",
        category_id=rent_id,
        amount_cents=10_000,
        next_occurrence=date(2026, 8, 1),
        currency_code="USD",
        anchor_date=date(2026, 1, 1),
    )
    for offset in range(1, 7):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month,
            txn_type="expense",
            amount_cents=9_000,
            category_id=rent_id,
            title=f"USD Rent {offset}",
        )

    def fake_resolve(
        self, on_dates, *, allow_stale_cache=False, allow_static_fallback=False
    ):
        return {
            on_date: FxQuote(
                provider="ecb",
                base="USD",
                quote="EUR",
                rate=Decimal("0.9"),
                rate_date=fixed_today,
                fetched_at=datetime(2026, 7, 15, tzinfo=timezone.utc),
                source="cache_exact",
            )
            for on_date in on_dates
        }

    monkeypatch.setattr(
        "expenses.infra.fx_rates.FxRateService.resolve_usd_to_eur_quotes",
        fake_resolve,
    )

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    first_month = response.json()["months"][0]
    assert first_month["projected_expenses_cents"] == 9_000
    assert first_month["breakdown"]["variable_estimates"] == []


def test_forecast_removes_yearly_recurring_payments_from_variable_history(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2027, 1, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    groceries_id = _create_category(
        api_client, csrf_headers, "Annual History Groceries", "expense"
    )
    insurance_id = _create_category(
        api_client, csrf_headers, "Annual History Insurance", "expense"
    )
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Annual insurance",
        txn_type="expense",
        category_id=insurance_id,
        amount_cents=120_000,
        next_occurrence=date(2027, 12, 1),
        anchor_date=date(2025, 12, 1),
        interval_unit="year",
    )
    for offset in range(24, 0, -1):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=10_000,
            category_id=groceries_id,
            title=f"Groceries {month.isoformat()}",
        )
        if month.month == 12:
            _create_transaction(
                api_client,
                csrf_headers,
                txn_date=month.replace(day=1),
                txn_type="expense",
                amount_cents=120_000,
                category_id=insurance_id,
                title=f"Insurance {month.year}",
            )

    response = api_client.get("/api/forecast?horizon=12&mode=full")
    assert response.status_code == 200
    december = next(
        month for month in response.json()["months"] if month["month"] == "2027-12"
    )
    assert december["projected_expenses_cents"] == 130_000
    assert december["breakdown"]["variable_estimates"] == [
        {
            "category_id": groceries_id,
            "name": "Annual History Groceries",
            "icon": None,
            "amount_cents": 10_000,
        }
    ]


def test_forecast_removes_ended_recurring_payments_from_variable_history(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2027, 1, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    groceries_id = _create_category(
        api_client, csrf_headers, "Ended History Groceries", "expense"
    )
    insurance_id = _create_category(
        api_client, csrf_headers, "Ended History Insurance", "expense"
    )
    _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Ended insurance",
        txn_type="expense",
        category_id=insurance_id,
        amount_cents=120_000,
        next_occurrence=date(2026, 12, 1),
        anchor_date=date(2025, 12, 1),
        interval_unit="year",
        end_date=date(2025, 12, 31),
    )
    for offset in range(24, 0, -1):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=10_000,
            category_id=groceries_id,
            title=f"Groceries {month.isoformat()}",
        )
        if month == date(2025, 12, 1):
            _create_transaction(
                api_client,
                csrf_headers,
                txn_date=month,
                txn_type="expense",
                amount_cents=120_000,
                category_id=insurance_id,
                title="Ended insurance 2025",
            )

    response = api_client.get("/api/forecast?horizon=12&mode=full")
    assert response.status_code == 200
    december = next(
        month for month in response.json()["months"] if month["month"] == "2027-12"
    )
    assert december["projected_expenses_cents"] == 10_000
    assert december["breakdown"]["variable_estimates"] == [
        {
            "category_id": groceries_id,
            "name": "Ended History Groceries",
            "icon": None,
            "amount_cents": 10_000,
        }
    ]


def test_forecast_applies_seasonality_variable_income_and_stable_prediction_band(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2027, 1, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    shopping_id = _create_category(api_client, csrf_headers, "Shopping", "expense")
    bonus_id = _create_category(api_client, csrf_headers, "Side income", "income")
    for offset in range(24, 0, -1):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=30_000 if month.month == 12 else 10_000,
            category_id=shopping_id,
            title=f"Shopping {month.isoformat()}",
        )
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=20),
            txn_type="income",
            amount_cents=5_000,
            category_id=bonus_id,
            title=f"Side income {month.isoformat()}",
        )

    first = api_client.get("/api/forecast?horizon=12&mode=full")
    second = api_client.get("/api/forecast?horizon=12&mode=full")
    assert first.status_code == 200
    assert first.json() == second.json()
    payload = first.json()
    assert payload["model"] == {
        "method": "seasonal_average",
        "history_months": 24,
        "seasonality_applied": True,
        "prediction_interval_available": True,
    }
    november = next(month for month in payload["months"] if month["month"] == "2027-11")
    december = next(month for month in payload["months"] if month["month"] == "2027-12")
    assert december["projected_expenses_cents"] > november["projected_expenses_cents"]
    assert november["projected_income_cents"] == 5_000
    assert november["breakdown"]["variable_income_estimates"]
    for month in payload["months"]:
        assert month["end_balance_p10_cents"] <= month["end_balance_cents"]
        assert month["end_balance_cents"] <= month["end_balance_p90_cents"]


@pytest.mark.parametrize(
    ("amounts", "expected_cents"),
    [
        # A single large month counts as the next largest, so it does not repeat.
        ([10_000, 10_000, 10_000, 10_000, 10_000, 100_000], 10_000),
        # Large months that come back raise the estimate above a typical month.
        ([10_000, 10_000, 30_000, 10_000, 10_000, 30_000], 17_450),
    ],
)
def test_forecast_estimates_variable_spending_from_capped_recent_average(
    monkeypatch,
    api_client: TestClient,
    csrf_headers: dict[str, str],
    amounts: list[int],
    expected_cents: int,
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    shopping_id = _create_category(api_client, csrf_headers, "Shopping", "expense")
    for offset, amount in zip(range(6, 0, -1), amounts, strict=True):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=amount,
            category_id=shopping_id,
            title=f"Shopping {month.isoformat()}",
        )

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    payload = response.json()
    assert payload["model"]["method"] == "recent_average"
    assert payload["months"][0]["projected_expenses_cents"] == expected_cents


def test_forecast_leaves_durable_purchases_out_of_variable_spending(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    shopping_id = _create_category(api_client, csrf_headers, "Shopping", "expense")
    for offset in range(6, 0, -1):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=10_000,
            category_id=shopping_id,
            title=f"Shopping {month.isoformat()}",
        )
        if offset in (4, 1):
            durable_id = _create_transaction(
                api_client,
                csrf_headers,
                txn_date=month.replace(day=20),
                txn_type="expense",
                amount_cents=20_000,
                category_id=shopping_id,
                title=f"Laptop {month.isoformat()}",
            )
            response = api_client.post(
                f"/api/transactions/{durable_id}/durable",
                headers=csrf_headers,
                json={"expected_lifespan_days": 1095},
            )
            assert response.status_code == 200

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    # Counted as spending, the two laptops would raise the estimate to 17,450.
    assert response.json()["months"][0]["projected_expenses_cents"] == 10_000


@pytest.mark.parametrize(("history_months", "available"), [(8, False), (9, True)])
def test_forecast_range_needs_six_out_of_sample_months(
    monkeypatch,
    api_client: TestClient,
    csrf_headers: dict[str, str],
    history_months: int,
    available: bool,
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    shopping_id = _create_category(api_client, csrf_headers, "Shopping", "expense")
    for offset in range(history_months, 0, -1):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=10),
            txn_type="expense",
            amount_cents=10_000 + 2_000 * (offset % 3),
            category_id=shopping_id,
            title=f"Shopping {month.isoformat()}",
        )

    response = api_client.get("/api/forecast?horizon=6&mode=full")
    assert response.status_code == 200
    payload = response.json()
    assert payload["model"]["prediction_interval_available"] is available
    final = payload["months"][-1]
    if available:
        assert final["end_balance_p10_cents"] < final["end_balance_cents"]
        assert final["end_balance_cents"] < final["end_balance_p90_cents"]
    else:
        assert final["end_balance_p10_cents"] is None
        assert final["end_balance_p90_cents"] is None


def test_forecast_keeps_manual_spend_in_months_a_quarterly_rule_skips(
    monkeypatch, api_client: TestClient, csrf_headers: dict[str, str], db_session
) -> None:
    fixed_today = date(2026, 7, 15)
    monkeypatch.setattr("expenses.services.forecast.local_today", lambda: fixed_today)
    insurance_id = _create_category(api_client, csrf_headers, "Insurance", "expense")
    response = api_client.post(
        "/api/recurring",
        headers=csrf_headers,
        json={
            "name": "Quarterly insurance",
            "type": "expense",
            "amount_cents": 30_000,
            "category_id": insurance_id,
            "anchor_date": "2026-01-01",
            "interval_unit": "month",
            "interval_count": 3,
            "next_occurrence": "2026-10-01",
            "auto_post": True,
        },
    )
    assert response.status_code == 200
    rule_id = int(response.json()["id"])
    for offset in range(1, 7):
        month = _add_months(fixed_today.replace(day=1), -offset)
        _create_transaction(
            api_client,
            csrf_headers,
            txn_date=month.replace(day=12),
            txn_type="expense",
            amount_cents=10_000,
            category_id=insurance_id,
            title=f"Top-up {offset}",
        )
    for posted in (date(2026, 1, 1), date(2026, 4, 1), date(2026, 7, 1)):
        db_session.add(
            Transaction(
                user_id=1,
                date=posted,
                occurred_at=datetime.combine(posted, datetime.min.time()),
                type=TransactionType.expense,
                amount_cents=30_000,
                category_id=insurance_id,
                title="Quarterly insurance",
                origin_rule_id=rule_id,
                occurrence_date=posted,
            )
        )
    db_session.commit()

    response = api_client.get("/api/forecast?horizon=3&mode=full")
    assert response.status_code == 200
    assert response.json()["months"][0]["breakdown"]["variable_estimates"] == [
        {
            "category_id": insurance_id,
            "name": "Insurance",
            "icon": None,
            "amount_cents": 10_000,
        }
    ]


def test_forecast_scenario_applies_each_change_to_a_rule_from_its_month(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    today = date.today()
    next_month = _add_months(today.replace(day=1), 1)
    later = _add_months(today.replace(day=1), 3)
    bills_id = _create_category(api_client, csrf_headers, "Bills", "expense")
    rule_id = _create_recurring_rule(
        api_client,
        csrf_headers,
        name="Bill",
        txn_type="expense",
        category_id=bills_id,
        amount_cents=10_000,
        next_occurrence=next_month,
    )
    changes = [
        {
            "type": "modify_rule",
            "rule_id": rule_id,
            "new_amount_cents": 12_000,
            "effective_month": next_month.isoformat()[:7],
        },
        {
            "type": "modify_rule",
            "rule_id": rule_id,
            "new_amount_cents": 15_000,
            "effective_month": later.isoformat()[:7],
        },
    ]
    for ordered in (changes, changes[::-1]):
        response = api_client.post(
            "/api/forecast/scenario?mode=recurring",
            headers=csrf_headers,
            json={"horizon": 6, "modifications": ordered},
        )
        assert response.status_code == 200
        amounts = [
            month["breakdown"]["recurring_rules"][0]["amount_cents"]
            for month in response.json()["months"]
        ]
        assert amounts == [12_000, 12_000, 15_000, 15_000, 15_000, 15_000]


def test_forecast_scenario_limits_the_number_of_changes(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    one_time = {
        "type": "one_time",
        "name": "Trip",
        "tx_type": "expense",
        "amount_cents": 100,
        "month": "2030-01",
    }
    response = api_client.post(
        "/api/forecast/scenario?mode=recurring",
        headers=csrf_headers,
        json={"horizon": 3, "modifications": [one_time] * 51},
    )
    assert response.status_code == 422
    response = api_client.post(
        "/api/forecast/scenario?mode=recurring",
        headers=csrf_headers,
        json={"horizon": 3, "modifications": [one_time] * 50},
    )
    assert response.status_code == 200


def test_forecast_survives_stored_rule_with_huge_interval(
    api_client: TestClient, csrf_headers: dict[str, str], db_session
) -> None:
    from expenses.db.models import (
        CurrencyCode,
        IntervalUnit,
        MonthDayPolicy,
        RecurringRule,
    )

    today = date.today()
    category_id = _create_category(api_client, csrf_headers, "Subs", "expense")
    for unit, count in (
        (IntervalUnit.month, 120000),
        (IntervalUnit.year, 10000),
        (IntervalUnit.day, 5000000),
    ):
        db_session.add(
            RecurringRule(
                user_id=1,
                name=f"Huge {unit.value}",
                type=TransactionType.expense,
                currency_code=CurrencyCode.eur,
                amount_cents=1000,
                category_id=category_id,
                anchor_date=_add_months(today.replace(day=1), -2),
                interval_unit=unit,
                interval_count=count,
                next_occurrence=_add_months(today.replace(day=1), 1),
                auto_post=True,
                skip_weekends=False,
                month_day_policy=MonthDayPolicy.snap_to_end,
            )
        )
    db_session.commit()
    _create_transaction(
        api_client,
        csrf_headers,
        txn_date=_add_months(today.replace(day=1), -1),
        txn_type="expense",
        amount_cents=500,
        category_id=category_id,
        title="Manual",
    )

    response = api_client.get("/api/forecast?horizon=12&mode=full")
    assert response.status_code == 200
    first = response.json()["months"][0]["breakdown"]["recurring_rules"]
    assert len(first) == 3
    assert api_client.get("/api/recurring").status_code == 200
    response = api_client.post(
        "/api/forecast/scenario?mode=full",
        headers=csrf_headers,
        json={
            "horizon": 6,
            "modifications": [
                {
                    "type": "add_rule",
                    "name": "Gym",
                    "tx_type": "expense",
                    "amount_cents": 100,
                    "interval": "monthly",
                }
            ],
        },
    )
    assert response.status_code == 200
