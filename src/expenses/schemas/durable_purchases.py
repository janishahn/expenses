from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.schemas.categories import CategorySummaryOut
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE


class DurablePurchaseOut(OutModel):
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None


class DurablePurchaseMutationOut(OutModel):
    transaction_id: int
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None


class DashboardDurablePurchaseOut(OutModel):
    id: int
    transaction_id: int
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None
    # Whether ended_on has come; an item with a later end date is still in use.
    ended: bool
    days_owned: int
    cost_per_day_cents: float
    actual_cost_per_day_cents: float
    amortized_cents: int
    remaining_cents: int
    percent_amortized: float
    fully_amortized: bool
    paid_for_itself_on: date
    original_amount_cents: int
    net_amount_cents: int
    title: Optional[str] = None
    category: Optional[CategorySummaryOut] = None


class DurablePurchasesResponseOut(OutModel):
    items: list[DashboardDurablePurchaseOut]


# 100 years.
MAX_DURABLE_LIFESPAN_DAYS = 36_500


class DurablePurchaseIn(BaseModel):
    expected_lifespan_days: int = Field(..., gt=0, le=MAX_DURABLE_LIFESPAN_DAYS)
    acquired_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
    ended_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
