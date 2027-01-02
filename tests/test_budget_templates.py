from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from expenses.db.models import BudgetFrequency, TransactionType
from expenses.db.session import Base
from expenses.schemas.budgets import (
    BudgetOverrideIn,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
)
from expenses.schemas.categories import CategoryIn
from expenses.schemas.transactions import TransactionIn
from expenses.services.budgets import BudgetService
from expenses.services.categories import CategoryService
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionService


def test_effective_budget_prefers_override_over_template() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        categories = CategoryService(session)
        groceries = categories.create(
            CategoryIn(name="Groceries", type=TransactionType.expense, order=0)
        )

        budgets = BudgetService(session)
        budgets.upsert_template(
            BudgetTemplateIn(
                frequency=BudgetFrequency.monthly,
                category_id=groceries.id,
                amount_cents=10_000,
                starts_on=date(2025, 1, 1),
                ends_on=None,
            )
        )

        effective = budgets.effective_budgets_for_month(2025, 2)
        by_scope = {b.scope_category_id: b for b in effective}
        assert by_scope[groceries.id].amount_cents == 10_000
        assert by_scope[groceries.id].source == "template"

        budgets.upsert_override(
            BudgetOverrideIn(
                year=2025, month=2, category_id=groceries.id, amount_cents=15_000
            )
        )
        effective2 = budgets.effective_budgets_for_month(2025, 2)
        by_scope2 = {b.scope_category_id: b for b in effective2}
        assert by_scope2[groceries.id].amount_cents == 15_000
        assert by_scope2[groceries.id].source == "override"


def test_budgets_cannot_be_set_for_an_archived_category() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        categories = CategoryService(session)
        old = categories.create(
            CategoryIn(name="Old", type=TransactionType.expense, order=0)
        )
        categories.archive(old.id)
        budgets = BudgetService(session)
        writes = [
            lambda: budgets.upsert_override(
                BudgetOverrideIn(year=2025, month=2, category_id=old.id, amount_cents=1)
            ),
            lambda: budgets.upsert_template(
                BudgetTemplateIn(
                    frequency=BudgetFrequency.monthly,
                    category_id=old.id,
                    amount_cents=1,
                    starts_on=date(2025, 1, 1),
                    ends_on=None,
                )
            ),
            lambda: budgets.apply_template_from(
                BudgetTemplateApplyFromIn(
                    frequency=BudgetFrequency.monthly,
                    category_id=old.id,
                    amount_cents=1,
                    starts_on=date(2025, 1, 1),
                )
            ),
        ]
        for write in writes:
            with pytest.raises(ValueError, match="Old is archived"):
                write()
        assert budgets.effective_budgets_for_month(2025, 2) == []


def test_apply_template_from_preserves_history_and_clears_month_override() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        categories = CategoryService(session)
        groceries = categories.create(
            CategoryIn(name="Groceries", type=TransactionType.expense, order=0)
        )
        budgets = BudgetService(session)
        original = budgets.upsert_template(
            BudgetTemplateIn(
                frequency=BudgetFrequency.monthly,
                category_id=groceries.id,
                amount_cents=10_000,
                starts_on=date(2025, 1, 1),
                ends_on=None,
            )
        )
        budgets.upsert_override(
            BudgetOverrideIn(
                year=2025,
                month=7,
                category_id=groceries.id,
                amount_cents=15_000,
            )
        )

        changed = budgets.apply_template_from(
            BudgetTemplateApplyFromIn(
                frequency=BudgetFrequency.monthly,
                category_id=groceries.id,
                amount_cents=12_000,
                starts_on=date(2025, 7, 1),
            )
        )

        session.refresh(original)
        assert original.ends_on == date(2025, 6, 30)
        assert changed.starts_on == date(2025, 7, 1)
        assert changed.ends_on is None
        assert budgets.effective_budgets_for_month(2025, 6)[0].amount_cents == 10_000
        july = budgets.effective_budgets_for_month(2025, 7)[0]
        assert july.amount_cents == 12_000
        assert july.source == "template"


def test_apply_template_from_keeps_a_scheduled_future_budget() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        categories = CategoryService(session)
        travel = categories.create(
            CategoryIn(name="Travel", type=TransactionType.expense, order=0)
        )
        budgets = BudgetService(session)
        budgets.upsert_template(
            BudgetTemplateIn(
                frequency=BudgetFrequency.yearly,
                category_id=travel.id,
                amount_cents=100_000,
                starts_on=date(2025, 1, 1),
                ends_on=None,
            )
        )
        future = budgets.upsert_template(
            BudgetTemplateIn(
                frequency=BudgetFrequency.yearly,
                category_id=travel.id,
                amount_cents=300_000,
                starts_on=date(2027, 1, 1),
                ends_on=None,
            )
        )

        changed = budgets.apply_template_from(
            BudgetTemplateApplyFromIn(
                frequency=BudgetFrequency.yearly,
                category_id=travel.id,
                amount_cents=200_000,
                starts_on=date(2026, 1, 1),
            )
        )

        assert changed.ends_on == date(2026, 12, 31)
        assert budgets.yearly_budgets_for_year(2026)[0].amount_cents == 200_000
        assert budgets.yearly_budgets_for_year(2027)[0].source_id == future.id


@pytest.mark.parametrize("ends_on", [None, date(2025, 12, 31)])
def test_apply_template_from_keeps_a_budget_after_a_shorter_later_one(
    ends_on: date | None,
) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        budgets = BudgetService(session)
        for amount_cents, starts_on, until in (
            (10_000, date(2025, 1, 1), ends_on),
            (20_000, date(2025, 3, 1), date(2025, 5, 31)),
        ):
            budgets.upsert_template(
                BudgetTemplateIn(
                    frequency=BudgetFrequency.monthly,
                    amount_cents=amount_cents,
                    starts_on=starts_on,
                    ends_on=until,
                )
            )

        changed = budgets.apply_template_from(
            BudgetTemplateApplyFromIn(
                frequency=BudgetFrequency.monthly,
                amount_cents=15_000,
                starts_on=date(2025, 2, 1),
            )
        )

        assert changed.ends_on == ends_on
        assert [
            budget.amount_cents
            for month in range(1, 13)
            for budget in budgets.effective_budgets_for_month(2025, month)
        ] == [10_000, 15_000, *[20_000] * 3, *[15_000] * 7]


@pytest.mark.parametrize(
    ("frequency", "starts_on", "ends_on", "message"),
    [
        ("monthly", "2025-03-01", "2025-01-31", "The end must not be before the start"),
        ("monthly", "2025-03-15", None, "Monthly budgets must start on the first"),
        ("yearly", "2025-03-01", None, "Yearly budgets must start on January 1"),
    ],
)
def test_budget_periods_are_checked(
    api_client, csrf_headers, frequency, starts_on, ends_on, message
) -> None:
    response = api_client.post(
        "/api/budgets/templates",
        headers=csrf_headers,
        json={
            "frequency": frequency,
            "amount_cents": 10_000,
            "starts_on": starts_on,
            "ends_on": ends_on,
        },
    )

    assert response.status_code == 400
    assert message in response.text
    templates = api_client.get("/api/budgets?view=templates").json()["templates"]
    assert templates == []


def test_budget_progress_excludes_hidden_from_budget_tags() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        categories = CategoryService(session)
        groceries = categories.create(
            CategoryIn(name="Groceries", type=TransactionType.expense, order=0)
        )
        income = categories.create(
            CategoryIn(name="Salary", type=TransactionType.income, order=0)
        )

        TagService(session).create("Reimbursed", is_hidden_from_budget=True)

        budgets = BudgetService(session)
        budgets.upsert_override(
            BudgetOverrideIn(
                year=2025, month=1, category_id=groceries.id, amount_cents=10_000
            )
        )

        txns = TransactionService(session)
        txns.create(
            TransactionIn(
                date=date(2025, 1, 10),
                occurred_at=datetime(2025, 1, 10, 12, 0),
                type=TransactionType.expense,
                amount_cents=3_000,
                category_id=groceries.id,
                title="Groceries",
                tags=[],
            )
        )
        txns.create(
            TransactionIn(
                date=date(2025, 1, 11),
                occurred_at=datetime(2025, 1, 11, 12, 0),
                type=TransactionType.expense,
                amount_cents=4_000,
                category_id=groceries.id,
                title="Reimbursed groceries",
                tags=["Reimbursed"],
            )
        )
        txns.create(
            TransactionIn(
                date=date(2025, 1, 1),
                occurred_at=datetime(2025, 1, 1, 9, 0),
                type=TransactionType.income,
                amount_cents=100_000,
                category_id=income.id,
                title="Salary",
                tags=[],
            )
        )

        progress = budgets.progress_for_month(2025, 1)
        assert progress[groceries.id]["spent_cents"] == 3_000
        assert progress[groceries.id]["remaining_cents"] == 7_000
