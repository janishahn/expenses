from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Connection, Engine, func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from expenses.api.common import (
    _read_upload_limited,
    _require_csrf,
    _require_current_user_id,
    get_db,
)
from expenses.core.app_logging import get_logger, log_event
from expenses.core.clock import local_today, utc_now
from expenses.core.config import get_settings
from expenses.db.models import (
    Instrument,
    PortfolioAccount,
    PortfolioCfd,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioManualPrice,
    PortfolioPreference,
    PortfolioTransaction,
    PriceDaily,
)
from expenses.infra.market_data import MarketDataError, consorsbank, new_client
from expenses.schemas.common import StatusOut
from expenses.schemas.portfolio import (
    PortfolioAccountIn,
    PortfolioAccountOut,
    PortfolioAccountsOut,
    PortfolioDerivedEntriesOut,
    PortfolioDividendsOut,
    PortfolioFeesTaxesOut,
    PortfolioHoldingsOut,
    PortfolioImportDepotOut,
    PortfolioImportDerivedOut,
    PortfolioImportHoldingOut,
    PortfolioImportHoldingsOut,
    PortfolioImportOtherDepotOut,
    PortfolioImportPreviewOut,
    PortfolioImportResultOut,
    PortfolioImportRowOut,
    PortfolioImportSkippedOut,
    PortfolioImportUndoIn,
    PortfolioInstrumentIn,
    PortfolioInstrumentIntradayOut,
    PortfolioInstrumentOut,
    PortfolioIntradayOut,
    PortfolioManualPriceIn,
    PortfolioManualPriceOut,
    PortfolioManualPricesOut,
    PortfolioNetWorthOut,
    PortfolioPerformanceOut,
    PortfolioPreferencesIn,
    PortfolioPreferencesOut,
    PortfolioPriceHistoryOut,
    PortfolioPriceOnOut,
    PortfolioRealizedGainsOut,
    PortfolioRefreshStatusOut,
    PortfolioReturnsOut,
    PortfolioSnapshotsOut,
    PortfolioTransactionIn,
    PortfolioTransactionOut,
    PortfolioTransactionsOut,
)
from expenses.services import market_data
from expenses.services.market_data import SymbolValidationError
from expenses.services.portfolio import analytics, imports, ledger
from expenses.services.portfolio.imports import generic_csv
from expenses.services.portfolio.instruments import (
    InvalidIsinError,
    ensure_instrument,
    normalize_isin,
)
from expenses.services.portfolio.ledger import LedgerError, PortfolioNotFoundError
from expenses.services.portfolio.valuation import PriceBook

router = APIRouter(prefix="/api/portfolio")
logger = get_logger("expenses.portfolio")
_HISTORY_LEAD = timedelta(days=7)
_WKN_LOOKUP_TIMEOUT = 2.0
_WKN_LOOKUP_BUDGET = 20.0
_WKN_ISINS = TypeAdapter(dict[str, str])
_REFRESH_STALL_SECONDS = 300.0
_refreshes: dict[object, tuple[int, float]] = {}
_refreshes_lock = threading.Lock()


def current_user_id(request: Request, db: Session = Depends(get_db)) -> int:
    user_id = _require_current_user_id(request, db)
    if request.method != "GET":
        _require_csrf(request, db)
    return user_id


def _not_found(exc: PortfolioNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


@router.get("/preferences", response_model=PortfolioPreferencesOut)
def get_preferences(
    user_id: int = Depends(current_user_id), db: Session = Depends(get_db)
):
    preference = db.get(PortfolioPreference, user_id)
    if preference is None:
        return PortfolioPreferencesOut(
            expenses_enabled=True, portfolio_enabled=False, phone_tabs=None
        )
    return _preferences_out(db, preference)


@router.put("/preferences", response_model=PortfolioPreferencesOut)
def update_preferences(
    data: PortfolioPreferencesIn,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    preference = db.get(PortfolioPreference, user_id)
    if preference is None:
        preference = PortfolioPreference(
            user_id=user_id, expenses_enabled=True, portfolio_enabled=False
        )
        db.add(preference)
    if data.expenses_enabled is not None:
        preference.expenses_enabled = data.expenses_enabled
    if data.portfolio_enabled is not None:
        preference.portfolio_enabled = data.portfolio_enabled
    if "phone_tabs" in data.model_fields_set:
        preference.phone_tabs_json = (
            None if data.phone_tabs is None else json.dumps(data.phone_tabs)
        )
    benchmark = None
    if "benchmark_isin" in data.model_fields_set:
        if data.benchmark_isin is not None:
            try:
                benchmark = ensure_instrument(db, data.benchmark_isin)
            except InvalidIsinError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        preference.benchmark_instrument_id = benchmark.id if benchmark else None
    if not (preference.expenses_enabled or preference.portfolio_enabled):
        raise HTTPException(
            status_code=422,
            detail="At least one of expenses and portfolio must stay on",
        )
    db.commit()
    first_booked = db.scalar(
        select(func.min(PortfolioTransaction.occurred_on)).where(
            PortfolioTransaction.user_id == user_id
        )
    )
    saved = _preferences_out(db, preference)
    _fetch_history_later(db, user_id, [(benchmark, first_booked)], background_tasks)
    return saved


def _preferences_out(
    db: Session, preference: PortfolioPreference
) -> PortfolioPreferencesOut:
    benchmark_id = preference.benchmark_instrument_id
    return PortfolioPreferencesOut(
        expenses_enabled=preference.expenses_enabled,
        portfolio_enabled=preference.portfolio_enabled,
        phone_tabs=json.loads(preference.phone_tabs_json)
        if preference.phone_tabs_json is not None
        else None,
        benchmark=db.get(Instrument, benchmark_id) if benchmark_id else None,
    )


@router.get("/accounts", response_model=PortfolioAccountsOut)
def list_accounts(
    user_id: int = Depends(current_user_id), db: Session = Depends(get_db)
):
    accounts = db.scalars(
        select(PortfolioAccount)
        .where(PortfolioAccount.user_id == user_id)
        .order_by(PortfolioAccount.name, PortfolioAccount.id)
    )
    return {"accounts": list(accounts)}


def _save_account(db: Session, account: PortfolioAccount) -> PortfolioAccount:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="A depot with this name already exists"
        ) from exc
    return account


@router.post("/accounts", response_model=PortfolioAccountOut)
def create_account(
    data: PortfolioAccountIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    account = PortfolioAccount(
        user_id=user_id,
        name=data.name,
        institution=data.institution,
        kind=data.kind or "real",
    )
    db.add(account)
    return _save_account(db, account)


@router.put("/accounts/{account_id}", response_model=PortfolioAccountOut)
def update_account(
    account_id: int,
    data: PortfolioAccountIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        account = ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    account.name = data.name
    account.institution = data.institution
    if (
        data.kind == "real"
        and account.kind == "paper"
        and db.scalar(
            select(PortfolioCfd.id)
            .where(PortfolioCfd.account_id == account.id)
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(
            status_code=422, detail="A depot with CFDs stays a paper depot."
        )
    if data.kind is not None:
        account.kind = data.kind
    if account.kind == "paper":
        account.depot_number = None
    return _save_account(db, account)


@router.post("/accounts/{account_id}/archive", response_model=PortfolioAccountOut)
def archive_account(
    account_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        account = ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    if account.archived_at is None:
        account.archived_at = utc_now()
    db.commit()
    return account


@router.post("/accounts/{account_id}/restore", response_model=PortfolioAccountOut)
def restore_account(
    account_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        account = ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    account.archived_at = None
    db.commit()
    return account


@router.delete("/accounts/{account_id}", response_model=StatusOut)
def delete_account(
    account_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        account = ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    blocked = HTTPException(
        status_code=409,
        detail="This depot has transactions or imported holdings. Archive it, "
        "or delete them first.",
    )
    if db.scalar(
        select(PortfolioHoldingSnapshot.id)
        .where(PortfolioHoldingSnapshot.account_id == account.id)
        .limit(1)
    ):
        raise blocked
    db.delete(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise blocked from exc
    return {"status": "ok"}


@router.get("/transactions", response_model=PortfolioTransactionsOut)
def list_transactions(
    account_id: Optional[int] = None,
    instrument_id: Optional[int] = None,
    limit: Optional[int] = Query(None, ge=1),
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    query = (
        select(PortfolioTransaction)
        .options(selectinload(PortfolioTransaction.instrument))
        .where(PortfolioTransaction.user_id == user_id)
        .order_by(
            PortfolioTransaction.occurred_on.desc(), PortfolioTransaction.id.desc()
        )
    )
    if account_id is not None:
        query = query.where(PortfolioTransaction.account_id == account_id)
    if instrument_id is not None:
        query = query.where(PortfolioTransaction.instrument_id == instrument_id)
    if limit is not None:
        query = query.limit(limit)
    return {"transactions": list(db.scalars(query))}


def _save_transaction(db: Session, action) -> PortfolioTransaction | None:
    try:
        result = action()
    except PortfolioNotFoundError as exc:
        db.rollback()
        raise _not_found(exc) from exc
    except ledger.ImportedTwiceError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (LedgerError, InvalidIsinError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return result


def _fetch_history_later(
    db: Session,
    user_id: int,
    booked: list[tuple[Instrument | None, date | None]],
    background_tasks: BackgroundTasks,
) -> None:
    instrument_ids = [
        instrument.id
        for instrument, booked_on in booked
        if instrument is not None
        and booked_on is not None
        and _needs_history(db, instrument, booked_on)
    ]
    if not instrument_ids:
        return
    job = object()
    with _refreshes_lock:
        now = time.monotonic()
        for stalled in [
            key
            for key, (_, seen) in _refreshes.items()
            if now - seen > _REFRESH_STALL_SECONDS
        ]:
            del _refreshes[stalled]
        _refreshes[job] = (user_id, now)
    background_tasks.add_task(_fetch_histories, db.get_bind(), job, instrument_ids)


def _needs_history(db: Session, instrument: Instrument, booked_on: date) -> bool:
    if instrument.symbol_status == "pending" or (
        instrument.symbol_status == "unresolved" and instrument.logo_checked_at is None
    ):
        return True
    if instrument.symbol_status != "resolved":
        return False
    first_close = db.scalar(
        select(func.min(PriceDaily.trade_date)).where(
            PriceDaily.instrument_id == instrument.id
        )
    )
    return first_close is None or first_close > booked_on


def _fetch_histories(
    bind: Engine | Connection, job: object, instrument_ids: list[int]
) -> None:
    try:
        for instrument_id in instrument_ids:
            with _refreshes_lock:
                user_id, _ = _refreshes[job]
                _refreshes[job] = (user_id, time.monotonic())
            _fetch_history(bind, instrument_id)
    finally:
        with _refreshes_lock:
            _refreshes.pop(job, None)


def _fetch_history(bind: Engine | Connection, instrument_id: int) -> None:
    with Session(bind) as db:
        instrument = db.get(Instrument, instrument_id)
        assert instrument is not None
        try:
            with new_client() as client:
                if instrument.symbol_status == "pending":
                    market_data.resolve_instrument(db, instrument, client=client)
                    db.commit()
                market_data.backfill_prices(db, instrument, client=client)
            db.commit()
        except MarketDataError as exc:
            log_event(
                logger,
                30,
                "portfolio_backfill_failed",
                isin=instrument.isin,
                reason=str(exc),
            )
        with new_client() as client:
            market_data.fetch_instrument_logo(db, instrument, client=client)
        db.commit()


@router.get("/refresh-status", response_model=PortfolioRefreshStatusOut)
def get_refresh_status(user_id: int = Depends(current_user_id)):
    now = time.monotonic()
    with _refreshes_lock:
        return PortfolioRefreshStatusOut(
            refreshing=any(
                owner == user_id and now - seen <= _REFRESH_STALL_SECONDS
                for owner, seen in _refreshes.values()
            )
        )


@router.post("/transactions", response_model=PortfolioTransactionOut)
def create_transaction(
    data: PortfolioTransactionIn,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    txn = _save_transaction(db, lambda: ledger.create_transaction(db, user_id, data))
    assert txn is not None
    _fetch_history_later(
        db, user_id, [(txn.instrument, txn.occurred_on)], background_tasks
    )
    return txn


@router.put("/transactions/{transaction_id}", response_model=PortfolioTransactionOut)
def update_transaction(
    transaction_id: int,
    data: PortfolioTransactionIn,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    txn = _save_transaction(
        db, lambda: ledger.update_transaction(db, user_id, transaction_id, data)
    )
    assert txn is not None
    _fetch_history_later(
        db, user_id, [(txn.instrument, txn.occurred_on)], background_tasks
    )
    return txn


@router.delete("/transactions/{transaction_id}", response_model=StatusOut)
def delete_transaction(
    transaction_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    _save_transaction(
        db, lambda: ledger.delete_transaction(db, user_id, transaction_id)
    )
    return {"status": "ok"}


@router.get("/accounts/{account_id}/snapshots", response_model=PortfolioSnapshotsOut)
def list_snapshots(
    account_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        ledger.user_account(db, user_id, account_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    return {"snapshots": ledger.depot_snapshots(db, account_id)}


@router.delete("/snapshots/{snapshot_id}", response_model=StatusOut)
def delete_snapshot(
    snapshot_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    _save_transaction(db, lambda: ledger.delete_snapshot(db, user_id, snapshot_id))
    return {"status": "ok"}


@router.get("/derived-entries", response_model=PortfolioDerivedEntriesOut)
def get_derived_entries(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return analytics.derived_entries(_ledger(db, user_id, depot_id))


@router.get(
    "/instruments/{instrument_id}/manual-prices",
    response_model=PortfolioManualPricesOut,
)
def list_manual_prices(
    instrument_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        ledger.user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    prices = db.scalars(
        select(PortfolioManualPrice)
        .where(PortfolioManualPrice.user_id == user_id)
        .where(PortfolioManualPrice.instrument_id == instrument_id)
        .order_by(PortfolioManualPrice.price_date.desc())
    )
    return {"prices": list(prices)}


@router.get(
    "/instruments/{instrument_id}/logo",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}, 404: {}},
)
def instrument_logo(
    instrument_id: int,
    request: Request,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
) -> Response:
    try:
        instrument = ledger.user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    png = instrument.logo_png
    if png is None:
        raise HTTPException(status_code=404, detail="No logo for this security")
    etag = f'"{hashlib.sha256(png).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=png, media_type="image/png", headers=headers)


@router.post("/instruments", response_model=PortfolioInstrumentOut)
def add_instrument(
    data: PortfolioInstrumentIn,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        instrument = ensure_instrument(db, data.isin)
    except InvalidIsinError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    if data.yahoo_symbol is not None and instrument.symbol_status == "resolved":
        try:
            ledger.user_instrument(db, user_id, instrument.id, benchmark=False)
        except PortfolioNotFoundError as exc:
            raise HTTPException(
                status_code=403,
                detail="Only someone who holds this security can change its symbol.",
            ) from exc
    if data.yahoo_symbol is not None or instrument.symbol_status == "pending":
        try:
            with new_client() as client:
                if data.yahoo_symbol is None:
                    market_data.resolve_instrument(db, instrument, client=client)
                else:
                    market_data.set_instrument_symbol(
                        db,
                        instrument,
                        data.yahoo_symbol,
                        user_id=user_id,
                        client=client,
                    )
            db.commit()
        except SymbolValidationError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MarketDataError as exc:
            db.rollback()
            if data.yahoo_symbol is not None:
                raise HTTPException(
                    status_code=502,
                    detail="Yahoo could not be reached. Try again later.",
                ) from exc
            log_event(
                logger,
                30,
                "portfolio_symbol_lookup_failed",
                isin=instrument.isin,
                reason=str(exc),
            )
        else:
            if data.yahoo_symbol is None:
                earliest = db.scalar(
                    select(func.min(PortfolioTransaction.occurred_on)).where(
                        PortfolioTransaction.instrument_id == instrument.id
                    )
                )
                _fetch_history_later(
                    db, user_id, [(instrument, earliest)], background_tasks
                )
    return instrument


@router.get(
    "/instruments/{instrument_id}/prices", response_model=PortfolioPriceHistoryOut
)
def get_price_history(
    instrument_id: int,
    start: Optional[date] = None,
    end: Optional[date] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        instrument = ledger.user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    start = max(start or date.min, _shown_from(db, user_id, instrument_id))
    book = PriceBook.load(db, user_id, {instrument_id})
    prices = [
        quote
        for quote in book.observations(instrument_id)
        if quote.on >= start and (end is None or quote.on <= end)
    ]
    return {"instrument": instrument, "prices": prices}


@router.get(
    "/instruments/{instrument_id}/intraday",
    response_model=PortfolioInstrumentIntradayOut,
)
def get_instrument_intraday(
    instrument_id: int,
    range_: Literal["1d", "5d"] = Query("1d", alias="range"),
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        instrument = ledger.user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    symbol = instrument.yahoo_symbol
    if instrument.symbol_status != "resolved" or symbol is None:
        return {"range": range_, "points": []}
    shown_from = _shown_from(db, user_id, instrument_id)
    points = [
        (at, price)
        for at, price in sorted(
            market_data.intraday_series([symbol], range_).get(symbol, [])
        )
        if at.astimezone(market_data.BERLIN).date() >= shown_from
    ]
    if range_ == "1d" and points:
        last_day = points[-1][0].astimezone(market_data.BERLIN).date()
        points = [
            (at, price)
            for at, price in points
            if at.astimezone(market_data.BERLIN).date() == last_day
        ]
    return {
        "range": range_,
        "points": [{"at": at, "price_micros": price} for at, price in points],
    }


def _shown_from(db: Session, user_id: int, instrument_id: int) -> date:
    benchmark = db.scalar(
        select(PortfolioPreference.benchmark_instrument_id).where(
            PortfolioPreference.user_id == user_id
        )
    )
    first_used = min(
        (
            day
            for day in (
                db.scalar(
                    select(func.min(PortfolioTransaction.occurred_on))
                    .where(PortfolioTransaction.user_id == user_id)
                    .where(
                        PortfolioTransaction.instrument_id == instrument_id
                        if benchmark != instrument_id
                        else true()
                    )
                ),
                db.scalar(
                    select(func.min(PortfolioManualPrice.price_date))
                    .where(PortfolioManualPrice.user_id == user_id)
                    .where(PortfolioManualPrice.instrument_id == instrument_id)
                ),
                db.scalar(
                    select(func.min(PortfolioHoldingSnapshot.taken_on))
                    .join(PortfolioHoldingSnapshot.positions)
                    .where(PortfolioHoldingSnapshot.user_id == user_id)
                    .where(
                        PortfolioHoldingSnapshotPosition.instrument_id == instrument_id
                        if benchmark != instrument_id
                        else true()
                    )
                ),
            )
            if day is not None
        ),
        default=local_today(),
    )
    return first_used - _HISTORY_LEAD


@router.put(
    "/instruments/{instrument_id}/manual-prices",
    response_model=PortfolioManualPriceOut,
)
def set_manual_price(
    instrument_id: int,
    data: PortfolioManualPriceIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        ledger.user_instrument(db, user_id, instrument_id, benchmark=False)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    price = db.scalar(
        select(PortfolioManualPrice)
        .where(PortfolioManualPrice.user_id == user_id)
        .where(PortfolioManualPrice.instrument_id == instrument_id)
        .where(PortfolioManualPrice.price_date == data.price_date)
    )
    if price is None:
        price = PortfolioManualPrice(
            user_id=user_id, instrument_id=instrument_id, price_date=data.price_date
        )
        db.add(price)
    price.price_micros = data.price_micros
    db.commit()
    return price


@router.delete(
    "/instruments/{instrument_id}/manual-prices/{price_date}",
    response_model=StatusOut,
)
def delete_manual_price(
    instrument_id: int,
    price_date: date,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    price = db.scalar(
        select(PortfolioManualPrice)
        .where(PortfolioManualPrice.user_id == user_id)
        .where(PortfolioManualPrice.instrument_id == instrument_id)
        .where(PortfolioManualPrice.price_date == price_date)
    )
    if price is None:
        raise HTTPException(status_code=404, detail="Manual price not found")
    db.delete(price)
    db.commit()
    return {"status": "ok"}


def _ledger(db: Session, user_id: int, depot_id: int | None) -> analytics.Ledger:
    if depot_id is not None:
        try:
            ledger.user_account(db, user_id, depot_id)
        except PortfolioNotFoundError as exc:
            raise _not_found(exc) from exc
    return analytics.load_ledger(db, user_id, depot_id)


def _priced_ledger(
    db: Session,
    user_id: int,
    depot_id: int | None = None,
    *,
    live: bool = True,
    since: date | None = None,
) -> tuple[analytics.Ledger, PriceBook, date]:
    today = local_today()
    ledger_ = _ledger(db, user_id, depot_id)
    quotes = analytics.live_quotes(ledger_, today) if live else {}
    book = PriceBook.load(db, user_id, ledger_.instrument_ids, quotes, since)
    return ledger_, book, today


@router.get("/holdings", response_model=PortfolioHoldingsOut)
def get_holdings(
    as_of: Optional[date] = None,
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    today = local_today()
    as_of = min(as_of or today, today)
    ledger_, book, _ = _priced_ledger(
        db, user_id, depot_id, live=as_of == today, since=as_of
    )
    return analytics.holdings(ledger_, book, as_of)


@router.get("/performance", response_model=PortfolioPerformanceOut)
def get_performance(
    start: Optional[date] = None,
    end: Optional[date] = None,
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    preference = db.get(PortfolioPreference, user_id)
    benchmark = (
        db.get(Instrument, preference.benchmark_instrument_id)
        if preference is not None and preference.benchmark_instrument_id
        else None
    )
    ledger_, book, today = _priced_ledger(
        db, user_id, depot_id, live=end is None or end >= local_today()
    )
    result = analytics.performance(ledger_, book, start, min(end or today, today))
    if benchmark is not None:
        result.benchmark = analytics.benchmark_series(
            benchmark,
            analytics.market_splits(db, {benchmark.id}).get(benchmark.id, []),
            PriceBook.load(db, user_id, {benchmark.id}),
            result.start,
            result.end,
            _shown_from(db, user_id, benchmark.id),
        )
    return result


@router.get("/returns", response_model=PortfolioReturnsOut)
def get_returns(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    ledger_, book, today = _priced_ledger(db, user_id, depot_id)
    return analytics.period_returns(ledger_, book, today)


@router.get("/price-on", response_model=PortfolioPriceOnOut)
def get_price_on(
    isin: str = Query(..., max_length=20),
    on: date = Query(...),
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    if depot_id is not None:
        try:
            ledger.user_account(db, user_id, depot_id)
        except PortfolioNotFoundError as exc:
            raise _not_found(exc) from exc
    try:
        isin = normalize_isin(isin)
    except InvalidIsinError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    instrument_id = db.scalar(select(Instrument.id).where(Instrument.isin == isin))
    if instrument_id is None:
        return {"price": None}
    try:
        ledger.user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError:
        return {"price": None}
    quote = PriceBook.load(db, user_id, {instrument_id}).quote(instrument_id, on)
    if quote is None or quote.on < _shown_from(db, user_id, instrument_id):
        return {"price": None}
    holdings_scope = analytics.load_ledger(db, user_id, depot_id)
    scope = analytics.Ledger(
        holdings_scope.transactions,
        holdings_scope.instruments,
        holdings_scope.other_splits,
        analytics.market_splits(db, {instrument_id}),
    )
    ratio = scope.units(instrument_id, quote.on) / scope.units(
        instrument_id, on, depot_id
    )
    price = Decimal(quote.price_micros) * ratio.numerator / ratio.denominator
    return {
        "price": {
            "on": quote.on,
            "price_micros": int(price.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)),
            "source": quote.source,
        }
    }


@router.get("/realized-gains", response_model=PortfolioRealizedGainsOut)
def get_realized_gains(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return analytics.realized_gains(_ledger(db, user_id, depot_id))


@router.get("/dividends", response_model=PortfolioDividendsOut)
def get_dividends(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return analytics.dividends(_ledger(db, user_id, depot_id))


@router.get("/fees-and-taxes", response_model=PortfolioFeesTaxesOut)
def get_fees_and_taxes(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return analytics.fees_and_taxes(_ledger(db, user_id, depot_id))


@router.get("/net-worth", response_model=PortfolioNetWorthOut)
def get_net_worth(
    start: Optional[date] = None,
    end: Optional[date] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    preference = db.get(PortfolioPreference, user_id)
    if preference is None or not (
        preference.expenses_enabled and preference.portfolio_enabled
    ):
        raise HTTPException(
            status_code=409, detail="Net worth needs both expenses and the portfolio."
        )
    ledger_, book, today = _priced_ledger(
        db, user_id, live=end is None or end >= local_today()
    )
    end = min(end or today, today)
    if start is None:
        start = min((txn.occurred_on for txn in ledger_.transactions), default=end)
    start = min(start, end)
    return analytics.net_worth(db, user_id, ledger_, book, start, end)


@router.get("/intraday", response_model=PortfolioIntradayOut)
def get_intraday(
    range_: Literal["1d", "5d"] = Query("1d", alias="range"),
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    ledger_, book, today = _priced_ledger(
        db, user_id, depot_id, since=local_today() - analytics.INTRADAY_WINDOW
    )
    return analytics.intraday(ledger_, book, today, range_)


def _read_upload(files: list[UploadFile]) -> imports.Upload:
    settings = get_settings()
    csvs = [file for file in files if (file.filename or "").lower().endswith(".csv")]
    if len(csvs) > 2:
        raise HTTPException(
            status_code=422,
            detail="Upload one CSV file of bookings and one holdings file at most.",
        )
    contents = [
        _read_upload_limited(
            file,
            max_bytes=settings.csv_import_max_bytes,
            detail=f"CSV file too large (max {settings.csv_import_max_bytes} bytes)",
        )
        for file in csvs
    ]
    try:
        return imports.read_upload(
            contents,
            [(file.filename or "", file.file) for file in files if file not in csvs],
        )
    except imports.UploadRefusedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _new_depot_name(name: Optional[str]) -> Optional[str]:
    if name is not None and not name.strip():
        raise HTTPException(status_code=422, detail="Name the new depot.")
    return name.strip() if name is not None else None


def _open_depot(
    db: Session,
    user_id: int,
    upload: imports.Upload,
    *,
    account_id: Optional[int],
    suggested_account_id: Optional[int] = None,
    new_depot_name: Optional[str],
) -> tuple[imports.routing.Target, PortfolioAccount, bool]:
    try:
        target = imports.choose_depot(
            db,
            user_id,
            upload,
            account_id=account_id,
            suggested_account_id=suggested_account_id,
            new_depot_name=new_depot_name,
        )
        existing = (
            None
            if target.account_id is None
            else db.get(PortfolioAccount, target.account_id)
        )
        had_number = existing is not None and existing.depot_number is not None
        account = imports.open_depot(db, user_id, target)
        number_set = (
            existing is not None and not had_number and account.depot_number is not None
        )
        return target, account, number_set
    except PortfolioNotFoundError as exc:
        db.rollback()
        raise _not_found(exc) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="A depot with this name already exists"
        ) from exc


def _skipped_out(
    skipped: list[imports.SkippedDocument],
) -> list[PortfolioImportSkippedOut]:
    return [
        PortfolioImportSkippedOut(file_name=document.file_name, reason=document.reason)
        for document in skipped
    ]


@router.get(
    "/imports/template.csv",
    response_class=Response,
    dependencies=[Depends(current_user_id)],
)
def get_portfolio_import_template() -> Response:
    return Response(
        content=generic_csv.TEMPLATE,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="portfolio_bookings.csv"'
        },
    )


@router.post("/imports/preview", response_model=PortfolioImportPreviewOut)
def preview_portfolio_import(
    files: list[UploadFile] = File(...),
    account_id: Optional[int] = Form(None),
    suggested_account_id: Optional[int] = Form(None),
    new_depot_name: Optional[str] = Form(None, max_length=120),
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    upload = _read_upload(files)
    with new_client(timeout=_WKN_LOOKUP_TIMEOUT) as client:
        resolved = imports.resolve_wkns(
            db,
            user_id,
            upload,
            lambda wkn: consorsbank.security_for_wkn(client, wkn),
            budget_secs=_WKN_LOOKUP_BUDGET,
        )
    target, account, number_set = _open_depot(
        db,
        user_id,
        upload,
        account_id=account_id,
        suggested_account_id=suggested_account_id,
        new_depot_name=_new_depot_name(new_depot_name),
    )
    try:
        parsed = imports.bind(
            upload,
            account.id,
            target,
            max_rows=get_settings().csv_import_max_rows,
        )
        preview = imports.preview_import(
            db, user_id, parsed, {wkn: found.isin for wkn, found in resolved.items()}
        )
    finally:
        db.rollback()
    rows = []
    for row in preview.rows:
        booking = row.imported.booking
        rows.append(
            PortfolioImportRowOut(
                origin=row.imported.origin,
                source=row.imported.source,
                duplicate=row.duplicate,
                matches_transaction_id=row.matches_transaction_id,
                kind=booking.kind,
                occurred_on=booking.occurred_on,
                isin=booking.isin,
                quantity_e8=booking.quantity_e8,
                price_micros=booking.price_micros,
                gross_cents=booking.gross_cents,
                fee_cents=booking.fee_cents,
                tax_cents=booking.tax_cents,
                net_cents=booking.net_cents,
                note=booking.note,
            )
        )
    return PortfolioImportPreviewOut(
        depot=PortfolioImportDepotOut(
            account_id=target.account_id,
            name=target.name,
            number_ending=imports.routing.number_ending(target.depot_number)
            if target.depot_number
            else None,
            new_name=target.new_name,
            certain=target.certain,
        ),
        holdings=PortfolioImportHoldingsOut(
            taken_on=preview.parsed.holdings.taken_on,
            positions=[
                PortfolioImportHoldingOut(
                    file_name=row.name,
                    wkn=row.wkn,
                    isin=resolved[row.wkn].isin,
                    resolved_name=resolved[row.wkn].name,
                    isin_lookup=resolved[row.wkn].lookup,
                    quantity_e8=row.quantity_e8,
                    cost_cents=row.cost_cents,
                )
                for row in preview.parsed.holdings.rows
            ],
            already_imported=preview.holdings_imported,
        )
        if preview.parsed.holdings
        else None,
        derived=PortfolioImportDerivedOut(
            starting_balances=preview.derived.starting_balances,
            differences=preview.derived.differences,
            missing_shares=preview.derived.missing_shares,
        )
        if preview.derived
        else None,
        rows=rows,
        skipped=_skipped_out(preview.parsed.skipped),
        not_booking_count=preview.parsed.not_booking_count,
        other_depots=[
            PortfolioImportOtherDepotOut(
                number_ending=other.number_ending, document_count=other.document_count
            )
            for other in preview.parsed.other_depots
        ],
        errors=preview.errors,
        new_count=preview.new_count,
        duplicate_count=preview.duplicate_count,
        matched_count=preview.matched_count,
    )


@router.post("/imports/commit", response_model=PortfolioImportResultOut)
def commit_portfolio_import(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    account_id: Optional[int] = Form(None),
    new_depot_name: Optional[str] = Form(None, max_length=120),
    isins: Optional[str] = Form(None),
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    if (account_id is None) == (new_depot_name is None):
        raise HTTPException(status_code=422, detail="Choose a depot.")
    try:
        wkn_isins = _WKN_ISINS.validate_json(isins or "{}")
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail="isins must map WKNs to ISINs"
        ) from exc
    upload = _read_upload(files)
    target, account, number_set = _open_depot(
        db,
        user_id,
        upload,
        account_id=account_id,
        new_depot_name=_new_depot_name(new_depot_name),
    )
    parsed = imports.bind(
        upload, account.id, target, max_rows=get_settings().csv_import_max_rows
    )
    try:
        result = imports.commit_import(db, user_id, parsed, wkn_isins)
        db.commit()
    except PortfolioNotFoundError as exc:
        db.rollback()
        raise _not_found(exc) from exc
    except (imports.ImportRejectedError, LedgerError, InvalidIsinError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This upload was imported meanwhile. Preview it again.",
        ) from exc
    first_booked: dict[str, date] = {}
    for imported in result.imported:
        isin = imported.booking.isin
        if isin is not None:
            day = imported.booking.occurred_on
            first_booked[isin] = min(first_booked.get(isin, day), day)
    if result.holdings is not None and parsed.holdings is not None:
        for isin in result.holdings:
            day = parsed.holdings.taken_on
            first_booked[isin] = min(first_booked.get(isin, day), day)
    log_event(
        logger,
        20,
        "portfolio_import_committed",
        imported=result.imported_count,
        duplicates=result.duplicate_count,
        matched=result.matched_count,
        skipped=len(result.skipped),
    )
    committed = PortfolioImportResultOut(
        account_id=account.id,
        imported_count=result.imported_count,
        holdings_imported=result.holdings is not None,
        duplicate_count=result.duplicate_count,
        matched_count=result.matched_count,
        skipped=_skipped_out(result.skipped),
        transaction_ids=result.transaction_ids,
        snapshot_id=result.snapshot_id,
        depot_created=target.account_id is None,
        depot_number_set=number_set,
    )
    _fetch_history_later(
        db,
        user_id,
        [
            (instrument, first_booked[instrument.isin])
            for instrument in db.scalars(
                select(Instrument).where(Instrument.isin.in_(first_booked))
            )
        ],
        background_tasks,
    )
    return committed


@router.post("/imports/undo", response_model=StatusOut)
def undo_portfolio_import(
    payload: PortfolioImportUndoIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    _save_transaction(
        db,
        lambda: imports.undo_import(
            db,
            user_id,
            payload.account_id,
            transaction_ids=payload.transaction_ids,
            snapshot_id=payload.snapshot_id,
            depot_created=payload.depot_created,
            depot_number_set=payload.depot_number_set,
        ),
    )
    return {"status": "ok"}
