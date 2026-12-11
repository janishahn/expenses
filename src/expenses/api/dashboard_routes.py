from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import (
    _occurred_at_iso,
    _require_current_user_id,
    filters_from_request,
    get_db,
    period_from_request,
)
from expenses.core.clock import local_today
from expenses.core.config import get_settings
from expenses.core.periods import comparison_windows
from expenses.db.models import TransactionType
from expenses.schemas.dashboard import (
    BalanceHistoryResponseOut,
    CategoryBandsOut,
    CategoryBreakdownItemOut,
    DashboardResponseOut,
)
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.budgets import BudgetService
from expenses.services.categories import CategoryService
from expenses.services.durable_purchases import DurablePurchaseService
from expenses.services.insights import InsightsService
from expenses.services.metrics import MetricsService
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionService

router = APIRouter()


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
