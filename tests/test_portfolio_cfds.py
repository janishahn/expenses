from datetime import date, timedelta

from fastapi.testclient import TestClient
from test_market_data import FakeMarket

from expenses.api import portfolio_cfd_routes
from expenses.db.models import MarketSeries, PortfolioCfd, PortfolioCfdFee
from expenses.recurrence.engine import local_today
from expenses.services.portfolio.analytics import Ledger, holdings, performance
from expenses.services.portfolio.cfds import CfdBook, Cfds
from expenses.services.portfolio.valuation import PriceBook

_USD = MarketSeries(id=1, symbol="MSFT", currency="USD")
_HKD = MarketSeries(id=2, symbol="0300.HK", currency="HKD")


def _cfd(series: MarketSeries, **fields) -> PortfolioCfd:
    values = {
        "id": 1,
        "account_id": 1,
        "direction": "long",
        "margin_currency": "USD",
        "closed_on": None,
        "close_price_micros": None,
    } | fields
    return PortfolioCfd(series=series, series_id=series.id, **values)


def _closes(*rows: tuple[date, float]) -> list[tuple[date, int]]:
    return [(day, round(price * 10**6)) for day, price in rows]


def test_a_cfd_is_its_margin_plus_its_result_each_at_the_days_rate() -> None:
    # Short 100 units of an HKD underlying on a USD margin, as eToro holds them.
    cfd = _cfd(
        _HKD,
        direction="short",
        units_e8=100 * 10**8,
        open_price_micros=50 * 10**6,
        opened_on=date(2026, 3, 2),
        margin_cents=1_000_00,
    )
    book = CfdBook(
        {
            "0300.HK": _closes((date(2026, 3, 2), 50), (date(2026, 3, 3), 40)),
            "USDEUR=X": _closes((date(2026, 3, 2), 0.9)),
            "HKDEUR=X": _closes((date(2026, 3, 2), 0.12)),
        }
    )
    cfds = Cfds([cfd], [], book)
    # 1,000 USD at 0.90 plus 100 × HK$10 at 0.12: the short gains as the price falls.
    assert cfds.value_cents(cfd, date(2026, 3, 3)) == 1_020_00
    out = cfds.out(cfd, date(2026, 3, 3))
    assert (out.margin_eur_cents, out.gain_cents, out.exposure_cents) == (
        900_00,
        120_00,
        480_00,
    )
    # HK$5,000 opened at 0.12 is 600 EUR over a 900 EUR margin.
    assert out.leverage == 0.67
    # No rate on or before a day: unvalued, never at a guessed rate.
    assert cfds.value_cents(cfd, date(2026, 3, 1)) is None


def test_a_cfd_pays_in_its_margin_and_out_its_value_at_the_close() -> None:
    cfd = _cfd(
        _USD,
        units_e8=10 * 10**8,
        open_price_micros=200 * 10**6,
        opened_on=date(2026, 3, 2),
        margin_cents=1_000_00,
        closed_on=date(2026, 3, 4),
        close_price_micros=220 * 10**6,
    )
    fee = PortfolioCfdFee(
        id=1, account_id=1, series=_USD, charged_on=date(2026, 3, 3), amount_cents=500
    )
    book = CfdBook(
        {
            "MSFT": _closes((date(2026, 3, 2), 200), (date(2026, 3, 3), 210)),
            "USDEUR=X": _closes((date(2026, 3, 2), 0.9), (date(2026, 3, 3), 0.8)),
        }
    )
    ledger = Ledger([], {}, cfds=Cfds([cfd], [fee], book))
    prices = PriceBook({})
    open_ = holdings(ledger, prices, date(2026, 3, 3))
    # 1,000 USD and 10 × $10 at 0.80, less the 5 EUR fee.
    assert (open_.value_cents, open_.cost_cents, open_.cfd_fees_cents) == (
        875_00,
        900_00,
        500,
    )
    assert holdings(ledger, prices, date(2026, 3, 4)).cfds == []
    result = performance(ledger, prices, None, date(2026, 3, 4))
    assert [point.value_cents for point in result.points] == [900_00, 875_00, -500]
    # Paid in 900 EUR, paid out 1,000 + 10 × $20 at 0.80, less the fee.
    assert result.flow_cents == 900_00 - 960_00
    assert result.gain_cents == result.cfd_gain_cents == 55_00
    assert (result.fees_cents, result.price_gain_cents) == (500, 60_00)


def test_cfds_live_in_paper_depots(
    api_client: TestClient, csrf_headers: dict[str, str], monkeypatch
) -> None:
    client, headers = api_client, csrf_headers
    market = FakeMarket()
    today = local_today()
    days = [today - timedelta(days=n) for n in (12, 11, 10)]
    market.listing(
        "MSFT", dict(zip(days, (400.0, 410.0, 420.0), strict=True)), currency="USD"
    )
    market.listing("USDEUR=X", dict.fromkeys(days, 0.9))
    monkeypatch.setattr(portfolio_cfd_routes, "new_client", market.client)
    real, paper = (
        client.post(
            "/api/portfolio/accounts",
            headers=headers,
            json={"name": name, "kind": kind},
        ).json()["id"]
        for name, kind in (("Bank", "real"), ("eToro", "paper"))
    )
    body = {
        "account_id": paper,
        "symbol": "msft",
        "direction": "long",
        "units_e8": 5 * 10**8,
        "open_price_micros": 400 * 10**6,
        "opened_on": days[0].isoformat(),
        "margin_cents": 1_000_00,
        "margin_currency": "USD",
    }
    rejected = client.post(
        "/api/portfolio/cfds", headers=headers, json=body | {"account_id": real}
    )
    assert rejected.status_code == 422
    created = client.post("/api/portfolio/cfds", headers=headers, json=body).json()
    # 1,000 USD and 5 × $20 at 0.90; twice the margin's worth at opening.
    assert (created["series"]["currency"], created["value_cents"]) == ("USD", 990_00)
    assert created["leverage"] == 2.0

    held = client.get(f"/api/portfolio/holdings?depot_id={paper}").json()
    assert (held["value_cents"], [cfd["id"] for cfd in held["cfds"]]) == (
        990_00,
        [created["id"]],
    )
    # Never in the real depots' totals.
    assert client.get("/api/portfolio/holdings").json()["value_cents"] == 0
    assert (
        client.put(
            f"/api/portfolio/accounts/{paper}",
            headers=headers,
            json={"name": "eToro", "kind": "real"},
        ).status_code
        == 422
    )

    fee = {"account_id": paper, "charged_on": days[1].isoformat(), "amount_cents": 250}
    assert (
        client.post(
            "/api/portfolio/cfd-fees", headers=headers, json=fee | {"symbol": "BA"}
        ).status_code
        == 422
    )
    client.post(
        "/api/portfolio/cfd-fees", headers=headers, json=fee | {"symbol": "MSFT"}
    )
    closed = client.put(
        f"/api/portfolio/cfds/{created['id']}",
        headers=headers,
        json=body
        | {"closed_on": days[2].isoformat(), "close_price_micros": 430 * 10**6},
    ).json()
    assert closed["value_cents"] == 900_00 + 135_00
    listed = client.get(f"/api/portfolio/accounts/{paper}/cfds").json()
    assert [cfd["closed_on"] for cfd in listed["cfds"]] == [days[2].isoformat()]
    assert [fee["amount_cents"] for fee in listed["fees"]] == [250]
    held = client.get(f"/api/portfolio/holdings?depot_id={paper}").json()
    assert (held["cfds"], held["value_cents"]) == ([], -250)

    client.delete(f"/api/portfolio/cfds/{created['id']}", headers=headers)
    assert client.get(f"/api/portfolio/accounts/{paper}/cfds").json()["cfds"] == []
