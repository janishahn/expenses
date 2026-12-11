import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from test_market_data import FakeMarket, _at
from test_portfolio_imports import (
    CONSORSBANK_BUY,
    ING_SAVINGS_PLAN_BUY,
    _pdf,
    _zip,
    holdings_file,
)
from test_portfolio_reports import _Bookings, _instrument

from expenses.api import portfolio_routes
from expenses.db.models import (
    BalanceAnchor,
    Category,
    Instrument,
    InstrumentSplit,
    PortfolioAccount,
    PortfolioTransaction,
    PriceDaily,
    Transaction,
    TransactionType,
    User,
)
from expenses.schemas.portfolio import PortfolioTransactionIn
from expenses.services import market_data
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.market_data import IntradayQuote
from expenses.services.portfolio import analytics
from expenses.services.portfolio.analytics import (
    Ledger,
    benchmark_series,
    expense_balances,
    holdings,
    intraday,
    irr,
    load_ledger,
    performance,
    period_returns,
    price_in_units,
)
from expenses.services.portfolio.ledger import (
    LedgerError,
    create_transactions,
    depot_shortfalls,
    replay_depot,
)
from expenses.services.portfolio.valuation import PriceBook, Quote, value_cents
from expenses.services.portfolio.year_summary import year_value

_START = date(2024, 1, 2)
_ISIN = "IE00B4L5Y983"
_OTHER_ISIN = "DE0005933931"

# One step: (kind, instrument 0 or 1, size). A buy's size is its quantity and
# cost; a sell's is the share of the holding it sells, in thousandths, and its
# proceeds; a split's is its ratio; a transfer in's is its quantity, carried
# cost, and how many days before arrival it was bought.
_steps = st.lists(
    st.one_of(
        st.tuples(
            st.just("buy"),
            st.integers(0, 1),
            st.tuples(st.integers(1, 10**12), st.integers(1, 10**9)),
        ),
        st.tuples(
            st.just("sell"),
            st.integers(0, 1),
            st.tuples(st.integers(1, 1000), st.integers(1, 10**9)),
        ),
        st.tuples(
            st.just("split"),
            st.integers(0, 1),
            st.tuples(st.integers(1, 20), st.integers(1, 20)),
        ),
        st.tuples(
            st.just("transfer_in"),
            st.integers(0, 1),
            st.tuples(
                st.integers(1, 10**12), st.integers(0, 10**9), st.integers(0, 400)
            ),
        ),
    ),
    max_size=25,
)


def _scaled(quantity: int, numerator: int, denominator: int) -> int:
    exact = Decimal(quantity) * numerator / denominator
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _ledger(steps) -> tuple[list[PortfolioTransaction], list[int]]:
    """Bookings for the steps and the quantity a plain running total holds."""
    held = [0, 0]
    ledger = []
    for index, (kind, instrument, size) in enumerate(steps):
        occurred_on = _START + timedelta(days=index)
        txn = PortfolioTransaction(
            id=index + 1,
            account_id=1,
            kind=kind,
            occurred_on=occurred_on,
            instrument_id=instrument + 1,
            gross_cents=0,
            fee_cents=0,
            tax_cents=0,
            net_cents=0,
        )
        if kind == "buy":
            txn.quantity_e8, txn.net_cents = size[0], -size[1]
            held[instrument] += size[0]
        elif kind == "sell":
            quantity = held[instrument] * size[0] // 1000
            if quantity == 0:
                continue
            txn.quantity_e8, txn.net_cents = quantity, size[1]
            held[instrument] -= quantity
        elif kind == "split":
            if size[0] == size[1]:
                continue
            txn.split_numerator, txn.split_denominator = size
            held[instrument] = _scaled(held[instrument], *size)
        else:
            txn.quantity_e8, txn.carried_cost_cents = size[0], size[1]
            txn.carried_acquired_on = occurred_on - timedelta(days=size[2])
            held[instrument] += size[0]
        ledger.append(txn)
    return ledger, held


# Three one-share lots after a 1:3 reverse split still make one share.
@example(
    steps=[
        ("buy", 0, (10**8, 7)),
        ("buy", 0, (10**8, 7)),
        ("buy", 0, (10**8, 7)),
        ("split", 0, (1, 3)),
        ("sell", 0, (1000, 5)),
    ]
)
@example(steps=[("buy", 0, (3, 100)), ("sell", 0, (334, 50)), ("sell", 0, (500, 1))])
@example(steps=[("buy", 0, (10**8, 20_000)), ("transfer_in", 0, (10**8, 10_000, 30))])
@settings(max_examples=300, deadline=None)
@given(steps=_steps)
def test_fifo_lots_keep_quantity_and_cost(steps) -> None:
    ledger, held = _ledger(steps)
    replay = replay_depot(ledger)

    for instrument_id in (1, 2):
        bookings = [txn for txn in ledger if txn.instrument_id == instrument_id]
        lots = list(replay.lots.get(instrument_id, []))
        disposals = [
            disposal
            for disposal in replay.disposals
            if disposal.transaction.instrument_id == instrument_id
        ]
        assert sum(lot.quantity_e8 for lot in lots) == held[instrument_id - 1]
        # First in, first out goes by acquisition date, also for transfers.
        assert [lot.acquired_on for lot in lots] == sorted(
            lot.acquired_on for lot in lots
        )
        added_cost = sum(-txn.net_cents for txn in bookings if txn.kind == "buy")
        added_cost += sum(
            txn.carried_cost_cents or 0 for txn in bookings if txn.kind == "transfer_in"
        )
        # Cost only moves between open lots and sells: none is lost or made up,
        # also across splits.
        assert (
            sum(lot.cost_cents for lot in lots)
            + sum(disposal.cost_cents for disposal in disposals)
            == added_cost
        )
        for disposal in disposals:
            txn = disposal.transaction
            assert disposal.realized_gain_cents == txn.net_cents - disposal.cost_cents


@settings(max_examples=200, deadline=None)
@given(steps=_steps, ratio=st.tuples(st.integers(1, 20), st.integers(1, 20)))
def test_split_keeps_total_cost_and_scales_quantity(steps, ratio) -> None:
    ledger, _ = _ledger(steps)
    numerator, denominator = ratio
    if numerator == denominator:
        return
    split = PortfolioTransaction(
        id=len(steps) + 1,
        account_id=1,
        kind="split",
        occurred_on=_START + timedelta(days=len(steps)),
        instrument_id=1,
        split_numerator=numerator,
        split_denominator=denominator,
        gross_cents=0,
        fee_cents=0,
        tax_cents=0,
        net_cents=0,
    )
    before = list(replay_depot(ledger).lots.get(1, []))
    quantities_before = [lot.quantity_e8 for lot in before]
    costs_before = [lot.cost_cents for lot in before]
    after = list(replay_depot([*ledger, split]).lots.get(1, []))

    assert [lot.cost_cents for lot in after] == costs_before
    assert sum(lot.quantity_e8 for lot in after) == _scaled(
        sum(quantities_before), numerator, denominator
    )
    for lot, quantity in zip(after, quantities_before, strict=True):
        # Each lot stays within one 1e-8 share of its exact new quantity.
        assert abs(lot.quantity_e8 * denominator - quantity * numerator) < denominator


@given(steps=_steps)
@settings(max_examples=100, deadline=None)
def test_selling_more_than_held_is_refused(steps) -> None:
    ledger, _ = _ledger(steps)
    held = sum(lot.quantity_e8 for lot in replay_depot(ledger).lots.get(1, []))
    oversell = PortfolioTransaction(
        id=len(steps) + 1,
        account_id=1,
        kind="sell",
        occurred_on=_START + timedelta(days=len(steps)),
        instrument_id=1,
        quantity_e8=held + 1,
        gross_cents=0,
        fee_cents=0,
        tax_cents=0,
        net_cents=1,
    )
    with pytest.raises(LedgerError):
        replay_depot([*ledger, oversell])


def _booking(account_id: int, kind: str, occurred_on: str, **fields) -> dict:
    return {"account_id": account_id, "kind": kind, "occurred_on": occurred_on} | fields


def test_imported_bookings_are_checked_together(db_session) -> None:
    user_id = db_session.scalar(select(User.id))
    depot = PortfolioAccount(user_id=user_id, name="Imported")
    db_session.add(depot)
    db_session.flush()

    def row(kind: str, day: str, shares: int, net_cents: int, import_hash: str):
        booking = _booking(
            depot.id,
            kind,
            day,
            isin=_ISIN,
            quantity_e8=shares * 10**8,
            price_micros=100_000_000,
            gross_cents=abs(net_cents),
            net_cents=net_cents,
        )
        return PortfolioTransactionIn.model_validate(booking), "csv", import_hash

    # A file may list a sale before the buy it sells from.
    created = create_transactions(
        db_session,
        user_id,
        [
            row("sell", "2026-01-10", 1, 10_000, "b"),
            row("buy", "2026-01-05", 2, -20_000, "a"),
        ],
    )
    assert [(txn.kind, txn.source, txn.import_hash) for txn in created] == [
        ("sell", "csv", "b"),
        ("buy", "csv", "a"),
    ]
    # An import is never refused for a gap: the sale gets missing shares.
    [sale] = create_transactions(
        db_session, user_id, [row("sell", "2026-01-20", 5, 50_000, "c")]
    )
    assert depot_shortfalls(db_session, {depot.id}) == {sale.id: 4 * 10**8}
    db_session.rollback()


def test_ledger_edits_never_leave_a_depot_short(
    api_client: TestClient, csrf_headers: dict[str, str], monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    # New ISINs are looked up after the response; this market knows none.
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)

    def post(path: str, body: dict) -> int:
        response = client.post(path, headers=headers, json=body)
        return response.status_code

    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]
    other = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Other"}
    ).json()["id"]
    buy = _booking(
        depot,
        "buy",
        "2026-01-05",
        isin=_ISIN.lower(),
        quantity_e8=10 * 10**8,
        price_micros=100_000_000,
        gross_cents=100_000,
        fee_cents=500,
        net_cents=-100_500,
    )
    buy_id = client.post("/api/portfolio/transactions", headers=headers, json=buy)
    assert buy_id.status_code == 200, buy_id.text
    assert buy_id.json()["instrument"]["isin"] == _ISIN
    buy_id = buy_id.json()["id"]
    sell = _booking(
        depot,
        "sell",
        "2026-02-02",
        isin=_ISIN,
        quantity_e8=4 * 10**8,
        price_micros=110_000_000,
        gross_cents=44_000,
        fee_cents=500,
        tax_cents=1_000,
        net_cents=42_500,
    )
    assert post("/api/portfolio/transactions", sell) == 200

    refused = [
        # More than the six shares still held.
        post(
            "/api/portfolio/transactions",
            sell | {"quantity_e8": 6 * 10**8 + 1, "occurred_on": "2026-03-02"},
        ),
        # Before the buy.
        post("/api/portfolio/transactions", sell | {"occurred_on": "2026-01-04"}),
        # Another instrument.
        post("/api/portfolio/transactions", sell | {"isin": _OTHER_ISIN}),
        # A wrong check digit.
        post("/api/portfolio/transactions", buy | {"isin": "IE00B4L5Y984"}),
        # Signs and fields that do not fit the kind.
        post("/api/portfolio/transactions", buy | {"net_cents": 100_500}),
        post("/api/portfolio/transactions", buy | {"split_numerator": 2}),
        post(
            "/api/portfolio/transactions",
            _booking(depot, "tax", "2026-02-02", tax_cents=-100, net_cents=-100),
        ),
        client.put(
            f"/api/portfolio/transactions/{buy_id}",
            headers=headers,
            json=buy | {"quantity_e8": 3 * 10**8},
        ).status_code,
        client.put(
            f"/api/portfolio/transactions/{buy_id}",
            headers=headers,
            json=buy | {"account_id": other},
        ).status_code,
        client.put(
            f"/api/portfolio/transactions/{buy_id}",
            headers=headers,
            json=buy | {"occurred_on": "2026-02-03"},
        ).status_code,
        client.delete(
            f"/api/portfolio/transactions/{buy_id}", headers=headers
        ).status_code,
    ]
    assert refused == [422] * len(refused)
    assert (
        client.delete(f"/api/portfolio/accounts/{depot}", headers=headers).status_code
        == 409
    )

    # A 1:2 split doubles the remaining six shares, so twelve can be sold.
    assert (
        post(
            "/api/portfolio/transactions",
            _booking(
                depot,
                "split",
                "2026-03-01",
                isin=_ISIN,
                split_numerator=2,
                split_denominator=1,
            ),
        )
        == 200
    )
    assert (
        post(
            "/api/portfolio/transactions",
            sell | {"quantity_e8": 12 * 10**8, "occurred_on": "2026-03-02"},
        )
        == 200
    )
    transactions = client.get(
        "/api/portfolio/transactions", params={"account_id": depot}
    ).json()["transactions"]
    assert [txn["kind"] for txn in transactions] == ["sell", "split", "sell", "buy"]
    newest = client.get(
        "/api/portfolio/transactions", params={"account_id": depot, "limit": 1}
    )
    assert [txn["id"] for txn in newest.json()["transactions"]] == [
        transactions[0]["id"]
    ]
    assert (
        client.get("/api/portfolio/transactions", params={"limit": 0}).status_code
        == 422
    )
    assert (
        client.put(
            "/api/portfolio/preferences",
            headers=headers,
            json={"expenses_enabled": False, "portfolio_enabled": False},
        ).status_code
        == 422
    )


def test_the_phone_tab_bar_is_stored_per_user(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    def put(body: dict):
        return api_client.put(
            "/api/portfolio/preferences", headers=csrf_headers, json=body
        )

    tabs = ["portfolio", "dashboard", "portfolio-dividends"]
    assert put({"phone_tabs": tabs}).json() == {
        "expenses_enabled": True,
        "portfolio_enabled": False,
        "phone_tabs": tabs,
        "benchmark": None,
    }
    # Fields left out keep their value.
    assert put({"portfolio_enabled": True}).json()["phone_tabs"] == tabs
    assert put({"expenses_enabled": False}).status_code == 200
    assert api_client.get("/api/auth/me").json()["user"]["phone_tabs"] == tabs
    for refused in (
        {"phone_tabs": []},
        {"phone_tabs": ["dashboard"] * 2},
        {"phone_tabs": ["settings"]},
        {"phone_tabs": [*tabs, "budgets", "tags"]},
        {"expenses_enabled": None},
        {"portfolio_enabled": False},  # the last module on
    ):
        assert put(refused).status_code == 422
    assert put({"phone_tabs": None}).json() == {
        "expenses_enabled": False,
        "portfolio_enabled": True,
        "phone_tabs": None,
        "benchmark": None,
    }


def test_lots_add_up_to_the_depot_value() -> None:
    instrument = Instrument(id=1, isin=_ISIN, symbol_status="resolved", has_logo=False)
    days = [_START + timedelta(days=day) for day in range(3)]
    # Three thirds of a share at 1 EUR: 33.33 cents each, one euro together.
    ledger = Ledger(
        [
            PortfolioTransaction(
                id=index + 1,
                account_id=1,
                kind="buy",
                occurred_on=day,
                instrument_id=1,
                instrument=instrument,
                quantity_e8=33_333_333,
                price_micros=1_000_000,
                gross_cents=33,
                fee_cents=0,
                tax_cents=0,
                net_cents=-33,
            )
            for index, day in enumerate(days)
        ],
        {1: instrument},
    )
    book = PriceBook({1: {days[0]: Quote(1_000_000, days[0], "close")}})
    [account] = holdings(ledger, book, days[-1]).holdings[0].accounts
    assert account.value_cents == 100
    assert [(lot.acquired_on, lot.value_cents) for lot in account.lots] == [
        (days[0], 33),
        (days[1], 33),
        (days[2], 34),
    ]


def _buy_one(txn_id: int, instrument: Instrument, day: date) -> PortfolioTransaction:
    """One share at 100 EUR."""
    return PortfolioTransaction(
        id=txn_id,
        account_id=1,
        kind="buy",
        occurred_on=day,
        instrument_id=instrument.id,
        instrument=instrument,
        quantity_e8=10**8,
        price_micros=100_000_000,
        gross_cents=10_000,
        fee_cents=0,
        tax_cents=0,
        net_cents=-10_000,
    )


def test_a_holding_shows_its_price_in_the_shares_held() -> None:
    instrument = Instrument(id=1, isin=_ISIN, symbol_status="resolved", has_logo=False)
    split_on = _START + timedelta(days=1)
    split = _no_cash(
        id=2,
        account_id=1,
        kind="split",
        occurred_on=split_on,
        split_numerator=4,
        split_denominator=1,
    )
    ledger = Ledger([_buy_one(1, instrument, _START), split], {1: instrument})
    # Booked before a close after the split arrives.
    book = PriceBook({1: {_START: Quote(100_000_000, _START, "close")}})
    [held] = holdings(ledger, book, split_on).holdings
    assert (held.quantity_e8, held.price.price_micros, held.value_cents) == (
        4 * 10**8,
        25_000_000,
        10_000,
    )


def test_the_day_change_counts_only_the_latest_prices() -> None:
    first = Instrument(id=1, isin=_ISIN, symbol_status="resolved", has_logo=False)
    second = Instrument(
        id=2, isin=_OTHER_ISIN, symbol_status="resolved", has_logo=False
    )
    third = Instrument(
        id=3, isin="DE0007164600", symbol_status="unresolved", has_logo=False
    )
    days = [_START + timedelta(days=day) for day in range(4)]
    ledger = Ledger(
        [
            _buy_one(1, first, days[0]),
            _buy_one(2, second, days[0]),
            _buy_one(3, third, days[0]),
        ],
        {1: first, 2: second, 3: third},
    )
    book = PriceBook(
        {
            # 5 EUR up on the latest day.
            1: {
                days[0]: Quote(100_000_000, days[0], "close"),
                days[2]: Quote(105_000_000, days[2], "close"),
            },
            # 20 EUR up the day before, with no price since.
            2: {
                days[0]: Quote(100_000_000, days[0], "close"),
                days[1]: Quote(120_000_000, days[1], "close"),
            },
            # A first own price, later still: nothing to change from.
            3: {days[3]: Quote(90_000_000, days[3], "manual")},
        }
    )
    result = holdings(ledger, book, days[3])
    assert sorted((holding.day_change_cents or 0) for holding in result.holdings) == [
        0,
        500,
        2_000,
    ]
    assert (result.day_change_cents, result.day_change_on) == (500, days[2])


def _priced(
    closes: list[int], extra: tuple[int, int] | None
) -> tuple[Ledger, PriceBook]:
    """One instrument: ten shares bought at the first close, and an optional
    extra trade of (day, signed whole shares) at that day's close, no fees."""
    instrument = Instrument(id=1, isin=_ISIN, symbol_status="resolved", has_logo=False)
    trades = [(0, 10), *([extra] if extra else [])]
    ledger = []
    for index, (day, shares) in enumerate(trades):
        amount = abs(shares) * closes[day] // 10**4
        ledger.append(
            PortfolioTransaction(
                id=index + 1,
                account_id=1,
                kind="buy" if shares > 0 else "sell",
                occurred_on=_START + timedelta(days=day),
                instrument_id=1,
                instrument=instrument,
                quantity_e8=abs(shares) * 10**8,
                price_micros=closes[day],
                gross_cents=amount,
                fee_cents=0,
                tax_cents=0,
                net_cents=-amount if shares > 0 else amount,
            )
        )
    book = PriceBook(
        {
            1: {
                _START + timedelta(days=day): Quote(
                    close, _START + timedelta(days=day), "close"
                )
                for day, close in enumerate(closes)
            }
        }
    )
    return Ledger(ledger, {1: instrument}), book


@settings(max_examples=200, deadline=None)
@given(
    closes=st.lists(
        st.integers(1, 10**5).map(lambda cents: cents * 10**4), min_size=2, max_size=40
    ),
    data=st.data(),
)
def test_trading_at_the_close_without_fees_keeps_ttwror(closes, data) -> None:
    """A sale at the close changes no return. A buy is paid at the start of
    its day, so it takes that day's move from the previous close."""
    day = data.draw(st.integers(1, len(closes) - 1))
    # Selling all ten shares would leave nothing to earn a return on.
    shares = data.draw(st.integers(-9, 50).filter(bool))
    end = _START + timedelta(days=len(closes) - 1)

    def returns(extra):
        ledger, book = _priced(closes, extra)
        return [point.ttwror for point in performance(ledger, book, None, end).points]

    if shares < 0:
        assert returns((day, shares)) == returns(None)
        return
    # In cents: ten shares at yesterday's close plus the buy, against all the
    # shares at the day's close.
    held, bought = 10 * closes[day - 1] // 10**4, shares * closes[day] // 10**4
    factor = Decimal((10 + shares) * closes[day] // 10**4) / (held + bought)
    adjustment = factor / (Decimal(closes[day]) / closes[day - 1])
    expected = [
        float((1 + Decimal(ttwror)) * (adjustment if index >= day else 1) - 1)
        for index, ttwror in enumerate(returns(None))
    ]
    assert returns((day, shares)) == pytest.approx(expected, rel=1e-9, abs=1e-12)


# Bookings by day: (kind, security 1 or 2, shares, net cents), and a
# transfer's depot instead of its net. Closes are euros per day.
_Step = tuple[str, int | None, int, int]


def _case(
    days: list[list[_Step]], closes: dict[int, list[int | None]]
) -> tuple[Ledger, PriceBook, date]:
    """The ledger, prices and last day of a case."""
    instruments = {
        instrument_id: Instrument(
            id=instrument_id, isin=isin, symbol_status="resolved", has_logo=False
        )
        for instrument_id, isin in ((1, _ISIN), (2, _OTHER_ISIN))
    }
    transactions = []
    for day, steps in enumerate(days):
        for kind, instrument_id, shares, amount in steps:
            txn = PortfolioTransaction(
                id=len(transactions) + 1,
                account_id=1,
                kind=kind,
                occurred_on=_START + timedelta(days=day),
                instrument_id=instrument_id,
                instrument=instruments.get(instrument_id or 0),
                quantity_e8=shares * 10**8 if shares else None,
                gross_cents=0,
                fee_cents=0,
                tax_cents=0,
                net_cents=amount,
            )
            if kind in ("transfer_in", "transfer_out"):
                txn.account_id, txn.net_cents = amount, 0
                txn.carried_cost_cents = 0
                txn.carried_acquired_on = _START
            transactions.append(txn)
    book = PriceBook(
        {
            instrument_id: {
                _START + timedelta(days=day): Quote(
                    euros * 10**6, _START + timedelta(days=day), "close"
                )
                for day, euros in enumerate(prices)
                if euros is not None
            }
            for instrument_id, prices in closes.items()
        }
    )
    return (
        Ledger(transactions, instruments),
        book,
        _START + timedelta(days=len(days) - 1),
    )


def _ttwror_case(
    days: list[list[_Step]], closes: dict[int, list[int | None]]
) -> tuple[float | None, int]:
    """The TTWROR and gain of the whole range."""
    result = performance(*_case(days, closes)[:2], None, _case(days, closes)[2])
    return result.ttwror, result.gain_cents


@pytest.mark.parametrize(
    ("days", "closes", "ttwror"),
    [
        pytest.param(
            [[("buy", 1, 1, -10_000)], [("buy", 2, 100, -1_000_000)]],
            {1: [100, 100], 2: [100, 98]},
            -0.0198,
            id="large buy on a small base",
        ),
        pytest.param(
            [[("fee", None, 0, -500)], [("buy", 1, 1, -10_000)]],
            {1: [100, 100]},
            0.0,
            id="fee before the first buy",
        ),
        pytest.param(
            [
                [("buy", 1, 1, -10_000)],
                [("sell", 1, 1, 10_000)],
                [("tax", None, 0, -4_000)],
            ],
            {1: [100, 100, 100]},
            0.0,
            id="tax debit after a full sale",
        ),
        pytest.param(
            [
                [("buy", 1, 1, -10_000)],
                [("sell", 1, 1, 10_000)],
                [("dividend", 1, 0, 1_000)],
            ],
            {1: [100, 100, 100]},
            0.0,
            id="dividend after the final sale",
        ),
        pytest.param(
            [
                [("buy", 1, 100, -1_000_000)],
                [("transfer_out", 1, 100, 1), ("transfer_in", 1, 100, 2)],
            ],
            {1: [100, 102]},
            0.02,
            id="own-depot move",
        ),
        pytest.param(
            [[("buy", 1, 100, -1_000_000)], [("transfer_in", 1, 100, 1)]],
            {1: [100, 102]},
            0.02,
            id="transfer in beside an equal holding",
        ),
        pytest.param(
            [[("buy", 1, 100, -1_000_000)], [("sell", 1, 100, 950_000)]],
            {1: [100, 100]},
            -0.05,
            id="sale with tax withheld",
        ),
        pytest.param(
            [
                [("buy", 1, 50, -500_000)],
                [("sell", 1, 50, 500_000), ("buy", 2, 50, -500_000)],
            ],
            {1: [100, 100], 2: [100, 102]},
            0.01,
            id="fund switch",
        ),
        pytest.param(
            [
                [("buy", 1, 1, -10_000)],
                [("buy", 2, 100, -1_000_000), ("sell", 2, 100, 1_020_000)],
            ],
            {1: [100, 100], 2: [100, 100]},
            0.0198,
            id="same-day round trip",
        ),
        pytest.param([[("buy", 1, 10, -110_000)]], {}, None, id="nothing priced"),
    ],
)
def test_ttwror_pays_buys_at_the_start_of_the_day(days, closes, ttwror) -> None:
    result, _ = _ttwror_case(days, closes)
    assert result == (None if ttwror is None else pytest.approx(ttwror, abs=1e-4))


def test_a_closed_unpriced_round_trip_counts_in_gain_only() -> None:
    held = [("buy", 1, 100, -1_000_000)]
    without, without_gain = _ttwror_case([held, [], []], {1: [100, 101, 102]})
    with_trip, gain = _ttwror_case(
        [held + [("buy", 2, 1, -10_000)], [("sell", 2, 1, 12_000)], []],
        {1: [100, 101, 102]},
    )
    assert (with_trip, gain) == (without, without_gain + 2_000)
    # Priced only after a rebuy: the first round trip counts once.
    _, later_gain = _ttwror_case(
        [
            held + [("buy", 2, 1, -10_000)],
            [("sell", 2, 1, 12_000)],
            [("buy", 2, 1, -10_000)],
        ],
        {1: [100, 101, 102], 2: [None, None, 100]},
    )
    assert later_gain == without_gain + 2_000


def _no_cash(**fields) -> PortfolioTransaction:
    return PortfolioTransaction(
        instrument_id=1, gross_cents=0, fee_cents=0, tax_cents=0, net_cents=0, **fields
    )


# A 4:1 split booked before Yahoo has the day's close, and the shares moved
# that day to a depot that held none at the split.
@example(
    closes=[10**8, 10**8, 10**8],
    day=1,
    ratio=(4, 1),
    close_missing=True,
    moved=0,
    late=0,
)
# The broker books a split a day after the market's day, without that day's close.
@example(
    closes=[10**8, 10**8, 10**8],
    day=1,
    ratio=(2, 1),
    close_missing=True,
    moved=None,
    late=1,
)
@settings(max_examples=200, deadline=None)
@given(
    closes=st.lists(
        st.integers(1, 10**5).map(lambda cents: cents * 10**4), min_size=2, max_size=40
    ),
    day=st.integers(1, 39),
    ratio=st.sampled_from([(2, 1), (4, 1), (5, 1), (10, 1), (1, 2), (1, 5), (1, 10)]),
    close_missing=st.booleans(),
    moved=st.none() | st.integers(0, 39),
    late=st.integers(-3, 3),
)
def test_a_split_changes_no_value_or_return(
    closes, day, ratio, close_missing, moved, late
) -> None:
    day = min(day, len(closes) - 1)
    split_on = _START + timedelta(days=day)
    end = _START + timedelta(days=len(closes) - 1)
    numerator, denominator = ratio
    # The broker books the market's split a few days off.
    booked_on = min(max(split_on + timedelta(days=late), _START + timedelta(1)), end)
    booking = _no_cash(
        id=2,
        account_id=1,
        kind="split",
        occurred_on=booked_on,
        split_numerator=numerator,
        split_denominator=denominator,
    )
    market_splits = {1: [(split_on, Fraction(numerator, denominator))]}
    moved_on = None
    if moved is not None and day + moved < len(closes):
        moved_on = split_on + timedelta(days=moved)
        gap = Ledger([booking], {}, market_splits=market_splits).split_gap(
            1, 1, moved_on
        )
        if gap is not None:
            # The ledger refuses a transfer while the depot's shares and the
            # market's are in different units.
            assert min(split_on, booked_on) <= moved_on < max(split_on, booked_on)
            return

    def points(split: bool) -> list[tuple[int, float]]:
        ledger, book = _priced(closes, None)
        if split:
            ledger.transactions.append(booking)
            ledger.market_splits = market_splits
            # Closes from the split on are in the new shares.
            book = PriceBook(
                {
                    1: {
                        quote.on: Quote(
                            quote.price_micros * denominator // numerator
                            if quote.on >= split_on
                            else quote.price_micros,
                            quote.on,
                            "close",
                        )
                        for quote in book.observations(1)
                    }
                }
            )
        if moved_on is not None:
            shares = 10 * 10**8 * (numerator if split else 1)
            shares //= denominator if split else 1
            ledger.transactions += [
                _no_cash(
                    id=3,
                    account_id=1,
                    kind="transfer_out",
                    occurred_on=moved_on,
                    quantity_e8=shares,
                ),
                _no_cash(
                    id=4,
                    account_id=2,
                    kind="transfer_in",
                    occurred_on=moved_on,
                    quantity_e8=shares,
                    carried_cost_cents=0,
                    carried_acquired_on=_START,
                ),
            ]
        if close_missing:
            book = PriceBook(
                {1: {q.on: q for q in book.observations(1) if q.on != split_on}}
            )
        return [
            (point.value_cents, point.invested_cents, point.ttwror)
            for point in performance(ledger, book, None, end).points
        ]

    assert points(True) == points(False)


# Ten per cent over exactly one year.
@example(flows=[(0, 10_000)], end_day=365, end_value=11_000)
@settings(max_examples=300, deadline=None)
@given(
    flows=st.lists(
        st.tuples(st.integers(0, 2000), st.integers(-(10**7), 10**7)),
        min_size=1,
        max_size=20,
    ),
    end_day=st.integers(1, 2500),
    end_value=st.integers(0, 10**8),
)
def test_irr_solves_its_own_equation(flows, end_day, end_value) -> None:
    dated = [
        (_START + timedelta(days=min(day, end_day)), amount) for day, amount in flows
    ]
    end = _START + timedelta(days=end_day)
    result = irr(dated, end, end_value)
    if result is None:
        return
    rate, annualized = result
    nonzero = [(day, amount) for day, amount in dated if amount]
    days = (end - min(day for day, _ in nonzero)).days
    assert annualized == (days >= 365)
    growth = (1 + rate) ** (days / 365) - 1 if annualized else rate

    def surplus(base: float) -> float:
        terms = [amount * base ** ((end - day).days / days) for day, amount in nonzero]
        return sum(terms) - end_value

    base = 1 + growth
    scale = sum(abs(amount) for _, amount in nonzero) + end_value
    # Near -100 % the equation is too steep for floats to reach 0; there the
    # rate must still sit between a positive and a negative surplus.
    assert abs(surplus(base)) <= 1e-6 * scale or (
        (surplus(base * (1 - 1e-9)) > 0) != (surplus(base * (1 + 1e-9)) > 0)
    )
    if flows == [(0, 10_000)] and end_day == 365:
        assert abs(rate - 0.1) < 1e-9


def test_valuation_reports_exact_amounts(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    # New ISINs are looked up after the response; this market knows none.
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    days = [
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
        "2026-01-08",
        "2026-01-09",
        "2026-01-12",
    ]

    def book(body: dict) -> dict:
        response = client.post(
            "/api/portfolio/transactions", headers=headers, json=body
        )
        assert response.status_code == 200, response.text
        return response.json()

    main = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "A"}
    ).json()["id"]
    second = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "B"}
    ).json()["id"]
    share = 10**8
    buy = book(
        _booking(
            main,
            "buy",
            days[0],
            isin=_ISIN,
            quantity_e8=10 * share,
            price_micros=100_000_000,
            gross_cents=100_000,
            fee_cents=500,
            net_cents=-100_500,
        )
    )
    unpriced = book(
        _booking(
            main,
            "buy",
            days[1],
            isin=_OTHER_ISIN,
            quantity_e8=share,
            price_micros=50_000_000,
            gross_cents=5_000,
            net_cents=-5_000,
        )
    )
    book(
        _booking(
            main,
            "sell",
            days[2],
            isin=_ISIN,
            quantity_e8=4 * share,
            price_micros=110_000_000,
            gross_cents=44_000,
            fee_cents=500,
            tax_cents=1_000,
            net_cents=42_500,
        )
    )
    book(
        _booking(
            main,
            "dividend",
            days[3],
            isin=_ISIN,
            gross_cents=1_300,
            tax_cents=300,
            net_cents=1_000,
        )
    )
    # Two of the six remaining shares move to the second depot with their cost.
    book(_booking(main, "transfer_out", days[4], isin=_ISIN, quantity_e8=2 * share))
    book(
        _booking(
            second,
            "transfer_in",
            days[4],
            isin=_ISIN,
            quantity_e8=2 * share,
            carried_cost_cents=20_100,
            carried_acquired_on=days[0],
        )
    )
    book(_booking(second, "fee", days[4], fee_cents=1_000, net_cents=-1_000))
    instrument_id = buy["instrument"]["id"]
    for day, close in zip(days, (100, 105, 110, 112, 115, 120), strict=True):
        db_session.add(
            PriceDaily(
                instrument_id=instrument_id,
                trade_date=date.fromisoformat(day),
                close_micros=close * 10**6,
            )
        )
    db_session.commit()

    holdings = client.get("/api/portfolio/holdings", params={"as_of": days[5]}).json()
    [held] = holdings["holdings"]
    assert (held["quantity_e8"], held["cost_cents"], held["value_cents"]) == (
        6 * share,
        60_300,
        72_000,
    )
    assert (held["unrealized_gain_cents"], held["day_change_cents"]) == (11_700, 3_000)
    assert held["price"] | {"at": None} == {
        "price_micros": 120_000_000,
        "on": days[5],
        "at": None,
        "source": "close",
        "stale": False,
    }
    assert [
        (row["account_id"], row["cost_cents"], row["value_cents"])
        for row in held["accounts"]
    ] == [
        (main, 40_200, 48_000),
        (second, 20_100, 24_000),
    ]
    # The moved shares keep their purchase date.
    assert [row["lots"] for row in held["accounts"]] == [
        [
            {
                "acquired_on": days[0],
                "quantity_e8": 4 * share,
                "cost_cents": 40_200,
                "value_cents": 48_000,
                "reason": None,
            }
        ],
        [
            {
                "acquired_on": days[0],
                "quantity_e8": 2 * share,
                "cost_cents": 20_100,
                "value_cents": 24_000,
                "reason": None,
            }
        ],
    ]
    assert [
        (row["instrument"]["isin"], row["cost_cents"]) for row in holdings["unpriced"]
    ] == [(_OTHER_ISIN, 5_000)]
    assert holdings["value_cents"] == 72_000
    assert holdings["day_change_cents"] == 3_000
    later = client.get("/api/portfolio/holdings", params={"as_of": "2026-01-20"}).json()
    [stale] = later["holdings"]
    assert stale["price"]["stale"] is True
    # The total leaves out the change of a stale price.
    assert (stale["day_change_cents"], later["day_change_cents"]) == (3_000, 0)
    history = client.get(
        f"/api/portfolio/instruments/{instrument_id}/prices",
        params={"start": days[4]},
    ).json()["prices"]
    assert history == [
        {"on": days[4], "price_micros": 115_000_000, "source": "close"},
        {"on": days[5], "price_micros": 120_000_000, "source": "close"},
    ]

    sales = client.get("/api/portfolio/realized-gains").json()
    assert [
        (sale["proceeds_cents"], sale["cost_cents"], sale["gain_cents"])
        for sale in sales["sales"]
    ] == [(43_500, 40_200, 3_300)]
    assert client.get("/api/portfolio/dividends").json()["months"] == [
        {
            "year": 2026,
            "month": 1,
            "gross_cents": 1_300,
            "tax_cents": 300,
            "net_cents": 1_000,
        }
    ]
    assert client.get("/api/portfolio/fees-and-taxes").json()["years"] == [
        {"year": 2026, "fee_cents": 2_000, "tax_cents": 1_300}
    ]

    def last_point(**params) -> dict:
        performance = client.get(
            "/api/portfolio/performance", params={"end": days[5], **params}
        ).json()
        return performance["points"][-1] | {"gain_cents": performance["gain_cents"]}

    # Paid in: the buy, the fee; paid out: the sale and the dividend. The
    # unpriced security counts nowhere, and the transfer between depots nets out.
    assert last_point() | {"ttwror": None} == {
        "date": days[5],
        "value_cents": 72_000,
        "invested_cents": 58_000,
        "ttwror": None,
        "gain_cents": 14_000,
    }
    # From its first price on, a security's earlier buy counts as paid in, so
    # its gain since shows.
    response = client.put(
        f"/api/portfolio/instruments/{unpriced['instrument']['id']}/manual-prices",
        headers=headers,
        json={"price_date": days[5], "price_micros": 52_000_000},
    )
    assert response.status_code == 200
    assert last_point() | {"ttwror": None} == {
        "date": days[5],
        "value_cents": 77_200,
        "invested_cents": 63_000,
        "ttwror": None,
        "gain_cents": 14_200,
    }

    net_worth_path = "/api/portfolio/net-worth"
    assert client.get(net_worth_path).status_code == 409
    client.put(
        "/api/portfolio/preferences",
        headers=headers,
        json={"expenses_enabled": True, "portfolio_enabled": True},
    )
    net_worth = client.get(net_worth_path, params={"end": days[5]}).json()
    assert net_worth["points"][0]["date"] == days[0]
    assert net_worth["points"][-1] == {
        "date": days[5],
        "balance_cents": 0,
        "portfolio_cents": 77_200,
        "total_cents": 77_200,
    }
    earlier = client.get(net_worth_path, params={"start": "2026-01-01", "end": days[5]})
    assert earlier.json()["points"][0] | {"balance_cents": 0} == {
        "date": "2026-01-01",
        "balance_cents": 0,
        "portfolio_cents": 0,
        "total_cents": 0,
    }

    # Yahoo reports a 2:1 split, booked in the main depot only and before the
    # day's close is stored: the eight main shares are worth the four before.
    # Until the second depot books it, its two shares count in the new units.
    split_day = "2026-01-13"
    book(
        _booking(
            main,
            "split",
            split_day,
            isin=_ISIN,
            split_numerator=2,
            split_denominator=1,
        )
    )
    db_session.add(
        InstrumentSplit(
            instrument_id=instrument_id,
            split_on=date.fromisoformat(split_day),
            numerator=2,
            denominator=1,
        )
    )
    db_session.commit()

    def split_holding() -> tuple:
        holdings = client.get("/api/portfolio/holdings", params={"as_of": split_day})
        [held] = [
            held
            for held in holdings.json()["holdings"]
            if held["instrument"]["isin"] == _ISIN
        ]
        return (
            [row["value_cents"] for row in held["accounts"]],
            held["day_change_cents"],
            held["pending_split"],
        )

    pending = {"on": split_day, "ratio": "2:1", "account_ids": [second]}
    assert split_holding() == ([48_000, 12_000], 2_500, pending)
    # The same split, booked as 4:2, counts once.
    book(
        _booking(
            second,
            "split",
            split_day,
            isin=_ISIN,
            split_numerator=4,
            split_denominator=2,
        )
    )
    assert split_holding() == ([48_000, 24_000], 3_000, None)
    db_session.add(
        PriceDaily(
            instrument_id=instrument_id,
            trade_date=date.fromisoformat(split_day),
            close_micros=61_000_000,
        )
    )
    db_session.commit()
    assert split_holding() == ([48_800, 24_400], 1_200, None)


def test_a_security_added_by_isin_is_valued_from_yahoo(
    api_client: TestClient, csrf_headers: dict[str, str], monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    thursday = date(2026, 12, 3)
    market = FakeMarket()
    market.figi[_ISIN] = [
        {"ticker": "EUNL", "name": "CORE WORLD", "securityType": "ETP"}
    ]
    market.listing(
        "EUNL.DE",
        {
            date(2026, 11, 30): 100.0,
            date(2026, 12, 1): 101.0,
            date(2026, 12, 2): 102.0,
            thursday: 103.5,  # still trading at noon
        },
    )
    monkeypatch.setattr(market_data, "_now", lambda: _at(thursday, 12))
    monkeypatch.setattr(portfolio_routes, "local_today", lambda: thursday)
    monkeypatch.setattr(portfolio_routes, "new_client", market.client)

    added = client.post(
        "/api/portfolio/instruments", headers=headers, json={"isin": _ISIN}
    ).json()
    assert (added["symbol_status"], added["yahoo_symbol"], added["kind"]) == (
        "resolved",
        "EUNL.DE",
        "etf",
    )
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]
    # The first booking fetches the closes of the finished days.
    response = client.post(
        "/api/portfolio/transactions",
        headers=headers,
        json=_booking(
            depot,
            "buy",
            "2026-12-01",
            isin=_ISIN,
            quantity_e8=10 * 10**8,
            price_micros=101_000_000,
            gross_cents=101_000,
            net_cents=-101_000,
        ),
    )
    assert response.status_code == 200, response.text
    [held] = client.get(
        "/api/portfolio/holdings", params={"as_of": "2026-12-02"}
    ).json()["holdings"]
    assert (held["price"]["price_micros"], held["value_cents"]) == (
        102_000_000,
        102_000,
    )

    traded_at = _at(thursday, 11, 45).astimezone(UTC)
    monkeypatch.setattr(
        market_data,
        "intraday_quotes",
        lambda symbols: {
            symbol: IntradayQuote(103_400_000, traded_at, 102_000_000)
            for symbol in symbols
        },
    )
    [held] = client.get("/api/portfolio/holdings").json()["holdings"]
    assert held["price"] == {
        "price_micros": 103_400_000,
        "on": thursday.isoformat(),
        "at": traded_at.isoformat().replace("+00:00", "Z"),
        "source": "intraday",
        "stale": False,
    }
    assert (held["value_cents"], held["day_change_cents"]) == (103_400, 1_400)

    monkeypatch.setattr(
        market_data,
        "intraday_series",
        lambda symbols, range_: {
            symbol: [
                # A point of yesterday's session, still in the cache.
                (_at(thursday - timedelta(days=1), 17, 30).astimezone(UTC), 1),
                (_at(thursday, 9).astimezone(UTC), 102_500_000),
                (traded_at, 103_400_000),
            ]
            for symbol in symbols
        },
    )
    intraday = client.get("/api/portfolio/intraday", params={"range": "1d"}).json()
    assert intraday["previous_close_value_cents"] == 102_000
    assert [point["value_cents"] for point in intraday["points"]] == [102_500, 103_400]
    for range_, prices in (
        ("1d", [102_500_000, 103_400_000]),
        ("5d", [1, 102_500_000, 103_400_000]),
    ):
        series = client.get(
            f"/api/portfolio/instruments/{added['id']}/intraday",
            params={"range": range_},
        ).json()
        assert [point["price_micros"] for point in series["points"]] == prices

    refused = client.post(
        "/api/portfolio/instruments",
        headers=headers,
        json={"isin": _ISIN, "yahoo_symbol": "NONE.DE"},
    )
    assert refused.status_code == 422

    # A booking with a new ISIN looks up its listing and closes after the response.
    market.figi[_OTHER_ISIN] = [
        {"ticker": "EXS1", "name": "CORE DAX", "securityType": "ETP"}
    ]
    market.listing(
        "EXS1.DE",
        {date(2026, 12, 1): 150.0, date(2026, 12, 2): 151.0, thursday: 152.0},
    )
    response = client.post(
        "/api/portfolio/transactions",
        headers=headers,
        json=_booking(
            depot,
            "buy",
            "2026-12-01",
            isin=_OTHER_ISIN,
            quantity_e8=10**8,
            price_micros=150_000_000,
            gross_cents=15_000,
            net_cents=-15_000,
        ),
    )
    assert response.status_code == 200, response.text
    holdings = client.get("/api/portfolio/holdings", params={"as_of": "2026-12-02"})
    assert {
        held["instrument"]["isin"]: held["value_cents"]
        for held in holdings.json()["holdings"]
    } == {_ISIN: 102_000, _OTHER_ISIN: 15_100}


_minutes = st.integers(-3 * 24 * 60, 12 * 24 * 60)


# A snapshot at the same time as a transaction already includes it.
@example(
    anchors=[(600, 1_000), (600, 2_000)],
    entries=[(600, True, 50, False), (601, False, 70, False)],
    first=0,
    length=1,
)
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    anchors=st.lists(st.tuples(_minutes, st.integers(-(10**6), 10**6)), max_size=4),
    entries=st.lists(
        st.tuples(_minutes, st.booleans(), st.integers(1, 10**5), st.booleans()),
        max_size=15,
    ),
    first=st.integers(-2, 10),
    length=st.integers(1, 12),
)
def test_net_worth_balances_match_the_expense_balance(
    db_session, anchors, entries, first, length
) -> None:
    origin = datetime(2025, 3, 1)
    category = Category(name="General", type=TransactionType.income)
    db_session.add(category)
    db_session.flush()
    for minutes, balance in anchors:
        db_session.add(
            BalanceAnchor(
                user_id=1,
                as_of_at=origin + timedelta(minutes=minutes),
                balance_cents=balance,
            )
        )
    for minutes, income, amount, deleted in entries:
        at = origin + timedelta(minutes=minutes)
        db_session.add(
            Transaction(
                user_id=1,
                date=at.date(),
                occurred_at=at,
                type=TransactionType.income if income else TransactionType.expense,
                amount_cents=amount,
                category_id=category.id,
                deleted_at=at if deleted else None,
            )
        )
    db_session.flush()
    days = [origin.date() + timedelta(days=first + offset) for offset in range(length)]
    try:
        assert expense_balances(db_session, 1, days) == BalanceAnchorService(
            db_session, user_id=1
        ).balances_as_of([datetime.combine(day, time.max) for day in days])
    finally:
        db_session.rollback()


def test_net_worth_counts_today_up_to_now_like_the_dashboard_balance(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    client.put(
        "/api/portfolio/preferences",
        headers=headers,
        json={"expenses_enabled": True, "portfolio_enabled": True},
    )
    category = Category(name="General", type=TransactionType.expense)
    db_session.add(category)
    db_session.flush()
    day = date(2026, 3, 10)
    for hour, amount in ((9, 1_000), (19, 500)):
        db_session.add(
            Transaction(
                user_id=1,
                date=day,
                occurred_at=datetime.combine(day, time(hour)),
                type=TransactionType.expense,
                amount_cents=amount,
                category_id=category.id,
            )
        )
    db_session.commit()
    params = {"start": day.isoformat(), "end": day.isoformat()}

    def last_balance() -> int:
        return client.get("/api/portfolio/net-worth", params=params).json()["points"][
            -1
        ]["balance_cents"]

    # A past day counts whole; today counts only what is booked by now.
    assert last_balance() == -1_500
    monkeypatch.setattr(
        analytics, "local_now", lambda: datetime.combine(day, time(12), UTC)
    )
    assert last_balance() == -1_000


def test_an_upload_is_previewed_then_imported_once(
    api_client: TestClient, csrf_headers: dict[str, str], monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    # New ISINs are looked up after the response; this market knows none.
    market = FakeMarket()
    monkeypatch.setattr(portfolio_routes, "new_client", market.client)
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Depot"}
    ).json()["id"]

    def upload(step: str, *files: tuple[str, bytes], into: int | None = None):
        return client.post(
            f"/api/portfolio/imports/{step}",
            headers=headers,
            data={"account_id": str(into or depot)},
            files=[("files", file) for file in files],
        )

    csv = (
        "Datum;ISIN;Art;Stück;Kurs;Brutto;Gebühr;Steuer;Netto\n"
        f"02.01.2026;{_ISIN};Kauf;10;100,00;1.000,00;5,00;0;-1.005,00\n"
    ).encode()
    preview = upload("preview", ("depot.csv", csv)).json()
    assert (preview["new_count"], preview["errors"]) == (1, [])
    assert preview["rows"][0] | {"origin": None} == {
        "origin": None,
        "source": "csv",
        "duplicate": False,
        "matches_transaction_id": None,
        "kind": "buy",
        "occurred_on": "2026-01-02",
        "isin": _ISIN,
        "quantity_e8": 10 * 10**8,
        "price_micros": 100_000_000,
        "gross_cents": 100_000,
        "fee_cents": 500,
        "tax_cents": 0,
        "net_cents": -100_500,
        "note": None,
    }
    assert upload("commit", ("depot.csv", csv)).json()["imported_count"] == 1
    assert upload("commit", ("depot.csv", csv)).json() == {
        "account_id": depot,
        "imported_count": 0,
        "holdings_imported": False,
        "duplicate_count": 1,
        "matched_count": 0,
        "skipped": [],
        "transaction_ids": [],
        "snapshot_id": None,
        "depot_created": False,
        "depot_number_set": False,
    }

    statements = upload(
        "commit",
        ("plan.pdf", _pdf(ING_SAVINGS_PLAN_BUY)),
        ("notes.pdf", b"not a pdf"),
    ).json()
    assert (statements["imported_count"], statements["skipped"]) == (
        1,
        [{"file_name": "notes.pdf", "reason": "Not a readable PDF"}],
    )
    # The new securities were looked up after the response.
    assert {
        txn["instrument"]["symbol_status"]
        for txn in client.get("/api/portfolio/transactions").json()["transactions"]
    } == {"unresolved"}
    assert upload("preview", ("a.csv", csv), ("b.csv", csv)).status_code == 422

    # Moved to a paper depot, the booking no longer counts as imported into
    # this one.
    paper = client.post(
        "/api/portfolio/accounts",
        headers=headers,
        json={"name": "Paper", "kind": "paper"},
    ).json()["id"]
    [stored] = [
        txn
        for txn in client.get(f"/api/portfolio/transactions?account_id={depot}").json()[
            "transactions"
        ]
        if txn["source"] == "csv"
    ]
    moved = {
        key: stored[key]
        for key in (
            "kind",
            "occurred_on",
            "quantity_e8",
            "price_micros",
            "gross_cents",
            "fee_cents",
            "tax_cents",
            "net_cents",
        )
    } | {"isin": stored["instrument"]["isin"]}

    def move(account_id: int, status: int = 200) -> None:
        response = client.put(
            f"/api/portfolio/transactions/{stored['id']}",
            headers=headers,
            json=moved | {"account_id": account_id},
        )
        assert response.status_code == status, response.text

    move(paper)
    assert upload("preview", ("depot.csv", csv)).json()["new_count"] == 1
    assert upload("preview", ("depot.csv", csv), into=paper).json()["new_count"] == 0
    # Moved back, it counts as imported there again.
    move(depot)
    assert upload("preview", ("depot.csv", csv)).json()["new_count"] == 0
    # A depot that imported the same row refuses a second copy.
    assert (
        upload("commit", ("depot.csv", csv), into=paper).json()["imported_count"] == 1
    )
    move(paper, 409)
    assert upload("preview", ("depot.csv", csv)).json()["new_count"] == 0
    assert upload("preview", ("depot.csv", csv), into=paper).json()["new_count"] == 0

    # Statements go to the depot their number names; a new depot holds it.
    numbered = _pdf("Depotnummer: 1123 456 789\n" + CONSORSBANK_BUY)

    def undo(result: dict):
        keys = ("account_id", "transaction_ids", "snapshot_id", "depot_created")
        return client.post(
            "/api/portfolio/imports/undo",
            headers=headers,
            json={key: result[key] for key in (*keys, "depot_number_set")},
        )

    def route(step: str, **form: str):
        return client.post(
            f"/api/portfolio/imports/{step}",
            headers=headers,
            data=form,
            files=[("files", ("statements.zip", _zip(("a/buy.pdf", numbered))))],
        ).json()

    # The only unnumbered real depot holds CSV imports, so it is not proposed.
    assert route("preview", suggested_account_id=str(paper))["depot"] == {
        "account_id": None,
        "name": "Consorsbank",
        "number_ending": "…6789",
        "new_name": "Consorsbank",
        "certain": True,
    }
    created = route("commit", new_depot_name=" Consorsbank ")
    assert created["imported_count"] == 1
    # Undone, the booking and the depot the import created are gone.
    assert (created["depot_created"], len(created["transaction_ids"])) == (True, 1)
    assert undo(created).status_code == 200
    assert created["account_id"] not in {
        depot["id"]
        for depot in client.get("/api/portfolio/accounts").json()["accounts"]
    }
    created = route("commit", new_depot_name=" Consorsbank ")
    preview = route("preview")
    assert preview["depot"] == {
        "account_id": created["account_id"],
        "name": "Consorsbank",
        "number_ending": "…6789",
        "new_name": "Consorsbank 6789",
        "certain": True,
    }
    assert (preview["new_count"], preview["duplicate_count"]) == (0, 1)
    assert route("commit", new_depot_name="Consorsbank").get("detail") == (
        "A depot with this name already exists"
    )

    # The bank's holdings file goes to the depot with its number. Its WKNs take
    # their ISINs from the statements imported before, or the bank's data.
    market.wkns["514000"] = ("DE0005140008", "BANK AG")
    held = (
        "depot.csv",
        holdings_file(
            ("MUSTER AG", "716460", "12,00", "963,00"),
            ("BANK AG", "514000", "2,00", "20,00"),
        ),
    )

    def upload_holdings(step: str, *files: tuple[str, bytes], **form: str):
        return client.post(
            f"/api/portfolio/imports/{step}",
            headers=headers,
            data=form,
            files=[("files", file) for file in [held, *files]],
        ).json()

    preview = upload_holdings("preview")
    assert preview["depot"]["account_id"] == created["account_id"]
    assert preview["holdings"] == {
        "taken_on": "2026-12-05",
        "positions": [
            {
                "file_name": "MUSTER AG",
                "wkn": "716460",
                "isin": "DE0007164600",
                "resolved_name": None,
                "isin_lookup": "found",
                "quantity_e8": 12 * 10**8,
                "cost_cents": 96_300,
            },
            {
                "file_name": "BANK AG",
                "wkn": "514000",
                "isin": "DE0005140008",
                "resolved_name": "BANK AG",
                "isin_lookup": "found",
                "quantity_e8": 2 * 10**8,
                "cost_cents": 2_000,
            },
        ],
        "already_imported": False,
    }
    # The statement's shares match the bank's; the other security starts here.
    assert preview["derived"] == {
        "starting_balances": 1,
        "differences": 0,
        "missing_shares": 0,
    }
    isins = json.dumps({"716460": "DE0007164600", "514000": "DE0005140008"})
    stored = upload_holdings(
        "commit", account_id=str(created["account_id"]), isins=isins
    )
    assert (stored["holdings_imported"], stored["imported_count"]) == (True, 0)
    # Undone, the holdings file is gone and the depot, which the import didn't
    # create, stays with its number.
    assert undo(stored).status_code == 200
    snapshots = client.get(f"/api/portfolio/accounts/{created['account_id']}/snapshots")
    assert snapshots.json()["snapshots"] == []
    assert route("preview")["depot"]["account_id"] == created["account_id"]
    stored = upload_holdings(
        "commit", account_id=str(created["account_id"]), isins=isins
    )
    # Dropped again with a later statement, only the statement is new.
    later = (
        "sell.pdf",
        _pdf(
            "Depotnummer: 1123 456 789\n"
            + CONSORSBANK_BUY.replace("KAUF AM 02.03.2026", "VERKAUF AM 10.12.2026")
            .replace("NR. 555000111.001", "NR. 555000113.001")
            .replace(
                "zulasten Konto-Nr. 1234567890 969,45",
                "zugunsten Konto-Nr. 1234567890 956,55",
            )
        ),
    )
    preview = upload_holdings("preview", later)
    assert (preview["holdings"]["already_imported"], preview["new_count"]) == (True, 1)
    stored = upload_holdings(
        "commit", later, account_id=str(created["account_id"]), isins=isins
    )
    assert (stored["holdings_imported"], stored["imported_count"]) == (False, 1)


def test_a_paper_depot_counts_only_on_its_own(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    real = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()
    paper = client.post(
        "/api/portfolio/accounts",
        headers=headers,
        json={"name": "Ideas", "kind": "paper"},
    ).json()
    assert (real["kind"], paper["kind"]) == ("real", "paper")
    # A rename leaves the kind as it is.
    renamed = client.put(
        f"/api/portfolio/accounts/{paper['id']}",
        headers=headers,
        json={"name": "Paper"},
    ).json()
    assert renamed["kind"] == "paper"

    def buy(depot: int, shares: int) -> None:
        body = _booking(
            depot,
            "buy",
            "2026-01-05",
            isin=_ISIN,
            quantity_e8=shares * 10**8,
            price_micros=100_000_000,
            gross_cents=shares * 10_000,
            fee_cents=100,
            net_cents=-(shares * 10_000 + 100),
        )
        response = client.post(
            "/api/portfolio/transactions", headers=headers, json=body
        )
        assert response.status_code == 200, response.text

    buy(real["id"], 10)
    buy(paper["id"], 4)
    split = _booking(
        paper["id"],
        "split",
        "2026-02-02",
        isin=_ISIN,
        split_numerator=2,
        split_denominator=1,
    )
    assert (
        client.post("/api/portfolio/transactions", headers=headers, json=split)
    ).status_code == 200

    def unpriced_shares(query: str) -> list[int]:
        body = client.get(f"/api/portfolio/holdings{query}").json()
        return [row["quantity_e8"] // 10**8 for row in body["unpriced"]]

    assert unpriced_shares("") == [10]
    assert unpriced_shares(f"?depot_id={real['id']}") == [10]
    assert unpriced_shares(f"?depot_id={paper['id']}") == [8]
    fees = client.get(f"/api/portfolio/fees-and-taxes?depot_id={paper['id']}")
    assert fees.json()["years"] == [{"year": 2026, "fee_cents": 100, "tax_cents": 0}]
    for path in (
        "holdings",
        "performance",
        "realized-gains",
        "dividends",
        "fees-and-taxes",
        "intraday",
        "returns",
    ):
        assert client.get(f"/api/portfolio/{path}?depot_id=999").status_code == 404

    # A paper depot's split never changes real values; its own scope has it.
    user_id = db_session.scalar(select(User.id))
    ledger = load_ledger(db_session, user_id)
    assert {txn.account_id for txn in ledger.transactions} == {real["id"]}
    [instrument_id] = ledger.instrument_ids
    after = date(2026, 2, 2)
    assert ledger.units(instrument_id, after) == 1
    assert load_ledger(db_session, user_id, paper["id"]).units(
        instrument_id, after
    ) == Fraction(2)


def test_a_second_equal_split_and_a_tax_off_its_net_are_refused(
    api_client: TestClient, csrf_headers: dict[str, str], monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]

    def post(body: dict) -> int:
        return client.post(
            "/api/portfolio/transactions", headers=headers, json=body
        ).status_code

    assert (
        post(
            _booking(
                depot,
                "buy",
                "2026-01-05",
                isin=_ISIN,
                quantity_e8=10**8,
                price_micros=100_000_000,
                gross_cents=10_000,
                net_cents=-10_000,
            )
        )
        == 200
    )
    split = _booking(
        depot, "split", "2026-02-02", isin=_ISIN, split_numerator=4, split_denominator=1
    )
    assert post(split) == 200
    assert post(split | {"split_numerator": 8, "split_denominator": 2}) == 422
    # Booked again a few days later, as from the statement after the notice.
    assert post(split | {"occurred_on": "2026-02-05"}) == 422
    assert post(split | {"occurred_on": "2026-01-30"}) == 422
    assert post(split | {"occurred_on": "2026-02-13"}) == 200

    tax = _booking(depot, "tax", "2026-03-01", tax_cents=923, net_cents=-923)
    assert post(tax) == 200
    assert post(tax | {"net_cents": -930}) == 422
    assert post(tax | {"tax_cents": -100, "net_cents": 100}) == 200


def test_drawdown_benchmark_and_monthly_returns_follow_the_return_index() -> None:
    # Bought on 2024-01-30; the price rises, falls 20 % from the high, recovers.
    start = date(2024, 1, 30)
    offset = (start - _START).days
    closes = [100] * offset + [100, 110, 88, 99, 121]
    days: list[list[_Step]] = [[] for _ in closes]
    days[offset] = [("buy", 1, 10, -100_000)]
    ledger, book, end = _case(
        days, {1: closes, 2: [50] * offset + [50, 55, 60, 50, 50]}
    )
    benchmark = ledger.instruments[2]
    del ledger.instruments[2]

    result = performance(ledger, book, None, end)
    assert result.max_drawdown == pytest.approx(-0.2)
    assert (result.max_drawdown_from, result.max_drawdown_to) == (
        start + timedelta(days=1),
        start + timedelta(days=2),
    )
    series = benchmark_series(benchmark, [], book, result.start, end, date.min)
    assert [round(point.ttwror, 4) for point in series.points] == [
        0.0,
        0.1,
        0.2,
        0.0,
        0.0,
    ]
    # From 60 down to 50.
    assert series.max_drawdown == pytest.approx(-1 / 6)
    assert (series.max_drawdown_from, series.max_drawdown_to) == (
        start + timedelta(days=2),
        start + timedelta(days=3),
    )
    # A range from the low: indexed to the day before it.
    later = performance(ledger, book, start + timedelta(days=3), end)
    assert later.max_drawdown is None
    series = benchmark_series(benchmark, [], book, later.start, end, date.min)
    assert [point.ttwror for point in series.points] == pytest.approx([-1 / 6, -1 / 6])
    # Down from the day before the range.
    assert series.max_drawdown == pytest.approx(-1 / 6)
    assert series.max_drawdown_from == later.start - timedelta(days=1)
    # Two 2:1 splits Yahoo reports in the range change the closes, not the
    # comparison.
    splits = [later.start, end]
    split_book = PriceBook(
        {
            2: {
                q.on: Quote(
                    q.price_micros // 2 ** sum(on <= q.on for on in splits),
                    q.on,
                    "close",
                )
                for q in book.observations(2)
            }
        }
    )
    series = benchmark_series(
        benchmark,
        [(on, Fraction(2)) for on in splits],
        split_book,
        later.start,
        end,
        date.min,
    )
    assert [point.ttwror for point in series.points] == pytest.approx([-1 / 6, -1 / 6])
    # Prices before the user's history stay hidden: the first one shown is
    # the base.
    series = benchmark_series(benchmark, [], book, later.start, end, end)
    assert [(point.date, point.ttwror) for point in series.points] == [(end, 0.0)]

    returns = period_returns(ledger, book, end)
    assert [(row.month, row.gain_cents) for row in returns.months] == [
        (1, 10_000),
        (2, 11_000),
    ]
    assert [round(row.ttwror, 4) for row in returns.months] == [0.1, 0.1]
    assert [(row.year, row.gain_cents) for row in returns.years] == [(2024, 21_000)]
    assert returns.years[0].ttwror == pytest.approx(0.21)


_GAIN_END = date(2025, 7, 31)
# A first price five weeks after the first booking of security 3.
_LATE_PRICE = date(2025, 3, 10)


def _gain_ledger(sale_tax: int = 900, depot_fee: int = 500) -> tuple[Ledger, PriceBook]:
    """Three securities and a depot over 2025: buys and sales with fees and
    taxes, dividends with tax, a 2:1 split, standalone fees and taxes and a tax
    refund, security 2 closed in May with a dividend after, and security 3
    priced only from `_LATE_PRICE`, with a dividend before it."""
    bookings = _Bookings(_instrument(1), _instrument(2, "stock"), _instrument(3))

    def trade(kind, on, instrument_id, shares, euros, fee=0, tax=0):
        gross = shares * euros * 100
        net = -(gross + fee + tax) if kind == "buy" else gross - fee - tax
        bookings.add(
            kind,
            on,
            instrument_id,
            quantity_e8=shares * 10**8,
            price_micros=euros * 10**6,
            gross_cents=gross,
            fee_cents=fee,
            tax_cents=tax,
            net_cents=net,
        )

    def dividend(on, instrument_id, gross, tax):
        bookings.add(
            "dividend",
            on,
            instrument_id,
            gross_cents=gross,
            tax_cents=tax,
            net_cents=gross - tax,
        )

    trade("buy", date(2025, 1, 2), 1, 10, 100, fee=150)
    # With a financial transaction tax on the purchase.
    trade("buy", date(2025, 1, 2), 2, 20, 50, fee=100, tax=25)
    trade("buy", date(2025, 2, 3), 3, 5, 40, fee=99)
    dividend(date(2025, 2, 20), 3, 300, 79)
    if depot_fee:
        bookings.add(
            "fee", date(2025, 3, 3), None, fee_cents=depot_fee, net_cents=-depot_fee
        )
    dividend(date(2025, 3, 14), 1, 1_200, 316)
    bookings.add(
        "split",
        date(2025, 4, 1),
        2,
        split_numerator=2,
        split_denominator=1,
    )
    trade("sell", date(2025, 5, 2), 2, 40, 30, fee=120, tax=4_500)
    bookings.add("tax", date(2025, 6, 2), None, tax_cents=-1_000, net_cents=1_000)
    bookings.add("tax", date(2025, 6, 16), None, tax_cents=250, net_cents=-250)
    # Paid after the position closed.
    dividend(date(2025, 7, 1), 2, 400, 105)
    trade("sell", date(2025, 7, 15), 1, 4, 115, fee=80, tax=sale_tax)

    def close(instrument_id: int, offset: int) -> int:
        """Euros in micros, with cents, moving day by day."""
        base = {1: 100, 2: 50, 3: 45}[instrument_id] * 10**6
        return base + (offset * 37_310 % 9_000_000) - 3_000_000

    prices: dict[int, dict[date, Quote]] = {1: {}, 2: {}, 3: {}}
    day = date(2025, 1, 2)
    while day <= _GAIN_END:
        offset = (day - date(2025, 1, 2)).days
        for instrument_id in prices:
            if day.weekday() >= 5 or (instrument_id == 3 and day < _LATE_PRICE):
                continue
            micros = close(instrument_id, offset)
            if instrument_id == 2 and day >= date(2025, 4, 1):
                micros //= 2
            prices[instrument_id][day] = Quote(micros, day, "close")
        day += timedelta(days=1)
    return bookings.ledger(), PriceBook(prices)


_GAIN_RANGES = [
    pytest.param(date(2025, 7, 1), id="1M"),
    pytest.param(date(2025, 1, 1), id="YTD"),
    pytest.param(date(2024, 7, 31), id="1Y"),
    pytest.param(None, id="Max"),
    # Through the first price of security 3, with its waiting bookings.
    pytest.param(date(2025, 3, 1), id="across-a-first-price"),
    pytest.param(_LATE_PRICE, id="from-a-first-price"),
    pytest.param(_LATE_PRICE + timedelta(days=1), id="after-a-first-price"),
]


@pytest.mark.parametrize("start", _GAIN_RANGES)
@pytest.mark.parametrize("end", [_GAIN_END, date(2025, 3, 31)])
def test_the_gain_splits_by_source_and_by_holding(start, end) -> None:
    ledger, book = _gain_ledger()
    result = performance(ledger, book, start, end)
    assert result.gain_cents == (
        result.price_gain_cents
        + result.dividends_cents
        - result.taxes_cents
        - result.fees_cents
    )
    assert result.gain_cents == (
        sum(holding.gain_cents for holding in result.holding_gains)
        + result.unattributed_gain_cents
    )


def test_the_gain_by_source_adds_the_bookings_whose_money_counts() -> None:
    ledger, book = _gain_ledger()
    everything = performance(ledger, book, None, _GAIN_END)
    # All priced by the end: every booking counts.
    assert everything.dividends_cents == 1_200 + 300 + 400
    assert everything.taxes_cents == 25 + 79 + 316 + 4_500 - 1_000 + 250 + 105 + 900
    assert everything.fees_cents == 150 + 100 + 99 + 500 + 120 + 80
    assert everything.unattributed_gain_cents == -500 + 1_000 - 250
    gains = {
        holding.instrument_id: holding.gain_cents
        for holding in everything.holding_gains
    }
    assert set(gains) == {1, 2, 3}
    # Closed: what its sale and dividend paid out less what its buy paid in.
    assert gains[2] == 115_380 + 295 - 100_125

    # Ranges next to each other add up, per source and per holding.
    middle = date(2025, 4, 15)
    first = performance(ledger, book, None, middle - timedelta(days=1))
    second = performance(ledger, book, middle, _GAIN_END)
    for field in (
        "gain_cents",
        "price_gain_cents",
        "dividends_cents",
        "taxes_cents",
        "fees_cents",
        "unattributed_gain_cents",
    ):
        assert getattr(first, field) + getattr(second, field) == getattr(
            everything, field
        )
    by_holding = defaultdict(int)
    for part in (first, second):
        for holding in part.holding_gains:
            by_holding[holding.instrument_id] += holding.gain_cents
    assert by_holding == {
        holding.instrument_id: holding.gain_cents
        for holding in everything.holding_gains
    }

    # Security 3's buy fee and early dividend count on its first priced day,
    # with whatever range holds that day.
    across = performance(ledger, book, date(2025, 3, 1), date(2025, 3, 31))
    assert (across.dividends_cents, across.taxes_cents, across.fees_cents) == (
        300 + 1_200,
        79 + 316,
        99 + 500,
    )
    after = performance(
        ledger, book, _LATE_PRICE + timedelta(days=1), date(2025, 3, 31)
    )
    assert (after.dividends_cents, after.taxes_cents, after.fees_cents) == (
        1_200,
        316,
        0,
    )

    # Security 3 enters at its first price: what it is worth then beyond its
    # cost so far counts as its gain that day.
    gains = {
        holding.instrument_id: holding.gain_cents for holding in across.holding_gains
    }
    end_quote = book.quote(3, date(2025, 3, 31))
    assert end_quote is not None
    assert gains[3] == value_cents(5 * 10**8, end_quote.price_micros) - (20_099 - 221)

    # The year's value line agrees with the Returns' year gain.
    value = year_value(ledger, book, 2025, _GAIN_END)
    assert value is not None
    [year] = period_returns(ledger, book, _GAIN_END).years
    assert (value.start_on, value.start_value_cents) == (date(2025, 1, 2), 0)
    assert value.gain_cents == year.gain_cents == everything.gain_cents
    assert value.net_invested_cents == everything.flow_cents
    assert value.end_value_cents == everything.end_value_cents

    # A tax refund lowers the taxes, here below 0.
    june = performance(ledger, book, date(2025, 6, 1), date(2025, 6, 30))
    assert (june.taxes_cents, june.fees_cents, june.unattributed_gain_cents) == (
        -750,
        0,
        750,
    )
    # Security 2, closed in May, earns its late dividend after tax in July.
    july = performance(ledger, book, date(2025, 7, 1), _GAIN_END)
    gains = {
        holding.instrument_id: holding.gain_cents for holding in july.holding_gains
    }
    assert gains[2] == 400 - 105
    assert july.dividends_cents == 400


@pytest.mark.parametrize("start", _GAIN_RANGES)
def test_fees_and_taxes_leave_the_price_gain_alone(start) -> None:
    ledger, book = _gain_ledger()
    base = performance(ledger, book, start, _GAIN_END)
    ledger, book = _gain_ledger(sale_tax=1_900, depot_fee=0)
    changed = performance(ledger, book, start, _GAIN_END)
    assert changed.price_gain_cents == base.price_gain_cents
    if start is None or start <= date(2025, 3, 3):
        assert changed.fees_cents == base.fees_cents - 500
    if start is None or start <= date(2025, 7, 15):
        assert changed.taxes_cents == base.taxes_cents + 1_000


def test_an_unpriced_position_closing_in_one_depot_counts_that_day() -> None:
    ledger, book, end = _case(
        [
            [("buy", 1, 10, -100_000), ("buy", 2, 1, -10_000), ("buy", 2, 1, -10_000)],
            [("sell", 2, 1, 12_000)],
            [("sell", 2, 1, 11_000)],
        ],
        {1: [100, 100, 100]},
    )
    # The second buy and sale of security 2 are in another depot.
    ledger.transactions[2].account_id = ledger.transactions[4].account_id = 2
    day = _START + timedelta(days=1)
    assert performance(ledger, book, day, day).gain_cents == 2_000
    assert performance(ledger, book, end, end).gain_cents == 1_000


def test_a_tax_on_an_unpriced_security_never_held_stays_out_of_gain() -> None:
    held = [("buy", 1, 10, -100_000)]
    without = _ttwror_case([held, []], {1: [100, 100]})
    ledger, book, end = _case([held, [("tax", 2, 0, -923)]], {1: [100, 100]})
    assert performance(ledger, book, None, end).gain_cents == without[1]


def test_a_benchmark_and_prices_on_a_date_show_only_what_the_user_uses(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]
    booking = _booking(
        depot,
        "buy",
        "2026-01-05",
        isin=_ISIN,
        quantity_e8=10**8,
        price_micros=100_000_000,
        gross_cents=10_000,
        net_cents=-10_000,
    )
    assert (
        client.post("/api/portfolio/transactions", headers=headers, json=booking)
    ).status_code == 200
    # Another user's security, priced for them.
    other_isin = "US0378331005"
    db_session.add(Instrument(isin=other_isin, symbol_status="resolved"))
    db_session.commit()

    def put(body: dict):
        return client.put("/api/portfolio/preferences", headers=headers, json=body)

    assert put({"benchmark_isin": "XX123"}).status_code == 422
    benchmark = put({"portfolio_enabled": True, "benchmark_isin": _OTHER_ISIN}).json()
    assert benchmark["benchmark"]["isin"] == _OTHER_ISIN
    instruments = dict(db_session.execute(select(Instrument.isin, Instrument.id)).all())
    db_session.add_all(
        PriceDaily(instrument_id=instruments[isin], trade_date=day, close_micros=close)
        for isin in instruments
        for day, close in (
            (date(2025, 12, 1), 90_000_000),  # before the user's history
            (date(2026, 1, 2), 100_000_000),
            (date(2026, 1, 9), 110_000_000),
        )
    )
    db_session.commit()

    def price_on(isin: str, on: str):
        response = client.get(f"/api/portfolio/price-on?isin={isin}&on={on}")
        assert response.status_code == 200, response.text
        return response.json()["price"]

    assert price_on(_ISIN, "2026-01-08") == {
        "on": "2026-01-02",
        "price_micros": 100_000_000,
        "source": "close",
    }
    assert price_on(_OTHER_ISIN, "2026-01-10")["price_micros"] == 110_000_000
    # A split the market reports since the latest close, booked nowhere.
    reported = InstrumentSplit(
        instrument_id=instruments[_OTHER_ISIN],
        split_on=date(2026, 1, 10),
        numerator=2,
        denominator=1,
    )
    db_session.add(reported)
    db_session.commit()
    assert price_on(_OTHER_ISIN, "2026-01-09")["price_micros"] == 110_000_000
    assert price_on(_OTHER_ISIN, "2026-01-10")["price_micros"] == 55_000_000
    db_session.delete(reported)
    db_session.commit()
    # A split booked since the latest price puts it in the new shares.
    split = _booking(
        depot, "split", "2026-01-12", isin=_ISIN, split_numerator=4, split_denominator=1
    )
    assert (
        client.post("/api/portfolio/transactions", headers=headers, json=split)
    ).status_code == 200
    assert price_on(_ISIN, "2026-01-12") == {
        "on": "2026-01-09",
        "price_micros": 27_500_000,
        "source": "close",
    }
    # A paper depot's split counts only in its own scope.
    paper = client.post(
        "/api/portfolio/accounts",
        headers=headers,
        json={"name": "Trial", "kind": "paper"},
    ).json()["id"]
    for body in (
        booking | {"account_id": paper},
        split
        | {"account_id": paper, "occurred_on": "2026-01-13", "split_numerator": 2},
    ):
        assert (
            client.post("/api/portfolio/transactions", headers=headers, json=body)
        ).status_code == 200
    assert price_on(_ISIN, "2026-01-13")["price_micros"] == 27_500_000
    scoped = client.get(
        f"/api/portfolio/price-on?isin={_ISIN}&on=2026-01-13&depot_id={paper}"
    ).json()["price"]
    assert scoped["price_micros"] == 13_750_000
    assert (
        client.get(
            f"/api/portfolio/price-on?isin={_ISIN}&on=2026-01-13&depot_id=999"
        ).status_code
        == 404
    )
    assert price_on(_ISIN, "2025-12-15") is None
    assert price_on(other_isin, "2026-01-10") is None
    assert price_on("IE00B53L3W79", "2026-01-10") is None
    assert (
        client.get("/api/portfolio/price-on?isin=nope&on=2026-01-10").status_code == 422
    )

    performance_ = client.get(
        "/api/portfolio/performance?start=2026-01-05&end=2026-01-09"
    ).json()
    assert performance_["benchmark"]["instrument"]["isin"] == _OTHER_ISIN
    assert [
        (point["date"], round(point["ttwror"], 4))
        for point in performance_["benchmark"]["points"]
    ][::4] == [("2026-01-05", 0.0), ("2026-01-09", 0.1)]
    # The same line in a depot that doesn't hold the benchmark.
    paper = client.post(
        "/api/portfolio/accounts",
        headers=headers,
        json={"name": "Ideas", "kind": "paper"},
    ).json()["id"]
    assert (
        client.get(
            "/api/portfolio/performance"
            f"?start=2026-01-05&end=2026-01-09&depot_id={paper}"
        ).json()["benchmark"]
        == performance_["benchmark"]
    )
    # Comparing with a security does not allow changing its shared symbol.
    resolved = db_session.get(Instrument, instruments[_OTHER_ISIN])
    resolved.symbol_status, resolved.yahoo_symbol = "resolved", "EXS1.DE"
    db_session.commit()
    assert (
        client.post(
            "/api/portfolio/instruments",
            headers=headers,
            json={"isin": _OTHER_ISIN, "yahoo_symbol": "OTHER.DE"},
        ).status_code
        == 403
    )
    # Nor through an own price, which would count as using it.
    assert (
        client.put(
            f"/api/portfolio/instruments/{instruments[_OTHER_ISIN]}/manual-prices",
            headers=headers,
            json={"price_date": "2026-01-09", "price_micros": 1_000_000},
        ).status_code
        == 404
    )

    assert put({"benchmark_isin": None}).json()["benchmark"] is None
    assert client.get("/api/portfolio/performance").json()["benchmark"] is None


def test_shares_sold_on_their_first_priced_day_stay_out_of_the_returns() -> None:
    held = [("buy", 1, 1, -10_000)]
    # Security 2, unpriced until day 2, is sold that day below its first price.
    sold, gain = _ttwror_case(
        [held + [("buy", 2, 1, -10_000)], [], [("sell", 2, 1, 9_800)]],
        {1: [100, 100, 100], 2: [None, None, 100]},
    )
    assert (sold, gain) == (0.0, -200)
    # Bought and sold that day: the trade counts as usual.
    same_day, _ = _ttwror_case(
        [held, [], [("buy", 2, 1, -10_000), ("sell", 2, 1, 9_800)]],
        {1: [100, 100, 100], 2: [None, None, 100]},
    )
    assert same_day == pytest.approx((100 + 9_800 / 100) / (100 + 100) - 1)


def _split_booking(txn_id: int, account_id: int, day: date) -> PortfolioTransaction:
    return _no_cash(
        id=txn_id,
        account_id=account_id,
        kind="split",
        occurred_on=day,
        split_numerator=2,
        split_denominator=1,
    )


def test_one_split_booked_by_two_depots_on_different_days_counts_once() -> None:
    june = date(2026, 6, 1)
    bookings = [_split_booking(1, 1, june), _split_booking(2, 2, june)]
    bookings[1].occurred_on += timedelta(days=1)
    ledger = Ledger(bookings, {})
    assert ledger.units(1, june + timedelta(days=5)) == 2
    # The same ratio again months later is another split.
    ledger = Ledger([*bookings, _split_booking(3, 1, june + timedelta(days=200))], {})
    assert ledger.units(1, june + timedelta(days=300)) == 4


def _late_split(
    booked: dict[int, int | None], market: int | None
) -> tuple[Ledger, PriceBook]:
    """Ten shares bought at 100 in each depot of `booked`; a 2:1 split each
    depot books on its day (None: never), and the market on its own when
    given. Closes are 50 from day 2 on."""
    ledger, book = _priced([10**8, 10**8] + [5 * 10**7] * 18, None)
    bought = ledger.transactions[0]
    for account_id, day in booked.items():
        if account_id != 1:
            ledger.transactions.append(
                PortfolioTransaction(
                    id=10 + account_id,
                    account_id=account_id,
                    kind="buy",
                    occurred_on=_START,
                    instrument_id=1,
                    instrument=bought.instrument,
                    quantity_e8=bought.quantity_e8,
                    price_micros=bought.price_micros,
                    gross_cents=bought.gross_cents,
                    fee_cents=0,
                    tax_cents=0,
                    net_cents=bought.net_cents,
                )
            )
        if day is not None:
            ledger.transactions.append(
                _split_booking(
                    20 + account_id, account_id, _START + timedelta(days=day)
                )
            )
    if market is not None:
        ledger.market_splits = {1: [(_START + timedelta(days=market), Fraction(2))]}
    return ledger, book


@pytest.mark.parametrize(
    ("booked", "market"),
    [
        pytest.param({1: 2, 2: 4}, None, id="second-depot-later"),
        pytest.param({1: 3, 2: 4}, 2, id="both-after-the-market"),
        pytest.param({1: 3}, 2, id="a-day-after-the-market"),
        pytest.param({1: 1}, 2, id="a-day-before-the-market"),
        pytest.param({1: 14}, 2, id="two-weeks-after-the-market"),
    ],
)
def test_a_split_booked_off_the_market_day_keeps_the_value(booked, market) -> None:
    ledger, book = _late_split(booked, market)
    result = performance(ledger, book, None, _START + timedelta(days=19))
    assert {point.value_cents for point in result.points} == {100_000 * len(booked)}
    assert {point.ttwror for point in result.points} == {0.0}
    # Never below its peak.
    assert result.max_drawdown is None
    [held] = holdings(ledger, book, _START + timedelta(days=19)).holdings
    assert (held.value_cents, held.price.price_micros, held.pending_split) == (
        100_000 * len(booked),
        5 * 10**7,
        None,
    )


@pytest.mark.parametrize("older", [-700, 0], ids=["years-before", "on-the-buy-day"])
def test_an_early_booking_belongs_to_the_next_split_not_an_older_one(older) -> None:
    # Booked the day before the market's split; Yahoo also reports a split of
    # the same ratio from before the shares were held.
    ledger, book = _late_split({1: 1}, 2)
    ledger.market_splits[1].insert(0, (_START + timedelta(days=older), Fraction(2)))
    result = performance(ledger, book, None, _START + timedelta(days=19))
    assert {point.value_cents for point in result.points} == {100_000}
    [held] = holdings(ledger, book, _START + timedelta(days=19)).holdings
    assert held.pending_split is None


def test_the_split_warning_names_only_the_depots_without_a_booking() -> None:
    # Depot 1 books the split the day before the market, depot 2 never.
    ledger, book = _late_split({1: 1, 2: None}, 2)
    [held] = holdings(ledger, book, _START + timedelta(days=5)).holdings
    assert held.pending_split is not None
    assert held.pending_split.account_ids == [2]


def test_a_transfer_while_a_depot_lags_the_market_split_is_refused(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    depot, other = (
        client.post(
            "/api/portfolio/accounts", headers=headers, json={"name": name}
        ).json()["id"]
        for name in ("Main", "Second")
    )

    def post(body: dict):
        return client.post("/api/portfolio/transactions", headers=headers, json=body)

    buy = _booking(
        depot,
        "buy",
        "2026-01-05",
        isin=_ISIN,
        quantity_e8=10 * 10**8,
        price_micros=100_000_000,
        gross_cents=100_000,
        net_cents=-100_000,
    )
    assert post(buy).status_code == 200
    # The market splits 2:1 on Monday; the depot books it on Wednesday.
    instrument_id = db_session.scalar(
        select(Instrument.id).where(Instrument.isin == _ISIN)
    )
    db_session.add_all(
        [
            InstrumentSplit(
                instrument_id=instrument_id,
                split_on=date(2026, 1, 12),
                numerator=2,
                denominator=1,
            ),
            PriceDaily(
                instrument_id=instrument_id,
                trade_date=date(2026, 1, 12),
                close_micros=50_000_000,
            ),
        ]
    )
    db_session.commit()
    split = _booking(
        depot, "split", "2026-01-14", isin=_ISIN, split_numerator=2, split_denominator=1
    )
    assert post(split).status_code == 200

    def price_on(**params) -> int:
        response = client.get(
            "/api/portfolio/price-on",
            params={"isin": _ISIN, "on": "2026-01-13"} | params,
        )
        return response.json()["price"]["price_micros"]

    # On Tuesday the depot still counts old shares; the market new ones.
    assert price_on(depot_id=depot) == 100_000_000
    assert price_on() == 50_000_000
    assert price_on(depot_id=other) == 50_000_000

    moved = {"isin": _ISIN, "quantity_e8": 10 * 10**8}
    refused = post(_booking(depot, "transfer_out", "2026-01-13", **moved))
    assert refused.status_code == 422
    assert "on 2026-01-14" in refused.json()["detail"]
    # From the depot's booking on, both count new shares.
    moved |= {"quantity_e8": 20 * 10**8}
    assert (
        post(_booking(depot, "transfer_out", "2026-01-14", **moved)).status_code == 200
    )
    arrived = moved | {
        "carried_cost_cents": 100_000,
        "carried_acquired_on": "2026-01-05",
    }
    assert (
        post(_booking(other, "transfer_in", "2026-01-14", **arrived)).status_code == 200
    )


def test_a_depots_price_prefill_matches_its_split_bookings_as_holdings_do(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]

    def post(body: dict):
        return client.post("/api/portfolio/transactions", headers=headers, json=body)

    # Bought after a 2:1 split in January.
    buy = _booking(
        depot,
        "buy",
        "2026-02-02",
        isin=_ISIN,
        quantity_e8=10 * 10**8,
        price_micros=100_000_000,
        gross_cents=100_000,
        net_cents=-100_000,
    )
    assert post(buy).status_code == 200
    instrument_id = db_session.scalar(
        select(Instrument.id).where(Instrument.isin == _ISIN)
    )
    db_session.add_all(
        [
            InstrumentSplit(
                instrument_id=instrument_id,
                split_on=date(2026, 1, 12),
                numerator=2,
                denominator=1,
            ),
            PriceDaily(
                instrument_id=instrument_id,
                trade_date=date(2026, 11, 6),
                close_micros=100_000_000,
            ),
        ]
    )
    db_session.commit()
    # Another 2:1 split, booked before Yahoo reports it.
    split = _booking(
        depot, "split", "2026-11-09", isin=_ISIN, split_numerator=2, split_denominator=1
    )
    assert post(split).status_code == 200
    for params in ({"depot_id": depot}, {}):
        price = client.get(
            "/api/portfolio/price-on",
            params={"isin": _ISIN, "on": "2026-11-10"} | params,
        ).json()["price"]
        assert price["price_micros"] == 50_000_000


def test_a_split_conflict_found_later_blocks_only_its_own_bookings(
    api_client: TestClient, csrf_headers: dict[str, str], db_session, monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    monkeypatch.setattr(portfolio_routes, "new_client", FakeMarket().client)
    depot, other = (
        client.post(
            "/api/portfolio/accounts", headers=headers, json={"name": name}
        ).json()["id"]
        for name in ("Main", "Second")
    )

    def post(body: dict):
        return client.post("/api/portfolio/transactions", headers=headers, json=body)

    buy = _booking(
        depot,
        "buy",
        "2026-01-05",
        isin=_ISIN,
        quantity_e8=10 * 10**8,
        price_micros=100_000_000,
        gross_cents=100_000,
        net_cents=-100_000,
    )
    moved = {"isin": _ISIN, "quantity_e8": 5 * 10**8}
    transfer = _booking(depot, "transfer_out", "2026-01-13", **moved)
    split = _booking(
        depot, "split", "2026-01-14", isin=_ISIN, split_numerator=2, split_denominator=1
    )
    stored = [post(body) for body in (buy, transfer, split)]
    assert [response.status_code for response in stored] == [200, 200, 200]
    arrived = moved | {
        "carried_cost_cents": 50_000,
        "carried_acquired_on": "2026-01-05",
    }
    assert (
        post(_booking(other, "transfer_in", "2026-01-13", **arrived)).status_code == 200
    )
    # Yahoo then reports the split on Monday: Tuesday's transfer falls in the
    # depot's gap.
    instrument_id = db_session.scalar(
        select(Instrument.id).where(Instrument.isin == _ISIN)
    )
    db_session.add(
        InstrumentSplit(
            instrument_id=instrument_id,
            split_on=date(2026, 1, 12),
            numerator=2,
            denominator=1,
        )
    )
    db_session.commit()
    fee = _booking(depot, "fee", "2026-01-20", fee_cents=500, net_cents=-500)
    assert post(fee).status_code == 200
    edited = client.put(
        f"/api/portfolio/transactions/{stored[1].json()['id']}",
        headers=headers,
        json=transfer | {"note": "Moved"},
    )
    assert edited.status_code == 422


def test_intraday_values_shares_of_a_split_booked_later_in_their_units(
    monkeypatch,
) -> None:
    # Market and the first depot on Monday, the second depot on Wednesday.
    ledger, book = _late_split({1: 2, 2: 4}, 2)
    instrument = ledger.instruments[1]
    instrument.symbol_status, instrument.yahoo_symbol = "resolved", "AAA.DE"
    monday = _START + timedelta(days=2)
    monkeypatch.setattr(
        market_data,
        "intraday_series",
        lambda symbols, range_: {
            symbol: [
                (datetime.combine(day, time(9), UTC), 5 * 10**7)
                for day in (monday, monday + timedelta(days=1))
            ]
            for symbol in symbols
        },
    )
    result = intraday(ledger, book, monday + timedelta(days=1), "5d")
    assert result.previous_close_value_cents == 200_000
    assert [point.value_cents for point in result.points] == [200_000, 200_000]


def test_a_price_after_a_split_the_broker_books_later_stays_as_traded() -> None:
    # The market splits on day 2, the broker books it on day 3.
    ledger, _ = _late_split({1: 3}, 2)
    split_on = _START + timedelta(days=2)
    assert price_in_units(
        ledger, 1, 5 * 10**7, split_on, split_on + timedelta(days=1)
    ) == Decimal(5 * 10**7)
    assert price_in_units(
        ledger, 1, 10**8, split_on - timedelta(days=1), split_on
    ) == Decimal(5 * 10**7)
