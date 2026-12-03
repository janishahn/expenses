"""Yahoo Finance's unofficial chart, spark and search endpoints."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Annotated, Literal, TypeVar
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, Field, FiniteFloat, ValidationError

from expenses.infra.market_data import MarketDataError, send

_BASE_URL = "https://query1.finance.yahoo.com"
SPARK_MAX_SYMBOLS = 20
# Yahoo symbols such as EUNL.DE, ^GDAXI or EURUSD=X.
SYMBOL_PATTERN = re.compile(r"[A-Za-z0-9.^=-]{1,32}")

_Timestamp = Annotated[int, Field(ge=0, le=4_102_444_800)]  # through 2100
_Ratio = Annotated[float, Field(gt=0, allow_inf_nan=False)]


@dataclass(frozen=True)
class Split:
    on: date
    numerator: Decimal
    denominator: Decimal

    @property
    def ratio(self) -> str:
        return f"{_plain(self.numerator)}:{_plain(self.denominator)}"


@dataclass(frozen=True)
class DailyChart:
    currency: str | None
    instrument_type: str | None
    name: str | None
    # Time of the listing's last trade, regardless of the requested period.
    market_time: datetime | None
    # Unadjusted closing prices in micros, by trading date in the exchange's zone.
    closes: dict[date, int]
    splits: list[Split]


@dataclass(frozen=True)
class IntradaySeries:
    # (time, price micros); the last point is the latest trade.
    points: list[tuple[datetime, int]]
    previous_close_micros: int | None


class _Meta(BaseModel):
    currency: str | None = None
    exchangeTimezoneName: str
    dataGranularity: str
    regularMarketTime: _Timestamp | None = None
    instrumentType: str | None = None
    longName: str | None = None
    shortName: str | None = None


class _SplitEvent(BaseModel):
    on: _Timestamp = Field(alias="date")
    numerator: _Ratio
    denominator: _Ratio


class _Events(BaseModel):
    splits: dict[str, _SplitEvent] = Field(default_factory=dict)


class _Quote(BaseModel):
    close: list[FiniteFloat | None] = Field(default_factory=list)


class _Indicators(BaseModel):
    quote: list[_Quote] = Field(default_factory=list)


class _ChartResult(BaseModel):
    meta: _Meta
    timestamp: list[_Timestamp] = Field(default_factory=list)
    events: _Events = Field(default_factory=_Events)
    indicators: _Indicators


class _ChartBody(BaseModel):
    result: list[_ChartResult] = Field(min_length=1, max_length=1)


class _ChartResponse(BaseModel):
    chart: _ChartBody


class _SparkSeries(BaseModel):
    timestamp: list[_Timestamp]
    close: list[FiniteFloat | None]
    previousClose: FiniteFloat | None = None


class _SearchQuote(BaseModel):
    symbol: str | None = None


class _SearchResponse(BaseModel):
    quotes: list[_SearchQuote] = Field(default_factory=list)


def fetch_daily_chart(
    client: httpx.Client, symbol: str, start: date, end: date
) -> DailyChart | None:
    """Daily closes from start through end, without split adjustment.

    Returns None when Yahoo has no such symbol. The latest bar can be a day
    still trading; callers drop dates that have not closed yet.
    """
    response = send(
        client,
        "GET",
        f"{_BASE_URL}/v8/finance/chart/{quote(symbol, safe='')}",
        params={
            "period1": _unix(start),
            "period2": _unix(end + timedelta(days=1)),
            "interval": "1d",
            "events": "split",
        },
    )
    if response.status_code == 404:
        return None
    result = _parse(_ChartResponse, response).chart.result[0]
    meta = result.meta
    if meta.dataGranularity != "1d":
        raise MarketDataError(f"Yahoo sent {meta.dataGranularity} bars for {symbol}")
    try:
        zone = ZoneInfo(meta.exchangeTimezoneName)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise MarketDataError(f"Unknown exchange time zone for {symbol}") from exc

    splits = sorted(
        (
            Split(
                on=datetime.fromtimestamp(event.on, zone).date(),
                numerator=_decimal(event.numerator),
                denominator=_decimal(event.denominator),
            )
            for event in result.events.splits.values()
        ),
        key=lambda split: split.on,
    )
    raw_closes = result.indicators.quote[0].close if result.indicators.quote else []
    if len(raw_closes) != len(result.timestamp):
        raise MarketDataError(f"Yahoo sent mismatched closes for {symbol}")
    closes: dict[date, int] = {}
    for timestamp, value in zip(result.timestamp, raw_closes, strict=True):
        if value is None:
            continue
        trade_date = datetime.fromtimestamp(timestamp, zone).date()
        # Yahoo adjusts earlier closes for later splits; undo that.
        price = _decimal(value)
        for split in splits:
            if split.on > trade_date:
                price = price * split.numerator / split.denominator
        micros = _micros(price)
        if micros > 0:
            closes[trade_date] = micros

    name = (meta.longName or meta.shortName or "").strip() or None
    return DailyChart(
        currency=meta.currency,
        instrument_type=meta.instrumentType,
        name=name,
        market_time=(
            datetime.fromtimestamp(meta.regularMarketTime, timezone.utc)
            if meta.regularMarketTime is not None
            else None
        ),
        closes=closes,
        splits=splits,
    )


def fetch_spark(
    client: httpx.Client, symbols: list[str], range_: Literal["1d", "5d"]
) -> dict[str, IntradaySeries]:
    """15-minute prices for up to 20 symbols in one request, without retries.

    Symbols Yahoo omits or sends malformed are missing from the result.
    """
    if len(symbols) > SPARK_MAX_SYMBOLS:
        raise ValueError(f"spark takes at most {SPARK_MAX_SYMBOLS} symbols")
    response = send(
        client,
        "GET",
        f"{_BASE_URL}/v8/finance/spark",
        params={"symbols": ",".join(symbols), "range": range_, "interval": "15m"},
        retries=False,
    )
    # Yahoo answers 404 when it knows none of the symbols.
    if response.status_code == 404:
        return {}
    if response.status_code != 200:
        raise MarketDataError(f"Yahoo spark answered {response.status_code}")
    try:
        body = response.json()
    except ValueError as exc:
        raise MarketDataError("Yahoo spark sent invalid JSON") from exc
    if not isinstance(body, dict):
        raise MarketDataError("Yahoo spark sent an unexpected shape")

    out: dict[str, IntradaySeries] = {}
    for symbol in symbols:
        try:
            series = _SparkSeries.model_validate(body.get(symbol))
        except ValidationError:
            continue
        if len(series.close) != len(series.timestamp):
            continue
        points = [
            (datetime.fromtimestamp(timestamp, timezone.utc), micros)
            for timestamp, value in zip(series.timestamp, series.close, strict=True)
            if value is not None and (micros := _micros(_decimal(value))) > 0
        ]
        if not points:
            continue
        previous = (
            _micros(_decimal(series.previousClose))
            if series.previousClose is not None
            else 0
        )
        out[symbol] = IntradaySeries(
            points=points, previous_close_micros=previous if previous > 0 else None
        )
    return out


def search_symbols(client: httpx.Client, query: str) -> list[str]:
    """Yahoo symbols that a search for `query` (such as an ISIN) returns, in its order."""
    response = send(
        client,
        "GET",
        f"{_BASE_URL}/v1/finance/search",
        params={"q": query, "quotesCount": 10, "newsCount": 0},
    )
    quotes = _parse(_SearchResponse, response).quotes
    return [
        item.symbol
        for item in quotes
        if item.symbol and SYMBOL_PATTERN.fullmatch(item.symbol)
    ]


_Model = TypeVar("_Model", bound=BaseModel)


def _parse(model: type[_Model], response: httpx.Response) -> _Model:
    if response.status_code != 200:
        raise MarketDataError(f"{response.url.path} answered {response.status_code}")
    try:
        return model.model_validate_json(response.content)
    except ValidationError as exc:
        raise MarketDataError(f"{response.url.path} sent an unexpected shape") from exc


def _unix(day: date) -> int:
    return int(datetime.combine(day, time(), timezone.utc).timestamp())


def _decimal(value: float) -> Decimal:
    # Yahoo sends daily closes as float32 values (104.28 arrives as
    # 104.27999877929688). Seven significant digits, the precision of float32,
    # recover the quoted price.
    exact = Decimal(str(value))
    if not exact:
        return exact
    return exact.quantize(
        Decimal(1).scaleb(exact.adjusted() - 6), rounding=ROUND_HALF_EVEN
    )


def _micros(price: Decimal) -> int:
    return int(price.scaleb(6).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"
