"""Offline market data for browser tests and ui-shots only.

Loaded in the server process, never in production. `install()` replaces the
market-data clients with an in-process fake of OpenFIGI, Yahoo and Parqet that
knows the invented securities of the mock seed (`expenses.cli.mock_db`):

- Each ISIN in `DEMO_SECURITIES` resolves through its OpenFIGI ticker to
  `<ticker>.DE` in EUR, with weekday closes for the last three years through
  the last weekday before today. HALRB.DE split 4:1 on `demo_split_on`.
  BRENW.DE last traded 30 days ago, so a new booking of it stays unresolved.
  MERWE has a logo.
- Any other ISIN has no listing and resolves to unresolved at once.
- Consorsbank's market data knows no WKN.
- Spark knows no symbol, as outside trading hours, so values come from closes.

A request to anything else fails loudly.

Install it after tests/e2e_ai_provider.py: importing the app reads the
settings, which need the AI stub's URL by then.
"""

import json
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx

from expenses.api import portfolio_cfd_routes, portfolio_routes
from expenses.cli import mock_db
from expenses.services import main as services_main
from expenses.services import market_data

_BERLIN = ZoneInfo("Europe/Berlin")
_HISTORY = timedelta(days=3 * 365)
_BY_ISIN = {security.isin: security for security in mock_db.DEMO_SECURITIES}
_BY_SYMBOL = {security.symbol: security for security in mock_db.DEMO_SECURITIES}


def client(*, pace_secs: float = 0.0, timeout: float = 10.0) -> httpx.Client:
    """Stands in for `expenses.infra.market_data.new_client`; never waits."""
    return httpx.Client(transport=httpx.MockTransport(_handle))


def install() -> None:
    market_data.new_client = client
    portfolio_routes.new_client = client
    portfolio_cfd_routes.new_client = client


def _handle(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "api.openfigi.com" and path == "/v3/mapping":
        return httpx.Response(
            200, json=[_figi(job) for job in json.loads(request.content)]
        )
    if host == "assets.parqet.com" and path.startswith("/logos/isin/"):
        security = _BY_ISIN.get(path.removeprefix("/logos/isin/"))
        if security is None or not security.logo:
            return httpx.Response(404)
        return httpx.Response(200, content=mock_db.demo_logo_png())
    if host == "www.consorsbank.de":
        # Knows no WKN, so holdings rows take their ISIN from statements or the user.
        return httpx.Response(
            200, json=[{"BasicV1": {"ID": {"ISIN": None, "WKN": None}}}]
        )
    if host == "query1.finance.yahoo.com":
        if path == "/v1/finance/search":
            return httpx.Response(200, json={"quotes": []})
        if path == "/v8/finance/spark":
            return httpx.Response(404, json={})
        if path.startswith("/v8/finance/chart/"):
            return _chart(unquote(path.removeprefix("/v8/finance/chart/")), request)
    raise RuntimeError(f"The offline market has no answer for {request.url}")


def _figi(job: dict[str, str]) -> dict:
    security = _BY_ISIN.get(job["idValue"])
    if security is None:
        return {"warning": "No identifier found."}
    listing = {
        "ticker": security.ticker,
        "name": security.name.upper(),
        "securityType": security.figi_type,
    }
    return {"data": [listing]}


def _chart(symbol: str, request: httpx.Request) -> httpx.Response:
    security = _BY_SYMBOL.get(symbol)
    if security is None:
        return httpx.Response(404, json={"chart": {"result": None}})
    today = services_main.local_today()
    last = mock_db.demo_last_close(security, today)
    first = _day(request.url.params["period1"])
    after = _day(request.url.params["period2"])
    days = mock_db.demo_trading_days(
        max(first, today - _HISTORY), min(after - timedelta(days=1), last)
    )
    split_on = mock_db.demo_split_on(today)
    splits = (
        {str(_ts(split_on)): {"date": _ts(split_on), "numerator": 4, "denominator": 1}}
        if security.split and first <= split_on < after
        else {}
    )
    result = {
        "meta": {
            "currency": "EUR",
            "exchangeTimezoneName": "Europe/Berlin",
            "dataGranularity": "1d",
            "regularMarketTime": _ts(last, time(17, 35)),
            "instrumentType": security.yahoo_type,
            "longName": security.name,
        },
        "timestamp": [_ts(day) for day in days],
        "events": {"splits": splits},
        "indicators": {
            "quote": [
                {"close": [float(mock_db.demo_close(security, day)) for day in days]}
            ]
        },
    }
    return httpx.Response(200, json={"chart": {"result": [result], "error": None}})


def _day(unix: str) -> date:
    return datetime.fromtimestamp(int(unix), timezone.utc).date()


def _ts(day: date, at: time = time(9)) -> int:
    return int(datetime.combine(day, at, _BERLIN).timestamp())
