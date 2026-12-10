"""CFDs in paper depots: look up an underlying, add, change, close and remove
positions, and book their fees.

Yahoo is asked before anything is written, so no SQLite write lock waits on it.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from expenses.api.portfolio_routes import _not_found, current_user_id
from expenses.api.routes import get_db
from expenses.core.localization import translate
from expenses.db.models import (
    MarketSeries,
    PortfolioAccount,
    PortfolioCfd,
    PortfolioCfdFee,
)
from expenses.infra.market_data import MarketDataError, new_client, yahoo
from expenses.recurrence.engine import local_today
from expenses.schemas import (
    PortfolioCfdFeeIn,
    PortfolioCfdFeeOut,
    PortfolioCfdIn,
    PortfolioCfdOut,
    PortfolioCfdsOut,
    PortfolioMarketSeriesLookupOut,
    StatusOut,
)
from expenses.services import market_data
from expenses.services.portfolio import ledger
from expenses.services.portfolio.cfds import EURO, load_cfds, rate_symbol
from expenses.services.portfolio.ledger import PortfolioNotFoundError

router = APIRouter(prefix="/api/portfolio")


def _paper_depot(db: Session, user_id: int, account_id: int) -> PortfolioAccount:
    try:
        account = ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    if account.kind != "paper":
        raise HTTPException(status_code=422, detail="CFDs belong in a paper depot.")
    return account


# How far back a looked-up symbol must have traded.
_RECENT = timedelta(days=7)


def _lookup(symbol: str) -> yahoo.DailyChart:
    """The symbol's recent closes; 422 when Yahoo has none."""
    try:
        with new_client() as client:
            chart = market_data.fetch_series(client, symbol, local_today() - _RECENT)
    except MarketDataError:
        chart = None
    if chart is None or not chart.closes:
        raise HTTPException(
            status_code=422,
            detail=translate("Yahoo has no recent price for {symbol}.", symbol=symbol),
        )
    return chart


@router.get(
    "/cfd-underlyings/lookup",
    response_model=PortfolioMarketSeriesLookupOut,
    dependencies=[Depends(current_user_id)],
)
def lookup_underlying(
    symbol: str = Query(
        ..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9.^=-]+$"
    ),
):
    symbol = symbol.upper()
    chart = _lookup(symbol)
    on = max(chart.closes)
    assert chart.currency is not None
    return PortfolioMarketSeriesLookupOut(
        symbol=symbol,
        name=chart.name,
        currency=chart.currency,
        price_micros=chart.closes[on],
        price_on=on,
    )


def _store_series(
    db: Session, symbol: str, margin_currency: str, opened_on: date
) -> MarketSeries:
    """The symbol's series with closes from a week before `opened_on`, and the
    rates to euros of its and the margin's currency, fetched before writing."""
    start = market_data.history_start(opened_on)
    charts: dict[str, yahoo.DailyChart] = {}
    fetching = symbol
    try:
        with new_client() as client:
            charts[symbol] = market_data.fetch_series(client, symbol, start)
            currency = charts[symbol].currency
            assert currency is not None
            for each in sorted({currency, margin_currency} - {EURO}):
                fetching = rate_symbol(each)
                charts[fetching] = market_data.fetch_series(client, fetching, start)
    except MarketDataError as exc:
        raise HTTPException(
            status_code=422,
            detail=translate("Yahoo has no prices for {symbol}.", symbol=fetching),
        ) from exc
    through = market_data.series_through()
    stored = {
        name: market_data.store_series(db, name, chart, through)
        for name, chart in charts.items()
    }
    return stored[symbol]


def _cfd(db: Session, user_id: int, cfd_id: int) -> PortfolioCfd:
    cfd = db.get(PortfolioCfd, cfd_id)
    if cfd is None or cfd.user_id != user_id:
        raise HTTPException(status_code=404, detail="CFD not found")
    return cfd


def _out(db: Session, user_id: int, cfd: PortfolioCfd) -> PortfolioCfdOut:
    cfds = load_cfds(db, user_id, cfd.account_id)
    stored = next(position for position in cfds.positions if position.id == cfd.id)
    return cfds.out(stored, local_today())


def _apply(cfd: PortfolioCfd, data: PortfolioCfdIn, series: MarketSeries) -> None:
    cfd.account_id = data.account_id
    cfd.series_id = series.id
    cfd.series = series
    cfd.direction = data.direction
    cfd.units_e8 = data.units_e8
    cfd.open_price_micros = data.open_price_micros
    cfd.opened_on = data.opened_on
    cfd.margin_cents = data.margin_cents
    cfd.margin_currency = data.margin_currency
    cfd.closed_on = data.closed_on
    cfd.close_price_micros = data.close_price_micros
    cfd.note = data.note


@router.get("/accounts/{account_id}/cfds", response_model=PortfolioCfdsOut)
def list_cfds(
    account_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """A paper depot's CFDs, open ones valued today and closed ones at their
    close, and its CFD fees."""
    try:
        ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    today = local_today()
    cfds = load_cfds(db, user_id, account_id)
    return PortfolioCfdsOut(
        as_of=today,
        cfds=[cfds.out(cfd, today) for cfd in cfds.positions],
        fees=[PortfolioCfdFeeOut.model_validate(fee) for fee in cfds.fees],
    )


@router.post("/cfds", response_model=PortfolioCfdOut)
def create_cfd(
    data: PortfolioCfdIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    _paper_depot(db, user_id, data.account_id)
    series = _store_series(db, data.symbol, data.margin_currency, data.opened_on)
    cfd = PortfolioCfd(
        user_id=user_id, created_at=datetime.now(UTC).replace(tzinfo=None)
    )
    _apply(cfd, data, series)
    db.add(cfd)
    db.commit()
    return _out(db, user_id, cfd)


@router.put("/cfds/{cfd_id}", response_model=PortfolioCfdOut)
def update_cfd(
    cfd_id: int,
    data: PortfolioCfdIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    cfd = _cfd(db, user_id, cfd_id)
    _paper_depot(db, user_id, data.account_id)
    series = _store_series(db, data.symbol, data.margin_currency, data.opened_on)
    _apply(cfd, data, series)
    db.commit()
    return _out(db, user_id, cfd)


@router.delete("/cfds/{cfd_id}", response_model=StatusOut)
def delete_cfd(
    cfd_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    db.delete(_cfd(db, user_id, cfd_id))
    db.commit()
    return {"status": "ok"}


@router.post("/cfd-fees", response_model=PortfolioCfdFeeOut)
def create_cfd_fee(
    data: PortfolioCfdFeeIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    _paper_depot(db, user_id, data.account_id)
    series = db.scalar(
        select(MarketSeries)
        .join(PortfolioCfd, PortfolioCfd.series_id == MarketSeries.id)
        .where(
            PortfolioCfd.user_id == user_id,
            PortfolioCfd.account_id == data.account_id,
            MarketSeries.symbol == data.symbol,
        )
        .limit(1)
    )
    if series is None:
        raise HTTPException(
            status_code=422,
            detail=translate(
                "No CFD in this depot is on {symbol}.", symbol=data.symbol
            ),
        )
    fee = PortfolioCfdFee(
        user_id=user_id,
        account_id=data.account_id,
        series_id=series.id,
        series=series,
        charged_on=data.charged_on,
        amount_cents=data.amount_cents,
        note=data.note,
    )
    db.add(fee)
    db.commit()
    return PortfolioCfdFeeOut.model_validate(fee)


@router.delete("/cfd-fees/{fee_id}", response_model=StatusOut)
def delete_cfd_fee(
    fee_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    fee = db.get(PortfolioCfdFee, fee_id)
    if fee is None or fee.user_id != user_id:
        raise HTTPException(status_code=404, detail="CFD fee not found")
    db.delete(fee)
    db.commit()
    return {"status": "ok"}
