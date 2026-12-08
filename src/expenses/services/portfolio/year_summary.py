"""A calendar year of the real depots: realized gains, dividends, taxes, fees
and the positions closed that year, with a CSV of the year's bookings.

Gains are the app's economic FIFO (proceeds before tax minus cost, fees in
both), not the taxable gain: no partial exemption, no Vorabpauschale credit and
no loss pots. So this is a summary of booked figures, not a tax report.
"""

import csv
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from io import StringIO

from expenses.db.models import Instrument, PortfolioTransaction
from expenses.services.csv_utils import sanitize_csv_value
from expenses.services.portfolio.analytics import Ledger, value_series
from expenses.services.portfolio.ledger import (
    DepotReplay,
    dividend_gross_cents,
    format_quantity,
    ledger_order,
)
from expenses.services.portfolio.valuation import PriceBook
from expenses.services.portfolio.vorabpauschale import is_booked_vorabpauschale

_ADDS = ("buy", "transfer_in")
_MOVES = ("buy", "sell", "transfer_in", "transfer_out", "split")
# How long shares may take from one real depot to another.
_IN_TRANSIT = timedelta(days=14)


@dataclass
class KindTotals:
    """Realized gains and dividends of one instrument kind (None: unknown)."""

    kind: str | None
    sales: int = 0
    # Without the sales of unknown cost, counted apart.
    realized_gain_cents: int = 0
    unknown_cost_sales: int = 0
    dividends_gross_cents: int = 0
    dividends_tax_cents: int = 0
    dividends_net_cents: int = 0


@dataclass
class TaxLines:
    """The year's taxes by where they were booked, each signed (a refund is
    negative). The lines are disjoint and add up to `total_cents`."""

    on_purchases_cents: int = 0
    on_sales_cents: int = 0
    on_dividends_cents: int = 0
    vorabpauschale_cents: int = 0
    # Standalone tax bookings other than the Vorabpauschale.
    other_cents: int = 0
    refunds_cents: int = 0

    @property
    def total_cents(self) -> int:
        return (
            self.on_purchases_cents
            + self.on_sales_cents
            + self.on_dividends_cents
            + self.vorabpauschale_cents
            + self.other_cents
            + self.refunds_cents
        )


@dataclass
class FeeLines:
    """The year's fees by where they were booked. Fees on purchases and sales
    are already inside the realized gains (in the cost or the proceeds)."""

    on_purchases_cents: int = 0
    on_sales_cents: int = 0
    on_dividends_cents: int = 0
    standalone_cents: int = 0

    @property
    def total_cents(self) -> int:
        return (
            self.on_purchases_cents
            + self.on_sales_cents
            + self.on_dividends_cents
            + self.standalone_cents
        )


@dataclass
class ClosedPosition:
    """A security whose shares across the real depots went to none this year,
    by at least one sale, with the result since it was last opened."""

    instrument: Instrument
    opened_on: date
    closed_on: date
    account_ids: list[int]
    proceeds_cents: int = 0
    # None once a sale took missing shares, whose cost is unknown.
    cost_cents: int | None = 0
    # Proceeds before tax minus FIFO cost, as in the realized gains.
    realized_gain_cents: int | None = 0
    dividends_net_cents: int = 0
    # Taxes on the sales and the security's own tax bookings, signed.
    taxes_cents: int = 0

    @property
    def result_cents(self) -> int | None:
        """Gain after the taxes, with the dividends received after theirs."""
        if self.realized_gain_cents is None:
            return None
        return self.realized_gain_cents + self.dividends_net_cents - self.taxes_cents


@dataclass(frozen=True)
class Sale:
    transaction: PortfolioTransaction
    # None when the sale took missing shares.
    cost_cents: int | None

    @property
    def proceeds_cents(self) -> int:
        return self.transaction.net_cents + self.transaction.tax_cents

    @property
    def gain_cents(self) -> int | None:
        if self.cost_cents is None:
            return None
        return self.proceeds_cents - self.cost_cents


@dataclass
class YearSummary:
    year: int
    # Years with any booking in the real depots, ascending.
    years: list[int]
    kinds: list[KindTotals] = field(default_factory=list)
    taxes: TaxLines = field(default_factory=TaxLines)
    fees: FeeLines = field(default_factory=FeeLines)
    closed: list[ClosedPosition] = field(default_factory=list)
    # The year's bookings that move cash, in ledger order.
    bookings: list[PortfolioTransaction] = field(default_factory=list)
    sales: dict[int, Sale] = field(default_factory=dict)

    @property
    def realized_gain_cents(self) -> int:
        return sum(kind.realized_gain_cents for kind in self.kinds)

    @property
    def unknown_cost_sales(self) -> int:
        return sum(kind.unknown_cost_sales for kind in self.kinds)

    @property
    def dividends_gross_cents(self) -> int:
        return sum(kind.dividends_gross_cents for kind in self.kinds)

    @property
    def dividends_tax_cents(self) -> int:
        return sum(kind.dividends_tax_cents for kind in self.kinds)

    @property
    def dividends_net_cents(self) -> int:
        return sum(kind.dividends_net_cents for kind in self.kinds)


def _closed_positions(
    ledger: Ledger,
    replays: dict[int, DepotReplay],
    year: int,
    sales: dict[int, Sale],
) -> list[ClosedPosition]:
    """Episodes per security, from the day shares were added to an empty
    holding to the day the real depots held none again; listed when a sale
    that year was part of it. Shares moved out and into another real depot
    within a while stay in their episode, and dividends and taxes booked after
    the close still belong to it."""
    # Shares per (depot, instrument) at the end of each day a booking moved some.
    held_after: dict[tuple[int, int, date], int] = {}
    for account_id, replay in replays.items():
        for day, moved_id, quantity in replay.quantities:
            held_after[(account_id, moved_id, day)] = quantity
    by_instrument: dict[int, list[PortfolioTransaction]] = defaultdict(list)
    for txn in ledger.transactions:
        if txn.instrument_id is not None:
            by_instrument[txn.instrument_id].append(txn)
    closed = []
    for instrument_id, txns in by_instrument.items():
        by_day: dict[date, list[PortfolioTransaction]] = defaultdict(list)
        for txn in txns:
            by_day[txn.occurred_on].append(txn)
        # Stored transfers only: a derived one moves no shares between depots.
        moved_in = sorted(
            txn.occurred_on
            for txn in txns
            if txn.kind == "transfer_in" and txn.reason is None
        )
        # The day shares moved out are due in another real depot.
        arriving: date | None = None
        held: dict[int, int] = {}
        episode: ClosedPosition | None = None
        # The episode last closed, for its late dividends and taxes.
        ended: ClosedPosition | None = None
        sold = False
        for day, booked in sorted(by_day.items()):
            if episode is None and any(txn.kind in _ADDS for txn in booked):
                episode = ClosedPosition(
                    ledger.instruments[instrument_id], day, day, []
                )
                ended = None
                arriving = None
                sold = False
            if episode is None:
                for txn in booked:
                    if ended is not None and txn.kind == "dividend":
                        ended.dividends_net_cents += txn.net_cents
                    elif ended is not None and txn.kind == "tax":
                        ended.taxes_cents += txn.tax_cents
                continue
            for txn in booked:
                if txn.account_id not in episode.account_ids and txn.kind in _MOVES:
                    episode.account_ids.append(txn.account_id)
                if txn.kind == "sell":
                    sold = sold or day.year == year
                    sale = sales[txn.id]
                    episode.proceeds_cents += sale.proceeds_cents
                    if episode.cost_cents is None or sale.cost_cents is None:
                        episode.cost_cents = episode.realized_gain_cents = None
                    else:
                        assert episode.realized_gain_cents is not None
                        episode.cost_cents += sale.cost_cents
                        episode.realized_gain_cents += (
                            sale.proceeds_cents - sale.cost_cents
                        )
                    episode.taxes_cents += txn.tax_cents
                elif txn.kind == "dividend":
                    episode.dividends_net_cents += txn.net_cents
                elif txn.kind == "tax":
                    episode.taxes_cents += txn.tax_cents
                if (txn.account_id, instrument_id, day) in held_after:
                    held[txn.account_id] = held_after[
                        (txn.account_id, instrument_id, day)
                    ]
            if sum(held.values()) > 0:
                arriving = None
                continue
            # Moved out on their way into another real depot: still held.
            if any(txn.kind == "transfer_out" and txn.reason is None for txn in booked):
                arriving = next(
                    (on for on in moved_in if day < on <= day + _IN_TRANSIT), None
                )
            if arriving is not None and day < arriving:
                continue
            # Shares that only moved out of the real depots have no result.
            if sold and day.year == year:
                episode.closed_on = day
                episode.account_ids.sort()
                closed.append(episode)
                ended = episode
            episode = None
    closed.sort(key=lambda position: (position.closed_on, position.instrument.isin))
    return closed


def year_summary(ledger: Ledger, year: int) -> YearSummary:
    """The summary of one year from a ledger of the real depots."""
    summary = YearSummary(
        year=year, years=sorted({txn.occurred_on.year for txn in ledger.transactions})
    )
    replays = ledger.replays()
    for replay in replays.values():
        for disposal in replay.disposals:
            if disposal.transaction.kind == "sell":
                summary.sales[disposal.transaction.id] = Sale(
                    disposal.transaction, disposal.cost_cents
                )
    kinds: dict[str | None, KindTotals] = {}

    def kind_of(txn: PortfolioTransaction) -> KindTotals:
        assert txn.instrument is not None
        kind = txn.instrument.kind
        if kind not in kinds:
            kinds[kind] = KindTotals(kind)
        return kinds[kind]

    taxes, fees = summary.taxes, summary.fees
    for txn in sorted(ledger.transactions, key=ledger_order):
        if txn.occurred_on.year != year or txn.kind in (
            "transfer_in",
            "transfer_out",
            "split",
        ):
            continue
        summary.bookings.append(txn)
        if txn.kind == "buy":
            taxes.on_purchases_cents += txn.tax_cents
            fees.on_purchases_cents += txn.fee_cents
        elif txn.kind == "sell":
            totals = kind_of(txn)
            totals.sales += 1
            gain = summary.sales[txn.id].gain_cents
            if gain is None:
                totals.unknown_cost_sales += 1
            else:
                totals.realized_gain_cents += gain
            taxes.on_sales_cents += txn.tax_cents
            fees.on_sales_cents += txn.fee_cents
        elif txn.kind == "dividend":
            totals = kind_of(txn)
            totals.dividends_gross_cents += dividend_gross_cents(txn)
            totals.dividends_tax_cents += txn.tax_cents
            totals.dividends_net_cents += txn.net_cents
            taxes.on_dividends_cents += txn.tax_cents
            fees.on_dividends_cents += txn.fee_cents
        elif txn.kind == "fee":
            fees.standalone_cents += txn.fee_cents
            taxes.other_cents += txn.tax_cents
        elif is_booked_vorabpauschale(txn):
            taxes.vorabpauschale_cents += txn.tax_cents
        elif txn.tax_cents < 0:
            taxes.refunds_cents += txn.tax_cents
        else:
            taxes.other_cents += txn.tax_cents
    summary.kinds = sorted(
        kinds.values(), key=lambda totals: (totals.kind is None, totals.kind or "")
    )
    summary.closed = _closed_positions(ledger, replays, year, summary.sales)
    return summary


@dataclass(frozen=True)
class YearValue:
    """The year's value in the series of `period_returns`, whose year gain it
    completes: start + net invested + gain = end."""

    # 1 January, or the first booking's day when the history starts that year.
    start_on: date
    # 31 December, or today while the year runs.
    end_on: date
    # At the end of the day before `start_on`.
    start_value_cents: int
    net_invested_cents: int
    end_value_cents: int
    # The TER-based estimate of the funds' costs, already inside their prices;
    # None when no fund with a TER was held.
    fund_costs_cents: int | None

    @property
    def gain_cents(self) -> int:
        return self.end_value_cents - self.start_value_cents - self.net_invested_cents


def year_value(
    ledger: Ledger, book: PriceBook, year: int, today: date, ters: dict[int, int]
) -> YearValue | None:
    """The year through today; None when the history has no day in it.

    Fund costs add each day's value of each fund times its TER (`ter_e5`, per
    instrument id) over the days of the year.
    """
    first, last = date(year, 1, 1), min(date(year, 12, 31), today)
    if last < first:
        return None
    days = {first + timedelta(days=offset) for offset in range((last - first).days + 1)}
    series = value_series(ledger, book, last, days)
    in_year = [point for point in series if point.day >= first]
    if not in_year:
        return None
    start_value = (
        series[-len(in_year) - 1].value_cents if len(series) > len(in_year) else 0
    )
    held_fund = False
    costs = 0
    for point in in_year:
        assert point.instrument_values is not None
        for instrument_id, ter in ters.items():
            value = point.instrument_values.get(instrument_id, 0)
            held_fund = held_fund or value > 0
            costs += value * ter
    days_in_year = (date(year + 1, 1, 1) - first).days
    return YearValue(
        start_on=in_year[0].day,
        end_on=last,
        start_value_cents=start_value,
        net_invested_cents=sum(point.flow_cents for point in in_year),
        end_value_cents=in_year[-1].value_cents,
        fund_costs_cents=(
            round(Fraction(costs, 10**5 * days_in_year)) if held_fund else None
        ),
    )


def _euros(cents: int | None) -> str:
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    whole, rest = divmod(abs(cents), 100)
    return f"{sign}{whole}.{rest:02d}"


_SECTIONS = {
    "buy": "Purchase",
    "sell": "Sale",
    "dividend": "Dividend",
    "fee": "Fee",
    "tax": "Tax",
}

BOOKING_COLUMNS = [
    "Section",
    "Date",
    "Depot",
    "ISIN",
    "Security",
    "Quantity",
    "Gross",
    "Fee",
    "Tax",
    "Net",
    "Cost",
    "Gain",
]
CLOSED_COLUMNS = [
    "ISIN",
    "Security",
    "Opened",
    "Closed",
    "Depots",
    "Proceeds",
    "Cost",
    "Gain",
    "Dividends",
    "Taxes",
    "Result",
]


def bookings_csv(summary: YearSummary, depot_names: dict[int, str]) -> Iterator[str]:
    """The year's bookings, one row each. Every money column adds up to the
    summary: Gain over the sales to the realized gain (a sale of unknown cost
    has no Cost or Gain), Tax to the taxes, Fee to
    the fees, Gross over the dividends to the gross dividends. Amounts in EUR,
    Gross as booked, Tax signed (a refund is negative)."""
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(BOOKING_COLUMNS)
    for txn in summary.bookings:
        sale = summary.sales.get(txn.id)
        instrument = txn.instrument
        section = _SECTIONS[txn.kind]
        if is_booked_vorabpauschale(txn):
            section = "Vorabpauschale"
        writer.writerow(
            [
                section,
                txn.occurred_on.isoformat(),
                sanitize_csv_value(depot_names.get(txn.account_id, "")),
                instrument.isin if instrument is not None else "",
                sanitize_csv_value(
                    (instrument.name or "") if instrument is not None else ""
                ),
                format_quantity(txn.quantity_e8) if txn.quantity_e8 else "",
                _euros(
                    dividend_gross_cents(txn)
                    if txn.kind == "dividend"
                    else txn.gross_cents
                ),
                _euros(txn.fee_cents),
                _euros(txn.tax_cents),
                _euros(txn.net_cents),
                _euros(sale.cost_cents if sale is not None else None),
                _euros(sale.gain_cents if sale is not None else None),
            ]
        )
    yield output.getvalue()


def closed_csv(summary: YearSummary, depot_names: dict[int, str]) -> Iterator[str]:
    """The positions closed in the year, one row each, amounts in EUR."""
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(CLOSED_COLUMNS)
    for position in summary.closed:
        writer.writerow(
            [
                position.instrument.isin,
                sanitize_csv_value(position.instrument.name or ""),
                position.opened_on.isoformat(),
                position.closed_on.isoformat(),
                sanitize_csv_value(
                    "; ".join(
                        depot_names.get(account_id, "")
                        for account_id in position.account_ids
                    )
                ),
                _euros(position.proceeds_cents),
                _euros(position.cost_cents),
                _euros(position.realized_gain_cents),
                _euros(position.dividends_net_cents),
                _euros(position.taxes_cents),
                _euros(position.result_cents),
            ]
        )
    yield output.getvalue()
