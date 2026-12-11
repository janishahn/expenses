from __future__ import annotations

from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, Field, model_validator

from expenses.core.response_model import OutModel
from expenses.db.models import CATEGORY_COLOR_SLOTS, TransactionType
from expenses.schemas.common import PeriodOut

CategoryColor = Annotated[int, Field(ge=1, le=CATEGORY_COLOR_SLOTS)]


class CategorySummaryOut(OutModel):
    id: int
    name: str
    type: Optional[str] = None
    icon: Optional[str] = None
    color: CategoryColor


class CategoryListItemOut(CategorySummaryOut):
    archived_at: Optional[datetime] = None
    order: int
    usage_count: int = 0
    expense_cents: int = 0
    income_cents: int = 0


class CategoryOut(CategorySummaryOut):
    archived_at: Optional[datetime] = None
    order: int


class CategoryOptionOut(CategorySummaryOut):
    order: int
    archived_at: Optional[datetime] = None


class CategoryOptionsResponseOut(OutModel):
    categories: list[CategoryOptionOut]


class CategoriesResponseOut(OutModel):
    period: PeriodOut
    categories: list[CategoryListItemOut]


class CategoryIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    type: TransactionType
    icon: Optional[str] = Field(None, max_length=50)
    color: Optional[CategoryColor] = None
    order: int = 0

    @model_validator(mode="after")
    def normalize_name(self):
        clean_name = self.name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be blank")
        self.name = clean_name
        return self


class CategoryUpdateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    icon: Optional[str] = Field(None, max_length=50)
    color: Optional[CategoryColor] = None
    order: int = 0

    @model_validator(mode="after")
    def normalize_name(self):
        clean_name = self.name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be blank")
        self.name = clean_name
        return self


class CategoryMergeIn(BaseModel):
    source_category_id: int
    target_category_id: int


class CategoryMergeResponseOut(OutModel):
    counts: dict[str, int]
