from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from rapidfuzz.distance import Levenshtein
from sqlalchemy import select
from sqlalchemy.orm import Session

from expenses.core.config import get_settings
from expenses.db.models import Category, Transaction, TransactionType
from expenses.schemas.categories import CategoryIn
from expenses.schemas.ingest import IngestTransactionIn
from expenses.schemas.transactions import TransactionIn
from expenses.services.categories import CategoryService
from expenses.services.common import get_current_user_id
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionService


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
