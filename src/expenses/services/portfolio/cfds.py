from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from expenses.db.models import (
    MarketSeries,
    MarketSeriesClose,
    PortfolioCfd,
    PortfolioCfdFee,
)
from expenses.schemas.portfolio import PortfolioCfdOut, PortfolioMarketSeriesOut
from expenses.services.portfolio.valuation import is_stale

EURO = "EUR"


def rate_symbol(currency: str) -> str:
    return f"{currency}EUR=X"


def _cents(amount: Fraction) -> int:
    return round(amount)


@dataclass
class CfdBook:
    closes: dict[str, list[tuple[date, int]]] = field(default_factory=dict)

    def close(self, symbol: str, day: date) -> tuple[date, int] | None:
        rows = self.closes.get(symbol, [])
        index = bisect_right(rows, (day, float("inf"))) - 1
        return rows[index] if index >= 0 else None

    def rate(self, currency: str, day: date) -> Fraction | None:
        if currency == EURO:
            return Fraction(1)
        found = self.close(rate_symbol(currency), day)
        return Fraction(found[1], 10**6) if found is not None else None


@dataclass
class Cfds:
    positions: list[PortfolioCfd] = field(default_factory=list)
    fees: list[PortfolioCfdFee] = field(default_factory=list)
    book: CfdBook = field(default_factory=CfdBook)

    def __bool__(self) -> bool:
        return bool(self.positions or self.fees)

    @property
    def first_day(self) -> date | None:
        days = [cfd.opened_on for cfd in self.positions] + [
            fee.charged_on for fee in self.fees
        ]
        return min(days, default=None)

    def margin_cents(self, cfd: PortfolioCfd) -> int | None:
        rate = self.book.rate(cfd.margin_currency, cfd.opened_on)
        return _cents(cfd.margin_cents * rate) if rate is not None else None

    def result(self, cfd: PortfolioCfd, price_micros: int) -> Fraction:
        sign = 1 if cfd.direction == "long" else -1
        return Fraction(
            sign * cfd.units_e8 * (price_micros - cfd.open_price_micros),
            10**12,
        )

    def price(self, cfd: PortfolioCfd, day: date) -> tuple[date, int] | None:
        if cfd.closed_on is not None and day >= cfd.closed_on:
            assert cfd.close_price_micros is not None
            return cfd.closed_on, cfd.close_price_micros
        return self.book.close(cfd.series.symbol, day)

    def value_cents(self, cfd: PortfolioCfd, day: date) -> int | None:
        found = self.price(cfd, day)
        margin_rate = self.book.rate(cfd.margin_currency, day)
        result_rate = self.book.rate(cfd.series.currency, day)
        if found is None or margin_rate is None or result_rate is None:
            return None
        return _cents(
            cfd.margin_cents * margin_rate + self.result(cfd, found[1]) * result_rate
        )

    def is_open(self, cfd: PortfolioCfd, day: date) -> bool:
        return cfd.opened_on <= day and (cfd.closed_on is None or day < cfd.closed_on)

    def fees_through(self, day: date) -> int:
        return sum(fee.amount_cents for fee in self.fees if fee.charged_on <= day)

    def value_on(self, day: date) -> int:
        return -self.fees_through(day) + sum(
            value
            for cfd in self.positions
            if self.is_open(cfd, day)
            and self.margin_cents(cfd) is not None
            and (value := self.value_cents(cfd, day)) is not None
        )

    def out(self, cfd: PortfolioCfd, day: date) -> PortfolioCfdOut:
        found = self.price(cfd, day)
        margin = self.margin_cents(cfd)
        value = self.value_cents(cfd, day)
        rate = self.book.rate(cfd.series.currency, day)
        open_rate = self.book.rate(cfd.series.currency, cfd.opened_on)
        leverage = None
        if open_rate is not None and margin:
            opened = Fraction(cfd.units_e8 * cfd.open_price_micros, 10**12) * open_rate
            leverage = round(float(opened / margin), 2)
        day_change = None
        if found is not None and value is not None and cfd.closed_on is None:
            before = self.book.close(cfd.series.symbol, found[0] - timedelta(days=1))
            if before is not None and before[0] >= cfd.opened_on:
                previous = self.value_cents(cfd, before[0])
                if previous is not None:
                    day_change = value - previous
        return PortfolioCfdOut(
            id=cfd.id,
            account_id=cfd.account_id,
            series=PortfolioMarketSeriesOut.model_validate(cfd.series),
            direction=cast(Literal["long", "short"], cfd.direction),
            units_e8=cfd.units_e8,
            open_price_micros=cfd.open_price_micros,
            opened_on=cfd.opened_on,
            margin_cents=cfd.margin_cents,
            margin_currency=cfd.margin_currency,
            closed_on=cfd.closed_on,
            close_price_micros=cfd.close_price_micros,
            note=cfd.note,
            price_micros=found[1] if found is not None else None,
            price_on=found[0] if found is not None else None,
            price_stale=(
                found is not None and cfd.closed_on is None and is_stale(found[0], day)
            ),
            margin_eur_cents=margin,
            value_cents=value,
            gain_cents=value - margin
            if value is not None and margin is not None
            else None,
            exposure_cents=(
                _cents(Fraction(cfd.units_e8 * found[1], 10**12) * rate)
                if found is not None and rate is not None
                else None
            ),
            leverage=leverage,
            day_change_cents=day_change,
        )


def load_cfds(db: Session, user_id: int, account_id: int) -> Cfds:
    positions = list(
        db.scalars(
            select(PortfolioCfd)
            .options(selectinload(PortfolioCfd.series))
            .where(
                PortfolioCfd.user_id == user_id, PortfolioCfd.account_id == account_id
            )
            .order_by(PortfolioCfd.opened_on, PortfolioCfd.id)
        )
    )
    fees = list(
        db.scalars(
            select(PortfolioCfdFee)
            .options(selectinload(PortfolioCfdFee.series))
            .where(
                PortfolioCfdFee.user_id == user_id,
                PortfolioCfdFee.account_id == account_id,
            )
            .order_by(PortfolioCfdFee.charged_on, PortfolioCfdFee.id)
        )
    )
    if not positions:
        return Cfds([], fees)
    currencies = {cfd.margin_currency for cfd in positions} | {
        cfd.series.currency for cfd in positions
    }
    symbols = {cfd.series.symbol for cfd in positions} | {
        rate_symbol(currency) for currency in currencies if currency != EURO
    }
    closes: dict[str, list[tuple[date, int]]] = {symbol: [] for symbol in symbols}
    for symbol, day, micros in db.execute(
        select(
            MarketSeries.symbol,
            MarketSeriesClose.trade_date,
            MarketSeriesClose.close_micros,
        )
        .join(MarketSeries, MarketSeries.id == MarketSeriesClose.series_id)
        .where(MarketSeries.symbol.in_(symbols))
        .order_by(MarketSeries.symbol, MarketSeriesClose.trade_date)
    ).tuples():
        closes[symbol].append((day, micros))
    return Cfds(positions, fees, CfdBook(closes))
