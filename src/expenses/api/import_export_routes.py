import hashlib
import logging
import re
import secrets
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload
from starlette.background import BackgroundTask

from expenses.api.common import (
    APP_VERSION,
    _read_upload_limited,
    _require_csrf,
    _require_current_user_id,
    _require_elevated_admin_context,
    get_db,
    logger,
)
from expenses.core.app_logging import log_event
from expenses.core.clock import local_now
from expenses.core.config import get_settings
from expenses.db.models import Transaction, TransactionType
from expenses.exporters import PortableExportError, PortableExportService
from expenses.importers.legacy_sqlite import LegacySQLiteImportService
from expenses.schemas.csv_import import CSVCommitResponseOut, CSVPreviewResponseOut
from expenses.schemas.legacy_import import (
    LegacySqliteCommitIn,
    LegacySqliteCommitOut,
    LegacySqlitePreviewResponseOut,
)
from expenses.services.categories import CategoryService
from expenses.services.csv_transfer import CSVService
from expenses.services.csv_utils import iter_export_transactions

router = APIRouter()


_SQLITE_IMPORT_TOKEN_RE = re.compile(r"^[A-Za-z0-9-]+_[0-9a-f]{32}$")


def _auth_context_session_key(context) -> str:
    if context.auth_session is not None:
        return str(context.auth_session.id)
    if context.mobile_session is not None:
        return f"mobile-{context.mobile_session.id}"
    raise HTTPException(status_code=401, detail="Authentication required")


def _legacy_sqlite_import_path(token: str) -> Path:
    if not _SQLITE_IMPORT_TOKEN_RE.fullmatch(token):
        raise HTTPException(status_code=400, detail="Invalid import token")
    base = get_settings().sqlite_import_dir
    path = (base / f"legacy_{token}.db").resolve()
    if base != path.parent:
        raise HTTPException(status_code=400, detail="Invalid import token")
    return path


def _csv_export_response(
    db: Session,
    *,
    conditions: list,
    log_event_name: str,
) -> StreamingResponse:
    conditions = [*conditions, Transaction.deleted_at.is_(None)]
    timestamp = local_now().strftime("%Y%m%d_%H%M%S")
    filename = f"expenses_export_{timestamp}.csv"
    log_event(
        logger,
        logging.INFO,
        log_event_name,
        filename=filename,
        transactions_count=db.scalar(
            select(func.count(Transaction.id)).where(*conditions)
        ),
    )
    # Streamed in batches so a large ledger is never held in memory at once.
    transactions = db.scalars(
        select(Transaction)
        .options(joinedload(Transaction.category))
        .where(*conditions)
        .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        .execution_options(yield_per=500)
    )
    return StreamingResponse(
        iter_export_transactions(transactions),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/api/export/csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def api_export_user_csv(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return _csv_export_response(
        db,
        conditions=[Transaction.user_id == user_id],
        log_event_name="user_csv_export_downloaded",
    )


@router.get(
    "/api/export/portable.zip",
    response_class=FileResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
def api_export_user_portable_zip(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    timestamp = local_now().strftime("%Y%m%d_%H%M%S")
    filename = f"expenses_portable_export_{timestamp}.zip"
    with tempfile.NamedTemporaryFile(
        prefix="expenses_portable_export_",
        suffix=".zip",
        delete=False,
    ) as export_file:
        export_path = Path(export_file.name)

    try:
        manifest = PortableExportService(db, user_id=user_id).write_zip(
            export_path,
            app_version=APP_VERSION,
        )
    except PortableExportError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    datasets = manifest["datasets"]
    dataset_counts = {
        name: metadata["row_count"] for name, metadata in datasets.items()
    }
    attachments = manifest["attachments"]
    log_event(
        logger,
        logging.INFO,
        "user_portable_export_downloaded",
        filename=filename,
        size_bytes=export_path.stat().st_size,
        dataset_counts=dataset_counts,
        attachment_count=attachments["included_count"],
    )
    return FileResponse(
        export_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(export_path.unlink, missing_ok=True),
    )


@router.get(
    "/api/admin/export-csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def api_admin_export_all_transactions(request: Request, db: Session = Depends(get_db)):
    _require_elevated_admin_context(request, db)
    _require_current_user_id(request, db)
    return _csv_export_response(
        db,
        conditions=[],
        log_event_name="admin_csv_export_downloaded",
    )


@router.post("/api/import/csv/preview", response_model=CSVPreviewResponseOut)
def api_import_csv_preview(
    request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)

    settings = get_settings()
    try:
        content_bytes = _read_upload_limited(
            file,
            max_bytes=settings.csv_import_max_bytes,
            detail=f"CSV file too large (max {settings.csv_import_max_bytes} bytes)",
        )
        content = content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        log_event(
            logger,
            logging.WARNING,
            "csv_import_preview_failed",
            filename=file.filename,
            reason="invalid_utf8",
        )
        raise HTTPException(status_code=400, detail="Invalid UTF-8 CSV file") from exc

    rows, errors = CSVService(db, user_id=user_id).preview(
        content, max_rows=settings.csv_import_max_rows
    )
    log_event(
        logger,
        logging.INFO,
        "csv_import_preview_completed",
        filename=file.filename,
        rows_count=len(rows),
        errors_count=len(errors),
        csv_sha256=hashlib.sha256(content_bytes).hexdigest(),
        csv_bytes=len(content_bytes),
    )
    return {
        "rows": [
            {
                "date": row["date"].isoformat(),
                "type": row["type"],
                "is_reimbursement": row["is_reimbursement"],
                "amount_cents": row["amount_cents"],
                "category": row["category"],
                "title": row["title"],
                "description": row["description"],
                "category_id": row["category_id"],
            }
            for row in rows
        ],
        "errors": errors,
    }


@router.post("/api/import/csv/commit", response_model=CSVCommitResponseOut)
def api_import_csv_commit(
    request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)

    settings = get_settings()
    try:
        content_bytes = _read_upload_limited(
            file,
            max_bytes=settings.csv_import_max_bytes,
            detail=f"CSV file too large (max {settings.csv_import_max_bytes} bytes)",
        )
        content = content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        log_event(
            logger,
            logging.WARNING,
            "csv_import_commit_failed",
            filename=file.filename,
            reason="invalid_utf8",
        )
        raise HTTPException(status_code=400, detail="Invalid UTF-8 CSV file") from exc

    try:
        count = CSVService(db, user_id=user_id).commit(
            content, max_rows=settings.csv_import_max_rows
        )
    except ValueError as exc:
        log_event(
            logger,
            logging.WARNING,
            "csv_import_commit_failed",
            filename=file.filename,
            reason=str(exc),
            csv_sha256=hashlib.sha256(content_bytes).hexdigest(),
            csv_bytes=len(content_bytes),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_event(
        logger,
        logging.INFO,
        "csv_import_commit_completed",
        filename=file.filename,
        imported_count=count,
        csv_sha256=hashlib.sha256(content_bytes).hexdigest(),
        csv_bytes=len(content_bytes),
    )
    return {"imported_count": count}


@router.post(
    "/api/import/sqlite/preview",
    response_model=LegacySqlitePreviewResponseOut,
)
def api_import_sqlite_preview(
    request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)
):
    admin_context = _require_elevated_admin_context(request, db)
    user_id = admin_context.user.id
    session_key = _auth_context_session_key(admin_context)
    _require_csrf(request, db)

    if not file.filename or not file.filename.endswith(".db"):
        raise HTTPException(status_code=400, detail="Please upload a .db file")

    settings = get_settings()
    content = _read_upload_limited(
        file,
        max_bytes=settings.sqlite_import_max_bytes,
        detail=f"DB file too large (max {settings.sqlite_import_max_bytes} bytes)",
    )
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")

    import_token = f"{session_key}_{secrets.token_hex(16)}"
    legacy_path = _legacy_sqlite_import_path(import_token)
    legacy_path.write_bytes(content)

    try:
        preview = LegacySQLiteImportService(db, user_id=user_id).preview(legacy_path)
    except ValueError as exc:
        legacy_path.unlink(missing_ok=True)
        log_event(
            logger,
            logging.WARNING,
            "legacy_sqlite_preview_failed",
            filename=file.filename,
            size_bytes=len(content),
            sqlite_sha256=hashlib.sha256(content).hexdigest(),
            reason=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    categories = CategoryService(db, user_id=user_id).list_all()
    log_event(
        logger,
        logging.INFO,
        "legacy_sqlite_preview_completed",
        filename=file.filename,
        size_bytes=len(content),
        sqlite_sha256=hashlib.sha256(content).hexdigest(),
        transactions_count=preview.transactions_count,
        recurring_count=preview.recurring_count,
        warnings_count=len(preview.warnings),
    )
    return {
        "token": import_token,
        "preview": {
            "transactions_count": preview.transactions_count,
            "recurring_count": preview.recurring_count,
            "min_transaction_date": preview.min_transaction_date.isoformat()
            if preview.min_transaction_date
            else None,
            "max_transaction_date": preview.max_transaction_date.isoformat()
            if preview.max_transaction_date
            else None,
            "non_midnight_transaction_times": preview.non_midnight_transaction_times,
            "warnings": preview.warnings,
            "mapping_rows": [
                {
                    "idx": row.idx,
                    "legacy_type": row.legacy_type.value,
                    "legacy_category": row.legacy_category,
                    "transaction_count": row.transaction_count,
                    "suggested_category_id": row.suggested_category_id,
                    "suggested_category_name": row.suggested_category_name,
                }
                for row in preview.mapping_rows
            ],
            "recurring_rows": [
                {
                    "description": row.description,
                    "legacy_type": row.legacy_type.value,
                    "legacy_category": row.legacy_category,
                    "amount_cents": row.amount_cents,
                    "start_date": row.start_date.isoformat(),
                    "recurrence_type": row.recurrence_type,
                    "interval": row.interval,
                    "last_processed_date": row.last_processed_date.isoformat()
                    if row.last_processed_date
                    else None,
                    "computed_next_occurrence": row.computed_next_occurrence.isoformat()
                    if row.computed_next_occurrence
                    else None,
                }
                for row in preview.recurring_rows
            ],
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
            }
            for category in categories
        ],
    }


@router.post("/api/import/sqlite/commit", response_model=LegacySqliteCommitOut)
def api_import_sqlite_commit(
    data: LegacySqliteCommitIn, request: Request, db: Session = Depends(get_db)
):
    admin_context = _require_elevated_admin_context(request, db)
    user_id = admin_context.user.id
    session_key = _auth_context_session_key(admin_context)
    _require_csrf(request, db)

    legacy_path = _legacy_sqlite_import_path(data.token)
    token_owner_session, _, _ = data.token.partition("_")
    if token_owner_session != session_key:
        raise HTTPException(
            status_code=403,
            detail="Import preview belongs to a different elevated session.",
        )

    if not legacy_path.exists():
        raise HTTPException(
            status_code=400, detail="Import file not found; please re-upload."
        )

    mapping_targets: dict[tuple[TransactionType, str], str] = {}
    for item in data.mapping_targets:
        legacy_category = item.legacy_category.strip()
        if not legacy_category:
            raise HTTPException(status_code=400, detail="Missing legacy category")
        if item.target == "discard":
            target = "discard"
        elif item.target == "existing":
            if item.existing_category_id is None:
                raise HTTPException(
                    status_code=400, detail="Missing existing_category_id"
                )
            target = f"existing:{item.existing_category_id}"
        else:
            target = "create"
        mapping_targets[(item.legacy_type, legacy_category)] = target

    try:
        result = LegacySQLiteImportService(db, user_id=user_id).commit(
            legacy_path,
            mapping_targets=mapping_targets,
            import_recurring_rules=data.options.import_recurring_rules,
            recurring_auto_post=data.options.recurring_auto_post,
            link_recurring_transactions=data.options.link_recurring_transactions,
            preserve_time_in_title=data.options.preserve_time_in_title,
        )
    except ValueError as exc:
        log_event(
            logger,
            logging.WARNING,
            "legacy_sqlite_commit_failed",
            reason=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        legacy_path.unlink(missing_ok=True)

    log_event(
        logger,
        logging.INFO,
        "legacy_sqlite_commit_completed",
        **result,
    )
    return {"result": result}
