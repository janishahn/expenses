from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import Field

from expenses.core.response_model import OutModel
from expenses.schemas.categories import CategoryColor
from expenses.schemas.common import PeriodOut
from expenses.schemas.dashboard import BreakdownItemOut
from expenses.schemas.tags import FilterTagOut


class InsightsFiltersOut(OutModel):
    tag_id: Optional[int] = None
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)


class InsightsCategoryOut(OutModel):
    id: int
    name: str
    type: Literal["income", "expense"]
    icon: Optional[str] = None
    color: CategoryColor


class InsightsMonthlySeriesPointOut(OutModel):
    year: int
    month: int
    label: str
    income_cents: int
    expense_cents: int
    net_cents: int


class InsightsDeltaItemOut(OutModel):
    category_id: int
    category_name: str
    current_cents: int
    previous_cents: int
    delta_cents: int


class InsightsDeltasOut(OutModel):
    increases: list[InsightsDeltaItemOut]
    decreases: list[InsightsDeltaItemOut]


class InsightsTopTagOut(OutModel):
    id: int
    name: str
    amount_cents: int


class InsightsTrendPointOut(OutModel):
    year: int
    month: int
    label: str
    amount_cents: int


class InsightsBudgetEffectiveOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    source: str
    source_id: int


class InsightsBudgetProgressOut(OutModel):
    spent_cents: int
    remaining_cents: int


class InsightsResponseOut(OutModel):
    period: PeriodOut
    filters: InsightsFiltersOut
    tags: list[FilterTagOut]
    categories: list[InsightsCategoryOut]
    series: list[InsightsMonthlySeriesPointOut]
    expense_breakdown: list[BreakdownItemOut]
    income_breakdown: list[BreakdownItemOut]
    deltas: InsightsDeltasOut
    top_tags: list[InsightsTopTagOut]
    trend_category_id: Optional[int] = None
    trend: list[InsightsTrendPointOut]
    budget_month: str
    budget_effective: list[InsightsBudgetEffectiveOut]
    budget_progress: dict[str, InsightsBudgetProgressOut]
    recurring_cents: int
    # Totals for the exact period, net of reimbursements. `series` covers whole
    # months and at most 12 of them.
    income_cents: int
    expense_cents: int
    # Calendar months the period spans; for all time, the months with transactions.
    month_count: int
    # Months over before today that `series` shows wholly inside the period
    # (for all time, only those with transactions), and their average spending.
    # The month in progress never counts; the average is null without one.
    full_month_count: int
    average_monthly_expense_cents: Optional[int] = None


class InsightsMonthGridRowOut(OutModel):
    id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    values_cents: list[int]


class InsightsMonthGridResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsMonthGridRowOut]


class InsightsRecurringSplitRowOut(OutModel):
    month: str
    recurring_cents: int
    other_cents: int


class InsightsRecurringSplitResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsRecurringSplitRowOut]


class InsightsDayAmountOut(OutModel):
    date: date
    amount_cents: int


class InsightsDayCalendarResponseOut(OutModel):
    start: date
    end: date
    days: list[InsightsDayAmountOut]
    weekday_avg_cents: list[int]
    weekend_share: float


class InsightsBudgetHistoryCellOut(OutModel):
    month: str
    budget_cents: Optional[int] = None
    spent_cents: int


class InsightsBudgetHistoryRowOut(OutModel):
    category_id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    first_month: Optional[str] = None
    cells: list[InsightsBudgetHistoryCellOut]


class InsightsBudgetHistoryResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsBudgetHistoryRowOut]


class InsightsFlowNodeOut(OutModel):
    id: str
    label: str
    type: Literal["income", "expense", "savings", "deficit"]
    amount_cents: int
    category_id: Optional[int] = None


class InsightsFlowLinkOut(OutModel):
    from_: str = Field(alias="from")
    to: str
    amount_cents: int


class InsightsFlowResponseOut(OutModel):
    period: PeriodOut
    filters: InsightsFiltersOut
    nodes: list[InsightsFlowNodeOut]
    links: list[InsightsFlowLinkOut]
