from datetime import date, datetime, time, timedelta
from typing import Optional, TypedDict

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session, aliased, joinedload

from expenses.core.clock import local_today
from expenses.core.localization import translate
from expenses.core.periods import (
    Period,
    add_months,
    comparison_windows,
    month_end,
    month_start,
)
from expenses.db.models import (
    BalanceAnchor,
    Category,
    DurablePurchase,
    ReimbursementAllocation,
    Tag,
    Transaction,
    TransactionType,
    transaction_tags,
)
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.common import _apply_transaction_tag_scope, get_current_user_id
from expenses.services.metrics import MetricsService
from expenses.services.transactions import TransactionService


class CategoryBandSegment(TypedDict):
    category_id: int | None
    name: str
    icon: str | None
    amount_cents: int


class CategoryBandMonth(TypedDict):
    month: str
    balance_cents: int | None
    total_cents: int
    segments: list[CategoryBandSegment]


class TagAmount(TypedDict):
    id: int
    name: str
    amount_cents: int


class FlowCategory(TypedDict):
    category_id: int
    label: str
    icon: str | None
    amount_cents: int


class FlowGrossCategory(TypedDict):
    label: str
    icon: str | None
    gross_cents: int


class FlowNode(TypedDict):
    id: str
    label: str
    type: str
    amount_cents: int
    category_id: int | None


FlowLink = TypedDict("FlowLink", {"from": str, "to": str, "amount_cents": int})


class FlowData(TypedDict):
    nodes: list[FlowNode]
    links: list[FlowLink]


class CategoryDelta(TypedDict):
    category_id: int
    category_name: str
    current_cents: int
    previous_cents: int
    delta_cents: int


class GroupedAmountRow(TypedDict):
    id: int
    name: str
    icon: str | None
    values_cents: list[int]


class InsightsService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self.metrics = MetricsService(session, self.user_id)

    def durable_spread(
        self,
        start: date,
        end: date,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[tuple[Transaction, date, int]]:
        end = min(end, local_today())
        stmt = (
            select(DurablePurchase)
            .options(
                joinedload(DurablePurchase.transaction).selectinload(Transaction.tags)
            )
            .join(Transaction, DurablePurchase.transaction_id == Transaction.id)
            .where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.acquired_on <= end,
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )
        stmt = _apply_transaction_tag_scope(
            stmt, Transaction, tag_ids=tag_ids, excluded_tag_ids=excluded_tag_ids
        )
        durables = self.session.scalars(stmt).all()
        TransactionService(self.session, self.user_id).hydrate_reimbursement_totals(
            [durable.transaction for durable in durables]
        )
        shares: list[tuple[Transaction, date, int]] = []
        for durable in durables:
            amount = int(durable.transaction.net_amount_cents)
            lifespan = int(durable.expected_lifespan_days)
            last = durable.acquired_on + timedelta(
                days=min(lifespan - 1, (date.max - durable.acquired_on).days)
            )
            if durable.ended_on is not None:
                last = min(last, durable.ended_on)
            day = max(start, durable.acquired_on)
            while day <= min(end, last):
                offset = (day - durable.acquired_on).days
                spread_before = amount * offset // lifespan
                share = (
                    amount - spread_before
                    if day == durable.ended_on
                    else amount * (offset + 1) // lifespan - spread_before
                )
                shares.append((durable.transaction, day, share))
                day += timedelta(days=1)
        return shares

    def monthly_category_bands(
        self,
        *,
        end: date,
        months_back: int = 6,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[CategoryBandMonth]:
        end_month = month_start(end.year, end.month)
        months = [
            add_months(end_month, offset) for offset in range(-(months_back - 1), 1)
        ]
        start = months[0]

        gross_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                Transaction.category_id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
            )
            .group_by(
                "year",
                "month",
                Transaction.category_id,
                Category.name,
                Category.icon,
            )
        )
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimbursed_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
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
                ExpenseTxn.date.between(start, end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month", ExpenseTxn.category_id)
        )
        reimbursed_stmt = _apply_transaction_tag_scope(
            reimbursed_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimbursed_rows = self.session.execute(reimbursed_stmt).all()

        reimbursed = {
            (int(row.year), int(row.month), row.category_id): int(row.reimbursed or 0)
            for row in reimbursed_rows
        }
        monthly_segments: dict[tuple[int, int], list[CategoryBandSegment]] = {
            (month.year, month.month): [] for month in months
        }
        category_totals: dict[int | None, int] = {}

        for row in gross_rows:
            key = (int(row.year), int(row.month))
            category_id = row.category_id
            amount = max(
                0,
                int(row.gross or 0) - reimbursed.get((*key, category_id), 0),
            )
            if amount == 0:
                continue
            monthly_segments[key].append(
                {
                    "category_id": category_id,
                    "name": row.category_name or "Uncategorized",
                    "icon": row.category_icon,
                    "amount_cents": amount,
                }
            )
            category_totals[category_id] = category_totals.get(category_id, 0) + amount

        category_order = {
            category_id: index
            for index, (category_id, _) in enumerate(
                sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
            )
        }
        result: list[CategoryBandMonth] = []
        balance_service = BalanceAnchorService(self.session, self.user_id)
        first_anchor_at = self.session.scalar(
            select(func.min(BalanceAnchor.as_of_at)).where(
                BalanceAnchor.user_id == self.user_id
            )
        )
        targets = [
            datetime.combine(min(end, month_end(month.year, month.month)), time.max)
            for month in months
        ]
        known_targets = [
            target
            for target in targets
            if first_anchor_at is None or target >= first_anchor_at
        ]
        balances = dict(
            zip(
                known_targets,
                balance_service.balances_as_of(known_targets),
                strict=True,
            )
        )
        for month, target in zip(months, targets, strict=True):
            key = (month.year, month.month)
            segments = monthly_segments[key]
            segments.sort(key=lambda item: category_order[item["category_id"]])
            result.append(
                {
                    "month": f"{month.year:04d}-{month.month:02d}",
                    "balance_cents": balances.get(target),
                    "total_cents": sum(int(item["amount_cents"]) for item in segments),
                    "segments": segments,
                }
            )
        return result

    def monthly_series(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        spread_durables: bool = False,
    ) -> list[dict[str, object]]:
        dates = select(Transaction.date).where(
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
        )
        first_date, last_date = self.session.execute(
            select(
                dates.order_by(Transaction.date).limit(1).scalar_subquery(),
                dates.order_by(Transaction.date.desc()).limit(1).scalar_subquery(),
            )
        ).one()
        if first_date is None:
            return []
        start = max(period.start, first_date)
        end = min(period.end, max(last_date, local_today()))
        if start > end:
            return []
        start_month = month_start(start.year, start.month)
        end_month = month_start(end.year, end.month)
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        base_start = months[0]
        base_end = period.end

        income_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(False),
                Transaction.date.between(base_start, base_end),
            )
            .group_by("year", "month")
        )
        expense_gross_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(base_start, base_end),
            )
            .group_by("year", "month")
        )
        income_stmt = _apply_transaction_tag_scope(
            income_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        expense_gross_stmt = _apply_transaction_tag_scope(
            expense_gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            expense_gross_stmt = expense_gross_stmt.where(
                ~Transaction.durable_purchase.has()
            )

        income_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(income_stmt):
            income_totals[(int(row.year), int(row.month))] = int(row.total or 0)

        expense_gross_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(expense_gross_stmt):
            expense_gross_totals[(int(row.year), int(row.month))] = int(row.total or 0)
        if spread_durables:
            for _, day, share in self.durable_spread(
                base_start,
                base_end,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            ):
                key = (day.year, day.month)
                expense_gross_totals[key] = expense_gross_totals.get(key, 0) + share

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "total"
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
                ExpenseTxn.date.between(base_start, base_end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month")
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())

        reimb_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(reimb_stmt):
            reimb_totals[(int(row.year), int(row.month))] = int(row.total or 0)

        out: list[dict[str, object]] = []
        for month in months:
            key = (month.year, month.month)
            income = income_totals.get(key, 0)
            expense_gross = expense_gross_totals.get(key, 0)
            reimbursed = reimb_totals.get(key, 0)
            expense = max(0, expense_gross - reimbursed)
            out.append(
                {
                    "year": month.year,
                    "month": month.month,
                    "label": f"{month.year:04d}-{month.month:02d}",
                    "income_cents": income,
                    "expense_cents": expense,
                    "net_cents": income - expense,
                }
            )
        return out

    def top_tags(
        self,
        period: Period,
        *,
        transaction_type: TransactionType = TransactionType.expense,
        limit: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[TagAmount]:
        if transaction_type == TransactionType.income:
            stmt = (
                select(
                    Tag.id.label("tag_id"),
                    Tag.name.label("tag_name"),
                    func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
                )
                .select_from(Transaction)
                .join(Transaction.tags)
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.income,
                    Transaction.is_reimbursement.is_(False),
                    Transaction.date.between(period.start, period.end),
                )
                .group_by(Tag.id, Tag.name)
                .order_by(func.sum(Transaction.amount_cents).desc())
                .limit(limit)
            )
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            return [
                {
                    "id": int(r.tag_id),
                    "name": str(r.tag_name),
                    "amount_cents": int(r.total),
                }
                for r in self.session.execute(stmt)
            ]

        gross_stmt = (
            select(
                Tag.id.label("tag_id"),
                Tag.name.label("tag_name"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .select_from(Transaction)
            .join(Transaction.tags)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Tag.id, Tag.name)
        )
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()
        if not gross_rows:
            return []

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                Tag.id.label("tag_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
            )
            .select_from(ReimbursementAllocation)
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                transaction_tags,
                transaction_tags.c.transaction_id == ExpenseTxn.id,
            )
            .join(Tag, Tag.id == transaction_tags.c.tag_id)
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ExpenseTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ExpenseTxn.date.between(period.start, period.end),
                Tag.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(Tag.id)
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimb_by_tag = {
            int(r.tag_id): int(r.reimbursed or 0)
            for r in self.session.execute(reimb_stmt)
        }

        out: list[TagAmount] = []
        for row in gross_rows:
            gross = int(row.gross or 0)
            reimbursed = int(reimb_by_tag.get(int(row.tag_id), 0))
            out.append(
                {
                    "id": int(row.tag_id),
                    "name": str(row.tag_name),
                    "amount_cents": max(0, gross - reimbursed),
                }
            )
        out.sort(key=lambda r: int(r["amount_cents"]), reverse=True)
        return out[:limit]

    def category_trend(
        self,
        category_id: int,
        *,
        end: date,
        months_back: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        spread_durables: bool = False,
    ) -> list[dict[str, object]]:
        end_month = month_start(end.year, end.month)
        start_month = add_months(end_month, -(months_back - 1))
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.category_id == category_id,
                Transaction.date.between(start_month, end),
            )
            .group_by("year", "month")
        )
        stmt = _apply_transaction_tag_scope(
            stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            stmt = stmt.where(~Transaction.durable_purchase.has())

        gross_totals = {
            (int(r.year), int(r.month)): int(r.total or 0)
            for r in self.session.execute(stmt)
        }
        if spread_durables:
            for txn, day, share in self.durable_spread(
                start_month,
                end,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            ):
                if txn.category_id == category_id:
                    key = (day.year, day.month)
                    gross_totals[key] = gross_totals.get(key, 0) + share

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "total"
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
                ExpenseTxn.category_id == category_id,
                ExpenseTxn.date.between(start_month, end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month")
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())
        reimb_totals = {
            (int(r.year), int(r.month)): int(r.total or 0)
            for r in self.session.execute(reimb_stmt)
        }

        out: list[dict[str, object]] = []
        for month in months:
            key = (month.year, month.month)
            gross = gross_totals.get(key, 0)
            reimbursed = reimb_totals.get(key, 0)
            net = max(0, gross - reimbursed)
            out.append(
                {
                    "year": month.year,
                    "month": month.month,
                    "label": f"{month.year:04d}-{month.month:02d}",
                    "amount_cents": net,
                }
            )
        return out

    def flow_data(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> FlowData:
        income_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .select_from(Transaction)
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(False),
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name, Category.icon)
            .order_by(func.sum(Transaction.amount_cents).desc(), Category.name.asc())
        )
        income_stmt = _apply_transaction_tag_scope(
            income_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        incomes: list[FlowCategory] = [
            {
                "category_id": int(row.category_id),
                "label": str(row.category_name),
                "icon": row.category_icon,
                "amount_cents": int(row.total or 0),
            }
            for row in self.session.execute(income_stmt)
            if int(row.total or 0) > 0
        ]

        expense_gross_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .select_from(Transaction)
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name, Category.icon)
        )
        expense_gross_stmt = _apply_transaction_tag_scope(
            expense_gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_by_category: dict[int, FlowGrossCategory] = {
            int(row.category_id): {
                "label": str(row.category_name),
                "icon": row.category_icon,
                "gross_cents": int(row.gross or 0),
            }
            for row in self.session.execute(expense_gross_stmt)
        }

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
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimbursed_by_category = {
            int(row.category_id): int(row.reimbursed or 0)
            for row in self.session.execute(reimb_stmt)
        }

        expenses: list[FlowCategory] = []
        for category_id, row in gross_by_category.items():
            net_amount = max(
                0,
                int(row["gross_cents"])
                - int(reimbursed_by_category.get(category_id, 0)),
            )
            if net_amount <= 0:
                continue
            expenses.append(
                {
                    "category_id": category_id,
                    "label": str(row["label"]),
                    "icon": row["icon"],
                    "amount_cents": net_amount,
                }
            )
        expenses.sort(key=lambda item: int(item["amount_cents"]), reverse=True)

        total_income = sum(int(row["amount_cents"]) for row in incomes)
        total_expense = sum(int(row["amount_cents"]) for row in expenses)
        if total_income <= 0 and total_expense <= 0:
            return {"nodes": [], "links": []}

        nodes: list[FlowNode] = []
        links: list[FlowLink] = []

        source_nodes: list[FlowNode] = [
            {
                "id": f"income:{int(row['category_id'])}",
                "label": row["label"],
                "type": "income",
                "amount_cents": int(row["amount_cents"]),
                "category_id": int(row["category_id"]),
            }
            for row in incomes
        ]
        expense_nodes: list[FlowNode] = [
            {
                "id": f"expense:{int(row['category_id'])}",
                "label": row["label"],
                "type": "expense",
                "amount_cents": int(row["amount_cents"]),
                "category_id": int(row["category_id"]),
            }
            for row in expenses
        ]

        sink_nodes: list[FlowNode]
        if total_income <= 0 and total_expense > 0:
            source_nodes = [
                {
                    "id": "deficit",
                    "label": translate("Deficit / drawn from savings"),
                    "type": "deficit",
                    "amount_cents": total_expense,
                    "category_id": None,
                }
            ]
            sink_nodes = [*expense_nodes]
        elif total_income > 0 and total_expense <= 0:
            sink_nodes = [
                {
                    "id": "savings",
                    "label": translate("Net savings"),
                    "type": "savings",
                    "amount_cents": total_income,
                    "category_id": None,
                }
            ]
        elif total_income >= total_expense:
            savings_amount = total_income - total_expense
            sink_nodes = [*expense_nodes]
            if savings_amount > 0:
                sink_nodes.append(
                    {
                        "id": "savings",
                        "label": translate("Net savings"),
                        "type": "savings",
                        "amount_cents": savings_amount,
                        "category_id": None,
                    }
                )
        else:
            deficit_amount = total_expense - total_income
            source_nodes.append(
                {
                    "id": "deficit",
                    "label": translate("Deficit / drawn from savings"),
                    "type": "deficit",
                    "amount_cents": deficit_amount,
                    "category_id": None,
                }
            )
            sink_nodes = [*expense_nodes]

        nodes.extend(source_nodes)
        nodes.extend(sink_nodes)

        sink_amounts = [int(node["amount_cents"]) for node in sink_nodes]
        sink_ids = [str(node["id"]) for node in sink_nodes]
        sink_total = sum(sink_amounts)
        if sink_total <= 0:
            return {"nodes": [], "links": []}

        for source in source_nodes:
            source_amount = int(source["amount_cents"])
            raw_shares = [
                source_amount * amount / sink_total for amount in sink_amounts
            ]
            floored = [int(value) for value in raw_shares]
            remainder = source_amount - sum(floored)
            ranked_remainders = sorted(
                range(len(raw_shares)),
                key=lambda idx: raw_shares[idx] - floored[idx],
                reverse=True,
            )
            for idx in ranked_remainders[:remainder]:
                floored[idx] += 1

            for sink_index, amount in enumerate(floored):
                if amount <= 0:
                    continue
                links.append(
                    {
                        "from": str(source["id"]),
                        "to": sink_ids[sink_index],
                        "amount_cents": amount,
                    }
                )

        return {"nodes": nodes, "links": links}

    def expense_category_deltas(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        limit: int = 8,
        spread_durables: bool = False,
    ) -> dict[str, list[CategoryDelta]]:
        current, prev = comparison_windows(period, local_today())

        def totals_for(p: Period) -> dict[int, int]:
            gross_stmt = (
                select(
                    Transaction.category_id,
                    func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
                )
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                    Transaction.date.between(p.start, p.end),
                )
                .group_by(Transaction.category_id)
            )
            gross_stmt = _apply_transaction_tag_scope(
                gross_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            if spread_durables:
                gross_stmt = gross_stmt.where(~Transaction.durable_purchase.has())
            gross = {
                int(r.category_id): int(r.total or 0)
                for r in self.session.execute(gross_stmt)
            }
            if spread_durables:
                for txn, _, share in self.durable_spread(
                    p.start,
                    p.end,
                    tag_ids=tag_ids,
                    excluded_tag_ids=excluded_tag_ids,
                ):
                    gross[txn.category_id] = gross.get(txn.category_id, 0) + share

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimb_stmt = (
                select(
                    ExpenseTxn.category_id.label("category_id"),
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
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
                    ExpenseTxn.date.between(p.start, p.end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
                .group_by(ExpenseTxn.category_id)
            )
            reimb_stmt = _apply_transaction_tag_scope(
                reimb_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            if spread_durables:
                reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())
            reimb = {
                int(r.category_id): int(r.total or 0)
                for r in self.session.execute(reimb_stmt)
            }

            net: dict[int, int] = {}
            for cid, gross_amount in gross.items():
                net[cid] = max(0, gross_amount - reimb.get(cid, 0))
            return net

        cur_totals = totals_for(current)
        prev_totals = totals_for(prev)

        all_category_ids = set(cur_totals.keys()) | set(prev_totals.keys())
        if not all_category_ids:
            return {"increases": [], "decreases": []}

        categories = self.session.scalars(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.id.in_(list(all_category_ids)),
            )
        ).all()
        names = {c.id: c.name for c in categories}

        deltas: list[CategoryDelta] = []
        for cid in all_category_ids:
            cur = cur_totals.get(cid, 0)
            prev_amount = prev_totals.get(cid, 0)
            delta = cur - prev_amount
            deltas.append(
                {
                    "category_id": cid,
                    "category_name": names.get(cid, "Unknown"),
                    "current_cents": cur,
                    "previous_cents": prev_amount,
                    "delta_cents": delta,
                }
            )

        increases = sorted(deltas, key=lambda r: r["delta_cents"], reverse=True)[:limit]
        decreases = sorted(deltas, key=lambda r: r["delta_cents"])[:limit]
        return {"increases": increases, "decreases": decreases}

    def grouped_amounts(
        self,
        kind: TransactionType,
        start: date,
        end: date,
        dims,
        *,
        by_tag: bool = False,
        recurring: Optional[bool] = None,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        exclude_durables: bool = False,
    ) -> dict[tuple, int]:
        def scoped(stmt, txn):
            stmt = stmt.where(
                txn.user_id == self.user_id,
                txn.deleted_at.is_(None),
                txn.type == kind,
                txn.date.between(start, end),
            )
            if recurring is not None:
                stmt = stmt.where(
                    txn.origin_rule_id.is_not(None)
                    if recurring
                    else txn.origin_rule_id.is_(None)
                )
            if exclude_durables:
                stmt = stmt.where(~txn.durable_purchase.has())
            return _apply_transaction_tag_scope(
                stmt, txn, tag_ids=tag_ids, excluded_tag_ids=excluded_tag_ids
            )

        columns = dims(Transaction)
        gross_stmt = select(*columns, func.sum(Transaction.amount_cents)).select_from(
            Transaction
        )
        if by_tag:
            gross_stmt = gross_stmt.join(
                transaction_tags, transaction_tags.c.transaction_id == Transaction.id
            )
        gross_stmt = scoped(gross_stmt, Transaction).group_by(*columns)
        if kind == TransactionType.income:
            gross_stmt = gross_stmt.where(Transaction.is_reimbursement.is_(False))
        gross = {
            tuple(row[:-1]): int(row[-1] or 0)
            for row in self.session.execute(gross_stmt)
        }
        if kind == TransactionType.income:
            return gross

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        expense_columns = dims(ExpenseTxn)
        reimbursed_stmt = (
            select(*expense_columns, func.sum(ReimbursementAllocation.amount_cents))
            .select_from(ReimbursementAllocation)
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
        )
        if by_tag:
            reimbursed_stmt = reimbursed_stmt.join(
                transaction_tags, transaction_tags.c.transaction_id == ExpenseTxn.id
            )
        reimbursed_stmt = (
            scoped(reimbursed_stmt, ExpenseTxn)
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(*expense_columns)
        )
        reimbursed = {
            tuple(row[:-1]): int(row[-1] or 0)
            for row in self.session.execute(reimbursed_stmt)
        }
        return {
            key: max(0, amount - reimbursed.get(key, 0))
            for key, amount in gross.items()
        }

    @staticmethod
    def _month_column(txn):
        return func.strftime(literal_column("'%Y-%m'"), txn.date)

    @staticmethod
    def grid_months(today: date) -> list[date]:
        current = month_start(today.year, today.month)
        return [add_months(current, offset) for offset in range(-12, 1)]

    def month_grid(
        self, kind: str, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        months = self.grid_months(today)
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        start, end = months[0], month_end(today.year, today.month)
        spread = spread_durables and kind != "income"
        shares = self.durable_spread(start, end) if spread else []
        if kind == "tag":
            amounts = self.grouped_amounts(
                TransactionType.expense,
                start,
                end,
                lambda txn: [self._month_column(txn), transaction_tags.c.tag_id],
                by_tag=True,
                exclude_durables=spread,
            )
            for txn, day, share in shares:
                for tag in txn.tags:
                    key = (f"{day:%Y-%m}", tag.id)
                    amounts[key] = amounts.get(key, 0) + share
            tags = self.session.scalars(
                select(Tag)
                .where(
                    Tag.user_id == self.user_id,
                    Tag.is_hidden_from_filters.is_(False),
                )
                .order_by(Tag.name)
            ).all()
            entities = [(tag.id, tag.name, None, tag.archived_at) for tag in tags]
        else:
            category_type = TransactionType(kind)
            amounts = self.grouped_amounts(
                category_type,
                start,
                end,
                lambda txn: [self._month_column(txn), txn.category_id],
                exclude_durables=spread,
            )
            for txn, day, share in shares:
                key = (f"{day:%Y-%m}", txn.category_id)
                amounts[key] = amounts.get(key, 0) + share
            categories = self.session.scalars(
                select(Category)
                .where(
                    Category.user_id == self.user_id,
                    Category.type == category_type,
                )
                .order_by(Category.name)
            ).all()
            entities = [
                (category.id, category.name, category.icon, category.archived_at)
                for category in categories
            ]
        rows: list[GroupedAmountRow] = []
        for entity_id, name, icon, archived_at in entities:
            values = [amounts.get((label, entity_id), 0) for label in labels]
            if archived_at is not None and not any(values):
                continue
            rows.append(
                {"id": entity_id, "name": name, "icon": icon, "values_cents": values}
            )
        rows.sort(key=lambda row: (-sum(row["values_cents"]), row["name"]))
        return {"months": labels, "current_month": labels[-1], "rows": rows}

    def recurring_split(
        self, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        months = self.grid_months(today)
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        start, end = months[0], month_end(today.year, today.month)
        amounts = self.grouped_amounts(
            TransactionType.expense,
            start,
            end,
            lambda txn: [self._month_column(txn), txn.origin_rule_id.is_not(None)],
            exclude_durables=spread_durables,
        )
        for txn, day, share in (
            self.durable_spread(start, end) if spread_durables else []
        ):
            key = (f"{day:%Y-%m}", txn.origin_rule_id is not None)
            amounts[key] = amounts.get(key, 0) + share
        return {
            "months": labels,
            "current_month": labels[-1],
            "rows": [
                {
                    "month": label,
                    "recurring_cents": amounts.get((label, True), 0),
                    "other_cents": amounts.get((label, False), 0),
                }
                for label in labels
            ],
        }

    def day_calendar(
        self, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        start = today - timedelta(days=53 * 7 - 1)
        amounts = self.grouped_amounts(
            TransactionType.expense,
            start,
            today,
            lambda txn: [txn.date],
            recurring=False,
            exclude_durables=spread_durables,
        )
        for txn, day, share in (
            self.durable_spread(start, today) if spread_durables else []
        ):
            if txn.origin_rule_id is None:
                amounts[(day,)] = amounts.get((day,), 0) + share
        weekday_totals = [0] * 7
        weekday_counts = [0] * 7
        for offset in range((today - start).days + 1):
            weekday_counts[(start + timedelta(days=offset)).weekday()] += 1
        for (day,), amount in amounts.items():
            weekday_totals[day.weekday()] += amount
        total = sum(weekday_totals)
        return {
            "start": start,
            "end": today,
            "days": [
                {"date": day, "amount_cents": amount}
                for (day,), amount in sorted(amounts.items())
                if amount > 0
            ],
            "weekday_avg_cents": [
                round(weekday_totals[index] / weekday_counts[index])
                for index in range(7)
            ],
            "weekend_share": (
                (weekday_totals[5] + weekday_totals[6]) / total if total else 0.0
            ),
        }
