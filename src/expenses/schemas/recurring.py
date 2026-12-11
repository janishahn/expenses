from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from expenses.core.response_model import OutModel
from expenses.db.models import (
    CurrencyCode,
    IntervalUnit,
    MonthDayPolicy,
    TransactionType,
)
from expenses.schemas.categories import CategoryColor
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE

# Keeps a recurring schedule's steps far inside what `date` can hold.
MAX_RECURRING_INTERVAL_COUNT = 1000


class RecurringPreviewIn(BaseModel):
    start_date: date
    interval_unit: IntervalUnit = IntervalUnit.month
    interval_count: int = Field(default=1, ge=1, le=MAX_RECURRING_INTERVAL_COUNT)
    month_day_policy: MonthDayPolicy = MonthDayPolicy.snap_to_end
    skip_weekends: bool = False
    # A saved rule's anchor, when previewing from its next occurrence rather than its start.
    rule_anchor_date: Optional[date] = None

    @property
    def anchor_date(self) -> date:
        return self.rule_anchor_date or self.start_date


class RecurringPreviewOut(OutModel):
    occurrences: list[date]
    error: Optional[str] = None


class RecurringRuleIn(BaseModel):
    name: str = Field(..., max_length=120)
    type: TransactionType
    currency_code: CurrencyCode = CurrencyCode.eur
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    category_id: int
    anchor_date: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    interval_unit: IntervalUnit
    interval_count: int = Field(..., gt=0, le=MAX_RECURRING_INTERVAL_COUNT)
    next_occurrence: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    end_date: Optional[date] = Field(None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    auto_post: bool = True
    skip_weekends: bool = False
    month_day_policy: MonthDayPolicy = MonthDayPolicy.snap_to_end

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("Name cannot be blank")
        return name


class RecurringRuleUpdateIn(RecurringRuleIn):
    # Rules saved before names were required stay unnamed until given one; the
    # service refuses a blank name for a rule that has one.
    name: Optional[str] = Field(None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name: Optional[str]) -> Optional[str]:
        return (name or "").strip() or None


class RecurringRuleCategoryOut(OutModel):
    id: int
    name: str
    type: Optional[str] = None
    icon: Optional[str] = None
    color: CategoryColor


class RecurringBreakdownOut(OutModel):
    name: str
    amount_cents: int
    percent: float


class RecurringRuleCountsOut(OutModel):
    income: int
    expense: int
    total: int


class RecurringStatsOut(OutModel):
    total_monthly_income: int
    total_monthly_expenses: int
    net_monthly: int
    coverage_ratio: float
    expense_breakdown: list[RecurringBreakdownOut]
    income_breakdown: list[RecurringBreakdownOut]
    rule_counts: RecurringRuleCountsOut


class RecurringRuleOut(OutModel):
    id: int
    name: Optional[str] = None
    type: TransactionType
    currency_code: str
    amount_cents: int
    monthly_equivalent_cents: Optional[int] = None
    category_id: Optional[int] = None
    category: Optional[RecurringRuleCategoryOut] = None
    anchor_date: dt.date
    interval_unit: str
    interval_count: int
    next_occurrence: dt.date
    end_date: Optional[dt.date] = None
    auto_post: bool
    skip_weekends: Optional[bool] = None
    month_day_policy: Optional[str] = None
    # Past its end date, or its next occurrence lies beyond it.
    ended: bool


class RecurringResponseOut(OutModel):
    rules: list[RecurringRuleOut]
    stats: RecurringStatsOut
    categories: list[RecurringRuleCategoryOut]


class RecurringToggleIn(BaseModel):
    auto_post: bool


class RecurringOccurrenceOut(OutModel):
    id: int
    occurrence_date: Optional[dt.date] = None
    amount_cents: int
    category: Optional[RecurringRuleCategoryOut] = None
    title: Optional[str] = None
    created_at: Optional[datetime] = None


class RecurringOccurrencesResponseOut(OutModel):
    rule: RecurringRuleOut
    occurrences: list[RecurringOccurrenceOut]
