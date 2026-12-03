"""Portfolio: module switches, depots, the booking ledger and manual prices."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from expenses.api.routes import _require_csrf, _require_current_user_id, get_db
from expenses.db.models import (
    PortfolioAccount,
    PortfolioManualPrice,
    PortfolioPreference,
    PortfolioTransaction,
)
from expenses.schemas import (
    PortfolioAccountIn,
    PortfolioAccountOut,
    PortfolioAccountsOut,
    PortfolioManualPriceIn,
    PortfolioManualPriceOut,
    PortfolioManualPricesOut,
    PortfolioPreferencesIn,
    PortfolioPreferencesOut,
    PortfolioTransactionIn,
    PortfolioTransactionOut,
    PortfolioTransactionsOut,
    StatusOut,
)
from expenses.services.portfolio import ledger
from expenses.services.portfolio.instruments import InvalidIsinError
from expenses.services.portfolio.ledger import LedgerError, PortfolioNotFoundError

router = APIRouter(prefix="/api/portfolio")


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
        return PortfolioPreferencesOut(expenses_enabled=True, portfolio_enabled=False)
    return PortfolioPreferencesOut(
        expenses_enabled=preference.expenses_enabled,
        portfolio_enabled=preference.portfolio_enabled,
    )


@router.put("/preferences", response_model=PortfolioPreferencesOut)
def update_preferences(
    data: PortfolioPreferencesIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    preference = db.get(PortfolioPreference, user_id)
    if preference is None:
        preference = PortfolioPreference(user_id=user_id)
        db.add(preference)
    preference.expenses_enabled = data.expenses_enabled
    preference.portfolio_enabled = data.portfolio_enabled
    db.commit()
    return PortfolioPreferencesOut(
        expenses_enabled=preference.expenses_enabled,
        portfolio_enabled=preference.portfolio_enabled,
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
        user_id=user_id, name=data.name, institution=data.institution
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
        account.archived_at = datetime.now(UTC).replace(tzinfo=None)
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
    has_transactions = db.scalar(
        select(PortfolioTransaction.id)
        .where(PortfolioTransaction.account_id == account.id)
        .limit(1)
    )
    if has_transactions is not None:
        raise HTTPException(
            status_code=409,
            detail="This depot has transactions. Archive it, or delete them first.",
        )
    db.delete(account)
    db.commit()
    return {"status": "ok"}


@router.get("/transactions", response_model=PortfolioTransactionsOut)
def list_transactions(
    account_id: Optional[int] = None,
    instrument_id: Optional[int] = None,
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
    return {"transactions": list(db.scalars(query))}


def _save_transaction(db: Session, action) -> PortfolioTransaction | None:
    try:
        result = action()
    except PortfolioNotFoundError as exc:
        db.rollback()
        raise _not_found(exc) from exc
    except (LedgerError, InvalidIsinError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return result


@router.post("/transactions", response_model=PortfolioTransactionOut)
def create_transaction(
    data: PortfolioTransactionIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return _save_transaction(db, lambda: ledger.create_transaction(db, user_id, data))


@router.put("/transactions/{transaction_id}", response_model=PortfolioTransactionOut)
def update_transaction(
    transaction_id: int,
    data: PortfolioTransactionIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    return _save_transaction(
        db, lambda: ledger.update_transaction(db, user_id, transaction_id, data)
    )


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
    """Set the user's price for the instrument on a date, replacing an earlier one."""
    try:
        ledger.user_instrument(db, user_id, instrument_id)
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
