"""Prices for valuation.

The price of an instrument on a date is its most recent observation on or before
that date: the user's manual prices, stored daily closes, and for today the
intraday price. On the same date a manual price beats a close, and a close beats
an intraday price. So manual prices carry forward until a newer close replaces
them, and an instrument with no observation at all is unpriced.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from expenses.db.models import PortfolioManualPrice, PriceDaily

# A price older than this many weekdays is shown as stale.
STALE_AFTER_TRADING_DAYS = 5

PriceSource = Literal["manual", "close", "intraday"]
_SAME_DAY_RANK: dict[str, int] = {"intraday": 0, "close": 1, "manual": 2}


@dataclass(frozen=True)
class Quote:
    price_micros: int
    on: date
    source: PriceSource
    # The last trade time of an intraday price (aware UTC); None otherwise.
    at: datetime | None = None


def value_cents(
    quantity_e8: int, price_micros: int, split: tuple[int, int] = (1, 1)
) -> int:
    """Value of a quantity at a price, to the nearest cent (half to even).

    `split` is the ratio of the splits booked after the price's date, which puts
    the price in the units of the quantity: a 4:1 split divides it by 4.
    """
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


class PriceBook:
    """Observations per instrument, sorted by date, one per date."""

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
    ) -> "PriceBook":
        """Load a user's view of prices; `live` holds today's intraday quotes."""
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
        closes = db.execute(
            select(
                PriceDaily.instrument_id, PriceDaily.trade_date, PriceDaily.close_micros
            ).where(PriceDaily.instrument_id.in_(instrument_ids))
        )
        for instrument_id, trade_date, close_micros in closes:
            offer(instrument_id, Quote(close_micros, trade_date, "close"))
        manual = db.execute(
            select(
                PortfolioManualPrice.instrument_id,
                PortfolioManualPrice.price_date,
                PortfolioManualPrice.price_micros,
            )
            .where(PortfolioManualPrice.user_id == user_id)
            .where(PortfolioManualPrice.instrument_id.in_(instrument_ids))
        )
        for instrument_id, price_date, price_micros in manual:
            offer(instrument_id, Quote(price_micros, price_date, "manual"))
        return cls(observations)

    def quote(self, instrument_id: int, on: date) -> Quote | None:
        """The most recent observation on or before a date."""
        dates = self._dates.get(instrument_id, [])
        index = bisect_right(dates, on) - 1
        return self._quotes[instrument_id][index] if index >= 0 else None

    def previous(self, instrument_id: int, before: date) -> Quote | None:
        """The most recent observation strictly before a date."""
        dates = self._dates.get(instrument_id, [])
        index = bisect_left(dates, before) - 1
        return self._quotes[instrument_id][index] if index >= 0 else None

    def first_on(self, instrument_id: int) -> date | None:
        dates = self._dates.get(instrument_id)
        return dates[0] if dates else None

    def observations(self, instrument_id: int) -> list[Quote]:
        return self._quotes.get(instrument_id, [])
