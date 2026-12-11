from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.core.clock import local_today
from expenses.core.periods import Period
from expenses.db.models import Transaction, TransactionType
from expenses.services.budgets import BudgetService
from expenses.services.categories import CategoryService
from expenses.services.common import get_current_user_id
from expenses.services.reimbursements import ReimbursementService
from expenses.services.transactions import TransactionFilters, TransactionService


class DigestService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def weekly_digest(self, *, week_of: Optional[date] = None) -> dict[str, object]:
        reference = week_of or local_today()
        week_start = reference - timedelta(days=reference.weekday())
        week_end = week_start + timedelta(days=6)
        previous_week_start = week_start - timedelta(days=7)
        previous_week_end = week_start - timedelta(days=1)
        trailing_start = week_start - timedelta(days=28)
        trailing_end = week_start - timedelta(days=1)

        txn_service = TransactionService(self.session, self.user_id)
        current_period = Period("week", week_start, week_end)
        previous_period = Period("prev_week", previous_week_start, previous_week_end)
        trailing_period = Period("trailing", trailing_start, trailing_end)
        expense_filter = TransactionFilters(type=TransactionType.expense)

        current_expenses = txn_service.list_for_period(
            current_period,
            expense_filter,
            limit=20_000,
        )
        previous_expenses = txn_service.list_for_period(
            previous_period,
            expense_filter,
            limit=20_000,
        )
        trailing_expenses = txn_service.list_for_period(
            trailing_period,
            expense_filter,
            limit=100_000,
        )

        current_amounts = [
            (txn.date, int(txn.net_amount_cents)) for txn in current_expenses
        ]
        current_total = sum(amount for _, amount in current_amounts)
        # A week in progress compares its days so far with the same weekdays of
        # earlier weeks, never with whole weeks.
        today = local_today()
        compared_days = (
            7 if today < week_start else min(7, (today - week_start).days + 1)
        )
        compared_total = sum(
            amount
            for day, amount in current_amounts
            if (day - week_start).days < compared_days
        )
        previous_total = sum(
            int(txn.net_amount_cents)
            for txn in previous_expenses
            if (txn.date - previous_week_start).days < compared_days
        )
        trailing_weekly_avg = int(
            round(
                sum(
                    int(txn.net_amount_cents)
                    for txn in trailing_expenses
                    if (txn.date - trailing_start).days % 7 < compared_days
                )
                / 4
            )
        )

        # Archived categories too: last week's spending can still sit in one.
        categories = CategoryService(self.session, self.user_id).list_all(
            include_archived=True
        )
        category_map = {category.id: category for category in categories}

        current_by_category: dict[int, int] = {}
        trailing_by_category: dict[int, int] = {}
        for txn in current_expenses:
            current_by_category[txn.category_id] = current_by_category.get(
                txn.category_id, 0
            ) + int(txn.net_amount_cents)
        for txn in trailing_expenses:
            trailing_by_category[txn.category_id] = trailing_by_category.get(
                txn.category_id, 0
            ) + int(txn.net_amount_cents)

        top_category_ids = sorted(
            current_by_category.keys(),
            key=lambda category_id: current_by_category[category_id],
            reverse=True,
        )[:5]
        top_categories = []
        top_amount = current_by_category[top_category_ids[0]] if top_category_ids else 0
        for category_id in top_category_ids:
            category = category_map[category_id]
            amount = int(current_by_category.get(category_id, 0))
            trailing_avg = int(round(trailing_by_category.get(category_id, 0) / 4))
            top_categories.append(
                {
                    "category_id": category_id,
                    "name": category.name,
                    "icon": category.icon,
                    "color": category.color,
                    "amount_cents": amount,
                    "bar_percent": (amount / top_amount * 100)
                    if top_amount > 0
                    else 0.0,
                    "trailing_weekly_avg_cents": trailing_avg,
                    "is_above_trailing_50": amount > int(round(trailing_avg * 1.5))
                    if trailing_avg > 0
                    else False,
                }
            )

        trailing_average_amount_by_category: dict[int, int] = {}
        trailing_count_by_category: dict[int, int] = {}
        for txn in trailing_expenses:
            trailing_average_amount_by_category[txn.category_id] = (
                trailing_average_amount_by_category.get(txn.category_id, 0)
                + int(txn.net_amount_cents)
            )
            trailing_count_by_category[txn.category_id] = (
                trailing_count_by_category.get(txn.category_id, 0) + 1
            )

        unusual_transactions = []
        for txn in sorted(current_expenses, key=lambda row: row.date, reverse=True):
            trailing_count = trailing_count_by_category.get(txn.category_id, 0)
            if trailing_count <= 0:
                continue
            trailing_average = int(
                round(
                    trailing_average_amount_by_category.get(txn.category_id, 0)
                    / trailing_count
                )
            )
            amount = int(txn.net_amount_cents)
            if amount <= trailing_average * 2:
                continue
            unusual_transactions.append(
                {
                    "id": txn.id,
                    "date": txn.date.isoformat(),
                    "title": txn.title or "",
                    "amount_cents": amount,
                    "trailing_avg_cents": trailing_average,
                    "category": {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None,
                }
            )

        recurring_txn_stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.origin_rule),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.origin_rule_id.is_not(None),
                Transaction.date.between(week_start, week_end),
            )
            .order_by(Transaction.date.desc(), Transaction.id.desc())
        )
        recurring_transactions = self.session.scalars(recurring_txn_stmt).all()
        reimbursed_map = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses(
            [
                txn.id
                for txn in recurring_transactions
                if txn.type == TransactionType.expense
            ]
        )
        recurring_postings = []
        for txn in recurring_transactions:
            amount = int(txn.amount_cents)
            if txn.type == TransactionType.expense:
                amount = max(0, amount - int(reimbursed_map.get(txn.id, 0)))
            recurring_postings.append(
                {
                    "transaction_id": txn.id,
                    "rule_id": txn.origin_rule_id,
                    "rule_name": (
                        txn.origin_rule.name
                        or CategoryService.display_name(txn.origin_rule.category.name)
                        if txn.origin_rule
                        else ""
                    ),
                    "date": txn.date.isoformat(),
                    "type": txn.type.value,
                    "amount_cents": amount,
                    "category": {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None,
                }
            )

        budget_month_date = week_end
        budget_service = BudgetService(self.session, self.user_id)
        budget_progress = budget_service.progress_for_month(
            budget_month_date.year,
            budget_month_date.month,
            as_of=week_end,
        )
        effective_budgets = budget_service.effective_budgets_for_month(
            budget_month_date.year,
            budget_month_date.month,
        )
        budget_pulse = []
        for budget in effective_budgets:
            progress = budget_progress.get(budget.scope_category_id)
            if progress is None:
                continue
            velocity_ratio = float(progress["velocity_ratio"])
            spent_cents = int(progress["spent_cents"])
            # A zero budget has no pace to compare against; any spend is over it.
            zero_budget_spent = budget.amount_cents == 0 and spent_cents > 0
            if velocity_ratio > 1.1 or zero_budget_spent:
                pace_state = "over"
            elif velocity_ratio < 0.9:
                pace_state = "under"
            else:
                pace_state = "on"
            budget_pulse.append(
                {
                    "scope_category_id": budget.scope_category_id,
                    "scope_label": budget.scope_label,
                    "amount_cents": budget.amount_cents,
                    "spent_cents": spent_cents,
                    "used_percent": (
                        # ast-grep-ignore: cents-true-division - a percentage
                        (spent_cents / budget.amount_cents) * 100
                        if budget.amount_cents > 0
                        else (100.0 if zero_budget_spent else 0.0)
                    ),
                    "days_left": int(progress["days_remaining"]),
                    "velocity_ratio": velocity_ratio,
                    "pace_state": pace_state,
                }
            )

        return {
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "headline": {
                "total_spent_cents": current_total,
                "vs_last_week_cents": compared_total - previous_total,
                "vs_four_week_avg_cents": compared_total - trailing_weekly_avg,
                "transaction_count": len(current_expenses),
                "comparison_period": {
                    "start": previous_week_start.isoformat(),
                    "end": (
                        previous_week_start + timedelta(days=compared_days - 1)
                    ).isoformat(),
                },
            },
            "top_categories": top_categories,
            "budget_pulse": budget_pulse,
            "unusual_transactions": unusual_transactions,
            "recurring_postings": recurring_postings,
        }
