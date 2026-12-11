import logging
from datetime import date
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from expenses.core.app_logging import log_event
from expenses.core.clock import utc_now
from expenses.core.localization import translate
from expenses.db.models import (
    BudgetFrequency,
    BudgetOverride,
    BudgetTemplate,
    Category,
    RecurringRule,
    Rule,
    RuleLLMSuggestion,
    Transaction,
    TransactionLLMSuggestion,
    TransactionTemplate,
    TransactionType,
)
from expenses.schemas.categories import CategoryIn, CategoryUpdateIn
from expenses.services.common import get_current_user_id, logger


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
        category.archived_at = utc_now()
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

        source.archived_at = utc_now()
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
