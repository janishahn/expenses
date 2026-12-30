from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.api.common import _require_csrf, _require_current_user_id, get_db
from expenses.core.clock import local_today
from expenses.db.models import Transaction
from expenses.schemas.common import IdOut, StatusOut
from expenses.schemas.recurring import (
    RecurringOccurrencesResponseOut,
    RecurringPreviewIn,
    RecurringPreviewOut,
    RecurringResponseOut,
    RecurringRuleIn,
    RecurringRuleUpdateIn,
    RecurringToggleIn,
)
from expenses.services.categories import CategoryService
from expenses.services.recurrence import calculate_next_date
from expenses.services.recurring_rules import (
    RecurringRuleNameRequired,
    RecurringRuleService,
)

router = APIRouter()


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
                "yearly_equivalent_cents": item.yearly_equivalent_cents,
                "five_year_equivalent_cents": item.five_year_equivalent_cents,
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
