from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import case, func, select, tuple_
from sqlalchemy.orm import Session, aliased

from expenses.core.periods import Period, add_months, month_end, month_start
from expenses.db.models import (
    Category,
    MonthlyRollup,
    ReimbursementAllocation,
    Transaction,
    TransactionType,
)
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.common import _apply_transaction_tag_scope, get_current_user_id


class MetricsService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self._category_breakdown_cache: dict[str, list[dict[str, object]]] = {}

    def _invalidate_period_cache(self, period: Period) -> None:
        period_base = f"{period.start.isoformat()}_{period.end.isoformat()}"

        for type_suffix in ["expense", "income"]:
            period_key = f"{period_base}_{type_suffix}"
            if period_key in self._category_breakdown_cache:
                del self._category_breakdown_cache[period_key]

        old_key = period_base
        if old_key in self._category_breakdown_cache:
            del self._category_breakdown_cache[old_key]

    def kpis(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> dict[str, int]:
        def kpis_from_transactions(start: date, end: date) -> tuple[int, int]:
            income_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Transaction.type == TransactionType.income)
                                & (Transaction.is_reimbursement.is_(False)),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            expense_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("expenses")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            income_stmt = _apply_transaction_tag_scope(
                income_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            expense_stmt = _apply_transaction_tag_scope(
                expense_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            income = int(self.session.execute(income_stmt).scalar_one() or 0)
            expense_gross = int(self.session.execute(expense_stmt).scalar_one() or 0)

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursed_stmt = (
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    ExpenseTxn,
                    ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
                )
                .join(
                    ReimbursementTxn,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == ReimbursementTxn.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ExpenseTxn.user_id == self.user_id,
                    ReimbursementTxn.user_id == self.user_id,
                    ExpenseTxn.deleted_at.is_(None),
                    ExpenseTxn.type == TransactionType.expense,
                    ExpenseTxn.date.between(start, end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
            )
            reimbursed_stmt = _apply_transaction_tag_scope(
                reimbursed_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            reimbursed = int(self.session.execute(reimbursed_stmt).scalar_one() or 0)

            expenses = max(0, expense_gross - reimbursed)
            return income, expenses

        # Balance calculation currently ignores tags because it's account-level.
        # Ideally, we should support calculating balance for a tag (income - expense),
        # but BalanceAnchor is global.
        # For now, if tag_ids are present, "balance" in KPI means "net flow for this tag".

        balance_at_end = 0
        if not tag_ids:
            balance_at_end = BalanceAnchorService(
                self.session, self.user_id
            ).balance_as_of(datetime.combine(period.end, time.max))

        # If filtering by tags, we cannot use MonthlyRollup as it doesn't have tag info.
        if tag_ids or excluded_tag_ids:
            income, expenses = kpis_from_transactions(period.start, period.end)
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end if not tag_ids else (income - expenses),
            }

        is_single_full_month = (
            period.start == month_start(period.start.year, period.start.month)
            and period.end == month_end(period.start.year, period.start.month)
            and period.start.year == period.end.year
            and period.start.month == period.end.month
        )
        if is_single_full_month:
            rollup = self.session.scalar(
                select(MonthlyRollup).where(
                    MonthlyRollup.user_id == self.user_id,
                    MonthlyRollup.year == period.start.year,
                    MonthlyRollup.month == period.start.month,
                )
            )
            income = rollup.income_cents if rollup else 0
            expenses = rollup.expense_cents if rollup else 0
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end,
            }

        if (
            period.start.year == period.end.year
            and period.start.month == period.end.month
        ):
            income, expenses = kpis_from_transactions(period.start, period.end)
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end,
            }

        start_month_end = month_end(period.start.year, period.start.month)
        end_month_start = month_start(period.end.year, period.end.month)

        start_income, start_expenses = kpis_from_transactions(
            period.start, start_month_end
        )
        end_income, end_expenses = kpis_from_transactions(end_month_start, period.end)

        full_months_start = add_months(
            month_start(period.start.year, period.start.month), 1
        )
        full_months_end = add_months(month_start(period.end.year, period.end.month), -1)
        full_income = 0
        full_expenses = 0
        if full_months_start <= full_months_end:
            start_key = full_months_start.year * 12 + (full_months_start.month - 1)
            end_key = full_months_end.year * 12 + (full_months_end.month - 1)
            stmt = select(
                func.coalesce(func.sum(MonthlyRollup.income_cents), 0).label("income"),
                func.coalesce(func.sum(MonthlyRollup.expense_cents), 0).label(
                    "expenses"
                ),
            ).where(
                MonthlyRollup.user_id == self.user_id,
                (MonthlyRollup.year * 12 + (MonthlyRollup.month - 1)).between(
                    start_key, end_key
                ),
            )
            row = self.session.execute(stmt).one()
            full_income = int(row.income)
            full_expenses = int(row.expenses)

        income = start_income + full_income + end_income
        expenses = start_expenses + full_expenses + end_expenses
        return {
            "income": income,
            "expenses": expenses,
            "balance": balance_at_end,
        }

    def kpi_sparklines(
        self,
        period: Period,
        *,
        max_points: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        include_balance: bool = True,
    ) -> dict[str, str]:
        def income_expense_between(start: date, end: date) -> tuple[int, int]:
            income_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Transaction.type == TransactionType.income)
                                & (Transaction.is_reimbursement.is_(False)),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            expense_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("expenses")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            income_stmt = _apply_transaction_tag_scope(
                income_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            expense_stmt = _apply_transaction_tag_scope(
                expense_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            income = int(self.session.execute(income_stmt).scalar_one() or 0)
            expense_gross = int(self.session.execute(expense_stmt).scalar_one() or 0)

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursed_stmt = (
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    ExpenseTxn,
                    ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
                )
                .join(
                    ReimbursementTxn,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == ReimbursementTxn.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ExpenseTxn.user_id == self.user_id,
                    ReimbursementTxn.user_id == self.user_id,
                    ExpenseTxn.deleted_at.is_(None),
                    ExpenseTxn.type == TransactionType.expense,
                    ExpenseTxn.date.between(start, end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
            )
            reimbursed_stmt = _apply_transaction_tag_scope(
                reimbursed_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            reimbursed = int(self.session.execute(reimbursed_stmt).scalar_one() or 0)

            expenses = max(0, expense_gross - reimbursed)
            return income, expenses

        def build_points(values: list[int]) -> str:
            if not values:
                return ""
            if len(values) == 1:
                values = [values[0], values[0]]
            min_v = min(values)
            max_v = max(values)
            pad_top = 2.0
            pad_bottom = 2.0
            height = 30.0
            width = 100.0
            usable_h = height - pad_top - pad_bottom
            step = width / (len(values) - 1)
            points: list[str] = []
            for idx, v in enumerate(values):
                x = idx * step
                if max_v == min_v:
                    y = height / 2
                else:
                    t = (v - min_v) / (max_v - min_v)
                    y = pad_top + (1 - t) * usable_h
                points.append(f"{x:.2f},{y:.2f}")
            return " ".join(points)

        start_month = month_start(period.start.year, period.start.month)
        end_month = month_start(period.end.year, period.end.month)
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        if len(months) > max_points:
            months = months[-max_points:]

        filtered_monthly_totals: dict[tuple[int, int], tuple[int, int]] = {}
        if months and (tag_ids or excluded_tag_ids):
            grouped_stmt = (
                select(
                    func.strftime("%Y", Transaction.date).label("year"),
                    func.strftime("%m", Transaction.date).label("month"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    (Transaction.type == TransactionType.income)
                                    & (Transaction.is_reimbursement.is_(False)),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("income"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    Transaction.type == TransactionType.expense,
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("expenses"),
                )
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.date.between(max(period.start, months[0]), period.end),
                )
                .group_by("year", "month")
            )
            grouped_stmt = _apply_transaction_tag_scope(
                grouped_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            for row in self.session.execute(grouped_stmt):
                filtered_monthly_totals[(int(row.year), int(row.month))] = (
                    int(row.income or 0),
                    int(row.expenses or 0),
                )

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursement_stmt = (
                select(
                    func.strftime("%Y", ExpenseTxn.date).label("year"),
                    func.strftime("%m", ExpenseTxn.date).label("month"),
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("reimbursed"),
                )
                .join(
                    ExpenseTxn,
                    ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
                )
                .join(
                    ReimbursementTxn,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == ReimbursementTxn.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ExpenseTxn.user_id == self.user_id,
                    ReimbursementTxn.user_id == self.user_id,
                    ExpenseTxn.deleted_at.is_(None),
                    ExpenseTxn.type == TransactionType.expense,
                    ExpenseTxn.date.between(max(period.start, months[0]), period.end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
                .group_by("year", "month")
            )
            reimbursement_stmt = _apply_transaction_tag_scope(
                reimbursement_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            for row in self.session.execute(reimbursement_stmt):
                key = (int(row.year), int(row.month))
                income, gross_expenses = filtered_monthly_totals.get(key, (0, 0))
                filtered_monthly_totals[key] = (
                    income,
                    max(0, gross_expenses - int(row.reimbursed or 0)),
                )

        rollup_map = {}
        if not tag_ids and not excluded_tag_ids:
            keys = [(m.year, m.month) for m in months]
            rollups = self.session.scalars(
                select(MonthlyRollup).where(
                    MonthlyRollup.user_id == self.user_id,
                    tuple_(MonthlyRollup.year, MonthlyRollup.month).in_(keys),
                )
            ).all()
            rollup_map = {(r.year, r.month): r for r in rollups}

        income_series: list[int] = []
        expense_series: list[int] = []
        balance_series: list[int] = []
        actual_balances: list[int] = []
        if include_balance and not tag_ids:
            actual_balances = BalanceAnchorService(
                self.session, self.user_id
            ).balances_as_of(
                [
                    datetime.combine(
                        min(month_end(month.year, month.month), period.end), time.max
                    )
                    for month in months
                ]
            )

        current_balance_offset = 0
        if tag_ids:
            # For tags, balance is cumulative net flow
            current_balance_offset = 0

        for index, month in enumerate(months):
            bucket_start = month
            bucket_end = month_end(month.year, month.month)
            bucket_start = max(bucket_start, period.start)
            bucket_end = min(bucket_end, period.end)

            full_month = bucket_start == month and bucket_end == month_end(
                month.year, month.month
            )

            income = 0
            expenses = 0

            if tag_ids or excluded_tag_ids:
                income, expenses = filtered_monthly_totals.get(
                    (month.year, month.month), (0, 0)
                )
            elif full_month:
                rollup = rollup_map.get((month.year, month.month))
                if rollup:
                    income = rollup.income_cents
                    expenses = rollup.expense_cents
                else:
                    income, expenses = income_expense_between(bucket_start, bucket_end)
            else:
                income, expenses = income_expense_between(bucket_start, bucket_end)

            income_series.append(income)
            expense_series.append(expenses)

            if not include_balance:
                continue
            if tag_ids:
                current_balance_offset += income - expenses
                balance_series.append(current_balance_offset)
            else:
                balance_series.append(actual_balances[index])

        return {
            "income": build_points(income_series),
            "expenses": build_points(expense_series),
            "balance": build_points(balance_series),
        }

    def category_breakdown(
        self,
        period: Period,
        transaction_type: Optional[TransactionType] = None,
        *,
        category_ids: Optional[list[int]] = None,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        limit: Optional[int] = 8,
    ) -> list[dict[str, object]]:
        if transaction_type is None:
            transaction_type = TransactionType.expense

        type_suffix = transaction_type.value if transaction_type else "expense"
        category_suffix = (
            "all"
            if not category_ids
            else "cats_" + "_".join(str(i) for i in sorted(set(category_ids)))
        )
        tag_suffix = (
            "all"
            if not tag_ids
            else "tags_" + "_".join(str(i) for i in sorted(set(tag_ids)))
        )
        excluded_tag_suffix = (
            "none"
            if not excluded_tag_ids
            else "without_" + "_".join(str(i) for i in sorted(set(excluded_tag_ids)))
        )
        limit_suffix = "all" if limit is None else str(limit)
        period_key = f"{period.start.isoformat()}_{period.end.isoformat()}_{type_suffix}_{category_suffix}_{tag_suffix}_{excluded_tag_suffix}_{limit_suffix}"
        if period_key in self._category_breakdown_cache:
            return self._category_breakdown_cache[period_key]

        if transaction_type == TransactionType.income:
            stmt = (
                select(
                    Category.id.label("category_id"),
                    Category.name,
                    func.sum(Transaction.amount_cents).label("total"),
                )
                .join(Category, Category.id == Transaction.category_id)
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.income,
                    Transaction.is_reimbursement.is_(False),
                    Transaction.date.between(period.start, period.end),
                )
                .group_by(Category.id, Category.name)
                .order_by(func.sum(Transaction.amount_cents).desc())
            )
            if category_ids:
                stmt = stmt.where(Transaction.category_id.in_(category_ids))
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            rows = self.session.execute(stmt).all()
            total = sum(row.total or 0 for row in rows)
            breakdown = []
            for row in rows:
                amount = int(row.total or 0)
                percent = (amount / total * 100) if total else 0
                breakdown.append(
                    {
                        "id": row.category_id,
                        "name": row.name,
                        "amount_cents": amount,
                        "percent": percent,
                    }
                )
            self._category_breakdown_cache[period_key] = breakdown
            return breakdown

        gross_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("name"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name)
        )
        if category_ids:
            gross_stmt = gross_stmt.where(Transaction.category_id.in_(category_ids))
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id.label("category_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
            )
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ExpenseTxn.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ExpenseTxn.date.between(period.start, period.end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        if category_ids:
            reimb_stmt = reimb_stmt.where(ExpenseTxn.category_id.in_(category_ids))
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )

        reimb_rows = self.session.execute(reimb_stmt).all()
        reimb_map = {row.category_id: int(row.reimbursed or 0) for row in reimb_rows}

        breakdown = []
        total = 0
        for row in gross_rows:
            gross = int(row.gross or 0)
            reimbursed = int(reimb_map.get(row.category_id, 0))
            net = max(0, gross - reimbursed)
            if net <= 0:
                continue
            total += net
            breakdown.append(
                {
                    "id": row.category_id,
                    "name": row.name,
                    "amount_cents": net,
                    "percent": 0,
                }
            )
        breakdown.sort(key=lambda r: int(r["amount_cents"]), reverse=True)
        if limit is not None:
            breakdown = breakdown[:limit]
        for item in breakdown:
            amount = int(item["amount_cents"])
            item["percent"] = (amount / total * 100) if total else 0
        self._category_breakdown_cache[period_key] = breakdown
        return breakdown
