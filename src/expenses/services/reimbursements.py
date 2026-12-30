from datetime import date
from typing import Optional, TypedDict

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from expenses.core.localization import translate
from expenses.db.models import (
    Category,
    ReimbursementAllocation,
    Transaction,
    TransactionType,
)
from expenses.services.categories import CategoryService
from expenses.services.common import get_current_user_id
from expenses.services.rollups import (
    recompute_monthly_rollup,
    recompute_monthly_rollup_for_date,
)


class ReimbursableExpense(TypedDict):
    expense: Transaction
    reimbursed_total_cents: int
    remaining_unreimbursed_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class OpenReimbursement(TypedDict):
    reimbursement: Transaction
    remaining_to_allocate_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class OpenReimbursements(TypedDict):
    remaining_unreimbursed_cents: int
    results: list[OpenReimbursement]


class ReimbursementService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def set_reimbursement(
        self, transaction_id: int, is_reimbursement: bool, *, commit: bool = True
    ) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.type != TransactionType.income:
            raise ValueError("Only income transactions can be reimbursements")
        if txn.is_reimbursement == is_reimbursement:
            return

        affected_expense_months = {
            (d.year, d.month) for d in self.allocated_expense_dates(txn.id)
        }
        if not is_reimbursement:
            self.session.execute(
                delete(ReimbursementAllocation).where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                )
            )

        txn.is_reimbursement = is_reimbursement
        self.session.flush()

        recompute_monthly_rollup_for_date(self.session, self.user_id, txn.date)
        for y, m in affected_expense_months:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        if commit:
            self.session.commit()

    def allocated_expense_dates(self, reimbursement_transaction_id: int) -> list[date]:
        return list(
            self.session.scalars(
                select(Transaction.date)
                .join(
                    ReimbursementAllocation,
                    ReimbursementAllocation.expense_transaction_id == Transaction.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                )
            )
        )

    def allocated_total_for_reimbursement(
        self, reimbursement_transaction_id: int
    ) -> int:
        expense = aliased(Transaction)
        return int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    expense,
                    ReimbursementAllocation.expense_transaction_id == expense.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    expense.user_id == self.user_id,
                    expense.deleted_at.is_(None),
                    expense.type == TransactionType.expense,
                )
            ).scalar_one()
            or 0
        )

    def reimbursed_total_for_expense(self, expense_transaction_id: int) -> int:
        active_reimb = aliased(Transaction)
        return int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    active_reimb,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == active_reimb.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id
                    == expense_transaction_id,
                    active_reimb.deleted_at.is_(None),
                    active_reimb.type == TransactionType.income,
                    active_reimb.is_reimbursement.is_(True),
                )
            ).scalar_one()
            or 0
        )

    def allocation_overrun(
        self, transaction_ids: list[int], *, restoring_ids: list[int] | None = None
    ) -> str | None:
        restoring = restoring_ids or []
        expense = aliased(Transaction)
        reimbursement = aliased(Transaction)
        reimbursement_id = ReimbursementAllocation.reimbursement_transaction_id
        expense_id = ReimbursementAllocation.expense_transaction_id
        counting = (
            select(reimbursement_id, expense_id, ReimbursementAllocation.amount_cents)
            .join(expense, expense_id == expense.id)
            .join(reimbursement, reimbursement_id == reimbursement.id)
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                or_(expense.deleted_at.is_(None), expense.id.in_(restoring)),
                expense.type == TransactionType.expense,
                or_(
                    reimbursement.deleted_at.is_(None),
                    reimbursement.id.in_(restoring),
                ),
                reimbursement.type == TransactionType.income,
                reimbursement.is_reimbursement.is_(True),
            )
        )
        touched = self.session.execute(
            counting.where(
                or_(
                    reimbursement_id.in_(transaction_ids),
                    expense_id.in_(transaction_ids),
                )
            )
        ).all()
        reimbursement_ids = {row[0] for row in touched}
        expense_ids = {row[1] for row in touched}
        allocated = dict.fromkeys(reimbursement_ids, 0)
        reimbursed = dict.fromkeys(expense_ids, 0)
        for r_id, e_id, cents in self.session.execute(
            counting.where(
                or_(
                    reimbursement_id.in_(reimbursement_ids),
                    expense_id.in_(expense_ids),
                )
            )
        ):
            if r_id in allocated:
                allocated[r_id] += cents
            if e_id in reimbursed:
                reimbursed[e_id] += cents

        def eur(cents: int) -> str:
            return f"{cents // 100},{cents % 100:02d} €"

        for r_id in sorted(allocated):
            txn = self.session.get(Transaction, r_id)
            assert txn is not None
            if allocated[r_id] > txn.amount_cents:
                return translate(
                    'The reimbursement "{title}" from {date} would have {allocated} allocated but is only {amount}. Remove some of its allocations first.',
                    title=txn.title,
                    date=txn.date.isoformat(),
                    allocated=eur(allocated[r_id]),
                    amount=eur(txn.amount_cents),
                )
        for e_id in sorted(reimbursed):
            txn = self.session.get(Transaction, e_id)
            assert txn is not None
            if reimbursed[e_id] > txn.amount_cents:
                return translate(
                    'The expense "{title}" from {date} would be reimbursed {reimbursed} but is only {amount}. Remove some of its reimbursements or raise its amount first.',
                    title=txn.title,
                    date=txn.date.isoformat(),
                    reimbursed=eur(reimbursed[e_id]),
                    amount=eur(txn.amount_cents),
                )
        return None

    def reimbursed_totals_for_expenses(
        self, expense_transaction_ids: list[int]
    ) -> dict[int, int]:
        if not expense_transaction_ids:
            return {}

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        rows = self.session.execute(
            select(
                ReimbursementAllocation.expense_transaction_id.label("expense_id"),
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
                ReimbursementAllocation.expense_transaction_id.in_(
                    expense_transaction_ids
                ),
                ExpenseTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ReimbursementAllocation.expense_transaction_id)
        ).all()
        return {int(r.expense_id): int(r.total or 0) for r in rows}

    def allocations_for_reimbursement(
        self, reimbursement_transaction_id: int, *, limit: int | None = None
    ) -> list[ReimbursementAllocation]:
        expense = aliased(Transaction)
        stmt = (
            select(ReimbursementAllocation)
            .join(expense, ReimbursementAllocation.expense_transaction_id == expense.id)
            .options(
                joinedload(ReimbursementAllocation.expense_transaction).joinedload(
                    Transaction.category
                )
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.reimbursement_transaction_id
                == reimbursement_transaction_id,
            )
            .order_by(expense.date.desc(), expense.id.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def allocations_for_expense(
        self, expense_transaction_id: int, *, limit: int | None = None
    ) -> list[ReimbursementAllocation]:
        reimb = aliased(Transaction)
        stmt = (
            select(ReimbursementAllocation)
            .join(
                reimb, ReimbursementAllocation.reimbursement_transaction_id == reimb.id
            )
            .options(
                joinedload(
                    ReimbursementAllocation.reimbursement_transaction
                ).joinedload(Transaction.category)
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.expense_transaction_id
                == expense_transaction_id,
            )
            .order_by(reimb.date.desc(), reimb.id.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def upsert_allocation(
        self,
        reimbursement_transaction_id: int,
        expense_transaction_id: int,
        amount_cents: int,
        *,
        commit: bool = True,
    ) -> ReimbursementAllocation:
        if amount_cents <= 0:
            raise ValueError("Allocation amount must be positive")
        reimbursement = self.session.get(Transaction, reimbursement_transaction_id)
        if not reimbursement or reimbursement.user_id != self.user_id:
            raise ValueError("Reimbursement transaction not found")
        if reimbursement.deleted_at is not None:
            raise ValueError("Reimbursement transaction is deleted")
        if (
            reimbursement.type != TransactionType.income
            or not reimbursement.is_reimbursement
        ):
            raise ValueError("Transaction is not marked as a reimbursement")

        expense = self.session.get(Transaction, expense_transaction_id)
        if not expense or expense.user_id != self.user_id:
            raise ValueError("Expense transaction not found")
        if expense.deleted_at is not None:
            raise ValueError("Expense transaction is deleted")
        if expense.type != TransactionType.expense:
            raise ValueError("Allocations can only target expense transactions")

        existing = self.session.scalar(
            select(ReimbursementAllocation).where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.reimbursement_transaction_id
                == reimbursement_transaction_id,
                ReimbursementAllocation.expense_transaction_id
                == expense_transaction_id,
            )
        )

        allocated_other = int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    Transaction,
                    ReimbursementAllocation.expense_transaction_id == Transaction.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    ReimbursementAllocation.expense_transaction_id
                    != expense_transaction_id,
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                )
            ).scalar_one()
            or 0
        )
        if allocated_other + amount_cents > reimbursement.amount_cents:
            raise ValueError("Allocation exceeds reimbursement amount")

        reimbursed_other = self.reimbursed_total_for_expense(expense_transaction_id) - (
            existing.amount_cents if existing else 0
        )
        if reimbursed_other + amount_cents > expense.amount_cents:
            raise ValueError("Allocation exceeds expense amount")

        if existing:
            existing.amount_cents = amount_cents
            allocation = existing
        else:
            allocation = ReimbursementAllocation(
                user_id=self.user_id,
                reimbursement_transaction_id=reimbursement_transaction_id,
                expense_transaction_id=expense_transaction_id,
                amount_cents=amount_cents,
            )
            self.session.add(allocation)

        self.session.flush()
        recompute_monthly_rollup_for_date(self.session, self.user_id, expense.date)
        if commit:
            self.session.commit()
            self.session.refresh(allocation)
        return allocation

    def delete_allocation(self, allocation_id: int) -> None:
        allocation = self.session.get(ReimbursementAllocation, allocation_id)
        if not allocation or allocation.user_id != self.user_id:
            raise ValueError("Allocation not found")
        expense = self.session.get(Transaction, allocation.expense_transaction_id)
        expense_date = expense.date if expense else None
        self.session.delete(allocation)
        self.session.flush()
        if expense_date:
            recompute_monthly_rollup_for_date(self.session, self.user_id, expense_date)
        self.session.commit()

    def search_expenses_for_reimbursement(
        self, reimbursement_transaction_id: int, *, query: str, limit: int = 25
    ) -> list[ReimbursableExpense]:
        reimbursement = self.session.get(Transaction, reimbursement_transaction_id)
        if not reimbursement or reimbursement.user_id != self.user_id:
            raise ValueError("Reimbursement transaction not found")
        if reimbursement.deleted_at is not None:
            raise ValueError("Reimbursement transaction is deleted")
        if (
            reimbursement.type != TransactionType.income
            or not reimbursement.is_reimbursement
        ):
            raise ValueError("Transaction is not marked as a reimbursement")

        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )
        query_clean = query.strip().lower()
        if query_clean:
            like = f"%{query_clean}%"
            matches = [
                func.lower(func.coalesce(Transaction.title, "")).like(like),
                func.lower(Category.name).like(like),
            ]
            if query_clean in CategoryService.display_name(None).lower():
                matches.append(
                    func.lower(Category.name)
                    == CategoryService.UNCATEGORIZED_NAME.lower()
                )
            stmt = stmt.join(Category, Category.id == Transaction.category_id).where(
                or_(*matches)
            )
        stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc()).limit(
            limit
        )
        expenses = self.session.scalars(stmt).all()
        if not expenses:
            return []

        expense_ids = [e.id for e in expenses]

        active_reimb = aliased(Transaction)
        reimbursed_totals = {
            int(r.expense_transaction_id): int(r.total or 0)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.expense_transaction_id,
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
                )
                .join(
                    active_reimb,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == active_reimb.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id.in_(expense_ids),
                    active_reimb.deleted_at.is_(None),
                    active_reimb.type == TransactionType.income,
                    active_reimb.is_reimbursement.is_(True),
                )
                .group_by(ReimbursementAllocation.expense_transaction_id)
            )
        }

        allocated_to_this = {
            int(r.expense_transaction_id): int(r.total or 0)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.expense_transaction_id,
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    ReimbursementAllocation.expense_transaction_id.in_(expense_ids),
                )
                .group_by(ReimbursementAllocation.expense_transaction_id)
            )
        }

        remaining_reimbursement = max(
            0,
            reimbursement.amount_cents
            - self.allocated_total_for_reimbursement(reimbursement_transaction_id),
        )

        results: list[ReimbursableExpense] = []
        for expense in expenses:
            reimbursed_total = int(reimbursed_totals.get(expense.id, 0))
            remaining_unreimbursed = max(0, expense.amount_cents - reimbursed_total)
            suggested = min(remaining_reimbursement, remaining_unreimbursed)
            results.append(
                {
                    "expense": expense,
                    "reimbursed_total_cents": reimbursed_total,
                    "remaining_unreimbursed_cents": remaining_unreimbursed,
                    "allocated_to_this_cents": int(
                        allocated_to_this.get(expense.id, 0)
                    ),
                    "suggested_amount_cents": suggested,
                }
            )
        return results

    def open_reimbursements_for_expense(
        self, expense_transaction_id: int, *, limit: int = 10
    ) -> OpenReimbursements:
        expense = self.session.get(Transaction, expense_transaction_id)
        if not expense or expense.user_id != self.user_id:
            raise ValueError("Expense transaction not found")
        if expense.deleted_at is not None:
            raise ValueError("Expense transaction is deleted")
        if expense.type != TransactionType.expense:
            raise ValueError("Allocations can only target expense transactions")

        active_expense = aliased(Transaction)
        allocated = (
            select(
                ReimbursementAllocation.reimbursement_transaction_id,
                func.sum(ReimbursementAllocation.amount_cents).label("total"),
            )
            .join(
                active_expense,
                ReimbursementAllocation.expense_transaction_id == active_expense.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                active_expense.user_id == self.user_id,
                active_expense.deleted_at.is_(None),
                active_expense.type == TransactionType.expense,
            )
            .group_by(ReimbursementAllocation.reimbursement_transaction_id)
            .subquery()
        )
        remaining = Transaction.amount_cents - func.coalesce(allocated.c.total, 0)
        rows = self.session.execute(
            select(Transaction, remaining)
            .options(joinedload(Transaction.category))
            .outerjoin(
                allocated, allocated.c.reimbursement_transaction_id == Transaction.id
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(True),
                remaining > 0,
            )
            .order_by(Transaction.date.desc(), Transaction.id.desc())
            .limit(limit)
        ).all()

        allocated_to_this = {
            int(r.reimbursement_transaction_id): int(r.amount_cents)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.reimbursement_transaction_id,
                    ReimbursementAllocation.amount_cents,
                ).where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id == expense.id,
                    ReimbursementAllocation.reimbursement_transaction_id.in_(
                        [reimbursement.id for reimbursement, _ in rows]
                    ),
                )
            )
        }
        remaining_unreimbursed = max(
            0, expense.amount_cents - self.reimbursed_total_for_expense(expense.id)
        )
        return {
            "remaining_unreimbursed_cents": remaining_unreimbursed,
            "results": [
                {
                    "reimbursement": reimbursement,
                    "remaining_to_allocate_cents": int(remaining_to_allocate),
                    "allocated_to_this_cents": allocated_to_this.get(
                        reimbursement.id, 0
                    ),
                    "suggested_amount_cents": min(
                        int(remaining_to_allocate), remaining_unreimbursed
                    ),
                }
                for reimbursement, remaining_to_allocate in rows
            ],
        }
