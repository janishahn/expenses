from datetime import date
from typing import Literal, cast

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.api.common import (
    _month_query_param,
    _require_current_user_id,
    filters_from_request,
    get_db,
    period_from_request,
)
from expenses.core.clock import local_today
from expenses.core.periods import Period, month_end, month_start
from expenses.db.models import Transaction, TransactionType
from expenses.schemas.insights import (
    InsightsBudgetHistoryResponseOut,
    InsightsDayCalendarResponseOut,
    InsightsFlowResponseOut,
    InsightsMonthGridResponseOut,
    InsightsRecurringSplitResponseOut,
    InsightsResponseOut,
)
from expenses.services.budgets import BudgetService
from expenses.services.categories import CategoryService
from expenses.services.insights import InsightsService
from expenses.services.metrics import MetricsService
from expenses.services.tags import TagService

router = APIRouter()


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
