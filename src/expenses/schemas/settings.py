from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from expenses.core.localization import translate
from expenses.core.response_model import OutModel
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE


class BalanceAnchorIn(BaseModel):
    as_of_at: datetime
    balance_cents: int = Field(..., ge=-MAX_AMOUNT_CENTS, le=MAX_AMOUNT_CENTS)
    note: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_as_of_at(self):
        if not MIN_LEDGER_DATE <= self.as_of_at.date() <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "as_of_at must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                    MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                    MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                )
            )
        return self


class BalanceAnchorOut(OutModel):
    id: int
    as_of_at: datetime
    balance_cents: int
    note: Optional[str] = None


class IngestTokenMetadataOut(OutModel):
    token_hint: str
    created_at: datetime
    updated_at: datetime
    last_used_at: Optional[datetime] = None


# Labelled transactions a user needs before the category model trains.
MIN_HISTORY = 60


class AutoCategorizationSettingsIn(BaseModel):
    enabled: bool = False
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)


class AutoCategorizationSettingsOut(AutoCategorizationSettingsIn, OutModel):
    training_status: Literal[
        "untrained", "training", "ready", "insufficient_data", "failed"
    ] = "untrained"
    trained_at: datetime | None = None
    min_history: int = MIN_HISTORY


class SettingsResponseOut(OutModel):
    current_balance: int
    balance_anchors: list[BalanceAnchorOut]
    ingest_token: Optional[IngestTokenMetadataOut] = None
    auto_categorization: AutoCategorizationSettingsOut = Field(
        default_factory=AutoCategorizationSettingsOut
    )


class IngestTokenCreateResponseOut(OutModel):
    token: str
    ingest_token: IngestTokenMetadataOut
