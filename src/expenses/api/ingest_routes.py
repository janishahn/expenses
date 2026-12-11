import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from expenses.api.common import get_db, logger
from expenses.auth import lookup_user_ingest_token, touch_user_ingest_token
from expenses.core.app_logging import log_event, read_captured_request_body
from expenses.core.config import get_settings
from expenses.db.models import UserIngestToken
from expenses.schemas.ingest import IngestTransactionIn, IngestTransactionOut
from expenses.services.ingest import (
    IngestCategoryAmbiguous,
    IngestCategoryNotFound,
    IngestService,
)

router = APIRouter()


def _parse_ingest_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = token.strip()
    if not token:
        return None
    return token


def _require_ingest_token(request: Request, db: Session) -> UserIngestToken:
    raw_token = _parse_ingest_bearer_token(request)
    if raw_token is None:
        raise HTTPException(
            status_code=401,
            detail="Missing ingest bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    ingest_token = lookup_user_ingest_token(db, raw_token)
    if ingest_token is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid ingest bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return ingest_token


@router.post("/api/ingest", response_model=IngestTransactionOut, status_code=201)
async def api_ingest(
    data: IngestTransactionIn, request: Request, db: Session = Depends(get_db)
):
    ingest_token = _require_ingest_token(request, db)
    user_id = ingest_token.user_id
    payload_fields = await read_captured_request_body(request, get_settings())
    try:
        touch_user_ingest_token(ingest_token)
        result = await run_in_threadpool(
            IngestService(db, user_id=user_id).ingest_expense, data
        )
    except IngestCategoryNotFound as exc:
        log_event(
            logger,
            logging.WARNING,
            "ingest_request_rejected",
            reason="category_not_found",
            **(payload_fields or {}),
        )
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IngestCategoryAmbiguous as exc:
        log_event(
            logger,
            logging.WARNING,
            "ingest_request_rejected",
            reason="category_ambiguous",
            **(payload_fields or {}),
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        log_event(
            logger,
            logging.WARNING,
            "ingest_request_rejected",
            reason="invalid_payload",
            **(payload_fields or {}),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    txn = result.transaction
    ingest_fields = {
        key: value
        for key, value in dict(txn._ingest_log_fields).items()
        if key != "category_input"
    }
    log_event(
        logger,
        logging.INFO,
        "ingest_request_succeeded",
        transaction_id=txn.id,
        **ingest_fields,
        **(payload_fields or {}),
    )
    return IngestTransactionOut(
        id=txn.id,
        date=txn.date,
        occurred_at=txn.occurred_at,
        type="expense",
        amount_cents=txn.amount_cents,
        category=txn.category.name,
        title=txn.title or "",
        latitude=float(txn.latitude) if txn.latitude is not None else None,
        longitude=float(txn.longitude) if txn.longitude is not None else None,
        location_status=result.location_status,
    )
