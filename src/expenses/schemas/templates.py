from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType
from expenses.schemas.categories import CategorySummaryOut
from expenses.schemas.common import MAX_AMOUNT_CENTS


class TransactionTemplateOut(OutModel):
    id: int
    name: str
    type: TransactionType
    category_id: int
    category: Optional[CategorySummaryOut]
    default_amount_cents: Optional[int] = None
    title: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    sort_order: int


class TemplatesResponseOut(OutModel):
    templates: list[TransactionTemplateOut]


class TransactionTemplateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: TransactionType
    category_id: int
    default_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    title: Optional[str] = Field(default=None, max_length=200)
    tags: list[str] = Field(default_factory=list)


class TemplateReorderIn(BaseModel):
    template_ids: list[int] = Field(default_factory=list)
