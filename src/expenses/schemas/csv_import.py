from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType


class CSVRow(BaseModel):
    row_number: int
    date: date
    type: TransactionType
    is_reimbursement: bool = False
    amount_cents: int
    category: str
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None


class CSVPreviewRowOut(OutModel):
    date: date
    type: str
    is_reimbursement: bool
    amount_cents: int
    category: Optional[str] = None
    title: str
    description: Optional[str] = None
    category_id: Optional[int] = None


class CSVPreviewResponseOut(OutModel):
    rows: list[CSVPreviewRowOut]
    errors: list[str]


class CSVCommitResponseOut(OutModel):
    imported_count: int
