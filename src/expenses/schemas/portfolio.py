from __future__ import annotations

import datetime as dt
from datetime import date, datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.localization import translate
from expenses.core.response_model import OutModel
from expenses.schemas.auth import PhoneTab
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE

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
