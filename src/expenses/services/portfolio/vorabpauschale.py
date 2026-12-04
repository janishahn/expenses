"""An estimate of the Vorabpauschale (§18 InvStG) the depots owe for a year.

Per share of a fund: Basisertrag = the first price of the year × Basiszins ×
70 %, capped at the last price minus the first price plus the year's
distributions; the Vorabpauschale is that minus the distributions, never below
zero. A lot bought during the year owes a twelfth less for each full month
before the month it was bought. Only shares held at the end of the year owe it,
after the fund type's partial exemption (Teilfreistellung). It counts as
received on the first working day of the next year, when the bank debits the
tax.

The law takes the fund's redemption price (NAV); the app has the Xetra close or
the user's own price, so every figure here is an estimate. Distributions per
share come from the user's own dividend bookings. Church tax and the saver's
allowance are not tracked: the tax shown is the full 26.375 %.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal, cast

from expenses.db.models import Instrument, PortfolioTransaction
from expenses.services.portfolio.analytics import _SAME_SPLIT, Ledger
from expenses.services.portfolio.ledger import DepotReplay
from expenses.services.portfolio.valuation import PriceBook, Quote

FundType = Literal["equity", "mixed", "real_estate", "foreign_real_estate", "other"]

# The BMF's Basiszins for each year (§18 Abs. 4 InvStG), published each January.
BASISZINS: dict[int, Decimal] = {
    2023: Decimal("0.0255"),  # BMF letter of 2023-01-04
    2024: Decimal("0.0229"),  # BMF letter of 2024-01-05, BStBl I 2024 S. 154
    2025: Decimal("0.0253"),  # BMF letter of 2025-01-10
    2026: Decimal("0.0320"),  # BMF letter of 2026-01-13
}

# Teilfreistellung per fund type (§20 InvStG), in basis points.
PARTIAL_EXEMPTION_BP: dict[str, int] = {
    "equity": 3000,
    "mixed": 1500,
    "real_estate": 6000,
    "foreign_real_estate": 8000,
    "other": 0,
}

# Kapitalertragsteuer 25 % plus 5.5 % Solidaritätszuschlag on it.
TAX_RATE = Decimal("0.26375")
_BASISERTRAG_SHARE = Decimal("0.7")

# A first price later than this in January, or a last price earlier than this
# in December, is too far from the year's turn to stand in for it.
PRICE_WINDOW = timedelta(days=13)
# Payments of one fund booked in different depots this close are one payment.
_SAME_PAYMENT = timedelta(days=7)

MissingReason = Literal["no_first_price", "no_last_price", "split_not_booked"]


@dataclass(frozen=True)
class EstimateRow:
    account_id: int
    instrument: Instrument
    fund_type: FundType
    # True when the fund type is the default for an ETF, not the user's setting.
    fund_type_assumed: bool
    partial_exemption_bp: int
    quantity_e8: int
    # Both prices in the units of the shares held at the end of the year.
    first_price: Quote
    last_price: Quote
    distributions_per_share_micros: int
    vorabpauschale_cents: int
    taxable_cents: int
    tax_cents: int
    # The Vorabpauschale tax booked for this fund in this depot in the next
    # year; None when none is booked.
    booked_tax_cents: int | None


@dataclass(frozen=True)
class MissingRow:
    account_id: int
    instrument: Instrument
    quantity_e8: int
    reason: MissingReason


@dataclass(frozen=True)
class Estimate:
    year: int
    # None when the BMF has not published one for the year (or no estimate is
    # possible yet).
    basiszins: Decimal | None
    # The holdings date: the end of the year, or today while it runs.
    through: date
    # True while the year runs: the last price is today's, not the year's.
    running: bool
    rows: list[EstimateRow]
    missing: list[MissingRow]
    # Held funds of unknown type, which need a fund type to be estimated.
    unclassified: list[Instrument]
    # Every Vorabpauschale tax booked in the next year, matched to a row or not.
    booked_tax_cents: int

    @property
    def vorabpauschale_cents(self) -> int:
        return sum(row.vorabpauschale_cents for row in self.rows)

    @property
    def taxable_cents(self) -> int:
        return sum(row.taxable_cents for row in self.rows)

    @property
    def tax_cents(self) -> int:
        return sum(row.tax_cents for row in self.rows)


def _cents(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def is_booked_vorabpauschale(txn: PortfolioTransaction) -> bool:
    """A tax booking for a fund that the importers (or the user) marked as the
    Vorabpauschale."""
    return (
        txn.kind == "tax"
        and txn.instrument_id is not None
        and (txn.note or "").strip().lower().startswith("vorabpauschale")
    )


def dividend_gross_cents(txn: PortfolioTransaction) -> int:
    """A dividend's gross; one booked with its net but no gross is taken as
    net plus its tax and fee."""
    if txn.gross_cents == 0 and txn.net_cents > 0:
        return txn.net_cents + txn.tax_cents + txn.fee_cents
    return txn.gross_cents


def fund_type_of(
    instrument: Instrument, fund_types: dict[int, str | None]
) -> tuple[FundType, bool] | None:
    """The fund type and whether it is assumed; None when not subject."""
    chosen = fund_types.get(instrument.id)
    if chosen is not None:
        return cast(FundType, chosen), False
    if instrument.kind == "etf":
        return "equity", True
    return None


def _in_units(
    ledger: Ledger, instrument_id: int, micros: Decimal, on: date, through: date
) -> Decimal:
    """A per-share amount of `on` in the share units of `through`."""
    numerator, denominator = ledger.split_since(instrument_id, on, through)
    return micros * denominator / numerator


def _price_in_units(
    ledger: Ledger, instrument: Instrument, micros: int, on: date, through: date
) -> Decimal:
    """A price of `on` in the share units of `through`: by the booked splits,
    and by the split the market reports when no depot booked it, as when the
    fund was bought only after it."""
    price = _in_units(ledger, instrument.id, Decimal(micros), on, through)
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


def held_on(replay: DepotReplay, instrument_id: int, day: date) -> int:
    """Shares of an instrument a depot held at the end of a day."""
    held = 0
    for moved_on, moved_id, after in replay.quantities:
        if moved_on > day:
            break
        if moved_id == instrument_id:
            held = after
    return held


def distribution_rates(
    ledger: Ledger,
    replays: dict[int, DepotReplay],
    after: date,
    through: date,
) -> dict[int, Decimal]:
    """Gross distributions per share of each fund paid after one date through
    another, in micros and in the share units of `through`.

    A payment's rate is its gross over the shares it paid on: the booking's
    quantity, else what the depot held the day before, in that day's units; a
    depot holding into a split it has not booked has no such count. Brokers
    book one payment on their own value dates, so payments of a fund in
    different depots within a week count once; several in one depot on one day
    add up.
    """
    by_depot: dict[tuple[int, date, int], Decimal] = defaultdict(Decimal)
    for txn in ledger.transactions:
        if txn.kind != "dividend" or not after < txn.occurred_on <= through:
            continue
        assert txn.instrument_id is not None
        entitled = txn.quantity_e8
        replay = replays.get(txn.account_id)
        if not entitled and replay is not None:
            instrument = ledger.instruments[txn.instrument_id]
            if _unbooked_split(
                ledger, replay, txn.account_id, instrument, txn.occurred_on
            ):
                continue
            before = txn.occurred_on - timedelta(days=1)
            numerator, denominator = ledger.split_since(
                txn.instrument_id, before, txn.occurred_on
            )
            entitled = (
                held_on(replay, txn.instrument_id, before) * numerator // denominator
            )
        if not entitled or entitled <= 0:
            continue
        rate = Decimal(dividend_gross_cents(txn)) * 10**12 / entitled
        by_depot[(txn.instrument_id, txn.occurred_on, txn.account_id)] += _in_units(
            ledger, txn.instrument_id, rate, txn.occurred_on, through
        )
    # One payment: (first day, its depots, the largest rate).
    payments: dict[int, list[tuple[date, set[int], Decimal]]] = defaultdict(list)
    for (instrument_id, day, account_id), rate in sorted(by_depot.items()):
        known = payments[instrument_id]
        if (
            known
            and day - known[-1][0] <= _SAME_PAYMENT
            and account_id not in known[-1][1]
        ):
            first_day, accounts, largest = known[-1]
            known[-1] = (first_day, accounts | {account_id}, max(largest, rate))
        else:
            known.append((day, {account_id}, rate))
    return {
        instrument_id: sum((rate for _, _, rate in known), Decimal(0))
        for instrument_id, known in payments.items()
    }


def _unbooked_split(
    ledger: Ledger,
    replay: DepotReplay,
    account_id: int,
    instrument: Instrument,
    through: date,
) -> bool:
    """Whether the depot held the fund into a split, booked elsewhere or
    reported by the market, without booking one since: its shares are then in
    older units than the prices. Holdings flags the same as a pending split."""
    split_days = {day for day, _, _ in ledger.splits.get(instrument.id, ())}
    if instrument.last_split_on is not None:
        split_days.add(instrument.last_split_on)
    booked = [
        day for day, _, _ in ledger.split_bookings.get((account_id, instrument.id), ())
    ]
    return any(
        held_on(replay, instrument.id, day - timedelta(days=1)) > 0
        and not any(day <= booked_on <= through for booked_on in booked)
        for day in split_days
        if day <= through
    )


def _first_price(book: PriceBook, instrument_id: int, year: int) -> Quote | None:
    start = date(year, 1, 1)
    quote = next((q for q in book.observations(instrument_id) if q.on >= start), None)
    if quote is None or quote.on > start + PRICE_WINDOW:
        return None
    return quote


def _last_price(
    book: PriceBook, instrument_id: int, year: int, through: date, running: bool
) -> Quote | None:
    quote = book.quote(instrument_id, through)
    if quote is None or quote.on.year != year:
        return None
    if not running and quote.on < through - PRICE_WINDOW:
        return None
    return quote


def estimate(
    ledger: Ledger,
    book: PriceBook,
    fund_types: dict[int, str | None],
    year: int,
    today: date,
) -> Estimate:
    """Estimate the Vorabpauschale for `year` from a ledger of real depots.

    `book` must hold the prices of the year (load it with `since` at the
    year's start at the latest).
    """
    year_end = date(year, 12, 31)
    running = year_end >= today
    through = min(year_end, today)
    next_year_booked: dict[tuple[int, int], int] = defaultdict(int)
    for txn in ledger.transactions:
        if txn.occurred_on.year == year + 1 and is_booked_vorabpauschale(txn):
            assert txn.instrument_id is not None
            next_year_booked[(txn.account_id, txn.instrument_id)] += txn.tax_cents
    basiszins = BASISZINS.get(year) if year <= today.year else None
    if basiszins is None:
        return Estimate(
            year, None, through, running, [], [], [], sum(next_year_booked.values())
        )

    replays = ledger.replays(through)
    # The fund's distributions, wherever its shares were when it paid.
    distributions = distribution_rates(ledger, replays, date(year - 1, 12, 31), through)

    rows: list[EstimateRow] = []
    missing: list[MissingRow] = []
    unclassified: dict[int, Instrument] = {}
    for account_id, replay in sorted(replays.items()):
        for instrument_id, lots in sorted(replay.lots.items()):
            quantity = sum(lot.quantity_e8 for lot in lots)
            if quantity <= 0:
                continue
            instrument = ledger.instruments[instrument_id]
            typed = fund_type_of(instrument, fund_types)
            if typed is None:
                if instrument.kind in ("fund", None):
                    unclassified[instrument_id] = instrument
                continue
            fund_type, assumed = typed
            first = _first_price(book, instrument_id, year)
            last = _last_price(book, instrument_id, year, through, running)
            if first is None:
                missing.append(
                    MissingRow(account_id, instrument, quantity, "no_first_price")
                )
                continue
            if last is None:
                missing.append(
                    MissingRow(account_id, instrument, quantity, "no_last_price")
                )
                continue
            if _unbooked_split(ledger, replay, account_id, instrument, through):
                missing.append(
                    MissingRow(account_id, instrument, quantity, "split_not_booked")
                )
                continue
            distributed = distributions.get(instrument_id, Decimal(0))
            first_micros = _price_in_units(
                ledger, instrument, first.price_micros, first.on, through
            )
            last_micros = _price_in_units(
                ledger, instrument, last.price_micros, last.on, through
            )
            basisertrag = first_micros * basiszins * _BASISERTRAG_SHARE
            per_share = max(
                Decimal(0),
                min(basisertrag, last_micros - first_micros + distributed)
                - distributed,
            )
            # Micros per share × shares (e8) → cents: divide by 10**4 × 10**8.
            scale = Decimal(10**12)
            months_owed = sum(
                Decimal(lot.quantity_e8)
                * (13 - lot.acquired_on.month if lot.acquired_on.year == year else 12)
                for lot in lots
            )
            vorabpauschale = _cents(per_share * months_owed / 12 / scale)
            exemption = PARTIAL_EXEMPTION_BP[fund_type]
            taxable = _cents(Decimal(vorabpauschale) * (10_000 - exemption) / 10_000)
            rows.append(
                EstimateRow(
                    account_id=account_id,
                    instrument=instrument,
                    fund_type=fund_type,
                    fund_type_assumed=assumed,
                    partial_exemption_bp=exemption,
                    quantity_e8=quantity,
                    first_price=Quote(
                        _cents(first_micros), first.on, first.source, first.at
                    ),
                    last_price=Quote(
                        _cents(last_micros), last.on, last.source, last.at
                    ),
                    distributions_per_share_micros=_cents(distributed),
                    vorabpauschale_cents=vorabpauschale,
                    taxable_cents=taxable,
                    tax_cents=_cents(taxable * TAX_RATE),
                    booked_tax_cents=next_year_booked.get((account_id, instrument_id)),
                )
            )
    return Estimate(
        year=year,
        basiszins=basiszins,
        through=through,
        running=running,
        rows=rows,
        missing=missing,
        unclassified=sorted(unclassified.values(), key=lambda item: item.isin),
        booked_tax_cents=sum(next_year_booked.values()),
    )
