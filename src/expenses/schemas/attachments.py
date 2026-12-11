from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from expenses.core.response_model import OutModel


class ReceiptItemOut(OutModel):
    id: int
    label: str
    product: str
    kind: Literal["item", "discount", "deposit"]
    quantity: float | None
    unit: str | None
    unit_price_cents: int | None
    amount_cents: int
    previous_price_cents: int | None


class ReceiptItemProductIn(BaseModel):
    product: str = Field(..., min_length=1, max_length=80)

    @model_validator(mode="after")
    def strip_product(self):
        self.product = self.product.strip()
        if not self.product:
            raise ValueError("Product cannot be blank")
        return self


class ReceiptAttachmentOut(OutModel):
    id: int
    transaction_id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256_hex: str
    created_at: datetime
    items_status: Literal["reading", "read", "not_receipt", "failed"] | None = None
    items_error: str | None = None
    items: list[ReceiptItemOut] = Field(default_factory=list)


class ReceiptAttachmentsResponseOut(OutModel):
    attachments: list[ReceiptAttachmentOut]
