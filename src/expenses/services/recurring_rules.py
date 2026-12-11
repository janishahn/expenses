import logging
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.core.app_logging import log_event
from expenses.core.clock import local_today
from expenses.db.models import (
    Category,
    CurrencyCode,
    IntervalUnit,
    RecurringRule,
    TransactionType,
)
from expenses.infra.fx_rates import FxQuote, FxRateService
from expenses.schemas.recurring import RecurringRuleIn, RecurringRuleUpdateIn
from expenses.services.common import get_current_user_id, logger
from expenses.services.recurrence import (
    RecurringEngine,
    _unshifted_date,
    next_date_in_range,
)


class RecurringRuleNameRequired(ValueError):
    """A named rule cannot lose its name."""


class RecurringRuleService:
    @dataclass
    class OverviewRule:
        rule: RecurringRule
        monthly_equivalent_cents: int
        ended: bool

    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def get(self, rule_id: int) -> RecurringRule:
        rule = self.session.get(RecurringRule, rule_id)
        if not rule or rule.user_id != self.user_id:
            raise ValueError("Rule not found")
        return rule

    def list_all(self) -> list[RecurringRule]:
        stmt = (
            select(RecurringRule)
            .options(joinedload(RecurringRule.category))
            .where(RecurringRule.user_id == self.user_id)
            .order_by(RecurringRule.next_occurrence)
        )
        return self.session.scalars(stmt).all()

    def _monthly_equivalent_amount(
        self, amount_cents: int, interval_unit: IntervalUnit, interval_count: int
    ) -> int:
        if interval_unit == IntervalUnit.day:
            return int(amount_cents * 30.44 / interval_count)
        if interval_unit == IntervalUnit.week:
            return int(amount_cents * 4.35 / interval_count)
        if interval_unit == IntervalUnit.month:
            return amount_cents // interval_count
        if interval_unit == IntervalUnit.year:
            return amount_cents // (12 * interval_count)
        return amount_cents

    @staticmethod
    def has_ended(rule: RecurringRule, today: date) -> bool:
        # Manual rules never advance next_occurrence, so the end date alone counts too.
        return rule.end_date is not None and (
            rule.end_date < today or rule.next_occurrence > rule.end_date
        )

    def _advance_to(self, rule: RecurringRule, today: date) -> None:
        """Moves next_occurrence to the first scheduled date on or after today."""
        occurrence = rule.next_occurrence
        while occurrence < today:
            next_occurrence = next_date_in_range(rule, occurrence)
            if next_occurrence is None or next_occurrence <= occurrence:
                break
            occurrence = next_occurrence
        rule.next_occurrence = occurrence

    @staticmethod
    def _nearest_on_schedule(
        rule: RecurringRule, old_next: date, old_scheduled: date
    ) -> date:
        """The rule's scheduled date nearest old_next (the later one on a tie), so
        moving the schedule neither drops nor adds a posting. It lies in the past
        only when old_next already did. Month and year rules keep the pending
        occurrence in its billing month (old_scheduled's, before "Skip weekends"
        moved it) when the schedule has one there; a monthly rule without one
        takes the first occurrence after it."""
        old_month = (old_scheduled.year, old_scheduled.month)
        if rule.interval_unit in (IntervalUnit.month, IntervalUnit.year):

            def billing_month(occurrence: date) -> tuple[int, int]:
                scheduled = _unshifted_date(rule, occurrence)
                return (scheduled.year, scheduled.month)

            occurrence = rule.anchor_date
            while billing_month(occurrence) < old_month:
                following = next_date_in_range(rule, occurrence)
                if following is None or following <= occurrence:
                    break
                occurrence = following
            if billing_month(occurrence) == old_month or (
                rule.interval_unit == IntervalUnit.month and rule.interval_count == 1
            ):
                today = local_today()
                while occurrence < today <= old_next:
                    following = next_date_in_range(rule, occurrence)
                    if following is None or following <= occurrence:
                        break
                    occurrence = following
                return occurrence
        before: Optional[date] = None
        after = rule.anchor_date
        while after < old_next:
            following = next_date_in_range(rule, after)
            if following is None or following <= after:
                break
            before, after = after, following
        if (
            before is not None
            and (before >= local_today() or old_next < local_today())
            and old_next - before < after - old_next
        ):
            return before
        return after

    def overview(
        self,
    ) -> tuple[list["RecurringRuleService.OverviewRule"], dict[str, object]]:
        rules = self.list_all()
        today = local_today()
        total_income = 0
        total_expenses = 0
        income_by_category: dict[str, int] = {}
        expense_by_category: dict[str, int] = {}
        income_count = 0
        expense_count = 0
        overview_rules: list[RecurringRuleService.OverviewRule] = []
        usd_quote: FxQuote | None = None

        if any(rule.currency_code == CurrencyCode.usd for rule in rules):
            usd_quote = FxRateService(self.session).usd_to_eur_quote_for_date(
                local_today(),
                allow_stale_cache=True,
                allow_static_fallback=True,
            )

        for rule in rules:
            amount = int(rule.amount_cents)
            if rule.currency_code == CurrencyCode.usd:
                if usd_quote is None:
                    raise RuntimeError("USD quote missing for recurring overview")
                amount = int(
                    (Decimal(amount) * usd_quote.rate).quantize(
                        Decimal("1"),
                        rounding=ROUND_HALF_UP,
                    )
                )
            monthly = self._monthly_equivalent_amount(
                amount, rule.interval_unit, rule.interval_count
            )
            ended = self.has_ended(rule, today)
            overview_rules.append(
                RecurringRuleService.OverviewRule(
                    rule=rule,
                    monthly_equivalent_cents=monthly,
                    ended=ended,
                )
            )
            if ended:
                continue
            category_name = rule.category.name if rule.category else "Uncategorized"

            if rule.type == TransactionType.income:
                total_income += monthly
                income_count += 1
                income_by_category[category_name] = (
                    income_by_category.get(category_name, 0) + monthly
                )
            else:
                total_expenses += monthly
                expense_count += 1
                expense_by_category[category_name] = (
                    expense_by_category.get(category_name, 0) + monthly
                )

        coverage_ratio = (
            (total_income / total_expenses * 100) if total_expenses > 0 else 100.0
        )

        def build_breakdown(by_category: dict[str, int], total: int) -> list[dict]:
            if total == 0:
                return []
            items = sorted(by_category.items(), key=lambda x: x[1], reverse=True)
            return [
                {
                    "name": name,
                    "amount_cents": amount,
                    "percent": (amount / total * 100) if total > 0 else 0,
                }
                for name, amount in items
            ]

        return (
            overview_rules,
            {
                "total_monthly_income": total_income,
                "total_monthly_expenses": total_expenses,
                "net_monthly": total_income - total_expenses,
                "coverage_ratio": coverage_ratio,
                "expense_breakdown": build_breakdown(
                    expense_by_category, total_expenses
                ),
                "income_breakdown": build_breakdown(income_by_category, total_income),
                "rule_counts": {
                    "income": income_count,
                    "expense": expense_count,
                    "total": income_count + expense_count,
                },
            },
        )

    def create(self, data: RecurringRuleIn) -> RecurringRule:
        category = self.session.get(Category, data.category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        if category.type != data.type:
            raise ValueError("Category type mismatch")
        rule = RecurringRule(
            user_id=self.user_id,
            name=data.name,
            type=data.type,
            currency_code=data.currency_code,
            amount_cents=data.amount_cents,
            category_id=data.category_id,
            anchor_date=data.anchor_date,
            interval_unit=data.interval_unit,
            interval_count=data.interval_count,
            next_occurrence=data.next_occurrence,
            end_date=data.end_date,
            auto_post=data.auto_post,
            skip_weekends=data.skip_weekends,
            month_day_policy=data.month_day_policy,
        )
        self.session.add(rule)
        self.session.commit()
        self.session.refresh(rule)
        log_event(
            logger,
            logging.INFO,
            "recurring_rule_created",
            rule_id=rule.id,
            name=rule.name,
            transaction_type=rule.type.value,
            auto_post=rule.auto_post,
        )
        return rule

    def update(self, rule_id: int, data: RecurringRuleUpdateIn) -> RecurringRule:
        rule = self.session.get(RecurringRule, rule_id)
        if not rule or rule.user_id != self.user_id:
            raise ValueError("Rule not found")
        if data.name is None and (rule.name or "").strip():
            raise RecurringRuleNameRequired("Name cannot be blank")
        if data.category_id != rule.category_id:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != data.type:
                raise ValueError("Category type mismatch")
        was_auto_post = rule.auto_post
        old_next = rule.next_occurrence
        # Read under the old schedule, before the new anchor is set. A day or
        # week rule's Monday is its own day.
        old_scheduled = (
            _unshifted_date(rule, old_next)
            if rule.interval_unit in (IntervalUnit.month, IntervalUnit.year)
            else old_next
        )
        # A new start with the stored next occurrence: the client left it to us.
        moves_schedule = (
            data.anchor_date != rule.anchor_date and data.next_occurrence == old_next
        )
        for attr_name, value in data.model_dump().items():
            setattr(rule, attr_name, value)
        if moves_schedule:
            rule.next_occurrence = self._nearest_on_schedule(
                rule, old_next, old_scheduled
            )
        # The anchor is the schedule's first occurrence, so a later start must not
        # leave an earlier next occurrence for catch-up to post.
        rule.next_occurrence = max(rule.next_occurrence, rule.anchor_date)
        # Payments made while the rule was manual were recorded by hand.
        if rule.auto_post and not was_auto_post:
            self._advance_to(rule, local_today())
        self.session.commit()
        self.session.refresh(rule)
        log_event(
            logger,
            logging.INFO,
            "recurring_rule_updated",
            rule_id=rule.id,
            name=rule.name,
            transaction_type=rule.type.value,
            auto_post=rule.auto_post,
        )
        return rule

    def toggle_auto_post(self, rule_id: int, auto_post: bool) -> None:
        rule = self.session.get(RecurringRule, rule_id)
        if not rule or rule.user_id != self.user_id:
            raise ValueError("Rule not found")
        # Payments made while the rule was manual were recorded by hand.
        if auto_post and not rule.auto_post:
            self._advance_to(rule, local_today())
        rule.auto_post = auto_post
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "recurring_rule_toggled",
            rule_id=rule.id,
            name=rule.name,
            auto_post=auto_post,
        )

    def delete(self, rule_id: int) -> None:
        rule = self.session.get(RecurringRule, rule_id)
        if not rule or rule.user_id != self.user_id:
            raise ValueError("Rule not found")
        rule_name = rule.name
        self.session.delete(rule)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "recurring_rule_deleted",
            rule_id=rule_id,
            name=rule_name,
        )

    def catch_up_all(self) -> int:
        engine = RecurringEngine(self.session)
        return engine.post_due_rules()
