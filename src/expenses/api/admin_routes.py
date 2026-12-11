import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import TypedDict

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from expenses.api.common import (
    APP_VERSION,
    _request_is_https,
    _require_csrf,
    _require_elevated_admin_context,
    get_db,
    logger,
)
from expenses.core.app_logging import (
    build_log_query,
    environment_label,
    log_event,
    log_file_info,
    query_logs,
)
from expenses.core.clock import local_now, local_today, utc_now
from expenses.core.config import get_settings
from expenses.core.localization import translate
from expenses.db.models import RecurringRule, Transaction, User
from expenses.schemas.admin import (
    AdminInfoOut,
    AdminLogsResponseOut,
    AdminPurgeDeletedIn,
    AdminPurgeDeletedOut,
    AdminPurgeDeletedPreviewOut,
    AdminRebuildRollupsOut,
    AdminRecurringCatchUpOut,
    AdminSystemHealthOut,
    SystemHealthValidationOverrideOut,
)
from expenses.services import rebuild_monthly_rollups
from expenses.services.recurring_rules import RecurringRuleService
from expenses.services.transactions import TransactionService

router = APIRouter()


ADMIN_SYSTEM_HEALTH_OVERRIDE_COOKIE = "expenses_admin_system_health_override"


class _SystemHealthProfile(TypedDict):
    cpu_temp_celsius: float
    cpu_load_percent: float
    ram_used_bytes: int
    ram_total_bytes: int
    disk_total_bytes: int
    disk_free_bytes: int


ADMIN_SYSTEM_HEALTH_VALIDATION_PROFILES: dict[str, _SystemHealthProfile] = {
    "healthy": {
        "cpu_temp_celsius": 55.1,
        "cpu_load_percent": 20.2,
        "ram_used_bytes": 2_000_000_000,
        "ram_total_bytes": 4_000_000_000,
        "disk_total_bytes": 10_000_000_000,
        "disk_free_bytes": 3_200_000_000,
    },
    "warm": {
        "cpu_temp_celsius": 64.4,
        "cpu_load_percent": 72.1,
        "ram_used_bytes": 2_600_000_000,
        "ram_total_bytes": 4_000_000_000,
        "disk_total_bytes": 10_000_000_000,
        "disk_free_bytes": 1_600_000_000,
    },
    "critical": {
        "cpu_temp_celsius": 55.1,
        "cpu_load_percent": 20.2,
        "ram_used_bytes": 2_000_000_000,
        "ram_total_bytes": 4_000_000_000,
        "disk_total_bytes": 10_000_000_000,
        "disk_free_bytes": 800_000_000,
    },
}


def _admin_system_health_override_profile(request: Request) -> str | None:
    profile = request.cookies.get(ADMIN_SYSTEM_HEALTH_OVERRIDE_COOKIE)
    if profile not in ADMIN_SYSTEM_HEALTH_VALIDATION_PROFILES:
        return None
    return profile


def _serialize_admin_system_health_override(
    profile: str, db_size_bytes: int, receipts_size_bytes: int
) -> dict[str, float | int | str | None]:
    fixture = ADMIN_SYSTEM_HEALTH_VALIDATION_PROFILES[profile]
    disk_total_bytes = int(fixture["disk_total_bytes"])
    disk_free_bytes = int(fixture["disk_free_bytes"])
    _, status_reason = _system_health_status(
        disk_free_bytes / disk_total_bytes, fixture["cpu_temp_celsius"]
    )
    return {
        "cpu_temp_celsius": fixture["cpu_temp_celsius"],
        "cpu_load_percent": fixture["cpu_load_percent"],
        "ram_used_bytes": int(fixture["ram_used_bytes"]),
        "ram_total_bytes": int(fixture["ram_total_bytes"]),
        "disk_used_bytes": max(0, disk_total_bytes - disk_free_bytes),
        "disk_total_bytes": disk_total_bytes,
        "disk_free_bytes": disk_free_bytes,
        "db_size_bytes": int(db_size_bytes),
        "receipts_size_bytes": int(receipts_size_bytes),
        "status": profile,
        "status_reason": status_reason,
    }


def _system_health_status(
    free_ratio: float, cpu_temp_celsius: float | None
) -> tuple[str, str | None]:
    for status, min_free_ratio, max_temp in (
        ("critical", 0.1, 80),
        ("warm", 0.2, 70),
    ):
        reasons = []
        if free_ratio < min_free_ratio:
            reasons.append(
                translate(
                    "Less than {percent} % disk space free",
                    percent=round(min_free_ratio * 100),
                )
            )
        if cpu_temp_celsius is not None and cpu_temp_celsius > max_temp:
            reasons.append(
                translate("CPU above {temperature} °C", temperature=max_temp)
            )
        if reasons:
            return status, ", ".join(reasons)
    return "healthy", None


def _set_admin_system_health_override_cookie(
    response: Response, request: Request, profile: str
) -> None:
    response.set_cookie(
        key=ADMIN_SYSTEM_HEALTH_OVERRIDE_COOKIE,
        value=profile,
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
        path="/",
    )


def _clear_admin_system_health_override_cookie(
    response: Response, request: Request
) -> None:
    response.delete_cookie(
        key=ADMIN_SYSTEM_HEALTH_OVERRIDE_COOKIE,
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
        path="/",
    )


def _rebuild_rollups_for_all_users(db: Session) -> int:
    user_ids = [int(row.id) for row in db.execute(select(User.id)).all()]
    for user_id in user_ids:
        rebuild_monthly_rollups(db, user_id=user_id)
    return len(user_ids)


def _purge_deleted_for_all_users(db: Session, cutoff_date: datetime) -> tuple[int, int]:
    user_ids = [int(row.id) for row in db.execute(select(User.id)).all()]
    deleted_count = 0
    deleted_attachments = 0
    for user_id in user_ids:
        count, attachments = TransactionService(
            db, user_id=user_id
        ).purge_deleted_before(cutoff_date)
        deleted_count += count
        deleted_attachments += attachments
    return deleted_count, deleted_attachments


def _db_path_from_url(url: str) -> Path | None:
    for prefix in ("sqlite+pysqlite:///", "sqlite:///"):
        if url.startswith(prefix):
            return Path(url[len(prefix) :]).resolve()
    return None


@router.get("/api/admin/info", response_model=AdminInfoOut)
def api_admin_info(request: Request, db: Session = Depends(get_db)):
    _require_elevated_admin_context(request, db)
    settings = get_settings()
    db_path = (
        _db_path_from_url(settings.database_url) or Path("data/expenses.db").resolve()
    )
    db_size_bytes = db_path.stat().st_size if db_path.exists() else 0
    db_modified = (
        datetime.fromtimestamp(db_path.stat().st_mtime) if db_path.exists() else None
    )
    log_info = log_file_info(settings)
    users_count = int(db.scalar(select(func.count(User.id))) or 0)
    return {
        "app_version": APP_VERSION,
        "environment": environment_label(),
        "db_path": str(db_path),
        "db_size_mb": round(db_size_bytes / (1024 * 1024), 2) if db_size_bytes else 0,
        "db_modified": db_modified.isoformat() if db_modified else None,
        "log_path": log_info["path"],
        "log_size_mb": round(log_info["size_bytes"] / (1024 * 1024), 2)
        if log_info["size_bytes"]
        else 0,
        "log_modified": log_info["modified_at"],
        "log_retained_files": log_info["retained_files"],
        "users_count": users_count,
    }


@router.get("/api/admin/logs", response_model=AdminLogsResponseOut)
def api_admin_logs(
    request: Request,
    db: Session = Depends(get_db),
    limit: int = 50,
    cursor: str | None = None,
    level: str | None = None,
    event: str | None = None,
    request_id: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    error_only: bool = False,
    since: str | None = None,
    q: str | None = None,
):
    _require_elevated_admin_context(request, db)
    try:
        query = build_log_query(
            limit=limit,
            cursor=cursor,
            level=level,
            event=event,
            request_id=request_id,
            path=path,
            status_code=status_code,
            error_only=error_only,
            since=since,
            q=q,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = query_logs(get_settings(), query)
    return {"entries": result.entries, "next_cursor": result.next_cursor}


@router.get("/api/admin/system-health", response_model=AdminSystemHealthOut)
def api_admin_system_health(request: Request, db: Session = Depends(get_db)):
    _require_elevated_admin_context(request, db)
    try:
        import psutil
    except ImportError:
        psutil = None

    settings = get_settings()
    data_dir = Path(os.getenv("EXPENSES_DATA_DIR", "./data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(data_dir)

    cpu_temp_celsius: float | None = None
    thermal_path = Path("/sys/class/thermal/thermal_zone0/temp")
    if thermal_path.exists():
        raw = thermal_path.read_text(encoding="utf-8").strip()
        if raw:
            try:
                cpu_temp_celsius = int(raw) / 1000.0
            except ValueError:
                cpu_temp_celsius = None

    if psutil is not None:
        cpu_load_percent = float(psutil.cpu_percent(interval=0.1))
        ram = psutil.virtual_memory()
        ram_used_bytes = int(ram.used)
        ram_total_bytes = int(ram.total)
    else:
        cpu_count = os.cpu_count() or 1
        load1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
        cpu_load_percent = float(min(100.0, max(0.0, load1 / cpu_count * 100)))
        if hasattr(os, "sysconf"):
            try:
                page_size = int(os.sysconf("SC_PAGE_SIZE"))
                total_pages = int(os.sysconf("SC_PHYS_PAGES"))
                available_pages = int(os.sysconf("SC_AVPHYS_PAGES"))
                ram_total_bytes = page_size * total_pages
                ram_used_bytes = max(0, ram_total_bytes - page_size * available_pages)
            except (ValueError, OSError):
                ram_total_bytes = 0
                ram_used_bytes = 0
        else:
            ram_total_bytes = 0
            ram_used_bytes = 0

    db_path = (
        _db_path_from_url(settings.database_url) or Path("data/expenses.db").resolve()
    )
    db_size_bytes = db_path.stat().st_size if db_path.exists() else 0

    receipts_size_bytes = 0
    if settings.receipts_dir.exists():
        receipts_size_bytes = sum(
            path.stat().st_size
            for path in settings.receipts_dir.rglob("*")
            if path.is_file()
        )

    validation_profile = _admin_system_health_override_profile(request)
    if validation_profile is not None:
        return _serialize_admin_system_health_override(
            validation_profile, db_size_bytes, receipts_size_bytes
        )

    free_ratio = disk.free / disk.total if disk.total else 0
    status, status_reason = _system_health_status(free_ratio, cpu_temp_celsius)

    return {
        "cpu_temp_celsius": cpu_temp_celsius,
        "cpu_load_percent": cpu_load_percent,
        "ram_used_bytes": ram_used_bytes,
        "ram_total_bytes": ram_total_bytes,
        "disk_used_bytes": int(disk.used),
        "disk_total_bytes": int(disk.total),
        "disk_free_bytes": int(disk.free),
        "db_size_bytes": int(db_size_bytes),
        "receipts_size_bytes": int(receipts_size_bytes),
        "status": status,
        "status_reason": status_reason,
    }


@router.get(
    "/api/admin/system-health/validation-override",
    response_model=SystemHealthValidationOverrideOut,
)
def api_admin_system_health_validation_override_status(
    request: Request,
    db: Session = Depends(get_db),
):
    _require_elevated_admin_context(request, db)
    return {"profile": _admin_system_health_override_profile(request)}


@router.post(
    "/api/admin/system-health/validation-override",
    response_model=SystemHealthValidationOverrideOut,
)
def api_set_admin_system_health_validation_override(
    data: dict[str, str],
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    _require_elevated_admin_context(request, db)
    _require_csrf(request, db)
    profile = str(data.get("profile", "")).lower()
    if profile not in ADMIN_SYSTEM_HEALTH_VALIDATION_PROFILES:
        raise HTTPException(
            status_code=400,
            detail="Invalid profile. Use healthy, warm, or critical.",
        )
    _set_admin_system_health_override_cookie(response, request, profile)
    return {"profile": profile}


@router.delete(
    "/api/admin/system-health/validation-override",
    response_model=SystemHealthValidationOverrideOut,
)
def api_clear_admin_system_health_validation_override(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    _require_elevated_admin_context(request, db)
    _require_csrf(request, db)
    _clear_admin_system_health_override_cookie(response, request)
    return {"profile": None}


@router.get(
    "/api/admin/download-db",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def api_admin_download_db(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    _require_elevated_admin_context(request, db)
    settings = get_settings()
    db_path = (
        _db_path_from_url(settings.database_url) or Path("data/expenses.db").resolve()
    )
    if not db_path.exists():
        raise HTTPException(status_code=404, detail="Database not found")

    timestamp = local_now().strftime("%Y%m%d_%H%M%S")
    filename = f"expenses_backup_{timestamp}.db"
    log_event(
        logger,
        logging.INFO,
        "admin_database_backup_downloaded",
        filename=filename,
        size_bytes=db_path.stat().st_size,
    )

    if settings.database_url.startswith("sqlite"):
        with tempfile.NamedTemporaryFile(
            prefix="expenses_backup_",
            suffix=".db",
            delete=False,
        ) as snapshot_file:
            snapshot_path = Path(snapshot_file.name)

        backup_complete = False
        source: sqlite3.Connection | None = None
        destination: sqlite3.Connection | None = None
        try:
            source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            destination = sqlite3.connect(snapshot_path)
            source.backup(destination)
            backup_complete = True
        finally:
            if destination is not None:
                destination.close()
            if source is not None:
                source.close()
            if not backup_complete:
                snapshot_path.unlink(missing_ok=True)

        return FileResponse(
            snapshot_path,
            media_type="application/octet-stream",
            filename=filename,
            background=BackgroundTask(snapshot_path.unlink, missing_ok=True),
        )

    def iter_file(path: Path, chunk_size: int = 1024 * 1024):
        with open(path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(
        iter_file(db_path),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/admin/balance-anchors", include_in_schema=False)
@router.put("/api/admin/balance-anchors/{anchor_id}", include_in_schema=False)
@router.delete("/api/admin/balance-anchors/{anchor_id}", include_in_schema=False)
def api_admin_balance_anchors_removed(anchor_id: int | None = None):  # noqa: ARG001 - FastAPI matches the path parameter.
    raise HTTPException(
        status_code=404,
        detail="Admin balance anchors were removed. Use /api/settings/balance-anchors.",
    )


@router.post("/api/admin/purge-deleted", response_model=AdminPurgeDeletedOut)
def api_purge_deleted(
    data: AdminPurgeDeletedIn, request: Request, db: Session = Depends(get_db)
):
    _require_elevated_admin_context(request, db)
    _require_csrf(request, db)
    days = data.days
    cutoff_date = utc_now() - timedelta(days=days)
    deleted_count, deleted_attachments = _purge_deleted_for_all_users(db, cutoff_date)
    log_event(
        logger,
        logging.INFO,
        "admin_purge_deleted_completed",
        days=days,
        deleted_transactions=deleted_count,
        deleted_attachments=deleted_attachments,
    )
    return {
        "status": "ok",
        "count": deleted_count,
        "attachments_count": deleted_attachments,
    }


@router.get(
    "/api/admin/purge-deleted/preview", response_model=AdminPurgeDeletedPreviewOut
)
def api_purge_deleted_preview(
    request: Request, days: int = Query(30, ge=1), db: Session = Depends(get_db)
):
    _require_elevated_admin_context(request, db)
    cutoff_date = utc_now() - timedelta(days=days)
    count = db.scalar(
        select(func.count(Transaction.id)).where(
            Transaction.deleted_at.is_not(None), Transaction.deleted_at < cutoff_date
        )
    )
    return {"count": int(count or 0)}


@router.post("/api/admin/rebuild-rollups", response_model=AdminRebuildRollupsOut)
def api_rebuild_rollups(request: Request, db: Session = Depends(get_db)):
    _require_elevated_admin_context(request, db)
    _require_csrf(request, db)
    rebuilt_users = _rebuild_rollups_for_all_users(db)
    log_event(
        logger,
        logging.INFO,
        "admin_rebuild_rollups_completed",
        rebuilt_users=rebuilt_users,
    )
    return {"status": "ok", "rebuilt_users": rebuilt_users}


@router.post(
    "/api/admin/recurring-catch-up",
    response_model=AdminRecurringCatchUpOut,
)
def api_admin_recurring_catch_up(request: Request, db: Session = Depends(get_db)):
    _require_elevated_admin_context(request, db)
    _require_csrf(request, db)

    service = RecurringRuleService(db)
    advanced_rules = service.catch_up_all()
    db.commit()

    overdue_rules = int(
        db.scalar(
            select(func.count(RecurringRule.id)).where(
                RecurringRule.auto_post.is_(True),
                RecurringRule.next_occurrence <= local_today(),
                or_(
                    RecurringRule.end_date.is_(None),
                    RecurringRule.next_occurrence <= RecurringRule.end_date,
                ),
            )
        )
        or 0
    )
    log_event(
        logger,
        logging.INFO,
        "admin_recurring_catch_up_completed",
        advanced_rules=advanced_rules,
        overdue_rules=overdue_rules,
        updated=advanced_rules > 0,
    )
    return {
        "status": "ok",
        "advanced_rules": advanced_rules,
        "overdue_rules": overdue_rules,
        "updated": advanced_rules > 0,
    }
