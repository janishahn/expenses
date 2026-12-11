from __future__ import annotations

import datetime as dt
import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.response_model import OutModel
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE


class IngestTransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    title: str = Field(..., min_length=1, max_length=200)
    date: Optional[dt.date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
    category: Optional[str] = Field(default=None, max_length=100)
    latitude: Optional[Decimal] = None
    longitude: Optional[Decimal] = None

    @model_validator(mode="before")
    @classmethod
    def validate_coordinate_input_types(cls, data):
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for field_name in ("latitude", "longitude"):
            value = data.get(field_name)
            if value is None:
                continue
            if isinstance(value, bool):
                data[field_name] = None
                continue
            if isinstance(value, str):
                stripped = value.strip()
                if not stripped:
                    data[field_name] = None
                    continue
                try:
                    value = Decimal(stripped)
                except InvalidOperation:
                    data[field_name] = None
                    continue
            if isinstance(value, float) and not math.isfinite(value):
                data[field_name] = None
                continue
            if isinstance(value, Decimal) and not value.is_finite():
                data[field_name] = None
                continue
            if not isinstance(value, (Decimal, int, float)):
                data[field_name] = None
                continue
            data[field_name] = value
        return data


class IngestTransactionOut(OutModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    date: date
    occurred_at: datetime
    type: Literal["expense"]
    amount_cents: int
    category: str
    title: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_status: Literal["not_provided", "stored", "ignored_partial"]
