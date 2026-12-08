from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from test_market_data import FakeMarket

from expenses.api import portfolio_routes
from expenses.db.models import Instrument, PortfolioTransaction, PriceDaily
from expenses.recurrence.engine import local_today
from expenses.services.portfolio.analytics import (
    Ledger,
    dividends,
    performance,
    period_returns,
    realized_gains,
    value_series,
)
from expenses.services.portfolio.insights import dividend_income, fill_shortfalls
from expenses.services.portfolio.valuation import PriceBook, Quote
from expenses.services.portfolio.vorabpauschale import estimate
from expenses.services.portfolio.year_summary import (
    BOOKING_COLUMNS,
    bookings_csv,
    year_summary,
    year_value,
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
        self.market_splits: dict[int, list[tuple[date, Fraction]]] = {}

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
        return Ledger(
            self.transactions, self.instruments, market_splits=self.market_splits
        )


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


def test_a_distribution_counts_after_the_fund_moves_depots() -> None:
    """Paid in one depot, then moved: the fund's year still had it."""
    bookings = _Bookings(_instrument())
    bookings.buy(date(2025, 6, 1), 100, 1_000_000)
    bookings.add("dividend", date(2026, 6, 15), gross_cents=10_000, net_cents=10_000)
    for kind, account_id in (("transfer_out", 1), ("transfer_in", 2)):
        bookings.add(
            kind,
            date(2026, 9, 1),
            account_id=account_id,
            quantity_e8=100 * 10**8,
            **(
                {
                    "carried_cost_cents": 1_000_000,
                    "carried_acquired_on": date(2025, 6, 1),
                }
                if kind == "transfer_in"
                else {}
            ),
        )
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 110))
    [row] = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    # As held all year in one depot: 2.24 EUR a share minus the 1 EUR paid.
    assert (row.account_id, row.vorabpauschale_cents) == (2, 12_400)


def test_a_split_one_depot_has_not_booked_is_not_estimated() -> None:
    bookings = _Bookings(_instrument())
    bookings.buy(date(2025, 6, 1), 10, 100_000)
    bookings.buy(date(2025, 6, 1), 10, 100_000, account_id=2)
    bookings.add("split", date(2026, 6, 1), split_numerator=2, split_denominator=1)
    # Paid on 20 shares in depot 1; depot 2's 10 are in the old units.
    for account_id in (1, 2):
        bookings.add(
            "dividend",
            date(2026, 7, 1),
            account_id=account_id,
            gross_cents=1_000,
            net_cents=1_000,
        )
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 55))
    result = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1))
    [row] = result.rows
    assert (row.account_id, row.distributions_per_share_micros) == (1, 500_000)
    assert [(row.account_id, row.reason) for row in result.missing] == [
        (2, "split_not_booked")
    ]
    # A split the market reports, booked nowhere, holds back depot 1 too.
    bookings.market_splits = {1: [(date(2026, 9, 1), Fraction(2))]}
    result = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1))
    assert (result.rows, len(result.missing)) == ([], 2)


def test_one_payment_counts_once_on_two_value_dates() -> None:
    bookings = _Bookings(_instrument())
    # Depot 2's booking leaves the gross blank: its net and tax make it up.
    for account_id, paid_on, gross, tax in (
        (1, date(2026, 6, 15), 10_000, 0),
        (2, date(2026, 6, 17), 0, 1_500),
    ):
        bookings.buy(date(2025, 6, 1), 100, 1_000_000, account_id=account_id)
        bookings.add(
            "dividend",
            paid_on,
            account_id=account_id,
            gross_cents=gross,
            tax_cents=tax,
            net_cents=10_000 - tax,
        )
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 110))
    rows = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    # 2.24 EUR a share minus the one 1 EUR payment, in each depot.
    assert [row.vorabpauschale_cents for row in rows] == [12_400, 12_400]


def test_a_fund_bought_after_a_market_split_compares_like_prices() -> None:
    bookings = _Bookings(_instrument())
    bookings.market_splits = {1: [(date(2026, 6, 15), Fraction(2))]}
    bookings.buy(date(2026, 7, 1), 100, 550_000)
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 55))
    [row] = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    # A first price of 50 in the new shares: 1.12 EUR a share for 6 months.
    assert (row.vorabpauschale_cents, row.tax_cents) == (5_600, 1_034)


def test_a_split_booked_after_the_turn_of_the_year_keeps_the_opening_price() -> None:
    bookings = _Bookings(_instrument())
    bookings.market_splits = {1: [(date(2025, 12, 29), Fraction(2))]}
    bookings.buy(date(2025, 6, 1), 10, 100_000)
    bookings.add("split", date(2026, 1, 5), split_numerator=2, split_denominator=1)
    # January's close is already in the new shares.
    book = _book((date(2026, 1, 2), 50), (date(2026, 12, 30), 55))
    [row] = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    # 1.12 EUR a share on 20 shares.
    assert (row.first_price.price_micros, row.vorabpauschale_cents) == (
        50_000_000,
        2_240,
    )


def test_a_split_booked_before_the_market_has_it_keeps_one_unit() -> None:
    bookings = _Bookings(_instrument())
    bookings.market_splits = {1: [(date(2027, 1, 4), Fraction(2))]}
    bookings.buy(date(2025, 6, 1), 10, 100_000)
    # The depot books the split on 30 December; the market applies it in January.
    bookings.add("split", date(2026, 12, 30), split_numerator=2, split_denominator=1)
    book = _book((date(2026, 1, 2), 100), (date(2026, 12, 30), 110))
    [row] = estimate(bookings.ledger(), book, {}, 2026, date(2027, 2, 1)).rows
    # 2.24 EUR a share on the 10 shares the market counts.
    assert (row.quantity_e8, row.vorabpauschale_cents) == (20 * 10**8, 2_240)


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
            # Some are booked with their net and tax but no gross.
            bookings.add(
                "dividend",
                on,
                instrument_id,
                gross_cents=0 if amount % 3 == 0 else amount + amount % 400,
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
    # A dividend without a gross counts as its net plus its tax, on every page.
    gross = sum(t.net_cents + t.tax_cents for t in in_year if t.kind == "dividend")
    assert summary.dividends_gross_cents == gross
    assert (
        sum(m.gross_cents for m in dividends(ledger).months if m.year == year) == gross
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


def test_a_position_moving_depots_closes_once_with_its_late_dividend() -> None:
    bookings = _Bookings(_instrument())
    bookings.buy(date(2025, 2, 3), 10, 100_000)
    bookings.add("sell", date(2025, 3, 3), quantity_e8=5 * 10**8, net_cents=60_000)
    # The rest out on a Friday, sold or moved, into the second depot on Monday.
    bookings.add("sell", date(2025, 5, 2), quantity_e8=10**8, net_cents=12_000)
    bookings.add("transfer_out", date(2025, 5, 2), quantity_e8=4 * 10**8)
    bookings.add("dividend", date(2025, 5, 3), gross_cents=500, net_cents=500)
    bookings.add(
        "transfer_in",
        date(2025, 5, 5),
        account_id=2,
        quantity_e8=4 * 10**8,
        carried_cost_cents=40_000,
        carried_acquired_on=date(2025, 2, 3),
    )
    bookings.add(
        "sell", date(2025, 12, 1), account_id=2, quantity_e8=4 * 10**8, net_cents=48_000
    )
    # Earned before the sale, paid after it.
    bookings.add(
        "dividend", date(2025, 12, 4), account_id=2, gross_cents=1_000, net_cents=1_000
    )
    [closed] = year_summary(bookings.ledger(), 2025).closed
    assert (closed.closed_on, closed.account_ids) == (date(2025, 12, 1), [1, 2])
    assert (closed.realized_gain_cents, closed.result_cents) == (20_000, 21_500)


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
    # 200 shares at 125 EUR.
    income = dividend_income(bookings.ledger(), _book((date(2026, 12, 3), 125)), today)
    assert (income.gross_cents, income.tax_cents, income.net_cents) == (
        7_500,
        1_000,
        6_500,
    )
    [holding] = income.holdings
    assert (holding.quantity_e8, holding.projected_gross_cents) == (200 * 10**8, 10_000)
    assert holding.yield_on_cost == pytest.approx(10_000 / 2_100_000)
    assert holding.value_cents == 2_500_000
    assert holding.dividend_yield == pytest.approx(10_000 / 2_500_000)
    # A stale price keeps the value but gives no yield; no price gives neither.
    [stale] = dividend_income(
        bookings.ledger(), _book((date(2026, 11, 2), 125)), today
    ).holdings
    assert (stale.value_cents, stale.dividend_yield) == (2_500_000, None)
    [unpriced] = dividend_income(bookings.ledger(), PriceBook({}), today).holdings
    assert (unpriced.value_cents, unpriced.dividend_yield) == (None, None)


def _year_value_ledger() -> tuple[Ledger, PriceBook]:
    """An ETF bought in June 2024 at a constant 100 EUR, a stock bought and
    sold in 2025 with a fee, a depot fee in 2026."""
    bookings = _Bookings(_instrument(1, "etf"), _instrument(2, "stock"))
    bookings.buy(date(2024, 6, 3), 100, 1_000_000)
    bookings.buy(date(2025, 3, 3), 10, 50_100, instrument_id=2, fee_cents=100)
    bookings.add(
        "sell",
        date(2025, 9, 1),
        2,
        quantity_e8=10 * 10**8,
        gross_cents=70_000,
        tax_cents=5_000,
        net_cents=65_000,
    )
    bookings.add("fee", date(2026, 2, 2), None, fee_cents=500, net_cents=-500)
    book = PriceBook(
        {
            1: {date(2024, 6, 3): Quote(100 * 10**6, date(2024, 6, 3), "close")},
            2: {
                on: Quote(euros * 10**6, on, "close")
                for on, euros in ((date(2025, 3, 3), 50), (date(2025, 6, 2), 60))
            },
        }
    )
    return bookings.ledger(), book


@pytest.mark.parametrize(
    ("year", "today"),
    [
        (2024, date(2026, 3, 31)),
        (2025, date(2026, 3, 31)),
        (2026, date(2026, 3, 31)),
        (2025, date(2025, 7, 15)),
    ],
)
def test_the_year_value_adds_up_with_the_years_gain(year, today) -> None:
    ledger, book = _year_value_ledger()
    value = year_value(ledger, book, year, today)
    assert value is not None
    assert value.start_value_cents + value.net_invested_cents + value.gain_cents == (
        value.end_value_cents
    )
    [returns] = [
        row for row in period_returns(ledger, book, today).years if row.year == year
    ]
    assert value.gain_cents == returns.gain_cents
    assert value.end_on == min(date(year, 12, 31), today)
    # The history starts in June 2024: nothing before it.
    if year == 2024:
        assert (value.start_on, value.start_value_cents) == (date(2024, 6, 3), 0)
    else:
        assert (value.start_on, value.start_value_cents) == (
            date(year, 1, 1),
            1_000_000,
        )


def test_the_year_value_names_the_net_invested() -> None:
    ledger, book = _year_value_ledger()
    value = year_value(ledger, book, 2025, date(2026, 3, 31))
    assert value is not None
    assert (value.net_invested_cents, value.end_value_cents) == (
        50_100 - 65_000,
        1_000_000,
    )
    # No day of the history in the year.
    assert year_value(ledger, book, 2023, date(2026, 3, 31)) is None
    assert year_value(ledger, book, 2027, date(2026, 3, 31)) is None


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


def test_reports_count_only_the_real_depots(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    real, paper = (
        client.post(
            "/api/portfolio/accounts",
            headers=headers,
            json={"name": name, "kind": kind},
        ).json()["id"]
        for name, kind in (("Main", "real"), ("Ideas", "paper"))
    )
    recent = (local_today() - timedelta(days=30)).isoformat()

    def book(depot: int, kind: str, on: str, **fields) -> None:
        body = {"account_id": depot, "kind": kind, "occurred_on": on} | fields
        response = client.post(
            "/api/portfolio/transactions", headers=headers, json=body
        )
        assert response.status_code == 200, response.text

    for depot, shares in ((real, 10), (paper, 4)):
        book(
            depot,
            "buy",
            "2024-06-03",
            isin=_ETF,
            quantity_e8=shares * 10**8,
            price_micros=90_000_000,
            gross_cents=shares * 9_000,
            net_cents=-shares * 9_000,
        )
    # The paper depot sells, earns, and pays tax: none of it may count.
    book(
        paper,
        "sell",
        "2025-03-03",
        isin=_ETF,
        quantity_e8=10**8,
        price_micros=10**8,
        gross_cents=10_000,
        tax_cents=50,
        net_cents=9_950,
    )
    book(paper, "dividend", "2025-06-02", isin=_ETF, gross_cents=500, net_cents=500)
    book(paper, "dividend", recent, isin=_ETF, gross_cents=500, net_cents=500)
    book(
        paper,
        "tax",
        "2026-01-02",
        isin=_ETF,
        tax_cents=99,
        net_cents=-99,
        note="Vorabpauschale",
    )
    book(
        real,
        "dividend",
        "2025-06-02",
        isin=_ETF,
        gross_cents=1_000,
        tax_cents=100,
        net_cents=900,
    )
    instrument_id = db_session.scalar(
        select(Instrument.id).where(Instrument.isin == _ETF)
    )
    db_session.add_all(
        PriceDaily(
            instrument_id=instrument_id, trade_date=on, close_micros=euros * 10**6
        )
        for on, euros in ((date(2025, 1, 2), 100), (date(2025, 12, 30), 110))
    )
    db_session.commit()

    settings_path = f"/api/portfolio/instruments/{instrument_id}/settings"
    assert client.patch(
        settings_path, headers=headers, json={"fund_type": "equity", "tag": " World "}
    ).json() == {
        "instrument_id": instrument_id,
        "note": None,
        "tag": "World",
        "fund_type": "equity",
    }
    # Only the fields sent change.
    noted = client.patch(settings_path, headers=headers, json={"note": "Core"}).json()
    assert (noted["note"], noted["tag"]) == ("Core", "World")
    assert (
        client.patch(
            "/api/portfolio/instruments/999/settings", headers=headers, json={}
        ).status_code
        == 404
    )

    summary = client.get("/api/portfolio/year-summary?year=2025").json()
    value = summary["value"]
    assert (
        value["start_value_cents"] + value["net_invested_cents"] + value["gain_cents"]
        == value["end_value_cents"]
    )
    [returns] = [
        row
        for row in client.get("/api/portfolio/returns").json()["years"]
        if row["year"] == 2025
    ]
    assert value["gain_cents"] == returns["gain_cents"]
    assert value["end_on"] == "2025-12-31"
    assert (
        summary["realized_gain_cents"],
        summary["dividends_net_cents"],
        summary["closed"],
    ) == (0, 900, [])
    assert summary["taxes"]["total_cents"] == 100
    csv_text = client.get("/api/portfolio/year-summary.csv?year=2025").text
    assert csv_text.splitlines()[1:] == [
        f"Dividend,2025-06-02,Main,{_ETF},,,10.00,0.00,1.00,9.00,,"
    ]

    # 10 shares × (100 EUR × 2.53 % × 70 % less the 1 EUR paid out), then 70 %
    # taxable at 26.375 %.
    estimate_2025 = client.get("/api/portfolio/vorabpauschale?year=2025").json()
    assert [
        (row["account_id"], row["vorabpauschale_cents"], row["tax_cents"])
        for row in estimate_2025["rows"]
    ] == [(real, 771, 142)]
    assert estimate_2025["booked_tax_cents"] == 0

    income = client.get("/api/portfolio/dividend-income").json()
    assert (income["gross_cents"], income["holdings"]) == (0, [])
    assert (
        client.get(f"/api/portfolio/dividend-income?depot_id={paper}").json()[
            "gross_cents"
        ]
        == 500
    )

    assert (
        client.put(
            "/api/portfolio/tag-targets",
            headers=headers,
            json={
                "targets": [
                    {"tag": "World", "target_bp": 6_000},
                    {"tag": "Bonds", "target_bp": 4_001},
                ]
            },
        ).status_code
        == 422
    )
    client.put(
        "/api/portfolio/tag-targets",
        headers=headers,
        json={
            "targets": [
                {"tag": "World", "target_bp": 6_000},
                {"tag": "Bonds", "target_bp": 4_000},
            ]
        },
    )
    # Worth 1,100 EUR: with 1,000 EUR more, World needs 160 and Bonds 840.
    allocation = client.get("/api/portfolio/allocation/tags?invest_cents=100000").json()
    assert allocation["value_cents"] == 110_000
    assert {row["tag"]: row["suggested_cents"] for row in allocation["rows"]} == {
        "World": 16_000,
        "Bonds": 84_000,
    }


def test_shares_moved_between_depots_move_no_money() -> None:
    """Leaving one depot on Wednesday and arriving in another on Friday, up
    20 % on the way: the rise is gain, and the shares count in between."""
    bookings = _Bookings(_instrument())
    bookings.buy(date(2026, 3, 2), 10, 100_000)
    shares = 10 * 10**8
    bookings.add("transfer_out", date(2026, 3, 4), quantity_e8=shares)
    bookings.add(
        "transfer_in",
        date(2026, 3, 6),
        quantity_e8=shares,
        account_id=2,
        carried_cost_cents=100_000,
        carried_acquired_on=date(2026, 3, 2),
    )
    book = _book(
        (date(2026, 3, 2), 100), (date(2026, 3, 5), 110), (date(2026, 3, 6), 120)
    )
    ledger = bookings.ledger()
    result = performance(ledger, book, date(2026, 3, 2), date(2026, 3, 9))
    assert (result.flow_cents, result.gain_cents) == (100_000, 20_000)
    assert result.ttwror == pytest.approx(0.2)
    assert [
        point.value_cents
        for point in value_series(ledger, book, date(2026, 3, 9))
        if point.day == date(2026, 3, 5)
    ] == [110_000]


def test_shares_moved_in_and_sold_the_same_day_keep_the_return_sane() -> None:
    # 100 EUR held; 100 shares moved in at 100 EUR and sold at 90 EUR that day.
    bookings = _Bookings(_instrument())
    bookings.buy(date(2026, 3, 2), 1, 10_000)
    shares = 100 * 10**8
    bookings.add(
        "transfer_in",
        date(2026, 3, 3),
        quantity_e8=shares,
        carried_cost_cents=1_000_000,
        carried_acquired_on=date(2025, 3, 3),
    )
    bookings.add(
        "sell",
        date(2026, 3, 3),
        quantity_e8=shares,
        gross_cents=900_000,
        net_cents=900_000,
    )
    book = _book((date(2026, 3, 2), 100))
    result = performance(bookings.ledger(), book, date(2026, 3, 2), date(2026, 3, 3))
    # The share still held counts at the close, the 99 sold from the start:
    # 9,000 EUR and 100 EUR held from 10,000 EUR.
    assert result.ttwror == pytest.approx(-0.1)
    assert result.max_drawdown == pytest.approx(-0.1)


def test_a_sale_of_missing_shares_adds_nothing_to_the_gain_by_source() -> None:
    # 10 shares sold with 40 EUR tax and 10 EUR fees; the history shows none.
    bookings = _Bookings(_instrument())
    bookings.buy(date(2026, 3, 2), 1, 10_000)
    sale = bookings.add(
        "sell",
        date(2026, 3, 3),
        quantity_e8=10 * 10**8,
        gross_cents=100_000,
        tax_cents=4_000,
        fee_cents=1_000,
        net_cents=95_000,
    )
    bookings.add(
        "transfer_in",
        date(2026, 3, 3),
        quantity_e8=10 * 10**8,
        sale_id=sale.id,
        reason="missing_shares",
    )
    book = _book((date(2026, 3, 2), 100))
    result = performance(bookings.ledger(), book, date(2026, 3, 2), date(2026, 3, 3))
    assert (
        result.gain_cents,
        result.price_gain_cents,
        result.taxes_cents,
        result.fees_cents,
    ) == (0, 0, 0, 0)


def test_two_lots_moved_in_count_the_shares_kept_once() -> None:
    # Two lots of 10 shares at 100 EUR arrive; 10 sell that day with a 10 EUR fee.
    bookings = _Bookings(_instrument())
    for _ in range(2):
        bookings.add(
            "transfer_in",
            date(2026, 3, 3),
            quantity_e8=10 * 10**8,
            carried_cost_cents=100_000,
            carried_acquired_on=date(2025, 3, 3),
        )
    bookings.add(
        "sell",
        date(2026, 3, 3),
        quantity_e8=10 * 10**8,
        gross_cents=100_000,
        fee_cents=1_000,
        net_cents=99_000,
    )
    book = _book((date(2026, 3, 2), 100))
    result = performance(bookings.ledger(), book, date(2026, 3, 3), date(2026, 3, 3))
    assert result.ttwror == pytest.approx(-0.01)


def test_a_split_booked_before_the_market_keeps_the_dividend_estimate() -> None:
    # 100 shares paid 100 EUR; the depot books a 4:1 split before the market does.
    bookings = _Bookings(_instrument())
    bookings.buy(date(2026, 1, 5), 100, 1_000_000)
    bookings.add("dividend", date(2026, 6, 1), gross_cents=10_000, net_cents=10_000)
    bookings.add("split", date(2026, 12, 3), split_numerator=4, split_denominator=1)
    bookings.market_splits = {1: [(date(2026, 12, 7), Fraction(4))]}
    income = dividend_income(
        bookings.ledger(), _book((date(2026, 12, 4), 100)), date(2026, 12, 5)
    )
    [holding] = income.holdings
    assert holding.projected_gross_cents == 10_000
