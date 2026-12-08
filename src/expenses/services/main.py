import json
import logging
import random
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median
from typing import ClassVar, Literal, Optional
from uuid import uuid4
from zoneinfo import ZoneInfo

from rapidfuzz.distance import Levenshtein
from sqlalchemy import (
    and_,
    case,
    delete,
    false,
    func,
    literal_column,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from expenses.core.app_logging import get_logger, log_event
from expenses.core.config import get_settings
from expenses.core.localization import translate
from expenses.core.periods import (
    Period,
    add_months,
    comparison_windows,
    month_end,
    month_start,
)
from expenses.core.safe_regex import (
    RegexBudget,
    RegexRejected,
    safe_regex_search,
    validate_regex,
)
from expenses.db.models import (
    BalanceAnchor,
    BudgetFrequency,
    BudgetOverride,
    BudgetTemplate,
    Category,
    CurrencyCode,
    DurablePurchase,
    IntervalUnit,
    MonthDayPolicy,
    MonthlyRollup,
    ReceiptAttachment,
    RecurringRule,
    ReimbursementAllocation,
    Rule,
    RuleLLMSuggestion,
    RuleMatchType,
    Tag,
    Transaction,
    TransactionClassificationEvent,
    TransactionLLMSuggestion,
    TransactionTemplate,
    TransactionType,
    transaction_tags,
)
from expenses.infra.fx_rates import FxQuote, FxRateService
from expenses.recurrence.engine import (
    RecurringEngine,
    _unshifted_date,
    local_today,
    next_date_in_range,
)
from expenses.schemas import (
    MAX_AMOUNT_CENTS,
    MAX_LEDGER_DATE,
    MIN_LEDGER_DATE,
    BalanceAnchorIn,
    BudgetOverrideIn,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
    CategoryIn,
    CategoryUpdateIn,
    DurablePurchaseIn,
    ForecastScenarioIn,
    IngestTransactionIn,
    RecurringRuleIn,
    RecurringRuleUpdateIn,
    ReportOptions,
    RuleIn,
    ScenarioAddRuleIn,
    ScenarioAdjustCategoryIn,
    ScenarioModifyRuleIn,
    ScenarioOneTimeIn,
    ScenarioRemoveRuleIn,
    TemplateReorderIn,
    TransactionIn,
    TransactionTemplateIn,
)
from expenses.services.auto_categorization import apply_prediction
from expenses.services.csv_utils import export_transactions, parse_csv
from expenses.services.rollups import (
    recompute_monthly_rollup,
    recompute_monthly_rollup_for_date,
)

logger = get_logger("expenses.services")


def get_current_user_id() -> int:
    return 1


@dataclass
class TransactionFilters:
    type: Optional[TransactionType] = None
    category_id: Optional[int] = None
    matched_category_ids: Optional[list[int]] = None
    query: Optional[str] = None
    tag_id: Optional[int] = None
    tag_ids: tuple[int, ...] = ()
    excluded_tag_ids: tuple[int, ...] = ()

    @property
    def included_tag_ids(self) -> tuple[int, ...]:
        return self.tag_ids or ((self.tag_id,) if self.tag_id else ())


def _apply_transaction_tag_scope(
    stmt,
    transaction_model,
    *,
    tag_ids: Optional[list[int]] = None,
    excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
):
    if tag_ids:
        stmt = stmt.where(transaction_model.tags.any(Tag.id.in_(tag_ids)))
    if excluded_tag_ids:
        stmt = stmt.where(~transaction_model.tags.any(Tag.id.in_(excluded_tag_ids)))
    return stmt


def _tag_names_json(tags: list[Tag]) -> str:
    return json.dumps(
        sorted(tag.name for tag in tags),
        ensure_ascii=False,
        separators=(",", ":"),
    )


class TagService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_all(self, include_archived: bool = False) -> list[Tag]:
        stmt = select(Tag).where(Tag.user_id == self.user_id).order_by(Tag.name)
        if not include_archived:
            stmt = stmt.where(Tag.archived_at.is_(None))
        return self.session.scalars(stmt).all()

    def list_filter_options(self, selected_ids: tuple[int, ...] = ()) -> list[Tag]:
        selected = tuple(sorted(set(selected_ids)))
        visibility = Tag.is_hidden_from_filters.is_(False)
        if selected:
            visibility = or_(visibility, Tag.id.in_(selected))
        stmt = (
            select(Tag)
            .where(Tag.user_id == self.user_id, visibility)
            .order_by(Tag.archived_at.is_not(None), Tag.name)
        )
        return self.session.scalars(stmt).all()

    def active_auto_attach_tags(self, transaction_date: date) -> list[Tag]:
        stmt = (
            select(Tag)
            .where(
                Tag.user_id == self.user_id,
                Tag.archived_at.is_(None),
                Tag.auto_attach_start_date <= transaction_date,
                Tag.auto_attach_end_date >= transaction_date,
            )
            .order_by(Tag.id.asc())
        )
        return self.session.scalars(stmt).all()

    # Case-insensitive match done in Python: SQLite's lower() folds ASCII only.
    # Rows that differ only in case can exist, so the exact name wins, then an
    # active tag, then the oldest.
    def _named(self, clean_name: str, *, exclude_id: int | None = None) -> Tag | None:
        exact = self.session.scalar(
            select(Tag).where(Tag.user_id == self.user_id, Tag.name == clean_name)
        )
        if exact is not None and exact.id != exclude_id:
            return exact
        lowered = clean_name.lower()
        matches = [
            tag
            for tag in self.session.scalars(
                select(Tag).where(Tag.user_id == self.user_id).order_by(Tag.id)
            )
            if tag.name.lower() == lowered and tag.id != exclude_id
        ]
        return min(
            matches,
            key=lambda tag: (tag.name != clean_name, tag.archived_at is not None),
            default=None,
        )

    def get_or_create(self, name: str) -> Tag:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Tag name cannot be empty")

        existing = self._named(clean_name)
        if existing:
            return existing

        tag = Tag(user_id=self.user_id, name=clean_name)
        self.session.add(tag)
        self.session.flush()
        return tag

    def _touch_tagged_transactions(self, tag_id: int) -> None:
        """Moves the version of transactions whose echoed tag names change."""
        self.session.execute(
            update(Transaction)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.id.in_(
                    select(transaction_tags.c.transaction_id).where(
                        transaction_tags.c.tag_id == tag_id
                    )
                ),
            )
            .values(updated_at=datetime.utcnow())
            .execution_options(synchronize_session=False)
        )

    def _replace_in_tag_name_lists(self, old_name: str, new_name: str | None) -> None:
        """Renames a tag in templates and pending AI suggestions; None removes it."""
        old_lower = old_name.lower()

        def replaced(raw: str) -> list[str] | None:
            names = [str(name).strip() for name in json.loads(raw or "[]")]
            if old_lower not in {name.lower() for name in names}:
                return None
            out: list[str] = []
            for name in names:
                if name.lower() == old_lower:
                    if new_name is None:
                        continue
                    name = new_name
                if name and name.lower() not in {kept.lower() for kept in out}:
                    out.append(name)
            return out

        for template in self.session.scalars(
            select(TransactionTemplate).where(
                TransactionTemplate.user_id == self.user_id
            )
        ):
            names = replaced(template.tags_json)
            if names is not None:
                template.tags_json = json.dumps(names)
        for suggestion in self.session.scalars(
            select(RuleLLMSuggestion).where(
                RuleLLMSuggestion.user_id == self.user_id,
                RuleLLMSuggestion.status == "pending",
            )
        ):
            names = replaced(suggestion.add_tags_json)
            if names is not None:
                suggestion.add_tags_json = json.dumps(
                    names, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                if not names and suggestion.set_category_id is None:
                    suggestion.status = "stale"
        for suggestion in self.session.scalars(
            select(TransactionLLMSuggestion).where(
                TransactionLLMSuggestion.user_id == self.user_id,
                TransactionLLMSuggestion.status == "pending",
            )
        ):
            names = replaced(suggestion.tags_json)
            if names is not None:
                suggestion.tags_json = json.dumps(
                    names, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )

    # Tags typed by the user. An archived tag is refused unless the transaction
    # already carries it, so a merged-away name does not come back unnoticed.
    def resolve_typed(
        self, names: list[str], *, attached: list[Tag] | None = None
    ) -> list[Tag]:
        attached_ids = {tag.id for tag in attached or []}
        tags: list[Tag] = []
        for name in names:
            tag = self.get_or_create(name)
            if tag.archived_at is not None and tag.id not in attached_ids:
                raise ValueError(
                    translate(
                        'The tag "{value}" is archived. Restore it on the Tags page or use another tag.',
                        value=tag.name,
                    )
                )
            if tag not in tags:
                tags.append(tag)
        return tags

    def create(
        self,
        name: str,
        is_hidden_from_budget: bool = False,
        is_hidden_from_filters: bool = False,
        color: str | None = None,
        auto_attach_start_date: date | None = None,
        auto_attach_end_date: date | None = None,
    ) -> Tag:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Tag name cannot be empty")

        existing = self._named(clean_name)
        if existing:
            if existing.archived_at is not None:
                raise ValueError(
                    "A tag with this name is archived — restore it instead"
                )
            raise ValueError("Tag already exists")

        tag = Tag(
            user_id=self.user_id,
            name=clean_name,
            color=color,
            is_hidden_from_budget=is_hidden_from_budget,
            is_hidden_from_filters=is_hidden_from_filters,
            auto_attach_start_date=auto_attach_start_date,
            auto_attach_end_date=auto_attach_end_date,
        )
        self.session.add(tag)
        self.session.commit()
        self.session.refresh(tag)
        log_event(
            logger,
            logging.INFO,
            "tag_created",
            tag_id=tag.id,
            name=tag.name,
            hidden_from_budget=tag.is_hidden_from_budget,
            hidden_from_filters=tag.is_hidden_from_filters,
        )
        return tag

    def update(
        self,
        tag_id: int,
        name: str,
        is_hidden_from_budget: bool,
        is_hidden_from_filters: bool | None = None,
        color: str | None = None,
        auto_attach_period_supplied: bool = False,
        auto_attach_start_date: date | None = None,
        auto_attach_end_date: date | None = None,
    ) -> Tag:
        tag = self.session.get(Tag, tag_id)
        if not tag or tag.user_id != self.user_id:
            raise ValueError("Tag not found")

        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Tag name cannot be empty")

        # Names that differ only in case may already exist side by side; keeping
        # a name unchanged must stay possible.
        if clean_name != tag.name and self._named(clean_name, exclude_id=tag_id):
            raise ValueError("Tag with this name already exists")

        if clean_name != tag.name:
            self._replace_in_tag_name_lists(tag.name, clean_name)
            self._touch_tagged_transactions(tag.id)
        tag.name = clean_name
        tag.color = color
        tag.is_hidden_from_budget = is_hidden_from_budget
        if is_hidden_from_filters is not None:
            tag.is_hidden_from_filters = is_hidden_from_filters
        if auto_attach_period_supplied:
            tag.auto_attach_start_date = auto_attach_start_date
            tag.auto_attach_end_date = auto_attach_end_date
        self.session.commit()
        self.session.refresh(tag)
        log_event(
            logger,
            logging.INFO,
            "tag_updated",
            tag_id=tag.id,
            name=tag.name,
            hidden_from_budget=tag.is_hidden_from_budget,
            hidden_from_filters=tag.is_hidden_from_filters,
        )
        return tag

    def archive(self, tag_id: int) -> None:
        tag = self.session.get(Tag, tag_id)
        if not tag or tag.user_id != self.user_id:
            raise ValueError("Tag not found")
        tag.archived_at = datetime.now(UTC)
        self.session.commit()
        log_event(logger, logging.INFO, "tag_archived", tag_id=tag.id, name=tag.name)

    def restore(self, tag_id: int) -> None:
        tag = self.session.get(Tag, tag_id)
        if not tag or tag.user_id != self.user_id:
            raise ValueError("Tag not found")
        tag.archived_at = None
        self.session.commit()
        log_event(logger, logging.INFO, "tag_restored", tag_id=tag.id, name=tag.name)

    def delete(self, tag_id: int) -> None:
        tag = self.session.get(Tag, tag_id)
        if not tag or tag.user_id != self.user_id:
            raise ValueError("Tag not found")

        self._touch_tagged_transactions(tag.id)
        self.session.execute(
            delete(transaction_tags).where(transaction_tags.c.tag_id == tag.id)
        )
        self.session.execute(
            update(Rule)
            .where(Rule.user_id == self.user_id, Rule.budget_exclude_tag_id == tag.id)
            .values(budget_exclude_tag_id=None)
        )
        rules_add_tags_updated = 0
        rules = self.session.scalars(
            select(Rule).where(
                Rule.user_id == self.user_id,
                Rule.add_tags_json.is_not(None),
            )
        ).all()
        tag_name_lower = tag.name.lower()
        for rule in rules:
            try:
                tag_names = json.loads(rule.add_tags_json or "[]")
            except json.JSONDecodeError:
                continue
            if not isinstance(tag_names, list):
                continue
            next_tags: list[str] = []
            seen_lower: set[str] = set()
            changed = False
            for raw_name in tag_names:
                clean_name = str(raw_name).strip()
                if not clean_name:
                    changed = True
                    continue
                if clean_name.lower() == tag_name_lower:
                    changed = True
                    continue
                if clean_name.lower() in seen_lower:
                    changed = True
                    continue
                seen_lower.add(clean_name.lower())
                next_tags.append(clean_name)
            if changed:
                rule.add_tags_json = json.dumps(next_tags)
                rules_add_tags_updated += 1
        self._replace_in_tag_name_lists(tag.name, None)
        tag_name = tag.name
        self.session.delete(tag)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "tag_deleted",
            tag_id=tag_id,
            name=tag_name,
            rules_add_tags_updated=rules_add_tags_updated,
        )

    def merge_preview(self, source_tag_id: int, target_tag_id: int) -> dict[str, int]:
        source = self.session.get(Tag, source_tag_id)
        target = self.session.get(Tag, target_tag_id)
        if not source or source.user_id != self.user_id:
            raise ValueError("Source tag not found")
        if not target or target.user_id != self.user_id:
            raise ValueError("Target tag not found")
        if source.id == target.id:
            raise ValueError("Source and target tags must differ")
        if target.archived_at is not None:
            raise ValueError("Target tag is archived")
        if source.is_hidden_from_budget != target.is_hidden_from_budget:
            excluded, counted = (
                (source, target) if source.is_hidden_from_budget else (target, source)
            )
            raise ValueError(
                translate(
                    "Cannot merge tags with different budget settings: {value} is excluded from budgets and {value2} is not. Change Exclude from budgets on one of them first.",
                    value=excluded.name,
                    value2=counted.name,
                )
            )
        source_period = (
            source.auto_attach_start_date,
            source.auto_attach_end_date,
        )
        target_period = (
            target.auto_attach_start_date,
            target.auto_attach_end_date,
        )
        if (
            source.auto_attach_start_date is not None
            and target.auto_attach_start_date is not None
            and source_period != target_period
        ):
            assert source.auto_attach_end_date is not None
            assert target.auto_attach_end_date is not None
            raise ValueError(
                translate(
                    "Cannot merge tags with different auto-attach periods: {value} to {value2} and {value3} to {value4}",
                    value=source.auto_attach_start_date.isoformat(),
                    value2=source.auto_attach_end_date.isoformat(),
                    value3=target.auto_attach_start_date.isoformat(),
                    value4=target.auto_attach_end_date.isoformat(),
                )
            )

        transaction_links = int(
            self.session.execute(
                select(func.count())
                .select_from(transaction_tags)
                .where(transaction_tags.c.tag_id == source.id)
            ).scalar_one()
            or 0
        )
        budget_exclude_rules = int(
            self.session.execute(
                select(func.count(Rule.id)).where(
                    Rule.user_id == self.user_id,
                    Rule.budget_exclude_tag_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        add_tags_rules = int(
            self.session.execute(
                select(func.count(Rule.id)).where(
                    Rule.user_id == self.user_id,
                    Rule.add_tags_json.is_not(None),
                )
            ).scalar_one()
            or 0
        )
        return {
            "transaction_links": transaction_links,
            "budget_exclude_rules": budget_exclude_rules,
            "add_tags_rules_scanned": add_tags_rules,
        }

    def merge(self, source_tag_id: int, target_tag_id: int) -> dict[str, int]:
        preview = self.merge_preview(source_tag_id, target_tag_id)
        source = self.session.get(Tag, source_tag_id)
        target = self.session.get(Tag, target_tag_id)
        if source is None or target is None:
            raise ValueError("Source or target tag not found")

        source_txn_ids = self.session.execute(
            select(transaction_tags.c.transaction_id).where(
                transaction_tags.c.tag_id == source.id
            )
        ).all()
        source_txn_id_values = [int(row.transaction_id) for row in source_txn_ids]

        existing_target_txn_ids = {
            int(row.transaction_id)
            for row in self.session.execute(
                select(transaction_tags.c.transaction_id).where(
                    transaction_tags.c.tag_id == target.id
                )
            )
        }

        inserted_links = 0
        for txn_id in source_txn_id_values:
            if txn_id in existing_target_txn_ids:
                continue
            self.session.execute(
                transaction_tags.insert().values(
                    transaction_id=txn_id,
                    tag_id=target.id,
                )
            )
            inserted_links += 1

        self._touch_tagged_transactions(source.id)
        self.session.execute(
            delete(transaction_tags).where(transaction_tags.c.tag_id == source.id)
        )

        rules_budget_updated = int(
            self.session.execute(
                update(Rule)
                .where(
                    Rule.user_id == self.user_id,
                    Rule.budget_exclude_tag_id == source.id,
                )
                .values(budget_exclude_tag_id=target.id)
            ).rowcount
            or 0
        )

        rules_add_tags_updated = 0
        rules = self.session.scalars(
            select(Rule).where(
                Rule.user_id == self.user_id,
                Rule.add_tags_json.is_not(None),
            )
        ).all()
        source_name_lower = source.name.lower()
        for rule in rules:
            try:
                tag_names = json.loads(rule.add_tags_json or "[]")
            except json.JSONDecodeError:
                continue
            if not isinstance(tag_names, list):
                continue
            next_tags: list[str] = []
            seen_lower: set[str] = set()
            changed = False
            for raw_name in tag_names:
                clean_name = str(raw_name).strip()
                if not clean_name:
                    continue
                name_to_use = (
                    target.name
                    if clean_name.lower() == source_name_lower
                    else clean_name
                )
                if name_to_use.lower() in seen_lower:
                    changed = True
                    continue
                seen_lower.add(name_to_use.lower())
                next_tags.append(name_to_use)
                if name_to_use != clean_name:
                    changed = True
            if changed:
                rule.add_tags_json = json.dumps(next_tags)
                rules_add_tags_updated += 1
        self._replace_in_tag_name_lists(source.name, target.name)

        if (
            source.auto_attach_start_date is not None
            and target.auto_attach_start_date is None
        ):
            target.auto_attach_start_date = source.auto_attach_start_date
            target.auto_attach_end_date = source.auto_attach_end_date
        source.auto_attach_start_date = None
        source.auto_attach_end_date = None
        source.archived_at = datetime.now(UTC)
        self.session.commit()
        return {
            "source_transaction_links": preview["transaction_links"],
            "inserted_target_links": inserted_links,
            "rules_budget_updated": rules_budget_updated,
            "rules_add_tags_updated": rules_add_tags_updated,
        }


class RuleService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_all(self) -> list[Rule]:
        stmt = (
            select(Rule)
            .options(
                joinedload(Rule.set_category),
                joinedload(Rule.budget_exclude_tag),
            )
            .where(Rule.user_id == self.user_id)
            .order_by(Rule.priority.asc(), Rule.id.asc())
        )
        return self.session.scalars(stmt).all()

    def get(self, rule_id: int) -> Rule:
        rule = self.session.get(Rule, rule_id)
        if not rule or rule.user_id != self.user_id:
            raise ValueError("Rule not found")
        return rule

    def create(self, data: RuleIn) -> Rule:
        category_id = data.set_category_id
        if category_id is not None:
            category = self.session.get(Category, category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if data.transaction_type and category.type != data.transaction_type:
                raise ValueError("Category type mismatch")

        budget_exclude_tag_id = data.budget_exclude_tag_id
        if budget_exclude_tag_id is not None:
            tag = self.session.get(Tag, budget_exclude_tag_id)
            if not tag or tag.user_id != self.user_id:
                raise ValueError("Tag not found")
        if data.match_type == RuleMatchType.regex:
            validate_regex(data.match_value.strip())

        rule = Rule(
            user_id=self.user_id,
            name=data.name.strip(),
            enabled=data.enabled,
            priority=data.priority,
            match_type=data.match_type,
            match_value=data.match_value.strip(),
            transaction_type=data.transaction_type,
            min_amount_cents=data.min_amount_cents,
            max_amount_cents=data.max_amount_cents,
            set_category_id=category_id,
            add_tags_json=json.dumps([t.strip() for t in data.add_tags if t.strip()]),
            budget_exclude_tag_id=budget_exclude_tag_id,
        )
        self.session.add(rule)
        self.session.commit()
        self.session.refresh(rule)
        log_event(
            logger,
            logging.INFO,
            "rule_created",
            rule_id=rule.id,
            name=rule.name,
            enabled=rule.enabled,
            priority=rule.priority,
        )
        return rule

    def update(self, rule_id: int, data: RuleIn) -> Rule:
        rule = self.get(rule_id)

        category_id = data.set_category_id
        if category_id is not None:
            category = self.session.get(Category, category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if data.transaction_type and category.type != data.transaction_type:
                raise ValueError("Category type mismatch")

        budget_exclude_tag_id = data.budget_exclude_tag_id
        if budget_exclude_tag_id is not None:
            tag = self.session.get(Tag, budget_exclude_tag_id)
            if not tag or tag.user_id != self.user_id:
                raise ValueError("Tag not found")
        if data.match_type == RuleMatchType.regex:
            validate_regex(data.match_value.strip())

        rule.name = data.name.strip()
        rule.enabled = data.enabled
        rule.priority = data.priority
        rule.match_type = data.match_type
        rule.match_value = data.match_value.strip()
        rule.transaction_type = data.transaction_type
        rule.min_amount_cents = data.min_amount_cents
        rule.max_amount_cents = data.max_amount_cents
        rule.set_category_id = category_id
        rule.add_tags_json = json.dumps([t.strip() for t in data.add_tags if t.strip()])
        rule.budget_exclude_tag_id = budget_exclude_tag_id

        self.session.commit()
        self.session.refresh(rule)
        log_event(
            logger,
            logging.INFO,
            "rule_updated",
            rule_id=rule.id,
            name=rule.name,
            enabled=rule.enabled,
            priority=rule.priority,
        )
        return rule

    def toggle(self, rule_id: int, enabled: bool) -> None:
        rule = self.get(rule_id)
        rule.enabled = enabled
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "rule_toggled",
            rule_id=rule.id,
            name=rule.name,
            enabled=enabled,
        )

    def delete(self, rule_id: int) -> None:
        rule = self.get(rule_id)
        rule_name = rule.name
        self.session.delete(rule)
        self.session.commit()
        log_event(logger, logging.INFO, "rule_deleted", rule_id=rule_id, name=rule_name)

    def apply_rules(
        self, txn: Transaction, *, regex_budget: RegexBudget | None = None
    ) -> dict[str, object]:
        """
        Apply enabled rules to a transaction (category + tags).
        Returns a lightweight summary for UI/debugging.
        Category rules only apply if the transaction currently has the "Uncategorized" category.
        Tag rules always apply.
        """
        stmt = (
            select(Rule)
            .options(joinedload(Rule.set_category), joinedload(Rule.budget_exclude_tag))
            .where(Rule.user_id == self.user_id, Rule.enabled.is_(True))
            .order_by(Rule.priority.asc(), Rule.id.asc())
        )
        rules = self.session.scalars(stmt).all()
        if not rules:
            return {"matched": 0, "applied": 0, "category_set": False}

        title = (txn.title or "").strip()
        title_lower = title.lower()

        applied = 0
        matched = 0
        category_set = False

        category_name = txn.category.name if txn.category else None
        if category_name is None and txn.category_id is not None:
            category_name = self.session.scalar(
                select(Category.name).where(
                    Category.id == txn.category_id,
                    Category.user_id == self.user_id,
                    Category.type == txn.type,
                )
            )

        can_change_category = (
            category_name is not None
            and category_name.lower() == CategoryService.UNCATEGORIZED_NAME.lower()
        )

        existing_tag_names = {t.name.lower() for t in (txn.tags or [])}

        def matches(rule: Rule) -> bool:
            if rule.transaction_type and rule.transaction_type != txn.type:
                return False
            if (
                rule.min_amount_cents is not None
                and txn.amount_cents < rule.min_amount_cents
            ):
                return False
            if (
                rule.max_amount_cents is not None
                and txn.amount_cents > rule.max_amount_cents
            ):
                return False

            needle = (rule.match_value or "").strip()
            if not needle:
                return False
            if rule.match_type == RuleMatchType.contains:
                return needle.lower() in title_lower
            if rule.match_type == RuleMatchType.equals:
                return title_lower == needle.lower()
            if rule.match_type == RuleMatchType.starts_with:
                return title_lower.startswith(needle.lower())
            if rule.match_type == RuleMatchType.regex:
                try:
                    return safe_regex_search(needle, title, budget=regex_budget)
                except RegexRejected:
                    return False
            return False

        tag_service = TagService(self.session, self.user_id)

        for rule in rules:
            if not matches(rule):
                continue
            matched += 1

            if can_change_category and rule.set_category_id and not category_set:
                cat = rule.set_category
                if (
                    cat
                    and cat.user_id == self.user_id
                    and cat.type == txn.type
                    and cat.archived_at is None
                ):
                    if txn.category_id != cat.id:
                        txn.category_id = cat.id
                        applied += 1
                    category_set = True

            add_names: list[str] = []
            if rule.add_tags_json:
                try:
                    add_names.extend(json.loads(rule.add_tags_json) or [])
                except json.JSONDecodeError:
                    add_names = []
            if rule.budget_exclude_tag:
                add_names.append(rule.budget_exclude_tag.name)

            for name in add_names:
                clean = str(name).strip()
                if not clean:
                    continue
                if clean.lower() in existing_tag_names:
                    continue
                tag = tag_service.get_or_create(clean)
                txn.tags.append(tag)
                existing_tag_names.add(clean.lower())
                applied += 1

        return {"matched": matched, "applied": applied, "category_set": category_set}


class CategoryService:
    UNCATEGORIZED_NAME = "Uncategorized"

    @classmethod
    def display_name(cls, name: str | None) -> str:
        if name is None or name.lower() == cls.UNCATEGORIZED_NAME.lower():
            return translate(cls.UNCATEGORIZED_NAME)
        return name

    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def get_or_create_uncategorized(self, txn_type: TransactionType) -> Category:
        category = self.session.scalar(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.type == txn_type,
                Category.archived_at.is_(None),
                func.lower(Category.name) == self.UNCATEGORIZED_NAME.lower(),
            )
        )
        if category:
            return category
        archived = self.session.scalar(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.type == txn_type,
                Category.archived_at.is_not(None),
                func.lower(Category.name) == self.UNCATEGORIZED_NAME.lower(),
            )
        )
        if archived:
            archived.archived_at = None
            self.session.flush()
            return archived
        category = Category(
            user_id=self.user_id,
            name=self.UNCATEGORIZED_NAME,
            type=txn_type,
            order=0,
        )
        self.session.add(category)
        self.session.flush()
        return category

    def list_all(self, include_archived: bool = False) -> list[Category]:
        stmt = (
            select(Category)
            .where(Category.user_id == self.user_id)
            .order_by(Category.type, Category.order, Category.name)
        )
        if not include_archived:
            stmt = stmt.where(Category.archived_at.is_(None))
        return self.session.scalars(stmt).all()

    def create(self, data: CategoryIn) -> Category:
        clean_name = data.name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be empty")
        existing = self.session.scalar(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.type == data.type,
                func.lower(Category.name) == clean_name.lower(),
            )
        )
        if existing:
            raise ValueError("Category with this name already exists")
        category = Category(
            user_id=self.user_id,
            name=clean_name,
            type=data.type,
            icon=data.icon,
            color=data.color,
            order=data.order,
        )
        self.session.add(category)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Category with this name already exists") from exc
        self.session.refresh(category)
        log_event(
            logger,
            logging.INFO,
            "category_created",
            category_id=category.id,
            name=category.name,
            category_type=category.type.value,
        )
        return category

    def rename(self, category_id: int, name: str) -> Category:
        category = self.session.get(Category, category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be empty")
        category.name = clean_name
        self.session.commit()
        return category

    def update(self, category_id: int, data: CategoryUpdateIn) -> Category:
        category = self.session.get(Category, category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        name = data.name.strip()
        uncategorized = self.UNCATEGORIZED_NAME.lower()
        if category.name.lower() == uncategorized and name.lower() != uncategorized:
            raise ValueError(
                "Uncategorized can't be renamed; transactions without a category use it"
            )
        if category.name.lower() != uncategorized and name.lower() == uncategorized:
            raise ValueError(
                "Uncategorized is reserved for transactions without a category"
            )
        existing = self.session.scalar(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.type == category.type,
                func.lower(Category.name) == name.lower(),
                Category.id != category.id,
            )
        )
        if existing:
            raise ValueError("Category with this name already exists")
        category.name = name
        category.icon = data.icon
        if data.color is not None:
            category.color = data.color
        category.order = data.order
        self.session.commit()
        self.session.refresh(category)
        log_event(
            logger,
            logging.INFO,
            "category_updated",
            category_id=category.id,
            name=category.name,
            category_type=category.type.value,
            icon=category.icon,
        )
        return category

    def archive(self, category_id: int) -> None:
        category = self.session.get(Category, category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        if category.name.lower() == self.UNCATEGORIZED_NAME.lower():
            raise ValueError(
                "Uncategorized can't be archived; transactions without a category use it"
            )
        category.archived_at = datetime.utcnow()
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "category_archived",
            category_id=category.id,
            name=category.name,
            category_type=category.type.value,
        )

    def restore(self, category_id: int) -> None:
        category = self.session.get(Category, category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        category.archived_at = None
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "category_restored",
            category_id=category.id,
            name=category.name,
            category_type=category.type.value,
        )

    def merge_preview(
        self, source_category_id: int, target_category_id: int
    ) -> dict[str, int]:
        source = self.session.get(Category, source_category_id)
        target = self.session.get(Category, target_category_id)
        if not source or source.user_id != self.user_id:
            raise ValueError("Source category not found")
        if not target or target.user_id != self.user_id:
            raise ValueError("Target category not found")
        if source.id == target.id:
            raise ValueError("Source and target categories must differ")
        if source.type != target.type:
            raise ValueError("Category type mismatch")
        if target.archived_at is not None:
            raise ValueError("Target category is archived")
        if source.name.lower() == self.UNCATEGORIZED_NAME.lower():
            raise ValueError(
                "Uncategorized can't be merged into another category; "
                "transactions without a category use it"
            )

        transactions_count = int(
            self.session.execute(
                select(func.count(Transaction.id)).where(
                    Transaction.user_id == self.user_id,
                    Transaction.category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        recurring_rules_count = int(
            self.session.execute(
                select(func.count(RecurringRule.id)).where(
                    RecurringRule.user_id == self.user_id,
                    RecurringRule.category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        rule_set_category_count = int(
            self.session.execute(
                select(func.count(Rule.id)).where(
                    Rule.user_id == self.user_id,
                    Rule.set_category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        budget_template_count = int(
            self.session.execute(
                select(func.count(BudgetTemplate.id)).where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        budget_override_count = int(
            self.session.execute(
                select(func.count(BudgetOverride.id)).where(
                    BudgetOverride.user_id == self.user_id,
                    BudgetOverride.category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        template_count = int(
            self.session.execute(
                select(func.count(TransactionTemplate.id)).where(
                    TransactionTemplate.user_id == self.user_id,
                    TransactionTemplate.category_id == source.id,
                )
            ).scalar_one()
            or 0
        )
        return {
            "transactions": transactions_count,
            "recurring_rules": recurring_rules_count,
            "rules_set_category": rule_set_category_count,
            "budget_templates": budget_template_count,
            "budget_overrides": budget_override_count,
            "templates": template_count,
        }

    def merge(self, source_category_id: int, target_category_id: int) -> dict[str, int]:
        preview = self.merge_preview(source_category_id, target_category_id)
        source = self.session.get(Category, source_category_id)
        target = self.session.get(Category, target_category_id)
        if source is None or target is None:
            raise ValueError("Source or target category not found")
        # A category has one budget per period, so merging two that both budget a
        # period would drop one of the amounts. Refuse and name the budgets instead.
        templates = {
            category.id: self.session.scalars(
                select(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.category_id == category.id,
                )
                .order_by(BudgetTemplate.starts_on)
            ).all()
            for category in (source, target)
        }
        overrides = {
            category.id: self.session.scalars(
                select(BudgetOverride)
                .where(
                    BudgetOverride.user_id == self.user_id,
                    BudgetOverride.category_id == category.id,
                )
                .order_by(BudgetOverride.year, BudgetOverride.month)
            ).all()
            for category in (source, target)
        }

        def template_label(category: Category, template: BudgetTemplate) -> str:
            return (
                f"{category.name} {template.frequency.value} budget from "
                f"{template.starts_on.isoformat()}"
            )

        def override_label(category: Category, override: BudgetOverride) -> str:
            return f"{category.name} budget for {override.year}-{override.month:02d}"

        conflicts: list[str] = []
        for source_template in templates[source.id]:
            for target_template in templates[target.id]:
                if source_template.frequency == target_template.frequency and (
                    source_template.starts_on == target_template.starts_on
                    or (
                        source_template.starts_on
                        <= (target_template.ends_on or date.max)
                        and target_template.starts_on
                        <= (source_template.ends_on or date.max)
                    )
                ):
                    conflicts.append(
                        f"{template_label(source, source_template)} and "
                        f"{template_label(target, target_template)}"
                    )
        for source_override in overrides[source.id]:
            for target_override in overrides[target.id]:
                if (source_override.year, source_override.month) == (
                    target_override.year,
                    target_override.month,
                ):
                    conflicts.append(
                        f"{override_label(source, source_override)} and "
                        f"{override_label(target, target_override)}"
                    )
        for override_category, override_rows, template_category in (
            (source, overrides[source.id], target),
            (target, overrides[target.id], source),
        ):
            for override in override_rows:
                month_first = date(override.year, override.month, 1)
                for template in templates[template_category.id]:
                    if (
                        template.frequency == BudgetFrequency.monthly
                        and template.starts_on <= month_first
                        and (
                            template.ends_on is None or template.ends_on >= month_first
                        )
                    ):
                        conflicts.append(
                            f"{override_label(override_category, override)} and "
                            f"{template_label(template_category, template)}"
                        )
        if conflicts:
            more = (
                translate(" and {count} more", count=len(conflicts) - 3)
                if len(conflicts) > 3
                else ""
            )
            raise ValueError(
                translate(
                    "Cannot merge: {value} and {value2} both have a budget for the same period ({value3}{more}). End or delete one of these budgets first.",
                    value=source.name,
                    value2=target.name,
                    value3="; ".join(conflicts[:3]),
                    more=more,
                )
            )

        updated_transactions = int(
            self.session.execute(
                update(Transaction)
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.category_id == source.id,
                )
                .values(category_id=target.id)
            ).rowcount
            or 0
        )
        # A suggestion rejected for the source stays rejected for the target.
        self.session.execute(
            update(Transaction)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.category_suggestion_dismissed_id == source.id,
            )
            .values(category_suggestion_dismissed_id=target.id)
        )
        updated_recurring_rules = int(
            self.session.execute(
                update(RecurringRule)
                .where(
                    RecurringRule.user_id == self.user_id,
                    RecurringRule.category_id == source.id,
                )
                .values(category_id=target.id)
            ).rowcount
            or 0
        )
        updated_rules = int(
            self.session.execute(
                update(Rule)
                .where(
                    Rule.user_id == self.user_id,
                    Rule.set_category_id == source.id,
                )
                .values(set_category_id=target.id)
            ).rowcount
            or 0
        )
        updated_budget_templates = int(
            self.session.execute(
                update(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.category_id == source.id,
                )
                .values(category_id=target.id)
            ).rowcount
            or 0
        )
        updated_budget_overrides = int(
            self.session.execute(
                update(BudgetOverride)
                .where(
                    BudgetOverride.user_id == self.user_id,
                    BudgetOverride.category_id == source.id,
                )
                .values(category_id=target.id)
            ).rowcount
            or 0
        )
        updated_templates = int(
            self.session.execute(
                update(TransactionTemplate)
                .where(
                    TransactionTemplate.user_id == self.user_id,
                    TransactionTemplate.category_id == source.id,
                )
                .values(category_id=target.id)
            ).rowcount
            or 0
        )
        self.session.execute(
            update(RuleLLMSuggestion)
            .where(
                RuleLLMSuggestion.user_id == self.user_id,
                RuleLLMSuggestion.status == "pending",
                RuleLLMSuggestion.set_category_id == source.id,
            )
            .values(set_category_id=target.id)
        )
        self.session.execute(
            update(TransactionLLMSuggestion)
            .where(
                TransactionLLMSuggestion.user_id == self.user_id,
                TransactionLLMSuggestion.status == "pending",
                TransactionLLMSuggestion.category_id == source.id,
            )
            .values(category_id=target.id)
        )

        source.archived_at = datetime.now(UTC)
        self.session.commit()
        return {
            "transactions": updated_transactions,
            "recurring_rules": updated_recurring_rules,
            "rules_set_category": updated_rules,
            "budget_templates": updated_budget_templates,
            "budget_overrides": updated_budget_overrides,
            "templates": updated_templates,
            "preview_transactions": preview["transactions"],
        }


class TransactionTemplateService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def _category_for_type(
        self, category_id: int, transaction_type: TransactionType
    ) -> Category:
        category = self.session.get(Category, category_id)
        if not category or category.user_id != self.user_id:
            raise ValueError("Category not found")
        if category.type != transaction_type:
            raise ValueError("Category type mismatch")
        return category

    def _normalized_tags(self, tags: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in tags:
            clean = raw.strip()
            if not clean:
                continue
            lowered = clean.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            out.append(clean)
        return out

    def _next_sort_order(self) -> int:
        current = self.session.execute(
            select(func.coalesce(func.max(TransactionTemplate.sort_order), -1)).where(
                TransactionTemplate.user_id == self.user_id
            )
        ).scalar_one()
        return int(current) + 1

    def get(self, template_id: int) -> TransactionTemplate:
        template = self.session.get(TransactionTemplate, template_id)
        if not template or template.user_id != self.user_id:
            raise ValueError("Template not found")
        return template

    def list_all(self) -> list[TransactionTemplate]:
        stmt = (
            select(TransactionTemplate)
            .options(joinedload(TransactionTemplate.category))
            .where(TransactionTemplate.user_id == self.user_id)
            .order_by(
                TransactionTemplate.sort_order.asc(), TransactionTemplate.id.asc()
            )
        )
        return self.session.scalars(stmt).all()

    def create(self, data: TransactionTemplateIn) -> TransactionTemplate:
        self._category_for_type(data.category_id, data.type)
        template = TransactionTemplate(
            user_id=self.user_id,
            name=data.name.strip(),
            type=data.type,
            category_id=data.category_id,
            default_amount_cents=data.default_amount_cents,
            title=(data.title.strip() if data.title and data.title.strip() else None),
            tags_json=json.dumps(self._normalized_tags(data.tags)),
            sort_order=self._next_sort_order(),
        )
        self.session.add(template)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Template name already exists") from exc
        self.session.refresh(template)
        log_event(
            logger,
            logging.INFO,
            "template_created",
            template_id=template.id,
            name=template.name,
            transaction_type=template.type.value,
        )
        return template

    def update(
        self, template_id: int, data: TransactionTemplateIn
    ) -> TransactionTemplate:
        template = self.get(template_id)
        self._category_for_type(data.category_id, data.type)
        template.name = data.name.strip()
        template.type = data.type
        template.category_id = data.category_id
        template.default_amount_cents = data.default_amount_cents
        template.title = (
            data.title.strip() if data.title and data.title.strip() else None
        )
        template.tags_json = json.dumps(self._normalized_tags(data.tags))
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("Template name already exists") from exc
        self.session.refresh(template)
        log_event(
            logger,
            logging.INFO,
            "template_updated",
            template_id=template.id,
            name=template.name,
            transaction_type=template.type.value,
        )
        return template

    def delete(self, template_id: int) -> None:
        template = self.get(template_id)
        template_name = template.name
        self.session.delete(template)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "template_deleted",
            template_id=template_id,
            name=template_name,
        )

    def reorder(self, data: TemplateReorderIn) -> None:
        templates = self.list_all()
        current_ids = [template.id for template in templates]
        if sorted(data.template_ids) != sorted(current_ids):
            raise ValueError("template_ids must include all templates exactly once")
        order_lookup = {
            template_id: idx for idx, template_id in enumerate(data.template_ids)
        }
        for template in templates:
            template.sort_order = order_lookup[template.id]
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "template_reordered",
            template_ids=data.template_ids,
        )


class DurablePurchaseService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def upsert(self, transaction_id: int, data: DurablePurchaseIn) -> DurablePurchase:
        transaction = self.session.get(Transaction, transaction_id)
        if not transaction or transaction.user_id != self.user_id:
            raise LookupError("Transaction not found")
        if transaction.deleted_at is not None:
            raise LookupError("Transaction not found")
        if transaction.type != TransactionType.expense:
            raise ValueError("Durable tracking requires an expense transaction")
        acquired_on = data.acquired_on or transaction.date
        if not MIN_LEDGER_DATE <= acquired_on <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "The acquired date must be between {value} and {value2}",
                    value=MIN_LEDGER_DATE.isoformat(),
                    value2=MAX_LEDGER_DATE.isoformat(),
                )
            )
        if data.ended_on is not None and data.ended_on < acquired_on:
            raise ValueError("End date must be on or after the acquired date")

        durable = self.session.scalar(
            select(DurablePurchase).where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
            )
        )
        if durable is None:
            durable = DurablePurchase(
                user_id=self.user_id,
                transaction_id=transaction_id,
                expected_lifespan_days=data.expected_lifespan_days,
                acquired_on=acquired_on,
                ended_on=data.ended_on,
            )
            self.session.add(durable)
        else:
            durable.expected_lifespan_days = data.expected_lifespan_days
            durable.acquired_on = acquired_on
            durable.ended_on = data.ended_on
        self.session.commit()
        self.session.refresh(durable)
        return durable

    def delete(self, transaction_id: int) -> None:
        durable = self.session.scalar(
            select(DurablePurchase).where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
            )
        )
        if durable is None:
            return
        self.session.delete(durable)
        self.session.commit()

    def for_transaction(self, transaction_id: int) -> DurablePurchase | None:
        return self.session.scalar(
            select(DurablePurchase)
            .join(Transaction, DurablePurchase.transaction_id == Transaction.id)
            .where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.transaction_id == transaction_id,
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )

    def list_computed(
        self,
        *,
        today: date | None = None,
        tag_ids: tuple[int, ...] = (),
        excluded_tag_ids: tuple[int, ...] = (),
    ) -> list[dict[str, object]]:
        current_day = today or local_today()
        stmt = (
            select(DurablePurchase)
            .options(
                joinedload(DurablePurchase.transaction).joinedload(Transaction.category)
            )
            .join(Transaction, DurablePurchase.transaction_id == Transaction.id)
            .where(
                DurablePurchase.user_id == self.user_id,
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )
        stmt = _apply_transaction_tag_scope(
            stmt, Transaction, tag_ids=list(tag_ids), excluded_tag_ids=excluded_tag_ids
        )
        rows = self.session.scalars(stmt).all()
        TransactionService(self.session, self.user_id).hydrate_reimbursement_totals(
            [row.transaction for row in rows]
        )

        items: list[dict[str, object]] = []
        for row in rows:
            transaction = row.transaction
            amount_cents = int(transaction.amount_cents)
            net_cents = int(transaction.net_amount_cents)
            lifespan_days = int(row.expected_lifespan_days)
            # Days owned stop at the end date, and by then the whole amount is spent.
            ended = row.ended_on is not None and row.ended_on <= current_day
            last_day = row.ended_on if ended else current_day
            days_owned = max(0, (last_day - row.acquired_on).days)
            active_days = min(days_owned, lifespan_days)
            # ast-grep-ignore: cents-true-division - a rate per day keeps its fraction
            cost_per_day_cents = net_cents / lifespan_days
            amortized_cents = (
                net_cents if ended else int(round(cost_per_day_cents * active_days))
            )
            remaining_cents = max(0, net_cents - amortized_cents)
            percent_amortized = (
                100.0 if ended else min(100.0, days_owned / lifespan_days * 100)
            )
            fully_amortized = ended or days_owned >= lifespan_days
            # Stored rows can have lifespans that reach past the last date.
            paid_for_itself_on = row.acquired_on + timedelta(
                days=min(lifespan_days, (date.max - row.acquired_on).days)
            )
            items.append(
                {
                    "id": row.id,
                    "transaction_id": row.transaction_id,
                    "expected_lifespan_days": lifespan_days,
                    "acquired_on": row.acquired_on.isoformat(),
                    "ended_on": row.ended_on.isoformat() if row.ended_on else None,
                    "ended": ended,
                    "days_owned": days_owned,
                    "cost_per_day_cents": cost_per_day_cents,
                    # ast-grep-ignore: cents-true-division - a rate per day keeps its fraction
                    "actual_cost_per_day_cents": net_cents / max(1, days_owned),
                    "amortized_cents": amortized_cents,
                    "remaining_cents": remaining_cents,
                    "percent_amortized": percent_amortized,
                    "fully_amortized": fully_amortized,
                    "paid_for_itself_on": paid_for_itself_on.isoformat(),
                    "original_amount_cents": amount_cents,
                    "net_amount_cents": net_cents,
                    "title": transaction.title,
                    "category": (
                        {
                            "id": transaction.category.id,
                            "name": transaction.category.name,
                            "type": transaction.category.type.value,
                            "icon": transaction.category.icon,
                            "color": transaction.category.color,
                        }
                        if transaction.category
                        else None
                    ),
                }
            )
        items.sort(
            key=lambda item: (
                float(item["cost_per_day_cents"]),
                -int(item["transaction_id"]),
            ),
            reverse=True,
        )
        return items


class TransactionConflict(ValueError):
    """The request conflicts with the stored state; the caller should reload."""


class TransactionService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def has_any(self) -> bool:
        stmt = select(func.count(Transaction.id)).where(
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
        )
        return (self.session.execute(stmt).scalar_one() or 0) > 0

    def create(
        self,
        data: TransactionIn,
        *,
        source: str = "user",
        commit: bool = True,
        # Rules and the category model may set the category and tags; False keeps
        # them exactly as given.
        auto_classify: bool = True,
    ) -> Transaction:
        if data.is_reimbursement and data.type != TransactionType.income:
            raise ValueError("Reimbursements must be income transactions")

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != data.type:
                raise ValueError("Category type mismatch")
            category_id = data.category_id
        else:
            category = CategoryService(
                self.session, self.user_id
            ).get_or_create_uncategorized(data.type)
            category_id = category.id

        is_reimbursement = (
            bool(data.is_reimbursement)
            if data.type == TransactionType.income
            else False
        )
        txn = Transaction(
            user_id=self.user_id,
            date=data.date,
            occurred_at=data.occurred_at,
            type=data.type,
            is_reimbursement=is_reimbursement,
            amount_cents=data.amount_cents,
            category_id=category_id,
            title=data.title,
            description=(
                data.description.strip()
                if data.description and data.description.strip()
                else None
            ),
            latitude=data.latitude,
            longitude=data.longitude,
        )
        if data.tags:
            txn.tags = TagService(self.session, self.user_id).resolve_typed(data.tags)

        self.session.add(txn)
        self.session.flush()
        self.session.refresh(txn, ["category", "tags"])
        rule_result = (
            RuleService(self.session, self.user_id).apply_rules(txn)
            if auto_classify
            else {"matched": 0, "applied": 0, "category_set": False}
        )
        self.session.flush()
        auto_categorized = (
            auto_classify
            and not rule_result["category_set"]
            and apply_prediction(self.session, txn)
        )
        self.session.flush()
        self._record_classification_event(
            transaction=txn,
            event_type="created",
            source="auto_category" if auto_categorized else source,
            before_category_id=None,
            after_category_id=txn.category_id,
            before_title=None,
            after_title=txn.title,
            before_tags_json="[]",
            after_tags_json=_tag_names_json(txn.tags),
        )
        recompute_monthly_rollup_for_date(self.session, self.user_id, data.date)
        period = Period("transaction", data.date, data.date)
        metrics = MetricsService(self.session, self.user_id)
        metrics._invalidate_period_cache(period)
        if commit:
            self.session.commit()
            self.session.refresh(txn)
        txn._rule_result = rule_result
        log_event(
            logger,
            logging.INFO,
            "transaction_created",
            transaction_id=txn.id,
            transaction_type=txn.type.value,
            amount_cents=txn.amount_cents,
            category_id=txn.category_id,
            rules_matched=rule_result["matched"],
            rules_applied=rule_result["applied"],
            is_reimbursement=txn.is_reimbursement,
        )
        return txn

    def _record_classification_event(
        self,
        *,
        transaction: Transaction,
        event_type: str,
        source: str,
        before_category_id: int | None,
        after_category_id: int | None,
        before_title: str | None,
        after_title: str | None,
        before_tags_json: str,
        after_tags_json: str,
    ) -> None:
        self.session.add(
            TransactionClassificationEvent(
                user_id=self.user_id,
                transaction_id=transaction.id,
                event_type=event_type,
                source=source,
                before_category_id=before_category_id,
                after_category_id=after_category_id,
                before_title=before_title,
                after_title=after_title,
                before_tags_json=before_tags_json,
                after_tags_json=after_tags_json,
            )
        )

    def get(self, transaction_id: int, *, include_deleted: bool = False) -> Transaction:
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.tags),
                joinedload(Transaction.attachments),
            )
            .where(
                Transaction.user_id == self.user_id, Transaction.id == transaction_id
            )
        )
        if not include_deleted:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        txn = self.session.scalar(stmt)
        if not txn:
            raise ValueError("Transaction not found")
        return txn

    def update(  # noqa: C901
        self,
        transaction_id: int,
        data: TransactionIn,
        *,
        source: str = "user",
    ) -> Transaction:
        txn = self.get(transaction_id, include_deleted=False)
        if (
            data.expected_updated_at is not None
            and data.expected_updated_at != txn.updated_at
        ):
            raise TransactionConflict(
                "This transaction was changed somewhere else. Check the current version and save again."
            )

        old_date = txn.date
        old_type = txn.type
        old_is_reimbursement = txn.is_reimbursement
        before_category_id = txn.category_id
        before_title = txn.title
        before_tags_json = _tag_names_json(txn.tags)

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != data.type:
                raise ValueError("Category type mismatch")
            category_id = data.category_id

        reimbursements = ReimbursementService(self.session, self.user_id)
        if old_type == TransactionType.expense and data.type == TransactionType.income:
            if reimbursements.reimbursed_total_for_expense(txn.id):
                raise ValueError(
                    "Cannot convert reimbursed expense to income; remove allocations first"
                )

        if old_type == TransactionType.income and data.type == TransactionType.expense:
            if reimbursements.allocated_total_for_reimbursement(txn.id):
                raise ValueError(
                    "Cannot convert reimbursement income to expense; remove allocations first"
                )

        if data.category_id is None:
            category = CategoryService(
                self.session, self.user_id
            ).get_or_create_uncategorized(data.type)
            category_id = category.id

        txn.date = data.date
        txn.occurred_at = data.occurred_at
        txn.type = data.type
        txn.amount_cents = data.amount_cents
        txn.category_id = category_id
        if category_id != before_category_id:
            txn.auto_category_confidence = None
        txn.title = data.title
        txn.description = (
            data.description.strip()
            if data.description and data.description.strip()
            else None
        )
        if "latitude" in data.model_fields_set or "longitude" in data.model_fields_set:
            txn.latitude = data.latitude
            txn.longitude = data.longitude
        if txn.type == TransactionType.income and data.is_reimbursement is not None:
            txn.is_reimbursement = bool(data.is_reimbursement)
        if txn.type == TransactionType.expense:
            txn.is_reimbursement = False
        if old_type == TransactionType.expense and txn.type != TransactionType.expense:
            self.session.execute(
                delete(DurablePurchase).where(
                    DurablePurchase.user_id == self.user_id,
                    DurablePurchase.transaction_id == txn.id,
                )
            )

        if data.tags is not None:
            txn.tags = TagService(self.session, self.user_id).resolve_typed(
                data.tags, attached=txn.tags
            )
        # Tag changes leave the transactions row alone, so stamp it here for the
        # expected_updated_at check.
        txn.updated_at = datetime.utcnow()

        self.session.flush()
        self.session.refresh(txn, ["category", "tags"])
        rule_result = RuleService(self.session, self.user_id).apply_rules(txn)
        self.session.flush()
        after_tags_json = _tag_names_json(txn.tags)
        if (
            before_category_id != txn.category_id
            or before_title != txn.title
            or before_tags_json != after_tags_json
        ):
            self._record_classification_event(
                transaction=txn,
                event_type="updated",
                source=source,
                before_category_id=before_category_id,
                after_category_id=txn.category_id,
                before_title=before_title,
                after_title=txn.title,
                before_tags_json=before_tags_json,
                after_tags_json=after_tags_json,
            )

        allocations_deleted_expense_dates: list[date] = []
        if (
            old_type == TransactionType.income
            and old_is_reimbursement
            and txn.type == TransactionType.income
            and not txn.is_reimbursement
        ):
            allocations_deleted_expense_dates = [
                row[0]
                for row in self.session.execute(
                    select(Transaction.date)
                    .join(
                        ReimbursementAllocation,
                        ReimbursementAllocation.expense_transaction_id
                        == Transaction.id,
                    )
                    .where(
                        ReimbursementAllocation.user_id == self.user_id,
                        ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                    )
                ).all()
            ]
            self.session.execute(
                delete(ReimbursementAllocation).where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                )
            )

        if txn.type == TransactionType.expense:
            reimbursed_total = reimbursements.reimbursed_total_for_expense(txn.id)
            if txn.amount_cents < reimbursed_total:
                raise ValueError("Expense amount cannot be less than reimbursed total")

        if txn.type == TransactionType.income and txn.is_reimbursement:
            allocated_total = reimbursements.allocated_total_for_reimbursement(txn.id)
            if txn.amount_cents < allocated_total:
                raise ValueError(
                    "Reimbursement amount cannot be less than allocated total"
                )

        # A type change can bring back allocations to a counterpart that was
        # trashed or edited meanwhile; they must still fit on the other side.
        if old_type != txn.type or old_is_reimbursement != txn.is_reimbursement:
            overrun = reimbursements.allocation_overrun([txn.id])
            if overrun:
                raise ValueError(overrun)

        self.session.flush()

        months_to_recompute: set[tuple[int, int]] = {
            (old_date.year, old_date.month),
            (txn.date.year, txn.date.month),
        }
        for d in allocations_deleted_expense_dates:
            months_to_recompute.add((d.year, d.month))
        for y, m in months_to_recompute:
            recompute_monthly_rollup(self.session, self.user_id, y, m)

        metrics = MetricsService(self.session, self.user_id)
        metrics._invalidate_period_cache(Period("transaction", old_date, old_date))
        metrics._invalidate_period_cache(Period("transaction", data.date, data.date))

        # Read before commit: a refresh afterwards can see a later save's version.
        saved_updated_at = txn.updated_at
        self.session.commit()
        self.session.refresh(txn)
        txn._rule_result = rule_result
        txn._saved_updated_at = saved_updated_at
        log_event(
            logger,
            logging.INFO,
            "transaction_updated",
            transaction_id=txn.id,
            transaction_type=txn.type.value,
            amount_cents=txn.amount_cents,
            category_id=txn.category_id,
            rules_matched=rule_result["matched"],
            rules_applied=rule_result["applied"],
            is_reimbursement=txn.is_reimbursement,
        )
        return txn

    def hydrate_reimbursement_totals(self, transactions: list[Transaction]) -> None:
        if not transactions:
            return
        expense_ids = [
            txn.id for txn in transactions if txn.type == TransactionType.expense
        ]
        reimbursed_by_expense = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses(expense_ids)
        for txn in transactions:
            gross = int(txn.amount_cents)
            setattr(txn, "gross_amount_cents", gross)
            if txn.type == TransactionType.expense:
                reimbursed = int(reimbursed_by_expense.get(txn.id, 0))
                setattr(txn, "reimbursed_total_cents", reimbursed)
                setattr(txn, "net_amount_cents", max(0, gross - reimbursed))
            else:
                setattr(txn, "reimbursed_total_cents", 0)
                setattr(txn, "net_amount_cents", gross)

    def list_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
        limit: int = 50,
        offset: int = 0,
        order_by_amount: bool = False,
    ) -> list[Transaction]:
        stmt = self._build_period_query(
            period,
            include_deleted=False,
            order_desc=True,
            order_by_amount=order_by_amount,
        )
        stmt = self._apply_filters(stmt, filters)
        stmt = stmt.offset(offset).limit(limit)
        transactions = self.session.scalars(stmt).unique().all()
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def all_for_period(
        self, period: Period, filters: Optional[TransactionFilters] = None
    ) -> list[Transaction]:
        filters = filters or TransactionFilters()
        stmt = self._build_period_query(
            period,
            include_deleted=False,
            order_desc=False,
        )
        stmt = self._apply_filters(stmt, filters)
        return self.session.scalars(stmt).unique().all()

    def list_deleted_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Transaction]:
        stmt = self._build_period_query(
            period,
            include_deleted=True,
            order_desc=True,
        )
        stmt = self._apply_filters(stmt, filters).offset(offset).limit(limit)
        transactions = self.session.scalars(stmt).unique().all()
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def recent(self, limit: int = 10) -> list[Transaction]:
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category), joinedload(Transaction.tags))
            .where(
                Transaction.user_id == self.user_id, Transaction.deleted_at.is_(None)
            )
            .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
            .limit(limit)
        )
        transactions = self.session.scalars(stmt).unique().all()
        self.hydrate_reimbursement_totals(transactions)
        return transactions

    def soft_delete(self, transaction_id: int, *, commit: bool = True) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.deleted_at is not None:
            return
        self._set_deleted_at([txn], datetime.utcnow(), commit=commit)

    def restore(self, transaction_id: int, *, commit: bool = True) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.deleted_at is None:
            return
        self._require_allocations_fit([txn])
        self._set_deleted_at([txn], None, commit=commit)

    # While a transaction is in Trash its allocations do not count, so the other
    # side may have been allocated or edited since. Restoring must not push any
    # transaction past its amount.
    def _require_allocations_fit(self, transactions: list[Transaction]) -> None:
        ids = [txn.id for txn in transactions]
        overrun = ReimbursementService(self.session, self.user_id).allocation_overrun(
            ids, restoring_ids=ids
        )
        if overrun:
            raise TransactionConflict(
                translate("Can't restore. {overrun}", overrun=overrun)
            )

    # Moves transactions to the trash (a time) or restores them (None),
    # recomputing each affected month once.
    def _set_deleted_at(
        self,
        transactions: list[Transaction],
        deleted_at: datetime | None,
        *,
        commit: bool,
    ) -> None:
        for txn in transactions:
            txn.deleted_at = deleted_at
        self.session.flush()
        months_to_recompute: set[tuple[int, int]] = set()
        for txn in transactions:
            months_to_recompute.add((txn.date.year, txn.date.month))
            if txn.type == TransactionType.income and txn.is_reimbursement:
                expense_dates = self.session.execute(
                    select(Transaction.date)
                    .join(
                        ReimbursementAllocation,
                        ReimbursementAllocation.expense_transaction_id
                        == Transaction.id,
                    )
                    .where(
                        ReimbursementAllocation.user_id == self.user_id,
                        ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                    )
                ).all()
                for row in expense_dates:
                    d = row[0]
                    months_to_recompute.add((d.year, d.month))
        for y, m in months_to_recompute:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        metrics = MetricsService(self.session, self.user_id)
        for txn in transactions:
            metrics._invalidate_period_cache(Period("transaction", txn.date, txn.date))
        if commit:
            self.session.commit()
        for txn in transactions:
            log_event(
                logger,
                logging.INFO,
                "transaction_restored"
                if deleted_at is None
                else "transaction_soft_deleted",
                transaction_id=txn.id,
                transaction_type=txn.type.value,
            )

    def permanent_delete(self, transaction_id: int) -> tuple[int, int]:
        deleted_transaction_id = self.session.execute(
            select(Transaction.id).where(
                Transaction.user_id == self.user_id,
                Transaction.id == transaction_id,
                Transaction.deleted_at.isnot(None),
            )
        ).scalar_one_or_none()
        if deleted_transaction_id is None:
            raise ValueError("Deleted transaction not found")
        return self._delete_deleted_transactions([deleted_transaction_id])

    def purge_deleted_before(self, cutoff_date: datetime) -> tuple[int, int]:
        transaction_ids = [
            int(row.id)
            for row in self.session.execute(
                select(Transaction.id).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                    Transaction.deleted_at < cutoff_date,
                )
            )
        ]
        if not transaction_ids:
            return 0, 0
        return self._delete_deleted_transactions(transaction_ids)

    def _delete_deleted_transactions(
        self, transaction_ids: list[int]
    ) -> tuple[int, int]:
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(transaction_ids)
            )
        )
        deleted_attachments = ReceiptAttachmentService(
            self.session, self.user_id
        ).purge_for_transaction_ids(transaction_ids)
        result = self.session.execute(
            delete(Transaction).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.isnot(None),
                Transaction.id.in_(transaction_ids),
            )
        )
        self.session.commit()
        return int(result.rowcount or 0), deleted_attachments

    def soft_delete_many(self, transaction_ids: list[int]) -> int:
        active = list(
            self.session.scalars(
                select(Transaction).where(
                    Transaction.user_id == self.user_id,
                    Transaction.id.in_(transaction_ids),
                    Transaction.deleted_at.is_(None),
                )
            )
        )
        if active:
            self._set_deleted_at(active, datetime.utcnow(), commit=True)
        return len(active)

    def restore_many(self, transaction_ids: list[int]) -> int:
        trashed = list(
            self.session.scalars(
                select(Transaction).where(
                    Transaction.user_id == self.user_id,
                    Transaction.id.in_(transaction_ids),
                    Transaction.deleted_at.isnot(None),
                )
            )
        )
        if trashed:
            self._require_allocations_fit(trashed)
            self._set_deleted_at(trashed, None, commit=True)
        return len(trashed)

    def permanent_delete_many(self, transaction_ids: list[int]) -> tuple[int, int]:
        trashed_ids = self.session.scalars(
            select(Transaction.id).where(
                Transaction.user_id == self.user_id,
                Transaction.id.in_(transaction_ids),
                Transaction.deleted_at.isnot(None),
            )
        ).all()
        if not trashed_ids:
            return 0, 0
        return self._delete_deleted_transactions(list(trashed_ids))

    def count_deleted(self) -> int:
        return int(
            self.session.scalar(
                select(func.count(Transaction.id)).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                )
            )
            or 0
        )

    def count_deleted_before(self, cutoff_date: datetime) -> int:
        return int(
            self.session.scalar(
                select(func.count(Transaction.id)).where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.isnot(None),
                    Transaction.deleted_at < cutoff_date,
                )
            )
            or 0
        )

    def deleted(self, limit: int = 200, offset: int = 0) -> list[Transaction]:
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.tags),
                joinedload(Transaction.attachments),
            )
            .where(
                Transaction.user_id == self.user_id, Transaction.deleted_at.isnot(None)
            )
            .order_by(Transaction.deleted_at.desc(), Transaction.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return self.session.scalars(stmt).unique().all()

    def _build_period_query(
        self,
        period: Period,
        *,
        include_deleted: bool,
        order_desc: bool,
        order_by_amount: bool = False,
    ):
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                selectinload(Transaction.tags),
                selectinload(Transaction.attachments),
            )
            .where(Transaction.user_id == self.user_id)
        )
        if include_deleted:
            stmt = stmt.where(Transaction.deleted_at.isnot(None))
        else:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        if order_by_amount:
            stmt = stmt.order_by(Transaction.amount_cents.desc(), Transaction.id.desc())
        elif order_desc:
            stmt = stmt.order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        else:
            stmt = stmt.order_by(Transaction.occurred_at.asc(), Transaction.id.asc())
        if period.slug == "all":
            stmt = stmt.where(Transaction.date >= period.start)
        else:
            stmt = stmt.where(Transaction.date.between(period.start, period.end))
        return stmt

    def _apply_filters(self, stmt, filters: TransactionFilters):
        if filters.type:
            stmt = stmt.where(Transaction.type == filters.type)
        if filters.category_id:
            stmt = stmt.where(Transaction.category_id == filters.category_id)
        if filters.matched_category_ids is not None:
            if not filters.matched_category_ids:
                return stmt.where(false())
            stmt = stmt.where(Transaction.category_id.in_(filters.matched_category_ids))
        stmt = _apply_transaction_tag_scope(
            stmt,
            Transaction,
            tag_ids=list(filters.included_tag_ids),
            excluded_tag_ids=filters.excluded_tag_ids,
        )
        if filters.query:
            query = " ".join(filters.query.casefold().split())
            if query:
                stmt = stmt.where(
                    func.expenses_fuzzy_text_match(
                        query,
                        Transaction.title,
                        Transaction.description,
                    )
                    == 1
                )
        return stmt

    def count_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
    ) -> int:
        stmt = select(func.count(Transaction.id)).where(
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
        )
        if period.slug == "all":
            stmt = stmt.where(Transaction.date >= period.start)
        else:
            stmt = stmt.where(Transaction.date.between(period.start, period.end))
        stmt = self._apply_filters(stmt, filters)
        return int(self.session.execute(stmt).scalar_one() or 0)

    def summary_for_period(
        self,
        period: Period,
        filters: TransactionFilters,
    ) -> dict[str, int]:
        period_condition = (
            Transaction.date >= period.start
            if period.slug == "all"
            else Transaction.date.between(period.start, period.end)
        )
        ReimbursementTxn = aliased(Transaction)
        reimbursed_by_expense = (
            select(
                ReimbursementAllocation.expense_transaction_id.label("expense_id"),
                func.sum(ReimbursementAllocation.amount_cents).label(
                    "reimbursed_cents"
                ),
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ReimbursementAllocation.expense_transaction_id)
            .subquery()
        )
        summary_stmt = (
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(
                                    Transaction.type == TransactionType.income,
                                    Transaction.is_reimbursement.is_(False),
                                ),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income_cents"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("expense_gross_cents"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                func.coalesce(
                                    reimbursed_by_expense.c.reimbursed_cents, 0
                                ),
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("reimbursed_cents"),
                func.count(Transaction.id).label("count"),
            )
            .outerjoin(
                reimbursed_by_expense,
                reimbursed_by_expense.c.expense_id == Transaction.id,
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                period_condition,
            )
        )
        summary_stmt = self._apply_filters(summary_stmt, filters)
        summary = self.session.execute(summary_stmt).one()
        income = int(summary.income_cents or 0)
        expense_gross = int(summary.expense_gross_cents or 0)
        reimbursed = int(summary.reimbursed_cents or 0)
        expenses = max(0, expense_gross - reimbursed)
        return {
            "income_cents": income,
            "expense_cents": expenses,
            "net_cents": income - expenses,
            "count": int(summary.count or 0),
        }


class ReimbursementService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def set_reimbursement(
        self, transaction_id: int, is_reimbursement: bool, *, commit: bool = True
    ) -> None:
        txn = self.session.get(Transaction, transaction_id)
        if not txn or txn.user_id != self.user_id:
            raise ValueError("Transaction not found")
        if txn.type != TransactionType.income:
            raise ValueError("Only income transactions can be reimbursements")
        if txn.is_reimbursement == is_reimbursement:
            return

        affected_expense_months: set[tuple[int, int]] = set()
        if not is_reimbursement:
            expense_dates = self.session.execute(
                select(Transaction.date)
                .join(
                    ReimbursementAllocation,
                    ReimbursementAllocation.expense_transaction_id == Transaction.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                )
            ).all()
            for row in expense_dates:
                d = row[0]
                affected_expense_months.add((d.year, d.month))
            self.session.execute(
                delete(ReimbursementAllocation).where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id == txn.id,
                )
            )

        txn.is_reimbursement = is_reimbursement
        self.session.flush()

        recompute_monthly_rollup_for_date(self.session, self.user_id, txn.date)
        for y, m in affected_expense_months:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        if commit:
            self.session.commit()

    def allocated_total_for_reimbursement(
        self, reimbursement_transaction_id: int
    ) -> int:
        expense = aliased(Transaction)
        return int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    expense,
                    ReimbursementAllocation.expense_transaction_id == expense.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    expense.user_id == self.user_id,
                    expense.deleted_at.is_(None),
                    expense.type == TransactionType.expense,
                )
            ).scalar_one()
            or 0
        )

    def reimbursed_total_for_expense(self, expense_transaction_id: int) -> int:
        active_reimb = aliased(Transaction)
        return int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    active_reimb,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == active_reimb.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id
                    == expense_transaction_id,
                    active_reimb.deleted_at.is_(None),
                    active_reimb.type == TransactionType.income,
                    active_reimb.is_reimbursement.is_(True),
                )
            ).scalar_one()
            or 0
        )

    def allocation_overrun(
        self, transaction_ids: list[int], *, restoring_ids: list[int] | None = None
    ) -> str | None:
        """Names the first transaction next to these whose allocations exceed it.

        An allocation counts, as in the rollups, when both sides are live (or
        about to be restored), the expense is an expense and the reimbursement
        a reimbursement income.
        """
        restoring = restoring_ids or []
        expense = aliased(Transaction)
        reimbursement = aliased(Transaction)
        reimbursement_id = ReimbursementAllocation.reimbursement_transaction_id
        expense_id = ReimbursementAllocation.expense_transaction_id
        counting = (
            select(reimbursement_id, expense_id, ReimbursementAllocation.amount_cents)
            .join(expense, expense_id == expense.id)
            .join(reimbursement, reimbursement_id == reimbursement.id)
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                or_(expense.deleted_at.is_(None), expense.id.in_(restoring)),
                expense.type == TransactionType.expense,
                or_(
                    reimbursement.deleted_at.is_(None),
                    reimbursement.id.in_(restoring),
                ),
                reimbursement.type == TransactionType.income,
                reimbursement.is_reimbursement.is_(True),
            )
        )
        touched = self.session.execute(
            counting.where(
                or_(
                    reimbursement_id.in_(transaction_ids),
                    expense_id.in_(transaction_ids),
                )
            )
        ).all()
        reimbursement_ids = {row[0] for row in touched}
        expense_ids = {row[1] for row in touched}
        allocated = dict.fromkeys(reimbursement_ids, 0)
        reimbursed = dict.fromkeys(expense_ids, 0)
        for r_id, e_id, cents in self.session.execute(
            counting.where(
                or_(
                    reimbursement_id.in_(reimbursement_ids),
                    expense_id.in_(expense_ids),
                )
            )
        ):
            if r_id in allocated:
                allocated[r_id] += cents
            if e_id in reimbursed:
                reimbursed[e_id] += cents

        def eur(cents: int) -> str:
            return f"{cents // 100},{cents % 100:02d} €"

        for r_id in sorted(allocated):
            txn = self.session.get(Transaction, r_id)
            assert txn is not None
            if allocated[r_id] > txn.amount_cents:
                return translate(
                    'The reimbursement "{title}" from {date} would have {allocated} allocated but is only {amount}. Remove some of its allocations first.',
                    title=txn.title,
                    date=txn.date.isoformat(),
                    allocated=eur(allocated[r_id]),
                    amount=eur(txn.amount_cents),
                )
        for e_id in sorted(reimbursed):
            txn = self.session.get(Transaction, e_id)
            assert txn is not None
            if reimbursed[e_id] > txn.amount_cents:
                return translate(
                    'The expense "{title}" from {date} would be reimbursed {reimbursed} but is only {amount}. Remove some of its reimbursements or raise its amount first.',
                    title=txn.title,
                    date=txn.date.isoformat(),
                    reimbursed=eur(reimbursed[e_id]),
                    amount=eur(txn.amount_cents),
                )
        return None

    def reimbursed_totals_for_expenses(
        self, expense_transaction_ids: list[int]
    ) -> dict[int, int]:
        if not expense_transaction_ids:
            return {}

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        rows = self.session.execute(
            select(
                ReimbursementAllocation.expense_transaction_id.label("expense_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "total"
                ),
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
                ReimbursementAllocation.expense_transaction_id.in_(
                    expense_transaction_ids
                ),
                ExpenseTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ReimbursementAllocation.expense_transaction_id)
        ).all()
        return {int(r.expense_id): int(r.total or 0) for r in rows}

    def allocations_for_reimbursement(
        self, reimbursement_transaction_id: int, *, limit: int | None = None
    ) -> list[ReimbursementAllocation]:
        expense = aliased(Transaction)
        stmt = (
            select(ReimbursementAllocation)
            .join(expense, ReimbursementAllocation.expense_transaction_id == expense.id)
            .options(
                joinedload(ReimbursementAllocation.expense_transaction).joinedload(
                    Transaction.category
                )
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.reimbursement_transaction_id
                == reimbursement_transaction_id,
            )
            .order_by(expense.date.desc(), expense.id.desc())
            .limit(limit)
        )
        return self.session.scalars(stmt).all()

    def allocations_for_expense(
        self, expense_transaction_id: int, *, limit: int | None = None
    ) -> list[ReimbursementAllocation]:
        reimb = aliased(Transaction)
        stmt = (
            select(ReimbursementAllocation)
            .join(
                reimb, ReimbursementAllocation.reimbursement_transaction_id == reimb.id
            )
            .options(
                joinedload(
                    ReimbursementAllocation.reimbursement_transaction
                ).joinedload(Transaction.category)
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.expense_transaction_id
                == expense_transaction_id,
            )
            .order_by(reimb.date.desc(), reimb.id.desc())
            .limit(limit)
        )
        return self.session.scalars(stmt).all()

    def upsert_allocation(
        self,
        reimbursement_transaction_id: int,
        expense_transaction_id: int,
        amount_cents: int,
        *,
        commit: bool = True,
    ) -> ReimbursementAllocation:
        if amount_cents <= 0:
            raise ValueError("Allocation amount must be positive")
        reimbursement = self.session.get(Transaction, reimbursement_transaction_id)
        if not reimbursement or reimbursement.user_id != self.user_id:
            raise ValueError("Reimbursement transaction not found")
        if reimbursement.deleted_at is not None:
            raise ValueError("Reimbursement transaction is deleted")
        if (
            reimbursement.type != TransactionType.income
            or not reimbursement.is_reimbursement
        ):
            raise ValueError("Transaction is not marked as a reimbursement")

        expense = self.session.get(Transaction, expense_transaction_id)
        if not expense or expense.user_id != self.user_id:
            raise ValueError("Expense transaction not found")
        if expense.deleted_at is not None:
            raise ValueError("Expense transaction is deleted")
        if expense.type != TransactionType.expense:
            raise ValueError("Allocations can only target expense transactions")

        existing = self.session.scalar(
            select(ReimbursementAllocation).where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementAllocation.reimbursement_transaction_id
                == reimbursement_transaction_id,
                ReimbursementAllocation.expense_transaction_id
                == expense_transaction_id,
            )
        )

        allocated_other = int(
            self.session.execute(
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
                .join(
                    Transaction,
                    ReimbursementAllocation.expense_transaction_id == Transaction.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    ReimbursementAllocation.expense_transaction_id
                    != expense_transaction_id,
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                )
            ).scalar_one()
            or 0
        )
        if allocated_other + amount_cents > reimbursement.amount_cents:
            raise ValueError("Allocation exceeds reimbursement amount")

        # This reimbursement is live, so its own allocation is in the total.
        reimbursed_other = self.reimbursed_total_for_expense(expense_transaction_id) - (
            existing.amount_cents if existing else 0
        )
        if reimbursed_other + amount_cents > expense.amount_cents:
            raise ValueError("Allocation exceeds expense amount")

        if existing:
            existing.amount_cents = amount_cents
            allocation = existing
        else:
            allocation = ReimbursementAllocation(
                user_id=self.user_id,
                reimbursement_transaction_id=reimbursement_transaction_id,
                expense_transaction_id=expense_transaction_id,
                amount_cents=amount_cents,
            )
            self.session.add(allocation)

        self.session.flush()
        recompute_monthly_rollup_for_date(self.session, self.user_id, expense.date)
        if commit:
            self.session.commit()
            self.session.refresh(allocation)
        return allocation

    def delete_allocation(self, allocation_id: int) -> None:
        allocation = self.session.get(ReimbursementAllocation, allocation_id)
        if not allocation or allocation.user_id != self.user_id:
            raise ValueError("Allocation not found")
        expense = self.session.get(Transaction, allocation.expense_transaction_id)
        expense_date = expense.date if expense else None
        self.session.delete(allocation)
        self.session.flush()
        if expense_date:
            recompute_monthly_rollup_for_date(self.session, self.user_id, expense_date)
        self.session.commit()

    def search_expenses_for_reimbursement(
        self, reimbursement_transaction_id: int, *, query: str, limit: int = 25
    ) -> list[dict[str, object]]:
        reimbursement = self.session.get(Transaction, reimbursement_transaction_id)
        if not reimbursement or reimbursement.user_id != self.user_id:
            raise ValueError("Reimbursement transaction not found")
        if reimbursement.deleted_at is not None:
            raise ValueError("Reimbursement transaction is deleted")
        if (
            reimbursement.type != TransactionType.income
            or not reimbursement.is_reimbursement
        ):
            raise ValueError("Transaction is not marked as a reimbursement")

        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )
        query_clean = query.strip().lower()
        if query_clean:
            like = f"%{query_clean}%"
            matches = [
                func.lower(func.coalesce(Transaction.title, "")).like(like),
                func.lower(Category.name).like(like),
            ]
            if query_clean in CategoryService.display_name(None).lower():
                matches.append(
                    func.lower(Category.name)
                    == CategoryService.UNCATEGORIZED_NAME.lower()
                )
            stmt = stmt.join(Category, Category.id == Transaction.category_id).where(
                or_(*matches)
            )
        stmt = stmt.order_by(Transaction.date.desc(), Transaction.id.desc()).limit(
            limit
        )
        expenses = self.session.scalars(stmt).all()
        if not expenses:
            return []

        expense_ids = [e.id for e in expenses]

        active_reimb = aliased(Transaction)
        reimbursed_totals = {
            int(r.expense_transaction_id): int(r.total or 0)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.expense_transaction_id,
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
                )
                .join(
                    active_reimb,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == active_reimb.id,
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id.in_(expense_ids),
                    active_reimb.deleted_at.is_(None),
                    active_reimb.type == TransactionType.income,
                    active_reimb.is_reimbursement.is_(True),
                )
                .group_by(ReimbursementAllocation.expense_transaction_id)
            )
        }

        allocated_to_this = {
            int(r.expense_transaction_id): int(r.total or 0)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.expense_transaction_id,
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
                )
                .where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.reimbursement_transaction_id
                    == reimbursement_transaction_id,
                    ReimbursementAllocation.expense_transaction_id.in_(expense_ids),
                )
                .group_by(ReimbursementAllocation.expense_transaction_id)
            )
        }

        remaining_reimbursement = max(
            0,
            reimbursement.amount_cents
            - self.allocated_total_for_reimbursement(reimbursement_transaction_id),
        )

        results: list[dict[str, object]] = []
        for expense in expenses:
            reimbursed_total = int(reimbursed_totals.get(expense.id, 0))
            remaining_unreimbursed = max(0, expense.amount_cents - reimbursed_total)
            suggested = min(remaining_reimbursement, remaining_unreimbursed)
            results.append(
                {
                    "expense": expense,
                    "reimbursed_total_cents": reimbursed_total,
                    "remaining_unreimbursed_cents": remaining_unreimbursed,
                    "allocated_to_this_cents": int(
                        allocated_to_this.get(expense.id, 0)
                    ),
                    "suggested_amount_cents": suggested,
                }
            )
        return results

    def open_reimbursements_for_expense(
        self, expense_transaction_id: int, *, limit: int = 10
    ) -> dict[str, object]:
        """Reimbursements with money left to allocate, newest first, for one expense."""
        expense = self.session.get(Transaction, expense_transaction_id)
        if not expense or expense.user_id != self.user_id:
            raise ValueError("Expense transaction not found")
        if expense.deleted_at is not None:
            raise ValueError("Expense transaction is deleted")
        if expense.type != TransactionType.expense:
            raise ValueError("Allocations can only target expense transactions")

        active_expense = aliased(Transaction)
        allocated = (
            select(
                ReimbursementAllocation.reimbursement_transaction_id,
                func.sum(ReimbursementAllocation.amount_cents).label("total"),
            )
            .join(
                active_expense,
                ReimbursementAllocation.expense_transaction_id == active_expense.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                active_expense.user_id == self.user_id,
                active_expense.deleted_at.is_(None),
                active_expense.type == TransactionType.expense,
            )
            .group_by(ReimbursementAllocation.reimbursement_transaction_id)
            .subquery()
        )
        remaining = Transaction.amount_cents - func.coalesce(allocated.c.total, 0)
        rows = self.session.execute(
            select(Transaction, remaining)
            .options(joinedload(Transaction.category))
            .outerjoin(
                allocated, allocated.c.reimbursement_transaction_id == Transaction.id
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(True),
                remaining > 0,
            )
            .order_by(Transaction.date.desc(), Transaction.id.desc())
            .limit(limit)
        ).all()

        allocated_to_this = {
            int(r.reimbursement_transaction_id): int(r.amount_cents)
            for r in self.session.execute(
                select(
                    ReimbursementAllocation.reimbursement_transaction_id,
                    ReimbursementAllocation.amount_cents,
                ).where(
                    ReimbursementAllocation.user_id == self.user_id,
                    ReimbursementAllocation.expense_transaction_id == expense.id,
                    ReimbursementAllocation.reimbursement_transaction_id.in_(
                        [reimbursement.id for reimbursement, _ in rows]
                    ),
                )
            )
        }
        remaining_unreimbursed = max(
            0, expense.amount_cents - self.reimbursed_total_for_expense(expense.id)
        )
        return {
            "remaining_unreimbursed_cents": remaining_unreimbursed,
            "results": [
                {
                    "reimbursement": reimbursement,
                    "remaining_to_allocate_cents": int(remaining_to_allocate),
                    "allocated_to_this_cents": allocated_to_this.get(
                        reimbursement.id, 0
                    ),
                    "suggested_amount_cents": min(
                        int(remaining_to_allocate), remaining_unreimbursed
                    ),
                }
                for reimbursement, remaining_to_allocate in rows
            ],
        }


class ReceiptAttachmentService:
    ALLOWED_MIME_TYPES: ClassVar[set[str]] = {
        "application/pdf",
        "image/jpeg",
        "image/png",
        "image/webp",
    }
    THUMBNAILABLE_MIME_TYPES: ClassVar[set[str]] = {
        "image/jpeg",
        "image/png",
        "image/webp",
    }
    THUMBNAIL_MAX_EDGE = 1024
    MAX_ATTACHMENTS_PER_TRANSACTION = 5

    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def _receipts_dir(self) -> Path:
        settings = get_settings()
        settings.receipts_dir.mkdir(parents=True, exist_ok=True)
        return settings.receipts_dir

    def path_for_storage_key(self, storage_key: str) -> Path:
        base = self._receipts_dir()
        resolved = (base / storage_key).resolve()
        if base not in resolved.parents and resolved != base:
            raise ValueError("Invalid storage key")
        return resolved

    def list_for_transaction(self, transaction_id: int) -> list[ReceiptAttachment]:
        stmt = (
            select(ReceiptAttachment)
            .where(
                ReceiptAttachment.user_id == self.user_id,
                ReceiptAttachment.transaction_id == transaction_id,
            )
            .order_by(ReceiptAttachment.created_at.desc(), ReceiptAttachment.id.desc())
        )
        return self.session.scalars(stmt).all()

    def count_for_transaction(self, transaction_id: int) -> int:
        return int(
            self.session.execute(
                select(func.count(ReceiptAttachment.id)).where(
                    ReceiptAttachment.user_id == self.user_id,
                    ReceiptAttachment.transaction_id == transaction_id,
                )
            ).scalar_one()
            or 0
        )

    def generate_storage_key(self, transaction_id: int, original_filename: str) -> str:
        suffix = Path(original_filename).suffix.lower()
        if not suffix:
            suffix = ".bin"
        return f"txn_{transaction_id}/{uuid4().hex}{suffix}"

    def create_metadata(
        self,
        *,
        transaction_id: int,
        storage_key: str,
        original_filename: str,
        mime_type: str,
        size_bytes: int,
        sha256_hex: str,
        replaces: ReceiptAttachment | None = None,
        items_status: Literal["reading"] | None = None,
    ) -> ReceiptAttachment:
        attachment = ReceiptAttachment(
            user_id=self.user_id,
            transaction_id=transaction_id,
            storage_key=storage_key,
            original_filename=original_filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            sha256_hex=sha256_hex,
            items_status=items_status,
        )
        self.session.add(attachment)
        # A replacement swaps the two rows in one commit; its files go once that lands.
        replaced_files: list[Path] = []
        if replaces is not None:
            replaced_id = replaces.id
            replaced_files = [
                self.path_for_storage_key(replaces.storage_key),
                self.thumbnail_path_for(replaces),
                *self._stale_thumbnails(replaces),
            ]
            self.session.delete(replaces)
        try:
            self.session.commit()
        except Exception:
            # Without its row the new file would be orphaned.
            self.path_for_storage_key(storage_key).unlink(missing_ok=True)
            raise
        self.session.refresh(attachment)
        for path in replaced_files:
            path.unlink(missing_ok=True)
        if replaces is not None:
            log_event(
                logger,
                logging.INFO,
                "attachment_deleted",
                attachment_id=replaced_id,
                transaction_id=attachment.transaction_id,
            )
        log_event(
            logger,
            logging.INFO,
            "attachment_created",
            attachment_id=attachment.id,
            transaction_id=attachment.transaction_id,
            filename=attachment.original_filename,
            mime_type=attachment.mime_type,
            size_bytes=attachment.size_bytes,
            sha256_hex=attachment.sha256_hex,
        )
        return attachment

    def get(self, attachment_id: int) -> ReceiptAttachment:
        attachment = self.session.get(ReceiptAttachment, attachment_id)
        if not attachment or attachment.user_id != self.user_id:
            raise ValueError("Attachment not found")
        return attachment

    def thumbnail_path_for(self, attachment: ReceiptAttachment) -> Path:
        # Ids can be reused after a delete; the file hash ties a thumbnail to its image.
        name = f"{attachment.id}-{attachment.sha256_hex}.webp"
        return self._receipts_dir() / ".thumbnails" / name

    # Thumbnails of earlier attachments with this id: left by a write that
    # raced a delete, or named by id alone before the hash was added.
    def _stale_thumbnails(self, attachment: ReceiptAttachment) -> list[Path]:
        current = self.thumbnail_path_for(attachment)
        directory = current.parent
        return [
            path
            for path in [
                directory / f"{attachment.id}.webp",
                *directory.glob(f"{attachment.id}-*.webp"),
            ]
            if path != current
        ]

    def ensure_thumbnail(self, attachment: ReceiptAttachment) -> Optional[Path]:
        if attachment.mime_type not in self.THUMBNAILABLE_MIME_TYPES:
            return None
        thumb_path = self.thumbnail_path_for(attachment)
        if thumb_path.exists():
            return thumb_path
        for stale in self._stale_thumbnails(attachment):
            stale.unlink(missing_ok=True)
        source_path = self.path_for_storage_key(attachment.storage_key)
        if not source_path.exists():
            return None

        from PIL import Image, ImageOps, UnidentifiedImageError

        settings = get_settings()
        edge = self.THUMBNAIL_MAX_EDGE
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        # Written aside first, so a request during the encode never serves half a file.
        partial_path = thumb_path.with_name(f"{thumb_path.name}.{uuid4().hex}.partial")
        try:
            with Image.open(source_path) as image:
                pixels = image.width * image.height
                image.draft("RGB", (edge, edge))
                # Baseline JPEGs decode at the reduced draft size. Progressive
                # JPEGs still buffer every source pixel while decoding.
                if not image.info.get("progressive"):
                    pixels = image.width * image.height
                if pixels > settings.receipt_thumbnail_max_pixels:
                    raise ValueError("Attachment image is too large")
                # Phone cameras store photos sideways with an EXIF turn.
                rgb = ImageOps.exif_transpose(image).convert("RGB")
                rgb.thumbnail((edge, edge))
                rgb.save(partial_path, format="WEBP", quality=80, method=4)
            partial_path.replace(thumb_path)
        except Image.DecompressionBombError as exc:
            raise ValueError("Attachment image is too large") from exc
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("Attachment image cannot be thumbnailed") from exc
        finally:
            partial_path.unlink(missing_ok=True)
        return thumb_path

    def delete(self, attachment_id: int) -> None:
        attachment = self.get(attachment_id)
        filename = attachment.original_filename
        transaction_id = attachment.transaction_id
        path = self.path_for_storage_key(attachment.storage_key)
        if path.exists():
            path.unlink()
        for thumb_path in [
            self.thumbnail_path_for(attachment),
            *self._stale_thumbnails(attachment),
        ]:
            thumb_path.unlink(missing_ok=True)
        self.session.delete(attachment)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "attachment_deleted",
            attachment_id=attachment_id,
            transaction_id=transaction_id,
            filename=filename,
        )

    def purge_for_transaction_ids(self, transaction_ids: list[int]) -> int:
        if not transaction_ids:
            return 0
        attachments = self.session.scalars(
            select(ReceiptAttachment).where(
                ReceiptAttachment.user_id == self.user_id,
                ReceiptAttachment.transaction_id.in_(transaction_ids),
            )
        ).all()
        for attachment in attachments:
            path = self.path_for_storage_key(attachment.storage_key)
            if path.exists():
                path.unlink()
            self.session.delete(attachment)
        # One directory pass for the batch: "<id>.webp" and "<id>-<hash>.webp".
        purged_ids = {str(attachment.id) for attachment in attachments}
        if purged_ids:
            for thumb_path in (self._receipts_dir() / ".thumbnails").glob("*.webp"):
                if thumb_path.stem.split("-", 1)[0] in purged_ids:
                    thumb_path.unlink(missing_ok=True)
        return len(attachments)


class IngestCategoryNotFound(ValueError):
    pass


class IngestCategoryAmbiguous(ValueError):
    pass


@dataclass(slots=True)
class IngestExpenseResult:
    transaction: Transaction
    location_status: Literal["not_provided", "stored", "ignored_partial"]


class IngestService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def ingest_expense(self, data: IngestTransactionIn) -> IngestExpenseResult:
        now_local = (
            datetime.now(ZoneInfo(get_settings().timezone))
            .replace(tzinfo=None)
            .replace(second=0, microsecond=0)
        )
        txn_date = data.date or now_local.date()
        # Like the other paths that only know a date: noon on that day.
        occurred_at = (
            now_local
            if txn_date == now_local.date()
            else datetime.combine(txn_date, time(12, 0))
        )
        latitude = data.latitude
        longitude = data.longitude
        location_status: Literal["not_provided", "stored", "ignored_partial"]
        stored_latitude: Optional[Decimal] = None
        stored_longitude: Optional[Decimal] = None
        if (
            "latitude" not in data.model_fields_set
            and "longitude" not in data.model_fields_set
        ):
            location_status = "not_provided"
        elif (
            latitude is None
            or longitude is None
            or latitude < -90
            or latitude > 90
            or longitude < -180
            or longitude > 180
        ):
            location_status = "ignored_partial"
        else:
            stored_latitude = latitude.quantize(Decimal("0.000001"))
            stored_longitude = longitude.quantize(Decimal("0.000001"))
            location_status = "stored"
        category_resolution = "uncategorized"
        fuzzy_distance: int | None = None

        category_name_raw = (data.category or "").strip()
        if category_name_raw:
            input_lower = category_name_raw.lower()
            # Matched in Python: SQLite's lower() folds ASCII only, so names
            # differing only in non-ASCII case can both exist. An active name
            # spelled exactly wins, then an active exact name in any case, then
            # a fuzzy active match, then an archived exact name.
            expense_categories = (
                select(Category)
                .where(
                    Category.user_id == self.user_id,
                    Category.type == TransactionType.expense,
                )
                .order_by(Category.archived_at.is_not(None), Category.id)
            )
            all_categories = self.session.scalars(expense_categories).all()
            exact = next(
                (
                    c
                    for c in all_categories
                    if c.name == category_name_raw and c.archived_at is None
                ),
                None,
            ) or next(
                (c for c in all_categories if c.name.lower() == input_lower), None
            )
            if exact and exact.archived_at is None:
                category_id = exact.id
                category_resolution = "exact"
            else:
                categories = [c for c in all_categories if c.archived_at is None]
                best_distance: Optional[int] = None
                best: list[Category] = []
                for category in categories:
                    name_lower = (category.name or "").strip().lower()
                    dist = int(Levenshtein.distance(input_lower, name_lower))
                    if best_distance is None or dist < best_distance:
                        best_distance = dist
                        best = [category]
                    elif dist == best_distance:
                        best.append(category)

                if best_distance is not None and best_distance <= 1:
                    if len(best) > 1:
                        options = ", ".join(sorted({c.name for c in best}))
                        raise IngestCategoryAmbiguous(
                            f"Category '{category_name_raw}' is ambiguous; matches: {options}"
                        )
                    category_id = best[0].id
                    category_resolution = "fuzzy"
                    fuzzy_distance = best_distance
                elif exact:
                    CategoryService(self.session, self.user_id).restore(exact.id)
                    category_id = exact.id
                    category_resolution = "restored"
                else:
                    try:
                        created = CategoryService(self.session, self.user_id).create(
                            CategoryIn(
                                name=category_name_raw,
                                type=TransactionType.expense,
                                order=0,
                            )
                        )
                        category_id = created.id
                        category_resolution = "created"
                    except ValueError as exc:
                        # Another request may have created the name meanwhile.
                        existing = next(
                            (
                                c
                                for c in self.session.scalars(expense_categories)
                                if c.name.lower() == input_lower
                            ),
                            None,
                        )
                        if existing is None:
                            raise IngestCategoryNotFound(str(exc)) from exc
                        if existing.archived_at is not None:
                            CategoryService(self.session, self.user_id).restore(
                                existing.id
                            )
                            category_resolution = "restored"
                        else:
                            category_resolution = "exact"
                        category_id = existing.id
        else:
            category_id = None

        scheduled_tags = TagService(self.session, self.user_id).active_auto_attach_tags(
            txn_date
        )
        txn_in = TransactionIn(
            date=txn_date,
            occurred_at=occurred_at,
            type=TransactionType.expense,
            amount_cents=data.amount_cents,
            category_id=category_id,
            title=data.title,
            description=None,
            latitude=stored_latitude,
            longitude=stored_longitude,
            tags=[tag.name for tag in scheduled_tags],
        )
        txn = TransactionService(self.session, self.user_id).create(
            txn_in, source="ingest"
        )
        if txn.auto_category_confidence is not None:
            category_resolution = "auto_category"
        txn._ingest_log_fields = {
            "category_input": category_name_raw or None,
            "category_resolution": category_resolution,
            "fuzzy_distance": fuzzy_distance,
            "location_status": location_status,
            "scheduled_tags_applied": len(scheduled_tags),
            "rules_matched": txn._rule_result["matched"],
            "rules_applied": txn._rule_result["applied"],
        }
        return IngestExpenseResult(txn, location_status)


class BalanceAnchorService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_all(self) -> list[BalanceAnchor]:
        stmt = (
            select(BalanceAnchor)
            .where(BalanceAnchor.user_id == self.user_id)
            .order_by(BalanceAnchor.as_of_at.desc(), BalanceAnchor.id.desc())
        )
        return self.session.scalars(stmt).all()

    def create(self, data: BalanceAnchorIn) -> BalanceAnchor:
        anchor = BalanceAnchor(
            user_id=self.user_id,
            as_of_at=data.as_of_at,
            balance_cents=data.balance_cents,
            note=data.note,
        )
        self.session.add(anchor)
        self.session.commit()
        self.session.refresh(anchor)
        log_event(
            logger,
            logging.INFO,
            "balance_anchor_created",
            anchor_id=anchor.id,
            as_of_at=anchor.as_of_at.isoformat(),
            balance_cents=anchor.balance_cents,
        )
        return anchor

    def update(self, anchor_id: int, data: BalanceAnchorIn) -> BalanceAnchor:
        anchor = self.session.get(BalanceAnchor, anchor_id)
        if not anchor or anchor.user_id != self.user_id:
            raise ValueError("Balance snapshot not found")
        anchor.as_of_at = data.as_of_at
        anchor.balance_cents = data.balance_cents
        anchor.note = data.note
        self.session.commit()
        self.session.refresh(anchor)
        log_event(
            logger,
            logging.INFO,
            "balance_anchor_updated",
            anchor_id=anchor.id,
            as_of_at=anchor.as_of_at.isoformat(),
            balance_cents=anchor.balance_cents,
        )
        return anchor

    def delete(self, anchor_id: int) -> None:
        anchor = self.session.get(BalanceAnchor, anchor_id)
        if not anchor or anchor.user_id != self.user_id:
            raise ValueError("Balance anchor not found")
        self.session.delete(anchor)
        self.session.commit()
        log_event(logger, logging.INFO, "balance_anchor_deleted", anchor_id=anchor_id)

    def balance_as_of(self, target: datetime) -> int:
        return self.balances_as_of([target])[0]

    def balances_as_of(self, targets: list[datetime]) -> list[int]:
        if not targets:
            return []

        earliest = datetime(1970, 1, 1, 0, 0, 0)
        anchors = self.session.scalars(
            select(BalanceAnchor)
            .where(
                BalanceAnchor.user_id == self.user_id,
                BalanceAnchor.as_of_at <= max(targets),
            )
            .order_by(BalanceAnchor.as_of_at.asc(), BalanceAnchor.id.asc())
        ).all()

        checkpoints: list[tuple[int, int, datetime, datetime]] = []
        anchor_index = 0
        active_anchor: BalanceAnchor | None = None
        for original_index, target in sorted(
            enumerate(targets), key=lambda item: item[1]
        ):
            if target < earliest:
                checkpoints.append((original_index, 0, earliest, target))
                continue
            while (
                anchor_index < len(anchors) and anchors[anchor_index].as_of_at <= target
            ):
                active_anchor = anchors[anchor_index]
                anchor_index += 1
            checkpoints.append(
                (
                    original_index,
                    int(active_anchor.balance_cents) if active_anchor else 0,
                    active_anchor.as_of_at if active_anchor else earliest,
                    target,
                )
            )

        expressions = []
        for index, (_, _, start, target) in enumerate(checkpoints):
            in_window = (Transaction.occurred_at > start) & (
                Transaction.occurred_at <= target
            )
            expressions.extend(
                [
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    in_window
                                    & (Transaction.type == TransactionType.income),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label(f"income_{index}"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    in_window
                                    & (Transaction.type == TransactionType.expense),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label(f"expenses_{index}"),
                ]
            )

        row = self.session.execute(
            select(*expressions).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
        ).one()
        balances = [0] * len(targets)
        for expression_index, (
            original_index,
            baseline,
            _,
            target,
        ) in enumerate(checkpoints):
            if target >= earliest:
                balances[original_index] = (
                    baseline
                    + int(row[expression_index * 2])
                    - int(row[expression_index * 2 + 1])
                )
        return balances

    def month_end_history(
        self, *, months: int, now: datetime
    ) -> list[tuple[date, int]]:
        """Month-end balances for the last `months` months; the current month ends now.

        Months that end before the first anchor (or the first transaction when
        there is no anchor) are omitted.
        """
        current = month_start(now.year, now.month)
        starts = [add_months(current, offset) for offset in range(1 - months, 1)]
        targets = [
            now
            if start == current
            else datetime.combine(month_end(start.year, start.month), time.max)
            for start in starts
        ]
        first_data_at = self.session.scalar(
            select(func.min(BalanceAnchor.as_of_at)).where(
                BalanceAnchor.user_id == self.user_id
            )
        ) or self.session.scalar(
            select(func.min(Transaction.occurred_at)).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
        )
        if first_data_at is None:
            return []
        balances = self.balances_as_of(targets)
        return [
            (start, balance)
            for start, target, balance in zip(starts, targets, balances, strict=True)
            if target >= first_data_at
        ]


class MetricsService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self._category_breakdown_cache: dict[str, list[dict[str, object]]] = {}

    def _invalidate_period_cache(self, period: Period) -> None:
        period_base = f"{period.start.isoformat()}_{period.end.isoformat()}"

        for type_suffix in ["expense", "income"]:
            period_key = f"{period_base}_{type_suffix}"
            if period_key in self._category_breakdown_cache:
                del self._category_breakdown_cache[period_key]

        old_key = period_base
        if old_key in self._category_breakdown_cache:
            del self._category_breakdown_cache[old_key]

    def kpis(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> dict[str, int]:
        def kpis_from_transactions(start: date, end: date) -> tuple[int, int]:
            income_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Transaction.type == TransactionType.income)
                                & (Transaction.is_reimbursement.is_(False)),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            expense_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("expenses")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            income_stmt = _apply_transaction_tag_scope(
                income_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            expense_stmt = _apply_transaction_tag_scope(
                expense_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            income = int(self.session.execute(income_stmt).scalar_one() or 0)
            expense_gross = int(self.session.execute(expense_stmt).scalar_one() or 0)

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursed_stmt = (
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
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
                    ExpenseTxn.date.between(start, end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
            )
            reimbursed_stmt = _apply_transaction_tag_scope(
                reimbursed_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            reimbursed = int(self.session.execute(reimbursed_stmt).scalar_one() or 0)

            expenses = max(0, expense_gross - reimbursed)
            return income, expenses

        # Balance calculation currently ignores tags because it's account-level.
        # Ideally, we should support calculating balance for a tag (income - expense),
        # but BalanceAnchor is global.
        # For now, if tag_ids are present, "balance" in KPI means "net flow for this tag".

        balance_at_end = 0
        if not tag_ids:
            balance_at_end = BalanceAnchorService(
                self.session, self.user_id
            ).balance_as_of(datetime.combine(period.end, time.max))

        # If filtering by tags, we cannot use MonthlyRollup as it doesn't have tag info.
        if tag_ids or excluded_tag_ids:
            income, expenses = kpis_from_transactions(period.start, period.end)
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end if not tag_ids else (income - expenses),
            }

        is_single_full_month = (
            period.start == month_start(period.start.year, period.start.month)
            and period.end == month_end(period.start.year, period.start.month)
            and period.start.year == period.end.year
            and period.start.month == period.end.month
        )
        if is_single_full_month:
            rollup = self.session.scalar(
                select(MonthlyRollup).where(
                    MonthlyRollup.user_id == self.user_id,
                    MonthlyRollup.year == period.start.year,
                    MonthlyRollup.month == period.start.month,
                )
            )
            income = rollup.income_cents if rollup else 0
            expenses = rollup.expense_cents if rollup else 0
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end,
            }

        if (
            period.start.year == period.end.year
            and period.start.month == period.end.month
        ):
            income, expenses = kpis_from_transactions(period.start, period.end)
            return {
                "income": income,
                "expenses": expenses,
                "balance": balance_at_end,
            }

        start_month_end = month_end(period.start.year, period.start.month)
        end_month_start = month_start(period.end.year, period.end.month)

        start_income, start_expenses = kpis_from_transactions(
            period.start, start_month_end
        )
        end_income, end_expenses = kpis_from_transactions(end_month_start, period.end)

        full_months_start = add_months(
            month_start(period.start.year, period.start.month), 1
        )
        full_months_end = add_months(month_start(period.end.year, period.end.month), -1)
        full_income = 0
        full_expenses = 0
        if full_months_start <= full_months_end:
            start_key = full_months_start.year * 12 + (full_months_start.month - 1)
            end_key = full_months_end.year * 12 + (full_months_end.month - 1)
            stmt = select(
                func.coalesce(func.sum(MonthlyRollup.income_cents), 0).label("income"),
                func.coalesce(func.sum(MonthlyRollup.expense_cents), 0).label(
                    "expenses"
                ),
            ).where(
                MonthlyRollup.user_id == self.user_id,
                (MonthlyRollup.year * 12 + (MonthlyRollup.month - 1)).between(
                    start_key, end_key
                ),
            )
            row = self.session.execute(stmt).one()
            full_income = int(row.income)
            full_expenses = int(row.expenses)

        income = start_income + full_income + end_income
        expenses = start_expenses + full_expenses + end_expenses
        return {
            "income": income,
            "expenses": expenses,
            "balance": balance_at_end,
        }

    def kpi_sparklines(
        self,
        period: Period,
        *,
        max_points: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        include_balance: bool = True,
    ) -> dict[str, str]:
        def income_expense_between(start: date, end: date) -> tuple[int, int]:
            income_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Transaction.type == TransactionType.income)
                                & (Transaction.is_reimbursement.is_(False)),
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("income")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            expense_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.type == TransactionType.expense,
                                Transaction.amount_cents,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("expenses")
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.date.between(start, end),
            )
            income_stmt = _apply_transaction_tag_scope(
                income_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            expense_stmt = _apply_transaction_tag_scope(
                expense_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            income = int(self.session.execute(income_stmt).scalar_one() or 0)
            expense_gross = int(self.session.execute(expense_stmt).scalar_one() or 0)

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursed_stmt = (
                select(func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0))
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
                    ExpenseTxn.date.between(start, end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
            )
            reimbursed_stmt = _apply_transaction_tag_scope(
                reimbursed_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            reimbursed = int(self.session.execute(reimbursed_stmt).scalar_one() or 0)

            expenses = max(0, expense_gross - reimbursed)
            return income, expenses

        def build_points(values: list[int]) -> str:
            if not values:
                return ""
            if len(values) == 1:
                values = [values[0], values[0]]
            min_v = min(values)
            max_v = max(values)
            pad_top = 2.0
            pad_bottom = 2.0
            height = 30.0
            width = 100.0
            usable_h = height - pad_top - pad_bottom
            step = width / (len(values) - 1)
            points: list[str] = []
            for idx, v in enumerate(values):
                x = idx * step
                if max_v == min_v:
                    y = height / 2
                else:
                    t = (v - min_v) / (max_v - min_v)
                    y = pad_top + (1 - t) * usable_h
                points.append(f"{x:.2f},{y:.2f}")
            return " ".join(points)

        start_month = month_start(period.start.year, period.start.month)
        end_month = month_start(period.end.year, period.end.month)
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        if len(months) > max_points:
            months = months[-max_points:]

        filtered_monthly_totals: dict[tuple[int, int], tuple[int, int]] = {}
        if months and (tag_ids or excluded_tag_ids):
            grouped_stmt = (
                select(
                    func.strftime("%Y", Transaction.date).label("year"),
                    func.strftime("%m", Transaction.date).label("month"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    (Transaction.type == TransactionType.income)
                                    & (Transaction.is_reimbursement.is_(False)),
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("income"),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    Transaction.type == TransactionType.expense,
                                    Transaction.amount_cents,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("expenses"),
                )
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.date.between(max(period.start, months[0]), period.end),
                )
                .group_by("year", "month")
            )
            grouped_stmt = _apply_transaction_tag_scope(
                grouped_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            for row in self.session.execute(grouped_stmt):
                filtered_monthly_totals[(int(row.year), int(row.month))] = (
                    int(row.income or 0),
                    int(row.expenses or 0),
                )

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimbursement_stmt = (
                select(
                    func.strftime("%Y", ExpenseTxn.date).label("year"),
                    func.strftime("%m", ExpenseTxn.date).label("month"),
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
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
                    ExpenseTxn.date.between(max(period.start, months[0]), period.end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
                .group_by("year", "month")
            )
            reimbursement_stmt = _apply_transaction_tag_scope(
                reimbursement_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            for row in self.session.execute(reimbursement_stmt):
                key = (int(row.year), int(row.month))
                income, gross_expenses = filtered_monthly_totals.get(key, (0, 0))
                filtered_monthly_totals[key] = (
                    income,
                    max(0, gross_expenses - int(row.reimbursed or 0)),
                )

        rollup_map = {}
        if not tag_ids and not excluded_tag_ids:
            keys = [(m.year, m.month) for m in months]
            rollups = self.session.scalars(
                select(MonthlyRollup).where(
                    MonthlyRollup.user_id == self.user_id,
                    tuple_(MonthlyRollup.year, MonthlyRollup.month).in_(keys),
                )
            ).all()
            rollup_map = {(r.year, r.month): r for r in rollups}

        income_series: list[int] = []
        expense_series: list[int] = []
        balance_series: list[int] = []
        actual_balances: list[int] = []
        if include_balance and not tag_ids:
            actual_balances = BalanceAnchorService(
                self.session, self.user_id
            ).balances_as_of(
                [
                    datetime.combine(
                        min(month_end(month.year, month.month), period.end), time.max
                    )
                    for month in months
                ]
            )

        current_balance_offset = 0
        if tag_ids:
            # For tags, balance is cumulative net flow
            current_balance_offset = 0

        for index, month in enumerate(months):
            bucket_start = month
            bucket_end = month_end(month.year, month.month)
            bucket_start = max(bucket_start, period.start)
            bucket_end = min(bucket_end, period.end)

            full_month = bucket_start == month and bucket_end == month_end(
                month.year, month.month
            )

            income = 0
            expenses = 0

            if tag_ids or excluded_tag_ids:
                income, expenses = filtered_monthly_totals.get(
                    (month.year, month.month), (0, 0)
                )
            elif full_month:
                rollup = rollup_map.get((month.year, month.month))
                if rollup:
                    income = rollup.income_cents
                    expenses = rollup.expense_cents
                else:
                    income, expenses = income_expense_between(bucket_start, bucket_end)
            else:
                income, expenses = income_expense_between(bucket_start, bucket_end)

            income_series.append(income)
            expense_series.append(expenses)

            if not include_balance:
                continue
            if tag_ids:
                current_balance_offset += income - expenses
                balance_series.append(current_balance_offset)
            else:
                balance_series.append(actual_balances[index])

        return {
            "income": build_points(income_series),
            "expenses": build_points(expense_series),
            "balance": build_points(balance_series),
        }

    def category_breakdown(
        self,
        period: Period,
        transaction_type: Optional[TransactionType] = None,
        *,
        category_ids: Optional[list[int]] = None,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        limit: Optional[int] = 8,
    ) -> list[dict[str, object]]:
        if transaction_type is None:
            transaction_type = TransactionType.expense

        type_suffix = transaction_type.value if transaction_type else "expense"
        category_suffix = (
            "all"
            if not category_ids
            else "cats_" + "_".join(str(i) for i in sorted(set(category_ids)))
        )
        tag_suffix = (
            "all"
            if not tag_ids
            else "tags_" + "_".join(str(i) for i in sorted(set(tag_ids)))
        )
        excluded_tag_suffix = (
            "none"
            if not excluded_tag_ids
            else "without_" + "_".join(str(i) for i in sorted(set(excluded_tag_ids)))
        )
        limit_suffix = "all" if limit is None else str(limit)
        period_key = f"{period.start.isoformat()}_{period.end.isoformat()}_{type_suffix}_{category_suffix}_{tag_suffix}_{excluded_tag_suffix}_{limit_suffix}"
        if period_key in self._category_breakdown_cache:
            return self._category_breakdown_cache[period_key]

        if transaction_type == TransactionType.income:
            stmt = (
                select(
                    Category.id.label("category_id"),
                    Category.name,
                    func.sum(Transaction.amount_cents).label("total"),
                )
                .join(Category, Category.id == Transaction.category_id)
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.income,
                    Transaction.is_reimbursement.is_(False),
                    Transaction.date.between(period.start, period.end),
                )
                .group_by(Category.id, Category.name)
                .order_by(func.sum(Transaction.amount_cents).desc())
            )
            if category_ids:
                stmt = stmt.where(Transaction.category_id.in_(category_ids))
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )

            rows = self.session.execute(stmt).all()
            total = sum(row.total or 0 for row in rows)
            breakdown = []
            for row in rows:
                amount = int(row.total or 0)
                percent = (amount / total * 100) if total else 0
                breakdown.append(
                    {
                        "id": row.category_id,
                        "name": row.name,
                        "amount_cents": amount,
                        "percent": percent,
                    }
                )
            self._category_breakdown_cache[period_key] = breakdown
            return breakdown

        gross_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("name"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name)
        )
        if category_ids:
            gross_stmt = gross_stmt.where(Transaction.category_id.in_(category_ids))
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id.label("category_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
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
                ExpenseTxn.date.between(period.start, period.end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        if category_ids:
            reimb_stmt = reimb_stmt.where(ExpenseTxn.category_id.in_(category_ids))
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )

        reimb_rows = self.session.execute(reimb_stmt).all()
        reimb_map = {row.category_id: int(row.reimbursed or 0) for row in reimb_rows}

        breakdown = []
        total = 0
        for row in gross_rows:
            gross = int(row.gross or 0)
            reimbursed = int(reimb_map.get(row.category_id, 0))
            net = max(0, gross - reimbursed)
            if net <= 0:
                continue
            total += net
            breakdown.append(
                {
                    "id": row.category_id,
                    "name": row.name,
                    "amount_cents": net,
                    "percent": 0,
                }
            )
        breakdown.sort(key=lambda r: int(r["amount_cents"]), reverse=True)
        if limit is not None:
            breakdown = breakdown[:limit]
        for item in breakdown:
            amount = int(item["amount_cents"])
            item["percent"] = (amount / total * 100) if total else 0
        self._category_breakdown_cache[period_key] = breakdown
        return breakdown


class InsightsService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self.metrics = MetricsService(session, self.user_id)

    def durable_spread(
        self,
        start: date,
        end: date,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[tuple[Transaction, date, int]]:
        """Each durable's amount after reimbursements, as a share per day of its life.

        Every day of the lifespan takes an equal share. An item that ended early
        puts what is left on its end date, so its shares add up to the amount.
        Only days from start to end, and none after today, are returned.
        """
        end = min(end, local_today())
        stmt = (
            select(DurablePurchase)
            .options(
                joinedload(DurablePurchase.transaction).selectinload(Transaction.tags)
            )
            .join(Transaction, DurablePurchase.transaction_id == Transaction.id)
            .where(
                DurablePurchase.user_id == self.user_id,
                DurablePurchase.acquired_on <= end,
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
            )
        )
        stmt = _apply_transaction_tag_scope(
            stmt, Transaction, tag_ids=tag_ids, excluded_tag_ids=excluded_tag_ids
        )
        durables = self.session.scalars(stmt).all()
        TransactionService(self.session, self.user_id).hydrate_reimbursement_totals(
            [durable.transaction for durable in durables]
        )
        shares: list[tuple[Transaction, date, int]] = []
        for durable in durables:
            amount = int(durable.transaction.net_amount_cents)
            lifespan = int(durable.expected_lifespan_days)
            last = durable.acquired_on + timedelta(
                days=min(lifespan - 1, (date.max - durable.acquired_on).days)
            )
            if durable.ended_on is not None:
                last = min(last, durable.ended_on)
            day = max(start, durable.acquired_on)
            while day <= min(end, last):
                offset = (day - durable.acquired_on).days
                spread_before = amount * offset // lifespan
                share = (
                    amount - spread_before
                    if day == durable.ended_on
                    else amount * (offset + 1) // lifespan - spread_before
                )
                shares.append((durable.transaction, day, share))
                day += timedelta(days=1)
        return shares

    def monthly_category_bands(
        self,
        *,
        end: date,
        months_back: int = 6,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[dict[str, object]]:
        end_month = month_start(end.year, end.month)
        months = [
            add_months(end_month, offset) for offset in range(-(months_back - 1), 1)
        ]
        start = months[0]

        gross_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                Transaction.category_id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
            )
            .group_by(
                "year",
                "month",
                Transaction.category_id,
                Category.name,
                Category.icon,
            )
        )
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimbursed_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                ExpenseTxn.category_id.label("category_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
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
                ExpenseTxn.date.between(start, end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month", ExpenseTxn.category_id)
        )
        reimbursed_stmt = _apply_transaction_tag_scope(
            reimbursed_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimbursed_rows = self.session.execute(reimbursed_stmt).all()

        reimbursed = {
            (int(row.year), int(row.month), row.category_id): int(row.reimbursed or 0)
            for row in reimbursed_rows
        }
        monthly_segments: dict[tuple[int, int], list[dict[str, object]]] = {
            (month.year, month.month): [] for month in months
        }
        category_totals: dict[int | None, int] = {}

        for row in gross_rows:
            key = (int(row.year), int(row.month))
            category_id = row.category_id
            amount = max(
                0,
                int(row.gross or 0) - reimbursed.get((*key, category_id), 0),
            )
            if amount == 0:
                continue
            monthly_segments[key].append(
                {
                    "category_id": category_id,
                    "name": row.category_name or "Uncategorized",
                    "icon": row.category_icon,
                    "amount_cents": amount,
                }
            )
            category_totals[category_id] = category_totals.get(category_id, 0) + amount

        category_order = {
            category_id: index
            for index, (category_id, _) in enumerate(
                sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
            )
        }
        result: list[dict[str, object]] = []
        balance_service = BalanceAnchorService(self.session, self.user_id)
        first_anchor_at = self.session.scalar(
            select(func.min(BalanceAnchor.as_of_at)).where(
                BalanceAnchor.user_id == self.user_id
            )
        )
        for month in months:
            key = (month.year, month.month)
            segments = monthly_segments[key]
            segments.sort(key=lambda item: category_order[item["category_id"]])
            balance_date = min(end, month_end(month.year, month.month))
            balance_target = datetime.combine(balance_date, time.max)
            result.append(
                {
                    "month": f"{month.year:04d}-{month.month:02d}",
                    "balance_cents": (
                        None
                        if first_anchor_at is not None
                        and balance_target < first_anchor_at
                        else balance_service.balance_as_of(balance_target)
                    ),
                    "total_cents": sum(int(item["amount_cents"]) for item in segments),
                    "segments": segments,
                }
            )
        return result

    def monthly_series(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        spread_durables: bool = False,
    ) -> list[dict[str, object]]:
        """One point per month of the period that the records reach.

        The series starts at the first transaction's month and ends at today's
        or the last transaction's month, whichever is later.
        """
        first_date, last_date = self.session.execute(
            select(func.min(Transaction.date), func.max(Transaction.date)).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
            )
        ).one()
        if first_date is None:
            return []
        start = max(period.start, first_date)
        end = min(period.end, max(last_date, local_today()))
        if start > end:
            return []
        start_month = month_start(start.year, start.month)
        end_month = month_start(end.year, end.month)
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        base_start = months[0]
        base_end = period.end

        income_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(False),
                Transaction.date.between(base_start, base_end),
            )
            .group_by("year", "month")
        )
        expense_gross_stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(base_start, base_end),
            )
            .group_by("year", "month")
        )
        income_stmt = _apply_transaction_tag_scope(
            income_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        expense_gross_stmt = _apply_transaction_tag_scope(
            expense_gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            expense_gross_stmt = expense_gross_stmt.where(
                ~Transaction.durable_purchase.has()
            )

        income_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(income_stmt):
            income_totals[(int(row.year), int(row.month))] = int(row.total or 0)

        expense_gross_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(expense_gross_stmt):
            expense_gross_totals[(int(row.year), int(row.month))] = int(row.total or 0)
        if spread_durables:
            for _, day, share in self.durable_spread(
                base_start,
                base_end,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            ):
                key = (day.year, day.month)
                expense_gross_totals[key] = expense_gross_totals.get(key, 0) + share

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "total"
                ),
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
                ExpenseTxn.date.between(base_start, base_end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month")
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())

        reimb_totals: dict[tuple[int, int], int] = {}
        for row in self.session.execute(reimb_stmt):
            reimb_totals[(int(row.year), int(row.month))] = int(row.total or 0)

        out: list[dict[str, object]] = []
        for month in months:
            key = (month.year, month.month)
            income = income_totals.get(key, 0)
            expense_gross = expense_gross_totals.get(key, 0)
            reimbursed = reimb_totals.get(key, 0)
            expense = max(0, expense_gross - reimbursed)
            out.append(
                {
                    "year": month.year,
                    "month": month.month,
                    "label": f"{month.year:04d}-{month.month:02d}",
                    "income_cents": income,
                    "expense_cents": expense,
                    "net_cents": income - expense,
                }
            )
        return out

    def top_tags(
        self,
        period: Period,
        *,
        transaction_type: TransactionType = TransactionType.expense,
        limit: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> list[dict[str, object]]:
        if transaction_type == TransactionType.income:
            stmt = (
                select(
                    Tag.id.label("tag_id"),
                    Tag.name.label("tag_name"),
                    func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
                )
                .select_from(Transaction)
                .join(Transaction.tags)
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.income,
                    Transaction.is_reimbursement.is_(False),
                    Transaction.date.between(period.start, period.end),
                )
                .group_by(Tag.id, Tag.name)
                .order_by(func.sum(Transaction.amount_cents).desc())
                .limit(limit)
            )
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            return [
                {
                    "id": int(r.tag_id),
                    "name": str(r.tag_name),
                    "amount_cents": int(r.total),
                }
                for r in self.session.execute(stmt)
            ]

        gross_stmt = (
            select(
                Tag.id.label("tag_id"),
                Tag.name.label("tag_name"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .select_from(Transaction)
            .join(Transaction.tags)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Tag.id, Tag.name)
        )
        gross_stmt = _apply_transaction_tag_scope(
            gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_rows = self.session.execute(gross_stmt).all()
        if not gross_rows:
            return []

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                Tag.id.label("tag_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
            )
            .select_from(ReimbursementAllocation)
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                transaction_tags,
                transaction_tags.c.transaction_id == ExpenseTxn.id,
            )
            .join(Tag, Tag.id == transaction_tags.c.tag_id)
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ExpenseTxn.user_id == self.user_id,
                ExpenseTxn.deleted_at.is_(None),
                ExpenseTxn.type == TransactionType.expense,
                ExpenseTxn.date.between(period.start, period.end),
                Tag.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(Tag.id)
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimb_by_tag = {
            int(r.tag_id): int(r.reimbursed or 0)
            for r in self.session.execute(reimb_stmt)
        }

        out = []
        for row in gross_rows:
            gross = int(row.gross or 0)
            reimbursed = int(reimb_by_tag.get(int(row.tag_id), 0))
            out.append(
                {
                    "id": int(row.tag_id),
                    "name": str(row.tag_name),
                    "amount_cents": max(0, gross - reimbursed),
                }
            )
        out.sort(key=lambda r: int(r["amount_cents"]), reverse=True)
        return out[:limit]

    def category_trend(
        self,
        category_id: int,
        *,
        end: date,
        months_back: int = 12,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        spread_durables: bool = False,
    ) -> list[dict[str, object]]:
        end_month = month_start(end.year, end.month)
        start_month = add_months(end_month, -(months_back - 1))
        months: list[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = add_months(current, 1)

        stmt = (
            select(
                func.strftime("%Y", Transaction.date).label("year"),
                func.strftime("%m", Transaction.date).label("month"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.category_id == category_id,
                Transaction.date.between(start_month, end),
            )
            .group_by("year", "month")
        )
        stmt = _apply_transaction_tag_scope(
            stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            stmt = stmt.where(~Transaction.durable_purchase.has())

        gross_totals = {
            (int(r.year), int(r.month)): int(r.total or 0)
            for r in self.session.execute(stmt)
        }
        if spread_durables:
            for txn, day, share in self.durable_spread(
                start_month,
                end,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            ):
                if txn.category_id == category_id:
                    key = (day.year, day.month)
                    gross_totals[key] = gross_totals.get(key, 0) + share

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                func.strftime("%Y", ExpenseTxn.date).label("year"),
                func.strftime("%m", ExpenseTxn.date).label("month"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "total"
                ),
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
                ExpenseTxn.category_id == category_id,
                ExpenseTxn.date.between(start_month, end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by("year", "month")
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        if spread_durables:
            reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())
        reimb_totals = {
            (int(r.year), int(r.month)): int(r.total or 0)
            for r in self.session.execute(reimb_stmt)
        }

        out: list[dict[str, object]] = []
        for month in months:
            key = (month.year, month.month)
            gross = gross_totals.get(key, 0)
            reimbursed = reimb_totals.get(key, 0)
            net = max(0, gross - reimbursed)
            out.append(
                {
                    "year": month.year,
                    "month": month.month,
                    "label": f"{month.year:04d}-{month.month:02d}",
                    "amount_cents": net,
                }
            )
        return out

    def flow_data(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
    ) -> dict[str, list[dict[str, object]]]:
        income_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
            )
            .select_from(Transaction)
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.income,
                Transaction.is_reimbursement.is_(False),
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name, Category.icon)
            .order_by(func.sum(Transaction.amount_cents).desc(), Category.name.asc())
        )
        income_stmt = _apply_transaction_tag_scope(
            income_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        incomes = [
            {
                "category_id": int(row.category_id),
                "label": str(row.category_name),
                "icon": row.category_icon,
                "amount_cents": int(row.total or 0),
            }
            for row in self.session.execute(income_stmt)
            if int(row.total or 0) > 0
        ]

        expense_gross_stmt = (
            select(
                Category.id.label("category_id"),
                Category.name.label("category_name"),
                Category.icon.label("category_icon"),
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("gross"),
            )
            .select_from(Transaction)
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(period.start, period.end),
            )
            .group_by(Category.id, Category.name, Category.icon)
        )
        expense_gross_stmt = _apply_transaction_tag_scope(
            expense_gross_stmt,
            Transaction,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        gross_by_category = {
            int(row.category_id): {
                "label": str(row.category_name),
                "icon": row.category_icon,
                "gross_cents": int(row.gross or 0),
            }
            for row in self.session.execute(expense_gross_stmt)
        }

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id.label("category_id"),
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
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
                ExpenseTxn.date.between(period.start, period.end),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        reimb_stmt = _apply_transaction_tag_scope(
            reimb_stmt,
            ExpenseTxn,
            tag_ids=tag_ids,
            excluded_tag_ids=excluded_tag_ids,
        )
        reimbursed_by_category = {
            int(row.category_id): int(row.reimbursed or 0)
            for row in self.session.execute(reimb_stmt)
        }

        expenses = []
        for category_id, row in gross_by_category.items():
            net_amount = max(
                0,
                int(row["gross_cents"])
                - int(reimbursed_by_category.get(category_id, 0)),
            )
            if net_amount <= 0:
                continue
            expenses.append(
                {
                    "category_id": category_id,
                    "label": str(row["label"]),
                    "icon": row["icon"],
                    "amount_cents": net_amount,
                }
            )
        expenses.sort(key=lambda item: int(item["amount_cents"]), reverse=True)

        total_income = sum(int(row["amount_cents"]) for row in incomes)
        total_expense = sum(int(row["amount_cents"]) for row in expenses)
        if total_income <= 0 and total_expense <= 0:
            return {"nodes": [], "links": []}

        nodes: list[dict[str, object]] = []
        links: list[dict[str, object]] = []

        source_nodes = [
            {
                "id": f"income:{int(row['category_id'])}",
                "label": row["label"],
                "type": "income",
                "amount_cents": int(row["amount_cents"]),
                "category_id": int(row["category_id"]),
            }
            for row in incomes
        ]
        expense_nodes = [
            {
                "id": f"expense:{int(row['category_id'])}",
                "label": row["label"],
                "type": "expense",
                "amount_cents": int(row["amount_cents"]),
                "category_id": int(row["category_id"]),
            }
            for row in expenses
        ]

        if total_income <= 0 and total_expense > 0:
            source_nodes = [
                {
                    "id": "deficit",
                    "label": translate("Deficit / drawn from savings"),
                    "type": "deficit",
                    "amount_cents": total_expense,
                    "category_id": None,
                }
            ]
            sink_nodes = [*expense_nodes]
        elif total_income > 0 and total_expense <= 0:
            sink_nodes = [
                {
                    "id": "savings",
                    "label": translate("Net savings"),
                    "type": "savings",
                    "amount_cents": total_income,
                    "category_id": None,
                }
            ]
        elif total_income >= total_expense:
            savings_amount = total_income - total_expense
            sink_nodes = [*expense_nodes]
            if savings_amount > 0:
                sink_nodes.append(
                    {
                        "id": "savings",
                        "label": translate("Net savings"),
                        "type": "savings",
                        "amount_cents": savings_amount,
                        "category_id": None,
                    }
                )
        else:
            deficit_amount = total_expense - total_income
            source_nodes.append(
                {
                    "id": "deficit",
                    "label": translate("Deficit / drawn from savings"),
                    "type": "deficit",
                    "amount_cents": deficit_amount,
                    "category_id": None,
                }
            )
            sink_nodes = [*expense_nodes]

        nodes.extend(source_nodes)
        nodes.extend(sink_nodes)

        sink_amounts = [int(node["amount_cents"]) for node in sink_nodes]
        sink_ids = [str(node["id"]) for node in sink_nodes]
        sink_total = sum(sink_amounts)
        if sink_total <= 0:
            return {"nodes": [], "links": []}

        for source in source_nodes:
            source_amount = int(source["amount_cents"])
            raw_shares = [
                source_amount * amount / sink_total for amount in sink_amounts
            ]
            floored = [int(value) for value in raw_shares]
            remainder = source_amount - sum(floored)
            ranked_remainders = sorted(
                range(len(raw_shares)),
                key=lambda idx: raw_shares[idx] - floored[idx],
                reverse=True,
            )
            for idx in ranked_remainders[:remainder]:
                floored[idx] += 1

            for sink_index, amount in enumerate(floored):
                if amount <= 0:
                    continue
                links.append(
                    {
                        "from": str(source["id"]),
                        "to": sink_ids[sink_index],
                        "amount_cents": amount,
                    }
                )

        return {"nodes": nodes, "links": links}

    def expense_category_deltas(
        self,
        period: Period,
        *,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        limit: int = 8,
        spread_durables: bool = False,
    ) -> dict[str, list[dict[str, object]]]:
        current, prev = comparison_windows(period, local_today())

        def totals_for(p: Period) -> dict[int, int]:
            gross_stmt = (
                select(
                    Transaction.category_id,
                    func.coalesce(func.sum(Transaction.amount_cents), 0).label("total"),
                )
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                    Transaction.date.between(p.start, p.end),
                )
                .group_by(Transaction.category_id)
            )
            gross_stmt = _apply_transaction_tag_scope(
                gross_stmt,
                Transaction,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            if spread_durables:
                gross_stmt = gross_stmt.where(~Transaction.durable_purchase.has())
            gross = {
                int(r.category_id): int(r.total or 0)
                for r in self.session.execute(gross_stmt)
            }
            if spread_durables:
                for txn, _, share in self.durable_spread(
                    p.start,
                    p.end,
                    tag_ids=tag_ids,
                    excluded_tag_ids=excluded_tag_ids,
                ):
                    gross[txn.category_id] = gross.get(txn.category_id, 0) + share

            ExpenseTxn = aliased(Transaction)
            ReimbursementTxn = aliased(Transaction)
            reimb_stmt = (
                select(
                    ExpenseTxn.category_id.label("category_id"),
                    func.coalesce(
                        func.sum(ReimbursementAllocation.amount_cents), 0
                    ).label("total"),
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
                    ExpenseTxn.date.between(p.start, p.end),
                    ReimbursementTxn.deleted_at.is_(None),
                    ReimbursementTxn.type == TransactionType.income,
                    ReimbursementTxn.is_reimbursement.is_(True),
                )
                .group_by(ExpenseTxn.category_id)
            )
            reimb_stmt = _apply_transaction_tag_scope(
                reimb_stmt,
                ExpenseTxn,
                tag_ids=tag_ids,
                excluded_tag_ids=excluded_tag_ids,
            )
            if spread_durables:
                reimb_stmt = reimb_stmt.where(~ExpenseTxn.durable_purchase.has())
            reimb = {
                int(r.category_id): int(r.total or 0)
                for r in self.session.execute(reimb_stmt)
            }

            net: dict[int, int] = {}
            for cid, gross_amount in gross.items():
                net[cid] = max(0, gross_amount - reimb.get(cid, 0))
            return net

        cur_totals = totals_for(current)
        prev_totals = totals_for(prev)

        all_category_ids = set(cur_totals.keys()) | set(prev_totals.keys())
        if not all_category_ids:
            return {"increases": [], "decreases": []}

        categories = self.session.scalars(
            select(Category).where(
                Category.user_id == self.user_id,
                Category.id.in_(list(all_category_ids)),
            )
        ).all()
        names = {c.id: c.name for c in categories}

        deltas: list[dict[str, object]] = []
        for cid in all_category_ids:
            cur = cur_totals.get(cid, 0)
            prev_amount = prev_totals.get(cid, 0)
            delta = cur - prev_amount
            deltas.append(
                {
                    "category_id": cid,
                    "category_name": names.get(cid, "Unknown"),
                    "current_cents": cur,
                    "previous_cents": prev_amount,
                    "delta_cents": delta,
                }
            )

        increases = sorted(deltas, key=lambda r: r["delta_cents"], reverse=True)[:limit]
        decreases = sorted(deltas, key=lambda r: r["delta_cents"])[:limit]
        return {"increases": increases, "decreases": decreases}

    def grouped_amounts(
        self,
        kind: TransactionType,
        start: date,
        end: date,
        dims,
        *,
        by_tag: bool = False,
        recurring: Optional[bool] = None,
        tag_ids: Optional[list[int]] = None,
        excluded_tag_ids: Optional[list[int] | tuple[int, ...]] = None,
        exclude_durables: bool = False,
    ) -> dict[tuple, int]:
        """Sum amounts per `dims(Transaction)` key in SQL.

        Expenses are net of reimbursement allocations and income excludes
        reimbursements, matching the other insight queries. `dims` receives the
        Transaction (or alias) and returns the grouping columns. Callers that
        spread durables leave them out here and add their `durable_spread`.
        """

        def scoped(stmt, txn):
            stmt = stmt.where(
                txn.user_id == self.user_id,
                txn.deleted_at.is_(None),
                txn.type == kind,
                txn.date.between(start, end),
            )
            if recurring is not None:
                stmt = stmt.where(
                    txn.origin_rule_id.is_not(None)
                    if recurring
                    else txn.origin_rule_id.is_(None)
                )
            if exclude_durables:
                stmt = stmt.where(~txn.durable_purchase.has())
            return _apply_transaction_tag_scope(
                stmt, txn, tag_ids=tag_ids, excluded_tag_ids=excluded_tag_ids
            )

        columns = dims(Transaction)
        gross_stmt = select(*columns, func.sum(Transaction.amount_cents)).select_from(
            Transaction
        )
        if by_tag:
            gross_stmt = gross_stmt.join(
                transaction_tags, transaction_tags.c.transaction_id == Transaction.id
            )
        gross_stmt = scoped(gross_stmt, Transaction).group_by(*columns)
        if kind == TransactionType.income:
            gross_stmt = gross_stmt.where(Transaction.is_reimbursement.is_(False))
        gross = {
            tuple(row[:-1]): int(row[-1] or 0)
            for row in self.session.execute(gross_stmt)
        }
        if kind == TransactionType.income:
            return gross

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        expense_columns = dims(ExpenseTxn)
        reimbursed_stmt = (
            select(*expense_columns, func.sum(ReimbursementAllocation.amount_cents))
            .select_from(ReimbursementAllocation)
            .join(
                ExpenseTxn,
                ReimbursementAllocation.expense_transaction_id == ExpenseTxn.id,
            )
            .join(
                ReimbursementTxn,
                ReimbursementAllocation.reimbursement_transaction_id
                == ReimbursementTxn.id,
            )
        )
        if by_tag:
            reimbursed_stmt = reimbursed_stmt.join(
                transaction_tags, transaction_tags.c.transaction_id == ExpenseTxn.id
            )
        reimbursed_stmt = (
            scoped(reimbursed_stmt, ExpenseTxn)
            .where(
                ReimbursementAllocation.user_id == self.user_id,
                ReimbursementTxn.user_id == self.user_id,
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(*expense_columns)
        )
        reimbursed = {
            tuple(row[:-1]): int(row[-1] or 0)
            for row in self.session.execute(reimbursed_stmt)
        }
        return {
            key: max(0, amount - reimbursed.get(key, 0))
            for key, amount in gross.items()
        }

    @staticmethod
    def _month_column(txn):
        return func.strftime(literal_column("'%Y-%m'"), txn.date)

    @staticmethod
    def grid_months(today: date) -> list[date]:
        current = month_start(today.year, today.month)
        return [add_months(current, offset) for offset in range(-12, 1)]

    def month_grid(
        self, kind: str, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        months = self.grid_months(today)
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        start, end = months[0], month_end(today.year, today.month)
        spread = spread_durables and kind != "income"
        shares = self.durable_spread(start, end) if spread else []
        if kind == "tag":
            amounts = self.grouped_amounts(
                TransactionType.expense,
                start,
                end,
                lambda txn: [self._month_column(txn), transaction_tags.c.tag_id],
                by_tag=True,
                exclude_durables=spread,
            )
            for txn, day, share in shares:
                for tag in txn.tags:
                    key = (f"{day:%Y-%m}", tag.id)
                    amounts[key] = amounts.get(key, 0) + share
            tags = self.session.scalars(
                select(Tag)
                .where(
                    Tag.user_id == self.user_id,
                    Tag.is_hidden_from_filters.is_(False),
                )
                .order_by(Tag.name)
            ).all()
            entities = [(tag.id, tag.name, None, tag.archived_at) for tag in tags]
        else:
            category_type = TransactionType(kind)
            amounts = self.grouped_amounts(
                category_type,
                start,
                end,
                lambda txn: [self._month_column(txn), txn.category_id],
                exclude_durables=spread,
            )
            for txn, day, share in shares:
                key = (f"{day:%Y-%m}", txn.category_id)
                amounts[key] = amounts.get(key, 0) + share
            categories = self.session.scalars(
                select(Category)
                .where(
                    Category.user_id == self.user_id,
                    Category.type == category_type,
                )
                .order_by(Category.name)
            ).all()
            entities = [
                (category.id, category.name, category.icon, category.archived_at)
                for category in categories
            ]
        rows = []
        for entity_id, name, icon, archived_at in entities:
            values = [amounts.get((label, entity_id), 0) for label in labels]
            if archived_at is not None and not any(values):
                continue
            rows.append(
                {"id": entity_id, "name": name, "icon": icon, "values_cents": values}
            )
        rows.sort(key=lambda row: (-sum(row["values_cents"]), row["name"]))
        return {"months": labels, "current_month": labels[-1], "rows": rows}

    def recurring_split(
        self, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        months = self.grid_months(today)
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        start, end = months[0], month_end(today.year, today.month)
        amounts = self.grouped_amounts(
            TransactionType.expense,
            start,
            end,
            lambda txn: [self._month_column(txn), txn.origin_rule_id.is_not(None)],
            exclude_durables=spread_durables,
        )
        for txn, day, share in (
            self.durable_spread(start, end) if spread_durables else []
        ):
            key = (f"{day:%Y-%m}", txn.origin_rule_id is not None)
            amounts[key] = amounts.get(key, 0) + share
        return {
            "months": labels,
            "current_month": labels[-1],
            "rows": [
                {
                    "month": label,
                    "recurring_cents": amounts.get((label, True), 0),
                    "other_cents": amounts.get((label, False), 0),
                }
                for label in labels
            ],
        }

    def day_calendar(
        self, *, today: date, spread_durables: bool = False
    ) -> dict[str, object]:
        start = today - timedelta(days=53 * 7 - 1)
        amounts = self.grouped_amounts(
            TransactionType.expense,
            start,
            today,
            lambda txn: [txn.date],
            recurring=False,
            exclude_durables=spread_durables,
        )
        for txn, day, share in (
            self.durable_spread(start, today) if spread_durables else []
        ):
            if txn.origin_rule_id is None:
                amounts[(day,)] = amounts.get((day,), 0) + share
        weekday_totals = [0] * 7
        weekday_counts = [0] * 7
        for offset in range((today - start).days + 1):
            weekday_counts[(start + timedelta(days=offset)).weekday()] += 1
        for (day,), amount in amounts.items():
            weekday_totals[day.weekday()] += amount
        total = sum(weekday_totals)
        return {
            "start": start,
            "end": today,
            "days": [
                {"date": day, "amount_cents": amount}
                for (day,), amount in sorted(amounts.items())
                if amount > 0
            ],
            "weekday_avg_cents": [
                round(weekday_totals[index] / weekday_counts[index])
                for index in range(7)
            ],
            "weekend_share": (
                (weekday_totals[5] + weekday_totals[6]) / total if total else 0.0
            ),
        }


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
            date(int(row.year), int(row.month), 1): int(row.count)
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
                # A durable purchase is a one-off already paid; it is not a habit.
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
            # Rules that occur at least monthly use their monthly average; longer
            # intervals subtract only in the months they actually occur.
            if rule.interval_unit == IntervalUnit.day and interval_count <= 31:
                monthly = int(amount * 30.44 / interval_count)
            elif rule.interval_unit == IntervalUnit.week and interval_count <= 4:
                monthly = int(amount * 4.35 / interval_count)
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
        # A month's weight halves every six months, so recent changes count more.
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
            # The largest month counts as the next largest, so a one-off purchase
            # does not repeat in every forecast month.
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
        # Each month's error when it is predicted only from the months before it.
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
            # The base amount is itself an estimate, and its error repeats in
            # every month of the path. A base fitted from months that ran high
            # forecasts too high, so its error lowers actual minus forecast.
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
        recurring_rows: list[dict[str, object]],
        variable_income_cents: int,
        variable_expense_cents: int,
        one_time_rows: list[dict[str, object]],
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

    def _project(  # noqa: C901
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
        summary_only: bool = False,
    ) -> dict[str, object]:
        modified_rule_amounts = modified_rule_amounts or {}
        one_time_events = one_time_events or {}
        fx_quotes: dict[date, FxQuote] = {}

        if month_starts and any(
            rule.currency_code == CurrencyCode.usd for rule in rules
        ):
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
            if fx_dates:
                fx_quotes = FxRateService(self.session).resolve_usd_to_eur_quotes(
                    fx_dates,
                    allow_stale_cache=True,
                    allow_static_fallback=True,
                )

        months: list[dict[str, object]] = []
        balance = int(start_balance_cents)
        first_negative_index: int | None = None
        total_net = 0

        current_month_start = month_start(today.year, today.month)
        current_month_end = month_end(today.year, today.month)
        remaining_start = today + date.resolution
        remaining_days = max(0, (current_month_end - today).days)
        current_recurring_rows: list[dict[str, object]] = []
        current_income = 0
        current_expenses = 0
        if remaining_days:
            for rule in rules:
                occurrence = rule.next_occurrence
                while occurrence <= current_month_end:
                    if rule.end_date is not None and occurrence > rule.end_date:
                        break
                    if occurrence > today:
                        amount = int(rule.amount_cents)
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
                        current_recurring_rows.append(
                            {
                                "rule_id": rule.source_rule_id,
                                "name": rule.name,
                                "type": rule.type.value,
                                "amount_cents": amount,
                                "occurrence_date": occurrence.isoformat(),
                                "category_id": rule.category_id,
                                "category_name": rule.category_name,
                            }
                        )
                        if rule.type == TransactionType.income:
                            current_income += amount
                        else:
                            current_expenses += amount
                    next_occurrence = next_date_in_range(rule, occurrence)
                    if next_occurrence is None or next_occurrence <= occurrence:
                        break
                    occurrence = next_occurrence
                rule.next_occurrence = occurrence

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

        current_one_time_rows = [
            {
                "name": event.name,
                "type": event.type.value,
                "amount_cents": event.amount_cents,
            }
            for event in one_time_events.get(current_month_start, [])
        ]
        for row in current_one_time_rows:
            if row["type"] == TransactionType.income.value:
                current_income += int(row["amount_cents"])
            else:
                current_expenses += int(row["amount_cents"])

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
        if current_minimum < 0:
            first_negative_index = 0
        balance += current_month_net

        for index, month_bucket in enumerate(month_starts):
            month_open_balance = balance
            month_end_date = month_end(month_bucket.year, month_bucket.month)
            recurring_rows: list[dict[str, object]] = []
            variable_rows: list[dict[str, object]] = []
            variable_income_rows: list[dict[str, object]] = []
            one_time_rows: list[dict[str, object]] = []
            income = 0
            expenses = 0

            for rule in rules:
                occurrence = rule.next_occurrence
                while occurrence <= month_end_date:
                    if rule.end_date is not None and occurrence > rule.end_date:
                        break
                    if occurrence >= month_bucket:
                        amount = int(rule.amount_cents)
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
                        if not summary_only:
                            recurring_rows.append(
                                {
                                    "rule_id": rule.source_rule_id,
                                    "name": rule.name,
                                    "type": rule.type.value,
                                    "amount_cents": amount,
                                    "occurrence_date": occurrence.isoformat(),
                                    "category_id": rule.category_id,
                                    "category_name": rule.category_name,
                                }
                            )
                        if rule.type == TransactionType.income:
                            income += amount
                        else:
                            expenses += amount

                    next_occurrence = next_date_in_range(rule, occurrence)
                    if next_occurrence is None or next_occurrence <= occurrence:
                        break
                    occurrence = next_occurrence

                rule.next_occurrence = occurrence

            if mode == "full":
                expense_factor = variable_model.expense_factors[month_bucket.month]
                for value in variable_estimates.values():
                    amount = int(round(value.amount_cents * expense_factor))
                    if amount <= 0:
                        continue
                    if not summary_only:
                        variable_rows.append(
                            {
                                "category_id": value.category_id,
                                "name": value.name,
                                "icon": value.icon,
                                "amount_cents": amount,
                            }
                        )
                    expenses += amount

                income_factor = variable_model.income_factors[month_bucket.month]
                for value in variable_income_estimates.values():
                    amount = int(round(value.amount_cents * income_factor))
                    if amount <= 0:
                        continue
                    if not summary_only:
                        variable_income_rows.append(
                            {
                                "category_id": value.category_id,
                                "name": value.name,
                                "icon": value.icon,
                                "amount_cents": amount,
                            }
                        )
                    income += amount

            for event in one_time_events.get(month_bucket, []):
                if not summary_only:
                    one_time_rows.append(
                        {
                            "name": event.name,
                            "type": event.type.value,
                            "amount_cents": event.amount_cents,
                        }
                    )
                if event.type == TransactionType.income:
                    income += event.amount_cents
                else:
                    expenses += event.amount_cents

            end_balance = balance + income - expenses
            net = income - expenses
            total_net += net
            minimum_balance = self._minimum_balance(
                start_balance_cents=month_open_balance,
                start_date=month_bucket,
                end_date=month_end_date,
                recurring_rows=recurring_rows,
                variable_income_cents=sum(
                    int(row["amount_cents"]) for row in variable_income_rows
                ),
                variable_expense_cents=sum(
                    int(row["amount_cents"]) for row in variable_rows
                ),
                one_time_rows=one_time_rows,
            )
            if first_negative_index is None and minimum_balance < 0:
                first_negative_index = index + 1

            if not summary_only:
                months.append(
                    {
                        "month": month_bucket.isoformat()[:7],
                        "projected_income_cents": income,
                        "projected_expenses_cents": expenses,
                        "projected_net_cents": net,
                        "end_balance_cents": end_balance,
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
                )
            balance = end_balance

        interval_available = mode == "full" and bool(prediction_paths) and bool(months)
        if interval_available:
            current_fraction = remaining_days / monthrange(today.year, today.month)[1]
            simulated_by_month: list[list[int]] = [[] for _ in months]
            for path in prediction_paths:
                cumulative_residual = int(round(path[0] * current_fraction))
                for index, month in enumerate(months):
                    cumulative_residual += path[index + 1]
                    simulated_by_month[index].append(
                        int(month["end_balance_cents"]) + cumulative_residual
                    )
            for month, simulated in zip(months, simulated_by_month, strict=True):
                central = int(month["end_balance_cents"])
                month["end_balance_p10_cents"] = min(
                    central, self._percentile(simulated, 0.10)
                )
                month["end_balance_p90_cents"] = max(
                    central, self._percentile(simulated, 0.90)
                )

        month_count = len(month_starts)
        avg_monthly_net = int(round(total_net / month_count)) if month_count else 0
        final_month = months[-1] if months else None
        risk_months_until_negative = None
        if current_minimum < 0:
            risk_months_until_negative = 0
        elif interval_available:
            risk_months_until_negative = next(
                (
                    index + 1
                    for index, month in enumerate(months)
                    if int(month["end_balance_p10_cents"]) < 0
                ),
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
                    int(final_month["end_balance_p10_cents"])
                    if interval_available and final_month
                    else None
                ),
                "projected_balance_p90_cents": (
                    int(final_month["end_balance_p90_cents"])
                    if interval_available and final_month
                    else None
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
        # Each change holds from its month until a later one; in the same month
        # the one listed last wins (the sort keeps list order for ties).
        for changes in modified_rule_amounts.values():
            changes.sort(key=lambda change: change[0])

        return (
            rules,
            variable_estimates,
            modified_rule_amounts,
            one_time_events,
            labels,
        )

    def forecast(self, *, horizon: int, mode: str) -> dict[str, object]:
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

    def backtest(self, *, today: date | None = None) -> dict[str, object]:
        today = today or local_today()
        history = self._load_variable_history(today=today)
        months = history.months
        net = [
            history.income_totals[month] - history.expense_totals[month]
            for month in months
        ]
        residuals = self._out_of_sample_residuals(history)
        # Per horizon: model errors, 12-month average errors, same month last
        # year errors, and whether the 80% range held the actual balance change.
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

    def scenario(self, *, payload: ForecastScenarioIn, mode: str) -> dict[str, object]:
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
        monthly_delta = [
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
        by_modification = []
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
                tuple[object, ...], tuple[int, int, list[dict[str, object]]]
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
                    single_monthly_delta = [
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


class CSVService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def _category_lookup(self) -> dict[tuple[TransactionType, str], int]:
        stmt = select(Category.id, Category.type, Category.name).where(
            Category.user_id == self.user_id, Category.archived_at.is_(None)
        )
        lookup: dict[tuple[TransactionType, str], int] = {}
        for row in self.session.execute(stmt):
            lookup[(row.type, row.name.lower())] = row.id
        return lookup

    def preview(
        self, content: str, *, max_rows: int | None = None
    ) -> tuple[list[dict[str, object]], list[str]]:
        rows, errors = parse_csv(content, max_rows=max_rows)
        lookup = self._category_lookup()
        preview_rows: list[dict[str, object]] = []
        for row in rows:
            category_id = lookup.get((row.type, row.category.lower()))
            if not category_id:
                errors.append(
                    translate(
                        "Row {value}: Missing category '{value2}' for {value3}",
                        value=row.row_number,
                        value2=row.category,
                        value3=row.type.value,
                    )
                )
            if row.is_reimbursement and row.type != TransactionType.income:
                errors.append(
                    translate(
                        "Row {value}: IsReimbursement can only be set for income transactions",
                        value=row.row_number,
                    )
                )
            if row.amount_cents > MAX_AMOUNT_CENTS:
                errors.append(
                    translate("Row {value}: Amount is too large", value=row.row_number)
                )
            if not MIN_LEDGER_DATE <= row.date <= MAX_LEDGER_DATE:
                errors.append(
                    translate(
                        "Row {value}: Date must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                        value=row.row_number,
                        MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                        MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                    )
                )
            preview_rows.append(
                {
                    "date": row.date,
                    "type": row.type.value,
                    "is_reimbursement": row.is_reimbursement,
                    "amount_cents": row.amount_cents,
                    "category": row.category,
                    "title": row.title,
                    "description": row.description,
                    "category_id": category_id,
                }
            )
        return preview_rows, errors

    def commit(self, content: str, *, max_rows: int | None = None) -> int:
        preview_rows, errors = self.preview(content, max_rows=max_rows)
        if errors:
            raise ValueError("; ".join(errors))
        dates = set()
        rule_service = RuleService(self.session, self.user_id)
        # Bounds the whole import, which holds the database write lock meanwhile.
        regex_budget = RegexBudget(get_settings().rule_regex_timeout_seconds * 60)
        months: set[tuple[int, int]] = set()
        for row in preview_rows:
            txn_type = TransactionType(row["type"])
            txn = Transaction(
                user_id=self.user_id,
                date=row["date"],
                occurred_at=datetime.combine(row["date"], time(12, 0)),
                type=txn_type,
                is_reimbursement=bool(row["is_reimbursement"])
                if txn_type == TransactionType.income
                else False,
                amount_cents=row["amount_cents"],
                category_id=row["category_id"],
                title=row["title"],
                description=row["description"],
            )
            self.session.add(txn)
            rule_service.apply_rules(txn, regex_budget=regex_budget)
            dates.add(row["date"])
            months.add((row["date"].year, row["date"].month))
        self.session.flush()
        for y, m in months:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        metrics = MetricsService(self.session, self.user_id)
        for txn_date in dates:
            period = Period("transaction", txn_date, txn_date)
            metrics._invalidate_period_cache(period)
        self.session.commit()
        return len(preview_rows)

    def export(self, transactions: list[Transaction]) -> str:
        return export_transactions(transactions)


class ReportService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()
        self.metrics_service = MetricsService(session, self.user_id)
        self.txn_service = TransactionService(session, self.user_id)
        self.rule_service = RecurringRuleService(session, self.user_id)

    def gather_data(self, options: ReportOptions) -> dict[str, object]:  # noqa: C901
        period = Period("report", options.start, options.end)
        data: dict[str, object] = {
            "period": period,
            "options": options,
        }

        kpis = None
        wants_overview = "summary" in options.sections or "kpis" in options.sections
        if wants_overview:
            if options.transaction_type is None and options.category_ids is None:
                kpis = self.metrics_service.kpis(
                    period,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
            else:
                income = 0
                expenses = 0

                if options.transaction_type in (None, TransactionType.income):
                    income_stmt = select(
                        func.coalesce(
                            func.sum(Transaction.amount_cents),
                            0,
                        ).label("income")
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.income,
                        Transaction.is_reimbursement.is_(False),
                        Transaction.date.between(options.start, options.end),
                    )
                    if options.category_ids:
                        income_stmt = income_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    income_stmt = _apply_transaction_tag_scope(
                        income_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    income = int(self.session.execute(income_stmt).scalar_one() or 0)

                if options.transaction_type in (None, TransactionType.expense):
                    expense_stmt = select(
                        func.coalesce(
                            func.sum(Transaction.amount_cents),
                            0,
                        ).label("expenses")
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.expense,
                        Transaction.date.between(options.start, options.end),
                    )
                    if options.category_ids:
                        expense_stmt = expense_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    expense_stmt = _apply_transaction_tag_scope(
                        expense_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    expense_gross = int(
                        self.session.execute(expense_stmt).scalar_one() or 0
                    )

                    ExpenseTxn = aliased(Transaction)
                    ReimbursementTxn = aliased(Transaction)
                    reimb_stmt = (
                        select(
                            func.coalesce(
                                func.sum(ReimbursementAllocation.amount_cents), 0
                            )
                        )
                        .join(
                            ExpenseTxn,
                            ReimbursementAllocation.expense_transaction_id
                            == ExpenseTxn.id,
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
                            ExpenseTxn.date.between(options.start, options.end),
                            ReimbursementTxn.deleted_at.is_(None),
                            ReimbursementTxn.type == TransactionType.income,
                            ReimbursementTxn.is_reimbursement.is_(True),
                        )
                    )
                    if options.category_ids:
                        reimb_stmt = reimb_stmt.where(
                            ExpenseTxn.category_id.in_(options.category_ids)
                        )
                    reimb_stmt = _apply_transaction_tag_scope(
                        reimb_stmt,
                        ExpenseTxn,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )
                    reimbursed = int(self.session.execute(reimb_stmt).scalar_one() or 0)
                    expenses = max(0, expense_gross - reimbursed)

                kpis = {
                    "income": income,
                    "expenses": expenses,
                    "balance": income - expenses,
                }

        if wants_overview:
            assert kpis is not None
            net_change = int(kpis["income"]) - int(kpis["expenses"])
            has_account_scope = (
                options.transaction_type is None
                and options.category_ids is None
                and not options.tag_ids
                and not options.excluded_tag_ids
            )
            data["summary"] = {
                "period": period,
                "total_income": kpis["income"],
                "total_expenses": kpis["expenses"],
                "net_change": net_change,
                "closing_balance": (
                    int(kpis["balance"]) if has_account_scope else None
                ),
            }

        if "category_breakdown" in options.sections:
            breakdown_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            # Every category, so the rows add up to the total and to 100 %.
            breakdown = self.metrics_service.category_breakdown(
                period,
                breakdown_type,
                category_ids=options.category_ids,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
                limit=None,
            )
            data["category_breakdown"] = breakdown

        if "top_categories" in options.sections:
            breakdown_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            breakdown = self.metrics_service.category_breakdown(
                period,
                breakdown_type,
                category_ids=options.category_ids,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
            )
            if not ("category_breakdown" in options.sections and len(breakdown) <= 5):
                data["top_categories"] = breakdown[:5]

        if "trend" in options.sections:
            trend_type = (
                options.transaction_type
                if options.transaction_type is not None
                else TransactionType.expense
            )
            if trend_type == TransactionType.income:
                stmt = (
                    select(Transaction.date, func.sum(Transaction.amount_cents))
                    .where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.income,
                        Transaction.is_reimbursement.is_(False),
                        Transaction.date.between(options.start, options.end),
                    )
                    .group_by(Transaction.date)
                    .order_by(Transaction.date)
                )
                if options.category_ids:
                    stmt = stmt.where(Transaction.category_id.in_(options.category_ids))
                stmt = _apply_transaction_tag_scope(
                    stmt,
                    Transaction,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                rows = self.session.execute(stmt).all()
                data["trend"] = [
                    {"date": row[0], "amount_cents": int(row[1] or 0)} for row in rows
                ]
            else:
                gross_stmt = (
                    select(
                        Transaction.date,
                        func.sum(Transaction.amount_cents).label("gross"),
                    )
                    .where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.type == TransactionType.expense,
                        Transaction.date.between(options.start, options.end),
                    )
                    .group_by(Transaction.date)
                    .order_by(Transaction.date)
                )
                if options.category_ids:
                    gross_stmt = gross_stmt.where(
                        Transaction.category_id.in_(options.category_ids)
                    )
                gross_stmt = _apply_transaction_tag_scope(
                    gross_stmt,
                    Transaction,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                gross_rows = self.session.execute(gross_stmt).all()
                gross_map = {row[0]: int(row.gross or 0) for row in gross_rows}

                ExpenseTxn = aliased(Transaction)
                ReimbursementTxn = aliased(Transaction)
                reimb_stmt = (
                    select(
                        ExpenseTxn.date,
                        func.coalesce(
                            func.sum(ReimbursementAllocation.amount_cents), 0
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
                        ExpenseTxn.date.between(options.start, options.end),
                        ReimbursementTxn.deleted_at.is_(None),
                        ReimbursementTxn.type == TransactionType.income,
                        ReimbursementTxn.is_reimbursement.is_(True),
                    )
                    .group_by(ExpenseTxn.date)
                )
                if options.category_ids:
                    reimb_stmt = reimb_stmt.where(
                        ExpenseTxn.category_id.in_(options.category_ids)
                    )
                reimb_stmt = _apply_transaction_tag_scope(
                    reimb_stmt,
                    ExpenseTxn,
                    tag_ids=options.tag_ids,
                    excluded_tag_ids=options.excluded_tag_ids,
                )
                reimb_rows = self.session.execute(reimb_stmt).all()
                reimb_map = {row[0]: int(row.reimbursed or 0) for row in reimb_rows}

                dates = sorted(set(gross_map.keys()) | set(reimb_map.keys()))
                data["trend"] = [
                    {
                        "date": d,
                        "amount_cents": max(
                            0, gross_map.get(d, 0) - reimb_map.get(d, 0)
                        ),
                    }
                    for d in dates
                ]

        if "recent_transactions" in options.sections:
            sort_order = options.transactions_sort
            if options.show_running_balance:
                sort_order = "oldest"

            stmt = (
                select(Transaction)
                .options(joinedload(Transaction.category))
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.date.between(options.start, options.end),
                )
            )
            if options.transaction_type is not None:
                stmt = stmt.where(Transaction.type == options.transaction_type)
            if options.category_ids:
                stmt = stmt.where(Transaction.category_id.in_(options.category_ids))
            stmt = _apply_transaction_tag_scope(
                stmt,
                Transaction,
                tag_ids=options.tag_ids,
                excluded_tag_ids=options.excluded_tag_ids,
            )
            if sort_order == "newest":
                stmt = stmt.order_by(
                    Transaction.occurred_at.desc(), Transaction.id.desc()
                )
            else:
                stmt = stmt.order_by(
                    Transaction.occurred_at.asc(), Transaction.id.asc()
                )

            transactions = self.session.scalars(stmt).all()
            use_account_ledger = (
                options.transaction_type is None
                and not options.category_ids
                and not options.tag_ids
                and not options.excluded_tag_ids
            )
            self.txn_service.hydrate_reimbursement_totals(transactions)
            if not use_account_ledger:
                transactions = [
                    txn
                    for txn in transactions
                    if not (txn.type == TransactionType.income and txn.is_reimbursement)
                ]
                for txn in transactions:
                    amount = (
                        txn.net_amount_cents
                        if txn.type == TransactionType.expense
                        else txn.amount_cents
                    )
                    setattr(txn, "report_amount_cents", int(amount))
            else:
                for txn in transactions:
                    setattr(txn, "report_amount_cents", int(txn.amount_cents))

            if options.show_running_balance:
                use_account_balance = use_account_ledger
                if use_account_balance:
                    balance_service = BalanceAnchorService(self.session, self.user_id)
                    start_dt = datetime.combine(options.start, time.min)
                    opening_balance = balance_service.balance_as_of(
                        start_dt - timedelta(seconds=1)
                    )
                    anchors = self.session.scalars(
                        select(BalanceAnchor)
                        .where(
                            BalanceAnchor.user_id == self.user_id,
                            BalanceAnchor.as_of_at.between(
                                datetime.combine(options.start, time.min),
                                datetime.combine(options.end, time.max),
                            ),
                        )
                        .order_by(BalanceAnchor.as_of_at.asc(), BalanceAnchor.id.asc())
                    ).all()
                    next_anchor_idx = 0
                else:
                    # Reimbursement income is left out, as in the rows below:
                    # it is already netted from the expenses it covers.
                    opening_stmt = select(
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        and_(
                                            Transaction.type == TransactionType.income,
                                            Transaction.is_reimbursement.is_(False),
                                        ),
                                        Transaction.amount_cents,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("income"),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        Transaction.type == TransactionType.expense,
                                        Transaction.amount_cents,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("expenses"),
                    ).where(
                        Transaction.user_id == self.user_id,
                        Transaction.deleted_at.is_(None),
                        Transaction.date < options.start,
                    )
                    if options.transaction_type is not None:
                        opening_stmt = opening_stmt.where(
                            Transaction.type == options.transaction_type
                        )
                    if options.category_ids:
                        opening_stmt = opening_stmt.where(
                            Transaction.category_id.in_(options.category_ids)
                        )
                    opening_stmt = _apply_transaction_tag_scope(
                        opening_stmt,
                        Transaction,
                        tag_ids=options.tag_ids,
                        excluded_tag_ids=options.excluded_tag_ids,
                    )

                    opening_row = self.session.execute(opening_stmt).one()
                    opening_income = int(opening_row.income)
                    opening_expenses = int(opening_row.expenses)
                    if options.transaction_type != TransactionType.income:
                        ExpenseTxn = aliased(Transaction)
                        ReimbursementTxn = aliased(Transaction)
                        opening_reimbursed_stmt = (
                            select(
                                func.coalesce(
                                    func.sum(ReimbursementAllocation.amount_cents), 0
                                )
                            )
                            .join(
                                ExpenseTxn,
                                ReimbursementAllocation.expense_transaction_id
                                == ExpenseTxn.id,
                            )
                            .join(
                                ReimbursementTxn,
                                ReimbursementAllocation.reimbursement_transaction_id
                                == ReimbursementTxn.id,
                            )
                            .where(
                                ReimbursementAllocation.user_id == self.user_id,
                                ExpenseTxn.user_id == self.user_id,
                                ExpenseTxn.deleted_at.is_(None),
                                ExpenseTxn.type == TransactionType.expense,
                                ExpenseTxn.date < options.start,
                                ReimbursementTxn.user_id == self.user_id,
                                ReimbursementTxn.deleted_at.is_(None),
                                ReimbursementTxn.type == TransactionType.income,
                                ReimbursementTxn.is_reimbursement.is_(True),
                            )
                        )
                        if options.category_ids:
                            opening_reimbursed_stmt = opening_reimbursed_stmt.where(
                                ExpenseTxn.category_id.in_(options.category_ids)
                            )
                        opening_reimbursed_stmt = _apply_transaction_tag_scope(
                            opening_reimbursed_stmt,
                            ExpenseTxn,
                            tag_ids=options.tag_ids,
                            excluded_tag_ids=options.excluded_tag_ids,
                        )
                        opening_reimbursed = int(
                            self.session.execute(opening_reimbursed_stmt).scalar_one()
                            or 0
                        )
                        opening_expenses = max(0, opening_expenses - opening_reimbursed)
                    opening_balance = opening_income - opening_expenses
                data["opening_balance_cents"] = opening_balance

                running = opening_balance
                anchor_at: datetime | None = None
                for txn in transactions:
                    if use_account_balance:
                        while (
                            next_anchor_idx < len(anchors)
                            and anchors[next_anchor_idx].as_of_at <= txn.occurred_at
                        ):
                            running = int(anchors[next_anchor_idx].balance_cents)
                            anchor_at = anchors[next_anchor_idx].as_of_at
                            next_anchor_idx += 1
                    # A snapshot already includes transactions at its own time.
                    if txn.occurred_at != anchor_at:
                        if txn.type == TransactionType.income:
                            running += txn.report_amount_cents
                        else:
                            running -= txn.report_amount_cents
                    setattr(txn, "running_balance_cents", running)
            data["recent_transactions"] = transactions
            if options.include_category_subtotals and transactions:
                totals: dict[tuple[str, TransactionType], int] = {}
                for txn in transactions:
                    name = txn.category.name if txn.category else "Uncategorized"
                    key = (name, txn.type)
                    totals[key] = totals.get(key, 0) + txn.report_amount_cents
                subtotals = [
                    {
                        "name": name,
                        "type": txn_type,
                        "amount_cents": amount,
                    }
                    for (name, txn_type), amount in totals.items()
                ]
                subtotals.sort(key=lambda row: row["amount_cents"], reverse=True)
                data["category_subtotals"] = subtotals

        if "recurring_upcoming" in options.sections:
            end_date = options.end + timedelta(days=30)
            upcoming_rules = []
            today = local_today()
            for rule in self.rule_service.list_all():
                if (
                    rule.auto_post
                    and rule.next_occurrence <= end_date
                    and not self.rule_service.has_ended(rule, today)
                ):
                    upcoming_rules.append(rule)
            data["recurring_upcoming"] = upcoming_rules

        # The PDF names its filters under the period.
        def names(model: type[Category] | type[Tag], ids: list[int]) -> list[str]:
            if not ids:
                return []
            return list(
                self.session.scalars(
                    select(model.name)
                    .where(model.user_id == self.user_id, model.id.in_(ids))
                    .order_by(model.name)
                )
            )

        data["category_names"] = names(Category, options.category_ids or [])
        data["tag_names"] = names(Tag, options.tag_ids)
        data["excluded_tag_names"] = names(Tag, options.excluded_tag_ids)
        return data


class BudgetService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def list_templates(
        self, *, frequency: Optional[BudgetFrequency] = None
    ) -> list[BudgetTemplate]:
        stmt = (
            select(BudgetTemplate)
            .options(joinedload(BudgetTemplate.category))
            .where(BudgetTemplate.user_id == self.user_id)
            .order_by(
                BudgetTemplate.frequency.asc(),
                BudgetTemplate.category_id.is_(None).desc(),
                BudgetTemplate.starts_on.desc(),
                BudgetTemplate.id.desc(),
            )
        )
        if frequency:
            stmt = stmt.where(BudgetTemplate.frequency == frequency)
        return self.session.scalars(stmt).all()

    def upsert_template(self, data: BudgetTemplateIn) -> BudgetTemplate:
        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        stmt = select(BudgetTemplate).where(
            BudgetTemplate.user_id == self.user_id,
            BudgetTemplate.frequency == data.frequency,
            BudgetTemplate.starts_on == data.starts_on,
            BudgetTemplate.category_id.is_(None)
            if data.category_id is None
            else BudgetTemplate.category_id == data.category_id,
        )
        existing = self.session.scalar(stmt)
        if existing:
            existing.amount_cents = data.amount_cents
            existing.ends_on = data.ends_on
            self.session.commit()
            self.session.refresh(existing)
            log_event(
                logger,
                logging.INFO,
                "budget_template_upserted",
                template_id=existing.id,
                frequency=existing.frequency.value,
                category_id=existing.category_id,
                amount_cents=existing.amount_cents,
                operation="update",
            )
            return existing

        tmpl = BudgetTemplate(
            user_id=self.user_id,
            frequency=data.frequency,
            category_id=data.category_id,
            amount_cents=data.amount_cents,
            starts_on=data.starts_on,
            ends_on=data.ends_on,
        )
        self.session.add(tmpl)
        self.session.commit()
        self.session.refresh(tmpl)
        log_event(
            logger,
            logging.INFO,
            "budget_template_upserted",
            template_id=tmpl.id,
            frequency=tmpl.frequency.value,
            category_id=tmpl.category_id,
            amount_cents=tmpl.amount_cents,
            operation="create",
        )
        return tmpl

    def apply_template_from(
        self, data: BudgetTemplateApplyFromIn, *, commit: bool = True
    ) -> BudgetTemplate:
        if data.frequency == BudgetFrequency.monthly and data.starts_on.day != 1:
            raise ValueError("Monthly budgets must start on the first of a month")
        if data.frequency == BudgetFrequency.yearly and (
            data.starts_on.month != 1 or data.starts_on.day != 1
        ):
            raise ValueError("Yearly budgets must start on January 1")

        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        category_filter = (
            BudgetTemplate.category_id.is_(None)
            if data.category_id is None
            else BudgetTemplate.category_id == data.category_id
        )
        existing = self.session.scalar(
            select(BudgetTemplate).where(
                BudgetTemplate.user_id == self.user_id,
                BudgetTemplate.frequency == data.frequency,
                BudgetTemplate.starts_on == data.starts_on,
                category_filter,
            )
        )
        if existing:
            existing.amount_cents = data.amount_cents
            template = existing
            operation = "update"
        else:
            active = self.session.scalar(
                select(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.frequency == data.frequency,
                    BudgetTemplate.starts_on < data.starts_on,
                    (
                        BudgetTemplate.ends_on.is_(None)
                        | (BudgetTemplate.ends_on >= data.starts_on)
                    ),
                    category_filter,
                )
                .order_by(BudgetTemplate.starts_on.desc(), BudgetTemplate.id.desc())
            )
            next_template = self.session.scalar(
                select(BudgetTemplate)
                .where(
                    BudgetTemplate.user_id == self.user_id,
                    BudgetTemplate.frequency == data.frequency,
                    BudgetTemplate.starts_on > data.starts_on,
                    category_filter,
                )
                .order_by(BudgetTemplate.starts_on.asc(), BudgetTemplate.id.asc())
            )

            ends_on = active.ends_on if active else None
            if next_template:
                next_boundary = next_template.starts_on - timedelta(days=1)
                if ends_on is None or ends_on > next_boundary:
                    ends_on = next_boundary
            if active:
                active.ends_on = data.starts_on - timedelta(days=1)

            template = BudgetTemplate(
                user_id=self.user_id,
                frequency=data.frequency,
                category_id=data.category_id,
                amount_cents=data.amount_cents,
                starts_on=data.starts_on,
                ends_on=ends_on,
            )
            self.session.add(template)
            operation = "create"

        if data.frequency == BudgetFrequency.monthly:
            self.session.execute(
                delete(BudgetOverride).where(
                    BudgetOverride.user_id == self.user_id,
                    BudgetOverride.year == data.starts_on.year,
                    BudgetOverride.month == data.starts_on.month,
                    BudgetOverride.category_id.is_(None)
                    if data.category_id is None
                    else BudgetOverride.category_id == data.category_id,
                )
            )

        if commit:
            self.session.commit()
            self.session.refresh(template)
        else:
            self.session.flush()
        log_event(
            logger,
            logging.INFO,
            "budget_template_applied_from",
            template_id=template.id,
            frequency=template.frequency.value,
            category_id=template.category_id,
            amount_cents=template.amount_cents,
            starts_on=template.starts_on.isoformat(),
            operation=operation,
        )
        return template

    def delete_template(self, template_id: int) -> None:
        tmpl = self.session.get(BudgetTemplate, template_id)
        if not tmpl or tmpl.user_id != self.user_id:
            raise ValueError("Template not found")
        self.session.delete(tmpl)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "budget_template_deleted",
            template_id=template_id,
        )

    def upsert_override(
        self, data: BudgetOverrideIn, *, commit: bool = True
    ) -> BudgetOverride:
        if data.category_id is not None:
            category = self.session.get(Category, data.category_id)
            if not category or category.user_id != self.user_id:
                raise ValueError("Category not found")
            if category.type != TransactionType.expense:
                raise ValueError("Budgets can only be set for expense categories")
            if category.archived_at is not None:
                raise ValueError(
                    translate(
                        "{value} is archived. Restore it to change its budget.",
                        value=category.name,
                    )
                )

        stmt = select(BudgetOverride).where(
            BudgetOverride.user_id == self.user_id,
            BudgetOverride.year == data.year,
            BudgetOverride.month == data.month,
            BudgetOverride.category_id.is_(None)
            if data.category_id is None
            else BudgetOverride.category_id == data.category_id,
        )
        existing = self.session.scalar(stmt)
        if existing:
            existing.amount_cents = data.amount_cents
            if commit:
                self.session.commit()
                self.session.refresh(existing)
            log_event(
                logger,
                logging.INFO,
                "budget_override_upserted",
                override_id=existing.id,
                year=existing.year,
                month=existing.month,
                category_id=existing.category_id,
                amount_cents=existing.amount_cents,
                operation="update",
            )
            return existing

        override = BudgetOverride(
            user_id=self.user_id,
            year=data.year,
            month=data.month,
            category_id=data.category_id,
            amount_cents=data.amount_cents,
        )
        self.session.add(override)
        if commit:
            self.session.commit()
            self.session.refresh(override)
        else:
            self.session.flush()
        log_event(
            logger,
            logging.INFO,
            "budget_override_upserted",
            override_id=override.id,
            year=override.year,
            month=override.month,
            category_id=override.category_id,
            amount_cents=override.amount_cents,
            operation="create",
        )
        return override

    def delete_override(self, override_id: int) -> None:
        override = self.session.get(BudgetOverride, override_id)
        if not override or override.user_id != self.user_id:
            raise ValueError("Override not found")
        self.session.delete(override)
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "budget_override_deleted",
            override_id=override_id,
        )

    @dataclass(frozen=True)
    class EffectiveBudget:
        scope_category_id: Optional[int]
        scope_label: str
        amount_cents: int
        source: str  # "override" | "template"
        source_id: int

    @dataclass(frozen=True)
    class RecurringCharge:
        category_id: int
        on: date
        amount_cents: int
        posted: bool

    def _active_templates_for_date(
        self, target: date, *, frequency: BudgetFrequency
    ) -> list[BudgetTemplate]:
        stmt = (
            select(BudgetTemplate)
            .options(joinedload(BudgetTemplate.category))
            .where(
                BudgetTemplate.user_id == self.user_id,
                BudgetTemplate.frequency == frequency,
                BudgetTemplate.starts_on <= target,
                (BudgetTemplate.ends_on.is_(None) | (BudgetTemplate.ends_on >= target)),
            )
            .order_by(
                BudgetTemplate.category_id.is_(None).desc(),
                BudgetTemplate.starts_on.desc(),
                BudgetTemplate.id.desc(),
            )
        )
        return self.session.scalars(stmt).all()

    def effective_budgets_for_month(
        self, year: int, month: int
    ) -> list[EffectiveBudget]:
        month_start_date = month_start(year, month)
        overrides = self.session.scalars(
            select(BudgetOverride)
            .options(joinedload(BudgetOverride.category))
            .where(
                BudgetOverride.user_id == self.user_id,
                BudgetOverride.year == year,
                BudgetOverride.month == month,
            )
        ).all()
        overrides_by_scope = {o.category_id: o for o in overrides}

        templates = self._active_templates_for_date(
            month_start_date, frequency=BudgetFrequency.monthly
        )
        templates_latest: dict[Optional[int], BudgetTemplate] = {}
        for tmpl in templates:
            if tmpl.category_id in templates_latest:
                continue
            templates_latest[tmpl.category_id] = tmpl

        effective: list[BudgetService.EffectiveBudget] = []
        scopes = set(overrides_by_scope.keys()) | set(templates_latest.keys())
        for category_id in sorted(scopes, key=lambda v: (-1 if v is None else v)):
            override = overrides_by_scope.get(category_id)
            if override:
                label = (
                    override.category.name
                    if override.category
                    else translate("Overall")
                )
                effective.append(
                    BudgetService.EffectiveBudget(
                        scope_category_id=category_id,
                        scope_label=label,
                        amount_cents=override.amount_cents,
                        source="override",
                        source_id=override.id,
                    )
                )
                continue
            tmpl = templates_latest.get(category_id)
            if tmpl:
                label = tmpl.category.name if tmpl.category else translate("Overall")
                effective.append(
                    BudgetService.EffectiveBudget(
                        scope_category_id=category_id,
                        scope_label=label,
                        amount_cents=tmpl.amount_cents,
                        source="template",
                        source_id=tmpl.id,
                    )
                )
        return effective

    def spent_by_category_for_month(
        self, year: int, month: int, *, through: Optional[date] = None
    ) -> dict[Optional[int], int]:
        """Spend in the month, counting only days up to `through` when given."""
        start = month_start(year, month)
        end = month_end(year, month)
        if through is not None:
            end = min(end, through)
        gross_stmt = (
            select(
                Transaction.category_id,
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("spent"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
            .group_by(Transaction.category_id)
        )
        gross_by_category = {
            row.category_id: int(row.spent or 0)
            for row in self.session.execute(gross_stmt)
        }

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id,
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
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
                ExpenseTxn.date.between(start, end),
                ~ExpenseTxn.tags.any(Tag.is_hidden_from_budget),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        reimb_by_category = {
            row.category_id: int(row.reimbursed or 0)
            for row in self.session.execute(reimb_stmt)
        }

        net_by_category: dict[Optional[int], int] = {}
        for category_id, gross in gross_by_category.items():
            net_by_category[category_id] = max(
                0, gross - reimb_by_category.get(category_id, 0)
            )
        net_by_category[None] = sum(net_by_category.values())
        return net_by_category

    def recurring_charges_for_month(
        self, year: int, month: int
    ) -> list["BudgetService.RecurringCharge"]:
        """The month's recurring expenses: what rules posted, then what they are
        still scheduled to post. Rules post every date before next_occurrence, so
        the two never overlap."""
        start = month_start(year, month)
        end = month_end(year, month)
        posted_rows = self.session.execute(
            select(
                Transaction.id,
                Transaction.category_id,
                Transaction.date,
                Transaction.amount_cents,
            ).where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.origin_rule_id.is_not(None),
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
        ).all()
        reimbursed = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses([row.id for row in posted_rows])
        charges = [
            BudgetService.RecurringCharge(
                category_id=row.category_id,
                on=row.date,
                amount_cents=max(0, row.amount_cents - reimbursed.get(row.id, 0)),
                posted=True,
            )
            for row in posted_rows
        ]

        # Manual rules post nothing themselves; their spend is entered by hand.
        rules = self.session.scalars(
            select(RecurringRule).where(
                RecurringRule.user_id == self.user_id,
                RecurringRule.type == TransactionType.expense,
                RecurringRule.auto_post.is_(True),
                RecurringRule.next_occurrence <= end,
            )
        ).all()
        scheduled: list[tuple[RecurringRule, date]] = []
        for rule in rules:
            occurrence = rule.next_occurrence
            while occurrence <= end:
                if rule.end_date is not None and occurrence > rule.end_date:
                    break
                if occurrence >= start:
                    scheduled.append((rule, occurrence))
                next_occurrence = next_date_in_range(rule, occurrence)
                if next_occurrence is None or next_occurrence <= occurrence:
                    break
                occurrence = next_occurrence
        usd_dates = {
            occurrence
            for rule, occurrence in scheduled
            if rule.currency_code == CurrencyCode.usd
        }
        fx_quotes = (
            FxRateService(self.session).resolve_usd_to_eur_quotes(
                usd_dates, allow_stale_cache=True, allow_static_fallback=True
            )
            if usd_dates
            else {}
        )
        for rule, occurrence in scheduled:
            amount = int(rule.amount_cents)
            if rule.currency_code == CurrencyCode.usd:
                amount = int(
                    (Decimal(amount) * fx_quotes[occurrence].rate).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
            charges.append(
                BudgetService.RecurringCharge(
                    category_id=rule.category_id,
                    on=occurrence,
                    amount_cents=amount,
                    posted=False,
                )
            )
        return charges

    def progress_for_month(
        self, year: int, month: int, *, as_of: Optional[date] = None
    ) -> dict[Optional[int], dict[str, int]]:
        as_of_date = as_of or local_today()
        effective = self.effective_budgets_for_month(year, month)
        if not effective:
            return {}
        # Spend is counted to the same day as the pace, so a past week or a
        # future-dated expense does not count as spent before its date.
        spent_by_scope = self.spent_by_category_for_month(
            year, month, through=as_of_date
        )
        return self._derive_progress(
            effective,
            spent_by_scope,
            self.recurring_charges_for_month(year, month),
            year,
            month,
            as_of=as_of_date,
        )

    def _derive_progress(
        self,
        effective: list["BudgetService.EffectiveBudget"],
        spent_by_scope: dict[Optional[int], int],
        recurring: list["BudgetService.RecurringCharge"],
        year: int,
        month: int,
        *,
        as_of: Optional[date] = None,
    ) -> dict[Optional[int], dict[str, int]]:
        as_of_date = as_of or local_today()
        days_in_month = monthrange(year, month)[1]
        month_start_date = month_start(year, month)
        month_end_date = month_end(year, month)
        if as_of_date < month_start_date:
            days_elapsed = 0
        elif as_of_date > month_end_date:
            days_elapsed = days_in_month
        else:
            days_elapsed = as_of_date.day
        days_remaining = max(0, days_in_month - days_elapsed)

        progress: dict[Optional[int], dict[str, int]] = {}
        for row in effective:
            spent = spent_by_scope.get(row.scope_category_id, 0)
            remaining = row.amount_cents - spent
            if days_remaining > 0:
                daily_remaining = int(round(remaining / days_remaining))
            else:
                daily_remaining = remaining
            # Recurring spend is fixed for the month, so only the rest of the
            # spend is extrapolated from its daily rate so far.
            in_scope = [
                charge
                for charge in recurring
                if row.scope_category_id in (None, charge.category_id)
            ]
            recurring_posted = sum(
                charge.amount_cents
                for charge in in_scope
                if charge.posted and charge.on <= as_of_date
            )
            recurring_month = sum(charge.amount_cents for charge in in_scope)
            variable_spent = max(0, spent - recurring_posted)
            variable_projected = (
                variable_spent / days_elapsed * days_in_month
                if days_elapsed > 0
                else 0.0
            )
            projected = recurring_month + variable_projected
            projected_total = int(round(projected))
            velocity_ratio = (
                projected / row.amount_cents if row.amount_cents > 0 else 0.0
            )
            progress[row.scope_category_id] = {
                "spent_cents": spent,
                "remaining_cents": remaining,
                "velocity_ratio": velocity_ratio,
                "daily_remaining_cents": daily_remaining,
                "projected_total_cents": projected_total,
                "days_elapsed": days_elapsed,
                "days_remaining": days_remaining,
            }
        return progress

    def burndown_for_month(
        self,
        year: int,
        month: int,
        *,
        scope_category_id: Optional[int] = None,
        compare_year: Optional[int] = None,
        compare_month: Optional[int] = None,
    ) -> dict[str, object]:
        days_in_month = monthrange(year, month)[1]
        start = month_start(year, month)
        end = month_end(year, month)

        def series_and_top_days(
            target_start: date,
            target_end: date,
            target_days: int,
            *,
            include_top_days: bool = False,
        ) -> tuple[list[dict[str, int]], list[dict[str, object]]]:
            stmt = (
                select(Transaction)
                .options(joinedload(Transaction.category))
                .where(
                    Transaction.user_id == self.user_id,
                    Transaction.deleted_at.is_(None),
                    Transaction.type == TransactionType.expense,
                    Transaction.date.between(target_start, target_end),
                    ~Transaction.tags.any(Tag.is_hidden_from_budget),
                )
                .order_by(Transaction.date.asc(), Transaction.id.asc())
            )
            if scope_category_id is not None:
                stmt = stmt.where(Transaction.category_id == scope_category_id)

            transactions = self.session.scalars(stmt).all()
            reimbursed_map = ReimbursementService(
                self.session, self.user_id
            ).reimbursed_totals_for_expenses([txn.id for txn in transactions])

            daily_totals = [0] * target_days
            per_day_transactions: dict[int, list[dict[str, object]]] = {}
            for txn in transactions:
                net_amount = max(
                    0, int(txn.amount_cents) - int(reimbursed_map.get(txn.id, 0))
                )
                day_index = txn.date.day - 1
                daily_totals[day_index] += net_amount
                if include_top_days:
                    items = per_day_transactions.setdefault(
                        txn.date.day,
                        [],
                    )
                    items.append(
                        {
                            "id": txn.id,
                            "title": txn.title or "",
                            "amount_cents": net_amount,
                        }
                    )

            cumulative = 0
            out_series: list[dict[str, int]] = []
            for day in range(1, target_days + 1):
                cumulative += daily_totals[day - 1]
                out_series.append({"day": day, "cumulative_cents": cumulative})

            top_days: list[dict[str, object]] = []
            if include_top_days:
                ranked_days = sorted(
                    per_day_transactions.items(),
                    key=lambda item: sum(int(row["amount_cents"]) for row in item[1]),
                    reverse=True,
                )[:5]
                for day, rows in ranked_days:
                    rows_sorted = sorted(
                        rows,
                        key=lambda row: int(row["amount_cents"]),
                        reverse=True,
                    )
                    top_days.append(
                        {
                            "day": day,
                            "date": (
                                target_start + timedelta(days=day - 1)
                            ).isoformat(),
                            "total_cents": sum(
                                int(row["amount_cents"]) for row in rows_sorted
                            ),
                            "transactions": rows_sorted,
                        }
                    )
            return out_series, top_days

        current_series, top_spending_days = series_and_top_days(
            start,
            end,
            days_in_month,
            include_top_days=True,
        )

        compare_series: list[dict[str, int]] = []
        compare_month_label: Optional[str] = None
        if compare_year is not None and compare_month is not None:
            compare_days_in_month = monthrange(compare_year, compare_month)[1]
            compare_start = month_start(compare_year, compare_month)
            compare_end = month_end(compare_year, compare_month)
            compare_series, _ = series_and_top_days(
                compare_start,
                compare_end,
                compare_days_in_month,
            )
            compare_month_label = f"{compare_year:04d}-{compare_month:02d}"

        effective = self.effective_budgets_for_month(year, month)
        budget_row = next(
            (row for row in effective if row.scope_category_id == scope_category_id),
            None,
        )
        budget_amount = int(budget_row.amount_cents) if budget_row else 0

        return {
            "budget_amount_cents": budget_amount,
            "days_in_month": days_in_month,
            "daily_series": current_series,
            "compare_month": compare_month_label,
            "compare_daily_series": compare_series,
            "top_spending_days": top_spending_days,
        }

    def dashboard_budget_pace(
        self, *, today: Optional[date] = None
    ) -> dict[str, object]:
        current = today or local_today()
        effective = self.effective_budgets_for_month(current.year, current.month)
        overall = next(
            (row for row in effective if row.scope_category_id is None), None
        )
        if overall is None:
            return {}

        recurring = self.recurring_charges_for_month(current.year, current.month)
        spent_by_scope = self.spent_by_category_for_month(
            current.year, current.month, through=current
        )
        overall_progress = self._derive_progress(
            effective,
            spent_by_scope,
            recurring,
            current.year,
            current.month,
            as_of=current,
        ).get(None)
        if overall_progress is None:
            return {}

        sparkline_values: list[float] = []
        for offset in range(6, -1, -1):
            target = current - timedelta(days=offset)
            # Each day's pace uses the spend up to that day.
            row = self._derive_progress(
                effective,
                self.spent_by_category_for_month(
                    current.year, current.month, through=target
                ),
                recurring,
                current.year,
                current.month,
                as_of=target,
            ).get(None)
            sparkline_values.append(float(row["velocity_ratio"]) if row else 0.0)

        sparkline = ",".join(
            f"{value:.4f}".rstrip("0").rstrip(".") for value in sparkline_values
        )
        return {
            "velocity_ratio": float(overall_progress["velocity_ratio"]),
            "projected_cents": int(overall_progress["projected_total_cents"]),
            "budget_cents": int(overall.amount_cents),
            "spent_cents": int(overall_progress["spent_cents"]),
            "remaining_cents": int(overall_progress["remaining_cents"]),
            "daily_remaining_cents": int(overall_progress["daily_remaining_cents"]),
            "days_remaining": int(overall_progress["days_remaining"]),
            "sparkline": sparkline,
        }

    def dashboard_category_budget_overview(
        self, *, today: Optional[date] = None
    ) -> dict[str, object]:
        current = today or local_today()
        effective = self.effective_budgets_for_month(current.year, current.month)
        if not effective:
            return {}
        spent_by_scope = self.spent_by_category_for_month(
            current.year, current.month, through=current
        )
        progress = self._derive_progress(
            effective,
            spent_by_scope,
            self.recurring_charges_for_month(current.year, current.month),
            current.year,
            current.month,
            as_of=current,
        )

        rows = []
        for budget in effective:
            if budget.scope_category_id is None:
                continue
            budget_progress = progress.get(budget.scope_category_id)
            if budget_progress is None:
                continue
            remaining_cents = int(budget_progress["remaining_cents"])
            rows.append(
                {
                    "scope_category_id": budget.scope_category_id,
                    "scope_label": budget.scope_label,
                    "amount_cents": int(budget.amount_cents),
                    "spent_cents": int(budget_progress["spent_cents"]),
                    "remaining_cents": remaining_cents,
                    "velocity_ratio": float(budget_progress["velocity_ratio"]),
                }
            )

        rows.sort(
            key=lambda row: (
                int(row["remaining_cents"]) < 0,
                float(row["velocity_ratio"]),
                -int(row["remaining_cents"]),
            ),
            reverse=True,
        )
        if not rows:
            return {}
        return {
            "total": len(rows),
            "needs_attention": sum(
                int(row["remaining_cents"]) < 0 or float(row["velocity_ratio"]) > 1.1
                for row in rows
            ),
            "priority": rows[0],
            "items": rows[:3],
        }

    def history(self, months: list[date]) -> list[dict[str, object]]:
        """Budget and spend per scope for each month, using the monthly budget logic."""
        labels = [f"{month.year:04d}-{month.month:02d}" for month in months]
        budgets: dict[Optional[int], dict[str, int]] = {}
        spent: dict[str, dict[Optional[int], int]] = {}
        today = local_today()
        for label, month in zip(labels, months, strict=True):
            for row in self.effective_budgets_for_month(month.year, month.month):
                budgets.setdefault(row.scope_category_id, {})[label] = row.amount_cents
            spent[label] = self.spent_by_category_for_month(
                month.year, month.month, through=today
            )

        first_months: dict[Optional[int], str] = {}
        for category_id, starts_on in self.session.execute(
            select(BudgetTemplate.category_id, func.min(BudgetTemplate.starts_on))
            .where(
                BudgetTemplate.user_id == self.user_id,
                BudgetTemplate.frequency == BudgetFrequency.monthly,
            )
            .group_by(BudgetTemplate.category_id)
        ):
            first_months[category_id] = f"{starts_on.year:04d}-{starts_on.month:02d}"
        for category_id, year, month in self.session.execute(
            select(
                BudgetOverride.category_id,
                BudgetOverride.year,
                func.min(BudgetOverride.month),
            )
            .where(BudgetOverride.user_id == self.user_id)
            .group_by(BudgetOverride.category_id, BudgetOverride.year)
        ):
            label = f"{year:04d}-{month:02d}"
            first_months[category_id] = min(first_months.get(category_id, label), label)

        categories = {
            category.id: category
            for category in self.session.scalars(
                select(Category).where(
                    Category.user_id == self.user_id,
                    Category.id.in_([key for key in budgets if key is not None]),
                )
            )
        }
        rows = []
        for category_id, by_month in budgets.items():
            category = categories.get(category_id)
            rows.append(
                {
                    "category_id": category_id,
                    "name": category.name if category else translate("Overall"),
                    "icon": category.icon if category else None,
                    "first_month": first_months.get(category_id),
                    "cells": [
                        {
                            "month": label,
                            "budget_cents": by_month.get(label),
                            "spent_cents": spent[label].get(category_id, 0),
                        }
                        for label in labels
                    ],
                }
            )
        rows.sort(key=lambda row: (row["category_id"] is not None, row["name"]))
        return rows

    def yearly_budgets_for_year(
        self, year: int
    ) -> list["BudgetService.EffectiveBudget"]:
        year_start = date(year, 1, 1)
        templates = self._active_templates_for_date(
            year_start, frequency=BudgetFrequency.yearly
        )
        templates_latest: dict[Optional[int], BudgetTemplate] = {}
        for tmpl in templates:
            if tmpl.category_id in templates_latest:
                continue
            templates_latest[tmpl.category_id] = tmpl

        effective: list[BudgetService.EffectiveBudget] = []
        for category_id in sorted(
            templates_latest.keys(), key=lambda v: (-1 if v is None else v)
        ):
            tmpl = templates_latest[category_id]
            label = tmpl.category.name if tmpl.category else translate("Overall")
            effective.append(
                BudgetService.EffectiveBudget(
                    scope_category_id=category_id,
                    scope_label=label,
                    amount_cents=tmpl.amount_cents,
                    source="template",
                    source_id=tmpl.id,
                )
            )
        return effective

    def spent_by_category_for_year(
        self, year: int, *, through: date
    ) -> dict[Optional[int], int]:
        """Spend in the year, counting only days up to `through`."""
        start = date(year, 1, 1)
        end = min(date(year + 1, 1, 1) - date.resolution, through)
        gross_stmt = (
            select(
                Transaction.category_id,
                func.coalesce(func.sum(Transaction.amount_cents), 0).label("spent"),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == TransactionType.expense,
                Transaction.date.between(start, end),
                ~Transaction.tags.any(Tag.is_hidden_from_budget),
            )
            .group_by(Transaction.category_id)
        )
        gross_by_category = {
            row.category_id: int(row.spent or 0)
            for row in self.session.execute(gross_stmt)
        }

        ExpenseTxn = aliased(Transaction)
        ReimbursementTxn = aliased(Transaction)
        reimb_stmt = (
            select(
                ExpenseTxn.category_id,
                func.coalesce(func.sum(ReimbursementAllocation.amount_cents), 0).label(
                    "reimbursed"
                ),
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
                ExpenseTxn.date.between(start, end),
                ~ExpenseTxn.tags.any(Tag.is_hidden_from_budget),
                ReimbursementTxn.deleted_at.is_(None),
                ReimbursementTxn.type == TransactionType.income,
                ReimbursementTxn.is_reimbursement.is_(True),
            )
            .group_by(ExpenseTxn.category_id)
        )
        reimb_by_category = {
            row.category_id: int(row.reimbursed or 0)
            for row in self.session.execute(reimb_stmt)
        }

        net_by_category: dict[Optional[int], int] = {}
        for category_id, gross in gross_by_category.items():
            net_by_category[category_id] = max(
                0, gross - reimb_by_category.get(category_id, 0)
            )
        net_by_category[None] = sum(net_by_category.values())
        return net_by_category


class DigestService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def weekly_digest(self, *, week_of: Optional[date] = None) -> dict[str, object]:
        reference = week_of or local_today()
        week_start = reference - timedelta(days=reference.weekday())
        week_end = week_start + timedelta(days=6)
        previous_week_start = week_start - timedelta(days=7)
        previous_week_end = week_start - timedelta(days=1)
        trailing_start = week_start - timedelta(days=28)
        trailing_end = week_start - timedelta(days=1)

        txn_service = TransactionService(self.session, self.user_id)
        current_period = Period("week", week_start, week_end)
        previous_period = Period("prev_week", previous_week_start, previous_week_end)
        trailing_period = Period("trailing", trailing_start, trailing_end)
        expense_filter = TransactionFilters(type=TransactionType.expense)

        current_expenses = txn_service.list_for_period(
            current_period,
            expense_filter,
            limit=20_000,
        )
        previous_expenses = txn_service.list_for_period(
            previous_period,
            expense_filter,
            limit=20_000,
        )
        trailing_expenses = txn_service.list_for_period(
            trailing_period,
            expense_filter,
            limit=100_000,
        )

        current_amounts = [
            (txn.date, int(txn.net_amount_cents)) for txn in current_expenses
        ]
        current_total = sum(amount for _, amount in current_amounts)
        # A week in progress compares its days so far with the same weekdays of
        # earlier weeks, never with whole weeks.
        today = local_today()
        compared_days = (
            7 if today < week_start else min(7, (today - week_start).days + 1)
        )
        compared_total = sum(
            amount
            for day, amount in current_amounts
            if (day - week_start).days < compared_days
        )
        previous_total = sum(
            int(txn.net_amount_cents)
            for txn in previous_expenses
            if (txn.date - previous_week_start).days < compared_days
        )
        trailing_weekly_avg = int(
            round(
                sum(
                    int(txn.net_amount_cents)
                    for txn in trailing_expenses
                    if (txn.date - trailing_start).days % 7 < compared_days
                )
                / 4
            )
        )

        # Archived categories too: last week's spending can still sit in one.
        categories = CategoryService(self.session, self.user_id).list_all(
            include_archived=True
        )
        category_map = {category.id: category for category in categories}

        current_by_category: dict[int, int] = {}
        trailing_by_category: dict[int, int] = {}
        for txn in current_expenses:
            current_by_category[txn.category_id] = current_by_category.get(
                txn.category_id, 0
            ) + int(txn.net_amount_cents)
        for txn in trailing_expenses:
            trailing_by_category[txn.category_id] = trailing_by_category.get(
                txn.category_id, 0
            ) + int(txn.net_amount_cents)

        top_category_ids = sorted(
            current_by_category.keys(),
            key=lambda category_id: current_by_category[category_id],
            reverse=True,
        )[:5]
        top_categories = []
        top_amount = current_by_category[top_category_ids[0]] if top_category_ids else 0
        for category_id in top_category_ids:
            category = category_map[category_id]
            amount = int(current_by_category.get(category_id, 0))
            trailing_avg = int(round(trailing_by_category.get(category_id, 0) / 4))
            top_categories.append(
                {
                    "category_id": category_id,
                    "name": category.name,
                    "icon": category.icon,
                    "color": category.color,
                    "amount_cents": amount,
                    "bar_percent": (amount / top_amount * 100)
                    if top_amount > 0
                    else 0.0,
                    "trailing_weekly_avg_cents": trailing_avg,
                    "is_above_trailing_50": amount > int(round(trailing_avg * 1.5))
                    if trailing_avg > 0
                    else False,
                }
            )

        trailing_average_amount_by_category: dict[int, int] = {}
        trailing_count_by_category: dict[int, int] = {}
        for txn in trailing_expenses:
            trailing_average_amount_by_category[txn.category_id] = (
                trailing_average_amount_by_category.get(txn.category_id, 0)
                + int(txn.net_amount_cents)
            )
            trailing_count_by_category[txn.category_id] = (
                trailing_count_by_category.get(txn.category_id, 0) + 1
            )

        unusual_transactions = []
        for txn in sorted(current_expenses, key=lambda row: row.date, reverse=True):
            trailing_count = trailing_count_by_category.get(txn.category_id, 0)
            if trailing_count <= 0:
                continue
            trailing_average = int(
                round(
                    trailing_average_amount_by_category.get(txn.category_id, 0)
                    / trailing_count
                )
            )
            amount = int(txn.net_amount_cents)
            if amount <= trailing_average * 2:
                continue
            unusual_transactions.append(
                {
                    "id": txn.id,
                    "date": txn.date.isoformat(),
                    "title": txn.title or "",
                    "amount_cents": amount,
                    "trailing_avg_cents": trailing_average,
                    "category": {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None,
                }
            )

        recurring_txn_stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.origin_rule),
            )
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.origin_rule_id.is_not(None),
                Transaction.date.between(week_start, week_end),
            )
            .order_by(Transaction.date.desc(), Transaction.id.desc())
        )
        recurring_transactions = self.session.scalars(recurring_txn_stmt).all()
        reimbursed_map = ReimbursementService(
            self.session, self.user_id
        ).reimbursed_totals_for_expenses(
            [
                txn.id
                for txn in recurring_transactions
                if txn.type == TransactionType.expense
            ]
        )
        recurring_postings = []
        for txn in recurring_transactions:
            amount = int(txn.amount_cents)
            if txn.type == TransactionType.expense:
                amount = max(0, amount - int(reimbursed_map.get(txn.id, 0)))
            recurring_postings.append(
                {
                    "transaction_id": txn.id,
                    "rule_id": txn.origin_rule_id,
                    "rule_name": (
                        txn.origin_rule.name
                        or CategoryService.display_name(txn.origin_rule.category.name)
                        if txn.origin_rule
                        else ""
                    ),
                    "date": txn.date.isoformat(),
                    "type": txn.type.value,
                    "amount_cents": amount,
                    "category": {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None,
                }
            )

        budget_month_date = week_end
        budget_service = BudgetService(self.session, self.user_id)
        budget_progress = budget_service.progress_for_month(
            budget_month_date.year,
            budget_month_date.month,
            as_of=week_end,
        )
        effective_budgets = budget_service.effective_budgets_for_month(
            budget_month_date.year,
            budget_month_date.month,
        )
        budget_pulse = []
        for budget in effective_budgets:
            progress = budget_progress.get(budget.scope_category_id)
            if progress is None:
                continue
            velocity_ratio = float(progress["velocity_ratio"])
            spent_cents = int(progress["spent_cents"])
            # A zero budget has no pace to compare against; any spend is over it.
            zero_budget_spent = budget.amount_cents == 0 and spent_cents > 0
            if velocity_ratio > 1.1 or zero_budget_spent:
                pace_state = "over"
            elif velocity_ratio < 0.9:
                pace_state = "under"
            else:
                pace_state = "on"
            budget_pulse.append(
                {
                    "scope_category_id": budget.scope_category_id,
                    "scope_label": budget.scope_label,
                    "amount_cents": budget.amount_cents,
                    "spent_cents": spent_cents,
                    "used_percent": (
                        # ast-grep-ignore: cents-true-division - a percentage
                        (spent_cents / budget.amount_cents) * 100
                        if budget.amount_cents > 0
                        else (100.0 if zero_budget_spent else 0.0)
                    ),
                    "days_left": int(progress["days_remaining"]),
                    "velocity_ratio": velocity_ratio,
                    "pace_state": pace_state,
                }
            )

        return {
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "headline": {
                "total_spent_cents": current_total,
                "vs_last_week_cents": compared_total - previous_total,
                "vs_four_week_avg_cents": compared_total - trailing_weekly_avg,
                "transaction_count": len(current_expenses),
                "comparison_period": {
                    "start": previous_week_start.isoformat(),
                    "end": (
                        previous_week_start + timedelta(days=compared_days - 1)
                    ).isoformat(),
                },
            },
            "top_categories": top_categories,
            "budget_pulse": budget_pulse,
            "unusual_transactions": unusual_transactions,
            "recurring_postings": recurring_postings,
        }
