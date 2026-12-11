from typing import Optional

from expenses.core.app_logging import get_logger
from expenses.db.models import Tag

logger = get_logger("expenses.services")


def get_current_user_id() -> int:
    return 1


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
