from __future__ import annotations

import datetime as dt
import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from expenses.core.localization import translate
from expenses.core.response_model import OutModel
from expenses.db.models import (
    CATEGORY_COLOR_SLOTS,
    BudgetFrequency,
    CurrencyCode,
    IntervalUnit,
    MonthDayPolicy,
    RuleMatchType,
    TransactionType,
)

# Sums of many amounts this large stay exact in SQLite integers and in the
# clients' floating-point numbers.
MAX_AMOUNT_CENTS = 1_000_000_000_000
# Date arithmetic around a ledger date (month ends, lifespans, periods) stays
# inside what `date` can hold.
MIN_LEDGER_DATE = date(1900, 1, 1)
MAX_LEDGER_DATE = date(2199, 12, 31)


class ReportOptions(BaseModel):
    start: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    end: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    sections: list[str] = Field(
        default_factory=lambda: [
            "summary",
            "category_breakdown",
            "recent_transactions",
        ]
    )
    include_cents: bool = True
    notes: Optional[str] = Field(default=None, max_length=2000)
    transaction_type: Optional[TransactionType] = None
    category_ids: Optional[list[int]] = None
    tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)
    transactions_sort: Literal["newest", "oldest"] = "newest"
    show_running_balance: bool = False
    include_category_subtotals: bool = False

    @model_validator(mode="after")
    def validate_tag_scope(self):
        if self.tag_ids and self.excluded_tag_ids:
            raise ValueError(
                "A report cannot include and exclude tags at the same time"
            )
        return self


class AuthCredentialsIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_non_blank_credentials(self):
        normalized_username = self.username.strip()
        if not normalized_username:
            raise ValueError("Username cannot be blank")
        if not self.password.strip():
            raise ValueError("Password cannot be blank")
        self.username = normalized_username
        return self


class MobileAuthCredentialsIn(AuthCredentialsIn):
    device_id: str = Field(..., min_length=1, max_length=120)
    device_name: str = Field(..., min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_device_fields(self):
        self.device_id = self.device_id.strip()
        self.device_name = self.device_name.strip()
        if not self.device_id:
            raise ValueError("Device ID cannot be blank")
        if not self.device_name:
            raise ValueError("Device name cannot be blank")
        return self


class MobileSessionOut(OutModel):
    id: int
    device_id: str
    device_name: str
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    elevated_until: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# Destinations a user can put in the phone tab bar. More stays last, outside it;
# clients hide destinations of a module that is off.
PhoneTab = Literal[
    "dashboard",
    "transactions",
    "budgets",
    "insights",
    "forecast",
    "recurring",
    "templates",
    "rules",
    "categories",
    "tags",
    "what-if",
    "reconcile",
    "reports",
    "digest",
    "assistant",
    "portfolio",
    "portfolio-activity",
    "portfolio-dividends",
    "portfolio-year",
]


class AuthUserOut(OutModel):
    id: int
    username: str
    is_admin: bool
    expenses_enabled: bool
    portfolio_enabled: bool
    phone_tabs: Optional[list[PhoneTab]]


class MobileAuthIdentityOut(OutModel):
    authenticated: bool
    user: Optional[AuthUserOut] = None
    token: Optional[str] = None
    session: Optional[MobileSessionOut] = None


class AuthenticatedOut(OutModel):
    authenticated: bool


class AuthIdentityOut(AuthenticatedOut):
    user: Optional[AuthUserOut] = None


class AuthSignupOut(OutModel):
    created: bool
    user: AuthUserOut


class AuthBootstrapStatusOut(OutModel):
    setup_required: bool
    setup_allowed: bool
    setup_token_required: bool
    signup_allowed: bool
    ai_features: list[str]
    authenticated: bool
    user: Optional[AuthUserOut] = None
    uncategorized_count: Optional[int] = None


class CsrfTokenOut(OutModel):
    token: str


class MobileStatusOut(OutModel):
    app: str
    version: str
    setup_required: bool
    setup_token_required: bool
    signup_allowed: bool
    timezone: str
    receipt_max_bytes: int
    ai_features: list[str]


# Keeps a recurring schedule's steps far inside what `date` can hold.
MAX_RECURRING_INTERVAL_COUNT = 1000


class RecurringPreviewIn(BaseModel):
    start_date: date
    interval_unit: IntervalUnit = IntervalUnit.month
    interval_count: int = Field(default=1, ge=1, le=MAX_RECURRING_INTERVAL_COUNT)
    month_day_policy: MonthDayPolicy = MonthDayPolicy.snap_to_end
    skip_weekends: bool = False
    # A saved rule's anchor, when previewing from its next occurrence rather than its start.
    rule_anchor_date: Optional[date] = None

    @property
    def anchor_date(self) -> date:
        return self.rule_anchor_date or self.start_date


class RecurringPreviewOut(OutModel):
    occurrences: list[date]
    error: Optional[str] = None


class PeriodOut(OutModel):
    slug: str
    start: date
    end: date


class DateRangeOut(OutModel):
    start: date
    end: date


# A category's palette slot; clients map each slot to a color per theme.
CategoryColor = Annotated[int, Field(ge=1, le=CATEGORY_COLOR_SLOTS)]


class CategorySummaryOut(OutModel):
    id: int
    name: str
    type: Optional[str] = None
    icon: Optional[str] = None
    color: CategoryColor


class CategoryListItemOut(CategorySummaryOut):
    archived_at: Optional[datetime] = None
    order: int
    usage_count: int = 0
    expense_cents: int = 0
    income_cents: int = 0


class CategoryOut(CategorySummaryOut):
    archived_at: Optional[datetime] = None
    order: int


class CategoriesResponseOut(OutModel):
    period: PeriodOut
    categories: list[CategoryListItemOut]


class TransactionTagOut(OutModel):
    id: int
    name: str


class FilterTagOut(TransactionTagOut):
    archived_at: Optional[datetime] = None


class TagAutoAttachPeriod(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def validate_date_order(self):
        if self.start > self.end:
            raise ValueError("Auto-attach start date must be on or before end date")
        return self


class TagOut(TransactionTagOut):
    color: Optional[str] = None
    is_hidden_from_budget: bool
    is_hidden_from_filters: bool
    auto_attach_period: Optional[TagAutoAttachPeriod] = None
    archived_at: Optional[datetime] = None
    usage_count: int = 0
    expense_cents: int = 0
    income_cents: int = 0
    created_at: datetime


class TagMutationOut(TransactionTagOut):
    color: Optional[str] = None
    is_hidden_from_budget: bool
    is_hidden_from_filters: bool
    auto_attach_period: Optional[TagAutoAttachPeriod] = None
    archived_at: Optional[datetime] = None
    created_at: datetime


class TagsResponseOut(OutModel):
    period: PeriodOut
    tags: list[TagOut]


class TransactionTemplateOut(OutModel):
    id: int
    name: str
    type: TransactionType
    category_id: int
    category: Optional[CategorySummaryOut]
    default_amount_cents: Optional[int] = None
    title: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    sort_order: int


class TemplatesResponseOut(OutModel):
    templates: list[TransactionTemplateOut]


class TransactionListItemOut(OutModel):
    id: int
    date: date
    occurred_at: datetime
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    is_reimbursement: bool
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tags: list[TransactionTagOut] = Field(default_factory=list)
    has_attachments: bool = False
    # Echo verbatim as expected_updated_at when saving.
    updated_at: datetime


class DurablePurchaseOut(OutModel):
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None


class DurablePurchaseMutationOut(OutModel):
    transaction_id: int
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None


class TransactionBankRowOut(OutModel):
    id: int
    account_label: str
    booking_date: date


class TransactionDetailOut(OutModel):
    id: int
    date: date
    occurred_at: Optional[datetime] = None
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    created_at: datetime
    # Echo verbatim as expected_updated_at when saving.
    updated_at: datetime
    category_id: Optional[int] = None
    category: Optional[CategorySummaryOut] = None
    title: str
    description: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    is_reimbursement: bool
    tags: list[str] = Field(default_factory=list)
    durable_purchase: Optional[DurablePurchaseOut] = None
    attachments: list[ReceiptAttachmentOut] = Field(default_factory=list)
    bank_row: Optional[TransactionBankRowOut] = None


class TransactionSavedOut(OutModel):
    id: int
    updated_at: datetime


class ErrorDetailOut(OutModel):
    detail: str


class TransactionFiltersOut(OutModel):
    type: Optional[str] = None
    category_id: Optional[int] = None
    tag_id: Optional[int] = None
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)
    query: Optional[str] = None


class TransactionsResponseOut(OutModel):
    items: list[TransactionListItemOut]
    page: int
    limit: int
    has_more: bool
    total: int
    period: PeriodOut
    filters: TransactionFiltersOut
    categories: list[CategorySummaryOut]
    tags: list[FilterTagOut]


class DeletedTransactionOut(OutModel):
    id: int
    date: date
    type: TransactionType
    amount_cents: int
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    deleted_at: Optional[datetime] = None


class DeletedTransactionsResponseOut(OutModel):
    transactions: list[DeletedTransactionOut]
    total: int


class TransactionIdsIn(BaseModel):
    ids: list[int] = Field(..., max_length=1000)


class TransactionsRestoredOut(OutModel):
    restored: int


class TransactionsPurgedOut(OutModel):
    deleted: int


class IdOut(OutModel):
    id: int


class StatusOut(OutModel):
    status: str


class PermanentDeleteTransactionOut(StatusOut):
    attachments_count: int
    deleted_count: int


class DashboardFiltersOut(OutModel):
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)


class DashboardKpisOut(OutModel):
    income: int
    expenses: int
    balance: int


class DashboardSparklinesOut(OutModel):
    income: Optional[str] = None
    expenses: Optional[str] = None
    balance: Optional[str] = None


class DashboardDeltasOut(OutModel):
    income: int
    expenses: int
    balance: int


class BreakdownItemOut(OutModel):
    category_id: Optional[int] = Field(
        None, validation_alias=AliasChoices("category_id", "id")
    )
    name: str
    amount_cents: int
    percent: float


class DashboardDonutOut(OutModel):
    has_any_transactions: bool
    mode: Optional[Literal["both", "expense-only", "income-only"]] = None
    expense_breakdown: Optional[list[BreakdownItemOut]] = None
    income_breakdown: Optional[list[BreakdownItemOut]] = None


class CategoryShareOut(OutModel):
    id: int
    name: str
    amount_cents: int
    # 0 stays an integer when nothing was spent or earned.
    percent: int | float


class CategoryBreakdownItemOut(CategoryShareOut):
    category_id: int


class CategoryBandSegmentOut(OutModel):
    category_id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    amount_cents: int


class CategoryBandMonthOut(OutModel):
    month: str
    # None for a month that ends before the first balance anchor.
    balance_cents: Optional[int] = None
    total_cents: int
    segments: list[CategoryBandSegmentOut]


class CategoryBandsOut(OutModel):
    months: list[CategoryBandMonthOut]


class TagDetailDonutOut(OutModel):
    mode: Literal["both"]
    expense_breakdown: list[CategoryShareOut]
    income_breakdown: list[CategoryShareOut]
    has_any_transactions: bool


class TagDetailTransactionOut(OutModel):
    id: int
    date: date
    # Preformatted with the configured zone's offset, which may include seconds.
    occurred_at: str
    type: TransactionType
    amount_cents: int
    net_amount_cents: int
    reimbursed_total_cents: int
    is_reimbursement: bool
    category: Optional[CategorySummaryOut] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: list[TransactionTagOut]


class TagDetailOut(OutModel):
    tag: TagMutationOut
    period: PeriodOut
    kpis: DashboardKpisOut
    sparklines: DashboardSparklinesOut
    donut: TagDetailDonutOut
    transactions: list[TagDetailTransactionOut]


class DashboardDurablePurchaseOut(OutModel):
    id: int
    transaction_id: int
    expected_lifespan_days: int
    acquired_on: date
    ended_on: Optional[date] = None
    # Whether ended_on has come; an item with a later end date is still in use.
    ended: bool
    days_owned: int
    cost_per_day_cents: float
    actual_cost_per_day_cents: float
    amortized_cents: int
    remaining_cents: int
    percent_amortized: float
    fully_amortized: bool
    paid_for_itself_on: date
    original_amount_cents: int
    net_amount_cents: int
    title: Optional[str] = None
    category: Optional[CategorySummaryOut] = None


class DashboardBudgetPaceOut(OutModel):
    velocity_ratio: float
    projected_cents: int
    budget_cents: int
    spent_cents: int
    remaining_cents: int
    daily_remaining_cents: int
    days_remaining: int
    sparkline: str


class DashboardCategoryBudgetPulseOut(OutModel):
    scope_category_id: int
    scope_label: str
    amount_cents: int
    spent_cents: int
    remaining_cents: int
    velocity_ratio: float


class DashboardCategoryBudgetSummaryOut(OutModel):
    total: int
    needs_attention: int
    priority: DashboardCategoryBudgetPulseOut


class DashboardResponseOut(OutModel):
    period: PeriodOut
    filters: DashboardFiltersOut
    kpis: DashboardKpisOut
    sparklines: DashboardSparklinesOut
    deltas: Optional[DashboardDeltasOut] = None
    # The window `deltas` compares with; for a period in progress, as many days
    # at the start of the previous period as have passed (null with `deltas`).
    comparison_period: Optional[DateRangeOut] = None
    donut: DashboardDonutOut
    recent: list[TransactionListItemOut]
    categories: list[CategorySummaryOut]
    tags: list[FilterTagOut]
    durable_purchases: Optional[list[DashboardDurablePurchaseOut]] = None
    budget_pace: Optional[DashboardBudgetPaceOut] = None
    category_budget_pulse: Optional[list[DashboardCategoryBudgetPulseOut]] = None
    category_budget_summary: Optional[DashboardCategoryBudgetSummaryOut] = None


class InsightsFiltersOut(OutModel):
    tag_id: Optional[int] = None
    included_tag_ids: list[int] = Field(default_factory=list)
    excluded_tag_ids: list[int] = Field(default_factory=list)


class InsightsCategoryOut(OutModel):
    id: int
    name: str
    type: Literal["income", "expense"]
    icon: Optional[str] = None
    color: CategoryColor


class InsightsMonthlySeriesPointOut(OutModel):
    year: int
    month: int
    label: str
    income_cents: int
    expense_cents: int
    net_cents: int


class InsightsDeltaItemOut(OutModel):
    category_id: int
    category_name: str
    current_cents: int
    previous_cents: int
    delta_cents: int


class InsightsDeltasOut(OutModel):
    increases: list[InsightsDeltaItemOut]
    decreases: list[InsightsDeltaItemOut]


class InsightsTopTagOut(OutModel):
    id: int
    name: str
    amount_cents: int


class InsightsTrendPointOut(OutModel):
    year: int
    month: int
    label: str
    amount_cents: int


class InsightsBudgetEffectiveOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    source: str
    source_id: int


class InsightsBudgetProgressOut(OutModel):
    spent_cents: int
    remaining_cents: int


class InsightsResponseOut(OutModel):
    period: PeriodOut
    filters: InsightsFiltersOut
    tags: list[FilterTagOut]
    categories: list[InsightsCategoryOut]
    series: list[InsightsMonthlySeriesPointOut]
    expense_breakdown: list[BreakdownItemOut]
    income_breakdown: list[BreakdownItemOut]
    deltas: InsightsDeltasOut
    top_tags: list[InsightsTopTagOut]
    trend_category_id: Optional[int] = None
    trend: list[InsightsTrendPointOut]
    budget_month: str
    budget_effective: list[InsightsBudgetEffectiveOut]
    budget_progress: dict[str, InsightsBudgetProgressOut]
    recurring_cents: int
    # Totals for the exact period, net of reimbursements. `series` covers whole
    # months and at most 12 of them.
    income_cents: int
    expense_cents: int
    # Calendar months the period spans; for all time, the months with transactions.
    month_count: int
    # Months over before today that `series` shows wholly inside the period
    # (for all time, only those with transactions), and their average spending.
    # The month in progress never counts; the average is null without one.
    full_month_count: int
    average_monthly_expense_cents: Optional[int] = None


class InsightsMonthGridRowOut(OutModel):
    id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    values_cents: list[int]


class InsightsMonthGridResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsMonthGridRowOut]


class InsightsRecurringSplitRowOut(OutModel):
    month: str
    recurring_cents: int
    other_cents: int


class InsightsRecurringSplitResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsRecurringSplitRowOut]


class InsightsDayAmountOut(OutModel):
    date: date
    amount_cents: int


class InsightsDayCalendarResponseOut(OutModel):
    start: date
    end: date
    days: list[InsightsDayAmountOut]
    weekday_avg_cents: list[int]
    weekend_share: float


class InsightsBudgetHistoryCellOut(OutModel):
    month: str
    budget_cents: Optional[int] = None
    spent_cents: int


class InsightsBudgetHistoryRowOut(OutModel):
    category_id: Optional[int] = None
    name: str
    icon: Optional[str] = None
    first_month: Optional[str] = None
    cells: list[InsightsBudgetHistoryCellOut]


class InsightsBudgetHistoryResponseOut(OutModel):
    months: list[str]
    current_month: str
    rows: list[InsightsBudgetHistoryRowOut]


class BalanceHistoryPointOut(OutModel):
    month: str
    balance_cents: int


class BalanceHistoryResponseOut(OutModel):
    months: list[BalanceHistoryPointOut]


class InsightsFlowNodeOut(OutModel):
    id: str
    label: str
    type: Literal["income", "expense", "savings", "deficit"]
    amount_cents: int
    category_id: Optional[int] = None


class InsightsFlowLinkOut(OutModel):
    from_: str = Field(alias="from")
    to: str
    amount_cents: int


class InsightsFlowResponseOut(OutModel):
    period: PeriodOut
    filters: InsightsFiltersOut
    nodes: list[InsightsFlowNodeOut]
    links: list[InsightsFlowLinkOut]


class DurablePurchasesResponseOut(OutModel):
    items: list[DashboardDurablePurchaseOut]


class BankStatementPreviewRowOut(OutModel):
    booking_date: date
    value_date: Optional[date] = None
    amount_cents: int
    currency: str
    payee: Optional[str] = None
    booking_text: Optional[str] = None
    purpose: Optional[str] = None
    raw_description: str
    duplicate: bool


class BankStatementPreviewResponseOut(OutModel):
    account_label: str
    rows: list[BankStatementPreviewRowOut]
    errors: list[str]
    new_count: int
    duplicate_count: int


class BankStatementImportResponseOut(OutModel):
    imported_count: int
    duplicate_count: int


class BankReconciliationSummaryOut(OutModel):
    row_count: int
    unresolved_count: int
    suggested_count: int
    matched_count: int
    reviewed_count: int
    bank_total_cents: int
    only_in_expenses_count: int


class BankReconciliationTransactionOut(OutModel):
    id: int
    date: date
    type: Literal["income", "expense"]
    amount_cents: int
    signed_amount_cents: int
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    category_id: Optional[int] = None
    category_icon: Optional[str] = None
    date_delta_days: int


class BankStatementRowOut(OutModel):
    id: int
    account_label: str
    booking_date: date
    value_date: Optional[date] = None
    amount_cents: int
    currency: str
    payee: Optional[str] = None
    booking_text: Optional[str] = None
    purpose: Optional[str] = None
    raw_description: str
    reviewed_at: Optional[datetime] = None
    resolution: Optional[Literal["matched", "created", "ignored"]] = None
    resolved_at: Optional[datetime] = None
    ignore_reason: Optional[str] = None
    status: Literal["matched", "suggested", "ambiguous", "missing", "reviewed"]
    candidate_count: int
    candidates: list[BankReconciliationTransactionOut]
    suggested_transaction: Optional[BankReconciliationTransactionOut] = None


class BankReconciliationResponseOut(OutModel):
    summary: BankReconciliationSummaryOut
    rows: list[BankStatementRowOut]
    only_in_expenses: list[BankReconciliationTransactionOut]


class BankRowActionResponseOut(StatusOut):
    transaction_id: Optional[int] = None
    # Set when a match changed the transaction amount to the bank amount.
    previous_amount_cents: Optional[int] = None


class BankRowsPageOut(OutModel):
    items: list[BankStatementRowOut]
    total: int
    page: int
    limit: int


class BankAccountOut(OutModel):
    label: str
    row_count: int
    last_import_at: Optional[datetime] = None


class BankAccountsResponseOut(OutModel):
    accounts: list[BankAccountOut]


class BankRowIgnoreIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=200)

    @model_validator(mode="after")
    def normalize_reason(self):
        if self.reason is not None:
            self.reason = self.reason.strip() or None
        return self


class BankRowReopenIn(BaseModel):
    trash_created_transaction: bool = False
    # An Undo sends the outcome it reverses, so a row changed since is left as it is.
    expected_resolution: Optional[Literal["matched", "created", "ignored"]] = None
    expected_transaction_id: Optional[int] = None
    # Undoing a match that set the bank amount restores the amount it replaced.
    restore_amount_cents: Optional[int] = Field(None, ge=0)


class BankRowsReopenItemIn(BaseModel):
    row_id: int
    expected_resolution: Literal["matched", "ignored"]
    expected_transaction_id: Optional[int] = None


class BankRowsReopenIn(BaseModel):
    # An Undo of a bulk action; rows changed since are left as they are.
    rows: list[BankRowsReopenItemIn] = Field(..., max_length=500)


class BankAcceptSuggestionsIn(BaseModel):
    row_ids: list[int] = Field(..., max_length=500)


class BankIgnoreOpenIn(BaseModel):
    # The account filter; without it every row to review is ignored.
    account: Optional[str] = None


class BankIgnoreOpenOut(OutModel):
    # The rows ignored by this request, so an Undo can reopen them.
    row_ids: list[int]


class BankAcceptedMatchOut(OutModel):
    row_id: int
    transaction_id: int


class BankAcceptSuggestionsOut(OutModel):
    # The rows matched by this request; rows without exactly one candidate are skipped.
    matches: list[BankAcceptedMatchOut]


class BankRowCandidatesOut(OutModel):
    items: list[BankReconciliationTransactionOut]


class BankRowMatchIn(BaseModel):
    transaction_id: int
    update_amount_to_bank: bool = False
    # `created` restores a created row when its reopening is undone, taking its
    # transaction back out of Trash.
    resolution: Literal["matched", "created"] = "matched"


class BankTransactionCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    category_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    tag_ids: list[int] = Field(default_factory=list, max_length=50)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def normalize_text(self):
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("Title cannot be blank")
        if self.description is not None:
            self.description = self.description.strip() or None
        if self.notes is not None:
            self.notes = self.notes.strip() or None
        return self


class AdminInfoOut(OutModel):
    app_version: str
    environment: str
    db_path: str
    db_size_mb: float
    db_modified: Optional[datetime] = None
    log_path: str
    log_size_mb: float
    log_modified: Optional[datetime] = None
    log_retained_files: int
    users_count: int


class AdminSystemHealthOut(OutModel):
    cpu_temp_celsius: Optional[float] = None
    cpu_load_percent: float
    ram_used_bytes: int
    ram_total_bytes: int
    disk_used_bytes: int
    disk_total_bytes: int
    disk_free_bytes: int
    db_size_bytes: int
    receipts_size_bytes: int
    status: Literal["healthy", "warm", "critical"]
    status_reason: Optional[str] = None


class AdminLogsResponseOut(OutModel):
    entries: list[dict[str, Any]]
    next_cursor: Optional[str] = None


class AdminPurgeDeletedIn(BaseModel):
    days: int = Field(default=30, ge=1)


class SystemHealthValidationOverrideOut(OutModel):
    profile: Optional[Literal["healthy", "warm", "critical"]] = None


class AdminPurgeDeletedOut(StatusOut):
    count: int
    attachments_count: int


class AdminPurgeDeletedPreviewOut(OutModel):
    count: int


class AdminRebuildRollupsOut(StatusOut):
    rebuilt_users: int


class AdminRecurringCatchUpOut(StatusOut):
    advanced_rules: int
    overdue_rules: int
    updated: bool


class MobileSessionsResponseOut(OutModel):
    sessions: list[MobileSessionOut]


class AdminElevationOut(OutModel):
    elevated: bool
    elevated_until: Optional[datetime] = None


class AdminElevationIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_non_blank_password(self):
        if not self.password.strip():
            raise ValueError("Password cannot be blank")
        return self


class BudgetOverrideIn(BaseModel):
    year: int = Field(..., ge=MIN_LEDGER_DATE.year, le=MAX_LEDGER_DATE.year)
    month: int = Field(..., ge=1, le=12)
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)


class BudgetTemplateIn(BaseModel):
    frequency: BudgetFrequency
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    starts_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    ends_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )


class BudgetTemplateApplyFromIn(BaseModel):
    frequency: BudgetFrequency
    category_id: Optional[int] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    starts_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)


class BudgetCategoryOut(OutModel):
    id: int
    name: str
    type: str
    icon: Optional[str] = None
    color: CategoryColor
    archived_at: Optional[datetime] = None


class BudgetScopeOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    source: str
    source_id: int


class BudgetProgressOut(OutModel):
    scope_category_id: Optional[int] = None
    spent_cents: int
    remaining_cents: int
    velocity_ratio: float
    daily_remaining_cents: int
    projected_total_cents: int
    days_elapsed: int
    days_remaining: int


class BudgetTemplateRowOut(OutModel):
    id: int
    frequency: str
    category: Optional[CategorySummaryOut] = None
    amount_cents: int
    starts_on: date
    ends_on: Optional[date] = None


class BudgetYearSpentOut(OutModel):
    scope_category_id: Optional[int] = None
    spent_cents: int


class BudgetsResponseOut(OutModel):
    view: str
    year: int
    month: int
    month_value: str
    budgets: list[BudgetScopeOut]
    progress: list[BudgetProgressOut]
    categories: list[BudgetCategoryOut]
    templates: list[BudgetTemplateRowOut]
    year_value: int
    yearly_budgets: list[BudgetScopeOut]
    yearly_spent: list[BudgetYearSpentOut]
    default_month_template_start: date
    default_year_template_start: date


class BudgetOverrideOut(OutModel):
    id: int
    year: int
    month: int
    category_id: Optional[int] = None
    amount_cents: int


class BudgetTemplateMutationOut(OutModel):
    id: int
    frequency: str
    category_id: Optional[int] = None
    amount_cents: int
    starts_on: date
    ends_on: Optional[date] = None


class BudgetBurndownTransactionOut(OutModel):
    id: int
    title: str
    amount_cents: int


class BudgetBurndownTopDayOut(OutModel):
    day: int
    date: Optional[dt.date] = None
    total_cents: int
    transactions: list[BudgetBurndownTransactionOut]


class BudgetBurndownPointOut(OutModel):
    day: int
    cumulative_cents: int


class BudgetBurndownResponseOut(OutModel):
    budget_amount_cents: int
    days_in_month: int
    daily_series: list[BudgetBurndownPointOut]
    compare_month: Optional[str] = None
    compare_daily_series: list[BudgetBurndownPointOut]
    top_spending_days: list[BudgetBurndownTopDayOut]


class CategoryIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    type: TransactionType
    icon: Optional[str] = Field(None, max_length=50)
    # Without one, the category gets the slot its type uses least.
    color: Optional[CategoryColor] = None
    order: int = 0

    @model_validator(mode="after")
    def normalize_name(self):
        clean_name = self.name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be blank")
        self.name = clean_name
        return self


class CategoryUpdateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    icon: Optional[str] = Field(None, max_length=50)
    # Without one, the category keeps its color.
    color: Optional[CategoryColor] = None
    order: int = 0

    @model_validator(mode="after")
    def normalize_name(self):
        clean_name = self.name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be blank")
        self.name = clean_name
        return self


class TransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: dt.date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    occurred_at: datetime
    type: TransactionType
    is_reimbursement: Optional[bool] = None
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    category_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    latitude: Optional[Decimal] = None
    longitude: Optional[Decimal] = None
    tags: list[str] = Field(default_factory=list)
    # Update only: the updated_at the client loaded, echoed verbatim. A newer
    # stored value means another save happened since, and the update is refused.
    expected_updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def validate_coordinate_input_types(cls, data):
        if not isinstance(data, dict):
            return data
        latitude_provided = "latitude" in data
        longitude_provided = "longitude" in data
        if latitude_provided != longitude_provided:
            raise ValueError("Latitude and longitude must both be provided")
        for field_name in ("latitude", "longitude"):
            value = data.get(field_name)
            if value is None:
                continue
            if isinstance(value, bool):
                raise ValueError(
                    translate("{field_name} must be a number", field_name=field_name)
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(
                    translate(
                        "{field_name} must be a finite number", field_name=field_name
                    )
                )
            if isinstance(value, Decimal) and not value.is_finite():
                raise ValueError(
                    translate(
                        "{field_name} must be a finite number", field_name=field_name
                    )
                )
        return data

    @model_validator(mode="after")
    def validate_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must both be provided")
        if self.latitude is not None:
            if not self.latitude.is_finite():
                raise ValueError("Latitude must be a finite number")
            if self.latitude < -90 or self.latitude > 90:
                raise ValueError("Latitude must be between -90 and 90")
        if self.longitude is not None:
            if not self.longitude.is_finite():
                raise ValueError("Longitude must be a finite number")
            if self.longitude < -180 or self.longitude > 180:
                raise ValueError("Longitude must be between -180 and 180")
        return self

    @model_validator(mode="after")
    def validate_occurred_at(self):
        if not MIN_LEDGER_DATE <= self.occurred_at.date() <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "occurred_at must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                    MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                    MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                )
            )
        return self


class TransactionTemplateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: TransactionType
    category_id: int
    default_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    title: Optional[str] = Field(default=None, max_length=200)
    tags: list[str] = Field(default_factory=list)


class TemplateReorderIn(BaseModel):
    template_ids: list[int] = Field(default_factory=list)


# 100 years.
MAX_DURABLE_LIFESPAN_DAYS = 36_500


class DurablePurchaseIn(BaseModel):
    expected_lifespan_days: int = Field(..., gt=0, le=MAX_DURABLE_LIFESPAN_DAYS)
    acquired_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
    ended_on: Optional[date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )


class ScenarioRemoveRuleIn(BaseModel):
    type: Literal["remove_rule"]
    rule_id: int


class ScenarioAddRuleIn(BaseModel):
    type: Literal["add_rule"]
    name: str = Field(..., min_length=1, max_length=120)
    tx_type: TransactionType
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    interval: Literal["monthly", "yearly", "weekly"]


class ScenarioModifyRuleIn(BaseModel):
    type: Literal["modify_rule"]
    rule_id: int
    new_amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    effective_month: str = Field(..., pattern=r"^\d{4}-\d{2}$")


class ScenarioOneTimeIn(BaseModel):
    type: Literal["one_time"]
    name: str = Field(..., min_length=1, max_length=120)
    tx_type: TransactionType
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")


class ScenarioAdjustCategoryIn(BaseModel):
    type: Literal["adjust_category"]
    category_id: int
    new_monthly_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)


ScenarioModificationIn = Annotated[
    ScenarioRemoveRuleIn
    | ScenarioAddRuleIn
    | ScenarioModifyRuleIn
    | ScenarioOneTimeIn
    | ScenarioAdjustCategoryIn,
    Field(discriminator="type"),
]


class ForecastScenarioIn(BaseModel):
    horizon: Literal[3, 6, 12] = 12
    # Each distinct change costs one projection for its own impact.
    modifications: list[ScenarioModificationIn] = Field(
        default_factory=list, max_length=50
    )


class ForecastRecurringRuleOut(OutModel):
    rule_id: Optional[int] = None
    name: str
    type: Literal["income", "expense"]
    amount_cents: int
    occurrence_date: date
    category_id: Optional[int] = None
    category_name: Optional[str] = None


class ForecastVariableEstimateOut(OutModel):
    category_id: int
    name: str
    icon: Optional[str] = None
    amount_cents: int


class ForecastOneTimeEventOut(OutModel):
    name: str
    type: Literal["income", "expense"]
    amount_cents: int


class ForecastBreakdownOut(OutModel):
    recurring_rules: list[ForecastRecurringRuleOut]
    variable_estimates: list[ForecastVariableEstimateOut]
    variable_income_estimates: list[ForecastVariableEstimateOut]
    one_time_events: list[ForecastOneTimeEventOut]


class ForecastMonthOut(OutModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    projected_income_cents: int
    projected_expenses_cents: int
    projected_net_cents: int
    end_balance_cents: int
    end_balance_p10_cents: Optional[int] = None
    end_balance_p90_cents: Optional[int] = None
    minimum_balance_cents: int
    crosses_negative: bool
    breakdown: ForecastBreakdownOut


class ForecastSummaryOut(OutModel):
    projected_balance_cents: int
    projected_balance_p10_cents: Optional[int] = None
    projected_balance_p90_cents: Optional[int] = None
    average_monthly_net_cents: int
    months_until_negative: Optional[int] = None
    risk_months_until_negative: Optional[int] = None


class ForecastModelOut(OutModel):
    method: Literal["recurring_only", "recent_average", "seasonal_average"]
    history_months: int
    seasonality_applied: bool
    prediction_interval_available: bool


class ForecastProjectionOut(OutModel):
    mode: Literal["recurring", "full"]
    start_balance_cents: int
    current_month_net_cents: int
    months: list[ForecastMonthOut]
    model: ForecastModelOut
    summary: ForecastSummaryOut


class ForecastResponseOut(ForecastProjectionOut):
    horizon: Literal[3, 6, 12]


class ForecastScenarioMonthlyDeltaOut(OutModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    delta_end_balance_cents: int


class ForecastScenarioModificationImpactOut(OutModel):
    index: int
    label: str
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastScenarioMonthlyDeltaOut]


class ForecastScenarioImpactOut(OutModel):
    final_delta_cents: int
    average_monthly_delta_cents: int
    monthly_delta: list[ForecastScenarioMonthlyDeltaOut]
    by_modification: list[ForecastScenarioModificationImpactOut]


class ForecastScenarioResponseOut(ForecastResponseOut):
    baseline: ForecastProjectionOut
    impact: ForecastScenarioImpactOut


class IngestTransactionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    title: str = Field(..., min_length=1, max_length=200)
    date: Optional[dt.date] = Field(
        default=None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
    category: Optional[str] = Field(default=None, max_length=100)
    latitude: Optional[Decimal] = None
    longitude: Optional[Decimal] = None

    @model_validator(mode="before")
    @classmethod
    def validate_coordinate_input_types(cls, data):
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for field_name in ("latitude", "longitude"):
            value = data.get(field_name)
            if value is None:
                continue
            if isinstance(value, bool):
                data[field_name] = None
                continue
            if isinstance(value, str):
                stripped = value.strip()
                if not stripped:
                    data[field_name] = None
                    continue
                try:
                    value = Decimal(stripped)
                except InvalidOperation:
                    data[field_name] = None
                    continue
            if isinstance(value, float) and not math.isfinite(value):
                data[field_name] = None
                continue
            if isinstance(value, Decimal) and not value.is_finite():
                data[field_name] = None
                continue
            if not isinstance(value, (Decimal, int, float)):
                data[field_name] = None
                continue
            data[field_name] = value
        return data


class IngestTransactionOut(OutModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    date: date
    occurred_at: datetime
    type: Literal["expense"]
    amount_cents: int
    category: str
    title: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_status: Literal["not_provided", "stored", "ignored_partial"]


class TagIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: Optional[str] = Field(None, max_length=9)
    is_hidden_from_budget: bool = False
    is_hidden_from_filters: Optional[bool] = None
    auto_attach_period: Optional[TagAutoAttachPeriod] = None


class RecurringRuleIn(BaseModel):
    name: str = Field(..., max_length=120)
    type: TransactionType
    currency_code: CurrencyCode = CurrencyCode.eur
    amount_cents: int = Field(..., ge=0, le=MAX_AMOUNT_CENTS)
    category_id: int
    anchor_date: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    interval_unit: IntervalUnit
    interval_count: int = Field(..., gt=0, le=MAX_RECURRING_INTERVAL_COUNT)
    next_occurrence: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    end_date: Optional[date] = Field(None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    auto_post: bool = True
    skip_weekends: bool = False
    month_day_policy: MonthDayPolicy = MonthDayPolicy.snap_to_end

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("Name cannot be blank")
        return name


class RecurringRuleUpdateIn(RecurringRuleIn):
    # Rules saved before names were required stay unnamed until given one; the
    # service refuses a blank name for a rule that has one.
    name: Optional[str] = Field(None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name: Optional[str]) -> Optional[str]:
        return (name or "").strip() or None


class RecurringRuleCategoryOut(OutModel):
    id: int
    name: str
    type: Optional[str] = None
    icon: Optional[str] = None
    color: CategoryColor


class RecurringBreakdownOut(OutModel):
    name: str
    amount_cents: int
    percent: float


class RecurringRuleCountsOut(OutModel):
    income: int
    expense: int
    total: int


class RecurringStatsOut(OutModel):
    total_monthly_income: int
    total_monthly_expenses: int
    net_monthly: int
    coverage_ratio: float
    expense_breakdown: list[RecurringBreakdownOut]
    income_breakdown: list[RecurringBreakdownOut]
    rule_counts: RecurringRuleCountsOut


class RecurringRuleOut(OutModel):
    id: int
    name: Optional[str] = None
    type: TransactionType
    currency_code: str
    amount_cents: int
    monthly_equivalent_cents: Optional[int] = None
    category_id: Optional[int] = None
    category: Optional[RecurringRuleCategoryOut] = None
    anchor_date: dt.date
    interval_unit: str
    interval_count: int
    next_occurrence: dt.date
    end_date: Optional[dt.date] = None
    auto_post: bool
    skip_weekends: Optional[bool] = None
    month_day_policy: Optional[str] = None
    # Past its end date, or its next occurrence lies beyond it.
    ended: bool


class RecurringResponseOut(OutModel):
    rules: list[RecurringRuleOut]
    stats: RecurringStatsOut
    categories: list[RecurringRuleCategoryOut]


class RecurringToggleIn(BaseModel):
    auto_post: bool


class RecurringOccurrenceOut(OutModel):
    id: int
    occurrence_date: Optional[dt.date] = None
    amount_cents: int
    category: Optional[RecurringRuleCategoryOut] = None
    title: Optional[str] = None
    created_at: Optional[datetime] = None


class RecurringOccurrencesResponseOut(OutModel):
    rule: RecurringRuleOut
    occurrences: list[RecurringOccurrenceOut]


class CSVRow(BaseModel):
    row_number: int
    date: date
    type: TransactionType
    is_reimbursement: bool = False
    amount_cents: int
    category: str
    title: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None


class CSVPreviewRowOut(OutModel):
    date: date
    type: str
    is_reimbursement: bool
    amount_cents: int
    category: Optional[str] = None
    title: str
    description: Optional[str] = None
    category_id: Optional[int] = None


class CSVPreviewResponseOut(OutModel):
    rows: list[CSVPreviewRowOut]
    errors: list[str]


class CSVCommitResponseOut(OutModel):
    imported_count: int


class BalanceAnchorIn(BaseModel):
    as_of_at: datetime
    balance_cents: int = Field(..., ge=-MAX_AMOUNT_CENTS, le=MAX_AMOUNT_CENTS)
    note: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_as_of_at(self):
        if not MIN_LEDGER_DATE <= self.as_of_at.date() <= MAX_LEDGER_DATE:
            raise ValueError(
                translate(
                    "as_of_at must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                    MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                    MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                )
            )
        return self


class BalanceAnchorOut(OutModel):
    id: int
    as_of_at: datetime
    balance_cents: int
    note: Optional[str] = None


class IngestTokenMetadataOut(OutModel):
    token_hint: str
    created_at: datetime
    updated_at: datetime
    last_used_at: Optional[datetime] = None


# Labelled transactions a user needs before the category model trains.
MIN_HISTORY = 60


class AutoCategorizationSettingsIn(BaseModel):
    enabled: bool = False
    threshold: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)


class AutoCategorizationSettingsOut(AutoCategorizationSettingsIn, OutModel):
    training_status: Literal[
        "untrained", "training", "ready", "insufficient_data", "failed"
    ] = "untrained"
    trained_at: datetime | None = None
    min_history: int = MIN_HISTORY


class SettingsResponseOut(OutModel):
    current_balance: int
    balance_anchors: list[BalanceAnchorOut]
    ingest_token: Optional[IngestTokenMetadataOut] = None
    auto_categorization: AutoCategorizationSettingsOut = Field(
        default_factory=AutoCategorizationSettingsOut
    )


class IngestTokenCreateResponseOut(OutModel):
    token: str
    ingest_token: IngestTokenMetadataOut


class RuleIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    priority: int = Field(default=100, ge=0, le=10_000)
    match_type: RuleMatchType
    match_value: str = Field(..., min_length=1, max_length=200)
    transaction_type: Optional[TransactionType] = None
    min_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    max_amount_cents: Optional[int] = Field(default=None, ge=0, le=MAX_AMOUNT_CENTS)
    set_category_id: Optional[int] = None
    add_tags: list[str] = Field(default_factory=list)
    budget_exclude_tag_id: Optional[int] = None

    @model_validator(mode="after")
    def validate_amount_range(self):
        if (
            self.min_amount_cents is not None
            and self.max_amount_cents is not None
            and self.min_amount_cents > self.max_amount_cents
        ):
            raise ValueError("The minimum amount cannot be above the maximum amount")
        return self


class RuleTagOut(OutModel):
    id: int
    name: str
    is_hidden_from_budget: bool


class RuleBudgetExcludeTagOut(OutModel):
    id: int
    name: str


class RuleOut(OutModel):
    id: int
    name: str
    enabled: bool
    priority: int
    match_type: str
    match_value: str
    transaction_type: Optional[str] = None
    min_amount_cents: Optional[int] = None
    max_amount_cents: Optional[int] = None
    set_category_id: Optional[int] = None
    set_category: Optional[CategorySummaryOut] = None
    add_tags: list[str] = Field(default_factory=list)
    budget_exclude_tag_id: Optional[int] = None
    budget_exclude_tag: Optional[RuleBudgetExcludeTagOut] = None


class RulesResponseOut(OutModel):
    rules: list[RuleOut]
    categories: list[CategorySummaryOut]
    tags: list[RuleTagOut]


class RuleToggleIn(BaseModel):
    enabled: bool


class RulePreviewSampleOut(OutModel):
    id: int
    date: date
    title: Optional[str] = None
    amount_cents: int
    type: str
    before_category: str
    after_category: str
    add_tags: list[str] = Field(default_factory=list)


class RulePreviewOut(OutModel):
    matches_count: int
    sample: list[RulePreviewSampleOut]


class ReimbursementAllocationIn(BaseModel):
    expense_transaction_id: int
    amount_cents: int = Field(..., gt=0)


class ReimbursementTransactionCategoryOut(OutModel):
    id: int
    name: str
    type: str


class ReimbursementTransactionSummaryOut(OutModel):
    id: int
    date: date
    title: Optional[str] = None
    deleted_at: Optional[datetime] = None
    category: Optional[ReimbursementTransactionCategoryOut] = None


class ReimbursementAllocationOut(OutModel):
    allocation_id: int
    amount_cents: int
    expense_transaction: ReimbursementTransactionSummaryOut


class ReimbursementAllocationInOut(OutModel):
    allocation_id: int
    amount_cents: int
    reimbursement_transaction: ReimbursementTransactionSummaryOut


class TransactionReimbursementsResponseOut(OutModel):
    mode: str
    is_reimbursement: Optional[bool] = None
    allocated_total_cents: Optional[int] = None
    remaining_to_allocate_cents: Optional[int] = None
    allocations_out: Optional[list[ReimbursementAllocationOut]] = None
    reimbursed_total_cents: Optional[int] = None
    net_cost_cents: Optional[int] = None
    allocations_in: Optional[list[ReimbursementAllocationInOut]] = None


class ReimbursementExpenseSummaryOut(OutModel):
    id: int
    date: date
    amount_cents: int
    title: Optional[str] = None
    category: Optional[ReimbursementTransactionCategoryOut] = None


class ReimbursementExpenseSearchItemOut(OutModel):
    expense: ReimbursementExpenseSummaryOut
    reimbursed_total_cents: int
    remaining_unreimbursed_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class ReimbursementExpenseSearchResponseOut(OutModel):
    results: list[ReimbursementExpenseSearchItemOut]


class OpenReimbursementItemOut(OutModel):
    reimbursement: ReimbursementExpenseSummaryOut
    remaining_to_allocate_cents: int
    allocated_to_this_cents: int
    suggested_amount_cents: int


class OpenReimbursementsResponseOut(OutModel):
    remaining_unreimbursed_cents: int
    results: list[OpenReimbursementItemOut]


class AllocationIDOut(OutModel):
    allocation_id: int


class LegacySqliteImportOptions(BaseModel):
    import_recurring_rules: bool = True
    recurring_auto_post: bool = False
    link_recurring_transactions: bool = True
    preserve_time_in_title: bool = False


class LegacySqliteMappingTarget(BaseModel):
    legacy_type: TransactionType
    legacy_category: str = Field(..., min_length=1, max_length=200)
    target: Literal["discard", "create", "existing"]
    existing_category_id: Optional[int] = None


class LegacySqliteCommitIn(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)
    options: LegacySqliteImportOptions
    mapping_targets: list[LegacySqliteMappingTarget]


class LegacySqliteMappingRowOut(OutModel):
    idx: int
    legacy_type: str
    legacy_category: str
    transaction_count: int
    suggested_category_id: Optional[int] = None
    suggested_category_name: Optional[str] = None


class LegacySqliteRecurringRowOut(OutModel):
    description: str
    legacy_type: str
    legacy_category: str
    amount_cents: int
    start_date: date
    recurrence_type: str
    interval: int
    last_processed_date: Optional[date] = None
    computed_next_occurrence: Optional[date] = None


class LegacySqlitePreviewOut(OutModel):
    transactions_count: int
    recurring_count: int
    min_transaction_date: Optional[date] = None
    max_transaction_date: Optional[date] = None
    non_midnight_transaction_times: int
    warnings: list[str]
    mapping_rows: list[LegacySqliteMappingRowOut]
    recurring_rows: list[LegacySqliteRecurringRowOut]


class LegacySqliteCategoryOut(OutModel):
    id: int
    name: str
    type: str
    icon: Optional[str] = None


class LegacySqlitePreviewResponseOut(OutModel):
    token: str
    preview: LegacySqlitePreviewOut
    categories: list[LegacySqliteCategoryOut]


class LegacySqliteCommitOut(OutModel):
    result: dict[str, int]


class BulkSelectionQueryIn(BaseModel):
    period: Optional[str] = "all"
    start: Optional[date] = None
    end: Optional[date] = None
    type: Optional[TransactionType] = None
    category: Optional[int] = None
    matched_category_ids: Optional[list[int]] = None
    tag: Optional[int] = None
    tags: list[int] = Field(default_factory=list)
    exclude_tags: list[int] = Field(default_factory=list)
    q: Optional[str] = None

    @model_validator(mode="after")
    def validate_tag_scope(self) -> "BulkSelectionQueryIn":
        included_tag_ids = [*([self.tag] if self.tag else []), *self.tags]
        if included_tag_ids and self.exclude_tags:
            raise ValueError(
                "A bulk query cannot include and exclude tags at the same time"
            )
        return self


class BulkSelectionIn(BaseModel):
    mode: Literal["ids", "query"]
    transaction_ids: list[int] = Field(default_factory=list)
    query: Optional[BulkSelectionQueryIn] = None

    @model_validator(mode="after")
    def validate_selection(self) -> "BulkSelectionIn":
        if self.mode == "ids" and not self.transaction_ids:
            raise ValueError("transaction_ids required for ids mode")
        if self.mode == "query" and self.query is None:
            raise ValueError("query required for query mode")
        return self


class BulkTagPatchIn(BaseModel):
    mode: Literal["add", "remove", "replace", "clear"]
    tags: list[str] = Field(default_factory=list)


class BulkOperationIn(BaseModel):
    set_category_id: Optional[int] = None
    tag_patch: Optional[BulkTagPatchIn] = None
    lifecycle: Literal["none", "soft_delete", "restore"] = "none"
    # An Undo sends the category it reverses; transactions in another category are skipped.
    expected_category_id: Optional[int] = None

    @model_validator(mode="after")
    def validate_operation(self) -> "BulkOperationIn":
        if self.lifecycle != "none" and (
            self.set_category_id is not None or self.tag_patch is not None
        ):
            raise ValueError(
                "lifecycle operations cannot be combined with category/tag updates"
            )
        if (
            self.tag_patch
            and self.tag_patch.mode != "clear"
            and not self.tag_patch.tags
        ):
            raise ValueError("tag_patch.tags required unless mode is clear")
        return self


class BulkEditRequestIn(BaseModel):
    selection: BulkSelectionIn
    operation: BulkOperationIn


class BulkChangesOut(OutModel):
    category_changed: int
    tags_added: int
    tags_removed: int
    tags_replaced: int
    deleted: int
    restored: int


class BulkEditResponseOut(OutModel):
    resolved_count: int
    eligible_count: int
    skipped_count: int
    sample_ids: list[int] = Field(default_factory=list)
    changes: BulkChangesOut


class UncategorizedDefinitionOut(OutModel):
    category_name: str
    matched_category_ids: list[int]


class CategorySuggestionOut(OutModel):
    category_id: int
    confidence: float


class UncategorizedTransactionItemOut(TransactionListItemOut):
    suggestion: Optional[CategorySuggestionOut] = None


class UncategorizedTransactionsResponseOut(TransactionsResponseOut):
    items: list[UncategorizedTransactionItemOut]
    definition: UncategorizedDefinitionOut


class CategorySuggestionDismissIn(BaseModel):
    category_id: int


class DigestHeadlineOut(OutModel):
    total_spent_cents: int
    # For a week in progress both comparisons use its days so far: the same
    # weekdays of last week (`comparison_period`) and of the four weeks before.
    vs_last_week_cents: int
    vs_four_week_avg_cents: int
    transaction_count: int
    comparison_period: DateRangeOut


class DigestCategoryOut(OutModel):
    category_id: int
    name: str
    icon: Optional[str] = None
    color: CategoryColor
    amount_cents: int
    bar_percent: float
    trailing_weekly_avg_cents: int
    is_above_trailing_50: bool


class DigestBudgetPulseOut(OutModel):
    scope_category_id: Optional[int] = None
    scope_label: str
    amount_cents: int
    spent_cents: int
    used_percent: float
    days_left: int
    velocity_ratio: float
    pace_state: Literal["under", "on", "over"]


class DigestCategoryRefOut(OutModel):
    id: int
    name: str
    icon: Optional[str] = None
    color: CategoryColor


class DigestUnusualTransactionOut(OutModel):
    id: int
    date: date
    title: str
    amount_cents: int
    trailing_avg_cents: int
    category: Optional[DigestCategoryRefOut] = None


class DigestRecurringPostingOut(OutModel):
    transaction_id: int
    rule_id: Optional[int] = None
    rule_name: str
    date: date
    type: TransactionType
    amount_cents: int
    category: Optional[DigestCategoryRefOut] = None


class DigestResponseOut(OutModel):
    week_start: date
    week_end: date
    headline: DigestHeadlineOut
    top_categories: list[DigestCategoryOut]
    budget_pulse: list[DigestBudgetPulseOut]
    unusual_transactions: list[DigestUnusualTransactionOut]
    recurring_postings: list[DigestRecurringPostingOut]


class CategoryMergeIn(BaseModel):
    source_category_id: int
    target_category_id: int


class CategoryMergeResponseOut(OutModel):
    counts: dict[str, int]


class TagMergeIn(BaseModel):
    source_tag_id: int
    target_tag_id: int


class TagMergeResponseOut(OutModel):
    counts: dict[str, int]


class ReceiptItemOut(OutModel):
    id: int
    label: str
    product: str
    kind: Literal["item", "discount", "deposit"]
    quantity: float | None
    unit: str | None
    unit_price_cents: int | None
    amount_cents: int
    # This printed line's price on the latest earlier receipt, when it was different.
    previous_price_cents: int | None


class ReceiptItemProductIn(BaseModel):
    product: str = Field(..., min_length=1, max_length=80)

    @model_validator(mode="after")
    def strip_product(self):
        self.product = self.product.strip()
        if not self.product:
            raise ValueError("Product cannot be blank")
        return self


class ReceiptAttachmentOut(OutModel):
    id: int
    transaction_id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256_hex: str
    created_at: datetime
    # Null: never read, because the file is not an image or the feature was off.
    items_status: Literal["reading", "read", "not_receipt", "failed"] | None = None
    items_error: str | None = None
    # In euro cents, converted at the transaction's rate for a foreign payment.
    items: list[ReceiptItemOut] = Field(default_factory=list)


class ReceiptAttachmentsResponseOut(OutModel):
    attachments: list[ReceiptAttachmentOut]


# Portfolio. Quantities are units of 1e-8 shares, prices micros (1e-6 EUR); both
# stay below 2**53 so clients' floating-point numbers hold them exactly.
MAX_QUANTITY_E8 = 10**15
MAX_PRICE_MICROS = 10**13

PortfolioTransactionKind = Literal[
    "buy", "sell", "dividend", "fee", "tax", "transfer_in", "transfer_out", "split"
]
InstrumentKind = Literal["stock", "etf", "fund", "etc", "other"]
SymbolStatus = Literal["pending", "resolved", "unresolved"]
PortfolioSource = Literal["manual", "csv", "consorsbank_pdf", "ing_pdf"]
PortfolioImportSource = Literal["csv", "consorsbank_pdf", "ing_pdf"]
PortfolioAccountKind = Literal["real", "paper"]
PortfolioSnapshotSource = Literal["consorsbank_csv"]
PortfolioDerivedReason = Literal[
    "starting_balance", "not_in_history", "not_at_bank", "missing_shares"
]


class PortfolioPreferencesIn(BaseModel):
    """Fields left out keep their value."""

    expenses_enabled: Optional[bool] = None
    portfolio_enabled: Optional[bool] = None
    # The phone tab bar in order; null for the default.
    phone_tabs: Optional[list[PhoneTab]] = Field(
        default=None, min_length=1, max_length=4
    )
    # The security the performance chart compares with; null for none.
    benchmark_isin: Optional[str] = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def check(self):
        for name in ("expenses_enabled", "portfolio_enabled"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(translate("{name} can't be null", name=name))
        if self.phone_tabs is not None and len(set(self.phone_tabs)) != len(
            self.phone_tabs
        ):
            raise ValueError("Each tab may appear once")
        return self


class PortfolioPreferencesOut(OutModel):
    expenses_enabled: bool
    portfolio_enabled: bool
    phone_tabs: Optional[list[PhoneTab]]
    benchmark: Optional[PortfolioInstrumentOut] = None


class PortfolioAccountIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    institution: Optional[str] = Field(None, max_length=120)
    # A paper depot is left out of the real totals. Left out:
    # real for a new depot, unchanged on an update.
    kind: Optional[PortfolioAccountKind] = None

    @model_validator(mode="after")
    def strip_text(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Depot name cannot be blank")
        self.institution = (self.institution or "").strip() or None
        return self


class PortfolioAccountOut(OutModel):
    id: int
    name: str
    institution: Optional[str] = None
    archived_at: Optional[datetime] = None
    kind: PortfolioAccountKind

    model_config = ConfigDict(from_attributes=True)


class PortfolioAccountsOut(OutModel):
    accounts: list[PortfolioAccountOut]


class PortfolioInstrumentOut(OutModel):
    id: int
    isin: str
    # Null until symbol resolution finds them.
    name: Optional[str] = None
    kind: Optional[InstrumentKind] = None
    yahoo_symbol: Optional[str] = None
    symbol_status: SymbolStatus
    # Served by GET /api/portfolio/instruments/{id}/logo.
    has_logo: bool

    model_config = ConfigDict(from_attributes=True)


class PortfolioTransactionIn(BaseModel):
    """One booking. net_cents is the broker's signed cash effect and is authoritative."""

    account_id: int
    kind: PortfolioTransactionKind
    occurred_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    isin: Optional[str] = Field(None, max_length=20)
    quantity_e8: Optional[int] = Field(None, ge=1, le=MAX_QUANTITY_E8)
    price_micros: Optional[int] = Field(None, ge=1, le=MAX_PRICE_MICROS)
    gross_cents: int = Field(0, ge=0, le=MAX_AMOUNT_CENTS)
    fee_cents: int = Field(0, ge=0, le=MAX_AMOUNT_CENTS)
    tax_cents: int = Field(0, ge=-MAX_AMOUNT_CENTS, le=MAX_AMOUNT_CENTS)
    net_cents: int = Field(0, ge=-MAX_AMOUNT_CENTS, le=MAX_AMOUNT_CENTS)
    split_numerator: Optional[int] = Field(None, ge=1, le=1_000_000)
    split_denominator: Optional[int] = Field(None, ge=1, le=1_000_000)
    carried_cost_cents: Optional[int] = Field(None, ge=0, le=MAX_AMOUNT_CENTS)
    carried_acquired_on: Optional[date] = Field(
        None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE
    )
    note: Optional[str] = Field(None, max_length=2000)


class PortfolioTransactionOut(OutModel):
    id: int
    account_id: int
    kind: PortfolioTransactionKind
    occurred_on: date
    instrument: Optional[PortfolioInstrumentOut] = None
    quantity_e8: Optional[int] = None
    price_micros: Optional[int] = None
    gross_cents: int
    fee_cents: int
    tax_cents: int
    net_cents: int
    split_numerator: Optional[int] = None
    split_denominator: Optional[int] = None
    carried_cost_cents: Optional[int] = None
    carried_acquired_on: Optional[date] = None
    source: PortfolioSource
    note: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PortfolioTransactionsOut(OutModel):
    transactions: list[PortfolioTransactionOut]


class PortfolioSnapshotPositionOut(OutModel):
    instrument: PortfolioInstrumentOut
    quantity_e8: int
    # The bank's cost (Einstandswert), fees included.
    cost_cents: int

    model_config = ConfigDict(from_attributes=True)


class PortfolioSnapshotOut(OutModel):
    """A depot's holdings as its bank reported them at the end of `taken_on`."""

    id: int
    account_id: int
    taken_on: date
    source: PortfolioSnapshotSource
    # The decimals the file gives quantities in.
    quantity_decimals: int
    created_at: datetime
    positions: list[PortfolioSnapshotPositionOut]

    model_config = ConfigDict(from_attributes=True)


class PortfolioSnapshotsOut(OutModel):
    snapshots: list[PortfolioSnapshotOut]


class PortfolioDerivedEntryOut(OutModel):
    """A transfer the ledger derives from holdings snapshots and gaps; never
    stored, not editable, gone once bookings explain it."""

    # Negative, and the same while its snapshot or sale stays.
    id: int
    account_id: int
    reason: PortfolioDerivedReason
    kind: Literal["transfer_in", "transfer_out"]
    occurred_on: date
    instrument: PortfolioInstrumentOut
    quantity_e8: int
    # In: the cost it carries; out: the FIFO cost it removes. Null when
    # unknown (missing shares).
    cost_cents: Optional[int] = None
    # A transfer in's acquisition date, for FIFO.
    acquired_on: Optional[date] = None
    # The snapshot that shows the difference.
    snapshot_id: Optional[int] = None
    # Missing shares: the sale or transfer out they precede.
    sale_id: Optional[int] = None


class PortfolioDerivedEntriesOut(OutModel):
    # Newest first, like the bookings.
    entries: list[PortfolioDerivedEntryOut]


class PortfolioManualPriceIn(BaseModel):
    price_date: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    price_micros: int = Field(..., ge=1, le=MAX_PRICE_MICROS)


class PortfolioManualPriceOut(OutModel):
    price_date: date
    price_micros: int

    model_config = ConfigDict(from_attributes=True)


class PortfolioManualPricesOut(OutModel):
    prices: list[PortfolioManualPriceOut]


class PortfolioPriceOut(OutModel):
    price_micros: int
    on: date
    # The last trade time of an intraday price; null for stored and manual prices.
    at: Optional[datetime] = None
    source: Literal["manual", "close", "intraday"]
    # Older than five weekdays.
    stale: bool


class PortfolioLotOut(OutModel):
    """Shares still held from one buy or transfer in, at the holding's price."""

    acquired_on: date
    quantity_e8: int
    cost_cents: int
    value_cents: int
    # Set for shares from a holdings file: a starting balance or shares not
    # in the history.
    reason: Optional[PortfolioDerivedReason] = None


class PortfolioHoldingAccountOut(OutModel):
    account_id: int
    quantity_e8: int
    cost_cents: int
    value_cents: int
    # First in, first out: oldest first. The values add up to the depot's; the
    # last lot takes the rounding.
    lots: list[PortfolioLotOut]


class PortfolioSplitOut(OutModel):
    """A split, reported by Yahoo or booked in another depot, that depots held
    through without booking it."""

    on: date
    # Shares after to shares before, such as "4:1".
    ratio: str
    # The depots that have not booked it.
    account_ids: list[int]


class PortfolioHoldingOut(OutModel):
    instrument: PortfolioInstrumentOut
    quantity_e8: int
    # First-in-first-out cost of the shares held.
    cost_cents: int
    # In the units of the shares held: a split booked since the price divides it.
    price: PortfolioPriceOut
    value_cents: int
    unrealized_gain_cents: int
    unrealized_return: Optional[float] = None
    # Change since the price before this one; null without an earlier price.
    day_change_cents: Optional[int] = None
    pending_split: Optional[PortfolioSplitOut] = None
    accounts: list[PortfolioHoldingAccountOut]


class PortfolioUnpricedOut(OutModel):
    """A position without any price, left out of every total."""

    instrument: PortfolioInstrumentOut
    quantity_e8: int
    cost_cents: int


class PortfolioAccountValueOut(OutModel):
    account_id: int
    value_cents: int


class PortfolioKindValueOut(OutModel):
    kind: Optional[InstrumentKind] = None
    value_cents: int


class PortfolioMarketSeriesOut(OutModel):
    """A CFD's underlying: a Yahoo series quoted in `currency`."""

    id: int
    symbol: str
    name: Optional[str] = None
    currency: str

    model_config = ConfigDict(from_attributes=True)


class PortfolioCfdOut(OutModel):
    """A CFD with its value on a day: an open one's at the latest close, a
    closed one's at its close price. Euro figures are null without a price or
    rate on or before the day."""

    id: int
    account_id: int
    series: PortfolioMarketSeriesOut
    direction: Literal["long", "short"]
    units_e8: int
    # Prices in the underlying's currency.
    open_price_micros: int
    opened_on: date
    margin_cents: int
    margin_currency: str
    closed_on: Optional[date] = None
    close_price_micros: Optional[int] = None
    note: Optional[str] = None
    price_micros: Optional[int] = None
    price_on: Optional[date] = None
    price_stale: bool = False
    # The margin at its opening day's rate: what the position cost.
    margin_eur_cents: Optional[int] = None
    value_cents: Optional[int] = None
    # Value less the margin at its opening day's rate.
    gain_cents: Optional[int] = None
    # Units × price, at the day's rate; never part of a value.
    exposure_cents: Optional[int] = None
    # The exposure at opening over the margin, both at the opening rates.
    leverage: Optional[float] = None
    day_change_cents: Optional[int] = None


CurrencyCode3 = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class PortfolioCfdIn(BaseModel):
    """A CFD as the broker shows it. A closed one has both its close date and
    price."""

    account_id: int
    symbol: str = Field(..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9.^=-]+$")
    direction: Literal["long", "short"]
    units_e8: int = Field(..., ge=1, le=MAX_QUANTITY_E8)
    open_price_micros: int = Field(..., ge=1, le=MAX_PRICE_MICROS)
    opened_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    margin_cents: int = Field(..., ge=1, le=MAX_AMOUNT_CENTS)
    margin_currency: CurrencyCode3
    closed_on: Optional[date] = Field(None, ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    close_price_micros: Optional[int] = Field(None, ge=1, le=MAX_PRICE_MICROS)
    note: Optional[str] = Field(None, max_length=2000)

    @model_validator(mode="after")
    def check_close(self):
        self.symbol = self.symbol.upper()
        self.note = (self.note or "").strip() or None
        if (self.closed_on is None) != (self.close_price_micros is None):
            raise ValueError("A closed CFD needs both its close date and price.")
        if self.closed_on is not None and self.closed_on < self.opened_on:
            raise ValueError("A CFD cannot close before it opens.")
        return self


class PortfolioCfdFeeIn(BaseModel):
    account_id: int
    symbol: str = Field(..., min_length=1, max_length=32, pattern=r"^[A-Za-z0-9.^=-]+$")
    charged_on: date = Field(..., ge=MIN_LEDGER_DATE, le=MAX_LEDGER_DATE)
    amount_cents: int = Field(..., ge=1, le=MAX_AMOUNT_CENTS)
    note: Optional[str] = Field(None, max_length=2000)

    @model_validator(mode="after")
    def normalize(self):
        self.symbol = self.symbol.upper()
        self.note = (self.note or "").strip() or None
        return self


class PortfolioCfdFeeOut(OutModel):
    id: int
    account_id: int
    series: PortfolioMarketSeriesOut
    charged_on: date
    amount_cents: int
    note: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class PortfolioCfdsOut(OutModel):
    """A depot's CFDs, open and closed, valued today or at their close, and
    its CFD fees."""

    as_of: date
    cfds: list[PortfolioCfdOut]
    fees: list[PortfolioCfdFeeOut]


class PortfolioMarketSeriesLookupOut(OutModel):
    """A Yahoo symbol that can underlie a CFD, with its latest close."""

    symbol: str
    name: Optional[str] = None
    currency: str
    price_micros: int
    price_on: date


class PortfolioHoldingsOut(OutModel):
    as_of: date
    # Holdings plus CFDs, less CFD fees.
    value_cents: int
    cost_cents: int
    unrealized_gain_cents: int
    # The change of the holdings priced on `day_change_on`, the latest price day
    # with a change; null without one.
    day_change_cents: int
    day_change_on: Optional[date] = None
    holdings: list[PortfolioHoldingOut]
    accounts: list[PortfolioAccountValueOut]
    kinds: list[PortfolioKindValueOut]
    unpriced: list[PortfolioUnpricedOut]
    # The CFDs open at the end of the day, in a paper depot.
    cfds: list[PortfolioCfdOut] = Field(default_factory=list)
    # Every CFD fee charged through the day; part of the value.
    cfd_fees_cents: int = 0


class PortfolioStaleOut(OutModel):
    """A held security whose latest price is older than five weekdays."""

    instrument: PortfolioInstrumentOut
    price_on: date


class PortfolioPricedFromOut(OutModel):
    """A security first priced after its first booking.

    Its value and earlier bookings count from `on`. For the returns, the shares
    held then enter at that day's price instead, as if transferred in.
    """

    instrument: PortfolioInstrumentOut
    on: date


class PortfolioPerformancePointOut(OutModel):
    date: dt.date
    value_cents: int
    # Money paid in minus money paid out since the first booking.
    invested_cents: int
    # Time-weighted return from the start of the range to this day.
    ttwror: float


class PortfolioBenchmarkPointOut(OutModel):
    date: dt.date
    # The price change since the day before the range's start.
    ttwror: float


class PortfolioBenchmarkOut(OutModel):
    """The comparison security's price return over the range: an accumulating
    ETF's price includes its reinvested dividends. One point per day it has a
    price."""

    instrument: PortfolioInstrumentOut
    points: list[PortfolioBenchmarkPointOut]
    # The deepest fall of its price change from an earlier high, as for the
    # portfolio's return.
    max_drawdown: Optional[float] = None
    max_drawdown_from: Optional[date] = None
    max_drawdown_to: Optional[date] = None


class PortfolioHoldingGainOut(OutModel):
    """A security's gain over the range: its value at the end, less its value
    the day before the start, less the money its bookings paid in over the
    range. One per security held or booked in the range, closed ones too."""

    instrument_id: int
    gain_cents: int


class PortfolioPerformanceOut(OutModel):
    start: date
    end: date
    start_value_cents: int
    end_value_cents: int
    flow_cents: int
    gain_cents: int
    # The gain by source, over the bookings whose money counts in the range:
    # price_gain + dividends - taxes - fees = gain. Dividends before tax; taxes
    # and fees as paid on every booking (a tax refund lowers taxes, which can
    # go below 0); the price gain is the rest.
    price_gain_cents: int
    dividends_cents: int
    taxes_cents: int
    fees_cents: int
    # Their sum plus `unattributed_gain_cents` and `cfd_gain_cents` is
    # `gain_cents`.
    holding_gains: list[PortfolioHoldingGainOut]
    # Fees and taxes booked without a security, as a gain (negative when paid).
    unattributed_gain_cents: int
    # A paper depot's CFDs, after their fees, which `fees_cents` includes.
    cfd_gain_cents: int = 0
    ttwror: Optional[float] = None
    # Money-weighted return; annualized only over a year or more. Null when no
    # rate solves it.
    irr: Optional[float] = None
    irr_annualized: bool
    # The deepest fall of the time-weighted return from an earlier high, as a
    # ratio (-0.12), from the high's day to the low's; null without a fall.
    # The high's day is the day before `start` when the range opens with a fall.
    max_drawdown: Optional[float] = None
    max_drawdown_from: Optional[date] = None
    max_drawdown_to: Optional[date] = None
    points: list[PortfolioPerformancePointOut]
    # Null without a comparison security.
    benchmark: Optional[PortfolioBenchmarkOut] = None
    stale: list[PortfolioStaleOut]
    unpriced: list[PortfolioUnpricedOut]
    priced_from: list[PortfolioPricedFromOut]


class PortfolioPeriodReturnOut(OutModel):
    year: int
    # Null in the yearly rows.
    month: Optional[int] = None
    # The change in value net of money paid in or out.
    gain_cents: int
    # Time-weighted, after taxes and fees; null without capital in the period.
    ttwror: Optional[float] = None


class PortfolioReturnsOut(OutModel):
    """Oldest first, from the first booking's month; the last is in progress."""

    months: list[PortfolioPeriodReturnOut]
    years: list[PortfolioPeriodReturnOut]


class PortfolioImportRowOut(OutModel):
    """A booking read from an upload, as it would be stored."""

    # "Row 4" of the CSV, or the PDF's file name.
    origin: str
    source: PortfolioImportSource
    # Already stored, or earlier in the same upload; a commit skips it.
    duplicate: bool
    # A stored booking from another source (such as a manual entry) with the
    # same kind, date, security, shares and net amount. A commit skips the row.
    matches_transaction_id: Optional[int] = None
    kind: PortfolioTransactionKind
    occurred_on: date
    isin: Optional[str] = None
    quantity_e8: Optional[int] = None
    price_micros: Optional[int] = None
    gross_cents: int
    fee_cents: int
    tax_cents: int
    net_cents: int
    note: Optional[str] = None


class PortfolioImportSkippedOut(OutModel):
    """An uploaded file without a booking to import, and why."""

    file_name: str
    reason: str


class PortfolioImportDepotOut(OutModel):
    """The depot an upload goes to: an existing one, or a new one to create."""

    # None for a new depot, created on import.
    account_id: Optional[int] = None
    name: str
    # The last digits of the depot number the documents name ("…1234").
    number_ending: Optional[str] = None
    # A new depot's name unless the user names it: the bank's, told apart
    # from the user's other depots.
    new_name: str
    # Chosen by the user, or by the documents' number with nothing to weigh;
    # an upload with nothing else to decide is imported without a review.
    certain: bool


class PortfolioImportOtherDepotOut(OutModel):
    """Documents of an upload that name another depot; they are left out."""

    number_ending: str
    document_count: int


class PortfolioImportHoldingOut(OutModel):
    """A position of the bank's holdings file."""

    # As the file names the security.
    file_name: str
    wkn: str
    # None until found; the user enters it.
    isin: Optional[str] = None
    # The security's name where the ISIN was found.
    resolved_name: Optional[str] = None
    # Found; unknown to Consorsbank; or unreachable, when it failed to answer.
    isin_lookup: Literal["found", "unknown", "unreachable"]
    quantity_e8: int
    cost_cents: int


class PortfolioImportHoldingsOut(OutModel):
    taken_on: date
    positions: list[PortfolioImportHoldingOut]
    # The depot has this file already; the import leaves it out.
    already_imported: bool


class PortfolioImportDerivedOut(OutModel):
    """Entries the ledger will derive once the upload is imported; new ones only."""

    starting_balances: int
    # The bank holds more or less than the bookings say.
    differences: int
    # Sales larger than the shares held before them.
    missing_shares: int


class PortfolioImportPreviewOut(OutModel):
    depot: PortfolioImportDepotOut
    holdings: Optional[PortfolioImportHoldingsOut] = None
    # None while a holdings position has no ISIN.
    derived: Optional[PortfolioImportDerivedOut] = None
    rows: list[PortfolioImportRowOut]
    skipped: list[PortfolioImportSkippedOut]
    # Documents of a type without bookings, such as account statements.
    not_booking_count: int
    other_depots: list[PortfolioImportOtherDepotOut]
    # Each blocks the commit.
    errors: list[str]
    new_count: int
    duplicate_count: int
    # Rows with `matches_transaction_id`.
    matched_count: int


class PortfolioImportResultOut(OutModel):
    # The depot the bookings went to, possibly created by the import.
    account_id: int
    imported_count: int
    holdings_imported: bool
    duplicate_count: int
    matched_count: int
    skipped: list[PortfolioImportSkippedOut]
    # What the import stored, for undoing it.
    transaction_ids: list[int]
    snapshot_id: Optional[int] = None
    depot_created: bool
    # The import gave an existing depot the documents' number.
    depot_number_set: bool


class PortfolioImportUndoIn(BaseModel):
    """An import's result, to remove what it stored."""

    account_id: int
    transaction_ids: list[int] = Field(max_length=100_000)
    snapshot_id: Optional[int] = None
    depot_created: bool
    depot_number_set: bool


class PortfolioRealizedGainOut(OutModel):
    transaction_id: int
    account_id: int
    instrument: PortfolioInstrumentOut
    occurred_on: date
    quantity_e8: int
    # The sale's net amount before taxes.
    proceeds_cents: int
    # Null when the sale took missing shares, whose cost is unknown.
    cost_cents: Optional[int] = None
    gain_cents: Optional[int] = None


class PortfolioRealizedYearOut(OutModel):
    year: int
    # Without the sales of unknown cost.
    gain_cents: int
    unknown_cost_sales: int


class PortfolioRealizedGainsOut(OutModel):
    sales: list[PortfolioRealizedGainOut]
    years: list[PortfolioRealizedYearOut]


class PortfolioDividendMonthOut(OutModel):
    year: int
    month: int
    gross_cents: int
    tax_cents: int
    net_cents: int


class PortfolioIncomeByInstrumentOut(OutModel):
    instrument: PortfolioInstrumentOut
    gross_cents: int
    net_cents: int


class PortfolioDividendsOut(OutModel):
    months: list[PortfolioDividendMonthOut]
    instruments: list[PortfolioIncomeByInstrumentOut]


class PortfolioFeesTaxesYearOut(OutModel):
    year: int
    fee_cents: int
    # Negative when refunds exceed taxes.
    tax_cents: int


class PortfolioFeesTaxesOut(OutModel):
    years: list[PortfolioFeesTaxesYearOut]


class PortfolioNetWorthPointOut(OutModel):
    date: dt.date
    # The expense ledger's balance at the end of the day.
    balance_cents: int
    portfolio_cents: int
    total_cents: int


class PortfolioNetWorthOut(OutModel):
    points: list[PortfolioNetWorthPointOut]
    stale: list[PortfolioStaleOut]
    unpriced: list[PortfolioUnpricedOut]


class PortfolioPricePointOut(OutModel):
    on: date
    price_micros: int
    source: Literal["manual", "close"]

    model_config = ConfigDict(from_attributes=True)


class PortfolioPriceOnOut(OutModel):
    # The user's own price or the stored close on or before the date; null when
    # there is none the user may see.
    price: Optional[PortfolioPricePointOut] = None


class PortfolioPriceHistoryOut(OutModel):
    instrument: PortfolioInstrumentOut
    # One price per day that has one, oldest first; a manual price replaces
    # the close of its day.
    prices: list[PortfolioPricePointOut]


class PortfolioInstrumentIn(BaseModel):
    isin: str = Field(..., max_length=20)
    # A Yahoo symbol to use instead of the one found automatically; it applies
    # to everyone holding the security.
    yahoo_symbol: Optional[str] = Field(None, min_length=1, max_length=32)


class PortfolioIntradayPointOut(OutModel):
    at: datetime
    value_cents: int


class PortfolioPriceIntradayPointOut(OutModel):
    at: datetime
    price_micros: int


class PortfolioInstrumentIntradayOut(OutModel):
    range: Literal["1d", "5d"]
    # Delayed 15-minute prices, oldest first; empty without a Yahoo listing or
    # when Yahoo has none.
    points: list[PortfolioPriceIntradayPointOut]


class PortfolioIntradayOut(OutModel):
    range: Literal["1d", "5d"]
    # The first day's positions at the prices before that day: the base of the
    # day's change. Null without intraday points.
    previous_close_value_cents: Optional[int] = None
    points: list[PortfolioIntradayPointOut]
    unpriced: list[PortfolioUnpricedOut]


# Portfolio reports: year summary, dividend income, security notes and tags
# (api/portfolio_reports_routes.py).


class PortfolioKindTotalsOut(OutModel):
    """Realized gains and dividends of one instrument kind; null kind is unknown."""

    kind: Optional[InstrumentKind] = None
    sales: int
    # Without the sales of unknown cost, counted apart.
    realized_gain_cents: int
    unknown_cost_sales: int
    dividends_gross_cents: int
    dividends_tax_cents: int
    dividends_net_cents: int


class PortfolioYearTaxesOut(OutModel):
    """Taxes by where they were booked, signed (a refund is negative); the
    lines are disjoint and add up to the total."""

    on_purchases_cents: int
    on_sales_cents: int
    on_dividends_cents: int
    vorabpauschale_cents: int
    other_cents: int
    refunds_cents: int
    total_cents: int


class PortfolioYearFeesOut(OutModel):
    """Fees by where they were booked; those on trades are inside the gains."""

    on_purchases_cents: int
    on_sales_cents: int
    on_dividends_cents: int
    standalone_cents: int
    total_cents: int


class PortfolioClosedPositionOut(OutModel):
    instrument: PortfolioInstrumentOut
    opened_on: date
    closed_on: date
    account_ids: list[int]
    proceeds_cents: int
    # Null when a sale took missing shares, whose cost is unknown.
    cost_cents: Optional[int] = None
    realized_gain_cents: Optional[int] = None
    dividends_net_cents: int
    taxes_cents: int
    # Realized gain plus net dividends minus taxes.
    result_cents: Optional[int] = None


class PortfolioYearValueOut(OutModel):
    """The year's value in the series of the Returns' year gain:
    start + net invested + gain = end."""

    # 1 January, or the first booking's day when the history starts that year.
    start_on: date
    # 31 December, or today while the year runs.
    end_on: date
    # At the end of the day before `start_on`; 0 from a first booking.
    start_value_cents: int
    # Money paid in minus money paid out.
    net_invested_cents: int
    gain_cents: int
    end_value_cents: int


class PortfolioYearSummaryOut(OutModel):
    """A calendar year of the real depots. Not a tax report: gains are the
    app's FIFO before tax, with no partial exemption or loss pots."""

    year: int
    years: list[int]
    # Without the sales of unknown cost, counted apart.
    realized_gain_cents: int
    unknown_cost_sales: int
    dividends_gross_cents: int
    dividends_tax_cents: int
    dividends_net_cents: int
    kinds: list[PortfolioKindTotalsOut]
    taxes: PortfolioYearTaxesOut
    fees: PortfolioYearFeesOut
    closed: list[PortfolioClosedPositionOut]
    # Null when the history has no day in the year.
    value: Optional[PortfolioYearValueOut] = None


class PortfolioIncomeHoldingOut(OutModel):
    instrument: PortfolioInstrumentOut
    received_gross_cents: int
    quantity_e8: int
    cost_cents: int
    # Estimate: the last 12 months' gross per share × the shares held now.
    projected_gross_cents: int
    # Today's value, as on the Holdings page; null while unpriced.
    value_cents: Optional[int] = None
    # The projected gross over today's value; null while unpriced or when the
    # price is stale.
    dividend_yield: Optional[float] = None
    yield_on_cost: Optional[float] = None


class PortfolioDividendIncomeOut(OutModel):
    """The dividends of the 12 months after `start` through `end`, and the
    next 12 months at their rate per share, before tax (an estimate)."""

    start: date
    end: date
    gross_cents: int
    tax_cents: int
    net_cents: int
    projected_gross_cents: int
    holdings: list[PortfolioIncomeHoldingOut]


class PortfolioInstrumentSettingsIn(BaseModel):
    """Only the fields sent change; null clears one."""

    note: Optional[str] = Field(None, max_length=2000)
    tag: Optional[str] = Field(None, max_length=60)

    @model_validator(mode="after")
    def strip_text(self):
        # Assigning marks a field as sent, so only those that were.
        if "note" in self.model_fields_set:
            self.note = (self.note or "").strip() or None
        if "tag" in self.model_fields_set:
            self.tag = (self.tag or "").strip() or None
        return self


class PortfolioInstrumentSettingsOut(OutModel):
    instrument_id: int
    note: Optional[str] = None
    tag: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class PortfolioInstrumentSettingsListOut(OutModel):
    settings: list[PortfolioInstrumentSettingsOut]


class PortfolioTagTargetIn(BaseModel):
    tag: str = Field(..., min_length=1, max_length=60)
    target_bp: int = Field(..., ge=0, le=10_000)

    @model_validator(mode="after")
    def strip_text(self):
        self.tag = self.tag.strip()
        if not self.tag:
            raise ValueError("Tag cannot be blank")
        return self


class PortfolioTagTargetsIn(BaseModel):
    """Replaces every target. Each tag once; together at most 100 %."""

    targets: list[PortfolioTagTargetIn] = Field(..., max_length=100)

    @model_validator(mode="after")
    def check_targets(self):
        tags = [target.tag for target in self.targets]
        if len(set(tags)) != len(tags):
            raise ValueError("Each tag can have one target")
        if sum(target.target_bp for target in self.targets) > 10_000:
            raise ValueError("Targets add up to more than 100 %")
        return self


class PortfolioTagTargetOut(OutModel):
    tag: str
    target_bp: int

    model_config = ConfigDict(from_attributes=True)


class PortfolioTagTargetsOut(OutModel):
    targets: list[PortfolioTagTargetOut]


class PortfolioTagRowOut(OutModel):
    # Null for securities without a tag.
    tag: Optional[str] = None
    value_cents: int
    target_bp: Optional[int] = None
    # The part of the amount to invest for this tag; null without a target.
    suggested_cents: Optional[int] = None
    instruments: list[PortfolioInstrumentOut]


class PortfolioTagAllocationOut(OutModel):
    """The real depots' value by tag, and where an amount would go to move
    the tags toward their targets."""

    value_cents: int
    invest_cents: int
    # The part of the amount no target needs.
    unassigned_cents: int
    rows: list[PortfolioTagRowOut]
    unpriced: list[PortfolioUnpricedOut]
