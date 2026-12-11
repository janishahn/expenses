from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType
from expenses.schemas.categories import CategoryColor
from expenses.schemas.common import DateRangeOut


class DigestHeadlineOut(OutModel):
    total_spent_cents: int
    # For a week in progress both comparisons use its days so far: the same
    # weekdays of last week (`comparison_period`) and of the four weeks before.
    vs_last_week_cents: int
    vs_four_week_avg_cents: int
    transaction_count: int
    comparison_period: DateRangeOut


class DigestCategoryOut(OutModel):
    category_id: int
    name: str
    icon: Optional[str] = None
    color: CategoryColor
    amount_cents: int
    bar_percent: float
    trailing_weekly_avg_cents: int
    is_above_trailing_50: bool


class DigestBudgetPulseOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    spent_cents: int
    used_percent: float
    days_left: int
    velocity_ratio: float
    pace_state: Literal["under", "on", "over"]


class DigestCategoryRefOut(OutModel):
    id: int
    name: str
    icon: Optional[str] = None
    color: CategoryColor


class DigestUnusualTransactionOut(OutModel):
    id: int
    date: date
    title: str
    amount_cents: int
    trailing_avg_cents: int
    category: Optional[DigestCategoryRefOut] = None


class DigestRecurringPostingOut(OutModel):
    transaction_id: int
    rule_id: Optional[int] = None
    rule_name: str
    date: date
    type: TransactionType
    amount_cents: int
    category: Optional[DigestCategoryRefOut] = None


class DigestResponseOut(OutModel):
    week_start: date
    week_end: date
    headline: DigestHeadlineOut
    top_categories: list[DigestCategoryOut]
    budget_pulse: list[DigestBudgetPulseOut]
    unusual_transactions: list[DigestUnusualTransactionOut]
    recurring_postings: list[DigestRecurringPostingOut]
