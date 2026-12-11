import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.api.common import (
    APP_VERSION,
    _require_csrf,
    _require_current_user_id,
    get_db,
    logger,
)
from expenses.core.app_logging import log_event
from expenses.core.clock import local_now
from expenses.core.config import get_settings
from expenses.core.localization import translate
from expenses.db.models import Tag, Transaction
from expenses.reports.pdf_renderer import render_report_html
from expenses.schemas.reports import ReportOptions
from expenses.services.reports import ReportService

router = APIRouter()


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
