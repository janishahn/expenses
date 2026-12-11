from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.localization import translate
from expenses.core.response_model import OutModel
from expenses.schemas.auth import PhoneTab
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE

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
    expenses_enabled: Optional[bool] = None
    portfolio_enabled: Optional[bool] = None
    phone_tabs: Optional[list[PhoneTab]] = Field(
        default=None, min_length=1, max_length=4
    )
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


class PortfolioRefreshStatusOut(OutModel):
    refreshing: bool


class PortfolioAccountIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    institution: Optional[str] = Field(None, max_length=120)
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
    name: Optional[str] = None
    kind: Optional[InstrumentKind] = None
    yahoo_symbol: Optional[str] = None
    symbol_status: SymbolStatus
    has_logo: bool

    model_config = ConfigDict(from_attributes=True)


class PortfolioTransactionIn(BaseModel):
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
    cost_cents: int

    model_config = ConfigDict(from_attributes=True)


class PortfolioSnapshotOut(OutModel):
    id: int
    account_id: int
    taken_on: date
    source: PortfolioSnapshotSource
    quantity_decimals: int
    created_at: datetime
    positions: list[PortfolioSnapshotPositionOut]

    model_config = ConfigDict(from_attributes=True)


class PortfolioSnapshotsOut(OutModel):
    snapshots: list[PortfolioSnapshotOut]


class PortfolioDerivedEntryOut(OutModel):
    id: int
    account_id: int
    reason: PortfolioDerivedReason
    kind: Literal["transfer_in", "transfer_out"]
    occurred_on: date
    instrument: PortfolioInstrumentOut
    quantity_e8: int
    cost_cents: Optional[int] = None
    acquired_on: Optional[date] = None
    snapshot_id: Optional[int] = None
    sale_id: Optional[int] = None


class PortfolioDerivedEntriesOut(OutModel):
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
    at: Optional[datetime] = None
    source: Literal["manual", "close", "intraday"]
    stale: bool


class PortfolioLotOut(OutModel):
    acquired_on: date
    quantity_e8: int
    cost_cents: int
    value_cents: int
    reason: Optional[PortfolioDerivedReason] = None


class PortfolioHoldingAccountOut(OutModel):
    account_id: int
    quantity_e8: int
    cost_cents: int
    value_cents: int
    lots: list[PortfolioLotOut]


class PortfolioSplitOut(OutModel):
    on: date
    ratio: str
    account_ids: list[int]


class PortfolioHoldingOut(OutModel):
    instrument: PortfolioInstrumentOut
    quantity_e8: int
    cost_cents: int
    price: PortfolioPriceOut
    value_cents: int
    unrealized_gain_cents: int
    unrealized_return: Optional[float] = None
    day_change_cents: Optional[int] = None
    pending_split: Optional[PortfolioSplitOut] = None
    accounts: list[PortfolioHoldingAccountOut]


class PortfolioUnpricedOut(OutModel):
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
    id: int
    symbol: str
    name: Optional[str] = None
    currency: str

    model_config = ConfigDict(from_attributes=True)


class PortfolioCfdOut(OutModel):
    id: int
    account_id: int
    series: PortfolioMarketSeriesOut
    direction: Literal["long", "short"]
    units_e8: int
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
    margin_eur_cents: Optional[int] = None
    value_cents: Optional[int] = None
    gain_cents: Optional[int] = None
    exposure_cents: Optional[int] = None
    leverage: Optional[float] = None
    day_change_cents: Optional[int] = None


CurrencyCode3 = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class PortfolioCfdIn(BaseModel):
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
    as_of: date
    cfds: list[PortfolioCfdOut]
    fees: list[PortfolioCfdFeeOut]


class PortfolioMarketSeriesLookupOut(OutModel):
    symbol: str
    name: Optional[str] = None
    currency: str
    price_micros: int
    price_on: date


class PortfolioHoldingsOut(OutModel):
    as_of: date
    value_cents: int
    cost_cents: int
    unrealized_gain_cents: int
    day_change_cents: int
    day_change_on: Optional[date] = None
    holdings: list[PortfolioHoldingOut]
    accounts: list[PortfolioAccountValueOut]
    kinds: list[PortfolioKindValueOut]
    unpriced: list[PortfolioUnpricedOut]
    cfds: list[PortfolioCfdOut] = Field(default_factory=list)
    cfd_fees_cents: int = 0


class PortfolioStaleOut(OutModel):
    instrument: PortfolioInstrumentOut
    price_on: date


class PortfolioPricedFromOut(OutModel):
    instrument: PortfolioInstrumentOut
    on: date


class PortfolioPerformancePointOut(OutModel):
    date: dt.date
    value_cents: int
    invested_cents: int
    ttwror: float


class PortfolioBenchmarkPointOut(OutModel):
    date: dt.date
    ttwror: float


class PortfolioBenchmarkOut(OutModel):
    instrument: PortfolioInstrumentOut
    points: list[PortfolioBenchmarkPointOut]
    max_drawdown: Optional[float] = None
    max_drawdown_from: Optional[date] = None
    max_drawdown_to: Optional[date] = None


class PortfolioHoldingGainOut(OutModel):
    instrument_id: int
    gain_cents: int


class PortfolioPerformanceOut(OutModel):
    start: date
    end: date
    start_value_cents: int
    end_value_cents: int
    flow_cents: int
    gain_cents: int
    price_gain_cents: int
    dividends_cents: int
    taxes_cents: int
    fees_cents: int
    holding_gains: list[PortfolioHoldingGainOut]
    unattributed_gain_cents: int
    cfd_gain_cents: int = 0
    ttwror: Optional[float] = None
    irr: Optional[float] = None
    irr_annualized: bool
    max_drawdown: Optional[float] = None
    max_drawdown_from: Optional[date] = None
    max_drawdown_to: Optional[date] = None
    points: list[PortfolioPerformancePointOut]
    benchmark: Optional[PortfolioBenchmarkOut] = None
    stale: list[PortfolioStaleOut]
    unpriced: list[PortfolioUnpricedOut]
    priced_from: list[PortfolioPricedFromOut]


class PortfolioPeriodReturnOut(OutModel):
    year: int
    month: Optional[int] = None
    gain_cents: int
    ttwror: Optional[float] = None


class PortfolioReturnsOut(OutModel):
    months: list[PortfolioPeriodReturnOut]
    years: list[PortfolioPeriodReturnOut]


class PortfolioImportRowOut(OutModel):
    origin: str
    source: PortfolioImportSource
    duplicate: bool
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
    file_name: str
    reason: str


class PortfolioImportDepotOut(OutModel):
    account_id: Optional[int] = None
    name: str
    number_ending: Optional[str] = None
    new_name: str
    certain: bool


class PortfolioImportOtherDepotOut(OutModel):
    number_ending: str
    document_count: int


class PortfolioImportHoldingOut(OutModel):
    file_name: str
    wkn: str
    isin: Optional[str] = None
    resolved_name: Optional[str] = None
    isin_lookup: Literal["found", "unknown", "unreachable"]
    quantity_e8: int
    cost_cents: int


class PortfolioImportHoldingsOut(OutModel):
    taken_on: date
    positions: list[PortfolioImportHoldingOut]
    already_imported: bool


class PortfolioImportDerivedOut(OutModel):
    starting_balances: int
    differences: int
    missing_shares: int


class PortfolioImportPreviewOut(OutModel):
    depot: PortfolioImportDepotOut
    holdings: Optional[PortfolioImportHoldingsOut] = None
    derived: Optional[PortfolioImportDerivedOut] = None
    rows: list[PortfolioImportRowOut]
    skipped: list[PortfolioImportSkippedOut]
    not_booking_count: int
    other_depots: list[PortfolioImportOtherDepotOut]
    errors: list[str]
    new_count: int
    duplicate_count: int
    matched_count: int


class PortfolioImportResultOut(OutModel):
    account_id: int
    imported_count: int
    holdings_imported: bool
    duplicate_count: int
    matched_count: int
    skipped: list[PortfolioImportSkippedOut]
    transaction_ids: list[int]
    snapshot_id: Optional[int] = None
    depot_created: bool
    depot_number_set: bool


class PortfolioImportUndoIn(BaseModel):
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
    proceeds_cents: int
    cost_cents: Optional[int] = None
    gain_cents: Optional[int] = None


class PortfolioRealizedYearOut(OutModel):
    year: int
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
    tax_cents: int


class PortfolioFeesTaxesOut(OutModel):
    years: list[PortfolioFeesTaxesYearOut]


class PortfolioNetWorthPointOut(OutModel):
    date: dt.date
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
    price: Optional[PortfolioPricePointOut] = None


class PortfolioPriceHistoryOut(OutModel):
    instrument: PortfolioInstrumentOut
    prices: list[PortfolioPricePointOut]


class PortfolioInstrumentIn(BaseModel):
    isin: str = Field(..., max_length=20)
    yahoo_symbol: Optional[str] = Field(None, min_length=1, max_length=32)


class PortfolioIntradayPointOut(OutModel):
    at: datetime
    value_cents: int


class PortfolioPriceIntradayPointOut(OutModel):
    at: datetime
    price_micros: int


class PortfolioInstrumentIntradayOut(OutModel):
    range: Literal["1d", "5d"]
    points: list[PortfolioPriceIntradayPointOut]


class PortfolioIntradayOut(OutModel):
    range: Literal["1d", "5d"]
    previous_close_value_cents: Optional[int] = None
    points: list[PortfolioIntradayPointOut]
    unpriced: list[PortfolioUnpricedOut]


class PortfolioKindTotalsOut(OutModel):
    kind: Optional[InstrumentKind] = None
    sales: int
    realized_gain_cents: int
    unknown_cost_sales: int
    dividends_gross_cents: int
    dividends_tax_cents: int
    dividends_net_cents: int


class PortfolioYearTaxesOut(OutModel):
    on_purchases_cents: int
    on_sales_cents: int
    on_dividends_cents: int
    vorabpauschale_cents: int
    other_cents: int
    refunds_cents: int
    total_cents: int


class PortfolioYearFeesOut(OutModel):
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
    cost_cents: Optional[int] = None
    realized_gain_cents: Optional[int] = None
    dividends_net_cents: int
    taxes_cents: int
    result_cents: Optional[int] = None


class PortfolioYearValueOut(OutModel):
    start_on: date
    end_on: date
    start_value_cents: int
    net_invested_cents: int
    gain_cents: int
    end_value_cents: int


class PortfolioYearSummaryOut(OutModel):
    year: int
    years: list[int]
    realized_gain_cents: int
    unknown_cost_sales: int
    dividends_gross_cents: int
    dividends_tax_cents: int
    dividends_net_cents: int
    kinds: list[PortfolioKindTotalsOut]
    taxes: PortfolioYearTaxesOut
    fees: PortfolioYearFeesOut
    closed: list[PortfolioClosedPositionOut]
    value: Optional[PortfolioYearValueOut] = None


class PortfolioIncomeHoldingOut(OutModel):
    instrument: PortfolioInstrumentOut
    received_gross_cents: int
    quantity_e8: int
    cost_cents: int
    projected_gross_cents: int
    value_cents: Optional[int] = None
    dividend_yield: Optional[float] = None
    yield_on_cost: Optional[float] = None


class PortfolioDividendIncomeOut(OutModel):
    start: date
    end: date
    gross_cents: int
    tax_cents: int
    net_cents: int
    projected_gross_cents: int
    holdings: list[PortfolioIncomeHoldingOut]


class PortfolioInstrumentSettingsIn(BaseModel):
    note: Optional[str] = Field(None, max_length=2000)
    tag: Optional[str] = Field(None, max_length=60)

    @model_validator(mode="after")
    def strip_text(self):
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
    tag: Optional[str] = None
    value_cents: int
    target_bp: Optional[int] = None
    suggested_cents: Optional[int] = None
    instruments: list[PortfolioInstrumentOut]


class PortfolioTagAllocationOut(OutModel):
    value_cents: int
    invest_cents: int
    unassigned_cents: int
    rows: list[PortfolioTagRowOut]
    unpriced: list[PortfolioUnpricedOut]
