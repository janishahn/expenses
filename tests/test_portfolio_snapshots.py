"""Holdings snapshots from bank files and the entries the ledger derives from
them and from gaps (`ledger.derive_entries`)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_market_data import _user

from expenses.db.models import (
    Base,
    Instrument,
    PortfolioAccount,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioPreference,
    PortfolioTransaction,
    PriceDaily,
    User,
)
from expenses.schemas import PortfolioTransactionIn
from expenses.services import market_data
from expenses.services.portfolio.analytics import (
    Ledger,
    derived_entries,
    holdings,
    load_ledger,
    performance,
    realized_gains,
)
from expenses.services.portfolio.ledger import (
    LedgerError,
    SnapshotImportedError,
    SnapshotPosition,
    create_snapshot,
    create_transaction,
    create_transactions,
    delete_snapshot,
    delete_transaction,
    depot_shortfalls,
    derive_entries,
    ledger_order,
    replay_depot,
    update_transaction,
)
from expenses.services.portfolio.valuation import PriceBook, Quote
from expenses.services.portfolio.vorabpauschale import estimate
from expenses.services.portfolio.year_summary import bookings_csv, year_summary

_WORLD_ISIN = "IE00B4L5Y983"
_SAP_ISIN = "DE0007164600"
_ALLIANZ_ISIN = "DE0008404005"


def _e8(shares: str) -> int:
    return int(Decimal(shares) * 10**8)


def _instruments() -> tuple[Instrument, Instrument, Instrument]:
    return tuple(
        Instrument(
            id=index,
            isin=isin,
            name=name,
            kind=kind,
            symbol_status="resolved",
            has_logo=False,
        )
        for index, (isin, name, kind) in enumerate(
            [
                (_WORLD_ISIN, "World", "etf"),
                (_SAP_ISIN, "SAP", "stock"),
                (_ALLIANZ_ISIN, "Allianz", "stock"),
            ],
            start=1,
        )
    )  # type: ignore[return-value]


class _Depot:
    """One depot's bookings and snapshots, unsaved, with ids in order."""

    def __init__(self) -> None:
        self.bookings: list[PortfolioTransaction] = []
        self.snapshots: list[PortfolioHoldingSnapshot] = []

    def book(
        self, kind: str, on: date, instrument: Instrument, shares: str, net: int = 0
    ) -> PortfolioTransaction:
        txn = PortfolioTransaction(
            id=len(self.bookings) + 1,
            user_id=1,
            account_id=1,
            kind=kind,
            occurred_on=on,
            instrument_id=instrument.id,
            instrument=instrument,
            quantity_e8=_e8(shares),
            gross_cents=abs(net),
            fee_cents=0,
            tax_cents=0,
            net_cents=net,
        )
        self.bookings.append(txn)
        return txn

    def snapshot(
        self,
        on: date,
        positions: dict[Instrument, tuple[str, int]],
        decimals: int = 2,
    ) -> PortfolioHoldingSnapshot:
        snapshot = PortfolioHoldingSnapshot(
            id=len(self.snapshots) + 1,
            user_id=1,
            account_id=1,
            taken_on=on,
            quantity_decimals=decimals,
            positions=[
                PortfolioHoldingSnapshotPosition(
                    instrument_id=instrument.id,
                    instrument=instrument,
                    quantity_e8=_e8(shares),
                    cost_cents=cost,
                )
                for instrument, (shares, cost) in positions.items()
            ],
        )
        self.snapshots.append(snapshot)
        return snapshot

    def entries(self) -> list[PortfolioTransaction]:
        return derive_entries(self.bookings, self.snapshots)

    def ledger(self) -> Ledger:
        transactions = [*self.bookings, *self.entries()]
        return Ledger(
            transactions,
            {
                txn.instrument.id: txn.instrument
                for txn in transactions
                if txn.instrument
            },
        )

    def summary(self) -> list[tuple]:
        """Each derived entry as (reason, day, ISIN, shares, cost, acquired, sale)."""
        return [
            (
                entry.reason,
                entry.occurred_on,
                entry.instrument.isin if entry.instrument else None,
                entry.quantity_e8,
                entry.carried_cost_cents,
                entry.carried_acquired_on,
                entry.sale_id,
            )
            for entry in sorted(self.entries(), key=ledger_order)
        ]


def _held(ledger: Ledger, on: date | None = None) -> dict[str, int]:
    held: dict[str, int] = {}
    for replay in ledger.replays(on).values():
        for instrument_id, lots in replay.lots.items():
            if quantity := sum(lot.quantity_e8 for lot in lots):
                held[ledger.instruments[instrument_id].isin] = quantity
    return held


def test_each_reason_reconciles_the_bookings_with_the_bank() -> None:
    world, sap, allianz = _instruments()
    depot = _Depot()
    depot.book("buy", date(2025, 3, 3), world, "5", -50_000)
    depot.book("buy", date(2025, 4, 1), allianz, "2", -20_000)
    snapshot = depot.snapshot(
        date(2026, 6, 30), {world: ("8", 90_000), sap: ("3", 30_000)}
    )
    sale = depot.book("sell", date(2026, 7, 10), sap, "5", 60_000)

    on = date(2026, 6, 30)
    assert depot.summary() == [
        # More at the bank than booked: the file's average cost, acquired at
        # the depot's first booking of it.
        ("not_in_history", on, _WORLD_ISIN, _e8("3"), 33_750, date(2025, 3, 3), None),
        # Never booked: the file's cost, held from January.
        ("starting_balance", on, _SAP_ISIN, _e8("3"), 30_000, date(2026, 1, 1), None),
        # Not listed by the bank.
        ("not_at_bank", on, _ALLIANZ_ISIN, _e8("2"), None, None, None),
        # A sale beyond the shares held, at an unknown cost.
        ("missing_shares", date(2026, 7, 10), _SAP_ISIN, _e8("2"), None, None, sale.id),
    ]
    entries = depot.entries()
    assert [entry.id for entry in entries] == [entry.id for entry in depot.entries()], (
        "ids are stable"
    )
    assert {entry.id for entry in entries} == {
        -(snapshot.id * 2**31 + world.id),
        -(snapshot.id * 2**31 + sap.id),
        -(snapshot.id * 2**31 + allianz.id),
        -sale.id,
    }

    ledger = depot.ledger()
    assert _held(ledger) == {_WORLD_ISIN: _e8("8")}
    out = derived_entries(ledger).entries
    # Newest first; a transfer out carries the FIFO cost it removes.
    assert [(entry.reason, entry.cost_cents) for entry in out] == [
        ("missing_shares", None),
        ("not_at_bank", 20_000),
        ("starting_balance", 30_000),
        ("not_in_history", 33_750),
    ]
    assert out[0].sale_id == sale.id
    assert out[1].snapshot_id == snapshot.id

    gains = realized_gains(ledger)
    [sold] = gains.sales
    assert (sold.cost_cents, sold.gain_cents) == (None, None)
    [year] = gains.years
    assert (year.gain_cents, year.unknown_cost_sales) == (0, 1)


def test_a_snapshot_applies_after_the_days_bookings() -> None:
    world, _, _ = _instruments()
    depot = _Depot()
    depot.book("buy", date(2026, 3, 31), world, "4", -40_000)
    sale = depot.book("sell", date(2026, 3, 31), world, "5", 50_000)
    depot.book("buy", date(2026, 4, 1), world, "1", -10_000)
    depot.snapshot(date(2026, 3, 31), {world: ("10", 100_000)})

    # The buy, the shortfall just before the sale, the sale, then the bank's
    # end of day; the next day's buy comes after.
    order = [
        txn.reason or txn.kind
        for txn in sorted([*depot.bookings, *depot.entries()], key=ledger_order)
    ]
    assert order == ["buy", "missing_shares", "sell", "not_in_history", "buy"]
    [missing, extra] = depot.entries()
    assert (missing.quantity_e8, missing.sale_id) == (_e8("1"), sale.id)
    assert extra.quantity_e8 == _e8("10")
    assert _held(depot.ledger()) == {_WORLD_ISIN: _e8("11")}


def test_each_snapshot_sees_the_entries_of_the_earlier_ones() -> None:
    world, sap, _ = _instruments()
    depot = _Depot()
    depot.snapshot(date(2025, 12, 31), {world: ("10", 100_000)})
    depot.snapshot(date(2026, 6, 30), {world: ("12", 130_000)})
    depot.snapshot(date(2026, 9, 30), {sap: ("1", 10_000)})
    # Two files of one day apply in the order they came.
    depot.snapshot(date(2026, 12, 31), {sap: ("1", 10_000)})
    depot.snapshot(date(2026, 12, 31), {sap: ("2", 21_000)})

    assert depot.summary() == [
        (
            "starting_balance",
            date(2025, 12, 31),
            _WORLD_ISIN,
            _e8("10"),
            100_000,
            date(2025, 1, 1),
            None,
        ),
        (
            "not_in_history",
            date(2026, 6, 30),
            _WORLD_ISIN,
            _e8("2"),
            21_667,
            date(2025, 12, 31),
            None,
        ),
        ("not_at_bank", date(2026, 9, 30), _WORLD_ISIN, _e8("12"), None, None, None),
        (
            "starting_balance",
            date(2026, 9, 30),
            _SAP_ISIN,
            _e8("1"),
            10_000,
            date(2026, 1, 1),
            None,
        ),
        (
            "not_in_history",
            date(2026, 12, 31),
            _SAP_ISIN,
            _e8("1"),
            10_500,
            date(2026, 1, 1),
            None,
        ),
    ]
    assert _held(depot.ledger()) == {_SAP_ISIN: _e8("2")}


def test_older_bookings_absorb_a_starting_balance_without_counting_twice() -> None:
    world, _, _ = _instruments()
    depot = _Depot()
    on = date(2026, 6, 30)
    depot.snapshot(on, {world: ("10", 120_000)})
    assert depot.summary() == [
        (
            "starting_balance",
            on,
            _WORLD_ISIN,
            _e8("10"),
            120_000,
            date(2026, 1, 1),
            None,
        )
    ]

    # Older statements arrive later: what they book leaves the rest unknown.
    depot.book("buy", date(2025, 5, 2), world, "4", -40_000)
    assert depot.summary() == [
        ("not_in_history", on, _WORLD_ISIN, _e8("6"), 72_000, date(2025, 5, 2), None)
    ]
    assert _held(depot.ledger()) == {_WORLD_ISIN: _e8("10")}

    depot.book("buy", date(2025, 8, 1), world, "6", -66_000)
    assert depot.summary() == []
    ledger = depot.ledger()
    assert _held(ledger) == {_WORLD_ISIN: _e8("10")}
    [replay] = ledger.replays().values()
    assert sum(lot.cost_cents for lot in replay.lots[world.id]) == 106_000


@pytest.mark.parametrize(
    ("decimals", "bank", "booked", "expected"),
    [
        # Within the file's last decimal, either way: the bank's figure.
        (2, "9.99", "9.994", None),
        (2, "9.99", "9.9999", None),
        # A full unit off: the exact difference.
        (2, "9.99", "9.98", ("not_in_history", "0.01")),
        (3, "9.990", "9.994", ("not_at_bank", "0.004")),
        (0, "10", "10.4", None),
    ],
)
def test_quantities_compare_at_the_files_precision(
    decimals, bank, booked, expected
) -> None:
    world, _, _ = _instruments()
    depot = _Depot()
    depot.book("buy", date(2026, 1, 5), world, booked, -100_000)
    depot.snapshot(date(2026, 6, 30), {world: (bank, 99_900)}, decimals)
    assert [(entry.reason, entry.quantity_e8) for entry in depot.entries()] == (
        [(expected[0], _e8(expected[1]))] if expected else []
    )


def test_a_security_the_file_does_not_list_is_gone_however_few_shares() -> None:
    world, _, _ = _instruments()
    depot = _Depot()
    depot.book("buy", date(2026, 1, 5), world, "0.75", -15_000)
    depot.snapshot(date(2026, 6, 30), {}, decimals=0)
    assert [(entry.reason, entry.quantity_e8) for entry in depot.entries()] == [
        ("not_at_bank", _e8("0.75"))
    ]


def test_a_shortfall_the_file_rounded_away_is_no_gap() -> None:
    world, sap, _ = _instruments()
    depot = _Depot()
    depot.snapshot(date(2026, 6, 30), {world: ("9.99", 99_900), sap: ("1", 10_000)})
    # The bank lists 2 decimals; the savings plan holds 9.994.
    sale = depot.book("sell", date(2026, 8, 3), world, "9.994", 110_000)
    # A shortfall of a full unit or more is a gap.
    gap = depot.book("sell", date(2026, 8, 4), sap, "1.5", 15_000)

    reasons = [(entry.reason, entry.quantity_e8) for entry in depot.entries()]
    assert reasons == [
        ("starting_balance", _e8("9.99")),
        ("starting_balance", _e8("1")),
        ("rounding", _e8("0.004")),
        ("missing_shares", _e8("0.5")),
    ]
    ledger = depot.ledger()
    # Quiet: no entry to act on, and a known cost at the file's average.
    assert [entry.reason for entry in derived_entries(ledger).entries] == [
        "missing_shares",
        "starting_balance",
        "starting_balance",
    ]
    by_sale = {sold.transaction_id: sold for sold in realized_gains(ledger).sales}
    assert by_sale[sale.id].cost_cents == 99_940
    assert by_sale[sale.id].gain_cents == 110_000 - 99_940
    assert by_sale[gap.id].cost_cents is None


def test_a_starting_balance_is_held_from_january_for_the_vorabpauschale() -> None:
    world, _, _ = _instruments()
    from_snapshot = _Depot()
    from_snapshot.snapshot(date(2026, 6, 30), {world: ("100", 1_000_000)})
    bought = _Depot()
    bought.book("buy", date(2025, 6, 1), world, "100", -1_000_000)
    book = PriceBook(
        {
            world.id: {
                on: Quote(euros * 10**6, on, "close")
                for on, euros in [
                    (date(2025, 12, 30), 99),
                    (date(2026, 1, 2), 100),
                    (date(2026, 12, 30), 110),
                ]
            }
        }
    )
    [row] = estimate(from_snapshot.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    [reference] = estimate(bought.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    assert row.vorabpauschale_cents == reference.vorabpauschale_cents == 22_400


def test_returns_start_at_the_snapshot_and_skip_a_never_priced_position() -> None:
    world, sap, _ = _instruments()
    on, next_day = date(2026, 3, 2), date(2026, 3, 3)
    book = PriceBook(
        {
            world.id: {
                on: Quote(100_000_000, on, "close"),
                next_day: Quote(110_000_000, next_day, "close"),
            }
        }
    )

    def result(positions):
        depot = _Depot()
        depot.snapshot(on, positions)
        ledger = depot.ledger()
        return ledger, performance(ledger, book, None, next_day)

    _, alone = result({world: ("10", 90_000)})
    ledger, with_unpriced = result({world: ("10", 90_000), sap: ("5", 50_000)})
    # The shares enter at their value on the snapshot day: no return that day.
    assert alone.start == on
    assert [point.ttwror for point in alone.points] == [0.0, pytest.approx(0.1)]
    assert (alone.flow_cents, alone.gain_cents) == (100_000, 10_000)
    # A position never bought and never priced stays out of the returns.
    assert with_unpriced.model_dump(exclude={"unpriced"}) == alone.model_dump(
        exclude={"unpriced"}
    )
    [unpriced] = holdings(ledger, book, next_day).unpriced
    assert (unpriced.instrument.isin, unpriced.cost_cents) == (_SAP_ISIN, 50_000)


def test_missing_shares_and_income_before_any_shares_move_no_return() -> None:
    world, sap, allianz = _instruments()
    on, next_day = date(2026, 3, 2), date(2026, 3, 3)
    book = PriceBook(
        {
            instrument.id: {
                day: Quote(price, day, "close")
                for day, price in ((on, 100_000_000), (next_day, price))
            }
            for instrument, price in (
                (world, 100_000_000),
                (sap, 120_000_000),
                (allianz, 50_000_000),
            )
        }
    )
    depot = _Depot()
    depot.book("buy", on, world, "10", -100_000)
    # Sold for €100 a share, all of them missing, closing at €120.
    depot.book("sell", next_day, sap, "10", 100_000)
    # Dividends before the history shows any shares, or on missing ones.
    depot.book("dividend", next_day, allianz, "0", 5_000)
    depot.book("dividend", next_day, sap, "0", 2_000)

    result = performance(depot.ledger(), book, None, next_day)
    assert [point.ttwror for point in result.points] == [0.0, 0.0]
    assert (result.flow_cents, result.gain_cents) == (93_000, 7_000)


def test_a_never_priced_close_with_missing_shares_settles_its_cash() -> None:
    _, sap, _ = _instruments()
    depot = _Depot()
    depot.book("sell", date(2026, 3, 2), sap, "1", 50_000)
    depot.book("buy", date(2026, 4, 1), sap, "1", -10_000)
    depot.book("sell", date(2026, 5, 4), sap, "1", 13_000)

    result = performance(depot.ledger(), PriceBook({}), None, date(2026, 5, 4))
    assert (result.flow_cents, result.gain_cents) == (-3_000, 3_000)


def test_the_year_summary_leaves_unknown_costs_out_and_counts_them() -> None:
    world, sap, _ = _instruments()
    depot = _Depot()
    depot.book("buy", date(2026, 1, 5), world, "2", -20_000)
    unknown = depot.book("sell", date(2026, 3, 2), world, "5", 60_000)
    depot.book("buy", date(2026, 1, 5), sap, "1", -10_000)
    depot.book("sell", date(2026, 4, 1), sap, "1", 12_000)

    summary = year_summary(depot.ledger(), 2026)
    assert (summary.realized_gain_cents, summary.unknown_cost_sales) == (2_000, 1)
    assert [
        (kind.kind, kind.sales, kind.unknown_cost_sales) for kind in summary.kinds
    ] == [("etf", 1, 1), ("stock", 1, 0)]
    closed = {position.instrument.isin: position for position in summary.closed}
    world_closed = closed[_WORLD_ISIN]
    assert (
        world_closed.proceeds_cents,
        world_closed.cost_cents,
        world_closed.realized_gain_cents,
        world_closed.result_cents,
    ) == (60_000, None, None, None)
    assert closed[_SAP_ISIN].result_cents == 2_000
    rows = "".join(bookings_csv(summary, {1: "Depot"})).splitlines()
    [sale_row] = [row for row in rows if "2026-03-02" in row]
    assert sale_row.endswith(",,"), "no Cost and Gain for an unknown cost"
    assert unknown.id in summary.sales


def test_derived_transfers_are_never_shares_in_transit() -> None:
    world, _, _ = _instruments()
    depot = _Depot()
    depot.book("buy", date(2025, 3, 3), world, "10", -100_000)
    depot.book("sell", date(2025, 12, 1), world, "5", 60_000)
    # The bank holds none at the end of the year, and a sale follows in January.
    depot.snapshot(date(2025, 12, 30), {})
    depot.book("sell", date(2026, 1, 4), world, "2", 30_000)

    [december] = year_summary(depot.ledger(), 2025).closed
    assert (december.closed_on, december.realized_gain_cents) == (
        date(2025, 12, 30),
        10_000,
    )
    [january] = year_summary(depot.ledger(), 2026).closed
    assert (january.proceeds_cents, january.result_cents) == (30_000, None)


def test_replays_with_derived_entries_never_run_short() -> None:
    world, sap, _ = _instruments()
    depot = _Depot()
    depot.book("sell", date(2026, 1, 2), world, "3", 30_000)
    depot.snapshot(date(2026, 1, 31), {sap: ("2", 20_000)})
    depot.book("transfer_out", date(2026, 2, 2), sap, "4")
    with pytest.raises(LedgerError):
        replay_depot(depot.bookings)
    replay = replay_depot([*depot.bookings, *depot.entries()])
    assert [disposal.cost_cents for disposal in replay.disposals] == [None, None]


@settings(max_examples=200, deadline=None)
@given(
    trades=st.lists(
        st.tuples(
            st.integers(0, 30),
            st.sampled_from(["buy", "sell", "transfer_out"]),
            st.integers(0, 1),
            st.integers(1, 10**9),
        ),
        max_size=12,
    ),
    snapshots=st.lists(
        st.tuples(
            st.integers(0, 30),
            st.integers(0, 3),
            st.lists(st.integers(0, 10**9), min_size=2, max_size=2),
        ),
        max_size=3,
    ),
)
def test_derived_entries_close_every_gap_and_match_each_snapshot(
    trades, snapshots
) -> None:
    instruments = _instruments()[:2]
    depot = _Depot()
    start = date(2026, 1, 1)
    for day, kind, which, quantity in trades:
        depot.book(kind, start + timedelta(days=day), instruments[which], "0")
        depot.bookings[-1].quantity_e8 = quantity
        depot.bookings[-1].net_cents = (
            -1 if kind == "buy" else (1 if kind == "sell" else 0)
        )
    for day, decimals, quantities in snapshots:
        unit = 10 ** (8 - decimals)
        depot.snapshot(
            start + timedelta(days=day),
            {
                instrument: (str(Decimal(quantity // unit * unit) / 10**8), 1_000)
                for instrument, quantity in zip(instruments, quantities, strict=True)
                if quantity // unit
            },
            decimals,
        )
    ledger = depot.ledger()
    replay_depot(ledger.transactions)
    # At the end of the last snapshot's day, the depot holds what the bank
    # reported, within the file's last decimal.
    if depot.snapshots:
        last = max(
            depot.snapshots, key=lambda snapshot: (snapshot.taken_on, snapshot.id)
        )
        bank = {
            position.instrument.isin: position.quantity_e8
            for position in last.positions
        }
        held = _held(ledger, last.taken_on)
        unit = 10 ** (8 - last.quantity_decimals)
        for isin in set(bank) | set(held):
            assert abs(held.get(isin, 0) - bank.get(isin, 0)) < unit


# Stored depots


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    event.listen(
        engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    with sessionmaker(engine, autoflush=False, expire_on_commit=False)() as session:
        yield session


def _trade(
    account: PortfolioAccount, kind: str, on: date, shares: int, **fields
) -> PortfolioTransactionIn:
    amount = shares * 10_000
    return PortfolioTransactionIn(
        account_id=account.id,
        kind=kind,
        occurred_on=on,
        isin=_WORLD_ISIN,
        quantity_e8=shares * 10**8,
        price_micros=100_000_000,
        gross_cents=amount,
        net_cents=-amount if kind == "buy" else amount,
        **fields,
    )


def _snapshot(db: Session, account: PortfolioAccount, shares: int = 10):
    return create_snapshot(
        db,
        account.user_id,
        account.id,
        taken_on=date(2026, 1, 31),
        source="consorsbank_csv",
        content_hash=f"{shares:064d}",
        quantity_decimals=2,
        positions=[SnapshotPosition(_WORLD_ISIN, shares * 10**8, shares * 9_000)],
    )


def test_a_manual_change_may_not_open_a_gap_but_an_import_may(db) -> None:
    account = _user(db)
    user_id = account.user_id
    snapshot = _snapshot(db, account)
    whole = create_transaction(
        db, user_id, _trade(account, "sell", date(2026, 2, 2), 10)
    )
    db.commit()
    with pytest.raises(SnapshotImportedError):
        _snapshot(db, account)
    with pytest.raises(LedgerError, match="exceeds the 0 held"):
        create_transaction(db, user_id, _trade(account, "sell", date(2026, 2, 3), 1))
    db.rollback()

    [imported] = create_transactions(
        db, user_id, [(_trade(account, "sell", date(2026, 2, 4), 2), "csv", "h")]
    )
    db.commit()
    assert depot_shortfalls(db, {account.id}) == {imported.id: 2 * 10**8}
    # An edit that keeps the gap as it is, is fine; one that widens it or moves
    # it to another security is not.
    update_transaction(
        db,
        user_id,
        imported.id,
        _trade(account, "sell", date(2026, 2, 4), 2, note="From the bank"),
    )
    db.commit()
    with pytest.raises(LedgerError, match="exceeds the 0 held"):
        update_transaction(
            db, user_id, imported.id, _trade(account, "sell", date(2026, 2, 4), 3)
        )
    db.rollback()
    with pytest.raises(LedgerError, match="exceeds the 0 held"):
        update_transaction(
            db,
            user_id,
            imported.id,
            _trade(account, "sell", date(2026, 2, 4), 2).model_copy(
                update={"isin": _SAP_ISIN}
            ),
        )
    db.rollback()

    buy = create_transaction(db, user_id, _trade(account, "buy", date(2026, 3, 2), 5))
    create_transaction(db, user_id, _trade(account, "sell", date(2026, 3, 3), 5))
    db.commit()
    with pytest.raises(LedgerError, match="exceeds the 0 held"):
        delete_transaction(db, user_id, buy.id)
    db.rollback()
    # Removing a sale closes a gap; removing the bank's file is never refused.
    delete_transaction(db, user_id, whole.id)
    db.commit()
    assert depot_shortfalls(db, {account.id}) == {}
    delete_snapshot(db, user_id, snapshot.id)
    db.commit()
    assert depot_shortfalls(db, {account.id}) == {imported.id: 2 * 10**8}


def test_a_snapshot_only_security_is_the_users_tracked_and_never_stored_twice(
    db,
) -> None:
    account = _user(db)
    snapshot = _snapshot(db, account)
    db.commit()
    [position] = snapshot.positions
    rows = db.scalar(select(func.count()).select_from(PortfolioTransaction))
    ledger = load_ledger(db, account.user_id)
    assert [entry.reason for entry in ledger.transactions] == ["starting_balance"]
    db.commit()
    assert db.scalar(select(func.count()).select_from(PortfolioTransaction)) == rows

    [tracked] = [
        item
        for item in market_data._tracked_instruments(db)
        if item.instrument_id == position.instrument_id
    ]
    assert (tracked.earliest, tracked.held) == (date(2026, 1, 31), True)
    assert market_data._earliest_transaction(db, position.instrument_id) == date(
        2026, 1, 31
    )
    # Bought, then a newer file without it: no longer held.
    create_transaction(db, account.user_id, _trade(account, "buy", date(2026, 2, 2), 5))
    create_snapshot(
        db,
        account.user_id,
        account.id,
        taken_on=date(2026, 3, 31),
        source="consorsbank_csv",
        content_hash="f" * 64,
        quantity_decimals=2,
        positions=[],
    )
    db.commit()
    [tracked] = [
        item
        for item in market_data._tracked_instruments(db)
        if item.instrument_id == position.instrument_id
    ]
    assert not tracked.held


def test_a_position_with_missing_shares_stays_tracked(db) -> None:
    account = _user(db)
    [sale, _] = create_transactions(
        db,
        account.user_id,
        [
            (_trade(account, "sell", date(2026, 2, 2), 10), "csv", "a"),
            (_trade(account, "buy", date(2026, 3, 2), 10), "csv", "b"),
        ],
    )
    db.commit()

    def held() -> bool:
        [tracked] = [
            item
            for item in market_data._tracked_instruments(db)
            if item.instrument_id == sale.instrument_id
        ]
        return tracked.held

    assert held()
    create_transactions(
        db,
        account.user_id,
        [(_trade(account, "sell", date(2026, 4, 1), 10), "csv", "c")],
    )
    db.commit()
    assert not held()


def test_snapshots_and_derived_entries_over_the_api(
    api_client: TestClient, csrf_headers: dict[str, str], db_session
) -> None:
    user_id = db_session.scalar(select(User.id))
    account = PortfolioAccount(user_id=user_id, name="Bank")
    db_session.add(account)
    db_session.flush()
    snapshot = _snapshot(db_session, account)
    db_session.commit()
    instrument_id = snapshot.positions[0].instrument_id

    listed = api_client.get(f"/api/portfolio/accounts/{account.id}/snapshots").json()
    [shown] = listed["snapshots"]
    assert (shown["taken_on"], shown["quantity_decimals"]) == ("2026-01-31", 2)
    assert [
        (
            position["instrument"]["isin"],
            position["quantity_e8"],
            position["cost_cents"],
        )
        for position in shown["positions"]
    ] == [(_WORLD_ISIN, 10 * 10**8, 90_000)]
    # The security is the user's though nothing is booked.
    assert (
        api_client.get(
            f"/api/portfolio/instruments/{instrument_id}/manual-prices"
        ).status_code
        == 200
    )
    [entry] = api_client.get(
        "/api/portfolio/derived-entries", params={"depot_id": account.id}
    ).json()["entries"]
    assert entry == {
        "id": -(snapshot.id * 2**31 + instrument_id),
        "account_id": account.id,
        "reason": "starting_balance",
        "kind": "transfer_in",
        "occurred_on": "2026-01-31",
        "instrument": entry["instrument"],
        "quantity_e8": 10 * 10**8,
        "cost_cents": 90_000,
        "acquired_on": "2026-01-01",
        "snapshot_id": snapshot.id,
        "sale_id": None,
    }
    assert (
        api_client.delete(
            f"/api/portfolio/snapshots/{snapshot.id}", headers=csrf_headers
        ).status_code
        == 200
    )
    assert api_client.get("/api/portfolio/derived-entries").json() == {"entries": []}
    assert (
        api_client.delete(
            f"/api/portfolio/snapshots/{snapshot.id}", headers=csrf_headers
        ).status_code
        == 404
    )


def test_a_depot_turned_paper_drops_its_bank_number(
    api_client: TestClient, csrf_headers: dict[str, str], db_session
) -> None:
    user_id = db_session.scalar(select(User.id))
    account = PortfolioAccount(user_id=user_id, name="Bank", depot_number="0123456789")
    db_session.add(account)
    db_session.commit()
    response = api_client.put(
        f"/api/portfolio/accounts/{account.id}",
        headers=csrf_headers,
        json={"name": "Bank", "kind": "paper"},
    )
    assert response.status_code == 200
    db_session.refresh(account)
    assert (account.kind, account.depot_number) == ("paper", None)


def test_a_depot_with_imported_holdings_is_not_deleted(
    api_client: TestClient, csrf_headers: dict[str, str], db_session
) -> None:
    user_id = db_session.scalar(select(User.id))
    account = PortfolioAccount(user_id=user_id, name="Bank")
    db_session.add(account)
    db_session.flush()
    create_snapshot(
        db_session,
        user_id,
        account.id,
        taken_on=date(2026, 3, 2),
        source="consorsbank_csv",
        content_hash="a" * 64,
        quantity_decimals=2,
        positions=[SnapshotPosition("IE00B4L5Y983", _e8("3"), 30_000)],
    )
    db_session.commit()
    response = api_client.delete(
        f"/api/portfolio/accounts/{account.id}", headers=csrf_headers
    )
    assert response.status_code == 409
    assert db_session.get(PortfolioAccount, account.id) is not None


def test_every_report_reads_depots_built_from_snapshots(
    api_client: TestClient, db_session
) -> None:
    db = db_session
    user_id = db.scalar(select(User.id))
    alone = PortfolioAccount(user_id=user_id, name="Bank")
    mixed = PortfolioAccount(user_id=user_id, name="Mixed")
    db.merge(PortfolioPreference(user_id=user_id, portfolio_enabled=True))
    db.add_all([alone, mixed])
    db.flush()

    def snapshot(account, on, positions, content_hash):
        return create_snapshot(
            db,
            user_id,
            account.id,
            taken_on=on,
            source="consorsbank_csv",
            content_hash=content_hash * 64,
            quantity_decimals=2,
            positions=[
                SnapshotPosition(isin, _e8(shares), cost)
                for isin, shares, cost in positions
            ],
        )

    def book(account, kind, on, isin, shares):
        amount = int(Decimal(shares) * 10_000)
        return create_transactions(
            db,
            user_id,
            [
                (
                    PortfolioTransactionIn(
                        account_id=account.id,
                        kind=kind,
                        occurred_on=on,
                        isin=isin,
                        quantity_e8=_e8(shares),
                        price_micros=100_000_000,
                        gross_cents=amount,
                        net_cents=-amount if kind == "buy" else amount,
                    ),
                    "csv",
                    f"{account.id}{kind}{on}",
                )
            ],
        )[0]

    snapshot(alone, date(2026, 1, 30), [(_WORLD_ISIN, "10", 90_000)], "a")
    # All four reasons and a security that never has a price (SAP).
    book(mixed, "buy", date(2025, 3, 3), _ALLIANZ_ISIN, "2")
    book(mixed, "buy", date(2026, 2, 2), _SAP_ISIN, "0.5")
    snapshot(
        mixed,
        date(2026, 6, 30),
        [(_WORLD_ISIN, "3", 27_000), (_SAP_ISIN, "1", 10_000)],
        "b",
    )
    book(mixed, "sell", date(2026, 7, 10), _WORLD_ISIN, "5")
    world = db.scalar(select(Instrument).where(Instrument.isin == _WORLD_ISIN))
    allianz = db.scalar(select(Instrument).where(Instrument.isin == _ALLIANZ_ISIN))
    for instrument in (world, allianz):
        db.add_all(
            PriceDaily(instrument_id=instrument.id, trade_date=on, close_micros=close)
            for on, close in [
                (date(2025, 3, 3), 90_000_000),
                (date(2026, 1, 30), 100_000_000),
                (date(2026, 2, 2), 110_000_000),
            ]
        )
    db.commit()

    holdings_out = api_client.get(
        "/api/portfolio/holdings", params={"depot_id": alone.id}
    ).json()
    [held] = holdings_out["holdings"]
    assert held["value_cents"] == 110_000
    assert holdings_out["unpriced"] == []
    [lot] = held["accounts"][0]["lots"]
    assert (lot["acquired_on"], lot["reason"]) == ("2026-01-01", "starting_balance")
    performance_out = api_client.get(
        "/api/portfolio/performance", params={"depot_id": alone.id}
    ).json()
    assert performance_out["start"] == "2026-01-30"
    assert performance_out["ttwror"] == pytest.approx(0.1)

    reasons = [
        entry["reason"]
        for entry in api_client.get(
            "/api/portfolio/derived-entries", params={"depot_id": mixed.id}
        ).json()["entries"]
    ]
    assert sorted(reasons) == [
        "missing_shares",
        "not_at_bank",
        "not_in_history",
        "starting_balance",
    ]
    for scope in ({}, {"depot_id": mixed.id}):
        for path in (
            "holdings",
            "performance",
            "returns",
            "realized-gains",
            "dividends",
            "fees-and-taxes",
            "net-worth",
            "intraday",
            "derived-entries",
        ):
            response = api_client.get(f"/api/portfolio/{path}", params=scope)
            assert response.status_code == 200, (path, response.text)
    for path, params in (
        ("price-on", {"isin": _WORLD_ISIN, "on": "2026-02-02"}),
        ("year-summary", {"year": 2026}),
        ("year-summary.csv", {"year": 2026}),
        ("year-summary.csv", {"year": 2026, "table": "closed"}),
        ("vorabpauschale", {"year": 2026}),
        ("dividend-income", {}),
        ("allocation/tags", {"invest_cents": 100_000}),
    ):
        response = api_client.get(f"/api/portfolio/{path}", params=params)
        assert response.status_code == 200, (path, response.text)
    summary = api_client.get("/api/portfolio/year-summary", params={"year": 2026})
    assert summary.json()["unknown_cost_sales"] == 1
