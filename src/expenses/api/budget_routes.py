from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import (
    _int_query_param,
    _month_query_param,
    _require_csrf,
    _require_current_user_id,
    get_db,
)
from expenses.core.clock import local_today
from expenses.schemas.budgets import (
    BudgetBurndownResponseOut,
    BudgetOverrideIn,
    BudgetOverrideOut,
    BudgetsResponseOut,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
    BudgetTemplateMutationOut,
)
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE, StatusOut
from expenses.services.budgets import BudgetProgress, BudgetService
from expenses.services.categories import CategoryService

router = APIRouter()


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
    progress_map: dict[Optional[int], BudgetProgress] = {}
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
