import hashlib
import logging
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from sqlalchemy.orm import Session

from expenses.api.common import (
    _read_upload_limited,
    _require_csrf,
    _require_current_user_id,
    get_db,
    logger,
)
from expenses.core.app_logging import log_event
from expenses.core.config import get_settings
from expenses.schemas.reconciliation import (
    BankAcceptSuggestionsIn,
    BankAcceptSuggestionsOut,
    BankAccountsResponseOut,
    BankIgnoreOpenIn,
    BankIgnoreOpenOut,
    BankReconciliationResponseOut,
    BankRowActionResponseOut,
    BankRowCandidatesOut,
    BankRowIgnoreIn,
    BankRowMatchIn,
    BankRowReopenIn,
    BankRowsPageOut,
    BankRowsReopenIn,
    BankStatementImportResponseOut,
    BankStatementPreviewResponseOut,
    BankTransactionCreateIn,
)
from expenses.services.bank_reconciliation import (
    BankReconciliationService,
    BankRowAlreadyResolvedError,
    BankRowChangedError,
    BankRowNotFoundError,
)

router = APIRouter()


@router.get("/api/reconciliation", response_model=BankReconciliationResponseOut)
def api_bank_reconciliation(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return BankReconciliationService(db, user_id=user_id).reconciliation()


@router.get("/api/reconciliation/bank-rows", response_model=BankRowsPageOut)
def api_bank_rows(
    request: Request,
    view: Literal["open", "resolved"] = "open",
    outcome: Optional[Literal["matched", "created", "ignored"]] = None,
    account: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    return BankReconciliationService(db, user_id=user_id).list_rows(
        view=view, outcome=outcome, account=account, page=page, limit=limit
    )


@router.get("/api/reconciliation/accounts", response_model=BankAccountsResponseOut)
def api_bank_accounts(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return BankReconciliationService(db, user_id=user_id).accounts()


@router.get(
    "/api/reconciliation/bank-rows/{row_id:int}/candidates",
    response_model=BankRowCandidatesOut,
)
def api_bank_row_candidates(
    row_id: int,
    request: Request,
    query: str = "",
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    try:
        items = BankReconciliationService(db, user_id=user_id).search_candidates(
            row_id, query=query, limit=limit
        )
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"items": items}


@router.post(
    "/api/reconciliation/bank-rows/accept-suggestions",
    response_model=BankAcceptSuggestionsOut,
)
def api_accept_bank_row_suggestions(
    data: BankAcceptSuggestionsIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    accepted = BankReconciliationService(db, user_id=user_id).accept_suggestions(
        data.row_ids
    )
    return {
        "matches": [
            {"row_id": row_id, "transaction_id": transaction_id}
            for row_id, transaction_id in accepted
        ]
    }


@router.post(
    "/api/reconciliation/bank-rows/ignore-open", response_model=BankIgnoreOpenOut
)
def api_ignore_open_bank_rows(
    data: BankIgnoreOpenIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    row_ids = BankReconciliationService(db, user_id=user_id).ignore_open(data.account)
    return {"row_ids": row_ids}


@router.post(
    "/api/reconciliation/commerzbank-csv/preview",
    response_model=BankStatementPreviewResponseOut,
)
def api_preview_commerzbank_csv_reconciliation(
    request: Request,
    account_label: str = Form("Commerzbank"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    settings = get_settings()
    content = _read_upload_limited(
        file,
        max_bytes=settings.bank_csv_import_max_bytes,
        detail=f"CSV file too large (max {settings.bank_csv_import_max_bytes} bytes)",
    )
    service = BankReconciliationService(db, user_id=user_id)
    preview = service.preview_commerzbank_csv(
        content, account_label=account_label, max_rows=settings.bank_csv_import_max_rows
    )
    log_event(
        logger,
        logging.INFO,
        "bank_reconciliation_preview_completed",
        filename=file.filename,
        rows_count=len(preview["rows"]),
        errors_count=len(preview["errors"]),
        duplicate_count=preview["duplicate_count"],
        csv_sha256=hashlib.sha256(content).hexdigest(),
    )
    return preview


@router.post(
    "/api/reconciliation/commerzbank-csv/commit",
    response_model=BankStatementImportResponseOut,
)
def api_commit_commerzbank_csv_reconciliation(
    request: Request,
    account_label: str = Form("Commerzbank"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    settings = get_settings()
    content = _read_upload_limited(
        file,
        max_bytes=settings.bank_csv_import_max_bytes,
        detail=f"CSV file too large (max {settings.bank_csv_import_max_bytes} bytes)",
    )
    service = BankReconciliationService(db, user_id=user_id)
    try:
        result = service.import_commerzbank_csv(
            content,
            account_label=account_label,
            max_rows=settings.bank_csv_import_max_rows,
        )
    except ValueError as exc:
        log_event(
            logger,
            logging.WARNING,
            "bank_reconciliation_import_failed",
            filename=file.filename,
            reason=str(exc),
            csv_sha256=hashlib.sha256(content).hexdigest(),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_event(
        logger,
        logging.INFO,
        "bank_reconciliation_import_completed",
        filename=file.filename,
        imported_count=result["imported_count"],
        duplicate_count=result["duplicate_count"],
        csv_sha256=hashlib.sha256(content).hexdigest(),
    )
    return result


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/accept-suggestion",
    response_model=BankRowActionResponseOut,
)
def api_accept_bank_row_suggestion(
    row_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = BankReconciliationService(
            db, user_id=user_id
        ).accept_suggestion(row_id)
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "transaction_id": transaction_id}


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/review",
    response_model=BankRowActionResponseOut,
)
def api_review_bank_row(row_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BankReconciliationService(db, user_id=user_id).ignore(row_id, None)
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/ignore",
    response_model=BankRowActionResponseOut,
)
def api_ignore_bank_row(
    row_id: int,
    data: BankRowIgnoreIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BankReconciliationService(db, user_id=user_id).ignore(row_id, data.reason)
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post(
    "/api/reconciliation/bank-rows/reopen",
    response_model=BankRowActionResponseOut,
    include_in_schema=False,
)
def api_reopen_bank_rows(
    data: BankRowsReopenIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    BankReconciliationService(db, user_id=user_id).reopen_many(data.rows)
    return {"status": "ok"}


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/reopen",
    response_model=BankRowActionResponseOut,
)
def api_reopen_bank_row(
    row_id: int,
    request: Request,
    payload: Optional[BankRowReopenIn] = None,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        payload = payload or BankRowReopenIn()
        BankReconciliationService(db, user_id=user_id).reopen(
            row_id,
            trash_created_transaction=payload.trash_created_transaction,
            expected_resolution=payload.expected_resolution,
            expected_transaction_id=payload.expected_transaction_id,
            restore_amount_cents=payload.restore_amount_cents,
        )
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowChangedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/match-transaction",
    response_model=BankRowActionResponseOut,
)
def api_match_bank_row_transaction(
    row_id: int,
    payload: BankRowMatchIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        previous_amount_cents = BankReconciliationService(
            db, user_id=user_id
        ).match_transaction(
            row_id,
            payload.transaction_id,
            update_amount_to_bank=payload.update_amount_to_bank,
            resolution=payload.resolution,
        )
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "ok",
        "transaction_id": payload.transaction_id,
        "previous_amount_cents": previous_amount_cents,
    }


@router.post(
    "/api/reconciliation/bank-rows/{row_id:int}/create-transaction",
    response_model=BankRowActionResponseOut,
)
def api_create_transaction_from_bank_row(
    row_id: int,
    request: Request,
    payload: Optional[BankTransactionCreateIn] = None,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = BankReconciliationService(
            db, user_id=user_id
        ).create_transaction(row_id, payload)
    except BankRowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BankRowAlreadyResolvedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "transaction_id": transaction_id}
