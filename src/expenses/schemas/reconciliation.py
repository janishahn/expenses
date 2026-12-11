from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.response_model import OutModel
from expenses.schemas.common import StatusOut


class BankStatementPreviewRowOut(OutModel):
    booking_date: date
    value_date: Optional[date] = None
    amount_cents: int
    currency: str
    payee: Optional[str] = None
    booking_text: Optional[str] = None
    purpose: Optional[str] = None
    raw_description: str
    duplicate: bool


class BankStatementPreviewResponseOut(OutModel):
    account_label: str
    rows: list[BankStatementPreviewRowOut]
    errors: list[str]
    new_count: int
    duplicate_count: int


class BankStatementImportResponseOut(OutModel):
    imported_count: int
    duplicate_count: int


class BankReconciliationSummaryOut(OutModel):
    row_count: int
    unresolved_count: int
    suggested_count: int
    matched_count: int
    reviewed_count: int
    bank_total_cents: int
    only_in_expenses_count: int


class BankReconciliationTransactionOut(OutModel):
    id: int
    date: date
    type: Literal["income", "expense"]
    amount_cents: int
    signed_amount_cents: int
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    category_id: Optional[int] = None
    category_icon: Optional[str] = None
    date_delta_days: int


class BankStatementRowOut(OutModel):
    id: int
    account_label: str
    booking_date: date
    value_date: Optional[date] = None
    amount_cents: int
    currency: str
    payee: Optional[str] = None
    booking_text: Optional[str] = None
    purpose: Optional[str] = None
    raw_description: str
    reviewed_at: Optional[datetime] = None
    resolution: Optional[Literal["matched", "created", "ignored"]] = None
    resolved_at: Optional[datetime] = None
    ignore_reason: Optional[str] = None
    status: Literal["matched", "suggested", "ambiguous", "missing", "reviewed"]
    candidate_count: int
    candidates: list[BankReconciliationTransactionOut]
    suggested_transaction: Optional[BankReconciliationTransactionOut] = None


class BankReconciliationResponseOut(OutModel):
    summary: BankReconciliationSummaryOut
    rows: list[BankStatementRowOut]
    only_in_expenses: list[BankReconciliationTransactionOut]


class BankRowActionResponseOut(StatusOut):
    transaction_id: Optional[int] = None
    # Set when a match changed the transaction amount to the bank amount.
    previous_amount_cents: Optional[int] = None


class BankRowsPageOut(OutModel):
    items: list[BankStatementRowOut]
    total: int
    page: int
    limit: int


class BankAccountOut(OutModel):
    label: str
    row_count: int
    last_import_at: Optional[datetime] = None


class BankAccountsResponseOut(OutModel):
    accounts: list[BankAccountOut]


class BankRowIgnoreIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=200)

    @model_validator(mode="after")
    def normalize_reason(self):
        if self.reason is not None:
            self.reason = self.reason.strip() or None
        return self


class BankRowReopenIn(BaseModel):
    trash_created_transaction: bool = False
    # An Undo sends the outcome it reverses, so a row changed since is left as it is.
    expected_resolution: Optional[Literal["matched", "created", "ignored"]] = None
    expected_transaction_id: Optional[int] = None
    # Undoing a match that set the bank amount restores the amount it replaced.
    restore_amount_cents: Optional[int] = Field(None, ge=0)


class BankRowsReopenItemIn(BaseModel):
    row_id: int
    expected_resolution: Literal["matched", "ignored"]
    expected_transaction_id: Optional[int] = None


class BankRowsReopenIn(BaseModel):
    # An Undo of a bulk action; rows changed since are left as they are.
    rows: list[BankRowsReopenItemIn] = Field(..., max_length=500)


class BankAcceptSuggestionsIn(BaseModel):
    row_ids: list[int] = Field(..., max_length=500)


class BankIgnoreOpenIn(BaseModel):
    # The account filter; without it every row to review is ignored.
    account: Optional[str] = None


class BankIgnoreOpenOut(OutModel):
    # The rows ignored by this request, so an Undo can reopen them.
    row_ids: list[int]


class BankAcceptedMatchOut(OutModel):
    row_id: int
    transaction_id: int


class BankAcceptSuggestionsOut(OutModel):
    # The rows matched by this request; rows without exactly one candidate are skipped.
    matches: list[BankAcceptedMatchOut]


class BankRowCandidatesOut(OutModel):
    items: list[BankReconciliationTransactionOut]


class BankRowMatchIn(BaseModel):
    transaction_id: int
    update_amount_to_bank: bool = False
    # `created` restores a created row when its reopening is undone, taking its
    # transaction back out of Trash.
    resolution: Literal["matched", "created"] = "matched"


class BankTransactionCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    category_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    tag_ids: list[int] = Field(default_factory=list, max_length=50)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def normalize_text(self):
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("Title cannot be blank")
        if self.description is not None:
            self.description = self.description.strip() or None
        if self.notes is not None:
            self.notes = self.notes.strip() or None
        return self
