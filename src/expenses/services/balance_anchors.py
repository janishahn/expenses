import logging
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from expenses.core.app_logging import log_event
from expenses.core.periods import add_months, month_end, month_start
from expenses.db.models import BalanceAnchor, Transaction, TransactionType
from expenses.schemas.settings import BalanceAnchorIn
from expenses.services.common import get_current_user_id, logger


class BalanceAnchorService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_all(self) -> list[BalanceAnchor]:
        stmt = (
            select(BalanceAnchor)
            .where(BalanceAnchor.user_id == self.user_id)
            .order_by(BalanceAnchor.as_of_at.desc(), BalanceAnchor.id.desc())
        )
        return list(self.session.scalars(stmt).all())

    def create(self, data: BalanceAnchorIn) -> BalanceAnchor:
        anchor = BalanceAnchor(
            user_id=self.user_id,
            as_of_at=data.as_of_at,
            balance_cents=data.balance_cents,
            note=data.note,
        )
        self.session.add(anchor)
        self.session.commit()
        self.session.refresh(anchor)
        log_event(
            logger,
            logging.INFO,
            "balance_anchor_created",
            anchor_id=anchor.id,
            as_of_at=anchor.as_of_at.isoformat(),
            balance_cents=anchor.balance_cents,
        )
        return anchor

    def update(self, anchor_id: int, data: BalanceAnchorIn) -> BalanceAnchor:
        anchor = self.session.get(BalanceAnchor, anchor_id)
        if not anchor or anchor.user_id != self.user_id:
            raise ValueError("Balance snapshot not found")
        anchor.as_of_at = data.as_of_at
        anchor.balance_cents = data.balance_cents
        anchor.note = data.note
        self.session.commit()
        self.session.refresh(anchor)
        log_event(
            logger,
            logging.INFO,
            "balance_anchor_updated",
            anchor_id=anchor.id,
            as_of_at=anchor.as_of_at.isoformat(),
            balance_cents=anchor.balance_cents,
        )
        return anchor

    def delete(self, anchor_id: int) -> None:
        anchor = self.session.get(BalanceAnchor, anchor_id)
        if not anchor or anchor.user_id != self.user_id:
            raise ValueError("Balance anchor not found")
        self.session.delete(anchor)
        self.session.commit()
        log_event(logger, logging.INFO, "balance_anchor_deleted", anchor_id=anchor_id)

    def balance_as_of(self, target: datetime) -> int:
        return self.balances_as_of([target])[0]

    def balances_as_of(self, targets: list[datetime]) -> list[int]:
        if not targets:
            return []

        earliest = datetime(1970, 1, 1, 0, 0, 0)
        anchors = self.session.scalars(
            select(BalanceAnchor)
            .where(
                BalanceAnchor.user_id == self.user_id,
                BalanceAnchor.as_of_at <= max(targets),
            )
            .order_by(BalanceAnchor.as_of_at.asc(), BalanceAnchor.id.asc())
        ).all()

        changes = []
        checkpoints: list[tuple[int, int | None]] = []
        signed_amount = case(
            (Transaction.type == TransactionType.income, Transaction.amount_cents),
            else_=-Transaction.amount_cents,
        )
        start = earliest
        anchor_index = 0
        for index, target in sorted(enumerate(targets), key=lambda item: item[1]):
            if target < earliest:
                continue
            reset_to = None
            while (
                anchor_index < len(anchors) and anchors[anchor_index].as_of_at <= target
            ):
                anchor = anchors[anchor_index]
                reset_to = anchor.balance_cents
                start = anchor.as_of_at
                anchor_index += 1
            checkpoints.append((index, reset_to))
            changes.append(
                select(func.sum(signed_amount))
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.occurred_at > start,
                    Transaction.occurred_at <= target,
                )
                .scalar_subquery()
            )
            start = target

        balances = [0] * len(targets)
        if changes:
            deltas = self.session.execute(select(*changes)).one()
            balance = 0
            for (index, reset_to), delta in zip(checkpoints, deltas, strict=True):
                if reset_to is not None:
                    balance = reset_to
                balance += int(delta or 0)
                balances[index] = balance
        return balances

    def month_end_history(
        self, *, months: int, now: datetime
    ) -> list[tuple[date, int]]:
        current = month_start(now.year, now.month)
        starts = [add_months(current, offset) for offset in range(1 - months, 1)]
        targets = [
            now
            if start == current
            else datetime.combine(month_end(start.year, start.month), time.max)
            for start in starts
        ]
        first_data_at = self.session.scalar(
            select(func.min(BalanceAnchor.as_of_at)).where(
                BalanceAnchor.user_id == self.user_id
            )
        ) or self.session.scalar(
            select(func.min(Transaction.occurred_at)).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
        )
        if first_data_at is None:
            return []
        known_targets = [target for target in targets if target >= first_data_at]
        balances = self.balances_as_of(known_targets)
        return [
            (target.date().replace(day=1), balance)
            for target, balance in zip(known_targets, balances, strict=True)
        ]
