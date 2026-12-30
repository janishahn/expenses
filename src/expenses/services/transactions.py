import json
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from sqlalchemy import and_, case, delete, false, func, select
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from expenses.core.app_logging import log_event
from expenses.core.clock import utc_now
from expenses.core.localization import translate
from expenses.core.periods import Period
from expenses.db.models import (
    Category,
    DurablePurchase,
    ReceiptAttachment,
    ReimbursementAllocation,
    Tag,
    Transaction,
    TransactionClassificationEvent,
    TransactionType,
    transaction_tags,
)
from expenses.db.session import affected_rows
from expenses.schemas.transactions import TransactionIn
from expenses.services.attachments import ReceiptAttachmentService
from expenses.services.auto_categorization import apply_prediction
from expenses.services.categories import CategoryService
from expenses.services.common import (
    _apply_transaction_tag_scope,
    get_current_user_id,
    logger,
)
from expenses.services.metrics import MetricsService
from expenses.services.reimbursements import ReimbursementService
from expenses.services.rollups import (
    recompute_monthly_rollup,
    recompute_monthly_rollup_for_date,
)
from expenses.services.rules import RuleService
from expenses.services.tags import TagService


@dataclass
class TransactionFilters:
    type: Optional[TransactionType] = None
    category_id: Optional[int] = None
    matched_category_ids: Optional[list[int]] = None
    query: Optional[str] = None
    tag_id: Optional[int] = None
    tag_ids: tuple[int, ...] = ()
    excluded_tag_ids: tuple[int, ...] = ()

    @property
    def included_tag_ids(self) -> tuple[int, ...]:
        return self.tag_ids or ((self.tag_id,) if self.tag_id else ())


def _tag_names_json(tags: list[Tag]) -> str:
    return json.dumps(
        sorted(tag.name for tag in tags),
        ensure_ascii=False,
        separators=(",", ":"),
    )


class TransactionConflict(ValueError):
    pass


class TransactionService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def has_any(self) -> bool:
        stmt = (
            select(Transaction.id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
            .limit(1)
        )
        return self.session.scalar(stmt) is not None

    def create(
        self,
        data: TransactionIn,
        *,
        source: str = "user",
        commit: bool = True,
        auto_classify: bool = True,
    ) -> Transaction:
        if data.is_reimbursement and data.type != TransactionType.income:
            raise ValueError("Reimbursements must be income transactions")

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != data.type:
                raise ValueError("Category type mismatch")
            category_id = data.category_id
        else:
            category = CategoryService(
                self.session, self.user_id
            ).get_or_create_uncategorized(data.type)
            category_id = category.id

        is_reimbursement = (
            bool(data.is_reimbursement)
            if data.type == TransactionType.income
            else False
        )
        txn = Transaction(
            user_id=self.user_id,
            date=data.date,
            occurred_at=data.occurred_at,
            type=data.type,
            is_reimbursement=is_reimbursement,
            amount_cents=data.amount_cents,
            category_id=category_id,
            title=data.title,
            description=(
                data.description.strip()
                if data.description and data.description.strip()
                else None
            ),
            latitude=data.latitude,
            longitude=data.longitude,
        )
        if data.tags:
            txn.tags = TagService(self.session, self.user_id).resolve_typed(data.tags)

        self.session.add(txn)
        self.session.flush()
        self.session.refresh(txn, ["category", "tags"])
        rule_result = (
            RuleService(self.session, self.user_id).apply_rules(txn)
            if auto_classify
            else {"matched": 0, "applied": 0, "category_set": False}
        )
        self.session.flush()
        auto_categorized = (
            auto_classify
            and not rule_result["category_set"]
            and apply_prediction(self.session, txn)
        )
        self.session.flush()
        self._record_classification_event(
            transaction=txn,
            event_type="created",
            source="auto_category" if auto_categorized else source,
            before_category_id=None,
            after_category_id=txn.category_id,
            before_title=None,
            after_title=txn.title,
            before_tags_json="[]",
            after_tags_json=_tag_names_json(txn.tags),
        )
        recompute_monthly_rollup_for_date(self.session, self.user_id, data.date)
        period = Period("transaction", data.date, data.date)
        metrics = MetricsService(self.session, self.user_id)
        metrics._invalidate_period_cache(period)
        if commit:
            self.session.commit()
            self.session.refresh(txn)
        txn._rule_result = rule_result
        log_event(
            logger,
            logging.INFO,
            "transaction_created",
            transaction_id=txn.id,
            transaction_type=txn.type.value,
            amount_cents=txn.amount_cents,
            category_id=txn.category_id,
            rules_matched=rule_result["matched"],
            rules_applied=rule_result["applied"],
            is_reimbursement=txn.is_reimbursement,
        )
        return txn

    def _record_classification_event(
        self,
        *,
        transaction: Transaction,
        event_type: str,
        source: str,
        before_category_id: int | None,
        after_category_id: int | None,
        before_title: str | None,
        after_title: str | None,
        before_tags_json: str,
        after_tags_json: str,
    ) -> None:
        self.session.add(
            TransactionClassificationEvent(
                user_id=self.user_id,
                transaction_id=transaction.id,
                event_type=event_type,
                source=source,
                before_category_id=before_category_id,
                after_category_id=after_category_id,
                before_title=before_title,
                after_title=after_title,
                before_tags_json=before_tags_json,
                after_tags_json=after_tags_json,
            )
        )

    def get(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction:
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.tags),
                joinedload(Transaction.attachments),
            )
            .where(
                Transaction.user_id == self.user_id, Transaction.id == transaction_id
            )
        )
        if not include_deleted:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        txn = self.session.scalar(stmt)
        if not txn:
            raise ValueError("Transaction not found")
        return txn

    def update(
        self,
        transaction_id: int,
        data: TransactionIn,
        *,
        source: str = "user",
    ) -> Transaction:
        txn = self.get(transaction_id, include_deleted=False)
        if (
            data.expected_updated_at is not None
            and data.expected_updated_at != txn.updated_at
        ):
            raise TransactionConflict(
                "This transaction was changed somewhere else. Check the current version and save again."
            )

        old_date = txn.date
        old_type = txn.type
        old_is_reimbursement = txn.is_reimbursement
        before_category_id = txn.category_id
        before_title = txn.title
        before_tags_json = _tag_names_json(txn.tags)

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != data.type:
                raise ValueError("Category type mismatch")

        reimbursements = ReimbursementService(self.session, self.user_id)
        self._check_type_change(txn, data.type, reimbursements)

        if data.category_id is None:
            category_id = (
                CategoryService(self.session, self.user_id)
                .get_or_create_uncategorized(data.type)
                .id
            )
        else:
            category_id = data.category_id

        self._apply_update_fields(txn, data, category_id, old_type)

        self.session.flush()
        self.session.refresh(txn, ["category", "tags"])
        rule_result = RuleService(self.session, self.user_id).apply_rules(txn)
        self.session.flush()
        after_tags_json = _tag_names_json(txn.tags)
        if (
            before_category_id != txn.category_id
            or before_title != txn.title
            or before_tags_json != after_tags_json
        ):
            self._record_classification_event(
                transaction=txn,
                event_type="updated",
                source=source,
                before_category_id=before_category_id,
                after_category_id=txn.category_id,
                before_title=before_title,
                after_title=txn.title,
                before_tags_json=before_tags_json,
                after_tags_json=after_tags_json,
            )

        allocations_deleted_expense_dates: list[date] = []
        if (
            old_type == TransactionType.income
            and old_is_reimbursement
            and txn.type == TransactionType.income
            and not txn.is_reimbursement
        ):
            allocations_deleted_expense_dates = self._delete_reimbursement_allocations(
                txn
            )

        self._check_reimbursement_totals(
            txn, old_type, old_is_reimbursement, reimbursements
        )

        self.session.flush()

        months_to_recompute: set[tuple[int, int]] = {
            (old_date.year, old_date.month),
            (txn.date.year, txn.date.month),
        }
        for d in allocations_deleted_expense_dates:
            months_to_recompute.add((d.year, d.month))
        for y, m in months_to_recompute:
            recompute_monthly_rollup(self.session, self.user_id, y, m)

        metrics = MetricsService(self.session, self.user_id)
        metrics._invalidate_period_cache(Period("transaction", old_date, old_date))
        metrics._invalidate_period_cache(Period("transaction", data.date, data.date))

        saved_updated_at = txn.updated_at
        self.session.commit()
        self.session.refresh(txn)
        txn._rule_result = rule_result
        txn._saved_updated_at = saved_updated_at
        log_event(
            logger,
            logging.INFO,
            "transaction_updated",
            transaction_id=txn.id,
            transaction_type=txn.type.value,
            amount_cents=txn.amount_cents,
            category_id=txn.category_id,
            rules_matched=rule_result["matched"],
            rules_applied=rule_result["applied"],
            is_reimbursement=txn.is_reimbursement,
        )
        return txn

    @staticmethod
    def _check_type_change(
        txn: Transaction,
        new_type: TransactionType,
        reimbursements: ReimbursementService,
    ) -> None:
        if txn.type == TransactionType.expense and new_type == TransactionType.income:
            if reimbursements.reimbursed_total_for_expense(txn.id):
                raise ValueError(
                    "Cannot convert reimbursed expense to income; remove allocations first"
                )

        if txn.type == TransactionType.income and new_type == TransactionType.expense:
            if reimbursements.allocated_total_for_reimbursement(txn.id):
                raise ValueError(
                    "Cannot convert reimbursement income to expense; remove allocations first"
                )

    def _apply_update_fields(
        self,
        txn: Transaction,
        data: TransactionIn,
        category_id: int,
        old_type: TransactionType,
    ) -> None:
        before_category_id = txn.category_id
        txn.date = data.date
        txn.occurred_at = data.occurred_at
        txn.type = data.type
        txn.amount_cents = data.amount_cents
        txn.category_id = category_id
        if category_id != before_category_id:
            txn.auto_category_confidence = None
        txn.title = data.title
        txn.description = (
            data.description.strip()
            if data.description and data.description.strip()
            else None
        )
        if "latitude" in data.model_fields_set or "longitude" in data.model_fields_set:
            txn.latitude = data.latitude
            txn.longitude = data.longitude
        if txn.type == TransactionType.income and data.is_reimbursement is not None:
            txn.is_reimbursement = bool(data.is_reimbursement)
        if txn.type == TransactionType.expense:
            txn.is_reimbursement = False
        if old_type == TransactionType.expense and txn.type != TransactionType.expense:
            self.session.execute(
                delete(DurablePurchase).where(
                    DurablePurchase.user_id == self.user_id,
                    DurablePurchase.transaction_id == txn.id,
                )
            )

        if data.tags is not None:
            txn.tags = TagService(self.session, self.user_id).resolve_typed(
                data.tags, attached=txn.tags
            )
        txn.updated_at = utc_now()

    def _delete_reimbursement_allocations(self, txn: Transaction) -> list[date]:
        expense_dates = [
            row[0]
            for row in self.session.execute(
                select(Transaction.date)
                .join(
                    ReimbursementAllocation,
                    ReimbursementAllocation.expense_transaction_id == Transaction.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                )
            ).all()
        ]
        self.session.execute(
            delete(ReimbursementAllocation).where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.reimbursement_transaction_id == txn.id,
            )
        )
        return expense_dates

    @staticmethod
    def _check_reimbursement_totals(
        txn: Transaction,
        old_type: TransactionType,
        old_is_reimbursement: bool,
        reimbursements: ReimbursementService,
    ) -> None:
        if txn.type == TransactionType.expense:
            reimbursed_total = reimbursements.reimbursed_total_for_expense(txn.id)
            if txn.amount_cents < reimbursed_total:
                raise ValueError("Expense amount cannot be less than reimbursed total")

        if txn.type == TransactionType.income and txn.is_reimbursement:
            allocated_total = reimbursements.allocated_total_for_reimbursement(txn.id)
            if txn.amount_cents < allocated_total:
                raise ValueError(
                    "Reimbursement amount cannot be less than allocated total"
                )

        if old_type != txn.type or old_is_reimbursement != txn.is_reimbursement:
            overrun = reimbursements.allocation_overrun([txn.id])
            if overrun:
                raise ValueError(overrun)

    def hydrate_reimbursement_totals(self, transactions: Sequence[Transaction]) -> None:
        if not transactions:
            return
        expense_ids = [
            txn.id for txn in transactions if txn.type == TransactionType.expense
        ]
        reimbursed_by_expense = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses(expense_ids)
        for txn in transactions:
            gross = int(txn.amount_cents)
            setattr(txn, "gross_amount_cents", gross)
            if txn.type == TransactionType.expense:
                reimbursed = int(reimbursed_by_expense.get(txn.id, 0))
                setattr(txn, "reimbursed_total_cents", reimbursed)
                setattr(txn, "net_amount_cents", max(0, gross - reimbursed))
            else:
                setattr(txn, "reimbursed_total_cents", 0)
                setattr(txn, "net_amount_cents", gross)

    def list_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
        limit: int = 50,
        offset: int = 0,
        order_by_amount: bool = False,
        *,
        include_attachments: bool = False,
    ) -> list[Transaction]:
        stmt = self._build_period_query(
            period,
            filters,
            include_deleted=False,
            order_desc=True,
            order_by_amount=order_by_amount,
        ).options(selectinload(Transaction.tags))
        if include_attachments:
            stmt = stmt.options(
                selectinload(
                    Transaction.attachments.and_(
                        ReceiptAttachment.user_id == self.user_id
                    )
                ).load_only(ReceiptAttachment.id)
            )
        stmt = stmt.offset(offset).limit(limit)
        transactions = list(self.session.scalars(stmt))
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def page_for_period(
        self, period: Period, filters: TransactionFilters, *, limit: int, offset: int
    ) -> tuple[list[Transaction], bool, int]:
        items = self.list_for_period(
            period, filters, limit=limit + 1, offset=offset, include_attachments=True
        )
        has_more = len(items) > limit
        if has_more or (offset and not items):
            total = self.count_for_period(period, filters)
        else:
            total = offset + len(items)
        return items[:limit], has_more, total

    def iter_for_export(
        self, period: Period, filters: TransactionFilters
    ) -> Iterator[Transaction]:
        stmt = self._build_period_query(
            period,
            filters,
            include_deleted=False,
            order_desc=False,
        )
        return iter(self.session.scalars(stmt.execution_options(yield_per=500)))

    def list_deleted_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Transaction]:
        stmt = self._build_period_query(
            period,
            filters,
            include_deleted=True,
            order_desc=True,
        ).options(selectinload(Transaction.tags))
        transactions = list(self.session.scalars(stmt.offset(offset).limit(limit)))
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def recent(self, limit: int = 10) -> list[Transaction]:
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category), joinedload(Transaction.tags))
            .where(
                Transaction.user_id == self.user_id, Transaction.deleted_at.is_(None)
            )
            .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
            .limit(limit)
        )
        transactions = list(self.session.scalars(stmt).unique().all())
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def soft_delete(self, transaction_id: int, *, commit: bool = True) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.deleted_at is not None:
            return
        self._set_deleted_at([txn], utc_now(), commit=commit)

    def restore(self, transaction_id: int, *, commit: bool = True) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.deleted_at is None:
            return
        self._require_allocations_fit([txn])
        self._set_deleted_at([txn], None, commit=commit)

    def _require_allocations_fit(self, transactions: list[Transaction]) -> None:
        ids = [txn.id for txn in transactions]
        overrun = ReimbursementService(self.session, self.user_id).allocation_overrun(
            ids, restoring_ids=ids
        )
        if overrun:
            raise TransactionConflict(
                translate("Can't restore. {overrun}", overrun=overrun)
            )

    def _set_deleted_at(
        self,
        transactions: list[Transaction],
        deleted_at: datetime | None,
        *,
        commit: bool,
    ) -> None:
        for txn in transactions:
            txn.deleted_at = deleted_at
        self.session.flush()
        months_to_recompute: set[tuple[int, int]] = set()
        for txn in transactions:
            months_to_recompute.add((txn.date.year, txn.date.month))
            if txn.type == TransactionType.income and txn.is_reimbursement:
                expense_dates = self.session.execute(
                    select(Transaction.date)
                    .join(
                        ReimbursementAllocation,
                        ReimbursementAllocation.expense_transaction_id
                        == Transaction.id,
                    )
                    .where(
                        ReimbursementAllocation.user_id == self.user_id,
                        ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                    )
                ).all()
                for row in expense_dates:
                    d = row[0]
                    months_to_recompute.add((d.year, d.month))
        for y, m in months_to_recompute:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        metrics = MetricsService(self.session, self.user_id)
        for txn in transactions:
            metrics._invalidate_period_cache(Period("transaction", txn.date, txn.date))
        if commit:
            self.session.commit()
        for txn in transactions:
            log_event(
                logger,
                logging.INFO,
                "transaction_restored"
                if deleted_at is None
                else "transaction_soft_deleted",
                transaction_id=txn.id,
                transaction_type=txn.type.value,
            )

    def permanent_delete(self, transaction_id: int) -> tuple[int, int]:
        deleted_transaction_id = self.session.execute(
            select(Transaction.id).where(
                Transaction.user_id == self.user_id,
                Transaction.id == transaction_id,
                Transaction.deleted_at.isnot(None),
            )
        ).scalar_one_or_none()
        if deleted_transaction_id is None:
            raise ValueError("Deleted transaction not found")
        return self._delete_deleted_transactions([deleted_transaction_id])

    def purge_deleted_before(self, cutoff_date: datetime) -> tuple[int, int]:
        transaction_ids = [
            int(row.id)
            for row in self.session.execute(
                select(Transaction.id).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                    Transaction.deleted_at < cutoff_date,
                )
            )
        ]
        if not transaction_ids:
            return 0, 0
        return self._delete_deleted_transactions(transaction_ids)

    def _delete_deleted_transactions(
        self, transaction_ids: list[int]
    ) -> tuple[int, int]:
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(transaction_ids)
            )
        )
        deleted_attachments = ReceiptAttachmentService(
            self.session, self.user_id
        ).purge_for_transaction_ids(transaction_ids)
        result = self.session.execute(
            delete(Transaction).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.isnot(None),
                Transaction.id.in_(transaction_ids),
            )
        )
        self.session.commit()
        return affected_rows(result), deleted_attachments

    def soft_delete_many(self, transaction_ids: list[int]) -> int:
        active = list(
            self.session.scalars(
                select(Transaction).where(
                    Transaction.user_id == self.user_id,
                    Transaction.id.in_(transaction_ids),
                    Transaction.deleted_at.is_(None),
                )
            )
        )
        if active:
            self._set_deleted_at(active, utc_now(), commit=True)
        return len(active)

    def restore_many(self, transaction_ids: list[int]) -> int:
        trashed = list(
            self.session.scalars(
                select(Transaction).where(
                    Transaction.user_id == self.user_id,
                    Transaction.id.in_(transaction_ids),
                    Transaction.deleted_at.isnot(None),
                )
            )
        )
        if trashed:
            self._require_allocations_fit(trashed)
            self._set_deleted_at(trashed, None, commit=True)
        return len(trashed)

    def permanent_delete_many(self, transaction_ids: list[int]) -> tuple[int, int]:
        trashed_ids = self.session.scalars(
            select(Transaction.id).where(
                Transaction.user_id == self.user_id,
                Transaction.id.in_(transaction_ids),
                Transaction.deleted_at.isnot(None),
            )
        ).all()
        if not trashed_ids:
            return 0, 0
        return self._delete_deleted_transactions(list(trashed_ids))

    def count_deleted(self) -> int:
        return int(
            self.session.scalar(
                select(func.count(Transaction.id)).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                )
            )
            or 0
        )

    def count_deleted_before(self, cutoff_date: datetime) -> int:
        return int(
            self.session.scalar(
                select(func.count(Transaction.id)).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                    Transaction.deleted_at < cutoff_date,
                )
            )
            or 0
        )

    def title_suggestions(
        self, query: str, type: TransactionType, limit: int = 3
    ) -> list[tuple[str, int]]:
        words = " ".join(query.casefold().split())
        if not words:
            return []
        newest_first = (Transaction.occurred_at.desc(), Transaction.id.desc())
        per_title = (
            select(
                Transaction.title,
                Transaction.category_id,
                Transaction.occurred_at,
                Transaction.id,
                func.count().over(partition_by=Transaction.title).label("uses"),
                func.row_number()
                .over(partition_by=Transaction.title, order_by=newest_first)
                .label("position"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == type,
                Transaction.title.isnot(None),
            )
            .subquery()
        )
        rows = self.session.execute(
            select(
                per_title.c.title,
                per_title.c.category_id,
                per_title.c.uses,
                per_title.c.occurred_at,
                per_title.c.id,
            ).where(per_title.c.position == 1)
        )
        found: dict[str, tuple[int, tuple[datetime, int], str, int]] = {}
        for title, category_id, uses, occurred_at, transaction_id in rows:
            folded = " ".join(title.casefold().split())
            if f" {words}" not in f" {folded}":
                continue
            total, newest, shown, category = found.get(
                folded, (0, (datetime.min, 0), title, category_id)
            )
            latest = (occurred_at, transaction_id)
            if latest >= newest:
                newest, shown, category = latest, title, category_id
            found[folded] = (total + uses, newest, shown, category)
        ranked = sorted(
            found.items(),
            key=lambda entry: (entry[0].startswith(words), *entry[1][:2]),
            reverse=True,
        )
        return [(title, category) for _, (_, _, title, category) in ranked[:limit]]

    def deleted(self, limit: int = 200, offset: int = 0) -> list[Transaction]:
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(
                Transaction.user_id == self.user_id, Transaction.deleted_at.isnot(None)
            )
            .order_by(Transaction.deleted_at.desc(), Transaction.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def _build_period_query(
        self,
        period: Period,
        filters: TransactionFilters,
        *,
        include_deleted: bool,
        order_desc: bool,
        order_by_amount: bool = False,
    ):
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(Transaction.user_id == self.user_id)
        )
        if include_deleted:
            stmt = stmt.where(Transaction.deleted_at.isnot(None))
        else:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        if order_by_amount:
            stmt = stmt.order_by(Transaction.amount_cents.desc(), Transaction.id.desc())
        elif order_desc:
            stmt = stmt.order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        else:
            stmt = stmt.order_by(Transaction.occurred_at.asc(), Transaction.id.asc())
        if period.slug == "all":
            lower_bound = Transaction.date >= period.start
            if (
                not filters.category_id
                and filters.matched_category_ids is None
                and self.session.get_bind().dialect.name == "sqlite"
            ):
                stmt = stmt.where(func.likely(lower_bound))
            else:
                stmt = stmt.where(lower_bound)
        else:
            stmt = stmt.where(Transaction.date.between(period.start, period.end))
        return self._apply_filters(stmt, filters)

    def _apply_filters(self, stmt, filters: TransactionFilters):
        if filters.type:
            stmt = stmt.where(Transaction.type == filters.type)
        if filters.category_id:
            stmt = stmt.where(Transaction.category_id == filters.category_id)
        if filters.matched_category_ids is not None:
            if not filters.matched_category_ids:
                return stmt.where(false())
            stmt = stmt.where(Transaction.category_id.in_(filters.matched_category_ids))
        stmt = _apply_transaction_tag_scope(
            stmt,
            Transaction,
            tag_ids=list(filters.included_tag_ids),
            excluded_tag_ids=filters.excluded_tag_ids,
        )
        if filters.query:
            query = " ".join(filters.query.casefold().split())
            if query:
                stmt = stmt.where(
                    func.expenses_fuzzy_text_match(
                        query,
                        Transaction.title,
                        Transaction.description,
                    )
                    == 1
                )
        return stmt

    def count_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
    ) -> int:
        stmt = select(func.count(Transaction.id)).where(
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
        )
        if period.slug == "all":
            stmt = stmt.where(Transaction.date >= period.start)
        else:
            stmt = stmt.where(Transaction.date.between(period.start, period.end))
        stmt = self._apply_filters(stmt, filters)
        return int(self.session.execute(stmt).scalar_one() or 0)

    def summary_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
    ) -> dict[str, int]:
        period_condition = (
            Transaction.date >= period.start
            if period.slug == "all"
            else Transaction.date.between(period.start, period.end)
        )
        ReimbursementTxn = aliased(Transaction)
        reimbursed_by_expense = (
            select(
                ReimbursementAllocation.expense_transaction_id.label("expense_id"),
                func.sum(ReimbursementAllocation.amount_cents).label(
                    "reimbursed_cents"
                ),
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ReimbursementAllocation.expense_transaction_id)
            .subquery()
        )
        summary_stmt = (
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(
                                    Transaction.type == TransactionType.income,
                                    Transaction.is_reimbursement.is_(False),
                                ),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income_cents"),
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
                ).label("expense_gross_cents"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                func.coalesce(
                                    reimbursed_by_expense.c.reimbursed_cents, 0
                                ),
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("reimbursed_cents"),
                func.count(Transaction.id).label("count"),
            )
            .outerjoin(
                reimbursed_by_expense,
                reimbursed_by_expense.c.expense_id == Transaction.id,
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                period_condition,
            )
        )
        summary_stmt = self._apply_filters(summary_stmt, filters)
        summary = self.session.execute(summary_stmt).one()
        income = int(summary.income_cents or 0)
        expense_gross = int(summary.expense_gross_cents or 0)
        reimbursed = int(summary.reimbursed_cents or 0)
        expenses = max(0, expense_gross - reimbursed)
        return {
            "income_cents": income,
            "expense_cents": expenses,
            "net_cents": income - expenses,
            "count": int(summary._mapping["count"] or 0),
        }
