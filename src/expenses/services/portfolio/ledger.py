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
from typing import Literal

from sqlalchemy import delete, false, or_, select, true
from sqlalchemy.orm import Session, selectinload

from expenses.core.localization import translate
from expenses.db.models import (
    Instrument,
    PortfolioAccount,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioManualPrice,
    PortfolioPreference,
    PortfolioTransaction,
)
from expenses.schemas import (
    PortfolioSnapshotSource,
    PortfolioSource,
    PortfolioTransactionIn,
)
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


# A snapshot's entries come after the day's bookings: the bank reports the
# holdings at the end of its day.
_AT_SNAPSHOT = {"starting_balance", "not_in_history", "not_at_bank"}
# Entries moved in for one sale, which takes them after its lots.
_BEFORE_SALE = {"missing_shares", "rounding"}


def ledger_order(txn: PortfolioTransaction) -> tuple[date, int, int, int]:
    if txn.reason in _AT_SNAPSHOT:
        assert txn.snapshot_id is not None
        assert txn.instrument_id is not None
        return (txn.occurred_on, 4, txn.snapshot_id, txn.instrument_id)
    if txn.reason in _BEFORE_SALE:
        # Just before its sale or transfer out.
        assert txn.sale_id is not None
        return (txn.occurred_on, 3, 0, 2 * txn.sale_id - 1)
    return (txn.occurred_on, _KIND_ORDER[txn.kind], 0, 2 * txn.id)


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
        raise LedgerError(translate("A {kind} needs an ISIN.", kind=kind))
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
            raise LedgerError(
                translate("A {kind} needs {label}.", kind=kind, label=label)
            )
        if rule == _FORBIDDEN and any(present):
            raise LedgerError(
                translate(
                    "A {kind} has no {value}.",
                    kind=kind,
                    value=label.removeprefix("a "),
                )
            )

    net = txn.net_cents
    if kind in _WITHOUT_CASH:
        if net or txn.gross_cents or txn.fee_cents or txn.tax_cents:
            raise LedgerError(
                translate("A {kind} moves no cash; its amounts must be 0.", kind=kind)
            )
    elif kind in ("buy", "fee") and net >= 0:
        raise LedgerError(
            translate("A {kind}'s net amount must be negative.", kind=kind)
        )
    elif kind in ("sell", "dividend") and net <= 0:
        raise LedgerError(
            translate("A {kind}'s net amount must be positive.", kind=kind)
        )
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
    # The derived entry it came from, such as a starting balance.
    reason: str | None = None


@dataclass(frozen=True)
class Disposal:
    """A sell or transfer out, with the FIFO cost of the lots it removed; None
    when it removed missing shares, whose cost is unknown."""

    transaction: PortfolioTransaction
    cost_cents: int | None

    @property
    def realized_gain_cents(self) -> int | None:
        """Proceeds before taxes minus cost; None for a transfer out or an
        unknown cost."""
        txn = self.transaction
        if txn.kind != "sell" or self.cost_cents is None:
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
    # Shares moved in for a sale that exceeds the lots, per sale id: its
    # instrument id, the quantity, and their cost (None when unknown).
    missing: dict[int, tuple[int, int, int | None]] = field(default_factory=dict)

    def held(self, instrument_id: int) -> int:
        return sum(lot.quantity_e8 for lot in self.lots.get(instrument_id, ())) + sum(
            quantity
            for missing_id, quantity, _ in self.missing.values()
            if missing_id == instrument_id
        )

    def step(self, txn: PortfolioTransaction) -> None:
        """Apply one booking. Raises LedgerError on a short."""
        if txn.instrument_id is None or txn.kind in _ONLY_CASH:
            return
        lots = self.lots.setdefault(txn.instrument_id, deque())
        if txn.reason in _BEFORE_SALE:
            assert txn.sale_id is not None
            assert txn.quantity_e8 is not None
            # Its sale takes them after every lot.
            self.missing[txn.sale_id] = (
                txn.instrument_id,
                txn.quantity_e8,
                txn.carried_cost_cents,
            )
        elif txn.kind == "buy":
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
                Lot(
                    txn.carried_acquired_on,
                    txn.quantity_e8,
                    txn.carried_cost_cents,
                    txn.reason,
                ),
            )
        elif txn.kind in ("sell", "transfer_out"):
            assert txn.quantity_e8 is not None
            _, extra, extra_cost = self.missing.pop(txn.id, (0, 0, 0))
            cost = _take_fifo(lots, txn, txn.quantity_e8 - extra)
            self.disposals.append(
                Disposal(txn, None if extra_cost is None else cost + extra_cost)
            )
        elif txn.kind == "split":
            assert txn.split_numerator is not None
            assert txn.split_denominator is not None
            _split(lots, txn.split_numerator, txn.split_denominator)
        self.quantities.append(
            (txn.occurred_on, txn.instrument_id, self.held(txn.instrument_id))
        )


def _prorate(cost_cents: int, part_e8: int, whole_e8: int) -> int:
    share = Decimal(cost_cents) * part_e8 / whole_e8
    return int(share.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _take_fifo(lots: deque[Lot], txn: PortfolioTransaction, quantity: int) -> int:
    held = sum(lot.quantity_e8 for lot in lots)
    if quantity > held:
        assert txn.quantity_e8 is not None
        isin = txn.instrument.isin if txn.instrument is not None else "?"
        raise LedgerError(
            translate(
                "The {value} of {value2} {isin} on {value4} exceeds the {value5} held in this depot then.",
                value=txn.kind,
                value2=format_quantity(txn.quantity_e8),
                isin=isin,
                value4=txn.occurred_on.isoformat(),
                value5=format_quantity(held),
            )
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
    """Replay one depot's bookings, with its derived entries, in ledger order.

    With its entries from `derive_entries` it never runs short; without them
    a short raises LedgerError.
    """
    replay = DepotReplay()
    for txn in sorted(transactions, key=ledger_order):
        replay.step(txn)
    return replay


DerivedReason = Literal[
    "starting_balance", "not_in_history", "not_at_bank", "missing_shares", "rounding"
]
# Derived ids are negative: a snapshot's per instrument, missing shares by the
# id of their sale.
_SNAPSHOT_ID_FACTOR = 2**31


def _derived(
    reason: DerivedReason,
    *,
    id: int,
    user_id: int,
    account_id: int,
    kind: str,
    occurred_on: date,
    instrument: Instrument,
    quantity_e8: int,
    cost_cents: int | None = None,
    acquired_on: date | None = None,
    snapshot_id: int | None = None,
    sale_id: int | None = None,
) -> PortfolioTransaction:
    return PortfolioTransaction(
        id=id,
        user_id=user_id,
        account_id=account_id,
        kind=kind,
        occurred_on=occurred_on,
        instrument_id=instrument.id,
        instrument=instrument,
        quantity_e8=quantity_e8,
        gross_cents=0,
        fee_cents=0,
        tax_cents=0,
        net_cents=0,
        carried_cost_cents=cost_cents,
        carried_acquired_on=acquired_on,
        reason=reason,
        snapshot_id=snapshot_id,
        sale_id=sale_id,
    )


def derive_entries(
    bookings: Iterable[PortfolioTransaction],
    snapshots: Iterable[PortfolioHoldingSnapshot],
) -> list[PortfolioTransaction]:
    """One depot's derived entries: transient transfers that reconcile its
    bookings with its holdings snapshots and cover its gaps. Never stored.

    Walking bookings and snapshots in ledger order (a snapshot at the end of
    its day, several in date order), each a later one sees the earlier
    entries:
    - `missing_shares`: a sale or transfer out larger than the shares held
      gets the shortfall moved in just before it, at an unknown cost.
    - `rounding`: the same for a shortfall below one unit of the last
      decimal of the latest earlier snapshot that lists the security: the
      file rounded it away, so it comes in quietly at the file's average
      cost.
    - At a snapshot, a listed quantity counts as the bank's when it differs by
      less than one unit of the file's last decimal (`quantity_decimals`).
      Otherwise the exact difference moves on the snapshot's day:
      `starting_balance` for a security the depot never booked before (cost
      from the file, acquired on January 1 of the snapshot year),
      `not_in_history` when the bank holds more (the file's average cost,
      acquired on January 1 or the depot's first booking of it if earlier),
      `not_at_bank` when it holds less, including a security it does not list.

    Pure: `bookings` and `snapshots` may be unsaved, but need ids and
    instruments (the preview's stand-ins do).
    """
    events: list[
        tuple[
            tuple[date, int, int, int], PortfolioTransaction | PortfolioHoldingSnapshot
        ]
    ] = [(ledger_order(txn), txn) for txn in bookings]
    events += [
        ((snapshot.taken_on, 4, snapshot.id, 0), snapshot) for snapshot in snapshots
    ]
    events.sort(key=lambda event: event[0])
    replay = DepotReplay()
    derived: list[PortfolioTransaction] = []
    instruments: dict[int, Instrument] = {}
    first_booked: dict[int, date] = {}
    latest: PortfolioHoldingSnapshot | None = None
    for _, event in events:
        if isinstance(event, PortfolioHoldingSnapshot):
            latest = event
            entries = _compare(event, replay, instruments, first_booked)
            for entry in entries:
                replay.step(entry)
            derived += entries
            continue
        txn = event
        if txn.instrument_id is None or txn.kind in _ONLY_CASH:
            continue
        assert txn.instrument is not None
        instruments[txn.instrument_id] = txn.instrument
        first_booked.setdefault(txn.instrument_id, txn.occurred_on)
        if txn.kind in ("sell", "transfer_out"):
            assert txn.quantity_e8 is not None
            short = txn.quantity_e8 - replay.held(txn.instrument_id)
            listed = next(
                (
                    position
                    for position in (latest.positions if latest is not None else ())
                    if position.instrument_id == txn.instrument_id
                ),
                None,
            )
            if short > 0:
                rounded = (
                    latest is not None
                    and listed is not None
                    and short < 10 ** (8 - latest.quantity_decimals)
                )
                entry = _derived(
                    "rounding" if rounded else "missing_shares",
                    id=-txn.id,
                    user_id=txn.user_id,
                    account_id=txn.account_id,
                    kind="transfer_in",
                    occurred_on=txn.occurred_on,
                    instrument=txn.instrument,
                    quantity_e8=short,
                    cost_cents=(
                        _prorate(listed.cost_cents, short, listed.quantity_e8)
                        if rounded and listed is not None
                        else None
                    ),
                    sale_id=txn.id,
                )
                replay.step(entry)
                derived.append(entry)
        replay.step(txn)
    return derived


def _compare(
    snapshot: PortfolioHoldingSnapshot,
    replay: DepotReplay,
    instruments: dict[int, Instrument],
    first_booked: dict[int, date],
) -> list[PortfolioTransaction]:
    unit = 10 ** (8 - snapshot.quantity_decimals)
    january = date(snapshot.taken_on.year, 1, 1)
    reported = {position.instrument_id: position for position in snapshot.positions}
    for position in snapshot.positions:
        instruments.setdefault(position.instrument_id, position.instrument)
    entries = []
    held_ids = {
        instrument_id for instrument_id in replay.lots if replay.held(instrument_id)
    }
    for instrument_id in sorted(held_ids | set(reported)):
        position = reported.get(instrument_id)
        bank = position.quantity_e8 if position is not None else 0
        difference = bank - replay.held(instrument_id)
        # A security the file does not list is gone, however few shares.
        if difference == 0 or (position is not None and abs(difference) < unit):
            continue
        reason: DerivedReason = "not_at_bank"
        cost = acquired = None
        if difference > 0:
            assert position is not None
            cost = _prorate(position.cost_cents, difference, bank)
            first = first_booked.get(instrument_id)
            reason = "starting_balance" if first is None else "not_in_history"
            acquired = january if first is None else min(january, first)
        entries.append(
            _derived(
                reason,
                id=-(snapshot.id * _SNAPSHOT_ID_FACTOR + instrument_id),
                user_id=snapshot.user_id,
                account_id=snapshot.account_id,
                kind="transfer_in" if difference > 0 else "transfer_out",
                occurred_on=snapshot.taken_on,
                instrument=instruments[instrument_id],
                quantity_e8=abs(difference),
                cost_cents=cost,
                acquired_on=acquired,
                snapshot_id=snapshot.id,
            )
        )
        # A later snapshot sees the security as booked.
        first_booked.setdefault(instrument_id, snapshot.taken_on)
    return entries


def user_account(db: Session, user_id: int, account_id: int) -> PortfolioAccount:
    account = db.get(PortfolioAccount, account_id)
    if account is None or account.user_id != user_id:
        raise PortfolioNotFoundError("Depot not found")
    return account


def user_instrument(
    db: Session, user_id: int, instrument_id: int, *, benchmark: bool = True
) -> Instrument:
    """An instrument the user has bookings, holdings snapshots or manual prices
    for, or compares with unless `benchmark` is False.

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
                select(PortfolioHoldingSnapshotPosition.snapshot_id)
                .join(
                    PortfolioHoldingSnapshot,
                    PortfolioHoldingSnapshot.id
                    == PortfolioHoldingSnapshotPosition.snapshot_id,
                )
                .where(PortfolioHoldingSnapshot.user_id == user_id)
                .where(PortfolioHoldingSnapshotPosition.instrument_id == instrument_id)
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


def depot_snapshots(db: Session, account_id: int) -> list[PortfolioHoldingSnapshot]:
    """A depot's holdings snapshots with their positions, oldest first."""
    return list(
        db.scalars(
            select(PortfolioHoldingSnapshot)
            .options(
                selectinload(PortfolioHoldingSnapshot.positions).selectinload(
                    PortfolioHoldingSnapshotPosition.instrument
                )
            )
            .where(PortfolioHoldingSnapshot.account_id == account_id)
            .order_by(PortfolioHoldingSnapshot.taken_on, PortfolioHoldingSnapshot.id)
        )
    )


# A sale's id, depot and instrument: a gap edited onto another security or
# depot counts as new.
Gap = tuple[int, int, int]


def _shortfalls(entries: Iterable[PortfolioTransaction]) -> dict[Gap, int]:
    """Missing shares per sale."""
    return {
        (entry.sale_id, entry.account_id, entry.instrument_id): entry.quantity_e8
        for entry in entries
        if entry.reason == "missing_shares"
        and entry.sale_id is not None
        and entry.instrument_id is not None
        and entry.quantity_e8 is not None
    }


def _depot_gaps(db: Session, account_ids: Iterable[int]) -> dict[Gap, int]:
    gaps: dict[Gap, int] = {}
    for account_id in account_ids:
        gaps |= _shortfalls(
            derive_entries(
                depot_transactions(db, account_id), depot_snapshots(db, account_id)
            )
        )
    return gaps


def depot_shortfalls(db: Session, account_ids: Iterable[int]) -> dict[int, int]:
    """The depots' missing shares per sale id, as stored now."""
    return {gap[0]: short for gap, short in _depot_gaps(db, account_ids).items()}


def _check_depots(
    db: Session,
    account_ids: set[int],
    written: Sequence[PortfolioTransaction] = (),
    shortfalls_before: dict[Gap, int] | None = None,
) -> None:
    """Check each depot and the bookings just added or changed. With the
    shortfalls from before a manual change, refuse one it adds or enlarges:
    an import may leave gaps, a typo may not."""
    # The flush takes SQLite's write lock, which is held until commit. Reloading
    # then replays what is stored, including another request's committed edit,
    # such as moving the booking to another depot.
    db.flush()
    written_ids = {txn.id for txn in written}
    db.expire_all()
    account_ids = account_ids | {txn.account_id for txn in written}
    for account_id in account_ids:
        transactions = depot_transactions(db, account_id)
        if shortfalls_before is not None:
            entries = derive_entries(transactions, depot_snapshots(db, account_id))
            by_id = {txn.id: txn for txn in transactions}
            for gap, short in sorted(_shortfalls(entries).items()):
                if short > shortfalls_before.get(gap, 0):
                    sale = by_id[gap[0]]
                    assert sale.quantity_e8 is not None
                    isin = sale.instrument.isin if sale.instrument else "?"
                    raise LedgerError(
                        translate(
                            "The {value} of {value2} {isin} on {value4} exceeds the {value5} held in this depot then.",
                            value=sale.kind,
                            value2=format_quantity(sale.quantity_e8),
                            isin=isin,
                            value4=sale.occurred_on.isoformat(),
                            value5=format_quantity(sale.quantity_e8 - short),
                        )
                    )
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
                    translate(
                        "This depot already has this split within {value} days of this one.",
                        value=SAME_SPLIT.days,
                    )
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
                translate(
                    "This depot books the {value}:{value2} split of {value3} on {value4}, so its shares are in other units than the market's in between. Book the transfer outside those days, or the split on {value5}.",
                    value=split.ratio.numerator,
                    value2=split.ratio.denominator,
                    value3=split.on.isoformat(),
                    value4=booked_on.isoformat(),
                    value5=split.on.isoformat(),
                )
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
    *,
    refuse_shortfalls: bool = False,
) -> list[PortfolioTransaction]:
    """Add bookings with their source and import hash, then check each depot
    they touch once, so their order in `items` does not matter. A sale beyond
    the shares held gets missing shares, unless `refuse_shortfalls`.

    Flushes; the caller commits. Raises LedgerError, InvalidIsinError or
    PortfolioNotFoundError like `create_transaction`.
    """
    shortfalls = (
        _depot_gaps(
            db,
            {user_account(db, user_id, data.account_id).id for data, _, _ in items},
        )
        if refuse_shortfalls
        else None
    )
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
    _check_depots(db, {txn.account_id for txn in txns}, txns, shortfalls)
    return txns


def create_transaction(
    db: Session, user_id: int, data: PortfolioTransactionIn
) -> PortfolioTransaction:
    """Add a manual booking. Flushes and checks its depot; the caller commits.
    Refused when it leaves a sale without the shares it sells."""
    [txn] = create_transactions(
        db, user_id, [(data, "manual", None)], refuse_shortfalls=True
    )
    return txn


def update_transaction(
    db: Session, user_id: int, transaction_id: int, data: PortfolioTransactionIn
) -> PortfolioTransaction:
    txn = user_transaction(db, user_id, transaction_id)
    previous_account_id = txn.account_id
    shortfalls = _depot_gaps(
        db, {previous_account_id, user_account(db, user_id, data.account_id).id}
    )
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
    _check_depots(db, {previous_account_id}, [txn], shortfalls)
    return txn


def delete_transaction(db: Session, user_id: int, transaction_id: int) -> None:
    """Delete a booking; refused when a sale would lack the shares it sells."""
    before_id = user_transaction(db, user_id, transaction_id).account_id
    shortfalls = _depot_gaps(db, {before_id})
    # The depot as stored when the row goes, even if another request moved it.
    account_id = db.execute(
        delete(PortfolioTransaction)
        .where(PortfolioTransaction.id == transaction_id)
        .where(PortfolioTransaction.user_id == user_id)
        .returning(PortfolioTransaction.account_id)
    ).scalar_one_or_none()
    if account_id is None:
        raise PortfolioNotFoundError("Transaction not found")
    _check_depots(db, {account_id, before_id}, (), shortfalls)


class SnapshotImportedError(LedgerError):
    """The depot already holds a snapshot from this file."""


@dataclass(frozen=True)
class SnapshotPosition:
    isin: str
    quantity_e8: int
    # The bank's cost of the position (Einstandswert), fees included.
    cost_cents: int


def create_snapshot(
    db: Session,
    user_id: int,
    account_id: int,
    *,
    taken_on: date,
    source: PortfolioSnapshotSource,
    content_hash: str,
    quantity_decimals: int,
    positions: Sequence[SnapshotPosition],
) -> PortfolioHoldingSnapshot:
    """Store a depot's holdings from the bank's file. Never refused for the
    differences to the bookings: the ledger derives them.

    Flushes; the caller commits. Raises PortfolioNotFoundError,
    InvalidIsinError, SnapshotImportedError for a file the depot already has,
    and LedgerError for a security listed twice.
    """
    account = user_account(db, user_id, account_id)
    if db.scalar(
        select(PortfolioHoldingSnapshot.id).where(
            PortfolioHoldingSnapshot.account_id == account.id,
            PortfolioHoldingSnapshot.content_hash == content_hash,
        )
    ):
        raise SnapshotImportedError("This depot already has these holdings.")
    snapshot = PortfolioHoldingSnapshot(
        user_id=user_id,
        account_id=account.id,
        taken_on=taken_on,
        source=source,
        content_hash=content_hash,
        quantity_decimals=quantity_decimals,
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    for position in positions:
        instrument = ensure_instrument(db, position.isin)
        if any(known.instrument_id == instrument.id for known in snapshot.positions):
            raise LedgerError(
                translate("The holdings list {value} twice.", value=instrument.isin)
            )
        snapshot.positions.append(
            PortfolioHoldingSnapshotPosition(
                instrument_id=instrument.id,
                instrument=instrument,
                quantity_e8=position.quantity_e8,
                cost_cents=position.cost_cents,
            )
        )
    db.add(snapshot)
    db.flush()
    return snapshot


def delete_snapshot(db: Session, user_id: int, snapshot_id: int) -> None:
    """Delete a snapshot and so its derived entries. Never refused: its
    differences reappear as later entries say. Flushes; the caller commits."""
    snapshot = db.get(PortfolioHoldingSnapshot, snapshot_id)
    if snapshot is None or snapshot.user_id != user_id:
        raise PortfolioNotFoundError("Holdings not found")
    db.delete(snapshot)
    db.flush()
