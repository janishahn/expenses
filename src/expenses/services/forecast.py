import random
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Optional, TypedDict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from expenses.core.clock import local_today
from expenses.core.localization import translate
from expenses.core.periods import Period, add_months, month_end, month_start
from expenses.db.models import (
    Category,
    CurrencyCode,
    IntervalUnit,
    MonthDayPolicy,
    RecurringRule,
    ReimbursementAllocation,
    Transaction,
    TransactionType,
)
from expenses.infra.fx_rates import FxQuote, FxRateService
from expenses.schemas.forecast import (
    ForecastScenarioIn,
    ScenarioAddRuleIn,
    ScenarioAdjustCategoryIn,
    ScenarioModifyRuleIn,
    ScenarioOneTimeIn,
    ScenarioRemoveRuleIn,
)
from expenses.services.categories import CategoryService
from expenses.services.common import get_current_user_id
from expenses.services.metrics import MetricsService
from expenses.services.recurrence import monthly_equivalent_cents, next_date_in_range


class ForecastRecurringRow(TypedDict):
    rule_id: int | None
    name: str
    type: str
    amount_cents: int
    occurrence_date: str
    category_id: int | None
    category_name: str | None


class ForecastVariableRow(TypedDict):
    category_id: int
    name: str
    icon: str | None
    amount_cents: int


class ForecastOneTimeRow(TypedDict):
    name: str
    type: str
    amount_cents: int


class ForecastBreakdown(TypedDict):
    recurring_rules: list[ForecastRecurringRow]
    variable_estimates: list[ForecastVariableRow]
    variable_income_estimates: list[ForecastVariableRow]
    one_time_events: list[ForecastOneTimeRow]


class ForecastMonth(TypedDict):
    month: str
    projected_income_cents: int
    projected_expenses_cents: int
    projected_net_cents: int
    end_balance_cents: int
    end_balance_p10_cents: int | None
    end_balance_p90_cents: int | None
    minimum_balance_cents: int
    crosses_negative: bool
    breakdown: ForecastBreakdown


class ForecastModelInfo(TypedDict):
    method: str
    history_months: int
    seasonality_applied: bool
    prediction_interval_available: bool


class ForecastSummary(TypedDict):
    projected_balance_cents: int
    projected_balance_p10_cents: int | None
    projected_balance_p90_cents: int | None
    average_monthly_net_cents: int
    months_until_negative: int | None
    risk_months_until_negative: int | None


class ForecastProjection(TypedDict):
    mode: str
    start_balance_cents: int
    current_month_net_cents: int
    months: list[ForecastMonth]
    model: ForecastModelInfo
    summary: ForecastSummary


class ForecastResult(ForecastProjection):
    horizon: int


class ForecastMonthlyDelta(TypedDict):
    month: str
    delta_end_balance_cents: int


class ForecastModificationImpact(TypedDict):
    index: int
    label: str
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastMonthlyDelta]


class ForecastScenarioImpact(TypedDict):
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastMonthlyDelta]
    by_modification: list[ForecastModificationImpact]


class ForecastScenarioResult(ForecastResult):
    baseline: ForecastProjection
    impact: ForecastScenarioImpact


class ForecastBacktestHorizon(TypedDict):
    months: int
    samples: int
    model_mae_cents: int | None
    average_mae_cents: int | None
    same_month_last_year_samples: int
    same_month_last_year_mae_cents: int | None
    range_samples: int
    range_coverage_bps: int | None


class ForecastBacktestResult(TypedDict):
    history_months: int
    horizons: list[ForecastBacktestHorizon]


class ForecastService:
    @dataclass
    class ProjectionRule:
        source_rule_id: int | None
        name: str
        type: TransactionType
        currency_code: CurrencyCode
        amount_cents: int
        category_id: int | None
        category_name: str | None
        anchor_date: date
        interval_unit: IntervalUnit
        interval_count: int
        next_occurrence: date
        end_date: date | None
        skip_weekends: bool
        month_day_policy: MonthDayPolicy

    @dataclass
    class VariableEstimate:
        category_id: int
        name: str
        icon: str | None
        amount_cents: int

    @dataclass
    class VariableHistory:
        months: list[date]
        expense_totals: dict[date, int]
        income_totals: dict[date, int]
        expense_by_category: dict[int, dict[date, int]]
        income_by_category: dict[int, dict[date, int]]
        category_info: dict[int, tuple[str, str | None]]

    @dataclass
    class VariableModel:
        expense_estimates: dict[int, "ForecastService.VariableEstimate"]
        income_estimates: dict[int, "ForecastService.VariableEstimate"]
        expense_factors: dict[int, float]
        income_factors: dict[int, float]
        history_months: int
        effective_months: int
        seasonality_applied: bool

        def predicted_net(self, month: date) -> int:
            income = sum(row.amount_cents for row in self.income_estimates.values())
            expense = sum(row.amount_cents for row in self.expense_estimates.values())
            return int(round(income * self.income_factors[month.month])) - int(
                round(expense * self.expense_factors[month.month])
            )

    @dataclass
    class OneTimeEvent:
        name: str
        type: TransactionType
        amount_cents: int

    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    @staticmethod
    def _parse_year_month(value: str, field_name: str) -> date:
        parts = value.split("-")
        if len(parts) != 2:
            raise ValueError(
                translate("Invalid {field_name} format", field_name=field_name)
            )
        year = int(parts[0])
        month = int(parts[1])
        if month < 1 or month > 12:
            raise ValueError(
                translate("Invalid {field_name} value", field_name=field_name)
            )
        return date(year, month, 1)

    def _month_starts(self, *, horizon: int, today: date) -> list[date]:
        first = add_months(month_start(today.year, today.month), 1)
        return [add_months(first, offset) for offset in range(horizon)]

    def _starting_balance_cents(self, *, today: date) -> int:
        all_period = Period("all", date(1970, 1, 1), today)
        return int(
            MetricsService(self.session, self.user_id).kpis(all_period)["balance"]
        )

    def _load_projection_rules(self) -> list["ForecastService.ProjectionRule"]:
        rows = self.session.scalars(
            select(RecurringRule)
            .options(joinedload(RecurringRule.category))
            .where(
                RecurringRule.user_id == self.user_id,
            )
            .order_by(RecurringRule.next_occurrence.asc(), RecurringRule.id.asc())
        ).all()
        out: list[ForecastService.ProjectionRule] = []
        for row in rows:
            out.append(
                ForecastService.ProjectionRule(
                    source_rule_id=int(row.id),
                    name=row.name
                    or (
                        CategoryService.display_name(row.category.name)
                        if row.category
                        else translate("Recurring")
                    ),
                    type=row.type,
                    currency_code=row.currency_code,
                    amount_cents=int(row.amount_cents),
                    category_id=row.category_id,
                    category_name=row.category.name if row.category else None,
                    anchor_date=row.anchor_date,
                    interval_unit=row.interval_unit,
                    interval_count=int(row.interval_count),
                    next_occurrence=row.next_occurrence,
                    end_date=row.end_date,
                    skip_weekends=bool(row.skip_weekends),
                    month_day_policy=row.month_day_policy,
                )
            )
        return out

    def _load_variable_history(
        self, *, today: date, max_months: int = 36
    ) -> "ForecastService.VariableHistory":
        trailing_end = month_start(today.year, today.month) - date.resolution
        candidate_months = [
            add_months(month_start(today.year, today.month), -offset)
            for offset in range(max_months, 0, -1)
        ]
        if not candidate_months:
            return ForecastService.VariableHistory([], {}, {}, {}, {}, {})
        trailing_start = candidate_months[0]

        activity_rows = self.session.execute(
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.count(Transaction.id).label("count"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(trailing_start, trailing_end),
            )
            .group_by("year", "month")
        ).all()
        activity = {
            date(int(row.year), int(row.month), 1): int(row._mapping["count"])
            for row in activity_rows
        }
        start_index = 0
        for index in range(len(candidate_months) - 1):
            if (
                activity.get(candidate_months[index], 0) == 0
                and activity.get(candidate_months[index + 1], 0) == 0
            ):
                start_index = index + 2
        months = candidate_months[start_index:]
        while months and activity.get(months[0], 0) == 0:
            months.pop(0)
        if not months:
            return ForecastService.VariableHistory([], {}, {}, {}, {}, {})
        trailing_start = months[0]

        gross_rows = self.session.execute(
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                Transaction.category_id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.origin_rule_id.is_(None),
                ~Transaction.durable_purchase.has(),
                Transaction.date.between(trailing_start, trailing_end),
            )
            .group_by(
                "year",
                "month",
                Transaction.category_id,
                Category.name,
                Category.icon,
            )
        ).all()

        category_info: dict[int, tuple[str, str | None]] = {}
        expense_by_category: dict[int, dict[date, int]] = {}
        for row in gross_rows:
            category_id = int(row.category_id)
            bucket = date(int(row.year), int(row.month), 1)
            category_info[category_id] = (str(row.category_name), row.category_icon)
            expense_by_category.setdefault(category_id, {})[bucket] = int(
                row.gross or 0
            )

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimbursement_rows = self.session.execute(
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                ExpenseTxn.category_id.label("category_id"),
                func.coalesce(
                    func.sum(ReimbursementAllocation.amount_cents),
                    0,
                ).label("reimbursed"),
            )
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ExpenseTxn.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ExpenseTxn.origin_rule_id.is_(None),
                ~ExpenseTxn.durable_purchase.has(),
                ExpenseTxn.date.between(trailing_start, trailing_end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month", ExpenseTxn.category_id)
        ).all()
        for row in reimbursement_rows:
            category_id = int(row.category_id)
            bucket = date(int(row.year), int(row.month), 1)
            gross = expense_by_category.get(category_id, {}).get(bucket, 0)
            expense_by_category.setdefault(category_id, {})[bucket] = max(
                0, gross - int(row.reimbursed or 0)
            )

        income_rows = self.session.execute(
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                Transaction.category_id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(False),
                Transaction.origin_rule_id.is_(None),
                Transaction.date.between(trailing_start, trailing_end),
            )
            .group_by(
                "year",
                "month",
                Transaction.category_id,
                Category.name,
                Category.icon,
            )
        ).all()
        income_by_category: dict[int, dict[date, int]] = {}
        for row in income_rows:
            category_id = int(row.category_id)
            bucket = date(int(row.year), int(row.month), 1)
            category_info[category_id] = (str(row.category_name), row.category_icon)
            income_by_category.setdefault(category_id, {})[bucket] = int(row.gross or 0)

        history_rules = self.session.scalars(
            select(RecurringRule).where(
                RecurringRule.user_id == self.user_id,
                RecurringRule.anchor_date <= trailing_end,
                or_(
                    RecurringRule.end_date.is_(None),
                    RecurringRule.end_date >= trailing_start,
                ),
            )
        ).all()
        usd_quote: FxQuote | None = None
        if any(rule.currency_code == CurrencyCode.usd for rule in history_rules):
            usd_quote = FxRateService(self.session).usd_to_eur_quote_for_date(
                today,
                allow_stale_cache=True,
                allow_static_fallback=True,
            )
        posted_rows = self.session.execute(
            select(
                Transaction.origin_rule_id.label("rule_id"),
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.origin_rule_id.is_not(None),
                Transaction.date.between(trailing_start, trailing_end),
            )
            .group_by(Transaction.origin_rule_id, "year", "month")
        ).all()
        posted_buckets = {
            (int(row.rule_id), date(int(row.year), int(row.month), 1))
            for row in posted_rows
        }
        recurring_by_category: dict[
            tuple[TransactionType, int], list[tuple[int, dict[date, int]]]
        ] = {}
        for rule in history_rules:
            amount = int(rule.amount_cents)
            if rule.currency_code == CurrencyCode.usd:
                if usd_quote is None:
                    raise RuntimeError("USD quote missing for forecast history")
                amount = int(
                    (Decimal(amount) * usd_quote.rate).quantize(
                        Decimal("1"),
                        rounding=ROUND_HALF_UP,
                    )
                )
            interval_count = int(rule.interval_count)
            if (rule.interval_unit == IntervalUnit.day and interval_count <= 31) or (
                rule.interval_unit == IntervalUnit.week and interval_count <= 4
            ):
                monthly = monthly_equivalent_cents(
                    amount, rule.interval_unit, interval_count
                )
            elif rule.interval_unit == IntervalUnit.month and interval_count == 1:
                monthly = amount
            else:
                occurrence = rule.anchor_date
                amounts_by_month: dict[date, int] = {}
                while occurrence <= trailing_end:
                    if rule.end_date is not None and occurrence > rule.end_date:
                        break
                    if occurrence >= trailing_start:
                        bucket = month_start(occurrence.year, occurrence.month)
                        amounts_by_month[bucket] = (
                            amounts_by_month.get(bucket, 0) + amount
                        )
                    next_occurrence = next_date_in_range(rule, occurrence)
                    if next_occurrence is None or next_occurrence <= occurrence:
                        break
                    occurrence = next_occurrence
                key = (rule.type, int(rule.category_id))
                recurring_by_category.setdefault(key, []).append(
                    (int(rule.id), amounts_by_month)
                )
                continue
            starts_on = month_start(rule.anchor_date.year, rule.anchor_date.month)
            amounts_by_month = {
                bucket: monthly
                for bucket in months
                if bucket >= starts_on
                and (rule.end_date is None or bucket <= rule.end_date)
            }
            key = (rule.type, int(rule.category_id))
            recurring_by_category.setdefault(key, []).append(
                (int(rule.id), amounts_by_month)
            )

        for category_id, values in expense_by_category.items():
            adjustments = recurring_by_category.get(
                (TransactionType.expense, category_id), []
            )
            for bucket in months:
                recurring = sum(
                    amounts_by_month.get(bucket, 0)
                    for rule_id, amounts_by_month in adjustments
                    if (rule_id, bucket) not in posted_buckets
                )
                values[bucket] = max(0, values.get(bucket, 0) - recurring)
        for category_id, values in income_by_category.items():
            adjustments = recurring_by_category.get(
                (TransactionType.income, category_id), []
            )
            for bucket in months:
                recurring = sum(
                    amounts_by_month.get(bucket, 0)
                    for rule_id, amounts_by_month in adjustments
                    if (rule_id, bucket) not in posted_buckets
                )
                values[bucket] = max(0, values.get(bucket, 0) - recurring)

        expense_totals = {
            bucket: sum(rows.get(bucket, 0) for rows in expense_by_category.values())
            for bucket in months
        }
        income_totals = {
            bucket: sum(rows.get(bucket, 0) for rows in income_by_category.values())
            for bucket in months
        }
        return ForecastService.VariableHistory(
            months=months,
            expense_totals=expense_totals,
            income_totals=income_totals,
            expense_by_category=expense_by_category,
            income_by_category=income_by_category,
            category_info=category_info,
        )

    def _fit_variable_model(
        self,
        history: "ForecastService.VariableHistory",
        *,
        months: list[date] | None = None,
    ) -> "ForecastService.VariableModel":
        months = months if months is not None else history.months
        history_months = len(months)
        if not months:
            neutral_factors = dict.fromkeys(range(1, 13), 1.0)
            return ForecastService.VariableModel(
                {}, {}, neutral_factors, neutral_factors.copy(), 0, 0, False
            )

        recent_months = months[-min(12, history_months) :]
        weights = [
            0.5 ** ((len(recent_months) - 1 - index) / 6)
            for index in range(len(recent_months))
        ]
        effective_months = round(
            sum(weights) ** 2 / sum(weight**2 for weight in weights)
        )
        seasonality_applied = history_months >= 24

        def seasonal_offsets(totals: dict[date, int]) -> dict[int, float]:
            offsets = dict.fromkeys(range(1, 13), 0.0)
            if not seasonality_applied:
                return offsets
            overall_median = float(median(totals.get(month, 0) for month in months))
            for month_number in range(1, 13):
                values = [
                    totals.get(month, 0)
                    for month in months
                    if month.month == month_number
                ]
                if len(values) < 2:
                    continue
                weight = len(values) / (len(values) + 1)
                offsets[month_number] = weight * (
                    float(median(values)) - overall_median
                )
            return offsets

        def base_amount(totals: dict[date, int], offsets: dict[int, float]) -> int:
            values = [
                totals.get(month, 0) - offsets[month.month] for month in recent_months
            ]
            if len(values) >= 3:
                largest = max(range(len(values)), key=values.__getitem__)
                values[largest] = max(
                    value for index, value in enumerate(values) if index != largest
                )
            average = sum(
                value * weight for value, weight in zip(values, weights, strict=True)
            ) / sum(weights)
            return max(0, int(round(average)))

        def build_estimates(
            category_months: dict[int, dict[date, int]], total: int
        ) -> dict[int, ForecastService.VariableEstimate]:
            category_totals = {
                category_id: sum(
                    values.get(month, 0) * weight
                    for month, weight in zip(recent_months, weights, strict=True)
                )
                for category_id, values in category_months.items()
            }
            overall = sum(category_totals.values())
            if total <= 0 or overall <= 0:
                return {}
            estimates = {
                category_id: ForecastService.VariableEstimate(
                    category_id=category_id,
                    name=history.category_info[category_id][0],
                    icon=history.category_info[category_id][1],
                    amount_cents=int(round(total * amount / overall)),
                )
                for category_id, amount in category_totals.items()
                if amount > 0
            }
            difference = total - sum(row.amount_cents for row in estimates.values())
            if difference and estimates:
                largest = max(estimates.values(), key=lambda row: row.amount_cents)
                largest.amount_cents += difference
            return estimates

        def seasonal_factors(offsets: dict[int, float], base: int) -> dict[int, float]:
            if base <= 0:
                return dict.fromkeys(range(1, 13), 1.0)
            return {
                month: max(0.0, base + offsets[month]) / base for month in range(1, 13)
            }

        expense_offsets = seasonal_offsets(history.expense_totals)
        income_offsets = seasonal_offsets(history.income_totals)
        expense_base = base_amount(history.expense_totals, expense_offsets)
        income_base = base_amount(history.income_totals, income_offsets)

        return ForecastService.VariableModel(
            expense_estimates=build_estimates(
                history.expense_by_category, expense_base
            ),
            income_estimates=build_estimates(history.income_by_category, income_base),
            expense_factors=seasonal_factors(expense_offsets, expense_base),
            income_factors=seasonal_factors(income_offsets, income_base),
            history_months=history_months,
            effective_months=effective_months,
            seasonality_applied=seasonality_applied,
        )

    def _out_of_sample_residuals(
        self, history: "ForecastService.VariableHistory"
    ) -> list[int]:
        return [
            history.income_totals.get(month, 0)
            - history.expense_totals.get(month, 0)
            - self._fit_variable_model(
                history, months=history.months[:index]
            ).predicted_net(month)
            for index, month in enumerate(history.months)
            if index >= 3
        ]

    def _prediction_paths(
        self,
        *,
        residuals: list[int],
        effective_months: int,
        seed: str,
        length: int,
    ) -> list[list[int]]:
        if len(residuals) < 6:
            return []
        mean_residual = sum(residuals) / len(residuals)
        centered = [value - mean_residual for value in residuals]
        rng = random.Random(seed)
        paths = []
        for _ in range(300):
            base_error = (
                sum(rng.choice(centered) for _ in range(effective_months))
                / effective_months
            )
            paths.append(
                [int(round(rng.choice(centered) - base_error)) for _ in range(length)]
            )
        return paths

    def _clone_rules(
        self, rules: list["ForecastService.ProjectionRule"]
    ) -> list["ForecastService.ProjectionRule"]:
        return [
            ForecastService.ProjectionRule(
                source_rule_id=rule.source_rule_id,
                name=rule.name,
                type=rule.type,
                currency_code=rule.currency_code,
                amount_cents=rule.amount_cents,
                category_id=rule.category_id,
                category_name=rule.category_name,
                anchor_date=rule.anchor_date,
                interval_unit=rule.interval_unit,
                interval_count=rule.interval_count,
                next_occurrence=rule.next_occurrence,
                end_date=rule.end_date,
                skip_weekends=rule.skip_weekends,
                month_day_policy=rule.month_day_policy,
            )
            for rule in rules
        ]

    @staticmethod
    def _percentile(values: list[int], percentile: float) -> int:
        ordered = sorted(values)
        index = int(round((len(ordered) - 1) * percentile))
        return ordered[index]

    @staticmethod
    def _minimum_balance(
        *,
        start_balance_cents: int,
        start_date: date,
        end_date: date,
        recurring_rows: list[ForecastRecurringRow],
        variable_income_cents: int,
        variable_expense_cents: int,
        one_time_rows: list[ForecastOneTimeRow],
    ) -> int:
        day_count = (end_date - start_date).days + 1
        if day_count <= 0:
            return start_balance_cents
        daily_changes = {
            start_date + timedelta(days=offset): 0 for offset in range(day_count)
        }
        for row in recurring_rows:
            occurrence = date.fromisoformat(str(row["occurrence_date"]))
            amount = int(row["amount_cents"])
            daily_changes[occurrence] += (
                amount if row["type"] == TransactionType.income.value else -amount
            )
        for row in one_time_rows:
            amount = int(row["amount_cents"])
            daily_changes[start_date] += (
                amount if row["type"] == TransactionType.income.value else -amount
            )

        daily_income, income_remainder = divmod(variable_income_cents, day_count)
        daily_expense, expense_remainder = divmod(variable_expense_cents, day_count)
        balance = start_balance_cents
        minimum = balance
        for offset, day in enumerate(daily_changes):
            balance += daily_changes[day]
            balance += daily_income + (1 if offset < income_remainder else 0)
            balance -= daily_expense + (1 if offset < expense_remainder else 0)
            minimum = min(minimum, balance)
        return minimum

    def _usd_fx_quotes(
        self,
        *,
        today: date,
        month_starts: list[date],
        rules: list["ForecastService.ProjectionRule"],
    ) -> dict[date, FxQuote]:
        if not month_starts or not any(
            rule.currency_code == CurrencyCode.usd for rule in rules
        ):
            return {}
        projection_end = month_end(month_starts[-1].year, month_starts[-1].month)
        fx_dates: set[date] = set()
        for rule in self._clone_rules(rules):
            if rule.currency_code != CurrencyCode.usd:
                continue
            occurrence = rule.next_occurrence
            while occurrence <= projection_end:
                if rule.end_date is not None and occurrence > rule.end_date:
                    break
                if occurrence > today:
                    fx_dates.add(occurrence)
                next_occurrence = next_date_in_range(rule, occurrence)
                if next_occurrence is None or next_occurrence <= occurrence:
                    break
                occurrence = next_occurrence
        if not fx_dates:
            return {}
        return FxRateService(self.session).resolve_usd_to_eur_quotes(
            fx_dates,
            allow_stale_cache=True,
            allow_static_fallback=True,
        )

    @staticmethod
    def _rule_amount(
        rule: "ForecastService.ProjectionRule",
        occurrence: date,
        modified_rule_amounts: dict[int, list[tuple[date, int]]],
        fx_quotes: dict[date, FxQuote],
    ) -> int:
        amount = int(rule.amount_cents)
        if rule.source_rule_id is not None:
            for effective_month, new_amount in modified_rule_amounts.get(
                rule.source_rule_id, []
            ):
                if occurrence >= effective_month:
                    amount = new_amount
        if rule.currency_code == CurrencyCode.usd:
            amount = int(
                (Decimal(amount) * fx_quotes[occurrence].rate).quantize(
                    Decimal("1"),
                    rounding=ROUND_HALF_UP,
                )
            )
        return amount

    def _post_rules(
        self,
        rules: list["ForecastService.ProjectionRule"],
        *,
        first_day: date,
        last_day: date,
        modified_rule_amounts: dict[int, list[tuple[date, int]]],
        fx_quotes: dict[date, FxQuote],
    ) -> list[ForecastRecurringRow]:
        rows: list[ForecastRecurringRow] = []
        for rule in rules:
            occurrence = rule.next_occurrence
            while occurrence <= last_day:
                if rule.end_date is not None and occurrence > rule.end_date:
                    break
                if occurrence >= first_day:
                    rows.append(
                        {
                            "rule_id": rule.source_rule_id,
                            "name": rule.name,
                            "type": rule.type.value,
                            "amount_cents": self._rule_amount(
                                rule, occurrence, modified_rule_amounts, fx_quotes
                            ),
                            "occurrence_date": occurrence.isoformat(),
                            "category_id": rule.category_id,
                            "category_name": rule.category_name,
                        }
                    )
                next_occurrence = next_date_in_range(rule, occurrence)
                if next_occurrence is None or next_occurrence <= occurrence:
                    break
                occurrence = next_occurrence
            rule.next_occurrence = occurrence
        return rows

    @staticmethod
    def _variable_rows(
        estimates: dict[int, "ForecastService.VariableEstimate"], factor: float
    ) -> list[ForecastVariableRow]:
        rows: list[ForecastVariableRow] = []
        for value in estimates.values():
            amount = int(round(value.amount_cents * factor))
            if amount <= 0:
                continue
            rows.append(
                {
                    "category_id": value.category_id,
                    "name": value.name,
                    "icon": value.icon,
                    "amount_cents": amount,
                }
            )
        return rows

    @staticmethod
    def _one_time_rows(
        events: list["ForecastService.OneTimeEvent"],
    ) -> list[ForecastOneTimeRow]:
        return [
            {
                "name": event.name,
                "type": event.type.value,
                "amount_cents": event.amount_cents,
            }
            for event in events
        ]

    @staticmethod
    def _income_and_expenses(
        rows: list[ForecastRecurringRow] | list[ForecastOneTimeRow],
    ) -> tuple[int, int]:
        income = 0
        expenses = 0
        for row in rows:
            if row["type"] == TransactionType.income.value:
                income += int(row["amount_cents"])
            else:
                expenses += int(row["amount_cents"])
        return income, expenses

    def _project_current_month(
        self,
        *,
        today: date,
        balance: int,
        mode: str,
        rules: list["ForecastService.ProjectionRule"],
        variable_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_income_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_model: "ForecastService.VariableModel",
        modified_rule_amounts: dict[int, list[tuple[date, int]]],
        one_time_events: dict[date, list["ForecastService.OneTimeEvent"]],
        fx_quotes: dict[date, FxQuote],
    ) -> tuple[int, int, int]:
        current_month_start = month_start(today.year, today.month)
        current_month_end = month_end(today.year, today.month)
        remaining_start = today + date.resolution
        remaining_days = max(0, (current_month_end - today).days)
        current_recurring_rows: list[ForecastRecurringRow] = []
        if remaining_days:
            current_recurring_rows = self._post_rules(
                rules,
                first_day=remaining_start,
                last_day=current_month_end,
                modified_rule_amounts=modified_rule_amounts,
                fx_quotes=fx_quotes,
            )
        current_income, current_expenses = self._income_and_expenses(
            current_recurring_rows
        )

        current_variable_income = 0
        current_variable_expenses = 0
        if mode == "full" and remaining_days:
            current_factor_income = variable_model.income_factors[today.month]
            current_factor_expense = variable_model.expense_factors[today.month]
            current_variable_income = int(
                round(
                    sum(row.amount_cents for row in variable_income_estimates.values())
                    * current_factor_income
                    * remaining_days
                    / monthrange(today.year, today.month)[1]
                )
            )
            current_variable_expenses = int(
                round(
                    sum(row.amount_cents for row in variable_estimates.values())
                    * current_factor_expense
                    * remaining_days
                    / monthrange(today.year, today.month)[1]
                )
            )
            current_income += current_variable_income
            current_expenses += current_variable_expenses

        current_one_time_rows = self._one_time_rows(
            one_time_events.get(current_month_start, [])
        )
        one_time_income, one_time_expenses = self._income_and_expenses(
            current_one_time_rows
        )
        current_income += one_time_income
        current_expenses += one_time_expenses

        current_month_net = current_income - current_expenses
        current_minimum = balance
        if remaining_days:
            current_minimum = self._minimum_balance(
                start_balance_cents=balance,
                start_date=remaining_start,
                end_date=current_month_end,
                recurring_rows=current_recurring_rows,
                variable_income_cents=current_variable_income,
                variable_expense_cents=current_variable_expenses,
                one_time_rows=current_one_time_rows,
            )
        return current_month_net, current_minimum, remaining_days

    def _project_month(
        self,
        *,
        month_bucket: date,
        balance: int,
        mode: str,
        rules: list["ForecastService.ProjectionRule"],
        variable_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_income_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_model: "ForecastService.VariableModel",
        modified_rule_amounts: dict[int, list[tuple[date, int]]],
        one_time_events: dict[date, list["ForecastService.OneTimeEvent"]],
        fx_quotes: dict[date, FxQuote],
    ) -> ForecastMonth:
        month_end_date = month_end(month_bucket.year, month_bucket.month)
        recurring_rows = self._post_rules(
            rules,
            first_day=month_bucket,
            last_day=month_end_date,
            modified_rule_amounts=modified_rule_amounts,
            fx_quotes=fx_quotes,
        )
        variable_rows: list[ForecastVariableRow] = []
        variable_income_rows: list[ForecastVariableRow] = []
        if mode == "full":
            variable_rows = self._variable_rows(
                variable_estimates,
                variable_model.expense_factors[month_bucket.month],
            )
            variable_income_rows = self._variable_rows(
                variable_income_estimates,
                variable_model.income_factors[month_bucket.month],
            )
        one_time_rows = self._one_time_rows(one_time_events.get(month_bucket, []))

        recurring_income, recurring_expenses = self._income_and_expenses(recurring_rows)
        one_time_income, one_time_expenses = self._income_and_expenses(one_time_rows)
        variable_income = sum(int(row["amount_cents"]) for row in variable_income_rows)
        variable_expenses = sum(int(row["amount_cents"]) for row in variable_rows)
        income = recurring_income + variable_income + one_time_income
        expenses = recurring_expenses + variable_expenses + one_time_expenses

        minimum_balance = self._minimum_balance(
            start_balance_cents=balance,
            start_date=month_bucket,
            end_date=month_end_date,
            recurring_rows=recurring_rows,
            variable_income_cents=variable_income,
            variable_expense_cents=variable_expenses,
            one_time_rows=one_time_rows,
        )
        return {
            "month": month_bucket.isoformat()[:7],
            "projected_income_cents": income,
            "projected_expenses_cents": expenses,
            "projected_net_cents": income - expenses,
            "end_balance_cents": balance + income - expenses,
            "end_balance_p10_cents": None,
            "end_balance_p90_cents": None,
            "minimum_balance_cents": minimum_balance,
            "crosses_negative": balance >= 0 and minimum_balance < 0,
            "breakdown": {
                "recurring_rules": recurring_rows,
                "variable_estimates": variable_rows,
                "variable_income_estimates": variable_income_rows,
                "one_time_events": one_time_rows,
            },
        }

    def _apply_prediction_interval(
        self,
        months: list[ForecastMonth],
        prediction_paths: list[list[int]],
        current_fraction: float,
    ) -> tuple[list[int], list[int]]:
        simulated_by_month: list[list[int]] = [[] for _ in months]
        for path in prediction_paths:
            cumulative_residual = int(round(path[0] * current_fraction))
            for index, month in enumerate(months):
                cumulative_residual += path[index + 1]
                simulated_by_month[index].append(
                    int(month["end_balance_cents"]) + cumulative_residual
                )
        p10_values: list[int] = []
        p90_values: list[int] = []
        for month, simulated in zip(months, simulated_by_month, strict=True):
            central = int(month["end_balance_cents"])
            p10 = min(central, self._percentile(simulated, 0.10))
            p90 = max(central, self._percentile(simulated, 0.90))
            month["end_balance_p10_cents"] = p10
            month["end_balance_p90_cents"] = p90
            p10_values.append(p10)
            p90_values.append(p90)
        return p10_values, p90_values

    def _project(
        self,
        *,
        today: date,
        month_starts: list[date],
        start_balance_cents: int,
        mode: str,
        rules: list["ForecastService.ProjectionRule"],
        variable_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_income_estimates: dict[int, "ForecastService.VariableEstimate"],
        variable_model: "ForecastService.VariableModel",
        prediction_paths: list[list[int]],
        modified_rule_amounts: dict[int, list[tuple[date, int]]] | None = None,
        one_time_events: dict[date, list["ForecastService.OneTimeEvent"]] | None = None,
    ) -> ForecastProjection:
        modified_rule_amounts = modified_rule_amounts or {}
        one_time_events = one_time_events or {}
        fx_quotes = self._usd_fx_quotes(
            today=today, month_starts=month_starts, rules=rules
        )

        months: list[ForecastMonth] = []
        balance = int(start_balance_cents)
        first_negative_index: int | None = None
        total_net = 0

        current_month_net, current_minimum, remaining_days = (
            self._project_current_month(
                today=today,
                balance=balance,
                mode=mode,
                rules=rules,
                variable_estimates=variable_estimates,
                variable_income_estimates=variable_income_estimates,
                variable_model=variable_model,
                modified_rule_amounts=modified_rule_amounts,
                one_time_events=one_time_events,
                fx_quotes=fx_quotes,
            )
        )
        if current_minimum < 0:
            first_negative_index = 0
        balance += current_month_net

        for index, month_bucket in enumerate(month_starts):
            month = self._project_month(
                month_bucket=month_bucket,
                balance=balance,
                mode=mode,
                rules=rules,
                variable_estimates=variable_estimates,
                variable_income_estimates=variable_income_estimates,
                variable_model=variable_model,
                modified_rule_amounts=modified_rule_amounts,
                one_time_events=one_time_events,
                fx_quotes=fx_quotes,
            )
            total_net += month["projected_net_cents"]
            if first_negative_index is None and month["minimum_balance_cents"] < 0:
                first_negative_index = index + 1
            months.append(month)
            balance = month["end_balance_cents"]

        interval_available = mode == "full" and bool(prediction_paths) and bool(months)
        p10_values: list[int] = []
        p90_values: list[int] = []
        if interval_available:
            p10_values, p90_values = self._apply_prediction_interval(
                months,
                prediction_paths,
                remaining_days / monthrange(today.year, today.month)[1],
            )

        month_count = len(month_starts)
        avg_monthly_net = int(round(total_net / month_count)) if month_count else 0
        risk_months_until_negative = None
        if current_minimum < 0:
            risk_months_until_negative = 0
        elif interval_available:
            risk_months_until_negative = next(
                (index + 1 for index, p10 in enumerate(p10_values) if p10 < 0),
                None,
            )
        return {
            "mode": mode,
            "start_balance_cents": start_balance_cents,
            "current_month_net_cents": current_month_net,
            "months": months,
            "model": {
                "method": (
                    "recurring_only"
                    if mode == "recurring"
                    else (
                        "seasonal_average"
                        if variable_model.seasonality_applied
                        else "recent_average"
                    )
                ),
                "history_months": variable_model.history_months,
                "seasonality_applied": (
                    mode == "full" and variable_model.seasonality_applied
                ),
                "prediction_interval_available": interval_available,
            },
            "summary": {
                "projected_balance_cents": balance,
                "projected_balance_p10_cents": (
                    p10_values[-1] if interval_available else None
                ),
                "projected_balance_p90_cents": (
                    p90_values[-1] if interval_available else None
                ),
                "average_monthly_net_cents": avg_monthly_net,
                "months_until_negative": first_negative_index,
                "risk_months_until_negative": risk_months_until_negative,
            },
        }

    def _build_rule_lookup(
        self, rules: list["ForecastService.ProjectionRule"]
    ) -> dict[int, "ForecastService.ProjectionRule"]:
        return {
            int(rule.source_rule_id): rule
            for rule in rules
            if rule.source_rule_id is not None
        }

    def _category_info(self, category_id: int) -> tuple[str, str | None]:
        category = self.session.scalar(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.id == category_id,
            )
        )
        if not category:
            raise ValueError("Category not found")
        if category.type != TransactionType.expense:
            raise ValueError("Category estimate must be an expense category")
        return category.name, category.icon

    def _modification_label(
        self,
        modification: ScenarioRemoveRuleIn
        | ScenarioAddRuleIn
        | ScenarioModifyRuleIn
        | ScenarioOneTimeIn
        | ScenarioAdjustCategoryIn,
        rule_lookup: dict[int, "ForecastService.ProjectionRule"],
        category_names: dict[int, str],
    ) -> str:
        if isinstance(modification, ScenarioRemoveRuleIn):
            rule = rule_lookup.get(modification.rule_id)
            return f"Cancel {rule.name if rule else modification.rule_id}"
        if isinstance(modification, ScenarioAddRuleIn):
            return f"Add {modification.name}"
        if isinstance(modification, ScenarioModifyRuleIn):
            rule = rule_lookup.get(modification.rule_id)
            name = rule.name if rule else str(modification.rule_id)
            return f"Change {name}"
        if isinstance(modification, ScenarioOneTimeIn):
            return f"{modification.name} ({modification.month})"
        return f"Adjust {category_names.get(modification.category_id, modification.category_id)}"

    def _apply_modifications(
        self,
        *,
        base_rules: list["ForecastService.ProjectionRule"],
        base_variable_estimates: dict[int, "ForecastService.VariableEstimate"],
        modifications: list[
            ScenarioRemoveRuleIn
            | ScenarioAddRuleIn
            | ScenarioModifyRuleIn
            | ScenarioOneTimeIn
            | ScenarioAdjustCategoryIn
        ],
        projection_start: date,
    ) -> tuple[
        list["ForecastService.ProjectionRule"],
        dict[int, "ForecastService.VariableEstimate"],
        dict[int, list[tuple[date, int]]],
        dict[date, list["ForecastService.OneTimeEvent"]],
        list[str],
    ]:
        rules = self._clone_rules(base_rules)
        variable_estimates = {
            category_id: ForecastService.VariableEstimate(
                category_id=row.category_id,
                name=row.name,
                icon=row.icon,
                amount_cents=row.amount_cents,
            )
            for category_id, row in base_variable_estimates.items()
        }
        rule_lookup = self._build_rule_lookup(rules)
        category_names = {
            int(category_id): row.name
            for category_id, row in variable_estimates.items()
        }
        removed_rule_ids: set[int] = set()
        modified_rule_amounts: dict[int, list[tuple[date, int]]] = {}
        one_time_events: dict[date, list[ForecastService.OneTimeEvent]] = {}
        labels: list[str] = []

        for modification in modifications:
            labels.append(
                self._modification_label(modification, rule_lookup, category_names)
            )

            if isinstance(modification, ScenarioRemoveRuleIn):
                if modification.rule_id not in rule_lookup:
                    raise ValueError("Rule not found")
                removed_rule_ids.add(int(modification.rule_id))
                continue

            if isinstance(modification, ScenarioAddRuleIn):
                if modification.interval == "weekly":
                    interval_unit = IntervalUnit.week
                elif modification.interval == "yearly":
                    interval_unit = IntervalUnit.year
                else:
                    interval_unit = IntervalUnit.month
                rules.append(
                    ForecastService.ProjectionRule(
                        source_rule_id=None,
                        name=modification.name,
                        type=modification.tx_type,
                        currency_code=CurrencyCode.eur,
                        amount_cents=int(modification.amount_cents),
                        category_id=None,
                        category_name=None,
                        anchor_date=projection_start,
                        interval_unit=interval_unit,
                        interval_count=1,
                        next_occurrence=projection_start,
                        end_date=None,
                        skip_weekends=False,
                        month_day_policy=MonthDayPolicy.snap_to_end,
                    )
                )
                continue

            if isinstance(modification, ScenarioModifyRuleIn):
                if modification.rule_id not in rule_lookup:
                    raise ValueError("Rule not found")
                modified_rule_amounts.setdefault(int(modification.rule_id), []).append(
                    (
                        self._parse_year_month(
                            modification.effective_month, "effective_month"
                        ),
                        int(modification.new_amount_cents),
                    )
                )
                continue

            if isinstance(modification, ScenarioOneTimeIn):
                month_start = self._parse_year_month(modification.month, "month")
                one_time_events.setdefault(month_start, []).append(
                    ForecastService.OneTimeEvent(
                        name=modification.name,
                        type=modification.tx_type,
                        amount_cents=int(modification.amount_cents),
                    )
                )
                continue

            category_name, category_icon = self._category_info(modification.category_id)
            variable_estimates[int(modification.category_id)] = (
                ForecastService.VariableEstimate(
                    category_id=int(modification.category_id),
                    name=category_name,
                    icon=category_icon,
                    amount_cents=int(modification.new_monthly_cents),
                )
            )
            category_names[int(modification.category_id)] = category_name

        rules = [
            rule
            for rule in rules
            if rule.source_rule_id is None
            or rule.source_rule_id not in removed_rule_ids
        ]
        for changes in modified_rule_amounts.values():
            changes.sort(key=lambda change: change[0])

        return (
            rules,
            variable_estimates,
            modified_rule_amounts,
            one_time_events,
            labels,
        )

    def forecast(self, *, horizon: int, mode: str) -> ForecastResult:
        if mode not in {"recurring", "full"}:
            raise ValueError("Invalid mode")
        today = local_today()
        month_starts = self._month_starts(horizon=horizon, today=today)
        if not month_starts:
            raise ValueError("Invalid horizon")
        base_rules = self._load_projection_rules()
        variable_history = (
            self._load_variable_history(today=today)
            if mode == "full"
            else ForecastService.VariableHistory([], {}, {}, {}, {}, {})
        )
        variable_model = self._fit_variable_model(variable_history)
        prediction_paths = self._prediction_paths(
            residuals=self._out_of_sample_residuals(variable_history),
            effective_months=variable_model.effective_months,
            seed=f"{self.user_id}:{today.isoformat()}:{horizon}",
            length=horizon + 1,
        )
        start_balance = self._starting_balance_cents(today=today)

        projection = self._project(
            today=today,
            month_starts=month_starts,
            start_balance_cents=start_balance,
            mode=mode,
            rules=self._clone_rules(base_rules),
            variable_estimates=variable_model.expense_estimates,
            variable_income_estimates=variable_model.income_estimates,
            variable_model=variable_model,
            prediction_paths=prediction_paths,
        )
        return {
            "horizon": horizon,
            **projection,
        }

    def backtest(self, *, today: date | None = None) -> ForecastBacktestResult:
        today = today or local_today()
        history = self._load_variable_history(today=today)
        months = history.months
        net = [
            history.income_totals[month] - history.expense_totals[month]
            for month in months
        ]
        residuals = self._out_of_sample_residuals(history)
        errors: dict[int, tuple[list[int], list[int], list[int], list[bool]]] = {
            horizon: ([], [], [], []) for horizon in (1, 3, 6, 12)
        }
        for index in range(3, len(months)):
            model = self._fit_variable_model(history, months=months[:index])
            paths = self._prediction_paths(
                residuals=residuals[: index - 3],
                effective_months=model.effective_months,
                seed=f"{self.user_id}:{months[index].isoformat()}",
                length=12,
            )
            recent = net[max(0, index - 12) : index]
            for horizon, (
                model_errors,
                average_errors,
                last_year_errors,
                covered,
            ) in errors.items():
                if index + horizon > len(months):
                    continue
                actual = sum(net[index : index + horizon])
                predicted = sum(
                    model.predicted_net(month)
                    for month in months[index : index + horizon]
                )
                model_errors.append(abs(actual - predicted))
                average_errors.append(
                    abs(actual - int(round(sum(recent) * horizon / len(recent))))
                )
                if index >= 12:
                    last_year_errors.append(
                        abs(actual - sum(net[index - 12 : index - 12 + horizon]))
                    )
                if paths:
                    simulated = [predicted + sum(path[:horizon]) for path in paths]
                    low = min(predicted, self._percentile(simulated, 0.10))
                    high = max(predicted, self._percentile(simulated, 0.90))
                    covered.append(low <= actual <= high)

        def mean_cents(values: list[int]) -> int | None:
            return int(round(sum(values) / len(values))) if values else None

        return {
            "history_months": len(months),
            "horizons": [
                {
                    "months": horizon,
                    "samples": len(model_errors),
                    "model_mae_cents": mean_cents(model_errors),
                    "average_mae_cents": mean_cents(average_errors),
                    "same_month_last_year_samples": len(last_year_errors),
                    "same_month_last_year_mae_cents": mean_cents(last_year_errors),
                    "range_samples": len(covered),
                    "range_coverage_bps": (
                        int(round(sum(covered) * 10_000 / len(covered)))
                        if covered
                        else None
                    ),
                }
                for horizon, (
                    model_errors,
                    average_errors,
                    last_year_errors,
                    covered,
                ) in errors.items()
            ],
        }

    def scenario(
        self, *, payload: ForecastScenarioIn, mode: str
    ) -> ForecastScenarioResult:
        if mode not in {"recurring", "full"}:
            raise ValueError("Invalid mode")
        today = local_today()
        month_starts = self._month_starts(horizon=int(payload.horizon), today=today)
        if not month_starts:
            raise ValueError("Invalid horizon")

        base_rules = self._load_projection_rules()
        variable_history = (
            self._load_variable_history(today=today)
            if mode == "full"
            else ForecastService.VariableHistory([], {}, {}, {}, {}, {})
        )
        variable_model = self._fit_variable_model(variable_history)
        prediction_paths = self._prediction_paths(
            residuals=self._out_of_sample_residuals(variable_history),
            effective_months=variable_model.effective_months,
            seed=f"{self.user_id}:{today.isoformat()}:{int(payload.horizon)}",
            length=int(payload.horizon) + 1,
        )
        base_variable = variable_model.expense_estimates
        start_balance = self._starting_balance_cents(today=today)

        baseline = self._project(
            today=today,
            month_starts=month_starts,
            start_balance_cents=start_balance,
            mode=mode,
            rules=self._clone_rules(base_rules),
            variable_estimates=base_variable,
            variable_income_estimates=variable_model.income_estimates,
            variable_model=variable_model,
            prediction_paths=prediction_paths,
        )

        (
            scenario_rules,
            scenario_variable,
            modified_amounts,
            one_time_events,
            labels,
        ) = self._apply_modifications(
            base_rules=base_rules,
            base_variable_estimates=base_variable,
            modifications=payload.modifications,
            projection_start=month_starts[0],
        )

        scenario_projection = self._project(
            today=today,
            month_starts=month_starts,
            start_balance_cents=start_balance,
            mode=mode,
            rules=scenario_rules,
            variable_estimates=scenario_variable,
            variable_income_estimates=variable_model.income_estimates,
            variable_model=variable_model,
            prediction_paths=prediction_paths,
            modified_rule_amounts=modified_amounts,
            one_time_events=one_time_events,
        )

        baseline_months = baseline["months"]
        scenario_months = scenario_projection["months"]
        monthly_delta: list[ForecastMonthlyDelta] = [
            {
                "month": str(scenario_row["month"]),
                "delta_end_balance_cents": int(scenario_row["end_balance_cents"])
                - int(baseline_row["end_balance_cents"]),
            }
            for baseline_row, scenario_row in zip(
                baseline_months, scenario_months, strict=True
            )
        ]

        final_delta = int(
            scenario_projection["summary"]["projected_balance_cents"]
        ) - int(baseline["summary"]["projected_balance_cents"])
        average_monthly_delta = int(
            scenario_projection["summary"]["average_monthly_net_cents"]
        ) - int(baseline["summary"]["average_monthly_net_cents"])

        baseline_final = int(baseline["summary"]["projected_balance_cents"])
        baseline_average = int(baseline["summary"]["average_monthly_net_cents"])
        by_modification: list[ForecastModificationImpact] = []
        if len(payload.modifications) == 1:
            by_modification.append(
                {
                    "index": 0,
                    "label": labels[0],
                    "final_delta_cents": final_delta,
                    "average_monthly_delta_cents": average_monthly_delta,
                    "monthly_delta": monthly_delta,
                }
            )
        else:
            cached_deltas: dict[
                tuple[object, ...], tuple[int, int, list[ForecastMonthlyDelta]]
            ] = {}
            for index, modification in enumerate(payload.modifications):
                if isinstance(modification, ScenarioRemoveRuleIn):
                    key: tuple[object, ...] = (
                        "remove_rule",
                        int(modification.rule_id),
                    )
                elif isinstance(modification, ScenarioAddRuleIn):
                    key = (
                        "add_rule",
                        modification.name,
                        modification.tx_type.value,
                        int(modification.amount_cents),
                        modification.interval,
                    )
                elif isinstance(modification, ScenarioModifyRuleIn):
                    key = (
                        "modify_rule",
                        int(modification.rule_id),
                        int(modification.new_amount_cents),
                        modification.effective_month,
                    )
                elif isinstance(modification, ScenarioOneTimeIn):
                    key = (
                        "one_time",
                        modification.name,
                        modification.tx_type.value,
                        int(modification.amount_cents),
                        modification.month,
                    )
                else:
                    key = (
                        "adjust_category",
                        int(modification.category_id),
                        int(modification.new_monthly_cents),
                    )

                if key not in cached_deltas:
                    (
                        single_rules,
                        single_variable,
                        single_modified_amounts,
                        single_one_time,
                        _single_labels,
                    ) = self._apply_modifications(
                        base_rules=base_rules,
                        base_variable_estimates=base_variable,
                        modifications=[modification],
                        projection_start=month_starts[0],
                    )
                    single_projection = self._project(
                        today=today,
                        month_starts=month_starts,
                        start_balance_cents=start_balance,
                        mode=mode,
                        rules=single_rules,
                        variable_estimates=single_variable,
                        variable_income_estimates=variable_model.income_estimates,
                        variable_model=variable_model,
                        prediction_paths=prediction_paths,
                        modified_rule_amounts=single_modified_amounts,
                        one_time_events=single_one_time,
                    )
                    single_months = single_projection["months"]
                    single_monthly_delta: list[ForecastMonthlyDelta] = [
                        {
                            "month": str(single_row["month"]),
                            "delta_end_balance_cents": int(
                                single_row["end_balance_cents"]
                            )
                            - int(baseline_row["end_balance_cents"]),
                        }
                        for baseline_row, single_row in zip(
                            baseline_months, single_months, strict=True
                        )
                    ]
                    cached_deltas[key] = (
                        int(single_projection["summary"]["projected_balance_cents"])
                        - baseline_final,
                        int(single_projection["summary"]["average_monthly_net_cents"])
                        - baseline_average,
                        single_monthly_delta,
                    )

                by_final_delta, by_average_delta, by_monthly_delta = cached_deltas[key]
                by_modification.append(
                    {
                        "index": index,
                        "label": labels[index],
                        "final_delta_cents": by_final_delta,
                        "average_monthly_delta_cents": by_average_delta,
                        "monthly_delta": by_monthly_delta,
                    }
                )

        return {
            "horizon": int(payload.horizon),
            **scenario_projection,
            "baseline": baseline,
            "impact": {
                "final_delta_cents": final_delta,
                "average_monthly_delta_cents": average_monthly_delta,
                "monthly_delta": monthly_delta,
                "by_modification": by_modification,
            },
        }
