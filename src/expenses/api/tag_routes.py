from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.api.common import (
    _occurred_at_iso,
    _require_csrf,
    _require_current_user_id,
    get_db,
    period_from_request,
)
from expenses.db.models import Tag, Transaction, TransactionType, transaction_tags
from expenses.schemas.common import StatusOut
from expenses.schemas.dashboard import TagDetailOut
from expenses.schemas.tags import (
    TagIn,
    TagMergeIn,
    TagMergeResponseOut,
    TagMutationOut,
    TagOptionsResponseOut,
    TagsResponseOut,
)
from expenses.services.insights import InsightsService
from expenses.services.metrics import MetricsService
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionFilters, TransactionService

router = APIRouter()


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


@router.get("/api/tags/options", response_model=TagOptionsResponseOut)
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
