from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.db.models import BudgetFrequency
from expenses.schemas.categories import CategoryColor, CategorySummaryOut
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE


class BudgetOverrideIn(BaseModel):
    year: int = Field(..., ge=MIN_LEDGER_DATE.year, le=MAX_LEDGER_DATE.year)
    month: int = Field(..., ge=1, le=12)
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)


class BudgetTemplateIn(BaseModel):
    frequency: BudgetFrequency
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    starts_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    ends_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )


class BudgetTemplateApplyFromIn(BaseModel):
    frequency: BudgetFrequency
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    starts_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)


class BudgetCategoryOut(OutModel):
    id: int
    name: str
    type: str
    icon: Optional[str] = None
    color: CategoryColor
    archived_at: Optional[datetime] = None


class BudgetScopeOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    source: str
    source_id: int


class BudgetProgressOut(OutModel):
    scope_category_id: Optional[int] = None
    spent_cents: int
    remaining_cents: int
    velocity_ratio: float
    daily_remaining_cents: int
    projected_total_cents: int
    days_elapsed: int
    days_remaining: int


class BudgetTemplateRowOut(OutModel):
    id: int
    frequency: str
    category: Optional[CategorySummaryOut] = None
    amount_cents: int
    starts_on: date
    ends_on: Optional[date] = None


class BudgetYearSpentOut(OutModel):
    scope_category_id: Optional[int] = None
    spent_cents: int


class BudgetsResponseOut(OutModel):
    view: str
    year: int
    month: int
    month_value: str
    budgets: list[BudgetScopeOut]
    progress: list[BudgetProgressOut]
    categories: list[BudgetCategoryOut]
    templates: list[BudgetTemplateRowOut]
    year_value: int
    yearly_budgets: list[BudgetScopeOut]
    yearly_spent: list[BudgetYearSpentOut]
    default_month_template_start: date
    default_year_template_start: date


class BudgetOverrideOut(OutModel):
    id: int
    year: int
    month: int
    category_id: Optional[int] = None
    amount_cents: int


class BudgetTemplateMutationOut(OutModel):
    id: int
    frequency: str
    category_id: Optional[int] = None
    amount_cents: int
    starts_on: date
    ends_on: Optional[date] = None


class BudgetBurndownTransactionOut(OutModel):
    id: int
    title: str
    amount_cents: int


class BudgetBurndownTopDayOut(OutModel):
    day: int
    date: Optional[dt.date] = None
    total_cents: int
    transactions: list[BudgetBurndownTransactionOut]


class BudgetBurndownPointOut(OutModel):
    day: int
    cumulative_cents: int


class BudgetBurndownResponseOut(OutModel):
    budget_amount_cents: int
    days_in_month: int
    daily_series: list[BudgetBurndownPointOut]
    compare_month: Optional[str] = None
    compare_daily_series: list[BudgetBurndownPointOut]
    top_spending_days: list[BudgetBurndownTopDayOut]
