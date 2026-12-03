"""Portfolio analytics, derived on request from the ledger and prices (plan §7).

Money is integer cents throughout. Returns are ratios, computed in Decimal for
the time-weighted return and in float for the money-weighted one (it needs
fractional powers), and sent as floats.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from expenses.core.periods import month_end
from expenses.db.models import Instrument, PortfolioTransaction
from expenses.schemas import (
    PortfolioAccountValueOut,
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
    PortfolioNetWorthOut,
    PortfolioNetWorthPointOut,
    PortfolioPerformanceOut,
    PortfolioPerformancePointOut,
    PortfolioPriceOut,
    PortfolioRealizedGainOut,
    PortfolioRealizedGainsOut,
    PortfolioRealizedYearOut,
    PortfolioUnpricedOut,
)
from expenses.services import market_data
from expenses.services.main import BalanceAnchorService
from expenses.services.portfolio.ledger import DepotReplay, replay_depot
from expenses.services.portfolio.valuation import (
    PriceBook,
    Quote,
    is_stale,
    value_cents,
)


@dataclass
class Ledger:
    transactions: list[PortfolioTransaction]
    instruments: dict[int, Instrument]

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


def load_ledger(db: Session, user_id: int) -> Ledger:
    transactions = list(
        db.scalars(
            select(PortfolioTransaction)
            .options(selectinload(PortfolioTransaction.instrument))
            .where(PortfolioTransaction.user_id == user_id)
        )
    )
    instruments = {
        txn.instrument.id: txn.instrument
        for txn in transactions
        if txn.instrument is not None
    }
    return Ledger(transactions, instruments)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return float(Decimal(numerator) / denominator)


def _price_out(quote: Quote, as_of: date) -> PortfolioPriceOut:
    return PortfolioPriceOut(
        price_micros=quote.price_micros,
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


def _symbols(ledger: Ledger, instrument_ids: set[int]) -> dict[str, int]:
    return {
        instrument.yahoo_symbol: instrument_id
        for instrument_id, instrument in ledger.instruments.items()
        if instrument_id in instrument_ids
        and instrument.symbol_status == "resolved"
        and instrument.yahoo_symbol
    }


def live_quotes(ledger: Ledger, today: date) -> dict[int, Quote]:
    """Today's delayed intraday prices of the instruments held today."""
    held = {instrument_id for _, instrument_id in held_positions(ledger, today)}
    symbols = _symbols(ledger, held)
    if not symbols:
        return {}
    live = {}
    for symbol, quote in market_data.intraday_quotes(symbols).items():
        on = quote.price_at.astimezone(market_data.BERLIN).date()
        if on == today:
            live[symbols[symbol]] = Quote(
                quote.price_micros, on, "intraday", quote.price_at
            )
    return live


def intraday(
    ledger: Ledger, book: PriceBook, today: date, range_: Literal["1d", "5d"]
) -> PortfolioIntradayOut:
    """Portfolio value at each 15-minute point of the last trading day or week.

    A position counts at its instrument's last point at or before the time, and
    before its first point (or without intraday prices) at its latest price
    before that day. Quantities are those held at the end of each point's day.
    """
    days = 1 if range_ == "1d" else 7
    held: set[int] = set()
    for offset in range(days):
        positions = held_positions(ledger, today - timedelta(days=offset))
        held.update(instrument_id for _, instrument_id in positions)
    symbols = _symbols(ledger, held)
    fetched = market_data.intraday_series(symbols, range_)
    series = {symbols[symbol]: points for symbol, points in fetched.items()}
    times = {
        instrument_id: [at for at, _ in points]
        for instrument_id, points in series.items()
    }

    def value_at(at: datetime | None, day: date) -> int:
        value = 0
        for (_, instrument_id), quantity in held_positions_on(day).items():
            index = (
                bisect_right(times.get(instrument_id, []), at) - 1
                if at is not None
                else -1
            )
            if index >= 0:
                price = series[instrument_id][index][1]
            elif (before := book.previous(instrument_id, day)) is not None:
                price = before.price_micros
            else:
                continue
            value += value_cents(quantity, price)
        return value

    positions_by_day: dict[date, dict[tuple[int, int], int]] = {}

    def held_positions_on(day: date) -> dict[tuple[int, int], int]:
        if day not in positions_by_day:
            positions_by_day[day] = held_positions(ledger, day)
        return positions_by_day[day]

    moments = sorted({at for points in series.values() for at, _ in points})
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
    positions: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
    for account_id, replay in sorted(ledger.replays(as_of).items()):
        for instrument_id, lots in replay.lots.items():
            quantity = sum(lot.quantity_e8 for lot in lots)
            if quantity > 0:
                cost = sum(lot.cost_cents for lot in lots)
                positions[instrument_id].append((account_id, quantity, cost))
    split_bookings: dict[int, list[date]] = defaultdict(list)
    held_by_day: dict[date, set[int]] = {}

    def held_before(instrument_id: int, day: date) -> bool:
        """Whether the user held the instrument at the end of the previous day."""
        before = day - timedelta(days=1)
        if before not in held_by_day:
            held_by_day[before] = {
                held_id for _, held_id in held_positions(ledger, before)
            }
        return instrument_id in held_by_day[before]

    for txn in ledger.transactions:
        if txn.kind == "split" and txn.instrument_id is not None:
            split_bookings[txn.instrument_id].append(txn.occurred_on)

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
        accounts = [
            PortfolioHoldingAccountOut(
                account_id=account_id,
                quantity_e8=account_quantity,
                cost_cents=account_cost,
                value_cents=value_cents(account_quantity, quote.price_micros),
            )
            for account_id, account_quantity, account_cost in rows
        ]
        value = sum(account.value_cents for account in accounts)
        for account in accounts:
            account_values[account.account_id] += account.value_cents
        kind_values[instrument.kind] += value
        day_change = None
        if previous is not None:
            day_change = value - sum(
                value_cents(account.quantity_e8, previous.price_micros)
                for account in accounts
            )
        split_on = instrument.last_split_on
        held.append(
            PortfolioHoldingOut(
                instrument=_instrument_out(instrument),
                quantity_e8=quantity,
                cost_cents=cost,
                price=_price_out(quote, as_of),
                value_cents=value,
                unrealized_gain_cents=value - cost,
                unrealized_return=_ratio(value - cost, cost),
                day_change_cents=day_change,
                split_pending=split_on is not None
                and not any(day >= split_on for day in split_bookings[instrument_id])
                and held_before(instrument_id, split_on),
                accounts=accounts,
            )
        )
    held.sort(key=lambda holding: -holding.value_cents)
    total_value = sum(holding.value_cents for holding in held)
    total_cost = sum(holding.cost_cents for holding in held)
    return PortfolioHoldingsOut(
        as_of=as_of,
        value_cents=total_value,
        cost_cents=total_cost,
        unrealized_gain_cents=total_value - total_cost,
        day_change_cents=sum(holding.day_change_cents or 0 for holding in held),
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
    # External flow: money paid into the depots that day (negative when paid out).
    flow_cents: int
    # The day's time-weighted return.
    day_return: Decimal


def value_series(ledger: Ledger, book: PriceBook, end: date) -> list[DayValue]:
    """Daily values and flows from the first booking to `end` (plan §7).

    An instrument counts from its first price on. Before that its bookings are
    left out, and on that day the shares already held enter at that price, as a
    transfer in would, so a missing price never shows as a loss or a gain.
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
    series: list[DayValue] = []
    previous_value = 0
    day = min(bookings)
    while day <= end:
        prices = {
            instrument_id: quote.price_micros
            for instrument_id in ledger.instrument_ids
            if counted(instrument_id, day)
            and (quote := book.quote(instrument_id, day)) is not None
        }
        flow = 0
        for (_, instrument_id), quantity in held.items():
            if counted_from[instrument_id] == day:
                flow += value_cents(quantity, prices[instrument_id])
        for account_id, instrument_id, quantity in moves.get(day, []):
            held[(account_id, instrument_id)] = quantity
        for txn in bookings.get(day, []):
            if not counted(txn.instrument_id, day):
                continue
            if txn.kind in ("transfer_in", "transfer_out"):
                assert txn.instrument_id is not None
                assert txn.quantity_e8 is not None
                moved = value_cents(txn.quantity_e8, prices[txn.instrument_id])
                flow += moved if txn.kind == "transfer_in" else -moved
            else:
                flow -= txn.net_cents
        value = sum(
            value_cents(quantity, prices[instrument_id])
            for (_, instrument_id), quantity in held.items()
            if instrument_id in prices
        )
        if previous_value > 0:
            day_return = Decimal(value - flow) / previous_value - 1
        elif flow > 0:
            day_return = Decimal(value) / flow - 1
        else:
            day_return = Decimal(0)
        series.append(DayValue(day, value, flow, day_return))
        previous_value = value
        day += timedelta(days=1)
    return series


def irr(
    flows: Iterable[tuple[date, int]], end: date, end_value_cents: int
) -> tuple[float, bool] | None:
    """Money-weighted return: the rate at which the flows grow into the end value.

    Flows are money paid in (negative when paid out). Returns the rate and
    whether it is annualized, which it is only over a year or more; None when
    no rate solves the equation within (-100 %, +100 000 %) of the period.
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
    if (low_surplus > 0) == (surplus(high) > 0):
        return None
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


def performance(
    ledger: Ledger, book: PriceBook, start: date | None, end: date
) -> PortfolioPerformanceOut:
    series = value_series(ledger, book, end)
    if series and (start is None or start < series[0].day):
        start = series[0].day
    start = start or end
    before = [point for point in series if point.day < start]
    in_range = [point for point in series if point.day >= start]
    invested = sum(point.flow_cents for point in before)
    start_value = before[-1].value_cents if before else 0
    factor = Decimal(1)
    points = []
    for point in in_range:
        invested += point.flow_cents
        factor *= 1 + point.day_return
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
        + [(point.day, point.flow_cents) for point in in_range],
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
        ttwror=float(factor - 1) if in_range else None,
        irr=money_weighted[0] if money_weighted else None,
        irr_annualized=money_weighted[1] if money_weighted else False,
        points=points,
        stale=[
            holding.instrument
            for holding in holdings_now.holdings
            if holding.price.stale
        ],
        unpriced=holdings_now.unpriced,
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
    """Every day over a year at most, else month ends and the end date.

    The expense balance query adds two columns per date, and SQLite allows 2000.
    """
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
    balances = BalanceAnchorService(db, user_id=user_id).balances_as_of(
        [datetime.combine(day, time.max) for day in days]
    )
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
        stale=[
            holding.instrument
            for holding in holdings_now.holdings
            if holding.price.stale
        ],
        unpriced=holdings_now.unpriced,
    )
