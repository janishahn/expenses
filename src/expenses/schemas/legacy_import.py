from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType


class LegacySqliteImportOptions(BaseModel):
    import_recurring_rules: bool = True
    recurring_auto_post: bool = False
    link_recurring_transactions: bool = True
    preserve_time_in_title: bool = False


class LegacySqliteMappingTarget(BaseModel):
    legacy_type: TransactionType
    legacy_category: str = Field(..., min_length=1, max_length=200)
    target: Literal["discard", "create", "existing"]
    existing_category_id: Optional[int] = None


class LegacySqliteCommitIn(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)
    options: LegacySqliteImportOptions
    mapping_targets: list[LegacySqliteMappingTarget]


class LegacySqliteMappingRowOut(OutModel):
    idx: int
    legacy_type: str
    legacy_category: str
    transaction_count: int
    suggested_category_id: Optional[int] = None
    suggested_category_name: Optional[str] = None


class LegacySqliteRecurringRowOut(OutModel):
    description: str
    legacy_type: str
    legacy_category: str
    amount_cents: int
    start_date: date
    recurrence_type: str
    interval: int
    last_processed_date: Optional[date] = None
    computed_next_occurrence: Optional[date] = None


class LegacySqlitePreviewOut(OutModel):
    transactions_count: int
    recurring_count: int
    min_transaction_date: Optional[date] = None
    max_transaction_date: Optional[date] = None
    non_midnight_transaction_times: int
    warnings: list[str]
    mapping_rows: list[LegacySqliteMappingRowOut]
    recurring_rows: list[LegacySqliteRecurringRowOut]


class LegacySqliteCategoryOut(OutModel):
    id: int
    name: str
    type: str
    icon: Optional[str] = None


class LegacySqlitePreviewResponseOut(OutModel):
    token: str
    preview: LegacySqlitePreviewOut
    categories: list[LegacySqliteCategoryOut]


class LegacySqliteCommitOut(OutModel):
    result: dict[str, int]
