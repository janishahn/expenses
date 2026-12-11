import json
import logging
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from expenses.core.app_logging import log_event
from expenses.db.models import Category, TransactionTemplate, TransactionType
from expenses.schemas.templates import TemplateReorderIn, TransactionTemplateIn
from expenses.services.common import get_current_user_id, logger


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
        return list(self.session.scalars(stmt).all())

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
