from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.api.common import (
    _require_csrf,
    _require_current_user_id,
    get_db,
    period_from_request,
)
from expenses.db.models import Transaction, TransactionType
from expenses.schemas.categories import (
    CategoriesResponseOut,
    CategoryIn,
    CategoryMergeIn,
    CategoryMergeResponseOut,
    CategoryOptionsResponseOut,
    CategoryOut,
    CategoryUpdateIn,
)
from expenses.schemas.common import StatusOut
from expenses.services.categories import CategoryService
from expenses.services.insights import InsightsService

router = APIRouter()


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


@router.get("/api/categories/options", response_model=CategoryOptionsResponseOut)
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
