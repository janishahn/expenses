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
        return self.session.scalars(stmt).all()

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

        checkpoints: list[tuple[int, int, datetime, datetime]] = []
        anchor_index = 0
        active_anchor: BalanceAnchor | None = None
        for original_index, target in sorted(
            enumerate(targets), key=lambda item: item[1]
        ):
            if target < earliest:
                checkpoints.append((original_index, 0, earliest, target))
                continue
            while (
                anchor_index < len(anchors) and anchors[anchor_index].as_of_at <= target
            ):
                active_anchor = anchors[anchor_index]
                anchor_index += 1
            checkpoints.append(
                (
                    original_index,
                    int(active_anchor.balance_cents) if active_anchor else 0,
                    active_anchor.as_of_at if active_anchor else earliest,
                    target,
                )
            )

        expressions = []
        for index, (_, _, start, target) in enumerate(checkpoints):
            in_window = (Transaction.occurred_at > start) & (
                Transaction.occurred_at <= target
            )
            expressions.extend(
                [
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    in_window
                                    & (Transaction.type == TransactionType.income),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label(f"income_{index}"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    in_window
                                    & (Transaction.type == TransactionType.expense),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label(f"expenses_{index}"),
                ]
            )

        row = self.session.execute(
            select(*expressions).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
        ).one()
        balances = [0] * len(targets)
        for expression_index, (
            original_index,
            baseline,
            _,
            target,
        ) in enumerate(checkpoints):
            if target >= earliest:
                balances[original_index] = (
                    baseline
                    + int(row[expression_index * 2])
                    - int(row[expression_index * 2 + 1])
                )
        return balances

    def month_end_history(
        self, *, months: int, now: datetime
    ) -> list[tuple[date, int]]:
        """Month-end balances for the last `months` months; the current month ends now.

        Months that end before the first anchor (or the first transaction when
        there is no anchor) are omitted.
        """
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
        balances = self.balances_as_of(targets)
        return [
            (start, balance)
            for start, target, balance in zip(starts, targets, balances, strict=True)
            if target >= first_data_at
        ]
