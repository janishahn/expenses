from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from expenses.core.response_model import OutModel
from expenses.db.models import RuleMatchType, TransactionType
from expenses.schemas.categories import CategorySummaryOut
from expenses.schemas.common import MAX_AMOUNT_CENTS


class RuleIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    priority: int = Field(default=100, ge=0, le=10_000)
    match_type: RuleMatchType
    match_value: str = Field(..., min_length=1, max_length=200)
    transaction_type: Optional[TransactionType] = None
    min_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    max_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    set_category_id: Optional[int] = None
    add_tags: list[str] = Field(default_factory=list)
    budget_exclude_tag_id: Optional[int] = None

    @model_validator(mode="after")
    def validate_amount_range(self):
        if (
            self.min_amount_cents is not None
            and self.max_amount_cents is not None
            and self.min_amount_cents > self.max_amount_cents
        ):
            raise ValueError("The minimum amount cannot be above the maximum amount")
        return self


class RuleTagOut(OutModel):
    id: int
    name: str
    is_hidden_from_budget: bool


class RuleBudgetExcludeTagOut(OutModel):
    id: int
    name: str


class RuleOut(OutModel):
    id: int
    name: str
    enabled: bool
    priority: int
    match_type: str
    match_value: str
    transaction_type: Optional[str] = None
    min_amount_cents: Optional[int] = None
    max_amount_cents: Optional[int] = None
    set_category_id: Optional[int] = None
    set_category: Optional[CategorySummaryOut] = None
    add_tags: list[str] = Field(default_factory=list)
    budget_exclude_tag_id: Optional[int] = None
    budget_exclude_tag: Optional[RuleBudgetExcludeTagOut] = None


class RulesResponseOut(OutModel):
    rules: list[RuleOut]
    categories: list[CategorySummaryOut]
    tags: list[RuleTagOut]


class RuleToggleIn(BaseModel):
    enabled: bool


class RulePreviewSampleOut(OutModel):
    id: int
    date: date
    title: Optional[str] = None
    amount_cents: int
    type: str
    before_category: str
    after_category: str
    add_tags: list[str] = Field(default_factory=list)


class RulePreviewOut(OutModel):
    matches_count: int
    sample: list[RulePreviewSampleOut]
