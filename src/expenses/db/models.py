from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    event,
    select,
    text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.orm import (
    Mapped,
    Session,
    column_property,
    mapped_column,
    relationship,
)

from expenses.core.clock import utc_now
from expenses.db.session import Base


class TransactionType(str, Enum):
    income = "income"
    expense = "expense"


class RuleMatchType(str, Enum):
    contains = "contains"
    equals = "equals"
    starts_with = "starts_with"
    regex = "regex"


class CurrencyCode(str, Enum):
    eur = "EUR"
    usd = "USD"


CURRENCY_CODE_ENUM = SAEnum(
    CurrencyCode,
    name="currencycode",
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
)


class IntervalUnit(str, Enum):
    day = "day"
    week = "week"
    month = "month"
    year = "year"


class MonthDayPolicy(str, Enum):
    snap_to_end = "snap_to_end"
    skip = "skip"
    carry_forward = "carry_forward"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )


class AIFeatureSetting(Base):
    __tablename__ = "ai_feature_settings"

    feature: Mapped[str] = mapped_column(String(40), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    backend: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    thinking: Mapped[str] = mapped_column(String(20), nullable=False)


class AssistantChat(Base):
    __tablename__ = "assistant_chats"
    __table_args__ = (
        Index("ix_assistant_chats_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AssistantTurn(Base):
    """One question and the assistant's work on it.

    items_json is what the chat shows; messages_json holds the model messages the
    turn added to the conversation, which later turns send as history.
    """

    __tablename__ = "assistant_turns"
    __table_args__ = (UniqueConstraint("chat_id", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[str] = mapped_column(
        ForeignKey("assistant_chats.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    user_text: Mapped[str] = mapped_column(Text, nullable=False)
    items_json: Mapped[str] = mapped_column(Text, nullable=False)
    messages_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # What a failed turn told the user; null for other turns.
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AssistantTurnImage(Base):
    """An image sent with a turn's question, stored once as the JPEG the model reads.

    The turn's messages_json leaves it out; history puts it back after the question.
    """

    __tablename__ = "assistant_turn_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    turn_id: Mapped[int] = mapped_column(
        ForeignKey("assistant_turns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class AssistantAction(Base):
    """A change the Assistant proposed, and what undoes it once applied.

    plan_json is exactly what the approval card shows. The row stays while its chat
    does, and after that until it is older than the user keeps chats, so the
    Assistant can still undo the change.
    """

    __tablename__ = "assistant_actions"
    __table_args__ = (
        Index("ix_assistant_actions_user_created", "user_id", "created_at"),
        # Some backends reuse tool call ids across turns, so they are not unique.
        Index("ix_assistant_actions_chat_call", "chat_id", "tool_call_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    chat_id: Mapped[str] = mapped_column(String(32), nullable=False)
    tool_call_id: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[str] = mapped_column(String(200), nullable=False)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    undo_json: Mapped[Optional[str]] = mapped_column(Text)
    # proposed, applied, dismissed, failed, or undone
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class AutoCategorizationPreference(Base):
    __tablename__ = "auto_categorization_preferences"
    __table_args__ = (CheckConstraint("threshold >= 0 AND threshold <= 1"),)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, default=0.8, nullable=False)
    training_status: Mapped[str] = mapped_column(String(20), default="untrained")
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    trained_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    training_fingerprint: Mapped[Optional[str]] = mapped_column(String(64))
    model_json: Mapped[Optional[str]] = mapped_column(Text, deferred=True)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assistant_chat_days: Mapped[int] = mapped_column(
        Integer, default=14, server_default="14", nullable=False
    )

    auth_sessions: Mapped[list["AuthSession"]] = relationship(
        "AuthSession",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    mobile_auth_sessions: Mapped[list["MobileAuthSession"]] = relationship(
        "MobileAuthSession",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    ingest_token: Mapped["UserIngestToken | None"] = relationship(
        "UserIngestToken",
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,
    )
    portfolio_preference: Mapped["PortfolioPreference | None"] = relationship(
        "PortfolioPreference", uselist=False, viewonly=True
    )


class AuthSession(Base, TimestampMixin):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        Index("ix_auth_sessions_user", "user_id"),
        Index("ix_auth_sessions_user_active", "user_id", "revoked_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_secret: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    elevated_until: Mapped[Optional[datetime]] = mapped_column(DateTime)

    user: Mapped["User"] = relationship("User", back_populates="auth_sessions")


class MobileAuthSession(Base, TimestampMixin):
    __tablename__ = "mobile_auth_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_mobile_auth_sessions_token_hash"),
        UniqueConstraint(
            "user_id", "device_id", name="uq_mobile_auth_sessions_user_device"
        ),
        Index("ix_mobile_auth_sessions_user", "user_id"),
        Index(
            "ix_mobile_auth_sessions_user_active",
            "user_id",
            "revoked_at",
            "expires_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    device_id: Mapped[str] = mapped_column(String(120), nullable=False)
    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    elevated_until: Mapped[Optional[datetime]] = mapped_column(DateTime)

    user: Mapped["User"] = relationship("User", back_populates="mobile_auth_sessions")


class UserIngestToken(Base, TimestampMixin):
    __tablename__ = "user_ingest_tokens"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_user_ingest_tokens_user_id"),
        UniqueConstraint("token_hash", name="uq_user_ingest_tokens_token_hash"),
        Index("ix_user_ingest_tokens_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hint: Mapped[str] = mapped_column(String(16), nullable=False)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    user: Mapped["User"] = relationship("User", back_populates="ingest_token")


class FxQuoteCache(Base):
    __tablename__ = "fx_quotes"
    __table_args__ = (
        UniqueConstraint(
            "base_currency_code",
            "quote_currency_code",
            "lookup_date",
            name="uq_fx_quotes_pair_lookup_date",
        ),
        Index(
            "ix_fx_quotes_pair_lookup_date",
            "base_currency_code",
            "quote_currency_code",
            "lookup_date",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    base_currency_code: Mapped[CurrencyCode] = mapped_column(
        CURRENCY_CODE_ENUM, nullable=False
    )
    quote_currency_code: Mapped[CurrencyCode] = mapped_column(
        CURRENCY_CODE_ENUM, nullable=False
    )
    lookup_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    rate_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


CATEGORY_COLOR_SLOTS = 8


class Category(Base, TimestampMixin):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[TransactionType] = mapped_column(
        SAEnum(TransactionType), nullable=False
    )
    # A palette slot from 1 to CATEGORY_COLOR_SLOTS; new categories without one
    # get a slot in `_assign_category_colors`.
    color: Mapped[int] = mapped_column(Integer, nullable=False)
    icon: Mapped[Optional[str]] = mapped_column(String(50))
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction",
        back_populates="category",
        foreign_keys="Transaction.category_id",
    )
    recurring_rules: Mapped[list["RecurringRule"]] = relationship(
        "RecurringRule", back_populates="category"
    )
    transaction_templates: Mapped[list["TransactionTemplate"]] = relationship(
        "TransactionTemplate", back_populates="category"
    )

    __table_args__ = (
        UniqueConstraint("user_id", "type", "name", name="uq_category_user_type_name"),
        CheckConstraint(
            f"color BETWEEN 1 AND {CATEGORY_COLOR_SLOTS}",
            name="ck_category_color_slot",
        ),
    )


@event.listens_for(Session, "before_flush")
def _assign_category_colors(session: Session, _flush_context, _instances) -> None:
    """Gives each new category without a color the slot least used by the
    user's active categories of its type (the lowest slot on a tie), so every
    creation path spreads colors the same way."""
    pending = [
        obj for obj in session.new if isinstance(obj, Category) and obj.color is None
    ]
    if not pending:
        return
    usage: dict[tuple[Optional[int], TransactionType], Counter[int]] = {}
    with session.no_autoflush:
        for category in pending:
            scope = (category.user_id, category.type)
            if scope not in usage:
                stored = session.scalars(
                    select(Category.color).where(
                        Category.user_id == category.user_id,
                        Category.type == category.type,
                        Category.archived_at.is_(None),
                    )
                )
                usage[scope] = Counter(stored)
            counts = usage[scope]
            # min keeps the first, so the lowest slot wins a tie.
            slot = min(range(1, CATEGORY_COLOR_SLOTS + 1), key=counts.__getitem__)
            category.color = slot
            counts[slot] += 1


class Tag(Base, TimestampMixin):
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_tag_user_name"),
        Index("ix_tags_user_archived_at", "user_id", "archived_at"),
        CheckConstraint(
            "(auto_attach_start_date IS NULL AND auto_attach_end_date IS NULL) OR "
            "(auto_attach_start_date IS NOT NULL AND auto_attach_end_date IS NOT NULL "
            "AND auto_attach_start_date <= auto_attach_end_date)",
            name="ck_tag_auto_attach_period",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    color: Mapped[Optional[str]] = mapped_column(String(9))
    is_hidden_from_budget: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    is_hidden_from_filters: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    auto_attach_start_date: Mapped[Optional[date]] = mapped_column(Date)
    auto_attach_end_date: Mapped[Optional[date]] = mapped_column(Date)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", secondary="transaction_tags", back_populates="tags"
    )


transaction_tags = Table(
    "transaction_tags",
    Base.metadata,
    Column("transaction_id", Integer, ForeignKey("transactions.id"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id"), primary_key=True),
)


class Transaction(Base, TimestampMixin):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    type: Mapped[TransactionType] = mapped_column(
        SAEnum(TransactionType), nullable=False
    )
    is_reimbursement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    source_currency_code: Mapped[Optional[CurrencyCode]] = mapped_column(
        CURRENCY_CODE_ENUM
    )
    source_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)
    fx_rate_micros: Mapped[Optional[int]] = mapped_column(Integer)
    fx_rate_date: Mapped[Optional[date]] = mapped_column(Date)
    fx_provider: Mapped[Optional[str]] = mapped_column(String(40))
    fx_fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id"), nullable=False
    )
    auto_category_confidence: Mapped[Optional[float]] = mapped_column(Float)
    category_suggestion_dismissed_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    title: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    latitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6))
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    origin_rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("recurring_rules.id")
    )
    occurrence_date: Mapped[Optional[date]] = mapped_column(Date)

    category: Mapped["Category"] = relationship(
        "Category", back_populates="transactions", foreign_keys=[category_id]
    )
    origin_rule: Mapped[Optional["RecurringRule"]] = relationship(
        "RecurringRule", back_populates="transactions"
    )
    tags: Mapped[list["Tag"]] = relationship(
        "Tag", secondary="transaction_tags", back_populates="transactions"
    )
    reimbursement_allocations_out: Mapped[list["ReimbursementAllocation"]] = (
        relationship(
            "ReimbursementAllocation",
            foreign_keys="ReimbursementAllocation.reimbursement_transaction_id",
            back_populates="reimbursement_transaction",
        )
    )
    reimbursement_allocations_in: Mapped[list["ReimbursementAllocation"]] = (
        relationship(
            "ReimbursementAllocation",
            foreign_keys="ReimbursementAllocation.expense_transaction_id",
            back_populates="expense_transaction",
        )
    )
    attachments: Mapped[list["ReceiptAttachment"]] = relationship(
        "ReceiptAttachment",
        back_populates="transaction",
        cascade="all, delete-orphan",
    )
    durable_purchase: Mapped[Optional["DurablePurchase"]] = relationship(
        "DurablePurchase",
        back_populates="transaction",
        cascade="all, delete-orphan",
        uselist=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "origin_rule_id",
            "occurrence_date",
            name="uq_txn_origin_occurrence",
        ),
        Index("ix_transactions_user_date", "user_id", "date"),
        Index("ix_transactions_user_category_date", "user_id", "category_id", "date"),
        Index("ix_transactions_user_type_date", "user_id", "type", "date"),
        Index(
            "ix_transactions_user_occurred",
            "user_id",
            "occurred_at",
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_transactions_user_is_reimbursement_date",
            "user_id",
            "is_reimbursement",
            "date",
        ),
        CheckConstraint("amount_cents >= 0", name="ck_transactions_amount_positive"),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) "
            "OR (latitude IS NOT NULL AND longitude IS NOT NULL)",
            name="ck_transactions_location_pair",
        ),
        CheckConstraint(
            "latitude IS NULL OR (latitude >= -90 AND latitude <= 90)",
            name="ck_transactions_latitude_range",
        ),
        CheckConstraint(
            "longitude IS NULL OR (longitude >= -180 AND longitude <= 180)",
            name="ck_transactions_longitude_range",
        ),
    )


class RecurringRule(Base, TimestampMixin):
    __tablename__ = "recurring_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[Optional[str]] = mapped_column(String(120))
    type: Mapped[TransactionType] = mapped_column(
        SAEnum(TransactionType), nullable=False
    )
    currency_code: Mapped[CurrencyCode] = mapped_column(
        CURRENCY_CODE_ENUM, nullable=False, default=CurrencyCode.eur
    )
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id"), nullable=False
    )
    anchor_date: Mapped[date] = mapped_column(Date, nullable=False)
    interval_unit: Mapped[IntervalUnit] = mapped_column(
        SAEnum(IntervalUnit), nullable=False
    )
    interval_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    next_occurrence: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    auto_post: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    skip_weekends: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    month_day_policy: Mapped[MonthDayPolicy] = mapped_column(
        SAEnum(MonthDayPolicy),
        default=MonthDayPolicy.snap_to_end,
        nullable=False,
    )

    category: Mapped["Category"] = relationship(
        "Category", back_populates="recurring_rules"
    )
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", back_populates="origin_rule"
    )

    __table_args__ = (
        CheckConstraint("interval_count > 0", name="ck_rule_interval_positive"),
        CheckConstraint("amount_cents >= 0", name="ck_rule_amount_positive"),
    )


class TransactionTemplate(Base, TimestampMixin):
    __tablename__ = "transaction_templates"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_template_user_name"),
        Index("ix_template_user_sort", "user_id", "sort_order", "id"),
        CheckConstraint(
            "default_amount_cents IS NULL OR default_amount_cents >= 0",
            name="ck_template_amount_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[TransactionType] = mapped_column(
        SAEnum(TransactionType), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id"), nullable=False
    )
    default_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)
    title: Mapped[Optional[str]] = mapped_column(Text)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    category: Mapped["Category"] = relationship(
        "Category",
        back_populates="transaction_templates",
    )


class DurablePurchase(Base, TimestampMixin):
    __tablename__ = "durable_purchases"
    __table_args__ = (
        UniqueConstraint("transaction_id", name="uq_durable_purchase_transaction"),
        Index("ix_durable_purchase_user", "user_id", "id"),
        CheckConstraint(
            "expected_lifespan_days > 0", name="ck_durable_lifespan_positive"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    expected_lifespan_days: Mapped[int] = mapped_column(Integer, nullable=False)
    acquired_on: Mapped[date] = mapped_column(Date, nullable=False)
    ended_on: Mapped[Optional[date]] = mapped_column(Date)

    transaction: Mapped["Transaction"] = relationship(
        "Transaction",
        back_populates="durable_purchase",
    )


class ReimbursementAllocation(Base, TimestampMixin):
    __tablename__ = "reimbursement_allocations"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "reimbursement_transaction_id",
            "expense_transaction_id",
            name="uq_reimbursement_allocation_pair",
        ),
        Index(
            "ix_reimbursement_allocations_user_reimbursement",
            "user_id",
            "reimbursement_transaction_id",
        ),
        Index(
            "ix_reimbursement_allocations_user_expense",
            "user_id",
            "expense_transaction_id",
        ),
        CheckConstraint("amount_cents >= 0", name="ck_reimbursement_allocation_amount"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reimbursement_transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    expense_transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    reimbursement_transaction: Mapped["Transaction"] = relationship(
        "Transaction",
        foreign_keys=[reimbursement_transaction_id],
        back_populates="reimbursement_allocations_out",
    )
    expense_transaction: Mapped["Transaction"] = relationship(
        "Transaction",
        foreign_keys=[expense_transaction_id],
        back_populates="reimbursement_allocations_in",
    )


class MonthlyRollup(Base, TimestampMixin):
    __tablename__ = "monthly_rollups"
    __table_args__ = (
        UniqueConstraint("user_id", "year", "month", name="uq_rollup_user_month"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    income_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expense_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BudgetFrequency(str, Enum):
    monthly = "monthly"
    yearly = "yearly"


class BudgetTemplate(Base, TimestampMixin):
    __tablename__ = "budget_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    frequency: Mapped[BudgetFrequency] = mapped_column(
        SAEnum(BudgetFrequency), nullable=False
    )
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[Optional[date]] = mapped_column(Date)

    category: Mapped[Optional["Category"]] = relationship("Category")

    __table_args__ = (
        CheckConstraint("amount_cents >= 0", name="ck_budget_template_amount_positive"),
        UniqueConstraint(
            "user_id",
            "frequency",
            "category_id",
            "starts_on",
            name="uq_budget_template_scope_start",
        ),
        Index("ix_budget_template_user_freq", "user_id", "frequency"),
    )


class BudgetOverride(Base, TimestampMixin):
    __tablename__ = "budget_overrides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    category: Mapped[Optional["Category"]] = relationship("Category")

    __table_args__ = (
        CheckConstraint("amount_cents >= 0", name="ck_budget_override_amount_positive"),
        UniqueConstraint(
            "user_id",
            "year",
            "month",
            "category_id",
            name="uq_budget_override_user_month_category",
        ),
        Index("ix_budget_override_user_month", "user_id", "year", "month"),
    )


class Rule(Base, TimestampMixin):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    match_type: Mapped[RuleMatchType] = mapped_column(
        SAEnum(RuleMatchType), nullable=False
    )
    match_value: Mapped[str] = mapped_column(String(200), nullable=False)
    transaction_type: Mapped[Optional[TransactionType]] = mapped_column(
        SAEnum(TransactionType)
    )
    min_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)
    max_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)

    set_category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    add_tags_json: Mapped[Optional[str]] = mapped_column(Text)
    budget_exclude_tag_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tags.id"))

    set_category: Mapped[Optional["Category"]] = relationship(
        "Category", foreign_keys=[set_category_id]
    )
    budget_exclude_tag: Mapped[Optional["Tag"]] = relationship(
        "Tag", foreign_keys=[budget_exclude_tag_id]
    )

    __table_args__ = (
        Index("ix_rules_user_enabled_priority", "user_id", "enabled", "priority", "id"),
    )


class BalanceAnchor(Base, TimestampMixin):
    __tablename__ = "balance_anchors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    as_of_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    balance_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)

    __table_args__ = (Index("ix_balance_anchor_user_at", "user_id", "as_of_at"),)


class BankStatementRow(Base, TimestampMixin):
    __tablename__ = "bank_statement_rows"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "source",
            "import_hash",
            name="uq_bank_statement_rows_user_source_hash",
        ),
        Index(
            "ix_bank_statement_rows_user_booking",
            "user_id",
            "booking_date",
            "id",
        ),
        Index(
            "ix_bank_statement_rows_user_status",
            "user_id",
            "reviewed_at",
            "matched_transaction_id",
        ),
        Index(
            "ix_bank_statement_rows_user_resolution",
            "user_id",
            "resolution",
            "resolved_at",
        ),
        Index("ix_bank_statement_rows_matched_transaction", "matched_transaction_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    account_label: Mapped[str] = mapped_column(String(120), nullable=False)
    booking_date: Mapped[date] = mapped_column(Date, nullable=False)
    value_date: Mapped[Optional[date]] = mapped_column(Date)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payee: Mapped[Optional[str]] = mapped_column(Text)
    booking_text: Mapped[Optional[str]] = mapped_column(Text)
    purpose: Mapped[Optional[str]] = mapped_column(Text)
    raw_description: Mapped[str] = mapped_column(Text, nullable=False)
    import_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    matched_transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    resolution: Mapped[Optional[str]] = mapped_column(String(20))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    ignore_reason: Mapped[Optional[str]] = mapped_column(String(200))

    matched_transaction: Mapped[Optional["Transaction"]] = relationship("Transaction")


class LLMJob(Base):
    __tablename__ = "llm_jobs"
    __table_args__ = (
        Index("ix_llm_jobs_user_feature_created", "user_id", "feature", "created_at"),
        Index("ix_llm_jobs_user_status", "user_id", "status", "created_at"),
        Index("ix_llm_jobs_created", "created_at"),
        Index("ix_llm_jobs_chat", "chat_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    feature: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(40))
    entity_id: Mapped[Optional[int]] = mapped_column(Integer)
    # The Assistant chat a turn ran in. Usage outlives the chat, so there is no foreign key.
    chat_id: Mapped[Optional[str]] = mapped_column(String(32))
    input_json: Mapped[Optional[str]] = mapped_column(Text)
    output_json: Mapped[Optional[str]] = mapped_column(Text)
    error: Mapped[Optional[str]] = mapped_column(Text)
    usage_input_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_output_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_total_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_cached_input_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_cache_write_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_reasoning_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    usage_request_count: Mapped[Optional[int]] = mapped_column(Integer)
    usage_tool_call_count: Mapped[Optional[int]] = mapped_column(Integer)
    usage_cost_decimal: Mapped[Optional[str]] = mapped_column(String(80))
    usage_cost_unit: Mapped[Optional[str]] = mapped_column(String(40))
    # The configured backend's name; llm_provider is its kind.
    backend: Mapped[Optional[str]] = mapped_column(String(32))
    llm_provider: Mapped[Optional[str]] = mapped_column(String(40))
    provider_name: Mapped[Optional[str]] = mapped_column(String(80))
    provider_model: Mapped[Optional[str]] = mapped_column(String(120))
    provider_response_id: Mapped[Optional[str]] = mapped_column(String(160))
    provider_request_id: Mapped[Optional[str]] = mapped_column(String(160))
    provider_usage_json: Mapped[Optional[str]] = mapped_column(Text)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class TransactionLLMSuggestion(Base, TimestampMixin):
    __tablename__ = "transaction_llm_suggestions"
    __table_args__ = (
        Index(
            "ix_transaction_llm_suggestions_user_txn_status",
            "user_id",
            "transaction_id",
            "status",
        ),
        UniqueConstraint(
            "transaction_id",
            "fingerprint_hash",
            name="uq_transaction_llm_suggestions_txn_fingerprint",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("llm_jobs.id"))
    fingerprint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    clean_title: Mapped[Optional[str]] = mapped_column(String(200))
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    confidence_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reason: Mapped[str] = mapped_column(Text, nullable=False)

    transaction: Mapped["Transaction"] = relationship("Transaction")
    category: Mapped[Optional["Category"]] = relationship("Category")
    job: Mapped[Optional["LLMJob"]] = relationship("LLMJob")


class RuleLLMSuggestion(Base, TimestampMixin):
    __tablename__ = "rule_llm_suggestions"
    __table_args__ = (
        Index("ix_rule_llm_suggestions_user_status", "user_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("llm_jobs.id"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    match_type: Mapped[str] = mapped_column(String(20), nullable=False)
    match_value: Mapped[str] = mapped_column(String(200), nullable=False)
    transaction_type: Mapped[Optional[str]] = mapped_column(String(20))
    min_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)
    max_amount_cents: Mapped[Optional[int]] = mapped_column(Integer)
    set_category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    add_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    confidence_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_transaction_ids_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    preview_matches_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    set_category: Mapped[Optional["Category"]] = relationship("Category")
    job: Mapped[Optional["LLMJob"]] = relationship("LLMJob")


class TransactionClassificationEvent(Base):
    __tablename__ = "transaction_classification_events"
    __table_args__ = (
        Index(
            "ix_transaction_classification_events_user_txn_created",
            "user_id",
            "transaction_id",
            "created_at",
        ),
        Index(
            "ix_transaction_classification_events_user_source_created",
            "user_id",
            "source",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    before_category_id: Mapped[Optional[int]] = mapped_column(Integer)
    after_category_id: Mapped[Optional[int]] = mapped_column(Integer)
    before_title: Mapped[Optional[str]] = mapped_column(Text)
    after_title: Mapped[Optional[str]] = mapped_column(Text)
    before_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    after_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False
    )

    transaction: Mapped["Transaction"] = relationship("Transaction")


class ReceiptAttachment(Base, TimestampMixin):
    __tablename__ = "receipt_attachments"
    __table_args__ = (
        UniqueConstraint("storage_key", name="uq_receipt_attachment_storage_key"),
        Index("ix_receipt_attachment_user_txn", "user_id", "transaction_id"),
        Index("ix_receipt_attachment_user_created", "user_id", "created_at"),
        CheckConstraint("size_bytes > 0", name="ck_receipt_attachment_size_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hex: Mapped[str] = mapped_column(String(64), nullable=False)
    # Null: never read, because the file is not an image or the feature was off.
    items_status: Mapped[Optional[str]] = mapped_column(String(12))
    items_error: Mapped[Optional[str]] = mapped_column(Text)

    transaction: Mapped["Transaction"] = relationship(
        "Transaction",
        back_populates="attachments",
    )
    items: Mapped[list["ReceiptItem"]] = relationship(
        "ReceiptItem",
        back_populates="attachment",
        cascade="all, delete-orphan",
        order_by="ReceiptItem.position",
    )


class ReceiptItem(Base):
    """One line read from a receipt image. Details its transaction; never adds to it."""

    __tablename__ = "receipt_items"
    __table_args__ = (
        Index("ix_receipt_items_attachment", "attachment_id"),
        Index("ix_receipt_items_user_product", "user_id", "product"),
        Index("ix_receipt_items_user_label", "user_id", "label"),
        CheckConstraint(
            "kind in ('item', 'discount', 'deposit')", name="ck_receipt_item_kind"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    attachment_id: Mapped[int] = mapped_column(
        ForeignKey("receipt_attachments.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    product: Mapped[str] = mapped_column(String(80), nullable=False)
    # A name the owner typed; the nightly merge never renames it away.
    product_named_by_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 3))
    unit: Mapped[Optional[str]] = mapped_column(String(10))
    unit_price_cents: Mapped[Optional[int]] = mapped_column(Integer)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    attachment: Mapped[ReceiptAttachment] = relationship(
        "ReceiptAttachment", back_populates="items"
    )


class Instrument(Base):
    """A security by ISIN, shared by all users. Name and kind stay null until known."""

    __tablename__ = "instruments"
    __table_args__ = (
        UniqueConstraint("isin", name="uq_instruments_isin"),
        CheckConstraint(
            "kind IS NULL OR kind in ('stock', 'etf', 'fund', 'etc', 'other')",
            name="ck_instruments_kind",
        ),
        CheckConstraint(
            "symbol_status in ('pending', 'resolved', 'unresolved')",
            name="ck_instruments_symbol_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    isin: Mapped[str] = mapped_column(String(12), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(200))
    kind: Mapped[Optional[str]] = mapped_column(String(10))
    yahoo_symbol: Mapped[Optional[str]] = mapped_column(String(32))
    symbol_status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="pending"
    )
    symbol_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    prices_synced_through: Mapped[Optional[date]] = mapped_column(Date)
    # The issuer's logo as PNG, fetched by ISIN and kept once found; loaded
    # only when read.
    logo_png: Mapped[Optional[bytes]] = mapped_column(LargeBinary, deferred=True)
    logo_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    has_logo: Mapped[bool] = column_property(logo_png.is_not(None))
    # The German securities number, kept once a statement shows it with the
    # ISIN, so a holdings file listing only WKNs finds the security.
    wkn: Mapped[Optional[str]] = mapped_column(String(6), index=True)


class PriceDaily(Base):
    """Unadjusted daily closing price of an instrument's Yahoo listing, in EUR micros."""

    __tablename__ = "price_daily"
    __table_args__ = (CheckConstraint("close_micros > 0", name="ck_price_daily_close"),)

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True
    )
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)


class InstrumentSplit(Base):
    """A split of an instrument's Yahoo listing: from `split_on` on, its closes
    are in the new shares, `numerator` new per `denominator` old."""

    __tablename__ = "instrument_splits"
    __table_args__ = (
        CheckConstraint(
            "numerator > 0 AND denominator > 0", name="ck_instrument_splits_ratio"
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True
    )
    split_on: Mapped[date] = mapped_column(Date, primary_key=True)
    numerator: Mapped[int] = mapped_column(Integer, nullable=False)
    denominator: Mapped[int] = mapped_column(Integer, nullable=False)


class PortfolioPreference(Base):
    """Module switches and the phone tab bar. No row means expenses on, portfolio
    off, and the default tabs."""

    __tablename__ = "portfolio_preferences"
    __table_args__ = (
        CheckConstraint(
            "portfolio_enabled OR expenses_enabled",
            name="ck_portfolio_preferences_one_module",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    portfolio_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    expenses_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    # A JSON list of tab ids in order; null for the default.
    phone_tabs_json: Mapped[Optional[str]] = mapped_column(Text)
    # The security the performance chart compares against; the market sync
    # tracks it like a booked one.
    benchmark_instrument_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL")
    )


class PortfolioAccount(Base):
    """A depot. Its transactions are recorded against it; cash lives elsewhere.

    A paper depot never counts in the real totals.
    """

    __tablename__ = "portfolio_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_portfolio_accounts_user_name"),
        UniqueConstraint(
            "user_id", "depot_number", name="uq_portfolio_accounts_user_depot_number"
        ),
        CheckConstraint("kind in ('real', 'paper')", name="ck_portfolio_accounts_kind"),
        CheckConstraint(
            "kind = 'real' OR depot_number IS NULL",
            name="ck_portfolio_accounts_paper_depot_number",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    institution: Mapped[Optional[str]] = mapped_column(String(120))
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    kind: Mapped[str] = mapped_column(
        String(10), nullable=False, default="real", server_default="real"
    )
    # The bank's number of the depot, read from its statements to route an
    # upload; a paper depot has none.
    depot_number: Mapped[Optional[str]] = mapped_column(String(40))


class PortfolioTransaction(Base):
    """One booking in a depot, the source of truth for holdings and performance.

    gross, fee and tax are magnitudes (tax is negative for a refund). net_cents is
    the broker's signed cash effect on the settlement account and is authoritative.

    The ledger also derives transient bookings from holdings snapshots and
    gaps (see `ledger.derive_entries`): never stored, with a negative id and
    the `reason` they were derived for.
    """

    __tablename__ = "portfolio_transactions"
    # The derived bookings' plain attributes below are not columns.
    __allow_unmapped__ = True
    __table_args__ = (
        UniqueConstraint(
            "account_id", "import_hash", name="uq_portfolio_transactions_account_hash"
        ),
        Index("ix_portfolio_transactions_user_date", "user_id", "occurred_on"),
        Index("ix_portfolio_transactions_account_date", "account_id", "occurred_on"),
        Index("ix_portfolio_transactions_instrument", "instrument_id"),
        CheckConstraint(
            "kind in ('buy', 'sell', 'dividend', 'fee', 'tax', "
            "'transfer_in', 'transfer_out', 'split')",
            name="ck_portfolio_transactions_kind",
        ),
        CheckConstraint(
            "source in ('manual', 'csv', 'consorsbank_pdf', 'ing_pdf')",
            name="ck_portfolio_transactions_source",
        ),
        CheckConstraint(
            "gross_cents >= 0 AND fee_cents >= 0",
            name="ck_portfolio_transactions_magnitudes",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_accounts.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    instrument_id: Mapped[Optional[int]] = mapped_column(ForeignKey("instruments.id"))
    quantity_e8: Mapped[Optional[int]] = mapped_column(BigInteger)
    price_micros: Mapped[Optional[int]] = mapped_column(BigInteger)
    gross_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fee_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tax_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    split_numerator: Mapped[Optional[int]] = mapped_column(Integer)
    split_denominator: Mapped[Optional[int]] = mapped_column(Integer)
    carried_cost_cents: Mapped[Optional[int]] = mapped_column(Integer)
    carried_acquired_on: Mapped[Optional[date]] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    import_hash: Mapped[Optional[str]] = mapped_column(String(64))
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    instrument: Mapped[Optional[Instrument]] = relationship("Instrument")

    # Derived bookings only: why (`ledger.DerivedReason`), the snapshot that
    # shows the difference, and for missing shares the sale or transfer out
    # they precede.
    reason: Optional[str] = None
    snapshot_id: Optional[int] = None
    sale_id: Optional[int] = None


class PortfolioHoldingSnapshot(Base):
    """A depot's holdings as its bank reported them at the end of a day, from
    a holdings file. The ledger derives the differences to its bookings;
    a snapshot is deleted, never edited."""

    __tablename__ = "portfolio_holding_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "content_hash",
            name="uq_portfolio_holding_snapshots_account_hash",
        ),
        CheckConstraint(
            "source in ('consorsbank_csv')",
            name="ck_portfolio_holding_snapshots_source",
        ),
        CheckConstraint(
            "quantity_decimals >= 0 AND quantity_decimals <= 8",
            name="ck_portfolio_holding_snapshots_decimals",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_accounts.id", ondelete="CASCADE"), nullable=False
    )
    taken_on: Mapped[date] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    # The file's hash, so the same file is not imported twice.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The decimals the file gives quantities in: the ledger compares at them.
    quantity_decimals: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    positions: Mapped[list["PortfolioHoldingSnapshotPosition"]] = relationship(
        "PortfolioHoldingSnapshotPosition",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="PortfolioHoldingSnapshotPosition.instrument_id",
    )


class PortfolioHoldingSnapshotPosition(Base):
    """One security in a holdings snapshot, with its cost as the bank reports
    it (Einstandswert, fees included)."""

    __tablename__ = "portfolio_holding_snapshot_positions"
    __table_args__ = (
        CheckConstraint(
            "quantity_e8 > 0 AND cost_cents >= 0",
            name="ck_portfolio_holding_snapshot_positions_amounts",
        ),
        Index("ix_portfolio_holding_snapshot_positions_instrument", "instrument_id"),
    )

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_holding_snapshots.id", ondelete="CASCADE"),
        primary_key=True,
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id"), primary_key=True
    )
    quantity_e8: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    instrument: Mapped[Instrument] = relationship("Instrument")


class PortfolioManualPrice(Base):
    """A user's own price for an instrument on a date; it overrides stored closes."""

    __tablename__ = "portfolio_manual_prices"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "instrument_id",
            "price_date",
            name="uq_portfolio_manual_prices_user_instrument_date",
        ),
        CheckConstraint("price_micros > 0", name="ck_portfolio_manual_prices_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id"), nullable=False
    )
    price_date: Mapped[date] = mapped_column(Date, nullable=False)
    price_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MarketSeries(Base):
    """A Yahoo price series that needs no ISIN, shared by all users: a CFD's
    underlying such as GC=F or BTC-USD, or an exchange rate such as USDEUR=X.
    Its closes are in `currency`."""

    __tablename__ = "market_series"
    __table_args__ = (UniqueConstraint("symbol", name="uq_market_series_symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    synced_through: Mapped[Optional[date]] = mapped_column(Date)


class MarketSeriesClose(Base):
    """A daily close of a market series in micros of its currency, as traded."""

    __tablename__ = "market_series_closes"
    __table_args__ = (
        CheckConstraint("close_micros > 0", name="ck_market_series_closes_close"),
    )

    series_id: Mapped[int] = mapped_column(
        ForeignKey("market_series.id", ondelete="CASCADE"), primary_key=True
    )
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PortfolioCfd(Base):
    """A contract for difference in a paper depot: a long or short position on
    a market series, held with a margin.

    Its result is direction × units × (price − open price) in the underlying's
    currency; its value is the margin plus that result, each in euros at the
    day's rate. A closed one keeps its close price."""

    __tablename__ = "portfolio_cfds"
    __table_args__ = (
        CheckConstraint(
            "direction in ('long', 'short')", name="ck_portfolio_cfds_direction"
        ),
        CheckConstraint("units_e8 > 0", name="ck_portfolio_cfds_units"),
        CheckConstraint("open_price_micros > 0", name="ck_portfolio_cfds_open_price"),
        CheckConstraint("margin_cents > 0", name="ck_portfolio_cfds_margin"),
        CheckConstraint(
            "(closed_on IS NULL) = (close_price_micros IS NULL)",
            name="ck_portfolio_cfds_close",
        ),
        CheckConstraint(
            "close_price_micros IS NULL OR close_price_micros > 0",
            name="ck_portfolio_cfds_close_price",
        ),
        CheckConstraint(
            "closed_on IS NULL OR closed_on >= opened_on",
            name="ck_portfolio_cfds_close_after_open",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    series_id: Mapped[int] = mapped_column(
        ForeignKey("market_series.id"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(5), nullable=False)
    units_e8: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # In the underlying's currency.
    open_price_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    opened_on: Mapped[date] = mapped_column(Date, nullable=False)
    # The money put up, in `margin_currency` (a broker's account currency).
    margin_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    margin_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    closed_on: Mapped[Optional[date]] = mapped_column(Date)
    close_price_micros: Mapped[Optional[int]] = mapped_column(BigInteger)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    series: Mapped[MarketSeries] = relationship("MarketSeries")


class PortfolioCfdFee(Base):
    """A charge on a paper depot's CFDs of one underlying, such as overnight
    financing, in euro cents. Brokers report such fees per underlying, so it
    belongs to no single position; it lowers the depot's value from its day."""

    __tablename__ = "portfolio_cfd_fees"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_portfolio_cfd_fees_amount"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    series_id: Mapped[int] = mapped_column(
        ForeignKey("market_series.id"), nullable=False
    )
    charged_on: Mapped[date] = mapped_column(Date, nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)

    series: Mapped[MarketSeries] = relationship("MarketSeries")


class PortfolioInstrumentSetting(Base):
    """A user's own note and tag for a security."""

    __tablename__ = "portfolio_instrument_settings"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True
    )
    note: Mapped[Optional[str]] = mapped_column(Text)
    tag: Mapped[Optional[str]] = mapped_column(String(60))


class PortfolioTagTarget(Base):
    """A user's target share of the real depots' value for a tag."""

    __tablename__ = "portfolio_tag_targets"
    __table_args__ = (
        CheckConstraint(
            "target_bp >= 0 AND target_bp <= 10000",
            name="ck_portfolio_tag_targets_target",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    tag: Mapped[str] = mapped_column(String(60), primary_key=True)
    # Basis points: 2500 is 25 %.
    target_bp: Mapped[int] = mapped_column(Integer, nullable=False)
