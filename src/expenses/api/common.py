import tomllib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request, UploadFile
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, object_session

from expenses.ai.features import FEATURE_NAMES, Feature, enabled_features
from expenses.auth import (
    require_current_user,
    require_elevated_admin,
    resolve_auth_context,
)
from expenses.core.app_logging import get_logger
from expenses.core.clock import local_today
from expenses.core.config import get_settings
from expenses.core.csrf import validate_csrf_token
from expenses.core.localization import translate
from expenses.core.periods import Period, resolve_period
from expenses.db.models import (
    Category,
    ReceiptAttachment,
    ReceiptItem,
    Transaction,
    TransactionType,
)
from expenses.db.session import SessionLocal
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE
from expenses.services.transactions import TransactionFilters

PROJECT_ROOT = Path(__file__).resolve().parents[3]


logger = get_logger("expenses.api")


def _load_app_version() -> str:
    try:
        with open(PROJECT_ROOT / "pyproject.toml", "rb") as f:
            data = tomllib.load(f)
        return str(data.get("project", {}).get("version", "unknown"))
    except (FileNotFoundError, OSError, tomllib.TOMLDecodeError):
        return "unknown"


APP_VERSION = _load_app_version()


def _direct_client_host(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _require_csrf(request: Request, db: Session) -> None:
    context = resolve_auth_context(request, db)
    if context.mobile_session is not None:
        return

    token = request.headers.get("X-CSRF-Token", "")
    auth_session = context.auth_session

    if auth_session is None:
        is_valid = validate_csrf_token(token)
    else:
        is_valid = validate_csrf_token(
            token,
            session_id=auth_session.id,
            session_csrf_secret=auth_session.csrf_secret,
        )

    if not is_valid:
        raise HTTPException(
            status_code=400,
            detail="Invalid CSRF token",
            headers={"X-Error-Code": "invalid_csrf"},
        )


def _require_current_user_id(request: Request, db: Session) -> int:
    return require_current_user(request, db).id


def _require_elevated_admin_context(request: Request, db: Session):
    return require_elevated_admin(request, db)


def _read_upload_limited(file: UploadFile, *, max_bytes: int, detail: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = file.file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail=detail)
        chunks.append(chunk)
    return b"".join(chunks)


def _request_is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto")
    if (
        forwarded_proto
        and _direct_client_host(request) in get_settings().trusted_proxy_ips
    ):
        return forwarded_proto.split(",", 1)[0].strip().lower() == "https"
    return False


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_ai_feature(feature: Feature):
    def dependency(db: Session = Depends(get_db)) -> None:
        if feature not in enabled_features(db):
            raise HTTPException(
                status_code=503,
                detail=translate(
                    "{value} is turned off on this server",
                    value=translate(FEATURE_NAMES[feature]),
                ),
            )

    return dependency


def period_from_request(request: Request) -> Period:
    period_slug = request.query_params.get("period")
    start = request.query_params.get("start")
    end = request.query_params.get("end")
    try:
        period = resolve_period(period_slug, start, end, today=local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _require_period_in_ledger_range(period)
    return period


def _require_period_in_ledger_range(period: Period) -> None:
    if period.start < MIN_LEDGER_DATE or period.end > MAX_LEDGER_DATE:
        raise HTTPException(
            status_code=400,
            detail=(
                translate(
                    "Period must be between {value} and {value2}",
                    value=MIN_LEDGER_DATE.isoformat(),
                    value2=MAX_LEDGER_DATE.isoformat(),
                )
            ),
        )


def _int_query_param(request: Request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        ) from exc
    if abs(value) > 1_000_000_000:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        )
    return value


def _month_query_param(raw: str, name: str) -> tuple[int, int]:
    """Parse a `YYYY-MM` query value into a year and month inside the ledger range."""
    try:
        year_str, month_str = raw.split("-", 1)
        year = int(year_str)
        month = int(month_str)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} format", name=name)
        ) from exc
    if not 1 <= month <= 12 or not (
        MIN_LEDGER_DATE.year <= year <= MAX_LEDGER_DATE.year
    ):
        raise HTTPException(
            status_code=400, detail=translate("Invalid {name} value", name=name)
        )
    return year, month


def filters_from_request(request: Request) -> TransactionFilters:
    type_param = request.query_params.get("type")
    category_param = request.query_params.get("category")
    query = request.query_params.get("q")
    txn_type = None
    if type_param:
        try:
            txn_type = TransactionType(type_param)
        except ValueError:
            txn_type = None
    category_id = None
    if category_param:
        try:
            category_id = int(category_param)
        except ValueError:
            category_id = None

    def parse_tag_ids(param: str) -> list[int]:
        parsed: list[int] = []
        for raw_value in request.query_params.getlist(param):
            for raw_id in raw_value.split(","):
                try:
                    parsed_id = int(raw_id.strip())
                except ValueError:
                    continue
                if parsed_id > 0 and parsed_id not in parsed:
                    parsed.append(parsed_id)
        return parsed

    included_tag_ids = parse_tag_ids("tags")
    legacy_tag_ids = parse_tag_ids("tag")
    included_tag_ids = list(dict.fromkeys([*legacy_tag_ids, *included_tag_ids]))
    excluded_tag_ids = parse_tag_ids("exclude_tags")
    if included_tag_ids and excluded_tag_ids:
        raise HTTPException(
            status_code=400,
            detail="A request cannot include and exclude tags at the same time",
        )
    tag_id = included_tag_ids[0] if included_tag_ids else None

    return TransactionFilters(
        type=txn_type,
        category_id=category_id,
        query=query,
        tag_id=tag_id,
        tag_ids=tuple(included_tag_ids),
        excluded_tag_ids=tuple(excluded_tag_ids),
    )


def _euro_cents(cents: int | None, txn) -> int | None:
    """Converts receipt cents at the transaction's rate, as the Assistant reads them."""
    if cents is None or not txn.source_amount_cents:
        return cents
    # Halves round away from zero, as SQLite's round() does in the Assistant.
    scaled = abs(cents) * txn.amount_cents * 2 + txn.source_amount_cents
    whole = scaled // (txn.source_amount_cents * 2)
    return whole if cents >= 0 else -whole


def _item_price_cents(item) -> int | None:
    """The price per unit, or the amount of a single item; None when it is neither."""
    if item.unit_price_cents is not None:
        return item.unit_price_cents
    if item.quantity is None or item.quantity == 1:
        return item.amount_cents
    return None


def _previous_prices(attachment) -> dict[str, int]:
    """Each printed line's price, in euro, on the latest earlier receipt with it."""
    txn = attachment.transaction
    labels = {item.label for item in attachment.items if item.kind == "item"}
    if not labels:
        return {}
    # Only the latest earlier line with a price, per label, leaves the database.
    latest = (
        select(
            ReceiptItem.id.label("item_id"),
            Transaction.id.label("transaction_id"),
            func.row_number()
            .over(
                partition_by=ReceiptItem.label,
                order_by=(
                    Transaction.date.desc(),
                    Transaction.id.desc(),
                    ReceiptItem.id.desc(),
                ),
            )
            .label("rank"),
        )
        .join(ReceiptAttachment, ReceiptItem.attachment_id == ReceiptAttachment.id)
        .join(Transaction, ReceiptAttachment.transaction_id == Transaction.id)
        .where(
            ReceiptItem.user_id == attachment.user_id,
            ReceiptItem.label.in_(labels),
            ReceiptItem.kind == "item",
            or_(
                ReceiptItem.unit_price_cents.is_not(None),
                ReceiptItem.quantity.is_(None),
                ReceiptItem.quantity == 1,
            ),
            ReceiptAttachment.items_status == "read",
            Transaction.deleted_at.is_(None),
            or_(
                Transaction.date < txn.date,
                and_(Transaction.date == txn.date, Transaction.id < txn.id),
            ),
        )
        .subquery()
    )
    rows = object_session(attachment).execute(
        select(ReceiptItem, Transaction)
        .join(latest, ReceiptItem.id == latest.c.item_id)
        .join(Transaction, Transaction.id == latest.c.transaction_id)
        .where(latest.c.rank == 1)
    )
    return {
        item.label: _euro_cents(_item_price_cents(item), earlier)
        for item, earlier in rows
    }


def _serialize_attachment(attachment) -> dict[str, object]:
    # Items are stored in the receipt's currency; a payment in another currency
    # converts them at the transaction's own rate.
    txn = attachment.transaction
    previous = _previous_prices(attachment)

    def previous_price(item) -> int | None:
        price = _euro_cents(_item_price_cents(item), txn)
        before = previous.get(item.label) if item.kind == "item" else None
        return before if before is not None and before != price else None

    return {
        "id": attachment.id,
        "transaction_id": attachment.transaction_id,
        "original_filename": attachment.original_filename,
        "mime_type": attachment.mime_type,
        "size_bytes": attachment.size_bytes,
        "sha256_hex": attachment.sha256_hex,
        "created_at": attachment.created_at.isoformat(),
        "items_status": attachment.items_status,
        "items_error": attachment.items_error,
        "items": [
            {
                "id": item.id,
                "label": item.label,
                "product": item.product,
                "kind": item.kind,
                "quantity": float(item.quantity) if item.quantity is not None else None,
                "unit": item.unit,
                "unit_price_cents": _euro_cents(item.unit_price_cents, txn),
                "amount_cents": _euro_cents(item.amount_cents, txn),
                "previous_price_cents": previous_price(item),
            }
            for item in attachment.items
        ],
    }


def _occurred_at_iso(value: datetime | None) -> str | None:
    """Serialize an occurred_at as a timezone-aware ISO string.

    occurred_at is stored as a naive datetime in the configured local zone, as is a
    balance anchor's as_of_at, which serializes the same way. Emitting it without an
    offset is ambiguous: clients that assume UTC (the native iOS app) render it
    shifted by the local offset. Attaching the configured zone makes the wall-clock
    unambiguous while staying correct across DST.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(get_settings().timezone))
    return value.isoformat()


def _uncategorized_category_ids(db: Session, user_id: int) -> list[int]:
    return [
        int(row.id)
        for row in db.execute(
            select(Category.id).where(
                Category.user_id == user_id,
                func.lower(Category.name) == "uncategorized",
            )
        )
    ]
