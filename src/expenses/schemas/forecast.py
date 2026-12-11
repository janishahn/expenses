from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.db.models import TransactionType
from expenses.schemas.common import MAX_AMOUNT_CENTS


class ScenarioRemoveRuleIn(BaseModel):
    type: Literal["remove_rule"]
    rule_id: int


class ScenarioAddRuleIn(BaseModel):
    type: Literal["add_rule"]
    name: str = Field(..., min_length=1, max_length=120)
    tx_type: TransactionType
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    interval: Literal["monthly", "yearly", "weekly"]


class ScenarioModifyRuleIn(BaseModel):
    type: Literal["modify_rule"]
    rule_id: int
    new_amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    effective_month: str = Field(..., pattern=r"^\d{4}-\d{2}$")


class ScenarioOneTimeIn(BaseModel):
    type: Literal["one_time"]
    name: str = Field(..., min_length=1, max_length=120)
    tx_type: TransactionType
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")


class ScenarioAdjustCategoryIn(BaseModel):
    type: Literal["adjust_category"]
    category_id: int
    new_monthly_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)


ScenarioModificationIn = Annotated[
    ScenarioRemoveRuleIn
    | ScenarioAddRuleIn
    | ScenarioModifyRuleIn
    | ScenarioOneTimeIn
    | ScenarioAdjustCategoryIn,
    Field(discriminator="type"),
]


class ForecastScenarioIn(BaseModel):
    horizon: Literal[3, 6, 12] = 12
    # Each distinct change costs one projection for its own impact.
    modifications: list[ScenarioModificationIn] = Field(
        default_factory=list, max_length=50
    )


class ForecastRecurringRuleOut(OutModel):
    rule_id: Optional[int] = None
    name: str
    type: Literal["income", "expense"]
    amount_cents: int
    occurrence_date: date
    category_id: Optional[int] = None
    category_name: Optional[str] = None


class ForecastVariableEstimateOut(OutModel):
    category_id: int
    name: str
    icon: Optional[str] = None
    amount_cents: int


class ForecastOneTimeEventOut(OutModel):
    name: str
    type: Literal["income", "expense"]
    amount_cents: int


class ForecastBreakdownOut(OutModel):
    recurring_rules: list[ForecastRecurringRuleOut]
    variable_estimates: list[ForecastVariableEstimateOut]
    variable_income_estimates: list[ForecastVariableEstimateOut]
    one_time_events: list[ForecastOneTimeEventOut]


class ForecastMonthOut(OutModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    projected_income_cents: int
    projected_expenses_cents: int
    projected_net_cents: int
    end_balance_cents: int
    end_balance_p10_cents: Optional[int] = None
    end_balance_p90_cents: Optional[int] = None
    minimum_balance_cents: int
    crosses_negative: bool
    breakdown: ForecastBreakdownOut


class ForecastSummaryOut(OutModel):
    projected_balance_cents: int
    projected_balance_p10_cents: Optional[int] = None
    projected_balance_p90_cents: Optional[int] = None
    average_monthly_net_cents: int
    months_until_negative: Optional[int] = None
    risk_months_until_negative: Optional[int] = None


class ForecastModelOut(OutModel):
    method: Literal["recurring_only", "recent_average", "seasonal_average"]
    history_months: int
    seasonality_applied: bool
    prediction_interval_available: bool


class ForecastProjectionOut(OutModel):
    mode: Literal["recurring", "full"]
    start_balance_cents: int
    current_month_net_cents: int
    months: list[ForecastMonthOut]
    model: ForecastModelOut
    summary: ForecastSummaryOut


class ForecastResponseOut(ForecastProjectionOut):
    horizon: Literal[3, 6, 12]


class ForecastScenarioMonthlyDeltaOut(OutModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    delta_end_balance_cents: int


class ForecastScenarioModificationImpactOut(OutModel):
    index: int
    label: str
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastScenarioMonthlyDeltaOut]


class ForecastScenarioImpactOut(OutModel):
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastScenarioMonthlyDeltaOut]
    by_modification: list[ForecastScenarioModificationImpactOut]


class ForecastScenarioResponseOut(ForecastResponseOut):
    baseline: ForecastProjectionOut
    impact: ForecastScenarioImpactOut
