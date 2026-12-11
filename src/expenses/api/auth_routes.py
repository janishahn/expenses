import json
import secrets
import time
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from expenses.ai.features import enabled_features
from expenses.api.common import (
    APP_VERSION,
    _direct_client_host,
    _request_is_https,
    _require_csrf,
    _uncategorized_category_ids,
    get_db,
)
from expenses.auth import (
    elevate_auth_session,
    elevate_mobile_auth_session,
    hash_password,
    issue_auth_session,
    issue_mobile_auth_session,
    resolve_auth_context,
    revoke_auth_session_by_token,
    revoke_mobile_auth_session,
    touch_mobile_auth_session,
    verify_password,
)
from expenses.core.clock import local_today
from expenses.core.config import get_settings
from expenses.core.csrf import generate_csrf_token
from expenses.core.periods import resolve_period
from expenses.db.models import MobileAuthSession, User
from expenses.schemas.auth import (
    AdminElevationIn,
    AdminElevationOut,
    AuthBootstrapStatusOut,
    AuthCredentialsIn,
    AuthenticatedOut,
    AuthIdentityOut,
    AuthSignupOut,
    CsrfTokenOut,
    MobileAuthCredentialsIn,
    MobileAuthIdentityOut,
    MobileSessionOut,
    MobileSessionsResponseOut,
    MobileStatusOut,
)
from expenses.schemas.common import StatusOut
from expenses.services.transactions import TransactionFilters, TransactionService

router = APIRouter()


_AUTH_FAILURES: dict[tuple[str, str, str], list[float]] = {}


_AUTH_FAILURE_LOCK = Lock()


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


def _uncategorized_count(db: Session, user_id: int) -> int:
    return TransactionService(db, user_id=user_id).count_for_period(
        resolve_period("all", None, None, today=local_today()),
        TransactionFilters(
            matched_category_ids=_uncategorized_category_ids(db, user_id)
        ),
    )
