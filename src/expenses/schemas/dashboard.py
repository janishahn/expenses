from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import AliasChoices, Field

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType
from expenses.schemas.categories import CategorySummaryOut
from expenses.schemas.common import DateRangeOut, PeriodOut
from expenses.schemas.durable_purchases import DashboardDurablePurchaseOut
from expenses.schemas.tags import FilterTagOut, TagMutationOut, TransactionTagOut
from expenses.schemas.transactions import TransactionListItemOut


class DashboardFiltersOut(OutModel):
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)


class DashboardKpisOut(OutModel):
    income: int
    expenses: int
    balance: int


class DashboardSparklinesOut(OutModel):
    income: Optional[str] = None
    expenses: Optional[str] = None
    balance: Optional[str] = None


class DashboardDeltasOut(OutModel):
    income: int
    expenses: int
    balance: int


class BreakdownItemOut(OutModel):
    category_id: Optional[int] = Field(
        None, validation_alias=AliasChoices("category_id", "id")
    )
    name: str
    amount_cents: int
    percent: float


class DashboardDonutOut(OutModel):
    has_any_transactions: bool
    mode: Optional[Literal["both", "expense-only", "income-only"]] = None
    expense_breakdown: Optional[list[BreakdownItemOut]] = None
    income_breakdown: Optional[list[BreakdownItemOut]] = None


class CategoryShareOut(OutModel):
    id: int
    name: str
    amount_cents: int
    # 0 stays an integer when nothing was spent or earned.
    percent: int | float


class CategoryBreakdownItemOut(CategoryShareOut):
    category_id: int


class CategoryBandSegmentOut(OutModel):
    category_id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    amount_cents: int


class CategoryBandMonthOut(OutModel):
    month: str
    # None for a month that ends before the first balance anchor.
    balance_cents: Optional[int] = None
    total_cents: int
    segments: list[CategoryBandSegmentOut]


class CategoryBandsOut(OutModel):
    months: list[CategoryBandMonthOut]


class TagDetailDonutOut(OutModel):
    mode: Literal["both"]
    expense_breakdown: list[CategoryShareOut]
    income_breakdown: list[CategoryShareOut]
    has_any_transactions: bool


class TagDetailTransactionOut(OutModel):
    id: int
    date: date
    # Preformatted with the configured zone's offset, which may include seconds.
    occurred_at: str
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    is_reimbursement: bool
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: list[TransactionTagOut]


class TagDetailOut(OutModel):
    tag: TagMutationOut
    period: PeriodOut
    kpis: DashboardKpisOut
    sparklines: DashboardSparklinesOut
    donut: TagDetailDonutOut
    transactions: list[TagDetailTransactionOut]


class DashboardBudgetPaceOut(OutModel):
    velocity_ratio: float
    projected_cents: int
    budget_cents: int
    spent_cents: int
    remaining_cents: int
    daily_remaining_cents: int
    days_remaining: int
    sparkline: str


class DashboardCategoryBudgetPulseOut(OutModel):
    scope_category_id: int
    scope_label: str
    amount_cents: int
    spent_cents: int
    remaining_cents: int
    velocity_ratio: float


class DashboardCategoryBudgetSummaryOut(OutModel):
    total: int
    needs_attention: int
    priority: DashboardCategoryBudgetPulseOut


class DashboardResponseOut(OutModel):
    period: PeriodOut
    filters: DashboardFiltersOut
    kpis: DashboardKpisOut
    sparklines: DashboardSparklinesOut
    deltas: Optional[DashboardDeltasOut] = None
    # The window `deltas` compares with; for a period in progress, as many days
    # at the start of the previous period as have passed (null with `deltas`).
    comparison_period: Optional[DateRangeOut] = None
    donut: DashboardDonutOut
    recent: list[TransactionListItemOut]
    categories: list[CategorySummaryOut]
    tags: list[FilterTagOut]
    durable_purchases: Optional[list[DashboardDurablePurchaseOut]] = None
    budget_pace: Optional[DashboardBudgetPaceOut] = None
    category_budget_pulse: Optional[list[DashboardCategoryBudgetPulseOut]] = None
    category_budget_summary: Optional[DashboardCategoryBudgetSummaryOut] = None


class BalanceHistoryPointOut(OutModel):
    month: str
    balance_cents: int


class BalanceHistoryResponseOut(OutModel):
    months: list[BalanceHistoryPointOut]
