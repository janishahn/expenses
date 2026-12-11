from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from expenses.db.models import TransactionType
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE


class ReportOptions(BaseModel):
    start: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    end: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    sections: list[str] = Field(
        default_factory=lambda: [
            "summary",
            "category_breakdown",
            "recent_transactions",
        ]
    )
    include_cents: bool = True
    notes: Optional[str] = Field(default=None, max_length=2000)
    transaction_type: Optional[TransactionType] = None
    category_ids: Optional[list[int]] = None
    tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)
    transactions_sort: Literal["newest", "oldest"] = "newest"
    show_running_balance: bool = False
    include_category_subtotals: bool = False

    @model_validator(mode="after")
    def validate_tag_scope(self):
        if self.tag_ids and self.excluded_tag_ids:
            raise ValueError(
                "A report cannot include and exclude tags at the same time"
            )
        return self
