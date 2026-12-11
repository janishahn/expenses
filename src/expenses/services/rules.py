import json
import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.core.app_logging import log_event
from expenses.core.safe_regex import (
    RegexBudget,
    RegexRejected,
    safe_regex_search,
    validate_regex,
)
from expenses.db.models import Category, Rule, RuleMatchType, Tag, Transaction
from expenses.schemas.rules import RuleIn
from expenses.services.categories import CategoryService
from expenses.services.common import get_current_user_id, logger
from expenses.services.tags import TagService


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
