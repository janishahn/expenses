"""Market data with an in-process fake of Yahoo and OpenFIGI; all listings are invented."""

import json
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from expenses.api import portfolio_routes
from expenses.db.models import (
    Instrument,
    InstrumentSplit,
    PortfolioAccount,
    PortfolioPreference,
    PortfolioTransaction,
    PriceDaily,
    User,
)
from expenses.db.session import Base
from expenses.infra import market_data as market_infra
from expenses.infra.market_data import MarketDataError
from expenses.services import market_data
from expenses.services.market_data import IntradayQuote, SymbolValidationError

BERLIN = ZoneInfo("Europe/Berlin")
ISIN = "XX0000000001"


def _at(day: date, hour: int = 9, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), BERLIN)


def _ts(moment: datetime) -> int:
    return int(moment.timestamp())


class FakeMarket:
    """Yahoo's chart, spark and search endpoints, OpenFIGI's mapping,
    Parqet's logos and Consorsbank's market data by WKN."""

    def __init__(self) -> None:
        self.listings: dict[str, dict[str, Any]] = {}
        self.logos: dict[str, bytes] = {}
        self.spark: dict[str, dict[str, Any]] = {}
        self.figi: dict[str, list[dict[str, str]]] = {}
        self.search: dict[str, list[str]] = {}
        # WKN → (ISIN, name)
        self.wkns: dict[str, tuple[str, str]] = {}
        self.yahoo_down = False
        self.requests: list[httpx.Request] = []

    def listing(
        self,
        symbol: str,
        bars: dict[date, float | None],
        *,
        currency: str = "EUR",
        last_trade: datetime | None = None,
        splits: dict[date, tuple[float, float]] | None = None,
        instrument_type: str = "ETF",
    ) -> None:
        """Bars are closes as Yahoo reports them: adjusted for all later splits."""
        self.listings[symbol] = {
            "bars": bars,
            "currency": currency,
            "last_trade": last_trade or _at(max(bars), 17, 35),
            "splits": splits or {},
            "instrument_type": instrument_type,
        }

    def client(self, **_options: float) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handle))

    def chart_requests(self, symbol: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(f"/chart/{symbol}")]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, params = request.url.path, request.url.params
        if self.yahoo_down and request.url.host != "api.openfigi.com":
            return httpx.Response(503)
        if request.url.host == "www.consorsbank.de":
            isin, name = self.wkns.get(params["id"], (None, None))
            ids = {"ISIN": isin, "WKN": params["id"] if isin else None}
            return httpx.Response(
                200, json=[{"BasicV1": {"ID": ids, "NAME_SECURITY": name}}]
            )
        if request.url.host == "assets.parqet.com":
            logo = self.logos.get(path.removeprefix("/logos/isin/"))
            return (
                httpx.Response(404)
                if logo is None
                else httpx.Response(200, content=logo)
            )
        if request.url.host == "api.openfigi.com":
            return httpx.Response(
                200,
                json=[
                    {"data": self.figi[job["idValue"]]}
                    if job["idValue"] in self.figi
                    else {"warning": "No identifier found."}
                    for job in json.loads(request.content)
                ],
            )
        if path == "/v1/finance/search":
            symbols = self.search.get(params["q"], [])
            return httpx.Response(
                200, json={"quotes": [{"symbol": s} for s in symbols]}
            )
        if path == "/v8/finance/spark":
            found = {
                s: self.spark[s]
                for s in params["symbols"].split(",")
                if s in self.spark
            }
            return httpx.Response(200 if found else 404, json=found)
        symbol = unquote(path.removeprefix("/v8/finance/chart/"))
        listing = self.listings.get(symbol)
        if listing is None:
            return httpx.Response(404, json={"chart": {"result": None}})
        start, end = int(params["period1"]), int(params["period2"])
        days = [d for d in sorted(listing["bars"]) if start <= _ts(_at(d)) < end]
        splits = {
            str(_ts(_at(day))): {
                "date": _ts(_at(day)),
                "numerator": n,
                "denominator": d,
            }
            for day, (n, d) in listing["splits"].items()
            if start <= _ts(_at(day)) < end
        }
        meta = {
            "currency": listing["currency"],
            "exchangeTimezoneName": "Europe/Berlin",
            "dataGranularity": "1d",
            "regularMarketTime": _ts(listing["last_trade"]),
            "instrumentType": listing["instrument_type"],
            "longName": f"Example {symbol}",
        }
        result = {
            "meta": meta,
            "timestamp": [_ts(_at(d)) for d in days],
            "events": {"splits": splits},
            "indicators": {"quote": [{"close": [listing["bars"][d] for d in days]}]},
        }
        return httpx.Response(200, json={"chart": {"result": [result], "error": None}})


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock(_at(date(2026, 12, 3), 12))  # a Thursday
    monkeypatch.setattr(market_data, "_now", lambda: clock.now)
    return clock


@pytest.fixture
def market() -> FakeMarket:
    return FakeMarket()


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture(autouse=True)
def _empty_intraday_cache():
    market_data._intraday.clear()
    market_data._intraday_fetched.clear()
    market_data._intraday_requested.clear()


def _user(
    db: Session, name: str = "alice", *, enabled: bool = True
) -> PortfolioAccount:
    user = User(username=name, password_hash="x")
    db.add(user)
    db.flush()
    db.add(PortfolioPreference(user_id=user.id, portfolio_enabled=enabled))
    account = PortfolioAccount(user_id=user.id, name="Depot")
    db.add(account)
    db.flush()
    return account


def _instrument(db: Session, isin: str = ISIN, **fields: Any) -> Instrument:
    instrument = Instrument(isin=isin, **fields)
    db.add(instrument)
    db.flush()
    return instrument


def _trade(
    db: Session,
    account: PortfolioAccount,
    instrument: Instrument,
    on: date,
    *,
    kind: str = "buy",
    shares: int = 10,
    price: str = "100",
) -> None:
    price_micros = int(float(price) * 1_000_000)
    db.add(
        PortfolioTransaction(
            user_id=account.user_id,
            account_id=account.id,
            kind=kind,
            occurred_on=on,
            instrument_id=instrument.id,
            quantity_e8=shares * 100_000_000,
            price_micros=price_micros,
            net_cents=0,
            created_at=datetime(2026, 1, 1),
        )
    )
    db.flush()


def _splits(db: Session, instrument: Instrument) -> list[tuple[date, int, int]]:
    return [
        tuple(row)
        for row in db.execute(
            select(
                InstrumentSplit.split_on,
                InstrumentSplit.numerator,
                InstrumentSplit.denominator,
            ).where(InstrumentSplit.instrument_id == instrument.id)
        )
    ]


def _closes(db: Session, instrument: Instrument) -> dict[date, int]:
    return dict(
        db.execute(
            select(PriceDaily.trade_date, PriceDaily.close_micros).where(
                PriceDaily.instrument_id == instrument.id
            )
        ).all()
    )


def test_backfill_stores_unadjusted_closes_of_finished_days(engine, market, clock):
    # A 4:1 split on 2026-11-25: Yahoo reports earlier closes divided by 4.
    market.listing(
        "AAA.DE",
        {
            date(2025, 12, 31): 25.0,  # before the backfill window
            date(2026, 11, 20): 25.1200008392334,  # float32 of 25.12
            date(2026, 11, 23): None,
            date(2026, 11, 24): 26.3799991607666,
            date(2026, 11, 25): 104.0,
            date(2026, 12, 2): 103.27999877929688,
            date(2026, 12, 3): 103.5,  # today, still trading at noon
        },
        splits={date(2026, 11, 25): (4.0, 1.0)},
    )
    with Session(engine) as db, market.client() as client:
        account = _user(db)
        instrument = _instrument(db, yahoo_symbol="AAA.DE", symbol_status="resolved")
        _trade(db, account, instrument, date(2026, 11, 24))

        market_data.backfill_prices(db, instrument, client=client)

        assert _closes(db, instrument) == {
            date(2026, 11, 20): 100_480_000,
            date(2026, 11, 24): 105_520_000,
            date(2026, 11, 25): 104_000_000,
            date(2026, 12, 2): 103_280_000,
        }
        assert instrument.prices_synced_through == date(2026, 12, 2)
        assert _splits(db, instrument) == [(date(2026, 11, 25), 4, 1)]

        clock.now = _at(date(2026, 12, 3), 18)  # Xetra's close is final
        market_data.backfill_prices(db, instrument, client=client)

        assert _closes(db, instrument)[date(2026, 12, 3)] == 103_500_000
        assert instrument.prices_synced_through == date(2026, 12, 3)
        db.commit()

        # A later sync fetches only recent days, without the split.
        clock.now = _at(date(2026, 12, 10), 18)
        market_data.run_market_daily_sync(engine, client=client)
        assert _splits(db, instrument) == [(date(2026, 11, 25), 4, 1)]


def test_backfill_keeps_a_split_after_the_window_start_before_the_first_buy(
    engine, market, clock
):
    market.listing(
        "AAA.DE",
        {date(2026, 1, 2): 50.0, date(2026, 7, 10): 52.0},
        splits={date(2026, 6, 15): (2.0, 1.0)},
    )
    clock.now = _at(date(2026, 12, 3), 18)
    with Session(engine) as db, market.client() as client:
        account = _user(db)
        instrument = _instrument(db, yahoo_symbol="AAA.DE", symbol_status="resolved")
        _trade(db, account, instrument, date(2026, 7, 10))

        market_data.backfill_prices(db, instrument, client=client)

        # January's close is stored as traded, before the split.
        assert _closes(db, instrument)[date(2026, 1, 2)] == 100_000_000
        assert _splits(db, instrument) == [(date(2026, 6, 15), 2, 1)]


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        pytest.param(
            {"figi": [("AAA", "ETP")], "listings": {"AAA.DE": {}}},
            ("resolved", "AAA.DE", "Example AAA.DE", "etf"),
            id="openfigi-ticker-on-xetra",
        ),
        pytest.param(
            {
                "figi": [("BBB", "ETP")],
                "listings": {
                    "BBB.DE": {"currency": "GBP"},
                    "BBB.SG": {},
                    "BBB.PA": {"instrument_type": "EQUITY"},
                },
                "search": ["BBB.SG", "BBB.PA"],
            },
            ("resolved", "BBB.PA", "Example BBB.PA", "etc"),
            id="wrong-currency-falls-back-to-preferred-search-result",
        ),
        pytest.param(
            {
                "figi": [("CCC", "Common Stock")],
                "listings": {"CCC.DE": {"last_trade": _at(date(2026, 11, 25), 17)}},
            },
            ("unresolved", None, "CCC LISTING", "stock"),
            id="no-recent-trade-and-no-search-result",
        ),
        pytest.param(
            {
                # The latest buy was at 50.00 before a 2:1 split.
                "buy": (date(2026, 11, 20), "50"),
                "figi": [("DDD", "Open-End Fund")],
                "listings": {
                    "DDD.DE": {
                        "bars": {date(2026, 11, 20): 100.0, date(2026, 12, 2): 100.0}
                    },
                    "DDD.F": {
                        "bars": {date(2026, 11, 19): 25.5, date(2026, 12, 2): 26.0},
                        "splits": {date(2026, 11, 30): (2.0, 1.0)},
                    },
                },
                "search": ["DDD.F"],
            },
            ("resolved", "DDD.F", "Example DDD.F", "fund"),
            id="close-on-latest-buy-date-within-25-percent",
        ),
        pytest.param(
            {"figi": [], "listings": {}},
            ("unresolved", None, None, None),
            id="unknown-everywhere",
        ),
    ],
)
def test_resolution_chain(engine, market, clock, setup, expected):
    market.figi[ISIN] = [
        {"ticker": ticker, "name": f"{ticker} LISTING", "securityType": kind}
        for ticker, kind in setup["figi"]
    ]
    for symbol, options in setup["listings"].items():
        market.listing(
            symbol,
            options.get("bars", {date(2026, 12, 2): 50.0}),
            **{key: value for key, value in options.items() if key != "bars"},
        )
    market.search[ISIN] = setup.get("search", [])
    with Session(engine) as db, market.client() as client:
        instrument = _instrument(db)
        if "buy" in setup:
            on, price = setup["buy"]
            _trade(db, _user(db), instrument, on, price=price)

        market_data.resolve_instrument(db, instrument, client=client)

        assert (
            instrument.symbol_status,
            instrument.yahoo_symbol,
            instrument.name,
            instrument.kind,
        ) == expected
        assert instrument.symbol_checked_at is not None


def test_resolution_leaves_instrument_pending_when_yahoo_is_down(
    engine, market, clock, monkeypatch
):
    monkeypatch.setattr(
        market_infra._send_with_retries.retry, "sleep", lambda _seconds: None
    )
    market.figi[ISIN] = [{"ticker": "AAA", "securityType": "ETP"}]
    with Session(engine) as db, market.client() as client:
        instrument = _instrument(db)
        market.yahoo_down = True

        with pytest.raises(MarketDataError):
            market_data.resolve_instrument(db, instrument, client=client)

        assert (instrument.symbol_status, instrument.yahoo_symbol) == ("pending", None)


def test_set_instrument_symbol_validates_then_replaces_history(engine, market, clock):
    market.listing("NEW.PA", {date(2026, 12, 2): 100.0}, currency="USD")
    market.listing("NEW.F", {date(2026, 11, 30): 99.0, date(2026, 12, 2): 101.0})
    with Session(engine) as db, market.client() as client:
        instrument = _instrument(db, yahoo_symbol="OLD.DE", symbol_status="resolved")
        alice = _user(db)
        _trade(db, alice, instrument, date(2026, 11, 30), price="98")
        # Another user's later buy is neither checked nor revealed.
        _trade(db, _user(db, "bob"), instrument, date(2026, 12, 1), price="500")
        old_closes = {date(2026, 11, 28): 1_000_000, date(2026, 11, 30): 1_000_000}
        db.add_all(
            PriceDaily(instrument_id=instrument.id, trade_date=day, close_micros=close)
            for day, close in old_closes.items()
        )

        with pytest.raises(SymbolValidationError, match="USD"):
            market_data.set_instrument_symbol(
                db, instrument, "NEW.PA", user_id=alice.user_id, client=client
            )
        assert instrument.yahoo_symbol == "OLD.DE"
        assert _closes(db, instrument) == old_closes

        market_data.set_instrument_symbol(
            db, instrument, " new.f ", user_id=alice.user_id, client=client
        )

        assert instrument.yahoo_symbol == "NEW.F"
        assert _closes(db, instrument) == {
            date(2026, 11, 30): 99_000_000,
            date(2026, 12, 2): 101_000_000,
        }
        assert instrument.prices_synced_through == date(2026, 12, 2)


def test_daily_sync_catches_up_and_skips_closed_positions(engine, market, clock):
    days = [date(2026, 11, d) for d in (20, 25, 30)] + [
        date(2026, 12, d) for d in (1, 2, 3)
    ]
    market.listing("OPEN.DE", dict.fromkeys(days, 10.0))
    market.listing("SOLD.DE", dict.fromkeys(days, 20.0))
    market.listing("EARLY.DE", {date(2026, 11, d): 30.0 for d in (5, 20, 30)})
    market.listing("NEW.DE", {date(2026, 11, 26): 40.0, date(2026, 12, 3): 41.0})
    market.figi["XX0000000004"] = [{"ticker": "NEW", "securityType": "ETP"}]
    # Yahoo now quotes this resolved listing in another currency.
    market.listing("FLIP.DE", dict.fromkeys(days, 50.0), currency="GBP")
    # Frankfurt trades until 22:00, so its close for today is final later.
    market.listing("LATE.F", dict.fromkeys(days, 60.0))
    with Session(engine, expire_on_commit=False) as db:
        account = _user(db)
        synced = {"symbol_status": "resolved", "prices_synced_through": days[2]}
        open_ = _instrument(db, "XX0000000001", yahoo_symbol="OPEN.DE", **synced)
        sold = _instrument(db, "XX0000000002", yahoo_symbol="SOLD.DE", **synced)
        early = _instrument(db, "XX0000000003", yahoo_symbol="EARLY.DE", **synced)
        new = _instrument(db, "XX0000000004")
        flip = _instrument(db, "XX0000000005", yahoo_symbol="FLIP.DE", **synced)
        late = _instrument(db, "XX0000000006", yahoo_symbol="LATE.F", **synced)
        _trade(db, account, open_, date(2026, 11, 20))
        _trade(db, account, sold, date(2026, 11, 20))
        _trade(db, account, sold, date(2026, 11, 25), kind="sell")
        # An earlier transaction arrives after its prices were synced.
        _trade(db, account, early, date(2026, 11, 10))
        _trade(db, _user(db, "bob"), new, date(2026, 11, 26), price="40")
        _trade(db, account, flip, date(2026, 11, 20))
        _trade(db, account, late, date(2026, 11, 20))
        for instrument in (open_, sold, early, flip, late):
            db.add_all(
                PriceDaily(instrument_id=instrument.id, trade_date=day, close_micros=1)
                for day in days[:3]
            )
        db.commit()

    today = date(2026, 12, 3)
    with market.client() as client:
        clock.now = _at(today, 18, 5)
        market_data.run_market_daily_sync(engine, client=client)
        with Session(engine) as db:
            assert today in _closes(db, open_)
            assert today not in _closes(db, late)

        clock.now = _at(today, 22, 35)
        market_data.run_market_daily_sync(engine, client=client)

    with Session(engine) as db:
        assert _closes(db, late)[today] == 60_000_000
        # The 5-day overlap rewrites late corrections but not older closes.
        assert _closes(db, open_) == {days[0]: 1} | dict.fromkeys(days[1:], 10_000_000)
        assert not market.chart_requests("SOLD.DE")
        assert _closes(db, sold) == dict.fromkeys(days[:3], 1)
        assert _closes(db, early) == {
            date(2026, 11, 5): 30_000_000,
            date(2026, 11, 20): 30_000_000,
            date(2026, 11, 25): 1,
            date(2026, 11, 30): 30_000_000,
        }
        new = db.get(Instrument, new.id)
        assert (new.symbol_status, new.yahoo_symbol) == ("resolved", "NEW.DE")
        assert _closes(db, new) == {
            date(2026, 11, 26): 40_000_000,
            date(2026, 12, 3): 41_000_000,
        }
        assert _closes(db, flip) == dict.fromkeys(days[:3], 1)
        # Each cursor stops at the newest close received.
        synced_through = db.scalars(
            select(Instrument.prices_synced_through).order_by(Instrument.id)
        ).all()
        assert synced_through == [
            date(2026, 12, 3),
            date(2026, 11, 30),
            date(2026, 11, 30),
            date(2026, 12, 3),
            date(2026, 11, 30),
            date(2026, 12, 3),
        ]


def test_intraday_cache_expiry_follows_xetra_hours(market, clock):
    today = date(2026, 12, 3)
    market.spark["AAA.DE"] = {
        "timestamp": [_ts(_at(today, 9)), _ts(_at(today, 9, 15))],
        "close": [10.5, 10.6],
        "previousClose": 10.0,
    }
    for n in range(24):
        market.spark[f"S{n}.DE"] = {"timestamp": [_ts(_at(today))], "close": [1.0]}
    clock.now = _at(today, 9, 30)

    def spark_requests() -> int:
        return sum(r.url.path.endswith("/spark") for r in market.requests)

    with market.client() as client:
        quotes = market_data.intraday_quotes(["AAA.DE"], client=client)
        assert quotes == {
            "AAA.DE": IntradayQuote(
                price_micros=10_600_000,
                price_at=_at(today, 9, 15),
                previous_close_micros=10_000_000,
            )
        }

        # Cached for 15 minutes, then fetched again.
        market.spark["AAA.DE"]["timestamp"].append(_ts(_at(today, 9, 30)))
        market.spark["AAA.DE"]["close"].append(10.7)
        clock.now += timedelta(minutes=14)
        assert (
            market_data.intraday_quotes(["AAA.DE"], client=client)[
                "AAA.DE"
            ].price_micros
            == 10_600_000
        )
        clock.now += timedelta(minutes=1)
        assert (
            market_data.intraday_quotes(["AAA.DE"], client=client)[
                "AAA.DE"
            ].price_micros
            == 10_700_000
        )
        assert spark_requests() == 2

        # A failed fetch serves the previous entry and waits a full TTL.
        market.yahoo_down = True
        clock.now += timedelta(minutes=15)
        assert market_data.intraday_series(["AAA.DE"], "1d", client=client)["AAA.DE"][
            -1
        ] == (_at(today, 9, 30), 10_700_000)
        clock.now += timedelta(minutes=5)
        market_data.intraday_quotes(["AAA.DE"], client=client)
        assert spark_requests() == 3

        # After the close an entry from the session, or a missing one, is
        # fetched once and then stays until the next session.
        market.yahoo_down = False
        clock.now = _at(today, 18, 30)
        assert "AAA.DE" in market_data.intraday_quotes(["AAA.DE"], client=client)
        assert spark_requests() == 4
        clock.now += timedelta(hours=1)
        market_data.intraday_quotes(["AAA.DE"], client=client)
        assert "AAA.DE" in market_data.intraday_series(["AAA.DE"], "5d", client=client)
        assert spark_requests() == 5

        # A session in between makes it stale, even if no one asked during it;
        # a failed fetch is tried again after the TTL.
        market.yahoo_down = True
        clock.now = _at(date(2026, 12, 4), 20)  # Friday evening
        market_data.intraday_series(["AAA.DE"], "5d", client=client)
        assert spark_requests() == 6
        market.yahoo_down = False
        clock.now += timedelta(minutes=15)
        market_data.intraday_series(["AAA.DE"], "5d", client=client)
        assert spark_requests() == 7
        clock.now = _at(date(2026, 12, 5), 12)  # Saturday
        market_data.intraday_series(["AAA.DE"], "5d", client=client)
        assert spark_requests() == 7

        # The next session refreshes it; one request takes at most 20 symbols.
        clock.now = _at(date(2026, 12, 7), 10)  # Monday
        market_data.intraday_series(["AAA.DE"], "5d", client=client)
        assert spark_requests() == 8
        symbols = [f"S{n}.DE" for n in range(24)]
        assert len(market_data.intraday_series(symbols, "5d", client=client)) == 24
        batches = [r.url.params["symbols"].split(",") for r in market.requests[-2:]]
        assert [len(batch) for batch in batches] == [20, 4]


PNG = b"\x89PNG\r\n\x1a\n" + bytes(16)


def test_logos_are_kept_once_found_and_asked_for_monthly(engine, market, clock):
    isins = ["XX0000000011", "XX0000000022", "XX0000000033", "XX0000000044"]
    with Session(engine) as db:
        db.add_all(Instrument(isin=isin, symbol_status="unresolved") for isin in isins)
        db.commit()
    found, missing, not_png, too_big = isins
    market.logos = {found: PNG, not_png: b"GIF89a", too_big: PNG + bytes(64 * 1024)}

    def logo_requests() -> list[str]:
        return [
            r.url.path.removeprefix("/logos/isin/")
            for r in market.requests
            if r.url.host == "assets.parqet.com"
        ]

    with market.client() as client:
        market_data.run_market_daily_sync(engine, client=client)
        with Session(engine) as db:
            stored = {
                i.isin: (i.logo_png, i.has_logo) for i in db.scalars(select(Instrument))
            }
        assert stored == {
            found: (PNG, True),
            missing: (None, False),
            not_png: (None, False),
            too_big: (None, False),
        }

        # A logo is never fetched again; a missing one after 30 days.
        market.logos[missing] = PNG
        clock.now += timedelta(days=29)
        market_data.run_market_daily_sync(engine, client=client)
        assert len(logo_requests()) == 4
        clock.now += timedelta(days=1)
        market_data.run_market_daily_sync(engine, client=client)
        assert sorted(logo_requests()[4:]) == [missing, not_png, too_big]

        # When Parqet can't be reached, the next run asks again.
        with Session(engine) as db:
            db.add(Instrument(isin="XX0000000055", symbol_status="unresolved"))
            db.commit()
        market.yahoo_down = True
        market_data.run_market_daily_sync(engine, client=client)
        market.yahoo_down = False
        market_data.run_market_daily_sync(engine, client=client)
    assert logo_requests()[-2:] == ["XX0000000055", "XX0000000055"]
    with Session(engine) as db:
        assert db.scalar(select(Instrument.has_logo).where(Instrument.isin == missing))
        assert db.scalar(
            select(Instrument.logo_checked_at).where(Instrument.isin == "XX0000000055")
        )


def test_a_booked_security_gets_its_logo_served_by_the_app(
    api_client, csrf_headers, db_session, monkeypatch
):
    market = FakeMarket()
    isin = "DE0007164600"
    market.logos[isin] = PNG
    monkeypatch.setattr(portfolio_routes, "new_client", market.client)
    client, headers = api_client, csrf_headers
    depot = client.post(
        "/api/portfolio/accounts", headers=headers, json={"name": "Main"}
    ).json()["id"]

    def buy(isin: str) -> int:
        booking = client.post(
            "/api/portfolio/transactions",
            headers=headers,
            json={
                "account_id": depot,
                "kind": "buy",
                "occurred_on": "2026-01-05",
                "isin": isin,
                "quantity_e8": 10**8,
                "price_micros": 100_000_000,
                "gross_cents": 10_000,
                "net_cents": -10_000,
            },
        )
        assert booking.status_code == 200, booking.text
        return booking.json()["instrument"]["id"]

    instrument_id = buy(isin)

    # Fetched after the response.
    listed = client.get("/api/portfolio/transactions").json()["transactions"]
    assert listed[0]["instrument"]["has_logo"] is True
    logo = client.get(f"/api/portfolio/instruments/{instrument_id}/logo")
    assert logo.status_code == 200
    assert (logo.content, logo.headers["content-type"]) == (PNG, "image/png")
    assert "immutable" in logo.headers["cache-control"]
    again = client.get(
        f"/api/portfolio/instruments/{instrument_id}/logo",
        headers={"If-None-Match": logo.headers["etag"]},
    )
    assert again.status_code == 304

    # Only securities the user books or prices are visible.
    unbooked = Instrument(isin="US0378331005", symbol_status="unresolved", logo_png=PNG)
    db_session.add(unbooked)
    db_session.commit()
    assert (
        client.get(f"/api/portfolio/instruments/{unbooked.id}/logo").status_code == 404
    )

    # A security without a Yahoo listing gets its logo too.
    unlisted = Instrument(isin="US5949181045", symbol_status="unresolved")
    db_session.add(unlisted)
    db_session.commit()
    market.logos[unlisted.isin] = PNG
    buy(unlisted.isin)
    assert (
        client.get(f"/api/portfolio/instruments/{unlisted.id}/logo").status_code == 200
    )


def test_a_benchmark_is_synced_from_the_users_first_booking(engine, market, clock):
    days = [date(2025, 12, 31)] + [
        date(2026, m, d) for m, d in ((1, 2), (11, 27), (12, 3))
    ]
    market.listing("BENCH.DE", dict.fromkeys(days, 70.0))
    with Session(engine, expire_on_commit=False) as db:
        account = _user(db)
        held = _instrument(db, "XX0000000001", symbol_status="unresolved")
        benchmark = _instrument(db, "XX0000000002", yahoo_symbol="BENCH.DE")
        benchmark.symbol_status = "resolved"
        _trade(db, account, held, date(2026, 11, 25))
        db.get(
            PortfolioPreference, account.user_id
        ).benchmark_instrument_id = benchmark.id
        db.commit()

    with market.client() as client:
        clock.now = _at(date(2026, 12, 3), 18, 5)
        market_data.run_market_daily_sync(engine, client=client)
    with Session(engine) as db:
        # From the start of the first booking's year, as for a booked security.
        assert sorted(_closes(db, benchmark)) == days[1:]
