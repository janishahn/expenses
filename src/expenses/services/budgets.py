import logging
from calendar import monthrange
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional, TypedDict

from sqlalchemy import ColumnElement, Select, delete, func, select
from sqlalchemy.orm import Session, aliased, joinedload

from expenses.core.app_logging import log_event
from expenses.core.clock import local_today
from expenses.core.localization import translate
from expenses.core.periods import month_end, month_start
from expenses.db.models import (
    BudgetFrequency,
    BudgetOverride,
    BudgetTemplate,
    Category,
    CurrencyCode,
    RecurringRule,
    ReimbursementAllocation,
    Tag,
    Transaction,
    TransactionType,
)
from expenses.infra.fx_rates import FxRateService
from expenses.schemas.budgets import (
    BudgetOverrideIn,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
)
from expenses.services.common import get_current_user_id, logger
from expenses.services.recurrence import next_date_in_range
from expenses.services.reimbursements import ReimbursementService


def _month_label(day: Any) -> ColumnElement[str]:
    return func.strftime("%Y-%m", day)


def _sum_through(by_day: dict[date, dict[int, int]], through: date) -> dict[int, int]:
    totals: dict[int, int] = defaultdict(int)
    for day, by_category in by_day.items():
        if day <= through:
            for category_id, cents in by_category.items():
                totals[category_id] += cents
    return totals


def _net_by_category(
    gross: dict[int, int], reimbursed: dict[int, int]
) -> dict[Optional[int], int]:
    net: dict[Optional[int], int] = {
        category_id: max(0, cents - reimbursed.get(category_id, 0))
        for category_id, cents in gross.items()
    }
    net[None] = sum(net.values())
    return net


class BudgetProgress(TypedDict):
    spent_cents: int
    remaining_cents: int
    velocity_ratio: float
    daily_remaining_cents: int
    projected_total_cents: int
    days_elapsed: int
    days_remaining: int


class BurndownTransaction(TypedDict):
    id: int
    title: str
    amount_cents: int


class BurndownTopDay(TypedDict):
    day: int
    date: str
    total_cents: int
    transactions: list[BurndownTransaction]


class BudgetHistoryCell(TypedDict):
    month: str
    budget_cents: int | None
    spent_cents: int


class BudgetHistoryRow(TypedDict):
    category_id: int | None
    name: str
    icon: str | None
    first_month: str | None
    cells: list[BudgetHistoryCell]


class BudgetService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_templates(
        self, *, frequency: Optional[BudgetFrequency] = None
    ) -> list[BudgetTemplate]:
        stmt = (
            select(BudgetTemplate)
            .options(joinedload(BudgetTemplate.category))
            .where(BudgetTemplate.user_id == self.user_id)
            .order_by(
                BudgetTemplate.frequency.asc(),
                BudgetTemplate.category_id.is_(None).desc(),
                BudgetTemplate.starts_on.desc(),
                BudgetTemplate.id.desc(),
            )
        )
        if frequency:
            stmt = stmt.where(BudgetTemplate.frequency == frequency)
        return list(self.session.scalars(stmt).all())

    @staticmethod
    def _check_start(frequency: BudgetFrequency, starts_on: date) -> None:
        if frequency == BudgetFrequency.monthly and starts_on.day != 1:
            raise ValueError("Monthly budgets must start on the first of a month")
        if frequency == BudgetFrequency.yearly and (
            starts_on.month != 1 or starts_on.day != 1
        ):
            raise ValueError("Yearly budgets must start on January 1")

    def upsert_template(self, data: BudgetTemplateIn) -> BudgetTemplate:
        self._check_start(data.frequency, data.starts_on)
        if data.ends_on is not None and data.ends_on < data.starts_on:
            raise ValueError("The end must not be before the start.")

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        stmt = select(BudgetTemplate).where(
            BudgetTemplate.user_id == self.user_id,
            BudgetTemplate.frequency == data.frequency,
            BudgetTemplate.starts_on == data.starts_on,
            BudgetTemplate.category_id.is_(None)
            if data.category_id is None
            else BudgetTemplate.category_id == data.category_id,
        )
        existing = self.session.scalar(stmt)
        if existing:
            existing.amount_cents = data.amount_cents
            existing.ends_on = data.ends_on
            self.session.commit()
            self.session.refresh(existing)
            log_event(
                logger,
                logging.INFO,
                "budget_template_upserted",
                template_id=existing.id,
                frequency=existing.frequency.value,
                category_id=existing.category_id,
                amount_cents=existing.amount_cents,
                operation="update",
            )
            return existing

        tmpl = BudgetTemplate(
            user_id=self.user_id,
            frequency=data.frequency,
            category_id=data.category_id,
            amount_cents=data.amount_cents,
            starts_on=data.starts_on,
            ends_on=data.ends_on,
        )
        self.session.add(tmpl)
        self.session.commit()
        self.session.refresh(tmpl)
        log_event(
            logger,
            logging.INFO,
            "budget_template_upserted",
            template_id=tmpl.id,
            frequency=tmpl.frequency.value,
            category_id=tmpl.category_id,
            amount_cents=tmpl.amount_cents,
            operation="create",
        )
        return tmpl

    def apply_template_from(
        self, data: BudgetTemplateApplyFromIn, *, commit: bool = True
    ) -> BudgetTemplate:
        self._check_start(data.frequency, data.starts_on)

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        category_filter = (
            BudgetTemplate.category_id.is_(None)
            if data.category_id is None
            else BudgetTemplate.category_id == data.category_id
        )
        existing = self.session.scalar(
            select(BudgetTemplate).where(
                BudgetTemplate.user_id == self.user_id,
                BudgetTemplate.frequency == data.frequency,
                BudgetTemplate.starts_on == data.starts_on,
                category_filter,
            )
        )
        if existing:
            existing.amount_cents = data.amount_cents
            template = existing
            operation = "update"
        else:
            active = self.session.scalar(
                select(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.frequency == data.frequency,
                    BudgetTemplate.starts_on < data.starts_on,
                    (
                        BudgetTemplate.ends_on.is_(None)
                        | (BudgetTemplate.ends_on >= data.starts_on)
                    ),
                    category_filter,
                )
                .order_by(BudgetTemplate.starts_on.desc(), BudgetTemplate.id.desc())
            )
            next_template = self.session.scalar(
                select(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.frequency == data.frequency,
                    BudgetTemplate.starts_on > data.starts_on,
                    category_filter,
                )
                .order_by(BudgetTemplate.starts_on.asc(), BudgetTemplate.id.asc())
            )

            ends_on = active.ends_on if active else None
            next_outlasts_active = next_template is not None and (
                active is None
                or next_template.ends_on is None
                or (
                    active.ends_on is not None
                    and next_template.ends_on >= active.ends_on
                )
            )
            if next_template and next_outlasts_active:
                next_boundary = next_template.starts_on - timedelta(days=1)
                if ends_on is None or ends_on > next_boundary:
                    ends_on = next_boundary
            if active:
                active.ends_on = data.starts_on - timedelta(days=1)

            template = BudgetTemplate(
                user_id=self.user_id,
                frequency=data.frequency,
                category_id=data.category_id,
                amount_cents=data.amount_cents,
                starts_on=data.starts_on,
                ends_on=ends_on,
            )
            self.session.add(template)
            operation = "create"

        if data.frequency == BudgetFrequency.monthly:
            self.session.execute(
                delete(BudgetOverride).where(
                    BudgetOverride.user_id == self.user_id,
                    BudgetOverride.year == data.starts_on.year,
                    BudgetOverride.month == data.starts_on.month,
                    BudgetOverride.category_id.is_(None)
                    if data.category_id is None
                    else BudgetOverride.category_id == data.category_id,
                )
            )

        if commit:
            self.session.commit()
            self.session.refresh(template)
        else:
            self.session.flush()
        log_event(
            logger,
            logging.INFO,
            "budget_template_applied_from",
            template_id=template.id,
            frequency=template.frequency.value,
            category_id=template.category_id,
            amount_cents=template.amount_cents,
            starts_on=template.starts_on.isoformat(),
            operation=operation,
        )
        return template

    def delete_template(self, template_id: int) -> None:
        tmpl = self.session.get(BudgetTemplate, template_id)
        if not tmpl or tmpl.user_id != self.user_id:
            raise ValueError("Template not found")
        self.session.delete(tmpl)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "budget_template_deleted",
            template_id=template_id,
        )

    def upsert_override(
        self, data: BudgetOverrideIn, *, commit: bool = True
    ) -> BudgetOverride:
        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        stmt = select(BudgetOverride).where(
            BudgetOverride.user_id == self.user_id,
            BudgetOverride.year == data.year,
            BudgetOverride.month == data.month,
            BudgetOverride.category_id.is_(None)
            if data.category_id is None
            else BudgetOverride.category_id == data.category_id,
        )
        existing = self.session.scalar(stmt)
        if existing:
            existing.amount_cents = data.amount_cents
            if commit:
                self.session.commit()
                self.session.refresh(existing)
            log_event(
                logger,
                logging.INFO,
                "budget_override_upserted",
                override_id=existing.id,
                year=existing.year,
                month=existing.month,
                category_id=existing.category_id,
                amount_cents=existing.amount_cents,
                operation="update",
            )
            return existing

        override = BudgetOverride(
            user_id=self.user_id,
            year=data.year,
            month=data.month,
            category_id=data.category_id,
            amount_cents=data.amount_cents,
        )
        self.session.add(override)
        if commit:
            self.session.commit()
            self.session.refresh(override)
        else:
            self.session.flush()
        log_event(
            logger,
            logging.INFO,
            "budget_override_upserted",
            override_id=override.id,
            year=override.year,
            month=override.month,
            category_id=override.category_id,
            amount_cents=override.amount_cents,
            operation="create",
        )
        return override

    def delete_override(self, override_id: int) -> None:
        override = self.session.get(BudgetOverride, override_id)
        if not override or override.user_id != self.user_id:
            raise ValueError("Override not found")
        self.session.delete(override)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "budget_override_deleted",
            override_id=override_id,
        )

    @dataclass(frozen=True)
    class EffectiveBudget:
        scope_category_id: Optional[int]
        scope_label: str
        amount_cents: int
        source: str
        source_id: int

    @dataclass(frozen=True)
    class RecurringCharge:
        category_id: int
        on: date
        amount_cents: int
        posted: bool

    def _active_templates_for_date(
        self, target: date, *, frequency: BudgetFrequency
    ) -> list[BudgetTemplate]:
        return self._templates_by_precedence(
            BudgetTemplate.frequency == frequency,
            BudgetTemplate.starts_on <= target,
            BudgetTemplate.ends_on.is_(None) | (BudgetTemplate.ends_on >= target),
        )

    def _templates_by_precedence(
        self, *conditions: ColumnElement[bool]
    ) -> list[BudgetTemplate]:
        stmt = (
            select(BudgetTemplate)
            .options(joinedload(BudgetTemplate.category))
            .where(BudgetTemplate.user_id == self.user_id, *conditions)
            .order_by(
                BudgetTemplate.category_id.is_(None).desc(),
                BudgetTemplate.starts_on.desc(),
                BudgetTemplate.id.desc(),
            )
        )
        return list(self.session.scalars(stmt).all())

    def effective_budgets_for_month(
        self, year: int, month: int
    ) -> list[EffectiveBudget]:
        overrides = self.session.scalars(
            select(BudgetOverride)
            .options(joinedload(BudgetOverride.category))
            .where(
                BudgetOverride.user_id == self.user_id,
                BudgetOverride.year == year,
                BudgetOverride.month == month,
            )
        ).all()
        templates = self._active_templates_for_date(
            month_start(year, month), frequency=BudgetFrequency.monthly
        )
        return self._effective_budgets(overrides, templates)

    @staticmethod
    def _effective_budgets(
        overrides: Sequence[BudgetOverride], templates: Sequence[BudgetTemplate]
    ) -> list[EffectiveBudget]:
        overrides_by_scope = {o.category_id: o for o in overrides}
        templates_latest: dict[Optional[int], BudgetTemplate] = {}
        for tmpl in templates:
            if tmpl.category_id in templates_latest:
                continue
            templates_latest[tmpl.category_id] = tmpl

        effective: list[BudgetService.EffectiveBudget] = []
        scopes = set(overrides_by_scope.keys()) | set(templates_latest.keys())
        for category_id in sorted(scopes, key=lambda v: (-1 if v is None else v)):
            override = overrides_by_scope.get(category_id)
            if override:
                label = (
                    override.category.name
                    if override.category
                    else translate("Overall")
                )
                effective.append(
                    BudgetService.EffectiveBudget(
                        scope_category_id=category_id,
                        scope_label=label,
                        amount_cents=override.amount_cents,
                        source="override",
                        source_id=override.id,
                    )
                )
                continue
            tmpl = templates_latest.get(category_id)
            if tmpl:
                label = tmpl.category.name if tmpl.category else translate("Overall")
                effective.append(
                    BudgetService.EffectiveBudget(
                        scope_category_id=category_id,
                        scope_label=label,
                        amount_cents=tmpl.amount_cents,
                        source="template",
                        source_id=tmpl.id,
                    )
                )
        return effective

    def spent_by_category_for_month(
        self, year: int, month: int, *, through: Optional[date] = None
    ) -> dict[Optional[int], int]:
        end = month_end(year, month)
        if through is not None:
            end = min(end, through)
        gross, reimbursed = self._expense_sums(
            month_start(year, month), end, _month_label
        )
        label = f"{year:04d}-{month:02d}"
        return _net_by_category(gross[label], reimbursed[label])

    def _expense_sums[Bucket](
        self, start: date, end: date, bucket: Callable[[Any], ColumnElement[Bucket]]
    ) -> tuple[dict[Bucket, dict[int, int]], dict[Bucket, dict[int, int]]]:
        def sums(
            stmt: Select[tuple[int, int]], day: Any
        ) -> dict[Bucket, dict[int, int]]:
            by_bucket: dict[Bucket, dict[int, int]] = defaultdict(dict)
            rows = self.session.execute(
                stmt.add_columns(bucket(day).label("bucket")).group_by("bucket")
            )
            for category_id, cents, key in rows:
                by_bucket[key][category_id] = int(cents)
            return by_bucket

        gross_stmt = (
            select(
                Transaction.category_id,
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("spent"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
            .group_by(Transaction.category_id)
        )
        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id,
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
                ExpenseTxn.date.between(start, end),
                ~ExpenseTxn.tags.any(Tag.is_hidden_from_budget),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        return sums(gross_stmt, Transaction.date), sums(reimb_stmt, ExpenseTxn.date)

    def recurring_charges_for_month(
        self, year: int, month: int
    ) -> list["BudgetService.RecurringCharge"]:
        start = month_start(year, month)
        end = month_end(year, month)
        posted_rows = self.session.execute(
            select(
                Transaction.id,
                Transaction.category_id,
                Transaction.date,
                Transaction.amount_cents,
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.origin_rule_id.is_not(None),
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
        ).all()
        reimbursed = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses([row.id for row in posted_rows])
        charges = [
            BudgetService.RecurringCharge(
                category_id=row.category_id,
                on=row.date,
                amount_cents=max(0, row.amount_cents - reimbursed.get(row.id, 0)),
                posted=True,
            )
            for row in posted_rows
        ]

        rules = self.session.scalars(
            select(RecurringRule).where(
                RecurringRule.user_id == self.user_id,
                RecurringRule.type == TransactionType.expense,
                RecurringRule.auto_post.is_(True),
                RecurringRule.next_occurrence <= end,
            )
        ).all()
        scheduled: list[tuple[RecurringRule, date]] = []
        for rule in rules:
            occurrence = rule.next_occurrence
            while occurrence <= end:
                if rule.end_date is not None and occurrence > rule.end_date:
                    break
                if occurrence >= start:
                    scheduled.append((rule, occurrence))
                next_occurrence = next_date_in_range(rule, occurrence)
                if next_occurrence is None or next_occurrence <= occurrence:
                    break
                occurrence = next_occurrence
        usd_dates = {
            occurrence
            for rule, occurrence in scheduled
            if rule.currency_code == CurrencyCode.usd
        }
        fx_quotes = (
            FxRateService(self.session).resolve_usd_to_eur_quotes(
                usd_dates, allow_stale_cache=True, allow_static_fallback=True
            )
            if usd_dates
            else {}
        )
        for rule, occurrence in scheduled:
            amount = int(rule.amount_cents)
            if rule.currency_code == CurrencyCode.usd:
                amount = int(
                    (Decimal(amount) * fx_quotes[occurrence].rate).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
            charges.append(
                BudgetService.RecurringCharge(
                    category_id=rule.category_id,
                    on=occurrence,
                    amount_cents=amount,
                    posted=False,
                )
            )
        return charges

    def progress_for_month(
        self, year: int, month: int, *, as_of: Optional[date] = None
    ) -> dict[Optional[int], BudgetProgress]:
        as_of_date = as_of or local_today()
        effective = self.effective_budgets_for_month(year, month)
        if not effective:
            return {}
        spent_by_scope = self.spent_by_category_for_month(
            year, month, through=as_of_date
        )
        return self._derive_progress(
            effective,
            spent_by_scope,
            self.recurring_charges_for_month(year, month),
            year,
            month,
            as_of=as_of_date,
        )

    def _derive_progress(
        self,
        effective: list["BudgetService.EffectiveBudget"],
        spent_by_scope: dict[Optional[int], int],
        recurring: list["BudgetService.RecurringCharge"],
        year: int,
        month: int,
        *,
        as_of: Optional[date] = None,
    ) -> dict[Optional[int], BudgetProgress]:
        as_of_date = as_of or local_today()
        days_in_month = monthrange(year, month)[1]
        month_start_date = month_start(year, month)
        month_end_date = month_end(year, month)
        if as_of_date < month_start_date:
            days_elapsed = 0
        elif as_of_date > month_end_date:
            days_elapsed = days_in_month
        else:
            days_elapsed = as_of_date.day
        days_remaining = max(0, days_in_month - days_elapsed)

        progress: dict[Optional[int], BudgetProgress] = {}
        for row in effective:
            spent = spent_by_scope.get(row.scope_category_id, 0)
            remaining = row.amount_cents - spent
            if days_remaining > 0:
                daily_remaining = int(round(remaining / days_remaining))
            else:
                daily_remaining = remaining
            in_scope = [
                charge
                for charge in recurring
                if row.scope_category_id in (None, charge.category_id)
            ]
            recurring_posted = sum(
                charge.amount_cents
                for charge in in_scope
                if charge.posted and charge.on <= as_of_date
            )
            recurring_month = sum(charge.amount_cents for charge in in_scope)
            variable_spent = max(0, spent - recurring_posted)
            variable_projected = (
                variable_spent / days_elapsed * days_in_month
                if days_elapsed > 0
                else 0.0
            )
            projected = recurring_month + variable_projected
            projected_total = int(round(projected))
            velocity_ratio = (
                projected / row.amount_cents if row.amount_cents > 0 else 0.0
            )
            progress[row.scope_category_id] = {
                "spent_cents": spent,
                "remaining_cents": remaining,
                "velocity_ratio": velocity_ratio,
                "daily_remaining_cents": daily_remaining,
                "projected_total_cents": projected_total,
                "days_elapsed": days_elapsed,
                "days_remaining": days_remaining,
            }
        return progress

    def burndown_for_month(
        self,
        year: int,
        month: int,
        *,
        scope_category_id: Optional[int] = None,
        compare_year: Optional[int] = None,
        compare_month: Optional[int] = None,
    ) -> dict[str, object]:
        days_in_month = monthrange(year, month)[1]
        start = month_start(year, month)
        end = month_end(year, month)

        def series_and_top_days(
            target_start: date,
            target_end: date,
            target_days: int,
            *,
            include_top_days: bool = False,
        ) -> tuple[list[dict[str, int]], list[BurndownTopDay]]:
            stmt = (
                select(Transaction)
                .options(joinedload(Transaction.category))
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                    Transaction.date.between(target_start, target_end),
                    ~Transaction.tags.any(Tag.is_hidden_from_budget),
                )
                .order_by(Transaction.date.asc(), Transaction.id.asc())
            )
            if scope_category_id is not None:
                stmt = stmt.where(Transaction.category_id == scope_category_id)

            transactions = self.session.scalars(stmt).all()
            reimbursed_map = ReimbursementService(
                self.session, self.user_id
            ).reimbursed_totals_for_expenses([txn.id for txn in transactions])

            daily_totals = [0] * target_days
            per_day_transactions: dict[int, list[BurndownTransaction]] = {}
            for txn in transactions:
                net_amount = max(
                    0, int(txn.amount_cents) - int(reimbursed_map.get(txn.id, 0))
                )
                day_index = txn.date.day - 1
                daily_totals[day_index] += net_amount
                if include_top_days:
                    items = per_day_transactions.setdefault(
                        txn.date.day,
                        [],
                    )
                    items.append(
                        {
                            "id": txn.id,
                            "title": txn.title or "",
                            "amount_cents": net_amount,
                        }
                    )

            cumulative = 0
            out_series: list[dict[str, int]] = []
            for day in range(1, target_days + 1):
                cumulative += daily_totals[day - 1]
                out_series.append({"day": day, "cumulative_cents": cumulative})

            top_days: list[BurndownTopDay] = []
            if include_top_days:
                ranked_days = sorted(
                    per_day_transactions.items(),
                    key=lambda item: sum(int(row["amount_cents"]) for row in item[1]),
                    reverse=True,
                )[:5]
                for day, rows in ranked_days:
                    rows_sorted = sorted(
                        rows,
                        key=lambda row: int(row["amount_cents"]),
                        reverse=True,
                    )
                    top_days.append(
                        {
                            "day": day,
                            "date": (
                                target_start + timedelta(days=day - 1)
                            ).isoformat(),
                            "total_cents": sum(
                                int(row["amount_cents"]) for row in rows_sorted
                            ),
                            "transactions": rows_sorted,
                        }
                    )
            return out_series, top_days

        current_series, top_spending_days = series_and_top_days(
            start,
            end,
            days_in_month,
            include_top_days=True,
        )

        compare_series: list[dict[str, int]] = []
        compare_month_label: Optional[str] = None
        if compare_year is not None and compare_month is not None:
            compare_days_in_month = monthrange(compare_year, compare_month)[1]
            compare_start = month_start(compare_year, compare_month)
            compare_end = month_end(compare_year, compare_month)
            compare_series, _ = series_and_top_days(
                compare_start,
                compare_end,
                compare_days_in_month,
            )
            compare_month_label = f"{compare_year:04d}-{compare_month:02d}"

        effective = self.effective_budgets_for_month(year, month)
        budget_row = next(
            (row for row in effective if row.scope_category_id == scope_category_id),
            None,
        )
        budget_amount = int(budget_row.amount_cents) if budget_row else 0

        return {
            "budget_amount_cents": budget_amount,
            "days_in_month": days_in_month,
            "daily_series": current_series,
            "compare_month": compare_month_label,
            "compare_daily_series": compare_series,
            "top_spending_days": top_spending_days,
        }

    def dashboard_budgets(
        self, *, month: date, as_of: date
    ) -> tuple[dict[str, object], dict[str, object]]:
        effective = self.effective_budgets_for_month(month.year, month.month)
        if not effective:
            return {}, {}
        recurring = self.recurring_charges_for_month(month.year, month.month)
        gross, reimbursed = self._expense_sums(
            month_start(month.year, month.month),
            min(month_end(month.year, month.month), as_of),
            lambda day: day,
        )

        def progress_on(target: date) -> dict[Optional[int], BudgetProgress]:
            return self._derive_progress(
                effective,
                _net_by_category(
                    _sum_through(gross, target), _sum_through(reimbursed, target)
                ),
                recurring,
                month.year,
                month.month,
                as_of=target,
            )

        progress = progress_on(as_of)
        return (
            self._dashboard_budget_pace(effective, progress, progress_on, as_of),
            self._dashboard_category_budget_overview(effective, progress),
        )

    @staticmethod
    def _dashboard_budget_pace(
        effective: list[EffectiveBudget],
        progress: dict[Optional[int], BudgetProgress],
        progress_on: Callable[[date], dict[Optional[int], BudgetProgress]],
        as_of: date,
    ) -> dict[str, object]:
        overall = next(
            (row for row in effective if row.scope_category_id is None), None
        )
        overall_progress = progress.get(None)
        if overall is None or overall_progress is None:
            return {}

        sparkline_values: list[float] = []
        for offset in range(6, -1, -1):
            row = progress_on(as_of - timedelta(days=offset)).get(None)
            sparkline_values.append(float(row["velocity_ratio"]) if row else 0.0)

        sparkline = ",".join(
            f"{value:.4f}".rstrip("0").rstrip(".") for value in sparkline_values
        )
        return {
            "velocity_ratio": float(overall_progress["velocity_ratio"]),
            "projected_cents": int(overall_progress["projected_total_cents"]),
            "budget_cents": int(overall.amount_cents),
            "spent_cents": int(overall_progress["spent_cents"]),
            "remaining_cents": int(overall_progress["remaining_cents"]),
            "daily_remaining_cents": int(overall_progress["daily_remaining_cents"]),
            "days_remaining": int(overall_progress["days_remaining"]),
            "sparkline": sparkline,
        }

    @staticmethod
    def _dashboard_category_budget_overview(
        effective: list[EffectiveBudget],
        progress: dict[Optional[int], BudgetProgress],
    ) -> dict[str, object]:
        rows = []
        for budget in effective:
            if budget.scope_category_id is None:
                continue
            budget_progress = progress.get(budget.scope_category_id)
            if budget_progress is None:
                continue
            remaining_cents = int(budget_progress["remaining_cents"])
            rows.append(
                {
                    "scope_category_id": budget.scope_category_id,
                    "scope_label": budget.scope_label,
                    "amount_cents": int(budget.amount_cents),
                    "spent_cents": int(budget_progress["spent_cents"]),
                    "remaining_cents": remaining_cents,
                    "velocity_ratio": float(budget_progress["velocity_ratio"]),
                }
            )

        rows.sort(
            key=lambda row: (
                int(row["remaining_cents"]) < 0,
                float(row["velocity_ratio"]),
                -int(row["remaining_cents"]),
            ),
            reverse=True,
        )
        if not rows:
            return {}
        return {
            "total": len(rows),
            "needs_attention": sum(
                int(row["remaining_cents"]) < 0 or float(row["velocity_ratio"]) > 1.1
                for row in rows
            ),
            "priority": rows[0],
            "items": rows[:3],
        }

    def history(self, months: list[date]) -> list[BudgetHistoryRow]:
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        first_months: dict[Optional[int], str] = {}
        for category_id, starts_on in self.session.execute(
            select(BudgetTemplate.category_id, func.min(BudgetTemplate.starts_on))
            .where(
                BudgetTemplate.user_id == self.user_id,
                BudgetTemplate.frequency == BudgetFrequency.monthly,
            )
            .group_by(BudgetTemplate.category_id)
        ):
            first_months[category_id] = f"{starts_on.year:04d}-{starts_on.month:02d}"
        for category_id, year, month in self.session.execute(
            select(
                BudgetOverride.category_id,
                BudgetOverride.year,
                func.min(BudgetOverride.month),
            )
            .where(BudgetOverride.user_id == self.user_id)
            .group_by(BudgetOverride.category_id, BudgetOverride.year)
        ):
            label = f"{year:04d}-{month:02d}"
            first_months[category_id] = min(first_months.get(category_id, label), label)

        if not first_months:
            return []
        budgets: dict[Optional[int], dict[str, int]] = {}
        spent: dict[str, dict[Optional[int], int]] = {}
        gross, reimbursed = self._expense_sums(
            months[0],
            min(month_end(months[-1].year, months[-1].month), local_today()),
            _month_label,
        )
        overrides = self.session.scalars(
            select(BudgetOverride)
            .options(joinedload(BudgetOverride.category))
            .where(
                BudgetOverride.user_id == self.user_id,
                BudgetOverride.year.between(months[0].year, months[-1].year),
            )
        ).all()
        templates = self._templates_by_precedence(
            BudgetTemplate.frequency == BudgetFrequency.monthly,
            BudgetTemplate.starts_on <= months[-1],
            BudgetTemplate.ends_on.is_(None) | (BudgetTemplate.ends_on >= months[0]),
        )
        for label, month in zip(labels, months, strict=True):
            effective = self._effective_budgets(
                [
                    o
                    for o in overrides
                    if (o.year, o.month) == (month.year, month.month)
                ],
                [
                    t
                    for t in templates
                    if t.starts_on <= month
                    and (t.ends_on is None or t.ends_on >= month)
                ],
            )
            for row in effective:
                budgets.setdefault(row.scope_category_id, {})[label] = row.amount_cents
            spent[label] = _net_by_category(gross[label], reimbursed[label])

        categories = {
            category.id: category
            for category in self.session.scalars(
                select(Category).where(
                    Category.user_id == self.user_id,
                    Category.id.in_([key for key in budgets if key is not None]),
                )
            )
        }
        rows: list[BudgetHistoryRow] = []
        for category_id, by_month in budgets.items():
            category = categories.get(category_id)
            rows.append(
                {
                    "category_id": category_id,
                    "name": category.name if category else translate("Overall"),
                    "icon": category.icon if category else None,
                    "first_month": first_months.get(category_id),
                    "cells": [
                        {
                            "month": label,
                            "budget_cents": by_month.get(label),
                            "spent_cents": spent[label].get(category_id, 0),
                        }
                        for label in labels
                    ],
                }
            )
        rows.sort(key=lambda row: (row["category_id"] is not None, row["name"]))
        return rows

    def yearly_budgets_for_year(
        self, year: int
    ) -> list["BudgetService.EffectiveBudget"]:
        year_start = date(year, 1, 1)
        templates = self._active_templates_for_date(
            year_start, frequency=BudgetFrequency.yearly
        )
        templates_latest: dict[Optional[int], BudgetTemplate] = {}
        for tmpl in templates:
            if tmpl.category_id in templates_latest:
                continue
            templates_latest[tmpl.category_id] = tmpl

        effective: list[BudgetService.EffectiveBudget] = []
        for category_id in sorted(
            templates_latest.keys(), key=lambda v: (-1 if v is None else v)
        ):
            tmpl = templates_latest[category_id]
            label = tmpl.category.name if tmpl.category else translate("Overall")
            effective.append(
                BudgetService.EffectiveBudget(
                    scope_category_id=category_id,
                    scope_label=label,
                    amount_cents=tmpl.amount_cents,
                    source="template",
                    source_id=tmpl.id,
                )
            )
        return effective

    def spent_by_category_for_year(
        self, year: int, *, through: date
    ) -> dict[Optional[int], int]:
        start = date(year, 1, 1)
        end = min(date(year + 1, 1, 1) - date.resolution, through)
        gross_stmt = (
            select(
                Transaction.category_id,
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("spent"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
            .group_by(Transaction.category_id)
        )
        gross_by_category = {
            row.category_id: int(row.spent or 0)
            for row in self.session.execute(gross_stmt)
        }

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id,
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
                ExpenseTxn.date.between(start, end),
                ~ExpenseTxn.tags.any(Tag.is_hidden_from_budget),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        reimb_by_category = {
            row.category_id: int(row.reimbursed or 0)
            for row in self.session.execute(reimb_stmt)
        }

        net_by_category: dict[Optional[int], int] = {}
        for category_id, gross in gross_by_category.items():
            net_by_category[category_id] = max(
                0, gross - reimb_by_category.get(category_id, 0)
            )
        net_by_category[None] = sum(net_by_category.values())
        return net_by_category
