from __future__ import annotations

import datetime as dt
import math
from datetime import date, datetime
from decimal import Decimal
from typing import Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.localization import translate
from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType
from expenses.schemas.attachments import ReceiptAttachmentOut
from expenses.schemas.categories import CategorySummaryOut
from expenses.schemas.common import (
    MAX_AMOUNT_CENTS,
    MAX_LEDGER_DATE,
    MIN_LEDGER_DATE,
    PeriodOut,
    StatusOut,
)
from expenses.schemas.durable_purchases import DurablePurchaseOut
from expenses.schemas.reimbursements import (
    ReimbursementAllocationInOut,
    ReimbursementAllocationOut,
)
from expenses.schemas.tags import FilterTagOut, TransactionTagOut


class TransactionListItemOut(OutModel):
    id: int
    date: date
    occurred_at: datetime
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    is_reimbursement: bool
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tags: list[TransactionTagOut] = Field(default_factory=list)
    has_attachments: bool = False
    updated_at: datetime


class TransactionBankRowOut(OutModel):
    id: int
    account_label: str
    booking_date: date


class TransactionDetailOut(OutModel):
    id: int
    date: date
    occurred_at: Optional[datetime] = None
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    created_at: datetime
    updated_at: datetime
    category_id: Optional[int] = None
    category: Optional[CategorySummaryOut] = None
    title: str
    description: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    is_reimbursement: bool
    tags: list[str] = Field(default_factory=list)
    durable_purchase: Optional[DurablePurchaseOut] = None
    attachments: list[ReceiptAttachmentOut] = Field(default_factory=list)
    bank_row: Optional[TransactionBankRowOut] = None


class TransactionSavedOut(OutModel):
    id: int
    updated_at: datetime


class TransactionFiltersOut(OutModel):
    type: Optional[str] = None
    category_id: Optional[int] = None
    tag_id: Optional[int] = None
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)
    query: Optional[str] = None


class TransactionsSummaryOut(OutModel):
    income_cents: int
    expense_cents: int
    net_cents: int
    count: int


TransactionItemT = TypeVar("TransactionItemT", bound=TransactionListItemOut)


class TransactionPageOut(OutModel, Generic[TransactionItemT]):
    items: list[TransactionItemT]
    page: int
    limit: int
    has_more: bool
    total: int
    period: PeriodOut
    filters: TransactionFiltersOut
    categories: list[CategorySummaryOut]
    tags: list[FilterTagOut]


class TransactionsResponseOut(TransactionPageOut[TransactionListItemOut]):
    pass


class TitleSuggestionOut(OutModel):
    title: str
    category_id: int


class TitleSuggestionsOut(OutModel):
    titles: list[TitleSuggestionOut]


class DeletedTransactionOut(OutModel):
    id: int
    date: date
    type: TransactionType
    amount_cents: int
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    deleted_at: Optional[datetime] = None


class DeletedTransactionsResponseOut(OutModel):
    transactions: list[DeletedTransactionOut]
    total: int


class TransactionIdsIn(BaseModel):
    ids: list[int] = Field(..., max_length=1000)


class TransactionsRestoredOut(OutModel):
    restored: int


class TransactionsPurgedOut(OutModel):
    deleted: int


class PermanentDeleteTransactionOut(StatusOut):
    attachments_count: int
    deleted_count: int


class TransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: dt.date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    occurred_at: datetime
    type: TransactionType
    is_reimbursement: Optional[bool] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    category_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    latitude: Optional[Decimal] = None
    longitude: Optional[Decimal] = None
    tags: list[str] = Field(default_factory=list)
    expected_updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def validate_coordinate_input_types(cls, data):
        if not isinstance(data, dict):
            return data
        latitude_provided = "latitude" in data
        longitude_provided = "longitude" in data
        if latitude_provided != longitude_provided:
            raise ValueError("Latitude and longitude must both be provided")
        for field_name in ("latitude", "longitude"):
            value = data.get(field_name)
            if value is None:
                continue
            if isinstance(value, bool):
                raise ValueError(
                    translate("{field_name} must be a number", field_name=field_name)
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(
                    translate(
                        "{field_name} must be a finite number", field_name=field_name
                    )
                )
            if isinstance(value, Decimal) and not value.is_finite():
                raise ValueError(
                    translate(
                        "{field_name} must be a finite number", field_name=field_name
                    )
                )
        return data

    @model_validator(mode="after")
    def validate_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must both be provided")
        if self.latitude is not None:
            if not self.latitude.is_finite():
                raise ValueError("Latitude must be a finite number")
            if self.latitude < -90 or self.latitude > 90:
                raise ValueError("Latitude must be between -90 and 90")
        if self.longitude is not None:
            if not self.longitude.is_finite():
                raise ValueError("Longitude must be a finite number")
            if self.longitude < -180 or self.longitude > 180:
                raise ValueError("Longitude must be between -180 and 180")
        return self

    @model_validator(mode="after")
    def validate_occurred_at(self):
        if not MIN_LEDGER_DATE <= self.occurred_at.date() <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "occurred_at must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                    MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                    MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                )
            )
        return self


class TransactionReimbursementsResponseOut(OutModel):
    mode: str
    is_reimbursement: Optional[bool] = None
    allocated_total_cents: Optional[int] = None
    remaining_to_allocate_cents: Optional[int] = None
    allocations_out: Optional[list[ReimbursementAllocationOut]] = None
    reimbursed_total_cents: Optional[int] = None
    net_cost_cents: Optional[int] = None
    allocations_in: Optional[list[ReimbursementAllocationInOut]] = None


class BulkSelectionQueryIn(BaseModel):
    period: Optional[str] = "all"
    start: Optional[date] = None
    end: Optional[date] = None
    type: Optional[TransactionType] = None
    category: Optional[int] = None
    matched_category_ids: Optional[list[int]] = None
    tag: Optional[int] = None
    tags: list[int] = Field(default_factory=list)
    exclude_tags: list[int] = Field(default_factory=list)
    q: Optional[str] = None

    @model_validator(mode="after")
    def validate_tag_scope(self) -> "BulkSelectionQueryIn":
        included_tag_ids = [*([self.tag] if self.tag else []), *self.tags]
        if included_tag_ids and self.exclude_tags:
            raise ValueError(
                "A bulk query cannot include and exclude tags at the same time"
            )
        return self


class BulkSelectionIn(BaseModel):
    mode: Literal["ids", "query"]
    transaction_ids: list[int] = Field(default_factory=list)
    query: Optional[BulkSelectionQueryIn] = None

    @model_validator(mode="after")
    def validate_selection(self) -> "BulkSelectionIn":
        if self.mode == "ids" and not self.transaction_ids:
            raise ValueError("transaction_ids required for ids mode")
        if self.mode == "query" and self.query is None:
            raise ValueError("query required for query mode")
        return self


class BulkTagPatchIn(BaseModel):
    mode: Literal["add", "remove", "replace", "clear"]
    tags: list[str] = Field(default_factory=list)


class BulkOperationIn(BaseModel):
    set_category_id: Optional[int] = None
    tag_patch: Optional[BulkTagPatchIn] = None
    lifecycle: Literal["none", "soft_delete", "restore"] = "none"
    expected_category_id: Optional[int] = None

    @model_validator(mode="after")
    def validate_operation(self) -> "BulkOperationIn":
        if self.lifecycle != "none" and (
            self.set_category_id is not None or self.tag_patch is not None
        ):
            raise ValueError(
                "lifecycle operations cannot be combined with category/tag updates"
            )
        if (
            self.tag_patch
            and self.tag_patch.mode != "clear"
            and not self.tag_patch.tags
        ):
            raise ValueError("tag_patch.tags required unless mode is clear")
        return self


class BulkEditRequestIn(BaseModel):
    selection: BulkSelectionIn
    operation: BulkOperationIn


class BulkChangesOut(OutModel):
    category_changed: int
    tags_added: int
    tags_removed: int
    tags_replaced: int
    deleted: int
    restored: int


class BulkEditResponseOut(OutModel):
    resolved_count: int
    eligible_count: int
    skipped_count: int
    sample_ids: list[int] = Field(default_factory=list)
    changes: BulkChangesOut


class UncategorizedDefinitionOut(OutModel):
    category_name: str
    matched_category_ids: list[int]


class CategorySuggestionOut(OutModel):
    category_id: int
    confidence: float


class UncategorizedTransactionItemOut(TransactionListItemOut):
    suggestion: Optional[CategorySuggestionOut] = None


class UncategorizedTransactionsResponseOut(
    TransactionPageOut[UncategorizedTransactionItemOut]
):
    definition: UncategorizedDefinitionOut


class CategorySuggestionDismissIn(BaseModel):
    category_id: int
