from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel


class ReimbursementAllocationIn(BaseModel):
    expense_transaction_id: int
    amount_cents: int = Field(..., gt=0)


class ReimbursementTransactionCategoryOut(OutModel):
    id: int
    name: str
    type: str


class ReimbursementTransactionSummaryOut(OutModel):
    id: int
    date: date
    title: Optional[str] = None
    deleted_at: Optional[datetime] = None
    category: Optional[ReimbursementTransactionCategoryOut] = None


class ReimbursementAllocationOut(OutModel):
    allocation_id: int
    amount_cents: int
    expense_transaction: ReimbursementTransactionSummaryOut


class ReimbursementAllocationInOut(OutModel):
    allocation_id: int
    amount_cents: int
    reimbursement_transaction: ReimbursementTransactionSummaryOut


class ReimbursementExpenseSummaryOut(OutModel):
    id: int
    date: date
    amount_cents: int
    title: Optional[str] = None
    category: Optional[ReimbursementTransactionCategoryOut] = None


class ReimbursementExpenseSearchItemOut(OutModel):
    expense: ReimbursementExpenseSummaryOut
    reimbursed_total_cents: int
    remaining_unreimbursed_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class ReimbursementExpenseSearchResponseOut(OutModel):
    results: list[ReimbursementExpenseSearchItemOut]


class OpenReimbursementItemOut(OutModel):
    reimbursement: ReimbursementExpenseSummaryOut
    remaining_to_allocate_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class OpenReimbursementsResponseOut(OutModel):
    remaining_unreimbursed_cents: int
    results: list[OpenReimbursementItemOut]


class AllocationIDOut(OutModel):
    allocation_id: int
