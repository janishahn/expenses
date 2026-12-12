from datetime import date, timedelta
from typing import Optional, TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.core.clock import local_today
from expenses.core.localization import translate
from expenses.db.models import DurablePurchase, Transaction, TransactionType
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE
from expenses.schemas.durable_purchases import DurablePurchaseIn
from expenses.services.common import _apply_transaction_tag_scope, get_current_user_id
from expenses.services.transactions import TransactionService


class DurableCategory(TypedDict):
    id: int
    name: str
    type: str
    icon: str | None
    color: int


class DurablePurchaseItem(TypedDict):
    id: int
    transaction_id: int
    expected_lifespan_days: int
    acquired_on: str
    ended_on: str | None
    ended: bool
    days_owned: int
    cost_per_day_cents: float
    actual_cost_per_day_cents: float
    amortized_cents: int
    remaining_cents: int
    percent_amortized: float
    fully_amortized: bool
    paid_for_itself_on: str
    original_amount_cents: int
    net_amount_cents: int
    title: str | None
    category: DurableCategory | None


class DurablePurchaseService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def upsert(self, transaction_id: int, data: DurablePurchaseIn) -> DurablePurchase:
        transaction = self.session.get(Transaction, transaction_id)
        if not transaction or transaction.user_id != self.user_id:
            raise LookupError("Transaction not found")
        if transaction.deleted_at is not None:
            raise LookupError("Transaction not found")
        if transaction.type != TransactionType.expense:
            raise ValueError("Durable tracking requires an expense transaction")
        acquired_on = data.acquired_on or transaction.date
        if not MIN_LEDGER_DATE <= acquired_on <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "The acquired date must be between {value} and {value2}",
                    value=MIN_LEDGER_DATE.isoformat(),
                    value2=MAX_LEDGER_DATE.isoformat(),
                )
            )
        if data.ended_on is not None and data.ended_on < acquired_on:
            raise ValueError("End date must be on or after the acquired date")

        durable = self.session.scalar(
            select(DurablePurchase).where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
            )
        )
        if durable is None:
            durable = DurablePurchase(
                user_id=self.user_id,
                transaction_id=transaction_id,
                expected_lifespan_days=data.expected_lifespan_days,
                acquired_on=acquired_on,
                ended_on=data.ended_on,
            )
            self.session.add(durable)
        else:
            durable.expected_lifespan_days = data.expected_lifespan_days
            durable.acquired_on = acquired_on
            durable.ended_on = data.ended_on
        self.session.commit()
        self.session.refresh(durable)
        return durable

    def delete(self, transaction_id: int) -> None:
        durable = self.session.scalar(
            select(DurablePurchase).where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
            )
        )
        if durable is None:
            return
        self.session.delete(durable)
        self.session.commit()

    def for_transaction(self, transaction_id: int) -> DurablePurchase | None:
        return self.session.scalar(
            select(DurablePurchase)
            .join(Transaction, DurablePurchase.transaction_id == Transaction.id)
            .where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )

    def list_computed(
        self,
        *,
        today: date | None = None,
        tag_ids: tuple[int, ...] = (),
        excluded_tag_ids: tuple[int, ...] = (),
    ) -> list[DurablePurchaseItem]:
        current_day = today or local_today()
        expense = select(Transaction.id).where(
            Transaction.id == DurablePurchase.transaction_id,
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
            Transaction.type == TransactionType.expense,
        )
        expense = _apply_transaction_tag_scope(
            expense,
            Transaction,
            tag_ids=list(tag_ids),
            excluded_tag_ids=excluded_tag_ids,
        )
        stmt = (
            select(DurablePurchase)
            .options(
                joinedload(DurablePurchase.transaction).joinedload(Transaction.category)
            )
            .where(DurablePurchase.user_id == self.user_id, expense.exists())
        )
        rows = self.session.scalars(stmt).all()
        TransactionService(self.session, self.user_id).hydrate_reimbursement_totals(
            [row.transaction for row in rows]
        )

        items: list[DurablePurchaseItem] = []
        for row in rows:
            transaction = row.transaction
            amount_cents = int(transaction.amount_cents)
            net_cents = int(transaction.net_amount_cents)
            lifespan_days = int(row.expected_lifespan_days)
            ended = row.ended_on is not None and row.ended_on <= current_day
            last_day = row.ended_on if ended else current_day
            days_owned = max(0, (last_day - row.acquired_on).days)
            active_days = min(days_owned, lifespan_days)
            # ast-grep-ignore: cents-true-division - a rate per day keeps its fraction
            cost_per_day_cents = net_cents / lifespan_days
            amortized_cents = (
                net_cents if ended else int(round(cost_per_day_cents * active_days))
            )
            remaining_cents = max(0, net_cents - amortized_cents)
            percent_amortized = (
                100.0 if ended else min(100.0, days_owned / lifespan_days * 100)
            )
            fully_amortized = ended or days_owned >= lifespan_days
            paid_for_itself_on = row.acquired_on + timedelta(
                days=min(lifespan_days, (date.max - row.acquired_on).days)
            )
            items.append(
                {
                    "id": row.id,
                    "transaction_id": row.transaction_id,
                    "expected_lifespan_days": lifespan_days,
                    "acquired_on": row.acquired_on.isoformat(),
                    "ended_on": row.ended_on.isoformat() if row.ended_on else None,
                    "ended": ended,
                    "days_owned": days_owned,
                    "cost_per_day_cents": cost_per_day_cents,
                    # ast-grep-ignore: cents-true-division - a rate per day keeps its fraction
                    "actual_cost_per_day_cents": net_cents / max(1, days_owned),
                    "amortized_cents": amortized_cents,
                    "remaining_cents": remaining_cents,
                    "percent_amortized": percent_amortized,
                    "fully_amortized": fully_amortized,
                    "paid_for_itself_on": paid_for_itself_on.isoformat(),
                    "original_amount_cents": amount_cents,
                    "net_amount_cents": net_cents,
                    "title": transaction.title,
                    "category": (
                        {
                            "id": transaction.category.id,
                            "name": transaction.category.name,
                            "type": transaction.category.type.value,
                            "icon": transaction.category.icon,
                            "color": transaction.category.color,
                        }
                        if transaction.category
                        else None
                    ),
                }
            )
        items.sort(
            key=lambda item: (
                float(item["cost_per_day_cents"]),
                -int(item["transaction_id"]),
            ),
            reverse=True,
        )
        return items
