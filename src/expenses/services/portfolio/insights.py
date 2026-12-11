"""Dividend income from the ledger, and allocation by the user's own tags.

Dividend amounts are the broker's EUR bookings; no external dividend data.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from expenses.db.models import Instrument
from expenses.schemas.portfolio import PortfolioInstrumentOut, PortfolioUnpricedOut
from expenses.services.portfolio.analytics import Ledger, holdings
from expenses.services.portfolio.ledger import DepotReplay, dividend_gross_cents
from expenses.services.portfolio.valuation import PriceBook

# Payments of one fund booked in different depots this close are one payment.
_SAME_PAYMENT = timedelta(days=7)


def _cents(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _in_units(
    ledger: Ledger,
    account_id: int,
    instrument_id: int,
    micros: Decimal,
    on: date,
    through: date,
) -> Decimal:
    """An amount per share of a depot on `on` in the market's shares of
    `through`."""
    ratio = ledger.units(instrument_id, on, account_id) / ledger.units(
        instrument_id, through
    )
    return micros * ratio.numerator / ratio.denominator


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
            ratio = ledger.units(
                txn.instrument_id, txn.occurred_on, txn.account_id
            ) / ledger.units(txn.instrument_id, before, txn.account_id)
            entitled = (
                held_on(replay, txn.instrument_id, before)
                * ratio.numerator
                // ratio.denominator
            )
        if not entitled or entitled <= 0:
            continue
        rate = Decimal(dividend_gross_cents(txn)) * 10**12 / entitled
        by_depot[(txn.instrument_id, txn.occurred_on, txn.account_id)] += _in_units(
            ledger, txn.account_id, txn.instrument_id, rate, txn.occurred_on, through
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
    reported by the market, without booking it by `through`: its shares are
    then in older units than the prices. Holdings flags the same as a pending split."""
    for split in ledger.splits.get(instrument.id, ()):
        booked_on = split.booked.get(account_id)
        if (
            split.on <= through
            and held_on(replay, instrument.id, split.on - timedelta(days=1)) > 0
            and (booked_on is None or booked_on > through)
        ):
            return True
    return False


@dataclass(frozen=True)
class IncomeHolding:
    instrument: Instrument
    # Gross dividends booked for it in the window, all real depots.
    received_gross_cents: int
    quantity_e8: int
    cost_cents: int
    # The window's gross dividends per share × the shares held now.
    projected_gross_cents: int
    # Today's value; None while unpriced.
    value_cents: int | None
    # The projection over today's value; None while unpriced or stale.
    dividend_yield: float | None

    @property
    def yield_on_cost(self) -> float | None:
        if self.cost_cents <= 0:
            return None
        return float(Decimal(self.projected_gross_cents) / self.cost_cents)


@dataclass(frozen=True)
class DividendIncome:
    # The window: after `start`, through `end` (today).
    start: date
    end: date
    gross_cents: int
    tax_cents: int
    net_cents: int
    holdings: list[IncomeHolding]

    @property
    def projected_gross_cents(self) -> int:
        return sum(holding.projected_gross_cents for holding in self.holdings)


def _year_before(day: date) -> date:
    """The same date a year earlier; 29 February goes to the 28th."""
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=28)


def dividend_income(ledger: Ledger, book: PriceBook, today: date) -> DividendIncome:
    """The last 12 months' dividends, and the next 12 months' at the same rate
    per share (see `distribution_rates`) for the shares held today, before tax,
    with the yield on today's value as `holdings` has it.

    A payment dated after today stays out.
    """
    start = _year_before(today)
    replays = ledger.replays(today)
    gross = tax = net = 0
    received: dict[int, int] = defaultdict(int)
    for txn in ledger.transactions:
        if txn.kind != "dividend" or not start < txn.occurred_on <= today:
            continue
        assert txn.instrument_id is not None
        gross += dividend_gross_cents(txn)
        tax += txn.tax_cents
        net += txn.net_cents
        received[txn.instrument_id] += dividend_gross_cents(txn)
    rates = distribution_rates(ledger, replays, start, today)
    open_lots: dict[int, tuple[int, int]] = defaultdict(lambda: (0, 0))
    # The shares in the market's units of today, which the rates are per: a
    # depot may book a split days before the market's date.
    in_market: dict[int, Fraction] = defaultdict(Fraction)
    for account_id, replay in replays.items():
        for instrument_id, lots in replay.lots.items():
            quantity, cost = open_lots[instrument_id]
            held = sum(lot.quantity_e8 for lot in lots)
            open_lots[instrument_id] = (
                quantity + held,
                cost + sum(lot.cost_cents for lot in lots),
            )
            in_market[instrument_id] += (
                held
                * ledger.units(instrument_id, today)
                / ledger.units(instrument_id, today, account_id)
            )
    priced = {
        holding.instrument.id: holding
        for holding in holdings(ledger, book, today).holdings
    }
    paying = []
    for instrument_id, amount in received.items():
        quantity, cost = open_lots.get(instrument_id, (0, 0))
        if quantity <= 0:
            continue
        rate = rates.get(instrument_id, Decimal(0))
        # Micros per share × shares (e8) → cents.
        projected = _cents(
            rate
            * Decimal(in_market[instrument_id].numerator)
            / in_market[instrument_id].denominator
            / 10**12
        )
        holding = priced.get(instrument_id)
        paying.append(
            IncomeHolding(
                instrument=ledger.instruments[instrument_id],
                received_gross_cents=amount,
                quantity_e8=quantity,
                cost_cents=cost,
                projected_gross_cents=projected,
                value_cents=holding.value_cents if holding else None,
                dividend_yield=(
                    float(Decimal(projected) / holding.value_cents)
                    if holding and not holding.price.stale and holding.value_cents > 0
                    else None
                ),
            )
        )
    paying.sort(key=lambda holding: -holding.projected_gross_cents)
    return DividendIncome(start, today, gross, tax, net, paying)


@dataclass(frozen=True)
class TagRow:
    # None for holdings without a tag.
    tag: str | None
    value_cents: int
    target_bp: int | None
    # Of the amount to invest, the part for this tag; None without a target.
    suggested_cents: int | None
    # The priced securities held with the tag, largest first.
    instruments: list[PortfolioInstrumentOut]


@dataclass(frozen=True)
class TagAllocation:
    value_cents: int
    invest_cents: int
    rows: list[TagRow]
    unpriced: list[PortfolioUnpricedOut]

    @property
    def unassigned_cents(self) -> int:
        """The part of the amount that no target needs."""
        return self.invest_cents - sum(row.suggested_cents or 0 for row in self.rows)


def fill_shortfalls(gaps: dict[str, int], amount: int) -> dict[str, int]:
    """Split `amount` cents over shortfalls, largest first: each gets what it
    lacks above a common level, so the largest shrink until they meet the
    next. Never more than a shortfall, never more than `amount` in all."""
    positive = {key: gap for key, gap in gaps.items() if gap > 0}
    if sum(positive.values()) <= amount:
        return {key: max(gap, 0) for key, gap in gaps.items()}
    ordered = sorted(positive.values(), reverse=True)
    level = Fraction(0)
    for count in range(1, len(ordered) + 1):
        level = Fraction(sum(ordered[:count]) - amount, count)
        if count == len(ordered) or level >= ordered[count]:
            break
    shares = {
        key: max(Fraction(0), gap - level) if gap > 0 else Fraction(0)
        for key, gap in gaps.items()
    }
    given = {key: int(share) for key, share in shares.items()}
    # The rounding remainder goes a cent at a time to the largest fractions;
    # the level is above zero, so a floored share is a cent below its gap.
    left = amount - sum(given.values())
    for key in sorted(shares, key=lambda key: (given[key] - shares[key], key))[:left]:
        given[key] += 1
    return given


def tag_allocation(
    ledger: Ledger,
    book: PriceBook,
    today: date,
    tags: dict[int, str],
    targets: dict[str, int],
    invest_cents: int,
) -> TagAllocation:
    """Today's value per tag, and where `invest_cents` would go to move the
    tags toward their targets (basis points of the value after investing)."""
    held = holdings(ledger, book, today)
    values: dict[str | None, int] = defaultdict(int)
    members: dict[str | None, list[PortfolioInstrumentOut]] = defaultdict(list)
    for holding in held.holdings:
        tag = tags.get(holding.instrument.id)
        values[tag] += holding.value_cents
        members[tag].append(holding.instrument)
    after = held.value_cents + invest_cents
    gaps = {
        tag: target * after // 10_000 - values.get(tag, 0)
        for tag, target in targets.items()
    }
    suggested = fill_shortfalls(gaps, invest_cents)
    rows = [
        TagRow(
            tag=tag,
            value_cents=values.get(tag, 0),
            target_bp=targets.get(tag) if tag is not None else None,
            suggested_cents=suggested.get(tag) if tag is not None else None,
            instruments=members.get(tag, []),
        )
        for tag in {*values, *targets}
    ]
    rows.sort(key=lambda row: (row.tag is None, -row.value_cents, row.tag or ""))
    return TagAllocation(held.value_cents, invest_cents, rows, held.unpriced)
