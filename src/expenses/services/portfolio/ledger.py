"""The depot ledger: what each kind of booking holds, and the FIFO replay.

Every holding, realized gain and performance figure comes from `replay_depot`, so
write checks and analytics agree on lots, order and rounding.
"""

from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from math import gcd

from sqlalchemy import delete, false, or_, select, true
from sqlalchemy.orm import Session

from expenses.db.models import (
    Instrument,
    PortfolioAccount,
    PortfolioManualPrice,
    PortfolioPreference,
    PortfolioTransaction,
)
from expenses.schemas import PortfolioSource, PortfolioTransactionIn
from expenses.services.portfolio.instruments import ensure_instrument


class LedgerError(ValueError):
    """A booking breaks a ledger rule; the message says which."""


class PortfolioNotFoundError(LookupError):
    pass


class ImportedTwiceError(LedgerError):
    """A move would put two copies of one imported row in a depot."""


# The order within a day is unknown. Splits come first, because that day's trades
# are in post-split units; additions come before removals, so a same-day buy and
# sell are never refused.
_KIND_ORDER = {
    "split": 0,
    "buy": 1,
    "transfer_in": 1,
    "dividend": 2,
    "fee": 2,
    "tax": 2,
    "sell": 3,
    "transfer_out": 3,
}

_REQUIRED, _OPTIONAL, _FORBIDDEN = "required", "optional", "forbidden"
# Per kind: quantity, price, split ratio, carried cost and acquisition date.
_SHAPES = {
    "buy": (_REQUIRED, _REQUIRED, _FORBIDDEN, _FORBIDDEN),
    "sell": (_REQUIRED, _REQUIRED, _FORBIDDEN, _FORBIDDEN),
    "dividend": (_OPTIONAL, _OPTIONAL, _FORBIDDEN, _FORBIDDEN),
    "fee": (_FORBIDDEN, _FORBIDDEN, _FORBIDDEN, _FORBIDDEN),
    "tax": (_FORBIDDEN, _FORBIDDEN, _FORBIDDEN, _FORBIDDEN),
    "transfer_in": (_REQUIRED, _FORBIDDEN, _FORBIDDEN, _REQUIRED),
    "transfer_out": (_REQUIRED, _FORBIDDEN, _FORBIDDEN, _FORBIDDEN),
    "split": (_FORBIDDEN, _FORBIDDEN, _REQUIRED, _FORBIDDEN),
}
_WITHOUT_INSTRUMENT = {"fee", "tax"}
_WITHOUT_CASH = {"transfer_in", "transfer_out", "split"}

# A split booking this close to another of its ratio, or to the market's, is
# that split.
SAME_SPLIT = timedelta(days=10)
_ONLY_CASH = {"dividend", "fee", "tax"}


def ledger_order(txn: PortfolioTransaction) -> tuple[date, int, int]:
    return (txn.occurred_on, _KIND_ORDER[txn.kind], txn.id)


def format_quantity(quantity_e8: int) -> str:
    return f"{(Decimal(quantity_e8) / 10**8).normalize():f}"


def dividend_gross_cents(txn: PortfolioTransaction) -> int:
    """A dividend's gross; one booked with its net but no gross is taken as
    net plus its tax and fee."""
    if txn.gross_cents == 0 and txn.net_cents > 0:
        return txn.net_cents + txn.tax_cents + txn.fee_cents
    return txn.gross_cents


def check_fields(txn: PortfolioTransaction) -> None:
    """Check that a booking holds what its kind needs, with the plan's signs."""
    kind = txn.kind
    if txn.instrument_id is None and kind not in _WITHOUT_INSTRUMENT:
        raise LedgerError(f"A {kind} needs an ISIN.")
    values = (
        ("a quantity", (txn.quantity_e8,)),
        ("a price", (txn.price_micros,)),
        ("a split ratio", (txn.split_numerator, txn.split_denominator)),
        (
            "a carried cost and acquisition date",
            (txn.carried_cost_cents, txn.carried_acquired_on),
        ),
    )
    for rule, (label, fields) in zip(_SHAPES[kind], values, strict=True):
        present = [value is not None for value in fields]
        if rule == _REQUIRED and not all(present):
            raise LedgerError(f"A {kind} needs {label}.")
        if rule == _FORBIDDEN and any(present):
            raise LedgerError(f"A {kind} has no {label.removeprefix('a ')}.")

    net = txn.net_cents
    if kind in _WITHOUT_CASH:
        if net or txn.gross_cents or txn.fee_cents or txn.tax_cents:
            raise LedgerError(f"A {kind} moves no cash; its amounts must be 0.")
    elif kind in ("buy", "fee") and net >= 0:
        raise LedgerError(f"A {kind}'s net amount must be negative.")
    elif kind in ("sell", "dividend") and net <= 0:
        raise LedgerError(f"A {kind}'s net amount must be positive.")
    if kind == "fee" and (txn.gross_cents or txn.fee_cents <= 0):
        raise LedgerError("A fee needs its amount as the fee, with no gross amount.")
    if kind == "tax":
        if txn.gross_cents or txn.fee_cents or not txn.tax_cents:
            raise LedgerError(
                "A tax needs its amount as the tax, with no other amount."
            )
        # A tax takes money (net negative); a refund returns it (tax negative).
        if net != -txn.tax_cents:
            raise LedgerError("A tax's net amount must be the tax, paid or refunded.")
    if kind == "split" and txn.split_numerator == txn.split_denominator:
        raise LedgerError("A split needs a ratio other than 1:1.")
    if (
        kind == "transfer_in"
        and txn.carried_acquired_on is not None
        and txn.carried_acquired_on > txn.occurred_on
    ):
        raise LedgerError("A transfer in cannot be acquired after it arrives.")


@dataclass
class Lot:
    acquired_on: date
    quantity_e8: int
    cost_cents: int


@dataclass(frozen=True)
class Disposal:
    """A sell or transfer out, with the FIFO cost of the lots it removed."""

    transaction: PortfolioTransaction
    cost_cents: int

    @property
    def realized_gain_cents(self) -> int | None:
        """Proceeds before taxes minus cost; None for a transfer out."""
        txn = self.transaction
        if txn.kind != "sell":
            return None
        return txn.net_cents + txn.tax_cents - self.cost_cents


@dataclass
class DepotReplay:
    # Open lots per instrument id, oldest first.
    lots: dict[int, deque[Lot]] = field(default_factory=dict)
    disposals: list[Disposal] = field(default_factory=list)
    # (date, instrument id, quantity held after it) per booking that moves
    # shares, in ledger order.
    quantities: list[tuple[date, int, int]] = field(default_factory=list)


def _prorate(cost_cents: int, part_e8: int, whole_e8: int) -> int:
    share = Decimal(cost_cents) * part_e8 / whole_e8
    return int(share.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _take_fifo(lots: deque[Lot], txn: PortfolioTransaction) -> int:
    quantity = txn.quantity_e8
    assert quantity is not None
    held = sum(lot.quantity_e8 for lot in lots)
    if quantity > held:
        isin = txn.instrument.isin if txn.instrument is not None else "?"
        raise LedgerError(
            f"The {txn.kind} of {format_quantity(quantity)} {isin} on "
            f"{txn.occurred_on.isoformat()} exceeds the {format_quantity(held)} "
            "held in this depot then."
        )
    cost = 0
    remaining = quantity
    # A lot a reverse split rounded to no shares leaves with the next removal.
    while remaining > 0 or (lots and lots[0].quantity_e8 == 0):
        lot = lots[0]
        taken = min(lot.quantity_e8, remaining)
        if taken == lot.quantity_e8:
            cost += lot.cost_cents
            lots.popleft()
        else:
            part = _prorate(lot.cost_cents, taken, lot.quantity_e8)
            cost += part
            lot.cost_cents -= part
            lot.quantity_e8 -= taken
        remaining -= taken
    return cost


def _split(lots: deque[Lot], numerator: int, denominator: int) -> None:
    """Scale the position, rounded to 1e-8 shares, keeping each lot's cost.

    The position is rounded once and the rounding shared out by largest
    remainder, so lots that each round down never lose a share between them.
    """
    exact = [Decimal(lot.quantity_e8) * numerator / denominator for lot in lots]
    held = sum(lot.quantity_e8 for lot in lots)
    target = int(
        (Decimal(held) * numerator / denominator).quantize(
            Decimal(1), rounding=ROUND_HALF_EVEN
        )
    )
    scaled = [int(value) for value in exact]
    by_remainder = sorted(
        range(len(lots)), key=lambda index: exact[index] - scaled[index], reverse=True
    )
    for index in by_remainder[: target - sum(scaled)]:
        scaled[index] += 1
    for lot, quantity in zip(lots, scaled, strict=True):
        lot.quantity_e8 = quantity


def replay_depot(transactions: Iterable[PortfolioTransaction]) -> DepotReplay:
    """Replay one depot's bookings in ledger order. Raises LedgerError on a short."""
    replay = DepotReplay()
    for txn in sorted(transactions, key=ledger_order):
        if txn.instrument_id is None or txn.kind in _ONLY_CASH:
            continue
        lots = replay.lots.setdefault(txn.instrument_id, deque())
        if txn.kind == "buy":
            assert txn.quantity_e8 is not None
            lots.append(Lot(txn.occurred_on, txn.quantity_e8, -txn.net_cents))
        elif txn.kind == "transfer_in":
            assert txn.quantity_e8 is not None
            assert txn.carried_acquired_on is not None
            assert txn.carried_cost_cents is not None
            # FIFO goes by acquisition date, so an older lot moves ahead of
            # later buys. Buys arrive in date order and need no sorting.
            position = sum(
                1 for lot in lots if lot.acquired_on <= txn.carried_acquired_on
            )
            lots.insert(
                position,
                Lot(txn.carried_acquired_on, txn.quantity_e8, txn.carried_cost_cents),
            )
        elif txn.kind in ("sell", "transfer_out"):
            replay.disposals.append(Disposal(txn, _take_fifo(lots, txn)))
        elif txn.kind == "split":
            assert txn.split_numerator is not None
            assert txn.split_denominator is not None
            _split(lots, txn.split_numerator, txn.split_denominator)
        held = sum(lot.quantity_e8 for lot in lots)
        replay.quantities.append((txn.occurred_on, txn.instrument_id, held))
    return replay


def user_account(db: Session, user_id: int, account_id: int) -> PortfolioAccount:
    account = db.get(PortfolioAccount, account_id)
    if account is None or account.user_id != user_id:
        raise PortfolioNotFoundError("Depot not found")
    return account


def user_instrument(
    db: Session, user_id: int, instrument_id: int, *, benchmark: bool = True
) -> Instrument:
    """An instrument the user has bookings or manual prices for, or compares
    with unless `benchmark` is False.

    Instruments are shared; others stay hidden so no one learns another's holdings.
    """
    referenced = db.scalar(
        select(Instrument.id)
        .where(Instrument.id == instrument_id)
        .where(
            or_(
                select(PortfolioTransaction.id)
                .where(PortfolioTransaction.user_id == user_id)
                .where(PortfolioTransaction.instrument_id == instrument_id)
                .exists(),
                select(PortfolioManualPrice.id)
                .where(PortfolioManualPrice.user_id == user_id)
                .where(PortfolioManualPrice.instrument_id == instrument_id)
                .exists(),
                select(PortfolioPreference.user_id)
                .where(PortfolioPreference.user_id == user_id)
                .where(PortfolioPreference.benchmark_instrument_id == instrument_id)
                .where(true() if benchmark else false())
                .exists(),
            )
        )
    )
    if referenced is None:
        raise PortfolioNotFoundError("Instrument not found")
    instrument = db.get(Instrument, instrument_id)
    assert instrument is not None
    return instrument


def user_transaction(
    db: Session, user_id: int, transaction_id: int
) -> PortfolioTransaction:
    txn = db.get(PortfolioTransaction, transaction_id)
    if txn is None or txn.user_id != user_id:
        raise PortfolioNotFoundError("Transaction not found")
    return txn


def depot_transactions(db: Session, account_id: int) -> list[PortfolioTransaction]:
    return list(
        db.scalars(
            select(PortfolioTransaction).where(
                PortfolioTransaction.account_id == account_id
            )
        )
    )


def _check_depots(
    db: Session,
    account_ids: set[int],
    written: Sequence[PortfolioTransaction] = (),
) -> None:
    """Replay each depot, and check the bookings just added or changed."""
    # The flush takes SQLite's write lock, which is held until commit. Reloading
    # then replays what is stored, including another request's committed edit,
    # such as moving the booking to another depot.
    db.flush()
    written_ids = {txn.id for txn in written}
    db.expire_all()
    account_ids = account_ids | {txn.account_id for txn in written}
    for account_id in account_ids:
        transactions = depot_transactions(db, account_id)
        replay_depot(transactions)
        _check_transfers(db, account_id, transactions, written_ids)
        # Booked twice, as from the ex-date notice and the statement, a split
        # would count twice: both belong to one split (see analytics).
        splits: list[tuple[int | None, date, int, int]] = []
        for txn in sorted(transactions, key=lambda txn: txn.occurred_on):
            if txn.kind != "split":
                continue
            assert txn.split_numerator is not None
            assert txn.split_denominator is not None
            common = gcd(txn.split_numerator, txn.split_denominator)
            split = (
                txn.instrument_id,
                txn.occurred_on,
                txn.split_numerator // common,
                txn.split_denominator // common,
            )
            if any(
                (other[0], other[2], other[3]) == (split[0], split[2], split[3])
                and split[1] - other[1] <= SAME_SPLIT
                for other in splits
            ):
                raise LedgerError(
                    "This depot already has this split within "
                    f"{SAME_SPLIT.days} days of this one."
                )
            splits.append(split)


def _check_transfers(
    db: Session,
    account_id: int,
    transactions: list[PortfolioTransaction],
    written_ids: set[int],
) -> None:
    """Refuse a written transfer, or a transfer of a security with a written
    split, while the depot's shares and the market's are in different units:
    the other depot's would not match them. A conflict the market's later split
    revealed in older bookings blocks no other write."""
    written_splits = {
        txn.instrument_id
        for txn in transactions
        if txn.id in written_ids and txn.kind == "split"
    }
    transfers = [
        txn
        for txn in transactions
        if txn.kind in ("transfer_in", "transfer_out")
        and (txn.id in written_ids or txn.instrument_id in written_splits)
    ]
    if not transfers or not any(txn.kind == "split" for txn in transactions):
        return
    # Imported here: analytics builds on this module.
    from expenses.services.portfolio import analytics

    scope = analytics.load_ledger(db, transfers[0].user_id, account_id)
    for txn in transfers:
        assert txn.instrument_id is not None
        split = scope.split_gap(account_id, txn.instrument_id, txn.occurred_on)
        if split is not None:
            booked_on = split.booked[account_id]
            raise LedgerError(
                f"This depot books the {split.ratio.numerator}:"
                f"{split.ratio.denominator} split of {split.on.isoformat()} on "
                f"{booked_on.isoformat()}, so its shares are in other units than "
                f"the market's in between. Book the transfer outside those days, "
                f"or the split on {split.on.isoformat()}."
            )


def _assign(
    db: Session, user_id: int, txn: PortfolioTransaction, data: PortfolioTransactionIn
) -> None:
    txn.account_id = user_account(db, user_id, data.account_id).id
    txn.instrument_id = ensure_instrument(db, data.isin).id if data.isin else None
    txn.kind = data.kind
    txn.occurred_on = data.occurred_on
    txn.quantity_e8 = data.quantity_e8
    txn.price_micros = data.price_micros
    txn.gross_cents = data.gross_cents
    txn.fee_cents = data.fee_cents
    txn.tax_cents = data.tax_cents
    txn.net_cents = data.net_cents
    txn.split_numerator = data.split_numerator
    txn.split_denominator = data.split_denominator
    txn.carried_cost_cents = data.carried_cost_cents
    txn.carried_acquired_on = data.carried_acquired_on
    txn.note = (data.note or "").strip() or None
    check_fields(txn)


def create_transactions(
    db: Session,
    user_id: int,
    items: Sequence[tuple[PortfolioTransactionIn, PortfolioSource, str | None]],
) -> list[PortfolioTransaction]:
    """Add bookings with their source and import hash, then check each depot
    they touch once, so their order in `items` does not matter.

    Flushes; the caller commits. Raises LedgerError, InvalidIsinError or
    PortfolioNotFoundError like `create_transaction`.
    """
    created_at = datetime.now(UTC).replace(tzinfo=None)
    txns = []
    for data, source, import_hash in items:
        txn = PortfolioTransaction(
            user_id=user_id,
            source=source,
            import_hash=import_hash,
            created_at=created_at,
        )
        _assign(db, user_id, txn, data)
        db.add(txn)
        txns.append(txn)
    _check_depots(db, {txn.account_id for txn in txns}, txns)
    return txns


def create_transaction(
    db: Session, user_id: int, data: PortfolioTransactionIn
) -> PortfolioTransaction:
    """Add a manual booking. Flushes and checks its depot; the caller commits."""
    [txn] = create_transactions(db, user_id, [(data, "manual", None)])
    return txn


def update_transaction(
    db: Session, user_id: int, transaction_id: int, data: PortfolioTransactionIn
) -> PortfolioTransaction:
    txn = user_transaction(db, user_id, transaction_id)
    previous_account_id = txn.account_id
    # The import hash moves with the booking, so a re-import into either depot
    # sees what it holds.
    if (
        txn.import_hash is not None
        and data.account_id != previous_account_id
        and db.scalar(
            select(PortfolioTransaction.id).where(
                PortfolioTransaction.user_id == user_id,
                PortfolioTransaction.account_id == data.account_id,
                PortfolioTransaction.import_hash == txn.import_hash,
            )
        )
    ):
        raise ImportedTwiceError(
            "That depot already holds this imported booking. Delete one of them "
            "instead of moving it."
        )
    _assign(db, user_id, txn, data)
    _check_depots(db, {previous_account_id}, [txn])
    return txn


def delete_transaction(db: Session, user_id: int, transaction_id: int) -> None:
    # The depot as stored when the row goes, even if another request moved it.
    account_id = db.execute(
        delete(PortfolioTransaction)
        .where(PortfolioTransaction.id == transaction_id)
        .where(PortfolioTransaction.user_id == user_id)
        .returning(PortfolioTransaction.account_id)
    ).scalar_one_or_none()
    if account_id is None:
        raise PortfolioNotFoundError("Transaction not found")
    _check_depots(db, {account_id})
