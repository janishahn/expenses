from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st

from expenses.db.models import PortfolioTransaction
from expenses.services.portfolio.ledger import LedgerError, replay_depot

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


def test_ledger_edits_never_leave_a_depot_short(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    client, headers = api_client, csrf_headers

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
    assert (
        client.put(
            "/api/portfolio/preferences",
            headers=headers,
            json={"expenses_enabled": False, "portfolio_enabled": False},
        ).status_code
        == 422
    )
