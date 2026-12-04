"""Portfolio analytics, derived on request from the ledger and prices (plan §7).

Money is integer cents throughout. Returns are ratios, computed in Decimal for
the time-weighted return and in float for the money-weighted one (it needs
fractional powers), and sent as floats.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from functools import cached_property
from itertools import accumulate
from math import gcd
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from expenses.core.periods import month_end
from expenses.db.models import (
    BalanceAnchor,
    Instrument,
    PortfolioAccount,
    PortfolioTransaction,
    Transaction,
    TransactionType,
)
from expenses.schemas import (
    PortfolioAccountValueOut,
    PortfolioBenchmarkOut,
    PortfolioBenchmarkPointOut,
    PortfolioDividendMonthOut,
    PortfolioDividendsOut,
    PortfolioFeesTaxesOut,
    PortfolioFeesTaxesYearOut,
    PortfolioHoldingAccountOut,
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
from expenses.services.portfolio.ledger import DepotReplay, Lot, replay_depot
from expenses.services.portfolio.valuation import (
    PriceBook,
    Quote,
    is_stale,
    value_cents,
)

# Split bookings of one ratio this close together are one split.
_SAME_SPLIT = timedelta(days=10)


@dataclass
class Ledger:
    transactions: list[PortfolioTransaction]
    instruments: dict[int, Instrument]
    # Split bookings of the user's real depots outside the scope: shares moved from
    # one arrive in the new units (see `split_since`).
    other_splits: list[PortfolioTransaction] = field(default_factory=list)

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
    def split_bookings(self) -> dict[tuple[int, int], set[tuple[date, int, int]]]:
        """(date, numerator, denominator) of the split bookings per (depot,
        instrument), ratios in lowest terms."""
        bookings: dict[tuple[int, int], set[tuple[date, int, int]]] = defaultdict(set)
        for txn in [*self.transactions, *self.other_splits]:
            if txn.kind == "split":
                assert txn.instrument_id is not None
                assert txn.split_numerator is not None
                assert txn.split_denominator is not None
                common = gcd(txn.split_numerator, txn.split_denominator)
                bookings[(txn.account_id, txn.instrument_id)].add(
                    (
                        txn.occurred_on,
                        txn.split_numerator // common,
                        txn.split_denominator // common,
                    )
                )
        return bookings

    @cached_property
    def splits(self) -> dict[int, set[tuple[date, int, int]]]:
        """The splits per instrument, each once however many depots booked it.

        Brokers book a split on different days, so bookings of one ratio
        within `_SAME_SPLIT` count as one split, on the earliest day.
        """
        booked: dict[int, set[tuple[date, int, int]]] = defaultdict(set)
        for (_, instrument_id), bookings in self.split_bookings.items():
            booked[instrument_id] |= bookings
        splits: dict[int, set[tuple[date, int, int]]] = defaultdict(set)
        for instrument_id, bookings in booked.items():
            for day, numerator, denominator in sorted(bookings):
                if not any(
                    (kept_numerator, kept_denominator) == (numerator, denominator)
                    and day - kept <= _SAME_SPLIT
                    for kept, kept_numerator, kept_denominator in splits[instrument_id]
                ):
                    splits[instrument_id].add((day, numerator, denominator))
        return splits

    def split_since(
        self, instrument_id: int, after: date, through: date
    ) -> tuple[int, int]:
        """The ratio of an instrument's splits after one date, through another:
        `value_cents` takes it to value that day's shares at an older price.

        Shares moved to another depot after a split arrive in the new units, so
        a split counts for every depot. A depot that held through a split
        without booking it shows `pending_split` until it does.
        """
        numerator = denominator = 1
        for day, split_numerator, split_denominator in self.splits.get(
            instrument_id, ()
        ):
            if after < day <= through:
                numerator *= split_numerator
                denominator *= split_denominator
        return numerator, denominator

    def split_lag(
        self, account_id: int, instrument_id: int, day: date
    ) -> tuple[int, int]:
        """The ratio of the splits through `day` that the depot books only
        after it: until then its shares stay in the older units."""
        numerator = denominator = 1
        booked = self.split_bookings.get((account_id, instrument_id), ())
        for split_on, split_numerator, split_denominator in self.splits.get(
            instrument_id, ()
        ):
            if split_on <= day and any(
                (booked_numerator, booked_denominator)
                == (split_numerator, split_denominator)
                and day < booked_on <= split_on + _SAME_SPLIT
                for booked_on, booked_numerator, booked_denominator in booked
            ):
                numerator *= split_numerator
                denominator *= split_denominator
        return numerator, denominator


def price_in_units(
    ledger: Ledger, instrument: Instrument, micros: int, on: date, through: date
) -> Decimal:
    """A price of `on` in the share units of `through`: by the booked splits,
    and by the split the market reports when no depot booked it, as when the
    security was bought only after it."""
    numerator, denominator = ledger.split_since(instrument.id, on, through)
    price = Decimal(micros) * denominator / numerator
    split_on, ratio = instrument.last_split_on, instrument.last_split_ratio
    if (
        split_on is not None
        and ratio is not None
        and on < split_on <= through
        and not any(
            abs(day - split_on) <= _SAME_SPLIT
            for day, _, _ in ledger.splits.get(instrument.id, ())
        )
    ):
        numerator, denominator = ratio.split(":")
        price = price * Decimal(denominator) / Decimal(numerator)
    return price


def load_ledger(db: Session, user_id: int, depot_id: int | None = None) -> Ledger:
    """The bookings of one depot, or of all real depots when `depot_id` is None.

    A virtual depot counts only on its own. The split bookings of the user's
    other real depots come along for `split_since`; a paper depot's never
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
    instruments = {
        txn.instrument.id: txn.instrument
        for txn in transactions
        if txn.instrument is not None
    }
    return Ledger(transactions, instruments, other_splits)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return float(Decimal(numerator) / denominator)


def _price_out(
    quote: Quote, as_of: date, split: tuple[int, int] = (1, 1)
) -> PortfolioPriceOut:
    """`split` puts the price in the units of the shares held now, as in
    `value_cents`: after a 4:1 split booked since the price, a quarter of it."""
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
    those held at the end of each day.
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
        value = 0
        for (_, instrument_id), quantity in positions_by_day[day].items():
            times, prices = sessions.get((instrument_id, day), ([], []))
            index = bisect_right(times, at) - 1 if at is not None else -1
            manual = book.quote(instrument_id, day)
            if (
                at is not None
                and manual is not None
                and manual.on == day
                and manual.source == "manual"
            ):
                # The user's price for the day overrides Yahoo's, as in holdings.
                value += value_cents(quantity, manual.price_micros)
                continue
            if index >= 0:
                value += value_cents(quantity, prices[index])
                continue
            quote = book.previous(instrument_id, day) if at is None or times else None
            if quote is None and times:
                # First traded that day: until then, its first price.
                value += value_cents(quantity, prices[0])
                continue
            if quote is None:
                quote = book.quote(instrument_id, day)
            if quote is not None:
                value += value_cents(
                    quantity,
                    quote.price_micros,
                    ledger.split_since(instrument_id, quote.on, day),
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
        instrument: Instrument, account_ids: Iterable[int]
    ) -> PortfolioSplitOut | None:
        """Yahoo's latest split, when a depot held the instrument into it
        without booking a split since."""
        split_on = instrument.last_split_on
        if split_on is None or split_on > as_of or instrument.last_split_ratio is None:
            return None
        before = split_on - timedelta(days=1)
        if before not in held_by_day:
            held_by_day[before] = held_positions(ledger, before)
        for account_id in account_ids:
            position = (account_id, instrument.id)
            if position in held_by_day[before] and not any(
                split_on <= day <= as_of
                for day, _, _ in ledger.split_bookings.get(position, ())
            ):
                return PortfolioSplitOut(on=split_on, ratio=instrument.last_split_ratio)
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
        split = ledger.split_since(instrument_id, quote.on, as_of)
        accounts = []
        for account_id, account_quantity, account_cost, lots in rows:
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
                        PortfolioLotOut(
                            acquired_on=lot.acquired_on,
                            quantity_e8=lot.quantity_e8,
                            cost_cents=lot.cost_cents,
                            value_cents=lot_value,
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
                    ledger.split_since(instrument_id, previous.on, as_of),
                )
                for account in accounts
            )
        held.append(
            PortfolioHoldingOut(
                instrument=_instrument_out(instrument),
                quantity_e8=quantity,
                cost_cents=cost,
                price=_price_out(quote, as_of, split),
                value_cents=value,
                unrealized_gain_cents=value - cost,
                unrealized_return=_ratio(value - cost, cost),
                day_change_cents=day_change,
                pending_split=pending_split(
                    instrument, (account.account_id for account in accounts)
                ),
                accounts=accounts,
            )
        )
    held.sort(key=lambda holding: -holding.value_cents)
    # The day's change counts only prices of the latest day with a change: an
    # older price changed on an earlier day, a stale one long ago, and a first
    # price has nothing to change from.
    change_on = max(
        (
            holding.price.on
            for holding in held
            if not holding.price.stale and holding.day_change_cents is not None
        ),
        default=None,
    )
    total_value = sum(holding.value_cents for holding in held)
    total_cost = sum(holding.cost_cents for holding in held)
    return PortfolioHoldingsOut(
        as_of=as_of,
        value_cents=total_value,
        cost_cents=total_cost,
        unrealized_gain_cents=total_value - total_cost,
        day_change_cents=sum(
            holding.day_change_cents or 0
            for holding in held
            if holding.price.on == change_on
        ),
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


_TRANSFERS = ("transfer_in", "transfer_out")


def _worth(
    ledger: Ledger,
    quote: Quote,
    account_id: int,
    instrument_id: int,
    quantity_e8: int,
    counted_on: date,
    day: date,
) -> int:
    """The value on `day` of a depot's quantity in its share units of
    `counted_on`."""
    since_numerator, since_denominator = ledger.split_since(
        instrument_id, counted_on, day
    )
    lag_numerator, lag_denominator = ledger.split_lag(
        account_id, instrument_id, counted_on
    )
    since_quote = ledger.split_since(instrument_id, quote.on, day)
    return value_cents(
        quantity_e8,
        quote.price_micros,
        (
            since_quote[0] * since_denominator * lag_denominator,
            since_quote[1] * since_numerator * lag_numerator,
        ),
    )


def _paid_in(
    ledger: Ledger, txn: PortfolioTransaction, quotes: dict[int, Quote], day: date
) -> int:
    """Money a booking paid in on `day`; a transfer at the shares' value."""
    if txn.kind not in _TRANSFERS:
        return -txn.net_cents
    assert txn.instrument_id is not None
    assert txn.quantity_e8 is not None
    moved = _worth(
        ledger,
        quotes[txn.instrument_id],
        txn.account_id,
        txn.instrument_id,
        txn.quantity_e8,
        txn.occurred_on,
        day,
    )
    return moved if txn.kind == "transfer_in" else -moved


def value_series(ledger: Ledger, book: PriceBook, end: date) -> list[DayValue]:
    """Daily values and flows from the first booking to `end` (plan §7).

    An instrument counts from its first price on. On that day its earlier
    bookings' flows count, and for the returns the shares then held enter at
    that price instead, as a transfer in would, so a missing price never shows
    as a loss or a gain. A position that closes before its first price adds
    its cash result to the flows, never to the returns.

    The day's return is after taxes and fees. Buys (B) are paid at the start
    of the day; sales, dividends and refunds (S) and fee and tax debits (K) at
    its end; transfers and first-price entries (T) at the close, so they move
    nothing. With base = yesterday's value + B, the return is
    (value − T + S) / (base + K) − 1, and there is none when base is 0.
    """
    if not ledger.transactions:
        return []
    bookings: dict[date, list[PortfolioTransaction]] = defaultdict(list)
    for txn in ledger.transactions:
        bookings[txn.occurred_on].append(txn)
    moves: dict[date, list[tuple[int, int, int]]] = defaultdict(list)
    for account_id, replay in ledger.replays().items():
        for day, instrument_id, quantity in replay.quantities:
            moves[day].append((account_id, instrument_id, quantity))
    counted_from = {
        instrument_id: book.first_on(instrument_id)
        for instrument_id in ledger.instrument_ids
    }

    def counted(instrument_id: int | None, day: date) -> bool:
        if instrument_id is None:
            return True
        first = counted_from[instrument_id]
        return first is not None and first <= day

    held: dict[tuple[int, int], int] = {}
    # Bookings of instruments not priced yet, per depot and instrument.
    waiting: dict[tuple[int, int], list[PortfolioTransaction]] = defaultdict(list)
    series: list[DayValue] = []
    previous_value = 0
    day = min(bookings)
    while day <= end:
        quotes = {
            instrument_id: quote
            for instrument_id in ledger.instrument_ids
            if counted(instrument_id, day)
            and (quote := book.quote(instrument_id, day)) is not None
        }
        flow = measured = 0
        bought = received = charged = at_close = 0
        # Shares held before their first price and sold on its day had no
        # value to measure from: they and their part of the sales stay out of
        # the returns, like earlier bookings. FIFO sells them first.
        sold: dict[tuple[int, int], int] = defaultdict(int)
        for txn in bookings.get(day, []):
            if txn.kind == "sell" and counted_from.get(txn.instrument_id) == day:
                assert txn.instrument_id is not None
                assert txn.quantity_e8 is not None
                numerator, denominator = ledger.split_since(
                    txn.instrument_id, day - timedelta(days=1), day
                )
                sold[(txn.account_id, txn.instrument_id)] += (
                    txn.quantity_e8 * denominator // numerator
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
                    day,
                )
                measured += entry
                at_close += entry
        for position, waited in list(waiting.items()):
            if counted_from[position[1]] == day:
                flow += sum(_paid_in(ledger, txn, quotes, day) for txn in waited)
                del waiting[position]
        for account_id, instrument_id, quantity in moves.get(day, []):
            held[(account_id, instrument_id)] = quantity
        for txn in bookings.get(day, []):
            if counted(txn.instrument_id, day):
                amount = _paid_in(ledger, txn, quotes, day)
                flow += amount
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
            # price; a booking of a position never held waits for one.
            if held.get(position) == 0 and not any(
                txn.kind in _TRANSFERS for txn in waited
            ):
                flow += sum(-txn.net_cents for txn in waited)
                del waiting[position]
        value = sum(
            _worth(
                ledger,
                quotes[instrument_id],
                account_id,
                instrument_id,
                quantity,
                day,
                day,
            )
            for (account_id, instrument_id), quantity in held.items()
            if instrument_id in quotes
        )
        base = previous_value + bought
        day_return = (
            Decimal(value - at_close + received) / (base + charged) - 1
            if base > 0
            else None
        )
        series.append(DayValue(day, value, flow, measured, day_return))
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


def benchmark_series(
    instrument: Instrument, book: PriceBook, start: date, end: date, shown_from: date
) -> PortfolioBenchmarkOut:
    """The benchmark's price change since the day before `start`, or since its
    first price in the range when it has none before. Prices before
    `shown_from` stay hidden. Yahoo's latest split puts earlier prices in the
    new shares; closes are stored as traded."""
    split_on, split = instrument.last_split_on, Decimal(1)
    if split_on is not None and instrument.last_split_ratio is not None:
        numerator, denominator = instrument.last_split_ratio.split(":")
        split = Decimal(numerator) / Decimal(denominator)
    base = book.quote(instrument.id, start - timedelta(days=1))
    if base is not None and base.on < shown_from:
        base = None
    points = []
    day = start
    while day <= end:
        quote = book.quote(instrument.id, day)
        if quote is not None and quote.on >= shown_from:
            base = base or quote
            change = Decimal(quote.price_micros) / base.price_micros
            if split_on is not None and base.on < split_on <= quote.on:
                change *= split
            points.append(
                PortfolioBenchmarkPointOut(date=day, ttwror=float(change - 1))
            )
        day += timedelta(days=1)
    return PortfolioBenchmarkOut(instrument=_instrument_out(instrument), points=points)


def performance(
    ledger: Ledger, book: PriceBook, start: date | None, end: date
) -> PortfolioPerformanceOut:
    """The range's value, flows and returns, without the benchmark (see
    `benchmark_series`)."""
    series = value_series(ledger, book, end)
    if series and (start is None or start < series[0].day):
        start = series[0].day
    start = start or end
    before = [point for point in series if point.day < start]
    in_range = [point for point in series if point.day >= start]
    invested = sum(point.flow_cents for point in before)
    start_value = before[-1].value_cents if before else 0
    factor = Decimal(1)
    measured_any = False
    # The deepest fall of the return index from an earlier high.
    peak, peak_on = Decimal(1), start - timedelta(days=1)
    drawdown, drawdown_from, drawdown_to = Decimal(0), None, None
    points = []
    for point in in_range:
        invested += point.flow_cents
        if point.day_return is not None:
            factor *= 1 + point.day_return
            measured_any = True
        if factor >= peak:
            peak, peak_on = factor, point.day
        elif factor / peak - 1 < drawdown:
            drawdown, drawdown_from, drawdown_to = factor / peak - 1, peak_on, point.day
        points.append(
            PortfolioPerformancePointOut(
                date=point.day,
                value_cents=point.value_cents,
                invested_cents=invested,
                ttwror=float(factor - 1),
            )
        )
    end_value = in_range[-1].value_cents if in_range else start_value
    flows = sum(point.flow_cents for point in in_range)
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
        gain_cents=end_value - start_value - flows,
        # None without a day with capital to earn a return on.
        ttwror=float(factor - 1) if measured_any else None,
        irr=money_weighted[0] if money_weighted else None,
        irr_annualized=money_weighted[1] if money_weighted else False,
        max_drawdown=float(drawdown) if drawdown_to is not None else None,
        max_drawdown_from=drawdown_from,
        max_drawdown_to=drawdown_to,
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


def realized_gains(ledger: Ledger) -> PortfolioRealizedGainsOut:
    sales = []
    for replay in ledger.replays().values():
        for disposal in replay.disposals:
            gain = disposal.realized_gain_cents
            if gain is None:
                continue
            txn = disposal.transaction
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
                    gain_cents=gain,
                )
            )
    sales.sort(key=lambda sale: (sale.occurred_on, sale.transaction_id), reverse=True)
    years: dict[int, int] = defaultdict(int)
    for sale in sales:
        years[sale.occurred_on.year] += sale.gain_cents
    return PortfolioRealizedGainsOut(
        sales=sales,
        years=[
            PortfolioRealizedYearOut(year=year, gain_cents=gain)
            for year, gain in sorted(years.items())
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
        month[0] += txn.gross_cents
        month[1] += txn.tax_cents
        month[2] += txn.net_cents
        by_instrument[txn.instrument_id][0] += txn.gross_cents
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


def expense_balances(db: Session, user_id: int, days: list[date]) -> list[int]:
    """The expense balance at the end of each of the ascending days.

    The rule of `BalanceAnchorService.balances_as_of`: the latest balance
    snapshot at or before the time, plus income and minus expenses after it.
    Computed in one pass instead of two SQL columns per day.
    """
    ends = [datetime.combine(day, time.max) for day in days]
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
    balances = expense_balances(db, user_id, days)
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
