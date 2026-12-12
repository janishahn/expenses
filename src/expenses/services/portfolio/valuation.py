from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from expenses.db.models import Instrument, PortfolioManualPrice, PriceDaily

STALE_AFTER_TRADING_DAYS = 5

PriceSource = Literal["manual", "close", "intraday"]
_SAME_DAY_RANK: dict[str, int] = {"intraday": 0, "close": 1, "manual": 2}


@dataclass(frozen=True, slots=True)
class Quote:
    price_micros: int
    on: date
    source: PriceSource
    at: datetime | None = None


def value_cents(
    quantity_e8: int, price_micros: int, split: tuple[int, int] = (1, 1)
) -> int:
    numerator, denominator = split
    scale = numerator * 10**12
    whole, rest = divmod(quantity_e8 * price_micros * denominator, scale)
    if 2 * rest > scale or (2 * rest == scale and whole % 2):
        whole += 1
    return whole


def is_stale(price_on: date, as_of: date) -> bool:
    weekdays = 0
    day = price_on + timedelta(days=1)
    while day <= as_of and weekdays <= STALE_AFTER_TRADING_DAYS:
        if day.weekday() < 5:
            weekdays += 1
        day += timedelta(days=1)
    return weekdays > STALE_AFTER_TRADING_DAYS


def _observations(
    db: Session,
    instrument: InstrumentedAttribute[int],
    day: InstrumentedAttribute[date],
    micros: InstrumentedAttribute[int],
    where: list,
    since: date | None,
) -> Iterable[tuple[int, date, int]]:
    query = select(instrument, day, micros).where(*where)
    if since is not None:
        second_latest = (
            select(day)
            .where(instrument == Instrument.id, *where, day < since)
            .order_by(day.desc())
            .offset(1)
            .limit(1)
            .correlate(Instrument)
            .scalar_subquery()
        )
        starts = select(
            Instrument.id, func.coalesce(second_latest, date.min).label("start")
        ).subquery()
        query = query.join(
            starts, and_(starts.c.id == instrument, day >= starts.c.start)
        )
    return db.execute(query.execution_options(yield_per=500)).tuples()


class PriceBook:
    def __init__(self, observations: dict[int, dict[date, Quote]]) -> None:
        self._dates: dict[int, list[date]] = {}
        self._quotes: dict[int, list[Quote]] = {}
        for instrument_id, by_date in observations.items():
            ordered = sorted(by_date)
            self._dates[instrument_id] = ordered
            self._quotes[instrument_id] = [by_date[day] for day in ordered]

    @classmethod
    def load(
        cls,
        db: Session,
        user_id: int,
        instrument_ids: set[int],
        live: dict[int, Quote] | None = None,
        since: date | None = None,
    ) -> "PriceBook":
        observations: dict[int, dict[date, Quote]] = {
            instrument_id: {} for instrument_id in instrument_ids
        }

        def offer(instrument_id: int, quote: Quote) -> None:
            by_date = observations[instrument_id]
            current = by_date.get(quote.on)
            if (
                current is None
                or _SAME_DAY_RANK[quote.source] > _SAME_DAY_RANK[current.source]
            ):
                by_date[quote.on] = quote

        for instrument_id, quote in (live or {}).items():
            if instrument_id in observations:
                offer(instrument_id, quote)
        closes = _observations(
            db,
            PriceDaily.instrument_id,
            PriceDaily.trade_date,
            PriceDaily.close_micros,
            [PriceDaily.instrument_id.in_(instrument_ids)],
            since,
        )
        for instrument_id, trade_date, close_micros in closes:
            offer(instrument_id, Quote(close_micros, trade_date, "close"))
        manual = _observations(
            db,
            PortfolioManualPrice.instrument_id,
            PortfolioManualPrice.price_date,
            PortfolioManualPrice.price_micros,
            [
                PortfolioManualPrice.user_id == user_id,
                PortfolioManualPrice.instrument_id.in_(instrument_ids),
            ],
            since,
        )
        for instrument_id, price_date, price_micros in manual:
            offer(instrument_id, Quote(price_micros, price_date, "manual"))
        return cls(observations)

    def quote(self, instrument_id: int, on: date) -> Quote | None:
        dates = self._dates.get(instrument_id, [])
        index = bisect_right(dates, on) - 1
        return self._quotes[instrument_id][index] if index >= 0 else None

    def previous(self, instrument_id: int, before: date) -> Quote | None:
        dates = self._dates.get(instrument_id, [])
        index = bisect_left(dates, before) - 1
        return self._quotes[instrument_id][index] if index >= 0 else None

    def first_on(self, instrument_id: int) -> date | None:
        dates = self._dates.get(instrument_id)
        return dates[0] if dates else None

    def observations(self, instrument_id: int) -> list[Quote]:
        return self._quotes.get(instrument_id, [])
