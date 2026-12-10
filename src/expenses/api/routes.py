import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Literal, Optional, cast
from zoneinfo import ZoneInfo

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
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    StreamingResponse,
)
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, object_session
from starlette.background import BackgroundTask

from expenses.ai.client import LLMDisabledError
from expenses.ai.features import FEATURE_NAMES, Feature, enabled_features
from expenses.ai.schemas import (
    RuleSuggestionOut,
    TransactionSuggestionOut,
)
from expenses.ai.service import (
    READABLE_RECEIPT_TYPES,
    LLMAssistantService,
    read_receipt_in_background,
)
from expenses.auth import (
    elevate_auth_session,
    elevate_mobile_auth_session,
    get_user_ingest_token,
    hash_password,
    issue_auth_session,
    issue_mobile_auth_session,
    issue_user_ingest_token,
    lookup_user_ingest_token,
    require_current_user,
    require_elevated_admin,
    resolve_auth_context,
    revoke_auth_session_by_token,
    revoke_mobile_auth_session,
    revoke_user_ingest_token,
    touch_mobile_auth_session,
    touch_user_ingest_token,
    verify_password,
)
from expenses.core.app_logging import (
    build_log_query,
    environment_label,
    get_logger,
    log_event,
    log_file_info,
    query_logs,
    read_captured_request_body,
)
from expenses.core.clock import local_now, local_today, utc_now
from expenses.core.config import get_settings
from expenses.core.csrf import generate_csrf_token, validate_csrf_token
from expenses.core.localization import translate
from expenses.core.periods import (
    Period,
    comparison_windows,
    month_end,
    month_start,
    resolve_period,
)
from expenses.core.safe_regex import RegexRejected, safe_regex_search
from expenses.db.models import (
    AutoCategorizationPreference,
    BankStatementRow,
    Category,
    MobileAuthSession,
    ReceiptAttachment,
    ReceiptItem,
    RecurringRule,
    Tag,
    Transaction,
    TransactionType,
    User,
    UserIngestToken,
    transaction_tags,
)
from expenses.db.session import SessionLocal
from expenses.exporters import PortableExportError, PortableExportService
from expenses.importers.legacy_sqlite import LegacySQLiteImportService
from expenses.reports.pdf_renderer import render_report_html
from expenses.schemas import (
    MAX_LEDGER_DATE,
    MIN_LEDGER_DATE,
    AdminElevationIn,
    AdminElevationOut,
    AdminInfoOut,
    AdminLogsResponseOut,
    AdminPurgeDeletedIn,
    AdminPurgeDeletedOut,
    AdminPurgeDeletedPreviewOut,
    AdminRebuildRollupsOut,
    AdminRecurringCatchUpOut,
    AdminSystemHealthOut,
    AllocationIDOut,
    AuthBootstrapStatusOut,
    AuthCredentialsIn,
    AuthenticatedOut,
    AuthIdentityOut,
    AuthSignupOut,
    AutoCategorizationSettingsIn,
    AutoCategorizationSettingsOut,
    BalanceAnchorIn,
    BalanceHistoryResponseOut,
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
    BudgetBurndownResponseOut,
    BudgetOverrideIn,
    BudgetOverrideOut,
    BudgetsResponseOut,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
    BudgetTemplateMutationOut,
    BulkEditRequestIn,
    BulkEditResponseOut,
    CategoriesResponseOut,
    CategoryBandsOut,
    CategoryBreakdownItemOut,
    CategoryIn,
    CategoryMergeIn,
    CategoryMergeResponseOut,
    CategoryOut,
    CategorySuggestionDismissIn,
    CategoryUpdateIn,
    CsrfTokenOut,
    CSVCommitResponseOut,
    CSVPreviewResponseOut,
    DashboardResponseOut,
    DeletedTransactionsResponseOut,
    DigestResponseOut,
    DurablePurchaseIn,
    DurablePurchaseMutationOut,
    DurablePurchasesResponseOut,
    ErrorDetailOut,
    ForecastResponseOut,
    ForecastScenarioIn,
    ForecastScenarioResponseOut,
    IdOut,
    IngestTokenCreateResponseOut,
    IngestTransactionIn,
    IngestTransactionOut,
    InsightsBudgetHistoryResponseOut,
    InsightsDayCalendarResponseOut,
    InsightsFlowResponseOut,
    InsightsMonthGridResponseOut,
    InsightsRecurringSplitResponseOut,
    InsightsResponseOut,
    LegacySqliteCommitIn,
    LegacySqliteCommitOut,
    LegacySqlitePreviewResponseOut,
    MobileAuthCredentialsIn,
    MobileAuthIdentityOut,
    MobileSessionOut,
    MobileSessionsResponseOut,
    MobileStatusOut,
    OpenReimbursementsResponseOut,
    PermanentDeleteTransactionOut,
    ReceiptAttachmentOut,
    ReceiptAttachmentsResponseOut,
    ReceiptItemProductIn,
    RecurringOccurrencesResponseOut,
    RecurringPreviewIn,
    RecurringPreviewOut,
    RecurringResponseOut,
    RecurringRuleIn,
    RecurringRuleUpdateIn,
    RecurringToggleIn,
    ReimbursementAllocationIn,
    ReimbursementExpenseSearchResponseOut,
    ReportOptions,
    RuleIn,
    RulePreviewOut,
    RulesResponseOut,
    RuleToggleIn,
    SettingsResponseOut,
    StatusOut,
    SystemHealthValidationOverrideOut,
    TagDetailOut,
    TagIn,
    TagMergeIn,
    TagMergeResponseOut,
    TagMutationOut,
    TagsResponseOut,
    TemplateReorderIn,
    TemplatesResponseOut,
    TransactionDetailOut,
    TransactionIdsIn,
    TransactionIn,
    TransactionReimbursementsResponseOut,
    TransactionSavedOut,
    TransactionsPurgedOut,
    TransactionsResponseOut,
    TransactionsRestoredOut,
    TransactionTemplateIn,
    TransactionTemplateOut,
    UncategorizedTransactionsResponseOut,
)
from expenses.services import (
    BalanceAnchorService,
    BudgetService,
    CategoryService,
    CSVService,
    DigestService,
    DurablePurchaseService,
    ForecastService,
    IngestCategoryAmbiguous,
    IngestCategoryNotFound,
    IngestService,
    InsightsService,
    MetricsService,
    ReceiptAttachmentService,
    RecurringRuleService,
    ReimbursementService,
    ReportService,
    RuleService,
    TagService,
    TransactionFilters,
    TransactionService,
    TransactionTemplateService,
    rebuild_monthly_rollups,
)
from expenses.services.auto_categorization import (
    settings_for,
    suggestions_for,
    train_user,
)
from expenses.services.bank_reconciliation import (
    BankReconciliationService,
    BankRowAlreadyResolvedError,
    BankRowChangedError,
    BankRowNotFoundError,
)
from expenses.services.csv_utils import iter_export_transactions
from expenses.services.main import RecurringRuleNameRequired, TransactionConflict
from expenses.services.recurrence import calculate_next_date

router = APIRouter()
PROJECT_ROOT = Path(__file__).resolve().parents[3]
logger = get_logger("expenses.api")


def _load_app_version() -> str:
    try:
        with open(PROJECT_ROOT / "pyproject.toml", "rb") as f:
            data = tomllib.load(f)
        return str(data.get("project", {}).get("version", "unknown"))
    except (FileNotFoundError, OSError, tomllib.TOMLDecodeError):
        return "unknown"


APP_VERSION = _load_app_version()
ADMIN_SYSTEM_HEALTH_OVERRIDE_COOKIE = "expenses_admin_system_health_override"
ADMIN_SYSTEM_HEALTH_VALIDATION_PROFILES: dict[str, dict[str, float | int | None]] = {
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
_AUTH_FAILURES: dict[tuple[str, str, str], list[float]] = {}
_AUTH_FAILURE_LOCK = Lock()
_SQLITE_IMPORT_TOKEN_RE = re.compile(r"^[A-Za-z0-9-]+_[0-9a-f]{32}$")


def _direct_client_host(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _auth_throttle_key(
    request: Request, purpose: str, username: str
) -> tuple[str, str, str]:
    return (_direct_client_host(request), purpose, username.strip().lower())


def _check_auth_throttle(
    request: Request, purpose: str, username: str
) -> tuple[str, str, str]:
    settings = get_settings()
    key = _auth_throttle_key(request, purpose, username)
    if settings.auth_throttle_max_failures <= 0:
        return key
    now = time.monotonic()
    window_start = now - settings.auth_throttle_window_seconds
    with _AUTH_FAILURE_LOCK:
        failures = [at for at in _AUTH_FAILURES.get(key, []) if at >= window_start]
        if len(failures) >= settings.auth_throttle_max_failures:
            retry_after_seconds = (
                failures[-1] + settings.auth_throttle_lockout_seconds - now
            )
            if retry_after_seconds > 0:
                _AUTH_FAILURES[key] = failures
                raise HTTPException(
                    status_code=429,
                    detail="Too many failed attempts; retry later",
                    headers={"Retry-After": str(max(1, int(retry_after_seconds)))},
                )
            failures = []
        _AUTH_FAILURES[key] = failures
    return key


def _record_auth_failure(key: tuple[str, str, str]) -> None:
    settings = get_settings()
    if settings.auth_throttle_max_failures <= 0:
        return
    now = time.monotonic()
    window_start = now - settings.auth_throttle_window_seconds
    with _AUTH_FAILURE_LOCK:
        failures = [at for at in _AUTH_FAILURES.get(key, []) if at >= window_start]
        failures.append(now)
        _AUTH_FAILURES[key] = failures
        max_keys = max(1, settings.auth_throttle_max_keys)
        if len(_AUTH_FAILURES) > max_keys:
            stale_keys = [
                failure_key
                for failure_key, failure_times in _AUTH_FAILURES.items()
                if not any(at >= window_start for at in failure_times)
            ]
            for stale_key in stale_keys:
                _AUTH_FAILURES.pop(stale_key, None)
            if len(_AUTH_FAILURES) > max_keys:
                oldest_keys = sorted(
                    _AUTH_FAILURES,
                    key=lambda failure_key: max(_AUTH_FAILURES[failure_key]),
                )
                for stale_key in oldest_keys[: len(_AUTH_FAILURES) - max_keys]:
                    _AUTH_FAILURES.pop(stale_key, None)


def _clear_auth_failures(key: tuple[str, str, str]) -> None:
    with _AUTH_FAILURE_LOCK:
        _AUTH_FAILURES.pop(key, None)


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


def _require_csrf(request: Request, db: Session) -> None:
    context = resolve_auth_context(request, db)
    if context.mobile_session is not None:
        return

    token = request.headers.get("X-CSRF-Token", "")
    auth_session = context.auth_session

    if auth_session is None:
        is_valid = validate_csrf_token(token)
    else:
        is_valid = validate_csrf_token(
            token,
            session_id=auth_session.id,
            session_csrf_secret=auth_session.csrf_secret,
        )

    if not is_valid:
        raise HTTPException(
            status_code=400,
            detail="Invalid CSRF token",
            headers={"X-Error-Code": "invalid_csrf"},
        )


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


def _is_bootstrap_required(db: Session) -> bool:
    user_count = db.scalar(select(func.count(User.id))) or 0
    return user_count == 0


def _serialize_auth_user(user: User) -> dict[str, object]:
    # No preference row means the defaults: expenses on, portfolio off.
    modules = user.portfolio_preference
    return {
        "id": user.id,
        "username": user.username,
        "is_admin": user.is_admin,
        "expenses_enabled": modules.expenses_enabled if modules else True,
        "portfolio_enabled": modules.portfolio_enabled if modules else False,
        "phone_tabs": json.loads(modules.phone_tabs_json)
        if modules and modules.phone_tabs_json is not None
        else None,
    }


def _serialize_auth_identity(request: Request, db: Session) -> dict[str, object]:
    context = resolve_auth_context(request, db)
    if context.user is None:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": _serialize_auth_user(context.user),
    }


def _serialize_mobile_session(session) -> MobileSessionOut:
    return MobileSessionOut.model_validate(session)


def _serialize_mobile_identity(
    request: Request, db: Session, *, token: str | None = None
) -> MobileAuthIdentityOut:
    context = resolve_auth_context(request, db)
    if context.user is None or context.mobile_session is None:
        return MobileAuthIdentityOut(authenticated=False)
    return MobileAuthIdentityOut(
        authenticated=True,
        user=_serialize_auth_user(context.user),
        token=token,
        session=_serialize_mobile_session(context.mobile_session),
    )


def _serialize_issued_mobile_identity(user, issued) -> MobileAuthIdentityOut:
    return MobileAuthIdentityOut(
        authenticated=True,
        user=_serialize_auth_user(user),
        token=issued.raw_token,
        session=_serialize_mobile_session(issued.mobile_session),
    )


def _require_mobile_auth_context(request: Request, db: Session):
    context = resolve_auth_context(request, db)
    if context.user is None or context.mobile_session is None:
        raise HTTPException(
            status_code=401,
            detail="Mobile authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    touch_mobile_auth_session(context.mobile_session, now=context.checked_at)
    return context


def _require_current_user_id(request: Request, db: Session) -> int:
    return require_current_user(request, db).id


def _require_elevated_admin_context(request: Request, db: Session):
    return require_elevated_admin(request, db)


def _auth_context_session_key(context) -> str:
    if context.auth_session is not None:
        return str(context.auth_session.id)
    if context.mobile_session is not None:
        return f"mobile-{context.mobile_session.id}"
    raise HTTPException(status_code=401, detail="Authentication required")


def _require_setup_token_if_configured(request: Request) -> None:
    expected = get_settings().auth_setup_token
    if expected is None:
        return
    supplied = request.headers.get("X-Setup-Token", "")
    if not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="Invalid setup token")


def _require_creation_password_strength(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(
            status_code=422,
            detail="Password must be at least 8 characters long",
        )


def _read_upload_limited(file: UploadFile, *, max_bytes: int, detail: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = file.file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail=detail)
        chunks.append(chunk)
    return b"".join(chunks)


def _legacy_sqlite_import_path(token: str) -> Path:
    if not _SQLITE_IMPORT_TOKEN_RE.fullmatch(token):
        raise HTTPException(status_code=400, detail="Invalid import token")
    base = get_settings().sqlite_import_dir
    path = (base / f"legacy_{token}.db").resolve()
    if base != path.parent:
        raise HTTPException(status_code=400, detail="Invalid import token")
    return path


def _report_transaction_count(options: ReportOptions, db: Session, user_id: int) -> int:
    stmt = select(func.count(Transaction.id)).where(
        Transaction.user_id == user_id,
        Transaction.deleted_at.is_(None),
        Transaction.date.between(options.start, options.end),
    )
    if options.transaction_type is not None:
        stmt = stmt.where(Transaction.type == options.transaction_type)
    if options.category_ids:
        stmt = stmt.where(Transaction.category_id.in_(options.category_ids))
    if options.tag_ids:
        stmt = stmt.where(Transaction.tags.any(Tag.id.in_(options.tag_ids)))
    if options.excluded_tag_ids:
        stmt = stmt.where(~Transaction.tags.any(Tag.id.in_(options.excluded_tag_ids)))
    return int(db.execute(stmt).scalar_one() or 0)


def _validate_report_bounds(options: ReportOptions, db: Session, user_id: int) -> None:
    settings = get_settings()
    if options.end < options.start:
        raise HTTPException(
            status_code=400, detail="Report end date is before start date"
        )
    days = (options.end - options.start).days + 1
    if days > settings.report_max_days:
        raise HTTPException(
            status_code=400,
            detail=translate(
                "Report date range is too large (max {value} days)",
                value=settings.report_max_days,
            ),
        )
    count = _report_transaction_count(options, db, user_id)
    if count > settings.report_max_transactions:
        raise HTTPException(
            status_code=400,
            detail=(
                translate(
                    "Report transaction range is too large (max {value} transactions)",
                    value=settings.report_max_transactions,
                )
            ),
        )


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


def _request_is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto")
    if (
        forwarded_proto
        and _direct_client_host(request) in get_settings().trusted_proxy_ips
    ):
        return forwarded_proto.split(",", 1)[0].strip().lower() == "https"
    return False


def _set_auth_session_cookie(
    response: Response,
    request: Request,
    raw_token: str,
) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.auth_session_cookie_name,
        value=raw_token,
        max_age=settings.auth_session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
        path="/",
    )


def _clear_auth_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=get_settings().auth_session_cookie_name,
        httponly=True,
        samesite="lax",
        secure=_request_is_https(request),
        path="/",
    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_ai_feature(feature: Feature):
    def dependency(db: Session = Depends(get_db)) -> None:
        if feature not in enabled_features(db):
            raise HTTPException(
                status_code=503,
                detail=translate(
                    "{value} is turned off on this server",
                    value=translate(FEATURE_NAMES[feature]),
                ),
            )

    return dependency


@router.get("/api/auth/bootstrap-status", response_model=AuthBootstrapStatusOut)
def api_auth_bootstrap_status(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    setup_required = _is_bootstrap_required(db)
    settings = get_settings()
    user = resolve_auth_context(request, db).user
    return {
        "setup_required": setup_required,
        "setup_allowed": setup_required,
        "setup_token_required": setup_required
        and settings.auth_setup_token is not None,
        "signup_allowed": not setup_required and settings.auth_signup_enabled,
        "ai_features": enabled_features(db),
        "authenticated": user is not None,
        "user": _serialize_auth_user(user) if user is not None else None,
        # The web sidebar shows the Uncategorized row from its first paint.
        "uncategorized_count": (
            _uncategorized_count(db, user.id) if user is not None else None
        ),
    }


@router.post("/api/auth/setup", response_model=AuthIdentityOut)
def api_auth_setup(
    data: AuthCredentialsIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _require_setup_token_if_configured(request)
    if not _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup already completed")
    _require_creation_password_strength(data.password)

    user = User(
        id=1,
        username=data.username,
        password_hash=hash_password(data.password),
        is_admin=True,
    )
    try:
        db.add(user)
        db.flush()
        issued = issue_auth_session(db, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from exc

    _set_auth_session_cookie(response, request, issued.raw_token)
    return {
        "authenticated": True,
        "user": _serialize_auth_user(user),
    }


@router.post("/api/auth/signup", response_model=AuthSignupOut)
def api_auth_signup(
    data: AuthCredentialsIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup required")
    if not get_settings().auth_signup_enabled:
        raise HTTPException(status_code=403, detail="Signup is disabled")
    if resolve_auth_context(request, db).user is not None:
        raise HTTPException(status_code=403, detail="Logout required before signup")
    _require_creation_password_strength(data.password)

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        is_admin=False,
    )
    try:
        db.add(user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from exc

    return {
        "created": True,
        "user": _serialize_auth_user(user),
    }


@router.post("/api/auth/login", response_model=AuthIdentityOut)
def api_auth_login(
    data: AuthCredentialsIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup required")

    throttle_key = _check_auth_throttle(request, "web-login", data.username)
    user = db.scalar(select(User).where(User.username == data.username))
    if user is None or not verify_password(data.password, user.password_hash):
        _record_auth_failure(throttle_key)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    _clear_auth_failures(throttle_key)

    issued = issue_auth_session(db, user)
    db.commit()
    _set_auth_session_cookie(response, request, issued.raw_token)
    return {
        "authenticated": True,
        "user": _serialize_auth_user(user),
    }


@router.post("/api/auth/logout", response_model=AuthenticatedOut)
def api_auth_logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _require_csrf(request, db)
    raw_token = request.cookies.get(get_settings().auth_session_cookie_name)
    if raw_token:
        revoke_auth_session_by_token(db, raw_token)
    db.commit()
    _clear_auth_session_cookie(response, request)
    return {"authenticated": False}


@router.post("/api/auth/admin-elevation", response_model=AdminElevationOut)
def api_auth_admin_elevation(
    data: AdminElevationIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _require_csrf(request, db)
    context = resolve_auth_context(request, db)
    if context.user is None or context.auth_session is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not context.user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
            headers={"X-Error-Code": "admin_access_required"},
        )
    throttle_key = _check_auth_throttle(
        request, "web-admin-elevation", context.user.username
    )
    if not verify_password(data.password, context.user.password_hash):
        _record_auth_failure(throttle_key)
        raise HTTPException(status_code=401, detail="Invalid password")
    _clear_auth_failures(throttle_key)

    elevate_auth_session(context.auth_session, now=context.checked_at)
    db.commit()
    return {
        "elevated": True,
        "elevated_until": (
            context.auth_session.elevated_until.isoformat()
            if context.auth_session.elevated_until
            else None
        ),
    }


@router.get("/api/auth/me", response_model=AuthIdentityOut)
def api_auth_me(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return _serialize_auth_identity(request, db)


@router.get("/api/mobile/status")
def api_mobile_status(db: Session = Depends(get_db)) -> MobileStatusOut:
    settings = get_settings()
    setup_required = _is_bootstrap_required(db)
    return MobileStatusOut(
        app="expenses",
        version=APP_VERSION,
        setup_required=setup_required,
        setup_token_required=setup_required and settings.auth_setup_token is not None,
        signup_allowed=not setup_required and settings.auth_signup_enabled,
        timezone=settings.timezone,
        receipt_max_bytes=settings.receipt_max_bytes,
        ai_features=enabled_features(db),
    )


@router.post("/api/mobile/auth/setup")
def api_mobile_auth_setup(
    data: MobileAuthCredentialsIn,
    request: Request,
    db: Session = Depends(get_db),
) -> MobileAuthIdentityOut:
    _require_setup_token_if_configured(request)
    if not _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup already completed")
    _require_creation_password_strength(data.password)

    user = User(
        id=1,
        username=data.username,
        password_hash=hash_password(data.password),
        is_admin=True,
    )
    try:
        db.add(user)
        db.flush()
        issued = issue_mobile_auth_session(
            db,
            user,
            device_id=data.device_id,
            device_name=data.device_name,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from exc

    return _serialize_issued_mobile_identity(user, issued)


@router.post("/api/mobile/auth/signup")
def api_mobile_auth_signup(
    data: MobileAuthCredentialsIn,
    request: Request,
    db: Session = Depends(get_db),
) -> MobileAuthIdentityOut:
    if _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup required")
    if not get_settings().auth_signup_enabled:
        raise HTTPException(status_code=403, detail="Signup is disabled")
    if resolve_auth_context(request, db).user is not None:
        raise HTTPException(status_code=403, detail="Logout required before signup")
    _require_creation_password_strength(data.password)

    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        is_admin=False,
    )
    try:
        db.add(user)
        db.flush()
        issued = issue_mobile_auth_session(
            db,
            user,
            device_id=data.device_id,
            device_name=data.device_name,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from exc

    return _serialize_issued_mobile_identity(user, issued)


@router.post("/api/mobile/auth/login")
def api_mobile_auth_login(
    data: MobileAuthCredentialsIn,
    request: Request,
    db: Session = Depends(get_db),
) -> MobileAuthIdentityOut:
    if _is_bootstrap_required(db):
        raise HTTPException(status_code=409, detail="Setup required")

    throttle_key = _check_auth_throttle(request, "mobile-login", data.username)
    user = db.scalar(select(User).where(User.username == data.username))
    if user is None or not verify_password(data.password, user.password_hash):
        _record_auth_failure(throttle_key)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    _clear_auth_failures(throttle_key)

    issued = issue_mobile_auth_session(
        db,
        user,
        device_id=data.device_id,
        device_name=data.device_name,
    )
    db.commit()
    return _serialize_issued_mobile_identity(user, issued)


@router.post("/api/mobile/auth/logout", response_model=AuthenticatedOut)
def api_mobile_auth_logout(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    context = _require_mobile_auth_context(request, db)
    revoke_mobile_auth_session(db, context.mobile_session)
    db.commit()
    return {"authenticated": False}


@router.get("/api/mobile/auth/me")
def api_mobile_auth_me(
    request: Request,
    db: Session = Depends(get_db),
) -> MobileAuthIdentityOut:
    context = _require_mobile_auth_context(request, db)
    db.commit()
    return MobileAuthIdentityOut(
        authenticated=True,
        user=_serialize_auth_user(context.user),
        session=_serialize_mobile_session(context.mobile_session),
    )


@router.post(
    "/api/mobile/auth/admin-elevation",
    response_model=AdminElevationOut,
)
def api_mobile_auth_admin_elevation(
    data: AdminElevationIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    context = _require_mobile_auth_context(request, db)
    if not context.user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
            headers={"X-Error-Code": "admin_access_required"},
        )
    throttle_key = _check_auth_throttle(
        request, "mobile-admin-elevation", context.user.username
    )
    if not verify_password(data.password, context.user.password_hash):
        _record_auth_failure(throttle_key)
        raise HTTPException(status_code=401, detail="Invalid password")
    _clear_auth_failures(throttle_key)

    elevate_mobile_auth_session(context.mobile_session, now=context.checked_at)
    db.commit()
    return {
        "elevated": True,
        "elevated_until": (
            context.mobile_session.elevated_until.isoformat()
            if context.mobile_session.elevated_until
            else None
        ),
    }


@router.get("/api/mobile/auth/sessions", response_model=MobileSessionsResponseOut)
def api_mobile_auth_sessions(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, list[MobileSessionOut]]:
    context = _require_mobile_auth_context(request, db)
    sessions = db.scalars(
        select(MobileAuthSession)
        .where(MobileAuthSession.user_id == context.user.id)
        .order_by(MobileAuthSession.created_at.desc())
    ).all()
    db.commit()
    return {"sessions": [_serialize_mobile_session(session) for session in sessions]}


@router.delete("/api/mobile/auth/sessions/{session_id}", response_model=StatusOut)
def api_revoke_mobile_auth_session(
    session_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    context = _require_mobile_auth_context(request, db)
    mobile_session = db.scalar(
        select(MobileAuthSession).where(
            MobileAuthSession.id == session_id,
            MobileAuthSession.user_id == context.user.id,
        )
    )
    if mobile_session is None:
        raise HTTPException(status_code=404, detail="Mobile session not found")
    revoke_mobile_auth_session(db, mobile_session)
    db.commit()
    return {"status": "ok"}


def period_from_request(request: Request) -> Period:
    period_slug = request.query_params.get("period")
    start = request.query_params.get("start")
    end = request.query_params.get("end")
    try:
        period = resolve_period(period_slug, start, end, today=local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _require_period_in_ledger_range(period)
    return period


def _require_period_in_ledger_range(period: Period) -> None:
    if period.start < MIN_LEDGER_DATE or period.end > MAX_LEDGER_DATE:
        raise HTTPException(
            status_code=400,
            detail=(
                translate(
                    "Period must be between {value} and {value2}",
                    value=MIN_LEDGER_DATE.isoformat(),
                    value2=MAX_LEDGER_DATE.isoformat(),
                )
            ),
        )


def _int_query_param(request: Request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        ) from exc
    if abs(value) > 1_000_000_000:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        )
    return value


def _month_query_param(raw: str, name: str) -> tuple[int, int]:
    """Parse a `YYYY-MM` query value into a year and month inside the ledger range."""
    try:
        year_str, month_str = raw.split("-", 1)
        year = int(year_str)
        month = int(month_str)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} format", name=name)
        ) from exc
    if not 1 <= month <= 12 or not (
        MIN_LEDGER_DATE.year <= year <= MAX_LEDGER_DATE.year
    ):
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        )
    return year, month


def filters_from_request(request: Request) -> TransactionFilters:
    type_param = request.query_params.get("type")
    category_param = request.query_params.get("category")
    query = request.query_params.get("q")
    txn_type = None
    if type_param:
        try:
            txn_type = TransactionType(type_param)
        except ValueError:
            txn_type = None
    category_id = None
    if category_param:
        try:
            category_id = int(category_param)
        except ValueError:
            category_id = None

    def parse_tag_ids(param: str) -> list[int]:
        parsed: list[int] = []
        for raw_value in request.query_params.getlist(param):
            for raw_id in raw_value.split(","):
                try:
                    parsed_id = int(raw_id.strip())
                except ValueError:
                    continue
                if parsed_id > 0 and parsed_id not in parsed:
                    parsed.append(parsed_id)
        return parsed

    included_tag_ids = parse_tag_ids("tags")
    legacy_tag_ids = parse_tag_ids("tag")
    included_tag_ids = list(dict.fromkeys([*legacy_tag_ids, *included_tag_ids]))
    excluded_tag_ids = parse_tag_ids("exclude_tags")
    if included_tag_ids and excluded_tag_ids:
        raise HTTPException(
            status_code=400,
            detail="A request cannot include and exclude tags at the same time",
        )
    tag_id = included_tag_ids[0] if included_tag_ids else None

    return TransactionFilters(
        type=txn_type,
        category_id=category_id,
        query=query,
        tag_id=tag_id,
        tag_ids=tuple(included_tag_ids),
        excluded_tag_ids=tuple(excluded_tag_ids),
    )


def _euro_cents(cents: int | None, txn) -> int | None:
    """Converts receipt cents at the transaction's rate, as the Assistant reads them."""
    if cents is None or not txn.source_amount_cents:
        return cents
    # Halves round away from zero, as SQLite's round() does in the Assistant.
    scaled = abs(cents) * txn.amount_cents * 2 + txn.source_amount_cents
    whole = scaled // (txn.source_amount_cents * 2)
    return whole if cents >= 0 else -whole


def _item_price_cents(item) -> int | None:
    """The price per unit, or the amount of a single item; None when it is neither."""
    if item.unit_price_cents is not None:
        return item.unit_price_cents
    if item.quantity is None or item.quantity == 1:
        return item.amount_cents
    return None


def _previous_prices(attachment) -> dict[str, int]:
    """Each printed line's price, in euro, on the latest earlier receipt with it."""
    txn = attachment.transaction
    labels = {item.label for item in attachment.items if item.kind == "item"}
    if not labels:
        return {}
    # Only the latest earlier line with a price, per label, leaves the database.
    latest = (
        select(
            ReceiptItem.id.label("item_id"),
            Transaction.id.label("transaction_id"),
            func.row_number()
            .over(
                partition_by=ReceiptItem.label,
                order_by=(
                    Transaction.date.desc(),
                    Transaction.id.desc(),
                    ReceiptItem.id.desc(),
                ),
            )
            .label("rank"),
        )
        .join(ReceiptAttachment, ReceiptItem.attachment_id == ReceiptAttachment.id)
        .join(Transaction, ReceiptAttachment.transaction_id == Transaction.id)
        .where(
            ReceiptItem.user_id == attachment.user_id,
            ReceiptItem.label.in_(labels),
            ReceiptItem.kind == "item",
            or_(
                ReceiptItem.unit_price_cents.is_not(None),
                ReceiptItem.quantity.is_(None),
                ReceiptItem.quantity == 1,
            ),
            ReceiptAttachment.items_status == "read",
            Transaction.deleted_at.is_(None),
            or_(
                Transaction.date < txn.date,
                and_(Transaction.date == txn.date, Transaction.id < txn.id),
            ),
        )
        .subquery()
    )
    rows = object_session(attachment).execute(
        select(ReceiptItem, Transaction)
        .join(latest, ReceiptItem.id == latest.c.item_id)
        .join(Transaction, Transaction.id == latest.c.transaction_id)
        .where(latest.c.rank == 1)
    )
    return {
        item.label: _euro_cents(_item_price_cents(item), earlier)
        for item, earlier in rows
    }


def _serialize_attachment(attachment) -> dict[str, object]:
    # Items are stored in the receipt's currency; a payment in another currency
    # converts them at the transaction's own rate.
    txn = attachment.transaction
    previous = _previous_prices(attachment)

    def previous_price(item) -> int | None:
        price = _euro_cents(_item_price_cents(item), txn)
        before = previous.get(item.label) if item.kind == "item" else None
        return before if before is not None and before != price else None

    return {
        "id": attachment.id,
        "transaction_id": attachment.transaction_id,
        "original_filename": attachment.original_filename,
        "mime_type": attachment.mime_type,
        "size_bytes": attachment.size_bytes,
        "sha256_hex": attachment.sha256_hex,
        "created_at": attachment.created_at.isoformat(),
        "items_status": attachment.items_status,
        "items_error": attachment.items_error,
        "items": [
            {
                "id": item.id,
                "label": item.label,
                "product": item.product,
                "kind": item.kind,
                "quantity": float(item.quantity) if item.quantity is not None else None,
                "unit": item.unit,
                "unit_price_cents": _euro_cents(item.unit_price_cents, txn),
                "amount_cents": _euro_cents(item.amount_cents, txn),
                "previous_price_cents": previous_price(item),
            }
            for item in attachment.items
        ],
    }


def _serialize_balance_anchor(anchor) -> dict[str, object]:
    return {
        "id": anchor.id,
        "as_of_at": _occurred_at_iso(anchor.as_of_at),
        "balance_cents": anchor.balance_cents,
        "note": anchor.note,
    }


def _serialize_ingest_token_metadata(
    ingest_token: UserIngestToken,
) -> dict[str, str | None]:
    return {
        "token_hint": ingest_token.token_hint,
        "created_at": ingest_token.created_at.isoformat(),
        "updated_at": ingest_token.updated_at.isoformat(),
        "last_used_at": ingest_token.last_used_at.isoformat()
        if ingest_token.last_used_at
        else None,
    }


def _user_settings_payload(db: Session, user_id: int) -> dict[str, object]:
    settings = get_settings()
    balance_service = BalanceAnchorService(db, user_id=user_id)
    balance_anchors = balance_service.list_all()
    current_balance = balance_service.balance_as_of(
        datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)
    )
    ingest_token = get_user_ingest_token(db, user_id)
    return {
        "current_balance": current_balance,
        "auto_categorization": settings_for(db, user_id),
        "balance_anchors": [
            _serialize_balance_anchor(anchor) for anchor in balance_anchors
        ],
        "ingest_token": _serialize_ingest_token_metadata(ingest_token)
        if ingest_token
        else None,
    }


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


def _occurred_at_iso(value: datetime | None) -> str | None:
    """Serialize an occurred_at as a timezone-aware ISO string.

    occurred_at is stored as a naive datetime in the configured local zone, as is a
    balance anchor's as_of_at, which serializes the same way. Emitting it without an
    offset is ambiguous: clients that assume UTC (the native iOS app) render it
    shifted by the local offset. Attaching the configured zone makes the wall-clock
    unambiguous while staying correct across DST.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(get_settings().timezone))
    return value.isoformat()


def _serialize_transaction_item(txn: Transaction) -> dict[str, object]:
    return {
        "id": txn.id,
        "date": txn.date.isoformat(),
        "occurred_at": _occurred_at_iso(txn.occurred_at),
        "type": txn.type.value,
        "amount_cents": txn.amount_cents,
        "net_amount_cents": txn.net_amount_cents,
        "reimbursed_total_cents": txn.reimbursed_total_cents,
        "is_reimbursement": txn.is_reimbursement,
        "category": (
            {
                "id": txn.category.id,
                "name": txn.category.name,
                "type": txn.category.type.value,
                "icon": txn.category.icon,
                "color": txn.category.color,
            }
            if txn.category
            else None
        ),
        "title": txn.title,
        "description": txn.description,
        "latitude": float(txn.latitude) if txn.latitude is not None else None,
        "longitude": float(txn.longitude) if txn.longitude is not None else None,
        "tags": [{"id": tag.id, "name": tag.name} for tag in txn.tags],
        "has_attachments": bool(txn.attachments),
        "updated_at": txn.updated_at,
    }


def _serialize_template_item(template) -> dict[str, object]:
    tags = json.loads(template.tags_json) if template.tags_json else []
    return {
        "id": template.id,
        "name": template.name,
        "type": template.type.value,
        "category_id": template.category_id,
        "category": (
            {
                "id": template.category.id,
                "name": template.category.name,
                "type": template.category.type.value,
                "icon": template.category.icon,
                "color": template.category.color,
            }
            if template.category
            else None
        ),
        "default_amount_cents": template.default_amount_cents,
        "title": template.title,
        "tags": tags,
        "sort_order": template.sort_order,
    }


def _db_path_from_url(url: str) -> Path | None:
    for prefix in ("sqlite+pysqlite:///", "sqlite:///"):
        if url.startswith(prefix):
            return Path(url[len(prefix) :]).resolve()
    return None


def _filters_from_bulk_query(
    period_slug: str | None,
    start: str | None,
    end: str | None,
    txn_type: TransactionType | None,
    category_id: int | None,
    matched_category_ids: list[int] | None,
    tag_id: int | None,
    tag_ids: list[int],
    excluded_tag_ids: list[int],
    query: str | None,
) -> tuple[Period, TransactionFilters]:
    try:
        period = resolve_period(period_slug, start, end, today=local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _require_period_in_ledger_range(period)
    return period, TransactionFilters(
        type=txn_type,
        category_id=category_id,
        matched_category_ids=matched_category_ids,
        query=query,
        tag_id=tag_id,
        tag_ids=tuple(dict.fromkeys([*([tag_id] if tag_id else []), *tag_ids])),
        excluded_tag_ids=tuple(excluded_tag_ids),
    )


def _resolve_bulk_transactions(
    payload: BulkEditRequestIn, db: Session, user_id: int
) -> tuple[list[Transaction], int]:
    max_items = 1000
    txn_service = TransactionService(db, user_id=user_id)
    lifecycle = payload.operation.lifecycle
    include_deleted = lifecycle == "restore"
    expected_category_id = payload.operation.expected_category_id

    if payload.selection.mode == "ids":
        requested_ids = [int(i) for i in payload.selection.transaction_ids]
        if len(requested_ids) > max_items:
            raise HTTPException(
                status_code=400,
                detail=translate("Maximum {max_items} ids", max_items=max_items),
            )
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.tags),
                joinedload(Transaction.attachments),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.id.in_(requested_ids),
            )
        )
        if include_deleted:
            stmt = stmt.where(Transaction.deleted_at.isnot(None))
        else:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        if expected_category_id is not None:
            stmt = stmt.where(Transaction.category_id == expected_category_id)
        transactions = db.scalars(stmt).unique().all()
        return transactions, len(requested_ids) - len(transactions)

    query = payload.selection.query
    if query is None:
        raise HTTPException(
            status_code=400, detail="Query required for query selection mode"
        )
    period, filters = _filters_from_bulk_query(
        query.period,
        query.start.isoformat() if query.start else None,
        query.end.isoformat() if query.end else None,
        query.type,
        query.category,
        query.matched_category_ids,
        query.tag,
        query.tags,
        query.exclude_tags,
        query.q,
    )
    if include_deleted:
        rows = txn_service.list_deleted_for_period(period, filters, limit=max_items + 1)
    else:
        rows = txn_service.list_for_period(period, filters, limit=max_items + 1)
    if len(rows) > max_items:
        raise HTTPException(
            status_code=400,
            detail=translate(
                "Selection exceeds maximum of {max_items} transactions",
                max_items=max_items,
            ),
        )
    if expected_category_id is not None:
        kept = [row for row in rows if row.category_id == expected_category_id]
        return kept, len(rows) - len(kept)
    return rows, 0


@router.get("/api/csrf", response_model=CsrfTokenOut)
def api_csrf(request: Request, db: Session = Depends(get_db)) -> dict[str, str]:
    auth_session = resolve_auth_context(request, db).auth_session
    if auth_session is None:
        return {"token": generate_csrf_token()}
    return {
        "token": generate_csrf_token(
            session_id=auth_session.id,
            session_csrf_secret=auth_session.csrf_secret,
        )
    }


@router.post("/api/recurring/preview", response_model=RecurringPreviewOut)
async def preview_recurring_occurrences(data: RecurringPreviewIn):
    occurrences = [data.start_date]
    current_date = data.start_date

    for _ in range(3):
        try:
            next_date = calculate_next_date(data, current_date)
            occurrences.append(next_date)
            current_date = next_date
        except (ValueError, OverflowError):
            break

    return {"occurrences": occurrences}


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


def _months_param(request: Request, *, default: int) -> int:
    raw = request.query_params.get("months")
    if raw is None:
        return default
    if raw not in {"6", "12"}:
        raise HTTPException(status_code=422, detail="months must be 6 or 12")
    return int(raw)


@router.get("/api/dashboard/balance-history", response_model=BalanceHistoryResponseOut)
def api_dashboard_balance_history(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    months = _months_param(request, default=12)
    now = datetime.now(ZoneInfo(get_settings().timezone)).replace(tzinfo=None)
    history = BalanceAnchorService(db, user_id=user_id).month_end_history(
        months=months, now=now
    )
    return {
        "months": [
            {"month": f"{start.year:04d}-{start.month:02d}", "balance_cents": balance}
            for start, balance in history
        ]
    }


@router.get(
    "/api/category-breakdown",
    response_model=list[CategoryBreakdownItemOut] | CategoryBandsOut,
)
def api_category_breakdown(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    months = _months_param(request, default=6)
    if request.query_params.get("view") == "monthly":
        return {
            "months": InsightsService(db, user_id=user_id).monthly_category_bands(
                end=period.end,
                months_back=months,
                tag_ids=list(filters.included_tag_ids),
                excluded_tag_ids=filters.excluded_tag_ids,
            )
        }
    data = MetricsService(db, user_id=user_id).category_breakdown(
        period,
        tag_ids=list(filters.included_tag_ids),
        excluded_tag_ids=filters.excluded_tag_ids,
    )
    return [{**item, "category_id": item["id"]} for item in data]


@router.get("/api/categories", response_model=CategoriesResponseOut)
def api_categories(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    category_service = CategoryService(db, user_id=user_id)
    categories = category_service.list_all(include_archived=True)
    usage_stmt = (
        select(Transaction.category_id, func.count().label("usage"))
        .where(
            Transaction.user_id == category_service.user_id,
            Transaction.deleted_at.is_(None),
        )
        .group_by(Transaction.category_id)
    )
    if period.slug == "all":
        usage_stmt = usage_stmt.where(Transaction.date >= period.start)
    else:
        usage_stmt = usage_stmt.where(
            Transaction.date.between(period.start, period.end)
        )
    usage_rows = db.execute(usage_stmt).all()
    usage_map = {row.category_id: int(row.usage or 0) for row in usage_rows}
    insights_service = InsightsService(db, user_id=user_id)
    period_end = date.max if period.slug == "all" else period.end
    expense_map = insights_service.grouped_amounts(
        TransactionType.expense,
        period.start,
        period_end,
        lambda txn: [txn.category_id],
    )
    income_map = insights_service.grouped_amounts(
        TransactionType.income,
        period.start,
        period_end,
        lambda txn: [txn.category_id],
    )
    return {
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
                "order": category.order,
                "archived_at": (
                    category.archived_at.isoformat() if category.archived_at else None
                ),
                "usage_count": int(usage_map.get(category.id, 0)),
                "expense_cents": expense_map.get((category.id,), 0),
                "income_cents": income_map.get((category.id,), 0),
            }
            for category in categories
        ],
    }


@router.get("/api/categories/options", include_in_schema=False)
def api_category_options(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    categories = CategoryService(db, user_id=user_id).list_all(include_archived=True)
    return {
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
                "order": category.order,
                "archived_at": (
                    category.archived_at.isoformat() if category.archived_at else None
                ),
            }
            for category in categories
        ]
    }


@router.post("/api/categories", response_model=CategoryOut)
def api_create_category(
    data: CategoryIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        category = CategoryService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": category.id,
        "name": category.name,
        "type": category.type.value,
        "icon": category.icon,
        "color": category.color,
        "order": category.order,
        "archived_at": category.archived_at.isoformat()
        if category.archived_at
        else None,
    }


@router.put("/api/categories/{category_id}", response_model=CategoryOut)
def api_update_category(
    category_id: int,
    data: CategoryUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        category = CategoryService(db, user_id=user_id).update(category_id, data)
    except ValueError as exc:
        status_code = 404 if str(exc) == "Category not found" else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "id": category.id,
        "name": category.name,
        "type": category.type.value,
        "icon": category.icon,
        "color": category.color,
        "order": category.order,
        "archived_at": category.archived_at.isoformat()
        if category.archived_at
        else None,
    }


@router.post("/api/categories/{category_id}/archive", response_model=StatusOut)
def api_archive_category(
    category_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        CategoryService(db, user_id=user_id).archive(category_id)
    except ValueError as exc:
        status_code = 404 if str(exc) == "Category not found" else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/categories/{category_id}/restore", response_model=StatusOut)
def api_restore_category(
    category_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        CategoryService(db, user_id=user_id).restore(category_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/categories/merge/preview", response_model=CategoryMergeResponseOut)
def api_category_merge_preview(
    data: CategoryMergeIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        counts = CategoryService(db, user_id=user_id).merge_preview(
            data.source_category_id, data.target_category_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"counts": counts}


@router.post("/api/categories/merge", response_model=CategoryMergeResponseOut)
def api_category_merge(
    data: CategoryMergeIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        counts = CategoryService(db, user_id=user_id).merge(
            data.source_category_id, data.target_category_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"counts": counts}


@router.get("/api/tags", response_model=TagsResponseOut)
def api_tags(
    request: Request,
    include_archived: bool = False,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    tag_service = TagService(db, user_id=user_id)
    tags = tag_service.list_all(include_archived=include_archived)
    usage_stmt = (
        select(transaction_tags.c.tag_id, func.count().label("usage"))
        .select_from(transaction_tags)
        .join(Transaction, Transaction.id == transaction_tags.c.transaction_id)
        .where(
            Transaction.user_id == tag_service.user_id,
            Transaction.deleted_at.is_(None),
        )
        .group_by(transaction_tags.c.tag_id)
    )
    if period.slug == "all":
        usage_stmt = usage_stmt.where(Transaction.date >= period.start)
    else:
        usage_stmt = usage_stmt.where(
            Transaction.date.between(period.start, period.end)
        )
    usage_rows = db.execute(usage_stmt).all()
    usage_map = {row.tag_id: int(row.usage or 0) for row in usage_rows}
    insights_service = InsightsService(db, user_id=user_id)
    period_end = date.max if period.slug == "all" else period.end
    expense_map = insights_service.grouped_amounts(
        TransactionType.expense,
        period.start,
        period_end,
        lambda _txn: [transaction_tags.c.tag_id],
        by_tag=True,
    )
    income_map = insights_service.grouped_amounts(
        TransactionType.income,
        period.start,
        period_end,
        lambda _txn: [transaction_tags.c.tag_id],
        by_tag=True,
    )
    return {
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "color": tag.color,
                "is_hidden_from_budget": tag.is_hidden_from_budget,
                "is_hidden_from_filters": tag.is_hidden_from_filters,
                "auto_attach_period": (
                    {
                        "start": tag.auto_attach_start_date,
                        "end": tag.auto_attach_end_date,
                    }
                    if tag.auto_attach_start_date is not None
                    else None
                ),
                "archived_at": tag.archived_at,
                "usage_count": int(usage_map.get(tag.id, 0)),
                "expense_cents": expense_map.get((tag.id,), 0),
                "income_cents": income_map.get((tag.id,), 0),
                "created_at": tag.created_at,
            }
            for tag in tags
        ],
    }


@router.get("/api/tags/options", include_in_schema=False)
def api_tag_options(
    request: Request,
    include_archived: bool = False,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    tags = TagService(db, user_id=user_id).list_all(include_archived=include_archived)
    return {
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "color": tag.color,
                "is_hidden_from_budget": tag.is_hidden_from_budget,
                "is_hidden_from_filters": tag.is_hidden_from_filters,
                "auto_attach_period": (
                    {
                        "start": tag.auto_attach_start_date,
                        "end": tag.auto_attach_end_date,
                    }
                    if tag.auto_attach_start_date is not None
                    else None
                ),
                "archived_at": tag.archived_at,
                "created_at": tag.created_at,
            }
            for tag in tags
        ]
    }


@router.post("/api/tags", response_model=TagMutationOut)
def api_create_tag(data: TagIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        period = data.auto_attach_period
        tag = TagService(db, user_id=user_id).create(
            name=data.name,
            is_hidden_from_budget=data.is_hidden_from_budget,
            is_hidden_from_filters=data.is_hidden_from_filters or False,
            color=data.color,
            auto_attach_start_date=period.start if period else None,
            auto_attach_end_date=period.end if period else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": tag.id,
        "name": tag.name,
        "color": tag.color,
        "is_hidden_from_budget": tag.is_hidden_from_budget,
        "is_hidden_from_filters": tag.is_hidden_from_filters,
        "auto_attach_period": (
            {
                "start": tag.auto_attach_start_date,
                "end": tag.auto_attach_end_date,
            }
            if tag.auto_attach_start_date is not None
            else None
        ),
        "archived_at": tag.archived_at,
        "created_at": tag.created_at,
    }


@router.get("/api/tags/{tag_id}", response_model=TagDetailOut)
def api_tag_detail(tag_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    tag = db.get(Tag, tag_id)
    if not tag or tag.user_id != user_id:
        raise HTTPException(status_code=404, detail="Tag not found")

    period = period_from_request(request)
    metrics_service = MetricsService(db, user_id=user_id)
    txn_service = TransactionService(db, user_id=user_id)
    kpis = metrics_service.kpis(period, tag_ids=[tag_id])
    sparklines = metrics_service.kpi_sparklines(period, tag_ids=[tag_id])
    expense_breakdown = metrics_service.category_breakdown(
        period, TransactionType.expense, tag_ids=[tag_id]
    )
    income_breakdown = metrics_service.category_breakdown(
        period, TransactionType.income, tag_ids=[tag_id]
    )
    has_any = kpis["income"] > 0 or kpis["expenses"] > 0
    filters = TransactionFilters(tag_id=tag_id)
    transactions = txn_service.list_for_period(period, filters, limit=50)

    return {
        "tag": {
            "id": tag.id,
            "name": tag.name,
            "color": tag.color,
            "is_hidden_from_budget": tag.is_hidden_from_budget,
            "is_hidden_from_filters": tag.is_hidden_from_filters,
            "auto_attach_period": (
                {
                    "start": tag.auto_attach_start_date,
                    "end": tag.auto_attach_end_date,
                }
                if tag.auto_attach_start_date is not None
                else None
            ),
            "archived_at": tag.archived_at,
            "created_at": tag.created_at,
        },
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "kpis": kpis,
        "sparklines": sparklines,
        "donut": {
            "mode": "both",
            "expense_breakdown": expense_breakdown,
            "income_breakdown": income_breakdown,
            "has_any_transactions": has_any,
        },
        "transactions": [
            {
                "id": txn.id,
                "date": txn.date.isoformat(),
                "occurred_at": _occurred_at_iso(txn.occurred_at),
                "type": txn.type.value,
                "amount_cents": txn.amount_cents,
                "net_amount_cents": txn.net_amount_cents,
                "reimbursed_total_cents": txn.reimbursed_total_cents,
                "is_reimbursement": txn.is_reimbursement,
                "category": (
                    {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "type": txn.category.type.value,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None
                ),
                "title": txn.title,
                "description": txn.description,
                "tags": [{"id": t.id, "name": t.name} for t in txn.tags],
            }
            for txn in transactions
        ],
    }


@router.put("/api/tags/{tag_id}", response_model=TagMutationOut)
def api_update_tag(
    tag_id: int, data: TagIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        period = data.auto_attach_period
        tag = TagService(db, user_id=user_id).update(
            tag_id=tag_id,
            name=data.name,
            is_hidden_from_budget=data.is_hidden_from_budget,
            is_hidden_from_filters=data.is_hidden_from_filters,
            color=data.color,
            auto_attach_period_supplied=("auto_attach_period" in data.model_fields_set),
            auto_attach_start_date=period.start if period else None,
            auto_attach_end_date=period.end if period else None,
        )
    except ValueError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {
        "id": tag.id,
        "name": tag.name,
        "color": tag.color,
        "is_hidden_from_budget": tag.is_hidden_from_budget,
        "is_hidden_from_filters": tag.is_hidden_from_filters,
        "auto_attach_period": (
            {
                "start": tag.auto_attach_start_date,
                "end": tag.auto_attach_end_date,
            }
            if tag.auto_attach_start_date is not None
            else None
        ),
        "archived_at": tag.archived_at,
        "created_at": tag.created_at,
    }


@router.post("/api/tags/{tag_id}/archive", response_model=StatusOut)
def api_archive_tag(tag_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TagService(db, user_id=user_id).archive(tag_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/tags/{tag_id}/restore", response_model=StatusOut)
def api_restore_tag(tag_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TagService(db, user_id=user_id).restore(tag_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/api/tags/{tag_id}", response_model=StatusOut)
def api_delete_tag(tag_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TagService(db, user_id=user_id).delete(tag_id)
    except ValueError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/tags/merge/preview", response_model=TagMergeResponseOut)
def api_tag_merge_preview(
    data: TagMergeIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        counts = TagService(db, user_id=user_id).merge_preview(
            data.source_tag_id, data.target_tag_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"counts": counts}


@router.post("/api/tags/merge", response_model=TagMergeResponseOut)
def api_tag_merge(data: TagMergeIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        counts = TagService(db, user_id=user_id).merge(
            data.source_tag_id, data.target_tag_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"counts": counts}


@router.get("/api/templates", response_model=TemplatesResponseOut)
def api_templates(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    templates = TransactionTemplateService(db, user_id=user_id).list_all()
    return {"templates": [_serialize_template_item(template) for template in templates]}


@router.post("/api/templates", response_model=TransactionTemplateOut)
def api_create_template(
    data: TransactionTemplateIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        template = TransactionTemplateService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _serialize_template_item(template)


@router.put("/api/templates/{template_id}", response_model=TransactionTemplateOut)
def api_update_template(
    template_id: int,
    data: TransactionTemplateIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        template = TransactionTemplateService(db, user_id=user_id).update(
            template_id, data
        )
    except ValueError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return _serialize_template_item(template)


@router.delete("/api/templates/{template_id}", response_model=StatusOut)
def api_delete_template(
    template_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionTemplateService(db, user_id=user_id).delete(template_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/templates/reorder", response_model=StatusOut)
def api_reorder_templates(
    data: TemplateReorderIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionTemplateService(db, user_id=user_id).reorder(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@router.get("/api/budgets", response_model=BudgetsResponseOut)
def api_budgets(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    today = local_today()
    view = (request.query_params.get("view") or "month").strip().lower()
    if view not in {"month", "templates", "year", "workspace"}:
        view = "month"

    ym = request.query_params.get("month")
    if ym:
        year, month = _month_query_param(ym, "month")
    else:
        year = today.year
        month = today.month

    svc = BudgetService(db, user_id=user_id)
    month_value = f"{year:04d}-{month:02d}"

    effective_budgets = []
    progress_map: dict[Optional[int], dict[str, int]] = {}
    if view in {"month", "workspace"}:
        effective_budgets = svc.effective_budgets_for_month(year, month)
        progress_map = svc.progress_for_month(year, month)

    templates = []
    if view in {"templates", "workspace"}:
        templates = svc.list_templates()

    year_value = _int_query_param(request, "year", today.year)
    if not MIN_LEDGER_DATE.year <= year_value <= MAX_LEDGER_DATE.year:
        raise HTTPException(status_code=400, detail="Invalid year value")
    yearly_budgets = []
    yearly_spent_map: dict[Optional[int], int] = {}
    if view in {"year", "workspace"}:
        yearly_budgets = svc.yearly_budgets_for_year(year_value)
        yearly_spent_map = svc.spent_by_category_for_year(year_value, through=today)

    categories = CategoryService(db, user_id=user_id).list_all()

    return {
        "view": view,
        "year": year,
        "month": month,
        "month_value": month_value,
        "budgets": [
            {
                "scope_category_id": row.scope_category_id,
                "scope_label": row.scope_label,
                "amount_cents": row.amount_cents,
                "source": row.source,
                "source_id": row.source_id,
            }
            for row in effective_budgets
        ],
        "progress": [
            {
                "scope_category_id": scope_id,
                "spent_cents": values.get("spent_cents", 0),
                "remaining_cents": values.get("remaining_cents", 0),
                "velocity_ratio": values.get("velocity_ratio", 0.0),
                "daily_remaining_cents": values.get("daily_remaining_cents", 0),
                "projected_total_cents": values.get("projected_total_cents", 0),
                "days_elapsed": values.get("days_elapsed", 0),
                "days_remaining": values.get("days_remaining", 0),
            }
            for scope_id, values in progress_map.items()
        ],
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
                "archived_at": (
                    category.archived_at.isoformat() if category.archived_at else None
                ),
            }
            for category in categories
        ],
        "templates": [
            {
                "id": tmpl.id,
                "frequency": tmpl.frequency.value,
                "category": (
                    {
                        "id": tmpl.category.id,
                        "name": tmpl.category.name,
                        "icon": tmpl.category.icon,
                        "color": tmpl.category.color,
                    }
                    if tmpl.category
                    else None
                ),
                "amount_cents": tmpl.amount_cents,
                "starts_on": tmpl.starts_on.isoformat(),
                "ends_on": tmpl.ends_on.isoformat() if tmpl.ends_on else None,
            }
            for tmpl in templates
        ],
        "year_value": year_value,
        "yearly_budgets": [
            {
                "scope_category_id": row.scope_category_id,
                "scope_label": row.scope_label,
                "amount_cents": row.amount_cents,
                "source": row.source,
                "source_id": row.source_id,
            }
            for row in yearly_budgets
        ],
        "yearly_spent": [
            {"scope_category_id": scope_id, "spent_cents": spent}
            for scope_id, spent in yearly_spent_map.items()
        ],
        "default_month_template_start": f"{today.year:04d}-{today.month:02d}-01",
        "default_year_template_start": f"{today.year:04d}-01-01",
    }


@router.get("/api/budgets/burndown", response_model=BudgetBurndownResponseOut)
def api_budget_burndown(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    today = local_today()
    month_param = (request.query_params.get("month") or "").strip()
    if month_param:
        year, month = _month_query_param(month_param, "month")
    else:
        year = today.year
        month = today.month

    scope_param = (request.query_params.get("scope") or "overall").strip()
    if scope_param == "overall":
        scope_category_id = None
    else:
        try:
            scope_category_id = int(scope_param)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid scope value") from exc

    compare_param = (request.query_params.get("compare_month") or "").strip()
    compare_year: int | None = None
    compare_month: int | None = None
    if compare_param:
        compare_year, compare_month = _month_query_param(compare_param, "compare_month")

    return BudgetService(db, user_id=user_id).burndown_for_month(
        year,
        month,
        scope_category_id=scope_category_id,
        compare_year=compare_year,
        compare_month=compare_month,
    )


@router.post("/api/budgets/overrides", response_model=BudgetOverrideOut)
def api_upsert_budget_override(
    data: BudgetOverrideIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        override = BudgetService(db, user_id=user_id).upsert_override(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": override.id,
        "year": override.year,
        "month": override.month,
        "category_id": override.category_id,
        "amount_cents": override.amount_cents,
    }


@router.delete("/api/budgets/overrides/{override_id}", response_model=StatusOut)
def api_delete_budget_override(
    override_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BudgetService(db, user_id=user_id).delete_override(override_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/budgets/templates", response_model=BudgetTemplateMutationOut)
def api_upsert_budget_template(
    data: BudgetTemplateIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        tmpl = BudgetService(db, user_id=user_id).upsert_template(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": tmpl.id,
        "frequency": tmpl.frequency.value,
        "category_id": tmpl.category_id,
        "amount_cents": tmpl.amount_cents,
        "starts_on": tmpl.starts_on.isoformat(),
        "ends_on": tmpl.ends_on.isoformat() if tmpl.ends_on else None,
    }


@router.post(
    "/api/budgets/templates/apply-from",
    response_model=BudgetTemplateMutationOut,
)
def api_apply_budget_template_from(
    data: BudgetTemplateApplyFromIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        tmpl = BudgetService(db, user_id=user_id).apply_template_from(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": tmpl.id,
        "frequency": tmpl.frequency.value,
        "category_id": tmpl.category_id,
        "amount_cents": tmpl.amount_cents,
        "starts_on": tmpl.starts_on.isoformat(),
        "ends_on": tmpl.ends_on.isoformat() if tmpl.ends_on else None,
    }


@router.delete("/api/budgets/templates/{template_id}", response_model=StatusOut)
def api_delete_budget_template(
    template_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BudgetService(db, user_id=user_id).delete_template(template_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.get("/api/recurring", response_model=RecurringResponseOut)
def api_recurring_rules(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    service = RecurringRuleService(db, user_id=user_id)
    overview_rules, stats = service.overview()
    categories = CategoryService(db, user_id=user_id).list_all()
    return {
        "rules": [
            {
                "id": item.rule.id,
                "name": item.rule.name,
                "type": item.rule.type.value,
                "currency_code": item.rule.currency_code.value,
                "amount_cents": item.rule.amount_cents,
                "monthly_equivalent_cents": item.monthly_equivalent_cents,
                "category_id": item.rule.category_id,
                "category": (
                    {
                        "id": item.rule.category.id,
                        "name": item.rule.category.name,
                        "type": item.rule.category.type.value,
                        "icon": item.rule.category.icon,
                        "color": item.rule.category.color,
                    }
                    if item.rule.category
                    else None
                ),
                "anchor_date": item.rule.anchor_date.isoformat(),
                "interval_unit": item.rule.interval_unit.value,
                "interval_count": item.rule.interval_count,
                "next_occurrence": item.rule.next_occurrence.isoformat(),
                "end_date": (
                    item.rule.end_date.isoformat() if item.rule.end_date else None
                ),
                "auto_post": item.rule.auto_post,
                "skip_weekends": item.rule.skip_weekends,
                "month_day_policy": item.rule.month_day_policy.value,
                "ended": item.ended,
            }
            for item in overview_rules
        ],
        "stats": stats,
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
    }


@router.post("/api/recurring", response_model=IdOut)
def api_create_recurring_rule(
    data: RecurringRuleIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RecurringRuleService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rule.id}


@router.put("/api/recurring/{rule_id}", response_model=IdOut)
def api_update_recurring_rule(
    rule_id: int,
    data: RecurringRuleUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RecurringRuleService(db, user_id=user_id).update(rule_id, data)
    except RecurringRuleNameRequired as exc:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "name"),
                    "msg": f"Value error, {exc}",
                    "input": data.name,
                }
            ]
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": rule.id}


@router.post("/api/recurring/{rule_id}/toggle", response_model=StatusOut)
def api_toggle_recurring_rule(
    rule_id: int,
    data: RecurringToggleIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RecurringRuleService(db, user_id=user_id).toggle_auto_post(
            rule_id, data.auto_post
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/api/recurring/{rule_id}", response_model=StatusOut)
def api_delete_recurring_rule(
    rule_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RecurringRuleService(db, user_id=user_id).delete(rule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.get(
    "/api/recurring/{rule_id}/occurrences",
    response_model=RecurringOccurrencesResponseOut,
)
def api_recurring_occurrences(
    request: Request, rule_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    service = RecurringRuleService(db, user_id=user_id)
    try:
        rule = service.get(rule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    stmt = (
        select(Transaction)
        .options(joinedload(Transaction.category))
        .where(
            Transaction.user_id == service.user_id,
            Transaction.origin_rule_id == rule_id,
            Transaction.deleted_at.is_(None),
        )
        .order_by(Transaction.occurrence_date.desc())
    )
    occurrences = db.scalars(stmt).all()

    return {
        "rule": {
            "id": rule.id,
            "name": rule.name,
            "type": rule.type.value,
            "currency_code": rule.currency_code.value,
            "amount_cents": rule.amount_cents,
            "category": (
                {
                    "id": rule.category.id,
                    "name": rule.category.name,
                    "type": rule.category.type.value,
                    "icon": rule.category.icon,
                    "color": rule.category.color,
                }
                if rule.category
                else None
            ),
            "interval_unit": rule.interval_unit.value,
            "interval_count": rule.interval_count,
            "anchor_date": rule.anchor_date.isoformat(),
            "next_occurrence": rule.next_occurrence.isoformat(),
            "end_date": rule.end_date.isoformat() if rule.end_date else None,
            "auto_post": rule.auto_post,
            "ended": service.has_ended(rule, local_today()),
        },
        "occurrences": [
            {
                "id": txn.id,
                "occurrence_date": (
                    txn.occurrence_date.isoformat() if txn.occurrence_date else None
                ),
                "amount_cents": txn.amount_cents,
                "category": (
                    {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None
                ),
                "title": txn.title,
                "created_at": txn.created_at.isoformat() if txn.created_at else None,
            }
            for txn in occurrences
        ],
    }


@router.get("/api/rules", response_model=RulesResponseOut)
def api_rules(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    rules = RuleService(db, user_id=user_id).list_all()
    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_all()
    return {
        "rules": [
            {
                "id": rule.id,
                "name": rule.name,
                "enabled": rule.enabled,
                "priority": rule.priority,
                "match_type": rule.match_type.value,
                "match_value": rule.match_value,
                "transaction_type": rule.transaction_type.value
                if rule.transaction_type
                else None,
                "min_amount_cents": rule.min_amount_cents,
                "max_amount_cents": rule.max_amount_cents,
                "set_category_id": rule.set_category_id,
                "set_category": (
                    {
                        "id": rule.set_category.id,
                        "name": rule.set_category.name,
                        "type": rule.set_category.type.value,
                        "icon": rule.set_category.icon,
                        "color": rule.set_category.color,
                    }
                    if rule.set_category
                    else None
                ),
                "add_tags": json.loads(rule.add_tags_json)
                if rule.add_tags_json
                else [],
                "budget_exclude_tag_id": rule.budget_exclude_tag_id,
                "budget_exclude_tag": (
                    {
                        "id": rule.budget_exclude_tag.id,
                        "name": rule.budget_exclude_tag.name,
                    }
                    if rule.budget_exclude_tag
                    else None
                ),
            }
            for rule in rules
        ],
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "is_hidden_from_budget": tag.is_hidden_from_budget,
            }
            for tag in tags
        ],
    }


@router.post("/api/rules", response_model=IdOut)
def api_create_rule(data: RuleIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RuleService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rule.id}


@router.put("/api/rules/{rule_id}", response_model=IdOut)
def api_update_rule(
    rule_id: int, data: RuleIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RuleService(db, user_id=user_id).update(rule_id, data)
    except ValueError as exc:
        status_code = 404 if str(exc).endswith("not found") else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"id": rule.id}


@router.post("/api/rules/{rule_id}/toggle", response_model=StatusOut)
def api_toggle_rule(
    rule_id: int,
    data: RuleToggleIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RuleService(db, user_id=user_id).toggle(rule_id, data.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/api/rules/{rule_id}", response_model=StatusOut)
def api_delete_rule(rule_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RuleService(db, user_id=user_id).delete(rule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/rules/preview", response_model=RulePreviewOut)
def api_preview_rule(data: RuleIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)

    recent = TransactionService(db, user_id=user_id).recent(limit=200)
    set_category = None
    if data.set_category_id is not None:
        set_category = db.get(Category, data.set_category_id)
        if not set_category or set_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")
        if data.transaction_type and set_category.type != data.transaction_type:
            raise HTTPException(status_code=400, detail="Category type mismatch")

    exclude_tag = None
    if data.budget_exclude_tag_id is not None:
        exclude_tag = db.get(Tag, data.budget_exclude_tag_id)
        if not exclude_tag or exclude_tag.user_id != user_id:
            raise HTTPException(status_code=400, detail="Tag not found")

    def matches(txn: Transaction) -> bool:
        if data.transaction_type and txn.type != data.transaction_type:
            return False
        if (
            data.min_amount_cents is not None
            and txn.amount_cents < data.min_amount_cents
        ):
            return False
        if (
            data.max_amount_cents is not None
            and txn.amount_cents > data.max_amount_cents
        ):
            return False
        title = (txn.title or "").strip()
        if not data.match_value:
            return False
        title_lower = title.lower()
        match_value_lower = data.match_value.lower()
        if data.match_type.value == "contains":
            return match_value_lower in title_lower
        if data.match_type.value == "equals":
            return title_lower == match_value_lower
        if data.match_type.value == "starts_with":
            return title_lower.startswith(match_value_lower)
        if data.match_type.value == "regex":
            try:
                return safe_regex_search(data.match_value, title)
            except RegexRejected:
                return False
        return False

    matches_count = 0
    sample: list[dict[str, object]] = []
    added_tags = set(data.add_tags)
    if exclude_tag:
        added_tags.add(exclude_tag.name)

    for txn in recent:
        if not matches(txn):
            continue
        matches_count += 1
        if len(sample) >= 10:
            continue
        before_category = txn.category.name if txn.category else "Uncategorized"
        after_category = before_category
        if set_category and set_category.type == txn.type:
            after_category = set_category.name
        sample.append(
            {
                "id": txn.id,
                "date": txn.date,
                "title": txn.title,
                "amount_cents": txn.amount_cents,
                "type": txn.type.value,
                "before_category": before_category,
                "after_category": after_category,
                "add_tags": sorted(added_tags),
            }
        )

    return {"matches_count": matches_count, "sample": sample}


@router.get(
    "/api/ai/rules/suggestions",
    response_model=list[RuleSuggestionOut],
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_rule_suggestions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return LLMAssistantService(db, user_id=user_id).pending_rule_suggestions()


@router.post(
    "/api/ai/rules/mine",
    response_model=list[RuleSuggestionOut],
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
async def api_ai_mine_rules(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    since_raw = request.query_params.get("since")
    since = None
    if since_raw:
        try:
            since = date.fromisoformat(since_raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid since date") from exc
        # An earlier date means all history; year 1 cannot convert to UTC.
        since = max(since, MIN_LEDGER_DATE)
    try:
        await LLMAssistantService(db, user_id=user_id).mine_rule_suggestions(
            since=since
        )
    except LLMDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return LLMAssistantService(db, user_id=user_id).pending_rule_suggestions()


@router.post(
    "/api/ai/rules/suggestions/{suggestion_id}/accept",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_accept_rule_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule_id = LLMAssistantService(db, user_id=user_id).accept_rule_suggestion(
            suggestion_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rule_id}


@router.post(
    "/api/ai/rules/suggestions/{suggestion_id}/reject",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_reject_rule_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rejected_id = LLMAssistantService(db, user_id=user_id).reject_rule_suggestion(
            suggestion_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rejected_id}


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


@router.get("/api/settings", response_model=SettingsResponseOut)
def api_settings(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return _user_settings_payload(db, user_id)


@router.get(
    "/api/settings/auto-categorization", response_model=AutoCategorizationSettingsOut
)
def api_auto_categorization_settings(request: Request, db: Session = Depends(get_db)):
    return settings_for(db, _require_current_user_id(request, db))


@router.put(
    "/api/settings/auto-categorization", response_model=AutoCategorizationSettingsOut
)
def api_update_auto_categorization(
    data: AutoCategorizationSettingsIn,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    preference = db.get(AutoCategorizationPreference, user_id)
    if preference is None:
        preference = AutoCategorizationPreference(user_id=user_id, enabled=False)
        db.add(preference)
    first_enable = data.enabled and not preference.enabled
    preference.enabled = data.enabled
    preference.threshold = data.threshold
    if first_enable:
        preference.training_status = "training"
    db.commit()
    if first_enable:
        background_tasks.add_task(train_user, db.get_bind(), user_id)
    return settings_for(db, user_id)


@router.post(
    "/api/settings/ingest-token",
    response_model=IngestTokenCreateResponseOut,
)
def api_create_or_rotate_user_ingest_token(
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    issued = issue_user_ingest_token(db, user_id)
    db.commit()
    return {
        "token": issued.raw_token,
        "ingest_token": _serialize_ingest_token_metadata(issued.ingest_token),
    }


@router.delete("/api/settings/ingest-token", response_model=StatusOut)
def api_delete_user_ingest_token(
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    revoke_user_ingest_token(db, user_id)
    db.commit()
    return {"status": "ok"}


@router.post("/api/settings/balance-anchors", response_model=IdOut)
def api_create_user_balance_anchor(
    data: BalanceAnchorIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    anchor = BalanceAnchorService(db, user_id=user_id).create(data)
    return {"id": anchor.id}


@router.put("/api/settings/balance-anchors/{anchor_id}", response_model=IdOut)
def api_update_user_balance_anchor(
    anchor_id: int,
    data: BalanceAnchorIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        anchor = BalanceAnchorService(db, user_id=user_id).update(anchor_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": anchor.id}


@router.delete("/api/settings/balance-anchors/{anchor_id}", response_model=StatusOut)
def api_delete_user_balance_anchor(
    anchor_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BalanceAnchorService(db, user_id=user_id).delete(anchor_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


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


@router.get("/api/transactions/deleted", response_model=DeletedTransactionsResponseOut)
def api_deleted_transactions(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    txn_service = TransactionService(db, user_id=user_id)
    transactions = txn_service.deleted(limit=limit, offset=(page - 1) * limit)
    return {
        "total": txn_service.count_deleted(),
        "transactions": [
            {
                "id": txn.id,
                "date": txn.date.isoformat(),
                "type": txn.type.value,
                "amount_cents": txn.amount_cents,
                "category": (
                    {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None
                ),
                "title": txn.title,
                "description": txn.description,
                "deleted_at": txn.deleted_at.isoformat() if txn.deleted_at else None,
            }
            for txn in transactions
        ],
    }


@router.post(
    "/api/transactions/deleted/restore", response_model=TransactionsRestoredOut
)
def api_restore_deleted_transactions(
    data: TransactionIdsIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        restored = TransactionService(db, user_id=user_id).restore_many(data.ids)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"restored": restored}


@router.post("/api/transactions/deleted/purge", response_model=TransactionsPurgedOut)
def api_purge_selected_deleted_transactions(
    data: TransactionIdsIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    deleted_count, _ = TransactionService(db, user_id=user_id).permanent_delete_many(
        data.ids
    )
    return {"deleted": deleted_count}


@router.post("/api/transactions/{transaction_id:int}/restore", response_model=StatusOut)
def api_restore_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).restore(transaction_id)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete(
    "/api/transactions/{transaction_id:int}/permanent",
    response_model=PermanentDeleteTransactionOut,
)
def api_permanent_delete_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        deleted_count, deleted_attachments = TransactionService(
            db, user_id=user_id
        ).permanent_delete(transaction_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail="Deleted transaction not found"
        ) from exc
    return {
        "status": "ok",
        "attachments_count": deleted_attachments,
        "deleted_count": deleted_count,
    }


@router.get(
    "/api/transactions/{transaction_id:int}", response_model=TransactionDetailOut
)
def api_get_transaction(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    durable = DurablePurchaseService(db, user_id=user_id).for_transaction(txn.id)
    TransactionService(db, user_id=user_id).hydrate_reimbursement_totals([txn])
    bank_row = db.scalar(
        select(BankStatementRow)
        .where(
            BankStatementRow.user_id == user_id,
            BankStatementRow.matched_transaction_id == txn.id,
        )
        .order_by(BankStatementRow.id)
        .limit(1)
    )
    return {
        "id": txn.id,
        "date": txn.date.isoformat(),
        "occurred_at": _occurred_at_iso(txn.occurred_at),
        "type": txn.type.value,
        "amount_cents": txn.amount_cents,
        "net_amount_cents": txn.net_amount_cents,
        "reimbursed_total_cents": txn.reimbursed_total_cents,
        "created_at": txn.created_at,
        "updated_at": txn.updated_at,
        "bank_row": (
            {
                "id": bank_row.id,
                "account_label": bank_row.account_label,
                "booking_date": bank_row.booking_date,
            }
            if bank_row
            else None
        ),
        "category_id": txn.category_id,
        "category": (
            {
                "id": txn.category.id,
                "name": txn.category.name,
                "type": txn.category.type.value,
                "icon": txn.category.icon,
                "color": txn.category.color,
            }
            if txn.category
            else None
        ),
        # Postings of rules saved without a name were stored without a title.
        "title": txn.title if (txn.title or "").strip() else txn.category.name,
        "description": txn.description,
        "latitude": float(txn.latitude) if txn.latitude is not None else None,
        "longitude": float(txn.longitude) if txn.longitude is not None else None,
        "is_reimbursement": txn.is_reimbursement,
        "tags": sorted(tag.name for tag in (txn.tags or [])),
        "durable_purchase": (
            {
                "expected_lifespan_days": durable.expected_lifespan_days,
                "acquired_on": durable.acquired_on.isoformat(),
                "ended_on": durable.ended_on,
            }
            if durable
            else None
        ),
        "attachments": [_serialize_attachment(a) for a in txn.attachments],
    }


@router.post(
    "/api/transactions/{transaction_id:int}/durable",
    response_model=DurablePurchaseMutationOut,
)
def api_upsert_durable_purchase(
    transaction_id: int,
    data: DurablePurchaseIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        durable = DurablePurchaseService(db, user_id=user_id).upsert(
            transaction_id, data
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "transaction_id": durable.transaction_id,
        "expected_lifespan_days": durable.expected_lifespan_days,
        "acquired_on": durable.acquired_on.isoformat(),
        "ended_on": durable.ended_on,
    }


@router.delete(
    "/api/transactions/{transaction_id:int}/durable", response_model=StatusOut
)
def api_delete_durable_purchase(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    DurablePurchaseService(db, user_id=user_id).delete(transaction_id)
    return {"status": "ok"}


@router.get(
    "/api/transactions/{transaction_id:int}/attachments",
    response_model=ReceiptAttachmentsResponseOut,
)
def api_list_transaction_attachments(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    attachments = ReceiptAttachmentService(db, user_id=user_id).list_for_transaction(
        transaction_id
    )
    return {"attachments": [_serialize_attachment(a) for a in attachments]}


@router.post(
    "/api/transactions/{transaction_id:int}/attachments",
    response_model=ReceiptAttachmentOut,
)
def api_upload_transaction_attachment(
    transaction_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    replaces_attachment_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    service = ReceiptAttachmentService(db, user_id=user_id)
    # A replacement takes its target's slot, so it works at the attachment limit.
    replaced = None
    if replaces_attachment_id is not None:
        try:
            replaced = service.get(replaces_attachment_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if replaced.transaction_id != transaction_id:
            raise HTTPException(
                status_code=400,
                detail="Attachment belongs to another transaction",
            )
    current_count = service.count_for_transaction(transaction_id)
    if replaced is not None:
        current_count -= 1
    if current_count >= service.MAX_ATTACHMENTS_PER_TRANSACTION:
        raise HTTPException(
            status_code=400,
            detail=(
                translate(
                    "Maximum {value} attachments per transaction",
                    value=service.MAX_ATTACHMENTS_PER_TRANSACTION,
                )
            ),
        )

    original_filename = (file.filename or "").strip()
    if not original_filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    mime_type = (file.content_type or "").lower()
    if mime_type not in service.ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported attachment type")

    storage_key = service.generate_storage_key(transaction_id, original_filename)
    full_path = service.path_for_storage_key(storage_key)
    full_path.parent.mkdir(parents=True, exist_ok=True)

    max_bytes = get_settings().receipt_max_bytes
    size_bytes = 0
    digest = hashlib.sha256()
    try:
        with open(full_path, "wb") as out:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                size_bytes += len(chunk)
                if size_bytes > max_bytes:
                    full_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=400,
                        detail=translate(
                            "Attachment exceeds max size of {max_bytes} bytes",
                            max_bytes=max_bytes,
                        ),
                    )
                digest.update(chunk)
                out.write(chunk)
    finally:
        file.file.close()

    if size_bytes == 0:
        full_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Attachment is empty")

    reads_items = (
        mime_type in READABLE_RECEIPT_TYPES and "receipt_items" in enabled_features(db)
    )
    attachment = service.create_metadata(
        transaction_id=transaction_id,
        storage_key=storage_key,
        original_filename=original_filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256_hex=digest.hexdigest(),
        replaces=replaced,
        items_status="reading" if reads_items else None,
    )
    if reads_items:
        background_tasks.add_task(
            read_receipt_in_background, db.get_bind(), user_id, attachment.id
        )
    return _serialize_attachment(attachment)


@router.post(
    "/api/attachments/{attachment_id}/items/read",
    response_model=ReceiptAttachmentOut,
    dependencies=[Depends(require_ai_feature("receipt_items"))],
)
def api_read_attachment_items(
    attachment_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        attachment = ReceiptAttachmentService(db, user_id=user_id).get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if attachment.mime_type not in READABLE_RECEIPT_TYPES:
        raise HTTPException(status_code=400, detail="Only images can be read")
    if attachment.items_status == "reading":
        raise HTTPException(status_code=409, detail="The receipt is being read")
    attachment.items_status = "reading"
    attachment.items_error = None
    db.commit()
    background_tasks.add_task(
        read_receipt_in_background, db.get_bind(), user_id, attachment.id
    )
    return _serialize_attachment(attachment)


@router.put(
    "/api/attachments/{attachment_id}/items/{item_id}",
    response_model=ReceiptAttachmentOut,
)
def api_update_attachment_item(
    attachment_id: int,
    item_id: int,
    payload: ReceiptItemProductIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """Names an item's product, on this receipt and every item with its label."""
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        attachment = ReceiptAttachmentService(db, user_id=user_id).get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    item = next((item for item in attachment.items if item.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    # Label memory reads earlier items with this label, so they all take the name.
    db.execute(
        update(ReceiptItem)
        .where(ReceiptItem.user_id == user_id, ReceiptItem.label == item.label)
        .values(product=payload.product, product_named_by_user=True)
    )
    db.commit()
    db.refresh(attachment)
    for item in attachment.items:
        db.refresh(item)
    return _serialize_attachment(attachment)


@router.get(
    "/api/attachments/{attachment_id}/download",
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                "application/pdf": {},
                "image/jpeg": {},
                "image/png": {},
                "image/webp": {},
            }
        }
    },
)
def api_download_attachment(
    request: Request, attachment_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        attachment = service.get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = service.path_for_storage_key(attachment.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")

    etag = f'"{attachment.sha256_hex}"'
    cache_control = "private, no-cache"
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": cache_control},
        )

    return FileResponse(
        path,
        media_type=attachment.mime_type,
        filename=attachment.original_filename,
        content_disposition_type="inline",
        headers={"ETag": etag, "Cache-Control": cache_control},
    )


@router.get(
    "/api/attachments/{attachment_id}/thumbnail",
    response_class=FileResponse,
    responses={200: {"content": {"image/webp": {}}}},
)
def api_attachment_thumbnail(
    request: Request, attachment_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        attachment = service.get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        thumb_path = service.ensure_thumbnail(attachment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if thumb_path is None:
        raise HTTPException(status_code=404, detail="No thumbnail available")

    # Named after the cached file, so copies from earlier cache layouts revalidate.
    etag = f'"{thumb_path.stem}"'
    cache_control = "private, no-cache"
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": cache_control},
        )
    return FileResponse(
        thumb_path,
        media_type="image/webp",
        headers={"ETag": etag, "Cache-Control": cache_control},
    )


@router.delete("/api/attachments/{attachment_id}", response_model=StatusOut)
def api_delete_attachment(
    attachment_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        service.delete(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.get(
    "/api/transactions/{transaction_id:int}/reimbursements",
    response_model=TransactionReimbursementsResponseOut,
)
def api_transaction_reimbursements(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    reimbursements = ReimbursementService(db, user_id=user_id)
    if txn.type == TransactionType.income:
        allocated_total = (
            reimbursements.allocated_total_for_reimbursement(txn.id)
            if txn.is_reimbursement
            else 0
        )
        remaining_to_allocate = (
            max(0, txn.amount_cents - allocated_total) if txn.is_reimbursement else 0
        )
        allocations = (
            reimbursements.allocations_for_reimbursement(txn.id)
            if txn.is_reimbursement
            else []
        )
        return {
            "mode": "income",
            "is_reimbursement": txn.is_reimbursement,
            "allocated_total_cents": allocated_total,
            "remaining_to_allocate_cents": remaining_to_allocate,
            "allocations_out": [
                {
                    "allocation_id": alloc.id,
                    "amount_cents": alloc.amount_cents,
                    "expense_transaction": {
                        "id": alloc.expense_transaction.id,
                        "date": alloc.expense_transaction.date.isoformat(),
                        "title": alloc.expense_transaction.title,
                        "deleted_at": alloc.expense_transaction.deleted_at.isoformat()
                        if alloc.expense_transaction.deleted_at
                        else None,
                        "category": (
                            {
                                "id": alloc.expense_transaction.category.id,
                                "name": alloc.expense_transaction.category.name,
                                "type": alloc.expense_transaction.category.type.value,
                            }
                            if alloc.expense_transaction.category
                            else None
                        ),
                    },
                }
                for alloc in allocations
            ],
        }

    reimbursed_total = reimbursements.reimbursed_total_for_expense(txn.id)
    net_cost = max(0, txn.amount_cents - reimbursed_total)
    allocations_in = reimbursements.allocations_for_expense(txn.id)
    return {
        "mode": "expense",
        "reimbursed_total_cents": reimbursed_total,
        "net_cost_cents": net_cost,
        "allocations_in": [
            {
                "allocation_id": alloc.id,
                "amount_cents": alloc.amount_cents,
                "reimbursement_transaction": {
                    "id": alloc.reimbursement_transaction.id,
                    "date": alloc.reimbursement_transaction.date.isoformat(),
                    "title": alloc.reimbursement_transaction.title,
                    "deleted_at": alloc.reimbursement_transaction.deleted_at.isoformat()
                    if alloc.reimbursement_transaction.deleted_at
                    else None,
                    "category": (
                        {
                            "id": alloc.reimbursement_transaction.category.id,
                            "name": alloc.reimbursement_transaction.category.name,
                            "type": alloc.reimbursement_transaction.category.type.value,
                        }
                        if alloc.reimbursement_transaction.category
                        else None
                    ),
                },
            }
            for alloc in allocations_in
        ],
    }


@router.get(
    "/api/transactions/{transaction_id:int}/open-reimbursements",
    response_model=OpenReimbursementsResponseOut,
)
def api_transaction_open_reimbursements(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        data = ReimbursementService(
            db, user_id=user_id
        ).open_reimbursements_for_expense(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "remaining_unreimbursed_cents": data["remaining_unreimbursed_cents"],
        "results": [
            {
                "reimbursement": {
                    "id": row["reimbursement"].id,
                    "date": row["reimbursement"].date.isoformat(),
                    "amount_cents": row["reimbursement"].amount_cents,
                    "title": row["reimbursement"].title,
                    "category": (
                        {
                            "id": row["reimbursement"].category.id,
                            "name": row["reimbursement"].category.name,
                            "type": row["reimbursement"].category.type.value,
                        }
                        if row["reimbursement"].category
                        else None
                    ),
                },
                "remaining_to_allocate_cents": row["remaining_to_allocate_cents"],
                "allocated_to_this_cents": row["allocated_to_this_cents"],
                "suggested_amount_cents": row["suggested_amount_cents"],
            }
            for row in data["results"]
        ],
    }


@router.get(
    "/api/reimbursements/{reimbursement_id}/expense-search",
    response_model=ReimbursementExpenseSearchResponseOut,
)
def api_reimbursement_expense_search(
    reimbursement_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    query = str(request.query_params.get("q") or "").strip()
    try:
        results = ReimbursementService(
            db, user_id=user_id
        ).search_expenses_for_reimbursement(reimbursement_id, query=query, limit=25)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "results": [
            {
                "expense": {
                    "id": row["expense"].id,
                    "date": row["expense"].date.isoformat(),
                    "amount_cents": row["expense"].amount_cents,
                    "title": row["expense"].title,
                    "category": (
                        {
                            "id": row["expense"].category.id,
                            "name": row["expense"].category.name,
                            "type": row["expense"].category.type.value,
                        }
                        if row["expense"].category
                        else None
                    ),
                },
                "reimbursed_total_cents": row["reimbursed_total_cents"],
                "remaining_unreimbursed_cents": row["remaining_unreimbursed_cents"],
                "allocated_to_this_cents": row["allocated_to_this_cents"],
                "suggested_amount_cents": row["suggested_amount_cents"],
            }
            for row in results
        ]
    }


@router.post(
    "/api/reimbursements/{reimbursement_id}/allocations",
    response_model=AllocationIDOut,
)
def api_upsert_reimbursement_allocation(
    reimbursement_id: int,
    data: ReimbursementAllocationIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        allocation = ReimbursementService(db, user_id=user_id).upsert_allocation(
            reimbursement_id, data.expense_transaction_id, data.amount_cents
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"allocation_id": allocation.id}


@router.delete(
    "/api/reimbursements/allocations/{allocation_id}", response_model=StatusOut
)
def api_delete_reimbursement_allocation(
    allocation_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        ReimbursementService(db, user_id=user_id).delete_allocation(allocation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.put(
    "/api/transactions/{transaction_id:int}",
    response_model=TransactionSavedOut,
    responses={
        409: {
            "model": ErrorDetailOut,
            "description": "The transaction was changed since expected_updated_at",
        }
    },
)
def api_update_transaction(
    transaction_id: int,
    data: TransactionIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).update(transaction_id, data)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": txn.id, "updated_at": txn._saved_updated_at}


@router.delete("/api/transactions/{transaction_id:int}", response_model=StatusOut)
def api_delete_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).soft_delete(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/transactions", response_model=IdOut)
def api_create_transaction(
    data: TransactionIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": txn.id}


@router.get(
    "/api/ai/transaction-suggestions",
    response_model=list[TransactionSuggestionOut],
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_transaction_suggestions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    transaction_id_raw = request.query_params.get("transaction_id")
    try:
        transaction_id = int(transaction_id_raw) if transaction_id_raw else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid transaction_id") from exc
    return LLMAssistantService(db, user_id=user_id).pending_transaction_suggestions(
        transaction_id=transaction_id
    )


@router.post(
    "/api/ai/transactions/{transaction_id:int}/triage",
    response_model=TransactionSuggestionOut | None,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
async def api_ai_triage_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    service = LLMAssistantService(db, user_id=user_id)
    try:
        suggestion = await service.suggest_uncategorized_transaction(transaction_id)
    except LLMDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if suggestion is None:
        return None
    return service.pending_transaction_suggestions(transaction_id=transaction_id)[0]


@router.post(
    "/api/ai/transaction-suggestions/{suggestion_id}/accept",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_accept_transaction_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = LLMAssistantService(
            db, user_id=user_id
        ).accept_transaction_suggestion(suggestion_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": transaction_id}


@router.post(
    "/api/ai/transaction-suggestions/{suggestion_id}/reject",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_reject_transaction_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = LLMAssistantService(
            db, user_id=user_id
        ).reject_transaction_suggestion(suggestion_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": transaction_id}


@router.post("/api/transactions/bulk/preview", response_model=BulkEditResponseOut)
def api_transactions_bulk_preview(
    payload: BulkEditRequestIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    transactions, skipped_count = _resolve_bulk_transactions(payload, db, user_id)
    operation = payload.operation

    counts = {
        "category_changed": 0,
        "tags_added": 0,
        "tags_removed": 0,
        "tags_replaced": 0,
        "deleted": 0,
        "restored": 0,
    }

    target_category = None
    if operation.set_category_id is not None:
        target_category = db.get(Category, operation.set_category_id)
        if not target_category or target_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")

    tag_patch = operation.tag_patch
    patch_tag_names = [
        tag.strip() for tag in (tag_patch.tags if tag_patch else []) if tag.strip()
    ]
    for txn in transactions:
        if target_category is not None:
            if txn.type != target_category.type:
                raise HTTPException(
                    status_code=400,
                    detail="Category type mismatch in selected transactions",
                )
            if txn.category_id != target_category.id:
                counts["category_changed"] += 1

        if tag_patch:
            existing_lower = {tag.name.lower() for tag in txn.tags}
            if tag_patch.mode == "add":
                counts["tags_added"] += len(
                    [
                        name
                        for name in patch_tag_names
                        if name.lower() not in existing_lower
                    ]
                )
            if tag_patch.mode == "remove":
                counts["tags_removed"] += len(
                    [name for name in patch_tag_names if name.lower() in existing_lower]
                )
            if tag_patch.mode in {"replace", "clear"}:
                next_names = (
                    {name.lower() for name in patch_tag_names}
                    if tag_patch.mode == "replace"
                    else set()
                )
                if existing_lower != next_names:
                    counts["tags_replaced"] += 1

        if operation.lifecycle == "soft_delete":
            counts["deleted"] += 1
        if operation.lifecycle == "restore":
            counts["restored"] += 1

    return {
        "resolved_count": len(transactions),
        "eligible_count": len(transactions),
        "skipped_count": skipped_count,
        "sample_ids": [txn.id for txn in transactions[:20]],
        "changes": counts,
    }


@router.post("/api/transactions/bulk/apply", response_model=BulkEditResponseOut)
def api_transactions_bulk_apply(
    payload: BulkEditRequestIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    transactions, skipped_count = _resolve_bulk_transactions(payload, db, user_id)
    operation = payload.operation

    counts = {
        "category_changed": 0,
        "tags_added": 0,
        "tags_removed": 0,
        "tags_replaced": 0,
        "deleted": 0,
        "restored": 0,
    }
    if not transactions:
        return {
            "resolved_count": 0,
            "eligible_count": 0,
            "skipped_count": skipped_count,
            "sample_ids": [],
            "changes": counts,
        }

    txn_service = TransactionService(db, user_id=user_id)
    if operation.lifecycle == "soft_delete":
        counts["deleted"] = txn_service.soft_delete_many(
            [txn.id for txn in transactions]
        )
        return {
            "resolved_count": len(transactions),
            "eligible_count": len(transactions),
            "skipped_count": skipped_count,
            "sample_ids": [txn.id for txn in transactions[:20]],
            "changes": counts,
        }
    if operation.lifecycle == "restore":
        try:
            counts["restored"] = txn_service.restore_many(
                [txn.id for txn in transactions]
            )
        except TransactionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "resolved_count": len(transactions),
            "eligible_count": len(transactions),
            "skipped_count": skipped_count,
            "sample_ids": [txn.id for txn in transactions[:20]],
            "changes": counts,
        }

    target_category = None
    if operation.set_category_id is not None:
        target_category = db.get(Category, operation.set_category_id)
        if not target_category or target_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")

    tag_patch = operation.tag_patch
    tag_service = TagService(db, user_id=user_id)
    patch_tags = []
    if tag_patch and tag_patch.mode in {"add", "replace"}:
        try:
            patch_tags = tag_service.resolve_typed(
                [name for name in tag_patch.tags if name.strip()]
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    patch_tag_name_set = (
        {tag.name.lower() for tag in patch_tags}
        if tag_patch and tag_patch.mode in {"add", "replace"}
        else {
            tag.strip().lower()
            for tag in (tag_patch.tags if tag_patch else [])
            if tag.strip()
        }
    )

    for txn in transactions:
        if target_category is not None:
            if txn.type != target_category.type:
                raise HTTPException(
                    status_code=400,
                    detail="Category type mismatch in selected transactions",
                )
            if txn.category_id != target_category.id:
                txn.category_id = target_category.id
                txn.auto_category_confidence = None
                counts["category_changed"] += 1

        if not tag_patch:
            continue
        tag_ids_before = {tag.id for tag in txn.tags}
        existing_by_lower = {tag.name.lower(): tag for tag in txn.tags}
        if tag_patch.mode == "add":
            for patch_tag in patch_tags:
                if patch_tag.name.lower() in existing_by_lower:
                    continue
                txn.tags.append(patch_tag)
                counts["tags_added"] += 1
        elif tag_patch.mode == "remove":
            before_count = len(txn.tags)
            txn.tags = [
                tag for tag in txn.tags if tag.name.lower() not in patch_tag_name_set
            ]
            counts["tags_removed"] += before_count - len(txn.tags)
        elif tag_patch.mode == "replace":
            if {tag.name.lower() for tag in txn.tags} != patch_tag_name_set:
                txn.tags = patch_tags.copy()
                counts["tags_replaced"] += 1
        elif tag_patch.mode == "clear" and txn.tags:
            txn.tags = []
            counts["tags_replaced"] += 1
        # Tag links leave the transactions row alone; stamp it for
        # expected_updated_at.
        if {tag.id for tag in txn.tags} != tag_ids_before:
            txn.updated_at = utc_now()

    db.commit()
    return {
        "resolved_count": len(transactions),
        "eligible_count": len(transactions),
        "skipped_count": skipped_count,
        "sample_ids": [txn.id for txn in transactions[:20]],
        "changes": counts,
    }


@router.get(
    "/api/transactions/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def api_export_transactions_csv(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    transactions = TransactionService(db, user_id=user_id).all_for_period(
        period, filters
    )
    csv_text = CSVService(db, user_id=user_id).export(transactions)
    filename = f"transactions_{period.start}_{period.end}.csv"
    return StreamingResponse(
        iter([csv_text]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/transactions", response_model=TransactionsResponseOut)
def api_transactions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    page = _int_query_param(request, "page", 1)
    page = max(page, 1)
    limit = _int_query_param(request, "limit", 50)
    # A printout gathers every row 1000 at a time; each page stays a few MB.
    limit = min(max(limit, 1), 1000)
    offset = (page - 1) * limit
    txn_service = TransactionService(db, user_id=user_id)
    items = txn_service.list_for_period(period, filters, limit=limit + 1, offset=offset)
    has_more = len(items) > limit
    items = items[:limit]

    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_filter_options(
        (*filters.included_tag_ids, *filters.excluded_tag_ids)
    )
    return {
        "items": [_serialize_transaction_item(txn) for txn in items],
        "page": page,
        "limit": limit,
        "has_more": has_more,
        "total": txn_service.count_for_period(period, filters),
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "type": filters.type.value if filters.type else None,
            "category_id": filters.category_id,
            "tag_id": filters.tag_id,
            "included_tag_ids": list(filters.included_tag_ids),
            "excluded_tag_ids": list(filters.excluded_tag_ids),
            "query": filters.query,
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "archived_at": tag.archived_at,
            }
            for tag in tags
        ],
    }


@router.get("/api/transactions/summary", include_in_schema=False)
def api_transactions_summary(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    return TransactionService(db, user_id=user_id).summary_for_period(period, filters)


def _uncategorized_category_ids(db: Session, user_id: int) -> list[int]:
    return [
        int(row.id)
        for row in db.execute(
            select(Category.id).where(
                Category.user_id == user_id,
                func.lower(Category.name) == "uncategorized",
            )
        )
    ]


def _uncategorized_count(db: Session, user_id: int) -> int:
    return TransactionService(db, user_id=user_id).count_for_period(
        resolve_period("all", None, None, today=local_today()),
        TransactionFilters(
            matched_category_ids=_uncategorized_category_ids(db, user_id)
        ),
    )


@router.get(
    "/api/transactions/uncategorized",
    response_model=UncategorizedTransactionsResponseOut,
)
def api_uncategorized_transactions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    page = _int_query_param(request, "page", 1)
    page = max(page, 1)
    limit = _int_query_param(request, "limit", 50)
    limit = min(max(limit, 1), 100)
    offset = (page - 1) * limit

    txn_service = TransactionService(db, user_id=user_id)
    uncategorized_ids = _uncategorized_category_ids(db, user_id)

    filters.matched_category_ids = uncategorized_ids
    items = txn_service.list_for_period(
        period,
        filters,
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(items) > limit
    items = items[:limit]
    total = txn_service.count_for_period(period, filters)

    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_all()
    suggestions = suggestions_for(db, user_id, items)
    return {
        "items": [
            {
                **_serialize_transaction_item(txn),
                "suggestion": (
                    {
                        "category_id": suggestions[txn.id].category_id,
                        "confidence": suggestions[txn.id].confidence,
                    }
                    if txn.id in suggestions
                    else None
                ),
            }
            for txn in items
        ],
        "page": page,
        "limit": limit,
        "has_more": has_more,
        "total": total,
        "definition": {
            "category_name": "Uncategorized",
            "matched_category_ids": uncategorized_ids,
        },
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "type": filters.type.value if filters.type else None,
            "category_id": filters.category_id,
            "tag_id": filters.tag_id,
            "included_tag_ids": list(filters.included_tag_ids),
            "excluded_tag_ids": list(filters.excluded_tag_ids),
            "query": filters.query,
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [{"id": tag.id, "name": tag.name} for tag in tags],
    }


@router.post(
    "/api/transactions/{transaction_id:int}/category-suggestion/dismiss",
    response_model=StatusOut,
)
def api_dismiss_category_suggestion(
    transaction_id: int,
    data: CategorySuggestionDismissIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    category = db.get(Category, data.category_id)
    if category is None or category.user_id != user_id:
        raise HTTPException(status_code=400, detail="Category not found")
    txn.category_suggestion_dismissed_id = category.id
    db.commit()
    return {"status": "ok"}


@router.get("/api/insights/month-grid", response_model=InsightsMonthGridResponseOut)
def api_insights_month_grid(
    request: Request,
    kind: Literal["expense", "income", "tag"] = "expense",
    spread_durables: bool = False,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    return InsightsService(db, user_id=user_id).month_grid(
        kind, today=local_today(), spread_durables=spread_durables
    )


@router.get(
    "/api/insights/recurring-split", response_model=InsightsRecurringSplitResponseOut
)
def api_insights_recurring_split(
    request: Request, spread_durables: bool = False, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    return InsightsService(db, user_id=user_id).recurring_split(
        today=local_today(), spread_durables=spread_durables
    )


@router.get("/api/insights/day-calendar", response_model=InsightsDayCalendarResponseOut)
def api_insights_day_calendar(
    request: Request, spread_durables: bool = False, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    return InsightsService(db, user_id=user_id).day_calendar(
        today=local_today(), spread_durables=spread_durables
    )


@router.get(
    "/api/insights/budget-history", response_model=InsightsBudgetHistoryResponseOut
)
def api_insights_budget_history(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    months = InsightsService.grid_months(local_today())
    labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
    return {
        "months": labels,
        "current_month": labels[-1],
        "rows": BudgetService(db, user_id=user_id).history(months),
    }


def _full_month_expenses(
    series: list[dict[str, object]], period: Period, today: date
) -> list[int]:
    """Spending of the charted months that are over and wholly in the period.

    The month in progress and a month the period only partly covers never enter
    the monthly average; All time also skips months without transactions.
    """
    expenses = []
    for point in series:
        first = month_start(cast(int, point["year"]), cast(int, point["month"]))
        last = month_end(first.year, first.month)
        if first < period.start or last > period.end or last >= today:
            continue
        if period.slug == "all" and not (
            point["income_cents"] or point["expense_cents"]
        ):
            continue
        expenses.append(cast(int, point["expense_cents"]))
    return expenses


@router.get("/api/insights", response_model=InsightsResponseOut)
def api_insights(
    request: Request, spread_durables: bool = False, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    filters.type = None
    tag_ids = list(filters.included_tag_ids)
    excluded_tag_ids = filters.excluded_tag_ids

    insights = InsightsService(db, user_id=user_id)
    series = insights.monthly_series(
        period,
        tag_ids=tag_ids,
        excluded_tag_ids=excluded_tag_ids,
        spread_durables=spread_durables,
    )
    full_month_expenses = _full_month_expenses(series, period, local_today())
    totals = MetricsService(db, user_id=user_id).kpis(
        period, tag_ids=tag_ids, excluded_tag_ids=excluded_tag_ids
    )
    if period.slug == "all":
        # All time counts only months with transactions, so gaps in the ledger
        # do not lower the monthly average.
        month_count = db.scalar(
            select(
                func.count(func.distinct(func.strftime("%Y-%m", Transaction.date)))
            ).where(
                Transaction.user_id == user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date <= period.end,
            )
        )
    else:
        month_count = (
            (period.end.year - period.start.year) * 12
            + period.end.month
            - period.start.month
            + 1
        )
    expense_breakdown = MetricsService(db, user_id=user_id).category_breakdown(
        period,
        TransactionType.expense,
        tag_ids=tag_ids,
        excluded_tag_ids=excluded_tag_ids,
    )
    income_breakdown = MetricsService(db, user_id=user_id).category_breakdown(
        period,
        TransactionType.income,
        tag_ids=tag_ids,
        excluded_tag_ids=excluded_tag_ids,
    )
    deltas = insights.expense_category_deltas(
        period,
        tag_ids=tag_ids,
        excluded_tag_ids=excluded_tag_ids,
        spread_durables=spread_durables,
    )
    top_tags = insights.top_tags(
        period,
        transaction_type=TransactionType.expense,
        tag_ids=tag_ids,
        excluded_tag_ids=excluded_tag_ids,
    )

    all_categories = CategoryService(db, user_id=user_id).list_all()
    expense_categories = [
        category
        for category in all_categories
        if category.type == TransactionType.expense
    ]
    expense_category_ids = {category.id for category in expense_categories}
    trend_category_raw = str(request.query_params.get("trend_category") or "").strip()
    trend_category_id = None
    if trend_category_raw:
        try:
            candidate_id = int(trend_category_raw)
        except ValueError:
            candidate_id = None
        if candidate_id in expense_category_ids:
            trend_category_id = candidate_id
    if trend_category_id is None and expense_categories:
        trend_category_id = expense_categories[0].id
    trend = (
        insights.category_trend(
            trend_category_id,
            end=period.end,
            months_back=12,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
            spread_durables=spread_durables,
        )
        if trend_category_id
        else []
    )

    budget_month = str(request.query_params.get("budget_month") or "")
    if not budget_month:
        budget_month = f"{period.end.year:04d}-{period.end.month:02d}"
    byear, bmonth = _month_query_param(budget_month, "budget_month")
    budget_month = f"{byear:04d}-{bmonth:02d}"
    budget_service = BudgetService(db, user_id=user_id)
    budget_effective = budget_service.effective_budgets_for_month(byear, bmonth)
    budget_progress_raw = budget_service.progress_for_month(byear, bmonth)
    budget_progress = {
        str(scope_id) if scope_id is not None else "null": {
            "spent_cents": values.get("spent_cents", 0),
            "remaining_cents": values.get("remaining_cents", 0),
        }
        for scope_id, values in budget_progress_raw.items()
    }

    all_tags = TagService(db, user_id=user_id).list_filter_options(
        (*tag_ids, *filters.excluded_tag_ids)
    )

    return {
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "tag_id": filters.tag_id,
            "included_tag_ids": tag_ids,
            "excluded_tag_ids": list(filters.excluded_tag_ids),
        },
        "tags": [
            {"id": t.id, "name": t.name, "archived_at": t.archived_at} for t in all_tags
        ],
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in all_categories
        ],
        "series": series,
        "expense_breakdown": expense_breakdown,
        "income_breakdown": income_breakdown,
        "deltas": deltas,
        "top_tags": top_tags,
        "trend_category_id": trend_category_id,
        "trend": trend,
        "budget_month": budget_month,
        "budget_effective": budget_effective,
        "budget_progress": budget_progress,
        "recurring_cents": insights.grouped_amounts(
            TransactionType.expense,
            period.start,
            period.end,
            lambda txn: [txn.origin_rule_id.is_not(None)],
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        ).get((True,), 0),
        "income_cents": totals["income"],
        "expense_cents": totals["expenses"],
        "month_count": month_count,
        "full_month_count": len(full_month_expenses),
        # Rounded half up; spending is never negative.
        "average_monthly_expense_cents": (
            (2 * sum(full_month_expenses) + len(full_month_expenses))
            // (2 * len(full_month_expenses))
            if full_month_expenses
            else None
        ),
    }


@router.get("/api/insights/flow", response_model=InsightsFlowResponseOut)
def api_insights_flow(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    filters.type = None
    tag_ids = list(filters.included_tag_ids)
    flow = InsightsService(db, user_id=user_id).flow_data(
        period,
        tag_ids=tag_ids,
        excluded_tag_ids=filters.excluded_tag_ids,
    )
    return {
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "tag_id": filters.tag_id,
            "included_tag_ids": tag_ids,
            "excluded_tag_ids": list(filters.excluded_tag_ids),
        },
        "nodes": flow["nodes"],
        "links": flow["links"],
    }


@router.get("/api/forecast", response_model=ForecastResponseOut)
def api_forecast(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    horizon_raw = (request.query_params.get("horizon") or "6").strip()
    mode = (request.query_params.get("mode") or "full").strip().lower()
    try:
        horizon = int(horizon_raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid horizon value") from exc
    if horizon not in {3, 6, 12}:
        raise HTTPException(status_code=400, detail="Invalid horizon value")
    try:
        return ForecastService(db, user_id=user_id).forecast(horizon=horizon, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/forecast/scenario", response_model=ForecastScenarioResponseOut)
def api_forecast_scenario(
    data: ForecastScenarioIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    mode = (request.query_params.get("mode") or "full").strip().lower()
    try:
        return ForecastService(db, user_id=user_id).scenario(payload=data, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/digest", response_model=DigestResponseOut)
def api_digest(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    week_of_param = (request.query_params.get("week_of") or "").strip()
    week_of: date | None = None
    if week_of_param:
        try:
            week_of = date.fromisoformat(week_of_param)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Invalid week_of value"
            ) from exc
        if not MIN_LEDGER_DATE <= week_of <= MAX_LEDGER_DATE:
            raise HTTPException(status_code=400, detail="Invalid week_of value")
    return DigestService(db, user_id=user_id).weekly_digest(week_of=week_of)


@router.get("/api/durable-purchases", response_model=DurablePurchasesResponseOut)
def api_durable_purchases(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    filters = filters_from_request(request)
    items = DurablePurchaseService(db, user_id=user_id).list_computed(
        tag_ids=filters.included_tag_ids, excluded_tag_ids=filters.excluded_tag_ids
    )
    return {"items": items}


@router.get(
    "/api/dashboard",
    response_model=DashboardResponseOut,
)
def api_dashboard(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    filters.type = None
    metrics_service = MetricsService(db, user_id=user_id)
    txn_service = TransactionService(db, user_id=user_id)
    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_filter_options(
        (*filters.included_tag_ids, *filters.excluded_tag_ids)
    )
    has_any_transactions = txn_service.has_any()
    included_tag_ids = list(filters.included_tag_ids)
    has_tag_scope = bool(included_tag_ids or filters.excluded_tag_ids)

    donut_context: dict[str, object] = {"has_any_transactions": has_any_transactions}
    if has_any_transactions:
        donut_context.update(
            {
                "mode": "both",
                # Every category: a top-N cut would leave the ring's total short of its percentages.
                "expense_breakdown": metrics_service.category_breakdown(
                    period,
                    TransactionType.expense,
                    tag_ids=included_tag_ids,
                    excluded_tag_ids=filters.excluded_tag_ids,
                    limit=None,
                ),
                "income_breakdown": metrics_service.category_breakdown(
                    period,
                    TransactionType.income,
                    tag_ids=included_tag_ids,
                    excluded_tag_ids=filters.excluded_tag_ids,
                ),
            }
        )
    kpis = metrics_service.kpis(
        period,
        tag_ids=included_tag_ids,
        excluded_tag_ids=filters.excluded_tag_ids,
    )
    sparklines = metrics_service.kpi_sparklines(
        period,
        tag_ids=included_tag_ids,
        excluded_tag_ids=filters.excluded_tag_ids,
        include_balance=not has_tag_scope,
    )
    # The balance is labelled "as of today" for periods that reach today, so it
    # must not count transactions dated later in the period.
    balance_target = min(
        datetime.combine(period.end, datetime.max.time()),
        datetime.now(ZoneInfo(get_settings().timezone)).replace(tzinfo=None),
    )
    if has_tag_scope or period.end >= local_today():
        kpis["balance"] = BalanceAnchorService(db, user_id=user_id).balance_as_of(
            balance_target
        )
    if has_tag_scope:
        actual_sparklines = metrics_service.kpi_sparklines(period)
        sparklines["balance"] = actual_sparklines["balance"]
    deltas = None
    comparison_period = None
    duration_days = (period.end - period.start).days + 1
    if period.slug != "all" and duration_days <= 370:
        # A period in progress compares its days so far with as many days at the
        # start of the previous period, never with the whole of it.
        current_window, prev_period = comparison_windows(period, local_today())
        current = (
            kpis
            if current_window == period
            else metrics_service.kpis(
                current_window,
                tag_ids=included_tag_ids,
                excluded_tag_ids=filters.excluded_tag_ids,
            )
        )
        prev = metrics_service.kpis(
            prev_period,
            tag_ids=included_tag_ids,
            excluded_tag_ids=filters.excluded_tag_ids,
        )
        if has_tag_scope:
            prev["balance"] = BalanceAnchorService(db, user_id=user_id).balance_as_of(
                datetime.combine(prev_period.end, datetime.max.time())
            )
        deltas = {
            "income": current["income"] - prev["income"],
            "expenses": current["expenses"] - prev["expenses"],
            "balance": kpis["balance"] - prev["balance"],
        }
        comparison_period = {
            "start": prev_period.start.isoformat(),
            "end": prev_period.end.isoformat(),
        }
    recent = txn_service.list_for_period(period, filters, limit=10)
    durable_items = DurablePurchaseService(db, user_id=user_id).list_computed(
        tag_ids=filters.included_tag_ids, excluded_tag_ids=filters.excluded_tag_ids
    )
    active_durable = [item for item in durable_items if not item["ended"]][:10]
    budget_pace = None
    category_budget_overview = None
    # A budget covers all of a category's spending, so a tag scope has no
    # budget figures to show.
    if not has_tag_scope:
        budget_service = BudgetService(db, user_id=user_id)
        today = local_today()
        # Monthly budgets track the selected period's month: a completed month is
        # evaluated as of its final day (so pace reflects actual spend, not a
        # partway projection) and a future month as of its first day, while periods
        # spanning several months stay on the current month.
        budget_as_of = today
        if (period.start.year, period.start.month) == (
            period.end.year,
            period.end.month,
        ):
            if period.end < today:
                budget_as_of = period.end
            elif period.start > today:
                budget_as_of = period.start
        budget_pace = budget_service.dashboard_budget_pace(today=budget_as_of)
        category_budget_overview = budget_service.dashboard_category_budget_overview(
            today=budget_as_of
        )

    payload = {
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "included_tag_ids": included_tag_ids,
            "excluded_tag_ids": list(filters.excluded_tag_ids),
        },
        "kpis": kpis,
        "sparklines": sparklines,
        "deltas": deltas,
        "comparison_period": comparison_period,
        "donut": donut_context,
        "recent": [
            {
                "id": txn.id,
                "date": txn.date.isoformat(),
                "occurred_at": _occurred_at_iso(txn.occurred_at),
                "type": txn.type.value,
                "amount_cents": txn.amount_cents,
                "net_amount_cents": txn.net_amount_cents,
                "reimbursed_total_cents": txn.reimbursed_total_cents,
                "is_reimbursement": txn.is_reimbursement,
                "category": (
                    {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "type": txn.category.type.value,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None
                ),
                "title": txn.title,
                "description": txn.description,
                "tags": [{"id": tag.id, "name": tag.name} for tag in txn.tags],
                "updated_at": txn.updated_at,
            }
            for txn in recent
        ],
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "archived_at": tag.archived_at,
            }
            for tag in tags
        ],
    }
    if active_durable:
        payload["durable_purchases"] = active_durable
    if budget_pace:
        payload["budget_pace"] = budget_pace
    if category_budget_overview:
        payload["category_budget_pulse"] = category_budget_overview["items"]
        payload["category_budget_summary"] = {
            "total": category_budget_overview["total"],
            "needs_attention": category_budget_overview["needs_attention"],
            "priority": category_budget_overview["priority"],
        }
    return payload


def _generate_report_pdf_bytes(
    *, base_url: str, options: ReportOptions, db: Session, user_id: int
) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:
        raise HTTPException(
            status_code=500,
            detail="PDF export requires WeasyPrint system dependencies; install them for your OS and retry.",
        ) from exc

    start_time = time.perf_counter()
    report_service = ReportService(db, user_id=user_id)
    data = report_service.gather_data(options)
    data["generated_at"] = local_now()
    data["app_version"] = APP_VERSION
    gather_duration = time.perf_counter() - start_time
    log_event(
        logger,
        logging.INFO,
        "report_data_gathered",
        period_start=options.start.isoformat(),
        period_end=options.end.isoformat(),
        sections=options.sections,
        data_gather_duration_secs=round(gather_duration, 3),
    )

    html = render_report_html(data)
    start_time = time.perf_counter()
    pdf_bytes = HTML(string=html, base_url=base_url).write_pdf()
    pdf_duration = time.perf_counter() - start_time
    log_event(
        logger,
        logging.INFO,
        "report_pdf_rendered",
        period_start=options.start.isoformat(),
        period_end=options.end.isoformat(),
        pdf_size_bytes=len(pdf_bytes),
        pdf_duration_secs=round(pdf_duration, 3),
    )
    return pdf_bytes


@router.post(
    "/api/reports/pdf",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
def api_generate_pdf_report(
    options: ReportOptions, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    _validate_report_bounds(options, db, user_id)

    try:
        pdf_bytes = _generate_report_pdf_bytes(
            base_url=str(request.base_url), options=options, db=db, user_id=user_id
        )
    except HTTPException:
        raise
    except (RuntimeError, ValueError, OSError) as exc:
        log_event(
            logger,
            logging.ERROR,
            "report_pdf_generation_failed",
            period_start=options.start.isoformat(),
            period_end=options.end.isoformat(),
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    filename = f"expense_report_{options.start}_{options.end}.pdf"
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )
