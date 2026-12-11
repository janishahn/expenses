"""Portfolio analytics, derived on request from the ledger and prices (plan §7).

Money is integer cents throughout. Returns are ratios, computed in Decimal for
the time-weighted return and in float for the money-weighted one (it needs
fractional powers), and sent as floats.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Container, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from functools import cached_property
from itertools import accumulate
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from expenses.core.clock import local_now
from expenses.core.periods import month_end
from expenses.db.models import (
    BalanceAnchor,
    Instrument,
    InstrumentSplit,
    PortfolioAccount,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioTransaction,
    Transaction,
    TransactionType,
)
from expenses.schemas.portfolio import (
    PortfolioAccountValueOut,
    PortfolioBenchmarkOut,
    PortfolioBenchmarkPointOut,
    PortfolioDerivedEntriesOut,
    PortfolioDerivedEntryOut,
    PortfolioDividendMonthOut,
    PortfolioDividendsOut,
    PortfolioFeesTaxesOut,
    PortfolioFeesTaxesYearOut,
    PortfolioHoldingAccountOut,
    PortfolioHoldingGainOut,
    PortfolioHoldingOut,
    PortfolioHoldingsOut,
    PortfolioIncomeByInstrumentOut,
    PortfolioInstrumentOut,
    PortfolioIntradayOut,
    PortfolioIntradayPointOut,
    PortfolioKindValueOut,
    PortfolioLotOut,
    PortfolioNetWorthOut,
    PortfolioNetWorthPointOut,
    PortfolioPerformanceOut,
    PortfolioPerformancePointOut,
    PortfolioPeriodReturnOut,
    PortfolioPricedFromOut,
    PortfolioPriceOut,
    PortfolioRealizedGainOut,
    PortfolioRealizedGainsOut,
    PortfolioRealizedYearOut,
    PortfolioReturnsOut,
    PortfolioSplitOut,
    PortfolioStaleOut,
    PortfolioUnpricedOut,
)
from expenses.services import market_data
from expenses.services.portfolio.cfds import Cfds, load_cfds
from expenses.services.portfolio.ledger import (
    SAME_SPLIT,
    DepotReplay,
    Lot,
    derive_entries,
    dividend_gross_cents,
    ledger_order,
    replay_depot,
)
from expenses.services.portfolio.valuation import (
    PriceBook,
    Quote,
    is_stale,
    value_cents,
)


@dataclass
class Split:
    """One split of an instrument: on the market's day, or without one on the
    earliest booking of it; with the day each depot booked it."""

    on: date
    # New shares per old.
    ratio: Fraction
    market: bool
    booked: dict[int, date] = field(default_factory=dict)


@dataclass
class Ledger:
    transactions: list[PortfolioTransaction]
    instruments: dict[int, Instrument]
    # Split bookings of the user's real depots outside the scope: shares moved from
    # one arrive in the new units (see `units`).
    other_splits: list[PortfolioTransaction] = field(default_factory=list)
    # The splits Yahoo reports per instrument, by day.
    market_splits: dict[int, list[tuple[date, Fraction]]] = field(default_factory=dict)
    # A paper depot's CFDs; a scope of real depots has none.
    cfds: Cfds = field(default_factory=Cfds)

    @property
    def instrument_ids(self) -> set[int]:
        return set(self.instruments)

    def replays(self, through: date | None = None) -> dict[int, DepotReplay]:
        """Replay each depot, with bookings up to a date when one is given."""
        by_account: dict[int, list[PortfolioTransaction]] = defaultdict(list)
        for txn in self.transactions:
            if through is None or txn.occurred_on <= through:
                by_account[txn.account_id].append(txn)
        return {
            account_id: replay_depot(txns) for account_id, txns in by_account.items()
        }

    @cached_property
    def splits(self) -> dict[int, list[Split]]:
        """The splits per instrument by day, each once however many depots
        booked it. Brokers book a split days apart, so a booking belongs to the
        nearest market split of its ratio the depot has not booked: any before
        it that came after the depot's first shares, or one within `SAME_SPLIT`
        after it; else to another booking's split of its ratio within
        `SAME_SPLIT`."""
        splits = {
            instrument_id: [Split(on, ratio, True) for on, ratio in reported]
            for instrument_id, reported in self.market_splits.items()
        }
        # When each depot in scope first got shares; other depots' are unknown.
        first_held: dict[tuple[int, int | None], date] = {}
        for txn in self.transactions:
            if txn.kind in ("buy", "transfer_in"):
                position = (txn.account_id, txn.instrument_id)
                first_held[position] = min(
                    first_held.get(position, txn.occurred_on), txn.occurred_on
                )
        bookings = [
            txn
            for txn in [*self.transactions, *self.other_splits]
            if txn.kind == "split"
        ]
        for txn in sorted(bookings, key=lambda txn: txn.occurred_on):
            assert txn.instrument_id is not None
            assert txn.split_numerator is not None
            assert txn.split_denominator is not None
            ratio = Fraction(txn.split_numerator, txn.split_denominator)
            known = splits.setdefault(txn.instrument_id, [])
            held_from = first_held.get((txn.account_id, txn.instrument_id))
            open_ = [
                split
                for split in known
                if split.ratio == ratio and txn.account_id not in split.booked
            ]
            reported = [
                split
                for split in open_
                if split.market
                and (held_from is None or split.on > held_from)
                and split.on - txn.occurred_on <= SAME_SPLIT
            ]
            split = min(
                reported,
                key=lambda split: abs(split.on - txn.occurred_on),
                default=None,
            )
            if split is None:
                split = next(
                    (
                        split
                        for split in open_
                        if not split.market
                        and abs(txn.occurred_on - split.on) <= SAME_SPLIT
                    ),
                    None,
                )
            if split is None:
                split = Split(txn.occurred_on, ratio, False)
                known.append(split)
            split.booked[txn.account_id] = txn.occurred_on
        for known in splits.values():
            known.sort(key=lambda split: split.on)
        return splits

    def units(
        self, instrument_id: int, day: date, account_id: int | None = None
    ) -> Fraction:
        """New shares per original share at the end of `day`: for prices by the
        market's days of the splits, for a depot's shares by the days it booked
        them. A depot without a booking counts a split from its day: shares moved
        in after it arrive in the new units, and a depot that held into it shows
        `pending_split` until it books it."""
        units = Fraction(1)
        for split in self.splits.get(instrument_id, ()):
            on = (
                split.on
                if account_id is None
                else split.booked.get(account_id, split.on)
            )
            if on <= day:
                units *= split.ratio
        return units

    def split_gap(self, account_id: int, instrument_id: int, day: date) -> Split | None:
        """A split the depot books on another day than the market's, with `day`
        from the earlier of the two to before the later: the depot's shares and
        the market's are then in different units."""
        for split in self.splits.get(instrument_id, ()):
            booked_on = split.booked.get(account_id)
            if booked_on is not None and (
                min(split.on, booked_on) <= day < max(split.on, booked_on)
            ):
                return split
        return None

    def per_share(
        self, account_id: int, instrument_id: int, priced_on: date, counted_on: date
    ) -> tuple[int, int]:
        """The `split` for `value_cents` that puts a price of `priced_on` in the
        units of a depot's shares of `counted_on`."""
        if instrument_id not in self.splits:
            return 1, 1
        ratio = self.units(instrument_id, counted_on, account_id) / self.units(
            instrument_id, priced_on
        )
        return ratio.numerator, ratio.denominator


def price_in_units(
    ledger: Ledger, instrument_id: int, micros: int, on: date, through: date
) -> Decimal:
    """A price of `on` in the share units of `through`, by the market's days of
    the splits."""
    ratio = ledger.units(instrument_id, on) / ledger.units(instrument_id, through)
    return Decimal(micros) * ratio.numerator / ratio.denominator


def market_splits(
    db: Session, instrument_ids: Iterable[int]
) -> dict[int, list[tuple[date, Fraction]]]:
    splits: dict[int, list[tuple[date, Fraction]]] = defaultdict(list)
    for split in db.scalars(
        select(InstrumentSplit)
        .where(InstrumentSplit.instrument_id.in_(list(instrument_ids)))
        .order_by(InstrumentSplit.split_on)
    ):
        splits[split.instrument_id].append(
            (split.split_on, Fraction(split.numerator, split.denominator))
        )
    return dict(splits)


def load_ledger(db: Session, user_id: int, depot_id: int | None = None) -> Ledger:
    """The bookings of one depot, or of all real depots when `depot_id` is None,
    with the entries derived from them and the depots' holdings snapshots
    (see `ledger.derive_entries`).

    A paper depot counts only on its own. The split bookings of the user's
    other real depots come along for `units`; a paper depot's never
    change real values.
    """
    in_scope = (
        PortfolioAccount.kind == "real"
        if depot_id is None
        else PortfolioAccount.id == depot_id
    )
    transactions = []
    other_splits = []
    for txn, scoped in db.execute(
        select(PortfolioTransaction, in_scope)
        .join(PortfolioAccount, PortfolioAccount.id == PortfolioTransaction.account_id)
        .options(selectinload(PortfolioTransaction.instrument))
        .where(
            PortfolioTransaction.user_id == user_id,
            in_scope
            | (
                (PortfolioTransaction.kind == "split")
                & (PortfolioAccount.kind == "real")
            ),
        )
    ).tuples():
        (transactions if scoped else other_splits).append(txn)
    snapshots: dict[int, list[PortfolioHoldingSnapshot]] = defaultdict(list)
    for snapshot in db.scalars(
        select(PortfolioHoldingSnapshot)
        .join(
            PortfolioAccount, PortfolioAccount.id == PortfolioHoldingSnapshot.account_id
        )
        .options(
            selectinload(PortfolioHoldingSnapshot.positions).selectinload(
                PortfolioHoldingSnapshotPosition.instrument
            )
        )
        .where(PortfolioHoldingSnapshot.user_id == user_id, in_scope)
    ):
        snapshots[snapshot.account_id].append(snapshot)
    by_account: dict[int, list[PortfolioTransaction]] = defaultdict(list)
    for txn in transactions:
        by_account[txn.account_id].append(txn)
    for account_id in set(by_account) | set(snapshots):
        transactions += derive_entries(by_account[account_id], snapshots[account_id])
    instruments = {
        txn.instrument.id: txn.instrument
        for txn in transactions
        if txn.instrument is not None
    }
    return Ledger(
        transactions,
        instruments,
        other_splits,
        market_splits(db, instruments),
        load_cfds(db, user_id, depot_id) if depot_id is not None else Cfds(),
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return float(Decimal(numerator) / denominator)


def _price_out(
    quote: Quote, as_of: date, split: tuple[int, int] = (1, 1)
) -> PortfolioPriceOut:
    """`split` puts the price in other share units, as in `value_cents`: after
    a 4:1 split since the price, a quarter of it."""
    numerator, denominator = split
    price = Decimal(quote.price_micros) * denominator / numerator
    return PortfolioPriceOut(
        price_micros=int(price.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)),
        on=quote.on,
        at=quote.at,
        source=quote.source,
        stale=is_stale(quote.on, as_of),
    )


def _instrument_out(instrument: Instrument) -> PortfolioInstrumentOut:
    return PortfolioInstrumentOut.model_validate(instrument)


def held_positions(ledger: Ledger, day: date) -> dict[tuple[int, int], int]:
    """Shares per (depot, instrument) at the end of a day."""
    return {
        (account_id, instrument_id): quantity
        for account_id, replay in ledger.replays(day).items()
        for instrument_id, lots in replay.lots.items()
        if (quantity := sum(lot.quantity_e8 for lot in lots)) > 0
    }


def _symbols(ledger: Ledger, instrument_ids: set[int]) -> dict[str, list[int]]:
    """The instruments listed under each Yahoo symbol; several ISINs may share one."""
    symbols: dict[str, list[int]] = defaultdict(list)
    for instrument_id, instrument in ledger.instruments.items():
        if (
            instrument_id in instrument_ids
            and instrument.symbol_status == "resolved"
            and instrument.yahoo_symbol
        ):
            symbols[instrument.yahoo_symbol].append(instrument_id)
    return dict(symbols)


def live_quotes(ledger: Ledger, today: date) -> dict[int, Quote]:
    """The latest delayed intraday prices of the instruments held today.

    A stored close of the same day takes precedence (see `PriceBook`).
    """
    held = {instrument_id for _, instrument_id in held_positions(ledger, today)}
    symbols = _symbols(ledger, held)
    if not symbols:
        return {}
    live = {}
    for symbol, quote in market_data.intraday_quotes(symbols).items():
        on = quote.price_at.astimezone(market_data.BERLIN).date()
        # Not only today's: east of Berlin, the date changes during the session.
        if on <= today:
            for instrument_id in symbols[symbol]:
                live[instrument_id] = Quote(
                    quote.price_micros, on, "intraday", quote.price_at
                )
    return live


# Five trading sessions span at most two calendar weeks.
INTRADAY_WINDOW = timedelta(days=14)


def intraday(
    ledger: Ledger, book: PriceBook, today: date, range_: Literal["1d", "5d"]
) -> PortfolioIntradayOut:
    """Portfolio value at each 15-minute point of the last session or week.

    A position counts at the user's manual price for the day if there is one;
    else at its instrument's last point at or before the time on that day;
    before that day's first point at the latest price before the day (or,
    without one, at that first point); and on a day without points at the
    latest price on or before it, which `holdings` also uses. Quantities are
    those held at the end of each day. CFDs count at their daily closes: at the
    day's start at the day before's.
    """
    since = today - INTRADAY_WINDOW
    # Everything held in the window, which the five sessions fall into.
    held = {
        instrument_id
        for _, instrument_id in held_positions(ledger, since - timedelta(days=1))
    }
    held.update(
        instrument_id
        for replay in ledger.replays(today).values()
        for day, instrument_id, quantity in replay.quantities
        if day >= since and quantity > 0
    )
    symbols = _symbols(ledger, held)
    fetched = market_data.intraday_series(symbols, range_)
    # Times and prices per (instrument, Berlin day) in the window.
    sessions: dict[tuple[int, date], tuple[list[datetime], list[int]]] = defaultdict(
        lambda: ([], [])
    )
    for symbol, points in fetched.items():
        for at, price in sorted(points):
            day = at.astimezone(market_data.BERLIN).date()
            if day >= since:
                for instrument_id in symbols[symbol]:
                    times, prices = sessions[(instrument_id, day)]
                    times.append(at)
                    prices.append(price)
    moments = sorted({at for times, _ in sessions.values() for at in times})
    if range_ == "1d" and moments:
        # Cached symbols may still hold an earlier session.
        last_day = moments[-1].astimezone(market_data.BERLIN).date()
        moments = [
            at for at in moments if at.astimezone(market_data.BERLIN).date() == last_day
        ]
    positions_by_day: dict[date, dict[tuple[int, int], int]] = {}

    def value_at(at: datetime | None, day: date) -> int:
        """The value at a time of the day; at its start when `at` is None."""
        if day not in positions_by_day:
            positions_by_day[day] = held_positions(ledger, day)
        value = ledger.cfds.value_on(day if at is not None else day - timedelta(days=1))
        for (account_id, instrument_id), quantity in positions_by_day[day].items():
            times, prices = sessions.get((instrument_id, day), ([], []))
            index = bisect_right(times, at) - 1 if at is not None else -1
            manual = book.quote(instrument_id, day)
            # The day's prices, in the units of the depot's shares that day.
            same_day = ledger.per_share(account_id, instrument_id, day, day)
            if (
                at is not None
                and manual is not None
                and manual.on == day
                and manual.source == "manual"
            ):
                # The user's price for the day overrides Yahoo's, as in holdings.
                value += value_cents(quantity, manual.price_micros, same_day)
                continue
            if index >= 0:
                value += value_cents(quantity, prices[index], same_day)
                continue
            quote = book.previous(instrument_id, day) if at is None or times else None
            if quote is None and times:
                # First traded that day: until then, its first price.
                value += value_cents(quantity, prices[0], same_day)
                continue
            if quote is None:
                quote = book.quote(instrument_id, day)
            if quote is not None:
                value += value_cents(
                    quantity,
                    quote.price_micros,
                    ledger.per_share(account_id, instrument_id, quote.on, day),
                )
        return value

    points = [
        PortfolioIntradayPointOut(
            at=at, value_cents=value_at(at, at.astimezone(market_data.BERLIN).date())
        )
        for at in moments
    ]
    first_day = moments[0].astimezone(market_data.BERLIN).date() if moments else None
    return PortfolioIntradayOut(
        range=range_,
        previous_close_value_cents=(
            value_at(None, first_day) if first_day is not None else None
        ),
        points=points,
        unpriced=holdings(ledger, book, today).unpriced,
    )


def holdings(ledger: Ledger, book: PriceBook, as_of: date) -> PortfolioHoldingsOut:
    """Open positions on a date, valued at the latest price on or before it."""
    positions: dict[int, list[tuple[int, int, int, list[Lot]]]] = defaultdict(list)
    for account_id, replay in sorted(ledger.replays(as_of).items()):
        for instrument_id, lots in replay.lots.items():
            quantity = sum(lot.quantity_e8 for lot in lots)
            if quantity > 0:
                cost = sum(lot.cost_cents for lot in lots)
                positions[instrument_id].append(
                    (account_id, quantity, cost, list(lots))
                )
    held_by_day: dict[date, dict[tuple[int, int], int]] = {}

    def pending_split(
        instrument: Instrument, account_ids: list[int]
    ) -> PortfolioSplitOut | None:
        """The latest split depots held the instrument into without booking it,
        with those depots."""
        for split in reversed(ledger.splits.get(instrument.id, [])):
            if split.on > as_of:
                continue
            before = split.on - timedelta(days=1)
            if before not in held_by_day:
                held_by_day[before] = held_positions(ledger, before)
            unbooked = [
                account_id
                for account_id in account_ids
                if (account_id, instrument.id) in held_by_day[before]
                and (
                    (booked_on := split.booked.get(account_id)) is None
                    or booked_on > as_of
                )
            ]
            if unbooked:
                return PortfolioSplitOut(
                    on=split.on,
                    ratio=f"{split.ratio.numerator}:{split.ratio.denominator}",
                    account_ids=unbooked,
                )
        return None

    held: list[PortfolioHoldingOut] = []
    unpriced: list[PortfolioUnpricedOut] = []
    account_values: dict[int, int] = defaultdict(int)
    kind_values: dict[str | None, int] = defaultdict(int)
    for instrument_id, rows in positions.items():
        instrument = ledger.instruments[instrument_id]
        quantity = sum(row[1] for row in rows)
        cost = sum(row[2] for row in rows)
        quote = book.quote(instrument_id, as_of)
        if quote is None:
            unpriced.append(
                PortfolioUnpricedOut(
                    instrument=_instrument_out(instrument),
                    quantity_e8=quantity,
                    cost_cents=cost,
                )
            )
            continue
        previous = book.previous(instrument_id, quote.on)
        accounts = []
        for account_id, account_quantity, account_cost, lots in rows:
            split = ledger.per_share(account_id, instrument_id, quote.on, as_of)
            account_value = value_cents(account_quantity, quote.price_micros, split)
            lot_values = [
                value_cents(lot.quantity_e8, quote.price_micros, split)
                for lot in lots[:-1]
            ]
            lot_values.append(account_value - sum(lot_values))
            accounts.append(
                PortfolioHoldingAccountOut(
                    account_id=account_id,
                    quantity_e8=account_quantity,
                    cost_cents=account_cost,
                    value_cents=account_value,
                    lots=[
                        PortfolioLotOut.model_validate(
                            {
                                "acquired_on": lot.acquired_on,
                                "quantity_e8": lot.quantity_e8,
                                "cost_cents": lot.cost_cents,
                                "value_cents": lot_value,
                                "reason": lot.reason,
                            }
                        )
                        for lot, lot_value in zip(lots, lot_values, strict=True)
                    ],
                )
            )
        value = sum(account.value_cents for account in accounts)
        for account in accounts:
            account_values[account.account_id] += account.value_cents
        kind_values[instrument.kind] += value
        day_change = None
        if previous is not None:
            day_change = value - sum(
                value_cents(
                    account.quantity_e8,
                    previous.price_micros,
                    ledger.per_share(
                        account.account_id, instrument_id, previous.on, as_of
                    ),
                )
                for account in accounts
            )
        # The price in the market's shares of `as_of`.
        price_split = ledger.units(instrument_id, as_of) / ledger.units(
            instrument_id, quote.on
        )
        held.append(
            PortfolioHoldingOut(
                instrument=_instrument_out(instrument),
                quantity_e8=quantity,
                cost_cents=cost,
                price=_price_out(
                    quote,
                    as_of,
                    (price_split.numerator, price_split.denominator),
                ),
                value_cents=value,
                unrealized_gain_cents=value - cost,
                unrealized_return=_ratio(value - cost, cost),
                day_change_cents=day_change,
                pending_split=pending_split(
                    instrument, [account.account_id for account in accounts]
                ),
                accounts=accounts,
            )
        )
    held.sort(key=lambda holding: -holding.value_cents)
    # The day's change counts only prices of the latest day with a change: an
    # older price changed on an earlier day, a stale one long ago, and a first
    # price has nothing to change from.
    cfds = [
        ledger.cfds.out(cfd, as_of)
        for cfd in ledger.cfds.positions
        if ledger.cfds.is_open(cfd, as_of)
    ]
    change_on = max(
        [
            holding.price.on
            for holding in held
            if not holding.price.stale and holding.day_change_cents is not None
        ]
        + [
            cfd.price_on
            for cfd in cfds
            if cfd.price_on is not None
            and not cfd.price_stale
            and cfd.day_change_cents is not None
        ],
        default=None,
    )
    total_value = sum(holding.value_cents for holding in held)
    total_cost = sum(holding.cost_cents for holding in held)
    day_change = sum(
        holding.day_change_cents or 0
        for holding in held
        if holding.price.on == change_on
    )
    for cfd in cfds:
        if cfd.value_cents is None or cfd.margin_eur_cents is None:
            continue
        total_value += cfd.value_cents
        total_cost += cfd.margin_eur_cents
        account_values[cfd.account_id] += cfd.value_cents
        if cfd.price_on == change_on:
            day_change += cfd.day_change_cents or 0
    cfd_fees = ledger.cfds.fees_through(as_of)
    total_value -= cfd_fees
    for fee in ledger.cfds.fees:
        if fee.charged_on <= as_of:
            account_values[fee.account_id] -= fee.amount_cents
    return PortfolioHoldingsOut(
        as_of=as_of,
        value_cents=total_value,
        cost_cents=total_cost,
        unrealized_gain_cents=total_value - total_cost,
        day_change_cents=day_change,
        day_change_on=change_on,
        holdings=held,
        accounts=[
            PortfolioAccountValueOut(account_id=account_id, value_cents=value)
            for account_id, value in sorted(account_values.items())
        ],
        kinds=[
            PortfolioKindValueOut.model_validate({"kind": kind, "value_cents": value})
            for kind, value in sorted(kind_values.items(), key=lambda item: -item[1])
        ],
        unpriced=unpriced,
        cfds=cfds,
        cfd_fees_cents=cfd_fees,
    )


@dataclass(frozen=True)
class DayValue:
    day: date
    value_cents: int
    # Money paid into the depots that day (negative when paid out), plan §7.
    flow_cents: int
    # The flow the returns use: an instrument's first price stands in for its
    # earlier bookings (see `value_series`).
    measured_flow_cents: int
    # The day's time-weighted return; None on a day without capital to earn one.
    day_return: Decimal | None
    # The bookings whose flow counts this day, each with the money it paid in;
    # they add up to `flow_cents`.
    counted: tuple[tuple[PortfolioTransaction, int], ...] = ()
    # The value per instrument, on the days `value_series` is asked for.
    instrument_values: dict[int, int] | None = None
    # The CFDs' value less their fees so far, and their margins paid in less
    # their values paid out that day; both are in the figures above.
    cfd_value_cents: int = 0
    cfd_flow_cents: int = 0


_TRANSFERS = ("transfer_in", "transfer_out")


def _worth(
    ledger: Ledger,
    quote: Quote,
    account_id: int,
    instrument_id: int,
    quantity_e8: int,
    counted_on: date,
) -> int:
    """The value of a depot's quantity in its share units of `counted_on`."""
    return value_cents(
        quantity_e8,
        quote.price_micros,
        ledger.per_share(account_id, instrument_id, quote.on, counted_on),
    )


def _paid_in(
    ledger: Ledger,
    txn: PortfolioTransaction,
    quotes: dict[int, Quote],
    sales: dict[int, PortfolioTransaction],
) -> int:
    """Money a booking paid in; a transfer at the shares' value, and shares
    moved in for a sale at their part of its proceeds, so selling them moves
    nothing."""
    if txn.kind not in _TRANSFERS:
        return -txn.net_cents
    assert txn.instrument_id is not None
    assert txn.quantity_e8 is not None
    if txn.sale_id in sales:
        sale = sales[txn.sale_id]
        assert sale.quantity_e8 is not None
        share = Decimal(sale.net_cents) * txn.quantity_e8 / sale.quantity_e8
        return int(share.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    moved = _worth(
        ledger,
        quotes[txn.instrument_id],
        txn.account_id,
        txn.instrument_id,
        txn.quantity_e8,
        txn.occurred_on,
    )
    return moved if txn.kind == "transfer_in" else -moved


# How long a transfer between two depots may take from leaving one to arriving
# in the other.
TRANSFER_DAYS = 31


def _transfer_pairs(ledger: Ledger) -> dict[int, PortfolioTransaction]:
    """Transfers between two depots of the ledger: each out leg's id with its in
    leg, the same shares arriving in another depot within `TRANSFER_DAYS`. Only
    booked transfers count, never a holdings file's entries, and only a match
    that is the sole candidate both ways."""
    legs = [
        txn
        for txn in ledger.transactions
        if txn.kind in _TRANSFERS and txn.sale_id is None and txn.reason is None
    ]

    def matches(out: PortfolioTransaction, in_: PortfolioTransaction) -> bool:
        return (
            out.kind == "transfer_out"
            and in_.kind == "transfer_in"
            and out.instrument_id == in_.instrument_id
            and out.quantity_e8 == in_.quantity_e8
            and out.account_id != in_.account_id
            and timedelta(0)
            <= in_.occurred_on - out.occurred_on
            <= timedelta(days=TRANSFER_DAYS)
        )

    pairs: dict[int, PortfolioTransaction] = {}
    for out in legs:
        arrivals = [in_ for in_ in legs if matches(out, in_)]
        if len(arrivals) == 1 and [
            other for other in legs if matches(other, arrivals[0])
        ] == [out]:
            pairs[out.id] = arrivals[0]
    return pairs


def value_series(  # noqa: C901
    ledger: Ledger,
    book: PriceBook,
    end: date,
    instrument_values_on: Container[date] = (),
) -> list[DayValue]:
    """Daily values and flows from the first booking to `end` (plan §7), with
    the value per instrument on the days of `instrument_values_on`.

    An instrument counts from its first price on. On that day its earlier
    bookings' flows count, and for the returns the shares then held enter at
    that price instead, as a transfer in would, so a missing price never shows
    as a loss or a gain. A position that closes before its first price adds
    its cash result to the flows, never to the returns. Shares moved between
    two depots of the ledger stay valued on their way and move no money.

    The day's return is after taxes and fees. Buys (B) are paid at the start
    of the day; sales, dividends and refunds (S) and fee and tax debits (K) at
    its end; transfers and first-price entries (T) at the close, so they move
    nothing, except for shares moved in that are no longer held at the close,
    which count with B. With base = yesterday's value + B, the return is
    (value − T + S) / (base + K) − 1, and there is none when base is 0.

    A CFD counts from the first day it has a value: its margin is paid in then,
    with B, and its value at the close price is paid out on its closing day,
    with S. Its fees lower the value from their day.
    """
    cfds = ledger.cfds
    if not ledger.transactions and not cfds:
        return []
    bookings: dict[date, list[PortfolioTransaction]] = defaultdict(list)
    for txn in ledger.transactions:
        bookings[txn.occurred_on].append(txn)
    # CFDs whose margin is paid in, by id.
    cfds_counted: set[int] = set()
    sales = {txn.id: txn for txn in ledger.transactions if txn.kind == "sell"}
    moves: dict[date, list[tuple[int, int, int]]] = defaultdict(list)
    for account_id, replay in ledger.replays().items():
        for day, instrument_id, quantity in replay.quantities:
            moves[day].append((account_id, instrument_id, quantity))
    counted_from = {
        instrument_id: book.first_on(instrument_id)
        for instrument_id in ledger.instrument_ids
    }
    # Only shares priced when they leave stay valued on their way; others enter
    # at their first price as usual.
    left_on = {txn.id: txn.occurred_on for txn in ledger.transactions}
    pairs = {
        out_id: arrival
        for out_id, arrival in _transfer_pairs(ledger).items()
        if arrival.instrument_id is not None
        and (first := counted_from[arrival.instrument_id]) is not None
        and first <= left_on[out_id]
    }
    arrived = {arrival.id: out_id for out_id, arrival in pairs.items()}
    # Shares on their way between two depots, by the out leg's id.
    transit: dict[int, PortfolioTransaction] = {}

    def paid_in(txn: PortfolioTransaction) -> int:
        if txn.id in pairs or txn.id in arrived:
            return 0
        return _paid_in(ledger, txn, quotes, sales)

    def counted(instrument_id: int | None, day: date) -> bool:
        if instrument_id is None:
            return True
        first = counted_from[instrument_id]
        return first is not None and first <= day

    held: dict[tuple[int, int], int] = {}
    # Positions that ended a day with shares, unlike missing shares moved in
    # and sold at once.
    exposed: set[tuple[int, int]] = set()
    # Bookings of instruments not priced yet, per depot and instrument.
    waiting: dict[tuple[int, int], list[PortfolioTransaction]] = defaultdict(list)
    series: list[DayValue] = []
    previous_value = 0
    day = min(list(bookings) + ([cfds.first_day] if cfds.first_day else []))
    while day <= end:
        quotes = {
            instrument_id: quote
            for instrument_id in ledger.instrument_ids
            if counted(instrument_id, day)
            and (quote := book.quote(instrument_id, day)) is not None
        }
        counted_bookings: list[tuple[PortfolioTransaction, int]] = []
        measured = 0
        bought = received = charged = at_close = 0
        # Shares held before their first price and sold on its day had no
        # value to measure from: they and their part of the sales stay out of
        # the returns, like earlier bookings. FIFO sells them first.
        sold: dict[tuple[int, int], int] = defaultdict(int)
        for txn in bookings.get(day, []):
            if txn.kind == "sell" and counted_from.get(txn.instrument_id) == day:
                assert txn.instrument_id is not None
                assert txn.quantity_e8 is not None
                # In the depot's shares of the day before.
                ratio = ledger.units(
                    txn.instrument_id, day - timedelta(days=1), txn.account_id
                ) / ledger.units(txn.instrument_id, day, txn.account_id)
                sold[(txn.account_id, txn.instrument_id)] += (
                    txn.quantity_e8 * ratio.numerator // ratio.denominator
                )
        unmeasured_share: dict[tuple[int, int], Decimal] = {}
        for position, quantity in held.items():
            if counted_from[position[1]] == day:
                old_sold = min(quantity, sold.get(position, 0))
                if old_sold:
                    unmeasured_share[position] = Decimal(old_sold) / sold[position]
                entry = _worth(
                    ledger,
                    quotes[position[1]],
                    *position,
                    quantity - old_sold,
                    day - timedelta(days=1),
                )
                measured += entry
                at_close += entry
        for position, waited in list(waiting.items()):
            if counted_from[position[1]] == day:
                counted_bookings += [(txn, paid_in(txn)) for txn in waited]
                del waiting[position]
        for account_id, instrument_id, quantity in moves.get(day, []):
            held[(account_id, instrument_id)] = quantity
        exposed.update(
            (account_id, instrument_id)
            for account_id, instrument_id, _ in moves.get(day, [])
            if held[(account_id, instrument_id)] > 0
        )
        # The shares held at the close, each counted for one transfer in.
        at_close_left = dict(held)
        for txn in bookings.get(day, []):
            # A same-day transfer is never on its way.
            if txn.id in pairs and pairs[txn.id].occurred_on > day:
                transit[txn.id] = txn
            if txn.id in arrived:
                transit.pop(arrived[txn.id], None)
            if counted(txn.instrument_id, day):
                amount = paid_in(txn)
                counted_bookings.append((txn, amount))
                if (
                    txn.instrument_id is not None
                    and txn.kind in ("dividend", "fee", "tax")
                    and (txn.account_id, txn.instrument_id) not in exposed
                ):
                    # Paid on shares the history does not show held, as a
                    # dividend before a starting balance or on missing shares:
                    # cash, no return.
                    continue
                if txn.kind == "sell":
                    share = unmeasured_share.get((txn.account_id, txn.instrument_id))
                    if share is not None:
                        amount -= int(
                            (amount * share).quantize(
                                Decimal(1), rounding=ROUND_HALF_EVEN
                            )
                        )
                measured += amount
                if txn.kind == "buy":
                    bought += amount
                elif txn.kind == "transfer_in" and txn.sale_id is None:
                    # Shares moved in and sold the same day are not in the
                    # value at the close: that part counts from the start.
                    assert txn.quantity_e8 is not None
                    assert txn.instrument_id is not None
                    position = (txn.account_id, txn.instrument_id)
                    kept = min(txn.quantity_e8, at_close_left.get(position, 0))
                    at_close_left[position] = at_close_left.get(position, 0) - kept
                    gone = txn.quantity_e8 - kept
                    early = amount * gone // txn.quantity_e8
                    bought += early
                    at_close += amount - early
                elif txn.kind in _TRANSFERS:
                    at_close += amount
                elif amount < 0:
                    received -= amount
                else:
                    charged += amount
            else:
                assert txn.instrument_id is not None
                waiting[(txn.account_id, txn.instrument_id)].append(txn)
        for position, waited in list(waiting.items()):
            # Held and closed in its depot before any price: the cash result
            # is known, the returns stay without it. A transfer would need a
            # price, unless it brought shares for a sale; a booking of a
            # position never held waits for one.
            if held.get(position) == 0 and not any(
                txn.kind in _TRANSFERS and txn.sale_id not in sales for txn in waited
            ):
                counted_bookings += [(txn, paid_in(txn)) for txn in waited]
                del waiting[position]
        worth: dict[int, int] = defaultdict(int)
        for (account_id, instrument_id), quantity in held.items():
            if instrument_id in quotes:
                worth[instrument_id] += _worth(
                    ledger,
                    quotes[instrument_id],
                    account_id,
                    instrument_id,
                    quantity,
                    day,
                )
        for out in transit.values():
            assert out.instrument_id is not None
            assert out.quantity_e8 is not None
            if out.instrument_id in quotes:
                worth[out.instrument_id] += _worth(
                    ledger,
                    quotes[out.instrument_id],
                    out.account_id,
                    out.instrument_id,
                    out.quantity_e8,
                    out.occurred_on,
                )
        cfd_value = -cfds.fees_through(day)
        cfd_flow = 0
        for cfd in cfds.positions:
            if cfd.opened_on > day or (
                cfd.closed_on is not None and cfd.closed_on < day
            ):
                continue
            cfd_worth = cfds.value_cents(cfd, day)
            if cfd.id not in cfds_counted:
                margin = cfds.margin_cents(cfd)
                if cfd_worth is None or margin is None:
                    continue
                cfds_counted.add(cfd.id)
                cfd_flow += margin
                bought += margin
            assert cfd_worth is not None
            if cfd.closed_on == day:
                cfd_flow -= cfd_worth
                received += cfd_worth
            else:
                cfd_value += cfd_worth
        measured += cfd_flow
        value = sum(worth.values()) + cfd_value
        base = previous_value + bought
        day_return = (
            Decimal(value - at_close + received) / (base + charged) - 1
            if base > 0
            else None
        )
        series.append(
            DayValue(
                day,
                value,
                sum(amount for _, amount in counted_bookings) + cfd_flow,
                measured,
                day_return,
                tuple(counted_bookings),
                dict(worth) if day in instrument_values_on else None,
                cfd_value,
                cfd_flow,
            )
        )
        previous_value = value
        day += timedelta(days=1)
    return series


def irr(
    flows: Iterable[tuple[date, int]], end: date, end_value_cents: int
) -> tuple[float, bool] | None:
    """Money-weighted return: the rate at which the flows grow into the end value.

    Flows are money paid in (negative when paid out). Returns the rate and
    whether it is annualized, which it is only over a year or more; None when
    no growth over the period between -100 % and a factor of 10**15 solves it.
    """
    dated = [(day, amount) for day, amount in flows if amount]
    if not dated:
        return None
    days = (end - min(day for day, _ in dated)).days
    if days <= 0:
        return None
    # Solve for the growth g over the whole period: each flow grows by
    # (1 + g) ** (its share of the period), so no power overflows.
    exponents = [((end - day).days / days, amount) for day, amount in dated]

    def surplus(growth: float) -> float:
        return (
            sum(amount * (1 + growth) ** exponent for exponent, amount in exponents)
            - end_value_cents
        )

    low, high = -1 + 1e-12, 1000.0
    low_surplus = surplus(low)
    while (low_surplus > 0) == (surplus(high) > 0):
        if high >= 10**15:
            return None
        high *= 1000
    for _ in range(100):
        middle = (low + high) / 2
        if (surplus(middle) > 0) == (low_surplus > 0):
            low = middle
        else:
            high = middle
    growth = (low + high) / 2
    if days < 365:
        return growth, False
    return (1 + growth) ** (365 / days) - 1, True


def _stale(held: PortfolioHoldingsOut) -> list[PortfolioStaleOut]:
    return [
        PortfolioStaleOut(instrument=holding.instrument, price_on=holding.price.on)
        for holding in held.holdings
        if holding.price.stale
    ]


def _priced_from(ledger: Ledger, book: PriceBook) -> list[PortfolioPricedFromOut]:
    """Securities first priced after their first booking (see `value_series`)."""
    first_booked: dict[int, date] = {}
    for txn in ledger.transactions:
        if txn.instrument_id is not None:
            booked = first_booked.get(txn.instrument_id)
            if booked is None or txn.occurred_on < booked:
                first_booked[txn.instrument_id] = txn.occurred_on
    return [
        PortfolioPricedFromOut(
            instrument=_instrument_out(ledger.instruments[instrument_id]), on=first
        )
        for instrument_id, booked in sorted(first_booked.items())
        if (first := book.first_on(instrument_id)) is not None and first > booked
    ]


def max_drawdown(
    factors: Iterable[tuple[date, Decimal]], before: date
) -> tuple[Decimal, date, date] | None:
    """The deepest fall of a return index from an earlier high, as a ratio,
    with the high's day and the low's. The index is 1 on `before`; None
    without a fall."""
    peak, peak_on = Decimal(1), before
    deepest = None
    for day, factor in factors:
        if factor >= peak:
            peak, peak_on = factor, day
        elif deepest is None or factor / peak - 1 < deepest[0]:
            deepest = (factor / peak - 1, peak_on, day)
    return deepest


def benchmark_series(
    instrument: Instrument,
    splits: list[tuple[date, Fraction]],
    book: PriceBook,
    start: date,
    end: date,
    shown_from: date,
) -> PortfolioBenchmarkOut:
    """The benchmark's price change since the day before `start`, or since its
    first price in the range when it has none before. Prices before
    `shown_from` stay hidden. Closes are stored as traded, so Yahoo's `splits`
    put each in the shares of the next."""
    ledger = Ledger([], {}, market_splits={instrument.id: splits})
    base = book.quote(instrument.id, start - timedelta(days=1))
    if base is not None and base.on < shown_from:
        base = None
    changes = []
    day = start
    while day <= end:
        quote = book.quote(instrument.id, day)
        if quote is not None and quote.on >= shown_from:
            base = base or quote
            change = price_in_units(
                ledger, instrument.id, quote.price_micros, quote.on, base.on
            ) / Decimal(base.price_micros)
            changes.append((day, change))
        day += timedelta(days=1)
    drawdown = max_drawdown(changes, start - timedelta(days=1))
    return PortfolioBenchmarkOut(
        instrument=_instrument_out(instrument),
        points=[
            PortfolioBenchmarkPointOut(date=day, ttwror=float(change - 1))
            for day, change in changes
        ],
        max_drawdown=float(drawdown[0]) if drawdown else None,
        max_drawdown_from=drawdown[1] if drawdown else None,
        max_drawdown_to=drawdown[2] if drawdown else None,
    )


def performance(
    ledger: Ledger, book: PriceBook, start: date | None, end: date
) -> PortfolioPerformanceOut:
    """The range's value, flows and returns, without the benchmark (see
    `benchmark_series`).

    The gain splits into price gain, dividends, taxes and fees over the
    bookings whose flow counts in the range, and per instrument: its value at
    the end, less before the start, less its flows. Bookings without an
    instrument stay unattributed.
    """
    asked = {end}
    if start is not None and start > date.min:
        asked.add(start - timedelta(days=1))
    series = value_series(ledger, book, end, asked)
    if series and (start is None or start < series[0].day):
        start = series[0].day
    start = start or end
    before = [point for point in series if point.day < start]
    in_range = [point for point in series if point.day >= start]
    invested = sum(point.flow_cents for point in before)
    start_value = before[-1].value_cents if before else 0
    start_values = before[-1].instrument_values if before else {}
    start_cfd_value = before[-1].cfd_value_cents if before else 0
    end_values = in_range[-1].instrument_values if in_range else start_values
    assert start_values is not None
    assert end_values is not None
    factor = Decimal(1)
    measured_any = False
    factors = []
    points = []
    dividends = taxes = fees = 0
    # Shares a sale took that the history does not show: their part of its
    # proceeds is moved in for it and nets out, so their tax and fees do too.
    missing: dict[int, int] = defaultdict(int)
    for txn in ledger.transactions:
        if txn.kind in _TRANSFERS and txn.sale_id is not None:
            assert txn.quantity_e8 is not None
            missing[txn.sale_id] += txn.quantity_e8
    flows_by_instrument: dict[int | None, int] = defaultdict(int)
    for point in in_range:
        invested += point.flow_cents
        if point.day_return is not None:
            factor *= 1 + point.day_return
            measured_any = True
        factors.append((point.day, factor))
        for txn, amount in point.counted:
            flows_by_instrument[txn.instrument_id] += amount
            if txn.kind == "dividend":
                dividends += dividend_gross_cents(txn)
            known = Fraction(1)
            if txn.kind == "sell" and txn.id in missing:
                assert txn.quantity_e8 is not None
                known = 1 - Fraction(missing[txn.id], txn.quantity_e8)
            taxes += round(txn.tax_cents * known)
            fees += round(txn.fee_cents * known)
        points.append(
            PortfolioPerformancePointOut(
                date=point.day,
                value_cents=point.value_cents,
                invested_cents=invested,
                ttwror=float(factor - 1),
            )
        )
    # The deepest fall of the return index from an earlier high.
    drawdown = max_drawdown(factors, start - timedelta(days=1))
    end_value = in_range[-1].value_cents if in_range else start_value
    flows = sum(point.flow_cents for point in in_range)
    gain = end_value - start_value - flows
    end_cfd_value = in_range[-1].cfd_value_cents if in_range else start_cfd_value
    cfd_gain = (
        end_cfd_value
        - start_cfd_value
        - sum(point.cfd_flow_cents for point in in_range)
    )
    fees += sum(
        fee.amount_cents for fee in ledger.cfds.fees if start <= fee.charged_on <= end
    )
    money_weighted = irr(
        [(start - timedelta(days=1), start_value)]
        + [(point.day, point.measured_flow_cents) for point in in_range],
        end,
        end_value,
    )
    holdings_now = holdings(ledger, book, end)
    return PortfolioPerformanceOut(
        start=start,
        end=end,
        start_value_cents=start_value,
        end_value_cents=end_value,
        flow_cents=flows,
        gain_cents=gain,
        price_gain_cents=gain - dividends + taxes + fees,
        dividends_cents=dividends,
        taxes_cents=taxes,
        fees_cents=fees,
        holding_gains=[
            PortfolioHoldingGainOut(
                instrument_id=instrument_id,
                gain_cents=end_values.get(instrument_id, 0)
                - start_values.get(instrument_id, 0)
                - flows_by_instrument.get(instrument_id, 0),
            )
            for instrument_id in sorted(
                {
                    instrument_id
                    for values in (start_values, end_values)
                    for instrument_id, value in values.items()
                    if value
                }
                | {
                    instrument_id
                    for instrument_id in flows_by_instrument
                    if instrument_id is not None
                }
            )
        ],
        unattributed_gain_cents=-flows_by_instrument.get(None, 0),
        cfd_gain_cents=cfd_gain,
        # None without a day with capital to earn a return on.
        ttwror=float(factor - 1) if measured_any else None,
        irr=money_weighted[0] if money_weighted else None,
        irr_annualized=money_weighted[1] if money_weighted else False,
        max_drawdown=float(drawdown[0]) if drawdown else None,
        max_drawdown_from=drawdown[1] if drawdown else None,
        max_drawdown_to=drawdown[2] if drawdown else None,
        points=points,
        stale=_stale(holdings_now),
        unpriced=holdings_now.unpriced,
        priced_from=_priced_from(ledger, book),
    )


def period_returns(ledger: Ledger, book: PriceBook, end: date) -> PortfolioReturnsOut:
    """Gain and time-weighted return per calendar month and year, from the
    first booking's month through `end`."""
    months: dict[tuple[int, int | None], list] = {}
    previous_value = 0
    for point in value_series(ledger, book, end):
        gain = point.value_cents - previous_value - point.flow_cents
        previous_value = point.value_cents
        for key in ((point.day.year, point.day.month), (point.day.year, None)):
            period = months.setdefault(key, [0, Decimal(1), False])
            period[0] += gain
            if point.day_return is not None:
                period[1] *= 1 + point.day_return
                period[2] = True
    rows = [
        PortfolioPeriodReturnOut(
            year=year,
            month=month,
            gain_cents=gain,
            ttwror=float(factor - 1) if measured else None,
        )
        for (year, month), (gain, factor, measured) in months.items()
    ]
    return PortfolioReturnsOut(
        months=[row for row in rows if row.month is not None],
        years=[row for row in rows if row.month is None],
    )


def derived_entries(ledger: Ledger) -> PortfolioDerivedEntriesOut:
    """The derived entries in scope, newest first; a transfer out's cost is
    the FIFO cost it removes. The quiet `rounding` ones stay out."""
    removed = {
        disposal.transaction.id: disposal.cost_cents
        for replay in ledger.replays().values()
        for disposal in replay.disposals
        if disposal.transaction.reason is not None
    }
    entries = []
    for txn in sorted(ledger.transactions, key=ledger_order, reverse=True):
        if txn.reason is None or txn.reason == "rounding":
            continue
        assert txn.instrument is not None
        assert txn.quantity_e8 is not None
        entries.append(
            PortfolioDerivedEntryOut.model_validate(
                {
                    "id": txn.id,
                    "account_id": txn.account_id,
                    "reason": txn.reason,
                    "kind": txn.kind,
                    "occurred_on": txn.occurred_on,
                    "instrument": _instrument_out(txn.instrument),
                    "quantity_e8": txn.quantity_e8,
                    "cost_cents": (
                        txn.carried_cost_cents
                        if txn.kind == "transfer_in"
                        else removed[txn.id]
                    ),
                    "acquired_on": txn.carried_acquired_on,
                    "snapshot_id": txn.snapshot_id,
                    "sale_id": txn.sale_id,
                }
            )
        )
    return PortfolioDerivedEntriesOut(entries=entries)


def realized_gains(ledger: Ledger) -> PortfolioRealizedGainsOut:
    sales = []
    for replay in ledger.replays().values():
        for disposal in replay.disposals:
            txn = disposal.transaction
            if txn.kind != "sell":
                continue
            assert txn.instrument is not None
            assert txn.quantity_e8 is not None
            sales.append(
                PortfolioRealizedGainOut(
                    transaction_id=txn.id,
                    account_id=txn.account_id,
                    instrument=_instrument_out(txn.instrument),
                    occurred_on=txn.occurred_on,
                    quantity_e8=txn.quantity_e8,
                    proceeds_cents=txn.net_cents + txn.tax_cents,
                    cost_cents=disposal.cost_cents,
                    gain_cents=disposal.realized_gain_cents,
                )
            )
    sales.sort(key=lambda sale: (sale.occurred_on, sale.transaction_id), reverse=True)
    # Per year: the gain of the sales of known cost, and how many are not.
    years: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for sale in sales:
        year = years[sale.occurred_on.year]
        if sale.gain_cents is None:
            year[1] += 1
        else:
            year[0] += sale.gain_cents
    return PortfolioRealizedGainsOut(
        sales=sales,
        years=[
            PortfolioRealizedYearOut(
                year=year, gain_cents=gain, unknown_cost_sales=unknown
            )
            for year, (gain, unknown) in sorted(years.items())
        ],
    )


def dividends(ledger: Ledger) -> PortfolioDividendsOut:
    months: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0, 0])
    by_instrument: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for txn in ledger.transactions:
        if txn.kind != "dividend":
            continue
        assert txn.instrument_id is not None
        month = months[(txn.occurred_on.year, txn.occurred_on.month)]
        gross = dividend_gross_cents(txn)
        month[0] += gross
        month[1] += txn.tax_cents
        month[2] += txn.net_cents
        by_instrument[txn.instrument_id][0] += gross
        by_instrument[txn.instrument_id][1] += txn.net_cents
    return PortfolioDividendsOut(
        months=[
            PortfolioDividendMonthOut(
                year=year, month=month, gross_cents=gross, tax_cents=tax, net_cents=net
            )
            for (year, month), (gross, tax, net) in sorted(months.items())
        ],
        instruments=[
            PortfolioIncomeByInstrumentOut(
                instrument=_instrument_out(ledger.instruments[instrument_id]),
                gross_cents=gross,
                net_cents=net,
            )
            for instrument_id, (gross, net) in sorted(
                by_instrument.items(), key=lambda item: -item[1][1]
            )
        ],
    )


def fees_and_taxes(ledger: Ledger) -> PortfolioFeesTaxesOut:
    years: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for txn in ledger.transactions:
        if txn.fee_cents or txn.tax_cents:
            year = years[txn.occurred_on.year]
            year[0] += txn.fee_cents
            year[1] += txn.tax_cents
    return PortfolioFeesTaxesOut(
        years=[
            PortfolioFeesTaxesYearOut(year=year, fee_cents=fees, tax_cents=taxes)
            for year, (fees, taxes) in sorted(years.items())
        ]
    )


def net_worth_dates(start: date, end: date) -> list[date]:
    """Every day over a year at most, else month ends and the end date."""
    if (end - start).days <= 366:
        return [
            start + timedelta(days=offset) for offset in range((end - start).days + 1)
        ]
    days = []
    cursor = month_end(start.year, start.month)
    while cursor < end:
        days.append(cursor)
        cursor = month_end(cursor.year + cursor.month // 12, cursor.month % 12 + 1)
    return [*days, end]


def expense_balances(
    db: Session, user_id: int, days: list[date], now: datetime | None = None
) -> list[int]:
    """The expense balance at the end of each of the ascending days, or at
    `now` for the day it falls on, like the dashboard's balance "as of today".

    The rule of `BalanceAnchorService.balances_as_of`: the latest balance
    snapshot at or before the time, plus income and minus expenses after it.
    Computed in one pass instead of two SQL columns per day.
    """
    ends = [min(datetime.combine(day, time.max), now or datetime.max) for day in days]
    earliest = datetime(1970, 1, 1)
    anchors = db.execute(
        select(BalanceAnchor.as_of_at, BalanceAnchor.balance_cents)
        .where(BalanceAnchor.user_id == user_id, BalanceAnchor.as_of_at <= ends[-1])
        .order_by(BalanceAnchor.as_of_at, BalanceAnchor.id)
    ).all()
    anchor_times = [anchor.as_of_at for anchor in anchors]

    def anchor_at(moment: datetime) -> tuple[datetime, int]:
        index = bisect_right(anchor_times, moment) - 1
        if index < 0:
            return earliest, 0
        return anchors[index].as_of_at, anchors[index].balance_cents

    rows = db.execute(
        select(Transaction.occurred_at, Transaction.type, Transaction.amount_cents)
        .where(
            Transaction.user_id == user_id,
            Transaction.deleted_at.is_(None),
            Transaction.type.in_((TransactionType.income, TransactionType.expense)),
            Transaction.occurred_at > anchor_at(ends[0])[0],
            Transaction.occurred_at <= ends[-1],
        )
        .order_by(Transaction.occurred_at)
    ).all()
    times = [row.occurred_at for row in rows]
    totals = list(
        accumulate(
            (
                row.amount_cents
                if row.type == TransactionType.income
                else -row.amount_cents
                for row in rows
            ),
            initial=0,
        )
    )
    balances = []
    for moment in ends:
        since, balance = anchor_at(moment)
        balances.append(
            balance
            + totals[bisect_right(times, moment)]
            - totals[bisect_right(times, since)]
        )
    return balances


def net_worth(
    db: Session,
    user_id: int,
    ledger: Ledger,
    book: PriceBook,
    start: date,
    end: date,
) -> PortfolioNetWorthOut:
    """The expense balance plus the portfolio value at the end of each day."""
    days = net_worth_dates(start, end)
    balances = expense_balances(db, user_id, days, now=local_now().replace(tzinfo=None))
    values = {point.day: point.value_cents for point in value_series(ledger, book, end)}
    points = []
    for day, balance in zip(days, balances, strict=True):
        portfolio = values.get(day, 0)
        points.append(
            PortfolioNetWorthPointOut(
                date=day,
                balance_cents=balance,
                portfolio_cents=portfolio,
                total_cents=balance + portfolio,
            )
        )
    holdings_now = holdings(ledger, book, end)
    return PortfolioNetWorthOut(
        points=points,
        stale=_stale(holdings_now),
        unpriced=holdings_now.unpriced,
    )
