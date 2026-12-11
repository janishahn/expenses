import json
import logging
from datetime import date
from typing import Optional

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from expenses.core.app_logging import log_event
from expenses.core.clock import utc_now
from expenses.core.localization import translate
from expenses.db.models import (
    Rule,
    RuleLLMSuggestion,
    Tag,
    Transaction,
    TransactionLLMSuggestion,
    TransactionTemplate,
    transaction_tags,
)
from expenses.services.common import get_current_user_id, logger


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
            .values(updated_at=utc_now())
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
        tag.archived_at = utc_now()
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
        source.archived_at = utc_now()
        self.session.commit()
        return {
            "source_transaction_links": preview["transaction_links"],
            "inserted_target_links": inserted_links,
            "rules_budget_updated": rules_budget_updated,
            "rules_add_tags_updated": rules_add_tags_updated,
        }
