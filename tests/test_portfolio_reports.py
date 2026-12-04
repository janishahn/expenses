from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from expenses.db.models import Instrument, PortfolioTransaction
from expenses.services.portfolio.analytics import Ledger, realized_gains
from expenses.services.portfolio.insights import dividend_income, fill_shortfalls
from expenses.services.portfolio.valuation import PriceBook, Quote
from expenses.services.portfolio.vorabpauschale import estimate
from expenses.services.portfolio.year_summary import (
    BOOKING_COLUMNS,
    bookings_csv,
    year_summary,
)

_ETF = "IE00B4L5Y983"
_STOCK = "DE0005933931"


def _instrument(instrument_id: int = 1, kind: str | None = "etf") -> Instrument:
    return Instrument(
        id=instrument_id,
        isin=_ETF if instrument_id == 1 else _STOCK,
        name=f"Security {instrument_id}",
        kind=kind,
        symbol_status="resolved",
        has_logo=False,
    )


class _Bookings:
    """Bookings with ids in the order they are added."""

    def __init__(self, *instruments: Instrument) -> None:
        self.instruments = {instrument.id: instrument for instrument in instruments}
        self.transactions: list[PortfolioTransaction] = []

    def add(self, kind: str, on: date, instrument_id: int | None = 1, **fields):
        values = {"gross_cents": 0, "fee_cents": 0, "tax_cents": 0, "net_cents": 0}
        values |= {"account_id": 1} | fields
        txn = PortfolioTransaction(
            id=len(self.transactions) + 1,
            kind=kind,
            occurred_on=on,
            instrument_id=instrument_id,
            instrument=self.instruments.get(instrument_id or 0),
            **values,
        )
        self.transactions.append(txn)
        return txn

    def buy(self, on: date, shares: int, cost_cents: int, **fields):
        return self.add(
            "buy", on, quantity_e8=shares * 10**8, net_cents=-cost_cents, **fields
        )

    def ledger(self) -> Ledger:
        return Ledger(self.transactions, self.instruments)


def _book(*prices: tuple[date, int], instrument_id: int = 1) -> PriceBook:
    return PriceBook(
        {instrument_id: {on: Quote(euros * 10**6, on, "close") for on, euros in prices}}
    )


# 2026's Basiszins is 3.20 %: a first price of 100 EUR gives 2.24 EUR a share.
@pytest.mark.parametrize(
    ("bought_on", "last_euros", "distribution_cents", "vorabpauschale", "tax"),
    [
        # Held all year, up 10 %: the Basisertrag; 70 % taxable at 26.375 %.
        (date(2025, 6, 1), 110, 0, 22_400, 4_136),
        # Bought in March: two full months before it, 10/12 of that.
        (date(2026, 3, 15), 110, 0, 18_667, 3_446),
        # Bought in December: 1/12.
        (date(2026, 12, 1), 110, 0, 1_867, 345),
        # Up only 1 EUR: capped at the rise.
        (date(2025, 6, 1), 101, 0, 10_000, 1_846),
        # Down: nothing owed.
        (date(2025, 6, 1), 95, 0, 0, 0),
        # 1 EUR paid out and down 1 EUR: the cap, 0, is under the payout.
        (date(2025, 6, 1), 99, 100, 0, 0),
        # 1 EUR paid out and up 10 %: 2.24 minus the 1 EUR paid.
        (date(2025, 6, 1), 110, 100, 12_400, 2_289),
    ],
)
def test_the_vorabpauschale_follows_the_law(
    bought_on, last_euros, distribution_cents, vorabpauschale, tax
) -> None:
    # A first price of 100 EUR is taken from 99.50 at 30 Dec and then 100 on 2 Jan.
    bookings = _Bookings(_instrument())
    bookings.buy(bought_on, 100, 1_000_000)
    if distribution_cents:
        bookings.add(
            "dividend",
            date(2026, 12, 15),
            gross_cents=distribution_cents * 100,
            net_cents=distribution_cents * 100,
        )
    book = _book(
        (date(2025, 12, 30), 99),
        (date(2026, 1, 2), 100),
        (date(2026, 12, 30), last_euros),
    )
    result = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1))
    [row] = result.rows
    assert (row.fund_type, row.fund_type_assumed) == ("equity", True)
    assert (row.vorabpauschale_cents, row.tax_cents) == (vorabpauschale, tax)
    assert row.taxable_cents == round(vorabpauschale * 0.7)


@settings(max_examples=150, deadline=None)
@example(first=100, last=110, ratio=(4, 1), split_month=6, month=3)
@given(
    first=st.integers(1, 1_000),
    last=st.integers(1, 1_000),
    ratio=st.sampled_from([(2, 1), (4, 1), (10, 1), (1, 2), (1, 5)]),
    split_month=st.integers(2, 11),
    month=st.integers(1, 12),
)
def test_a_split_in_the_year_changes_no_vorabpauschale(
    first, last, ratio, split_month, month
) -> None:
    """Prices are as traded, so the first price is in pre-split units."""
    numerator, denominator = ratio
    bought_on = date(2026, month, 10)
    split_on = date(2026, split_month, 15)

    def run(with_split: bool) -> int:
        bookings = _Bookings(_instrument())
        bookings.buy(bought_on, 100 * denominator, 1_000_000)
        last_micros = last * 10**6
        if with_split and split_on > bought_on:
            bookings.add(
                "split",
                split_on,
                split_numerator=numerator,
                split_denominator=denominator,
            )
            last_micros = last_micros * denominator // numerator
        book = PriceBook(
            {
                1: {
                    date(2026, 1, 2): Quote(first * 10**6, date(2026, 1, 2), "close"),
                    date(2026, 12, 30): Quote(last_micros, date(2026, 12, 30), "close"),
                }
            }
        )
        [row] = estimate(bookings.ledger(), book, {}, 2026, date(2027, 1, 5)).rows
        return row.vorabpauschale_cents

    plain = run(with_split=False)
    # The split price is rounded to a micro; allow its cent of difference.
    assert abs(run(with_split=True) - plain) <= 1
    basisertrag = Decimal(first) * Decimal("0.0224") * 100 * denominator
    assert 0 <= plain <= basisertrag * 100 + 1


def test_the_estimate_lists_what_it_cannot_estimate() -> None:
    fund = _instrument(1, kind="fund")
    stock = _instrument(2, kind="stock")
    bookings = _Bookings(fund, stock)
    bookings.buy(date(2025, 3, 1), 10, 100_000)
    bookings.buy(date(2025, 3, 1), 10, 100_000, instrument_id=2)
    # The Vorabpauschale for 2025, debited in January 2026.
    bookings.add(
        "tax",
        date(2026, 1, 2),
        tax_cents=1_234,
        net_cents=-1_234,
        note="Vorabpauschale",
    )
    book = PriceBook(
        {
            1: {date(2025, 2, 1): Quote(10**8, date(2025, 2, 1), "close")},
            2: {date(2025, 2, 1): Quote(10**8, date(2025, 2, 1), "close")},
        }
    )
    ledger = bookings.ledger()
    today = date(2026, 6, 1)
    # A fund without a type is listed; a stock owes none.
    untyped = estimate(ledger, book, {}, 2025, today)
    assert ([i.id for i in untyped.unclassified], untyped.rows) == ([1], [])
    assert untyped.booked_tax_cents == 1_234
    # Typed, but no price at the turn of the year: listed, not estimated.
    [missing] = estimate(ledger, book, {1: "mixed"}, 2025, today).missing
    assert missing.reason == "no_first_price"
    # No Basiszins yet: unavailable, not zero.
    assert (
        estimate(ledger, book, {1: "mixed"}, 2027, date(2027, 1, 3)).basiszins is None
    )
    assert estimate(ledger, book, {1: "mixed"}, 2022, today).basiszins is None


def test_the_estimate_compares_with_the_booked_tax() -> None:
    bookings = _Bookings(_instrument())
    bookings.buy(date(2025, 6, 1), 100, 1_000_000)
    bookings.add(
        "tax",
        date(2027, 1, 4),
        tax_cents=4_000,
        net_cents=-4_000,
        note="Vorabpauschale",
    )
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 110))
    result = estimate(bookings.ledger(), book, {1: "equity"}, 2026, date(2027, 2, 1))
    [row] = result.rows
    assert (row.fund_type_assumed, row.tax_cents, row.booked_tax_cents) == (
        False,
        4_136,
        4_000,
    )
    # While the year runs, the last price is today's.
    running = estimate(bookings.ledger(), book, {}, 2026, date(2026, 7, 1))
    assert (running.running, running.rows[0].last_price.on) == (True, date(2026, 1, 2))


# One step of a year: (kind, instrument, day of the year, amount in cents).
_year_steps = st.lists(
    st.tuples(
        st.sampled_from(["buy", "sell", "dividend", "fee", "tax", "refund", "vap"]),
        st.integers(1, 2),
        st.integers(0, 700),
        st.integers(1, 10**6),
    ),
    max_size=30,
)


def _year_ledger(steps) -> _Bookings:
    bookings = _Bookings(_instrument(1, "etf"), _instrument(2, "stock"))
    held = {1: 0, 2: 0}
    for kind, instrument_id, day, amount in sorted(steps, key=lambda step: step[2]):
        on = date(2025, 1, 1) + timedelta(days=day)
        if kind == "buy":
            bookings.buy(on, 10, amount, instrument_id=instrument_id, fee_cents=99)
            held[instrument_id] += 10
        elif kind == "sell" and held[instrument_id]:
            shares = (held[instrument_id] + 1) // 2
            held[instrument_id] -= shares
            bookings.add(
                "sell",
                on,
                instrument_id,
                quantity_e8=shares * 10**8,
                fee_cents=amount % 500,
                tax_cents=amount % 300,
                net_cents=amount,
            )
        elif kind == "dividend":
            bookings.add(
                "dividend",
                on,
                instrument_id,
                gross_cents=amount + amount % 400,
                tax_cents=amount % 400,
                net_cents=amount,
            )
        elif kind == "fee":
            bookings.add("fee", on, None, fee_cents=amount, net_cents=-amount)
        elif kind in ("tax", "vap"):
            bookings.add(
                "tax",
                on,
                instrument_id if kind == "vap" else None,
                tax_cents=amount,
                net_cents=-amount,
                note="Vorabpauschale" if kind == "vap" else None,
            )
        elif kind == "refund":
            bookings.add("tax", on, None, tax_cents=-amount, net_cents=amount)
    return bookings


def _parse(cell: str) -> int:
    return round(Decimal(cell) * 100) if cell else 0


@settings(max_examples=150, deadline=None)
@given(steps=_year_steps, year=st.sampled_from([2025, 2026]))
def test_the_year_summary_adds_up(steps, year) -> None:
    bookings = _year_ledger(steps)
    ledger = bookings.ledger()
    summary = year_summary(ledger, year)
    in_year = [t for t in bookings.transactions if t.occurred_on.year == year]
    assert summary.taxes.total_cents == sum(t.tax_cents for t in in_year)
    assert summary.fees.total_cents == sum(t.fee_cents for t in in_year)
    gains = realized_gains(ledger)
    assert summary.realized_gain_cents == sum(
        sale.gain_cents for sale in gains.sales if sale.occurred_on.year == year
    )
    assert summary.dividends_net_cents == sum(
        t.net_cents for t in in_year if t.kind == "dividend"
    )
    # The CSV's columns add up to the same figures.
    lines = "".join(bookings_csv(summary, {1: "Depot"})).splitlines()
    assert lines[0].split(",") == BOOKING_COLUMNS
    rows = [
        dict(zip(BOOKING_COLUMNS, line.split(","), strict=True)) for line in lines[1:]
    ]
    assert sum(_parse(row["Tax"]) for row in rows) == summary.taxes.total_cents
    assert sum(_parse(row["Fee"]) for row in rows) == summary.fees.total_cents
    assert sum(_parse(row["Gain"]) for row in rows) == summary.realized_gain_cents
    assert (
        sum(_parse(row["Gross"]) for row in rows if row["Section"] == "Dividend")
        == summary.dividends_gross_cents
    )
    assert (
        sum(_parse(row["Tax"]) for row in rows if row["Section"] == "Vorabpauschale")
        == summary.taxes.vorabpauschale_cents
    )


def test_a_closed_position_counts_across_depots() -> None:
    bookings = _Bookings(_instrument())
    bookings.buy(date(2025, 2, 1), 10, 100_000)
    # Moved to the second depot: not closed.
    for kind, account_id in (("transfer_out", 1), ("transfer_in", 2)):
        bookings.add(
            kind,
            date(2025, 5, 1),
            account_id=account_id,
            quantity_e8=10 * 10**8,
            **(
                {"carried_cost_cents": 100_000, "carried_acquired_on": date(2025, 2, 1)}
                if kind == "transfer_in"
                else {}
            ),
        )
    bookings.add(
        "dividend",
        date(2025, 6, 1),
        account_id=2,
        gross_cents=1_000,
        tax_cents=200,
        net_cents=800,
    )
    bookings.add(
        "sell",
        date(2025, 9, 1),
        account_id=2,
        quantity_e8=10 * 10**8,
        tax_cents=5_000,
        net_cents=125_000,
    )
    # Bought again and moved out of the real depots: no result to show.
    bookings.buy(date(2025, 10, 1), 1, 10_000)
    bookings.add("transfer_out", date(2025, 11, 1), quantity_e8=10**8)
    [closed] = year_summary(bookings.ledger(), 2025).closed
    assert (closed.opened_on, closed.closed_on, closed.account_ids) == (
        date(2025, 2, 1),
        date(2025, 9, 1),
        [1, 2],
    )
    # 130,000 before tax minus 100,000 cost, the dividend after its tax, the
    # sale's tax.
    assert (closed.realized_gain_cents, closed.result_cents) == (30_000, 25_800)


def test_dividend_income_projects_the_rate_per_share() -> None:
    bookings = _Bookings(_instrument())
    today = date(2026, 12, 4)
    bookings.buy(date(2025, 1, 10), 100, 1_000_000)
    # 0.50 EUR a share on 100 shares, booked in both depots on one day.
    bookings.add(
        "dividend",
        date(2026, 3, 1),
        gross_cents=5_000,
        net_cents=4_000,
        tax_cents=1_000,
    )
    bookings.buy(date(2025, 1, 10), 50, 500_000, account_id=2)
    bookings.add(
        "dividend", date(2026, 3, 1), account_id=2, gross_cents=2_500, net_cents=2_500
    )
    # Too old, and booked ahead of today: both outside the window.
    bookings.add("dividend", date(2025, 12, 1), gross_cents=9_900, net_cents=9_900)
    bookings.add("dividend", date(2026, 12, 20), gross_cents=9_900, net_cents=9_900)
    # Shares bought since the payment count at the same rate.
    bookings.buy(date(2026, 6, 1), 50, 600_000)
    income = dividend_income(bookings.ledger(), today)
    assert (income.gross_cents, income.tax_cents, income.net_cents) == (
        7_500,
        1_000,
        6_500,
    )
    [holding] = income.holdings
    assert (holding.quantity_e8, holding.projected_gross_cents) == (200 * 10**8, 10_000)
    assert holding.yield_on_cost == pytest.approx(10_000 / 2_100_000)


@settings(max_examples=300, deadline=None)
@example(gaps={"a": 300, "b": 100, "c": -50}, amount=250)
@example(gaps={"a": 7, "b": 7, "c": 7}, amount=10)
@given(
    gaps=st.dictionaries(
        st.text(min_size=1, max_size=3), st.integers(-(10**6), 10**6), max_size=6
    ),
    amount=st.integers(0, 10**6),
)
def test_the_next_amount_fills_the_largest_shortfalls(gaps, amount) -> None:
    given_out = fill_shortfalls(gaps, amount)
    assert set(given_out) == set(gaps)
    assert all(0 <= given_out[key] <= max(gap, 0) for key, gap in gaps.items())
    needed = sum(max(gap, 0) for gap in gaps.values())
    assert sum(given_out.values()) == min(amount, needed)
    # Larger shortfalls never end up further below their target than smaller.
    left = sorted((gap, gap - given_out[key]) for key, gap in gaps.items() if gap > 0)
    assert all(
        after_small <= after_large + 1
        for (_, after_small), (_, after_large) in zip(left, left[1:], strict=False)
    )
