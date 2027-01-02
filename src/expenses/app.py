import os
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from expenses.ai.assistant import stop_turns
from expenses.api import (
    admin_routes,
    ai_routes,
    assistant_routes,
    attachment_routes,
    auth_routes,
    budget_routes,
    category_routes,
    dashboard_routes,
    digest_routes,
    durable_purchase_routes,
    forecast_routes,
    import_export_routes,
    ingest_routes,
    insight_routes,
    portfolio_cfd_routes,
    portfolio_reports_routes,
    portfolio_routes,
    reconciliation_routes,
    recurring_routes,
    reimbursement_routes,
    report_routes,
    rule_routes,
    settings_routes,
    tag_routes,
    template_routes,
    transaction_routes,
)
from expenses.core.app_logging import (
    current_request_id,
    environment_label,
    get_logger,
    log_event,
    read_captured_request_body,
    request_client_ip,
    request_route_path,
    reset_request_context,
    set_request_context,
    setup_logging,
    shutdown_logging,
)
from expenses.core.body_limit import BodySizeLimitMiddleware
from expenses.core.config import get_settings
from expenses.core.localization import (
    language,
    request_language,
    translate,
    validation_message,
)
from expenses.recurrence.scheduling import SchedulerManager

scheduler_manager = SchedulerManager()
app_logger = get_logger("expenses.app")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()
    setup_logging(settings)
    log_event(app_logger, 20, "app_startup", environment=environment_label(settings))
    log_event(
        app_logger,
        20,
        "csrf_secret_configured",
        csrf_secret_source=settings.csrf_secret_source,
    )
    scheduler_manager.start()
    try:
        yield
    finally:
        await stop_turns()
        scheduler_manager.stop()
        log_event(app_logger, 20, "app_shutdown")
        shutdown_logging()


app = FastAPI(title="Expense Tracker", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
app.add_middleware(BodySizeLimitMiddleware)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST_DIR = PROJECT_ROOT / "ui" / "dist"
FRONTEND_ASSETS_DIR = FRONTEND_DIST_DIR / "assets"
FRONTEND_INDEX_PATH = FRONTEND_DIST_DIR / "index.html"
FRONTEND_ROOT_FILES = {
    "manifest.webmanifest": "application/manifest+json",
    "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "expenses-mark.svg": "image/svg+xml",
}


class ImmutableStaticFiles(StaticFiles):
    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        accepted = {
            part.split(";", 1)[0].strip()
            for part in Headers(scope=scope).get("accept-encoding", "").split(",")
            if not re.search(r";\s*q=0(\.0*)?\s*$", part)
        }
        for encoding, suffix in (("br", ".br"), ("gzip", ".gz")):
            compressed = Path(f"{os.fspath(full_path)}{suffix}")
            if encoding in accepted and compressed.is_file():
                response = super().file_response(
                    compressed, compressed.stat(), scope, status_code
                )
                response.headers["Content-Encoding"] = encoding
                response.headers.add_vary_header("Accept-Encoding")
                return response
        return super().file_response(full_path, stat_result, scope, status_code)

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app.mount(
    "/assets",
    ImmutableStaticFiles(directory=FRONTEND_ASSETS_DIR, check_dir=False),
    name="frontend-assets",
)

app.include_router(auth_routes.router)
app.include_router(recurring_routes.router)
app.include_router(ingest_routes.router)
app.include_router(dashboard_routes.router)
app.include_router(category_routes.router)
app.include_router(tag_routes.router)
app.include_router(template_routes.router)
app.include_router(budget_routes.router)
app.include_router(rule_routes.router)
app.include_router(admin_routes.router)
app.include_router(import_export_routes.router)
app.include_router(settings_routes.router)
app.include_router(reconciliation_routes.router)
app.include_router(transaction_routes.router)
app.include_router(durable_purchase_routes.router)
app.include_router(attachment_routes.router)
app.include_router(reimbursement_routes.router)
app.include_router(insight_routes.router)
app.include_router(forecast_routes.router)
app.include_router(digest_routes.router)
app.include_router(report_routes.router)

app.include_router(ai_routes.router)
app.include_router(assistant_routes.router)
app.include_router(portfolio_routes.router)
app.include_router(portfolio_reports_routes.router)
app.include_router(portfolio_cfd_routes.router)
_SENSITIVE_VALIDATION_FIELDS = {
    "authorization",
    "cookie",
    "csrf",
    "password",
    "secret",
    "setup_token",
    "token",
}


def _frontend_index_response() -> Response:
    if not FRONTEND_INDEX_PATH.exists():
        return Response(
            translate(
                "Frontend build not found. Build it with `cd ui && npm run build`."
            ),
            media_type="text/plain",
            status_code=503,
        )
    return FileResponse(FRONTEND_INDEX_PATH, headers={"Cache-Control": "no-cache"})


def _redact_validation_errors(errors: object) -> object:
    if isinstance(errors, list):
        return [_redact_validation_errors(item) for item in errors]
    if not isinstance(errors, dict):
        return errors

    redacted = dict(errors)
    loc = [str(part).lower() for part in redacted.get("loc", [])]
    sensitive = any(
        marker in part for part in loc for marker in _SENSITIVE_VALIDATION_FIELDS
    )
    if "input" in redacted and (sensitive or loc):
        redacted["input"] = "[REDACTED]"
    if "ctx" in redacted:
        redacted["ctx"] = _redact_validation_errors(redacted["ctx"])
    return redacted


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid4().hex
    route = request_route_path(request)
    client_ip = request_client_ip(request)
    tokens = set_request_context(
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        route=route,
        client_ip=client_ip,
    )
    locale_token = language.set(
        request_language(request.headers.get("Accept-Language", ""))
    )
    start = perf_counter()
    response: Response | None = None
    try:
        response = await call_next(request)
        if response is None:
            response = JSONResponse(
                status_code=500, content={"detail": translate("Internal Server Error")}
            )
        if request.url.path.startswith("/api/"):
            response.headers["Content-Language"] = language.get()
            response.headers.add_vary_header("Accept-Language")
    finally:
        duration_ms = round((perf_counter() - start) * 1000, 2)
        status_code = response.status_code if response is not None else 500
        if request.url.path.startswith("/api/"):
            level = 10
            if status_code >= 500:
                level = 40
            elif status_code >= 400:
                level = 30
            elif request.method.upper() != "GET":
                level = 20
            log_event(
                app_logger,
                level,
                "request_completed",
                method=request.method,
                path=request.url.path,
                route=route,
                status_code=status_code,
                duration_ms=duration_ms,
                client_ip=client_ip,
            )
        language.reset(locale_token)
        reset_request_context(tokens)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(StarletteHTTPException)
async def localized_http_error(
    request: Request, exc: StarletteHTTPException
) -> Response:
    if isinstance(exc.detail, str):
        exc = StarletteHTTPException(
            exc.status_code, translate(exc.detail), exc.headers
        )
    return await http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    request_id = request.headers.get("x-request-id") or current_request_id()
    if request_id and not current_request_id():
        tokens = set_request_context(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            route=request_route_path(request),
            client_ip=request_client_ip(request),
        )
    else:
        tokens = None
    payload_fields = await read_captured_request_body(request, get_settings())
    validation_errors = jsonable_encoder(exc.errors())
    logged_validation_errors = _redact_validation_errors(validation_errors)
    log_event(
        app_logger,
        30,
        "request_validation_failed",
        method=request.method,
        path=request.url.path,
        route=request_route_path(request),
        status_code=422,
        validation_errors=logged_validation_errors,
        **(payload_fields or {}),
    )
    if tokens is not None:
        reset_request_context(tokens)
    for error in validation_errors:
        error["msg"] = validation_message(error)
    response = JSONResponse(status_code=422, content={"detail": validation_errors})
    if request_id:
        response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    log_event(
        app_logger,
        40,
        "request_unhandled_exception",
        method=request.method,
        path=request.url.path,
        route=request_route_path(request),
        status_code=500,
        exception_type=exc.__class__.__name__,
        exc_info=(
            type(exc),
            exc,
            exc.__traceback__,
        ),
    )
    locale_token = language.set(
        request_language(request.headers.get("Accept-Language", ""))
    )
    try:
        response = JSONResponse(
            status_code=500, content={"detail": translate("Internal Server Error")}
        )
    finally:
        language.reset(locale_token)
    request_id = current_request_id()
    if request_id:
        response.headers["X-Request-ID"] = request_id
    return response


@app.get("/", include_in_schema=False)
@app.get("/{frontend_path:path}", include_in_schema=False)
def frontend_entry(frontend_path: str = "") -> Response:
    if frontend_path.startswith(("api/", "assets/")):
        raise HTTPException(status_code=404)
    media_type = FRONTEND_ROOT_FILES.get(frontend_path)
    if media_type is not None:
        root_file = FRONTEND_DIST_DIR / frontend_path
        if root_file.is_file():
            return FileResponse(
                root_file,
                media_type=media_type,
                headers={"Cache-Control": "public, max-age=86400"},
            )
    return _frontend_index_response()


def main() -> None:
    import uvicorn

    uvicorn.run("expenses.app:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
