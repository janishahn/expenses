from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from expenses.core.response_model import OutModel
from expenses.schemas.common import PeriodOut


class TransactionTagOut(OutModel):
    id: int
    name: str


class FilterTagOut(TransactionTagOut):
    archived_at: Optional[datetime] = None


class TagAutoAttachPeriod(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def validate_date_order(self):
        if self.start > self.end:
            raise ValueError("Auto-attach start date must be on or before end date")
        return self


class TagOut(TransactionTagOut):
    color: Optional[str] = None
    is_hidden_from_budget: bool
    is_hidden_from_filters: bool
    auto_attach_period: Optional[TagAutoAttachPeriod] = None
    archived_at: Optional[datetime] = None
    usage_count: int = 0
    expense_cents: int = 0
    income_cents: int = 0
    created_at: datetime


class TagMutationOut(TransactionTagOut):
    color: Optional[str] = None
    is_hidden_from_budget: bool
    is_hidden_from_filters: bool
    auto_attach_period: Optional[TagAutoAttachPeriod] = None
    archived_at: Optional[datetime] = None
    created_at: datetime


class TagOptionsResponseOut(OutModel):
    tags: list[TagMutationOut]


class TagsResponseOut(OutModel):
    period: PeriodOut
    tags: list[TagOut]


class TagIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: Optional[str] = Field(None, max_length=9)
    is_hidden_from_budget: bool = False
    is_hidden_from_filters: Optional[bool] = None
    auto_attach_period: Optional[TagAutoAttachPeriod] = None


class TagMergeIn(BaseModel):
    source_tag_id: int
    target_tag_id: int


class TagMergeResponseOut(OutModel):
    counts: dict[str, int]
