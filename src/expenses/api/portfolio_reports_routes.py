"""Portfolio reports: the year summary and its CSV, the Vorabpauschale estimate,
dividend income, and the user's note, tag and fund type per security.

The year summary, the Vorabpauschale and the tag allocation always cover the
real depots: a paper depot never counts there.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from expenses.api.portfolio_routes import (
    _not_found,
    _priced_ledger,
    current_user_id,
)
from expenses.api.routes import get_db
from expenses.db.models import (
    PortfolioAccount,
    PortfolioInstrumentSetting,
    PortfolioTagTarget,
)
from expenses.recurrence.engine import local_today
from expenses.schemas import (
    MAX_AMOUNT_CENTS,
    MAX_LEDGER_DATE,
    MIN_LEDGER_DATE,
    PortfolioClosedPositionOut,
    PortfolioDividendIncomeOut,
    PortfolioIncomeHoldingOut,
    PortfolioInstrumentOut,
    PortfolioInstrumentSettingsIn,
    PortfolioInstrumentSettingsListOut,
    PortfolioInstrumentSettingsOut,
    PortfolioKindTotalsOut,
    PortfolioTagAllocationOut,
    PortfolioTagRowOut,
    PortfolioTagTargetOut,
    PortfolioTagTargetsIn,
    PortfolioTagTargetsOut,
    PortfolioVorabpauschaleMissingOut,
    PortfolioVorabpauschaleOut,
    PortfolioVorabpauschalePriceOut,
    PortfolioVorabpauschaleRowOut,
    PortfolioYearFeesOut,
    PortfolioYearSummaryOut,
    PortfolioYearTaxesOut,
    PortfolioYearValueOut,
)
from expenses.services.portfolio import analytics, insights, vorabpauschale
from expenses.services.portfolio.ledger import PortfolioNotFoundError, user_instrument
from expenses.services.portfolio.valuation import PriceBook, Quote
from expenses.services.portfolio.year_summary import (
    YearSummary,
    bookings_csv,
    closed_csv,
    year_summary,
    year_value,
)

router = APIRouter(prefix="/api/portfolio")

_Year = Query(None, ge=MIN_LEDGER_DATE.year, le=MAX_LEDGER_DATE.year)
# The kinds of security with a TER.
_FUND_KINDS = ("etf", "fund", "etc")


def _settings(db: Session, user_id: int) -> list[PortfolioInstrumentSetting]:
    return list(
        db.scalars(
            select(PortfolioInstrumentSetting)
            .where(PortfolioInstrumentSetting.user_id == user_id)
            .order_by(PortfolioInstrumentSetting.instrument_id)
        )
    )


def _summary(db: Session, user_id: int, year: int | None) -> YearSummary:
    return year_summary(analytics.load_ledger(db, user_id), year or local_today().year)


@router.get("/year-summary", response_model=PortfolioYearSummaryOut)
def get_year_summary(
    year: Optional[int] = _Year,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """A calendar year of the real depots; this year unless `year` says otherwise."""
    # Live prices, as the Returns' year gain has them.
    ledger_, book, today = _priced_ledger(db, user_id)
    summary = year_summary(ledger_, year or today.year)
    value = year_value(
        ledger_,
        book,
        summary.year,
        today,
        {
            setting.instrument_id: setting.ter_e5
            for setting in _settings(db, user_id)
            if setting.ter_e5 is not None
        },
    )
    return PortfolioYearSummaryOut(
        year=summary.year,
        years=summary.years,
        realized_gain_cents=summary.realized_gain_cents,
        unknown_cost_sales=summary.unknown_cost_sales,
        dividends_gross_cents=summary.dividends_gross_cents,
        dividends_tax_cents=summary.dividends_tax_cents,
        dividends_net_cents=summary.dividends_net_cents,
        kinds=[
            PortfolioKindTotalsOut.model_validate(totals, from_attributes=True)
            for totals in summary.kinds
        ],
        taxes=PortfolioYearTaxesOut.model_validate(summary.taxes, from_attributes=True),
        fees=PortfolioYearFeesOut.model_validate(summary.fees, from_attributes=True),
        closed=[
            PortfolioClosedPositionOut(
                instrument=PortfolioInstrumentOut.model_validate(position.instrument),
                opened_on=position.opened_on,
                closed_on=position.closed_on,
                account_ids=position.account_ids,
                proceeds_cents=position.proceeds_cents,
                cost_cents=position.cost_cents,
                realized_gain_cents=position.realized_gain_cents,
                dividends_net_cents=position.dividends_net_cents,
                taxes_cents=position.taxes_cents,
                result_cents=position.result_cents,
            )
            for position in summary.closed
        ],
        value=(
            PortfolioYearValueOut(
                start_on=value.start_on,
                end_on=value.end_on,
                start_value_cents=value.start_value_cents,
                net_invested_cents=value.net_invested_cents,
                gain_cents=value.gain_cents,
                end_value_cents=value.end_value_cents,
            )
            if value is not None
            else None
        ),
        fund_costs_cents=value.fund_costs_cents if value is not None else None,
    )


@router.get("/year-summary.csv", response_class=StreamingResponse)
def get_year_summary_csv(
    year: int = Query(..., ge=MIN_LEDGER_DATE.year, le=MAX_LEDGER_DATE.year),
    table: Literal["bookings", "closed"] = "bookings",
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """The year's bookings, or its closed positions, as CSV (amounts in EUR)."""
    summary = _summary(db, user_id, year)
    names = dict(
        db.execute(
            select(PortfolioAccount.id, PortfolioAccount.name).where(
                PortfolioAccount.user_id == user_id
            )
        )
        .tuples()
        .all()
    )
    rows = bookings_csv if table == "bookings" else closed_csv
    filename = f"portfolio_{year}_{table}.csv"
    return StreamingResponse(
        rows(summary, names),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _price_out(quote: Quote) -> PortfolioVorabpauschalePriceOut:
    return PortfolioVorabpauschalePriceOut(
        price_micros=quote.price_micros, on=quote.on, source=quote.source
    )


@router.get("/vorabpauschale", response_model=PortfolioVorabpauschaleOut)
def get_vorabpauschale(
    year: Optional[int] = _Year,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """The estimate for the real depots; this year's unless `year` says otherwise."""
    today = local_today()
    year = year or today.year
    ledger_ = analytics.load_ledger(db, user_id)
    book = PriceBook.load(db, user_id, ledger_.instrument_ids, since=date(year, 1, 1))
    fund_types = {
        setting.instrument_id: setting.fund_type for setting in _settings(db, user_id)
    }
    result = vorabpauschale.estimate(ledger_, book, fund_types, year, today)
    return PortfolioVorabpauschaleOut(
        year=result.year,
        years=[
            known for known in sorted(vorabpauschale.BASISZINS) if known <= today.year
        ],
        basiszins=float(result.basiszins) if result.basiszins is not None else None,
        tax_rate=float(vorabpauschale.TAX_RATE),
        through=result.through,
        running=result.running,
        vorabpauschale_cents=result.vorabpauschale_cents,
        taxable_cents=result.taxable_cents,
        tax_cents=result.tax_cents,
        booked_tax_cents=result.booked_tax_cents,
        rows=[
            PortfolioVorabpauschaleRowOut(
                account_id=row.account_id,
                instrument=PortfolioInstrumentOut.model_validate(row.instrument),
                fund_type=row.fund_type,
                fund_type_assumed=row.fund_type_assumed,
                partial_exemption_bp=row.partial_exemption_bp,
                quantity_e8=row.quantity_e8,
                first_price=_price_out(row.first_price),
                last_price=_price_out(row.last_price),
                distributions_per_share_micros=row.distributions_per_share_micros,
                vorabpauschale_cents=row.vorabpauschale_cents,
                taxable_cents=row.taxable_cents,
                tax_cents=row.tax_cents,
                booked_tax_cents=row.booked_tax_cents,
            )
            for row in result.rows
        ],
        missing=[
            PortfolioVorabpauschaleMissingOut(
                account_id=row.account_id,
                instrument=PortfolioInstrumentOut.model_validate(row.instrument),
                quantity_e8=row.quantity_e8,
                reason=row.reason,
            )
            for row in result.missing
        ],
        unclassified=[
            PortfolioInstrumentOut.model_validate(instrument)
            for instrument in result.unclassified
        ],
    )


@router.get("/dividend-income", response_model=PortfolioDividendIncomeOut)
def get_dividend_income(
    depot_id: Optional[int] = None,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """The last 12 months' dividends and the next 12 months at their rate."""
    ledger_, book, today = _priced_ledger(db, user_id, depot_id, since=local_today())
    income = insights.dividend_income(ledger_, book, today)
    return PortfolioDividendIncomeOut(
        start=income.start,
        end=income.end,
        gross_cents=income.gross_cents,
        tax_cents=income.tax_cents,
        net_cents=income.net_cents,
        projected_gross_cents=income.projected_gross_cents,
        holdings=[
            PortfolioIncomeHoldingOut(
                instrument=PortfolioInstrumentOut.model_validate(holding.instrument),
                received_gross_cents=holding.received_gross_cents,
                quantity_e8=holding.quantity_e8,
                cost_cents=holding.cost_cents,
                projected_gross_cents=holding.projected_gross_cents,
                value_cents=holding.value_cents,
                dividend_yield=holding.dividend_yield,
                yield_on_cost=holding.yield_on_cost,
            )
            for holding in income.holdings
        ],
    )


def _setting_out(
    instrument_id: int, setting: PortfolioInstrumentSetting | None
) -> PortfolioInstrumentSettingsOut:
    if setting is None:
        return PortfolioInstrumentSettingsOut(instrument_id=instrument_id)
    return PortfolioInstrumentSettingsOut.model_validate(setting)


@router.get("/instrument-settings", response_model=PortfolioInstrumentSettingsListOut)
def list_instrument_settings(
    user_id: int = Depends(current_user_id), db: Session = Depends(get_db)
):
    return PortfolioInstrumentSettingsListOut(
        settings=[
            PortfolioInstrumentSettingsOut.model_validate(setting)
            for setting in _settings(db, user_id)
        ]
    )


@router.get(
    "/instruments/{instrument_id}/settings",
    response_model=PortfolioInstrumentSettingsOut,
)
def get_instrument_settings(
    instrument_id: int,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    try:
        user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    return _setting_out(
        instrument_id, db.get(PortfolioInstrumentSetting, (user_id, instrument_id))
    )


@router.patch(
    "/instruments/{instrument_id}/settings",
    response_model=PortfolioInstrumentSettingsOut,
)
def update_instrument_settings(
    instrument_id: int,
    data: PortfolioInstrumentSettingsIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """Change the fields sent; a security with none left has no settings row."""
    try:
        instrument = user_instrument(db, user_id, instrument_id)
    except PortfolioNotFoundError as exc:
        raise _not_found(exc) from exc
    if data.ter_e5 is not None and instrument.kind not in _FUND_KINDS:
        raise HTTPException(
            status_code=422, detail="Only an ETF, fund or ETC has a TER."
        )
    stored = db.get(PortfolioInstrumentSetting, (user_id, instrument_id))
    setting = stored or PortfolioInstrumentSetting(
        user_id=user_id, instrument_id=instrument_id
    )
    for name in data.model_fields_set:
        setattr(setting, name, getattr(data, name))
    if (
        setting.note is None
        and setting.tag is None
        and setting.fund_type is None
        and setting.ter_e5 is None
    ):
        if stored is not None:
            db.delete(stored)
            db.commit()
        return _setting_out(instrument_id, None)
    if stored is None:
        db.add(setting)
    db.commit()
    return _setting_out(instrument_id, setting)


def _targets(db: Session, user_id: int) -> list[PortfolioTagTarget]:
    return list(
        db.scalars(
            select(PortfolioTagTarget)
            .where(PortfolioTagTarget.user_id == user_id)
            .order_by(PortfolioTagTarget.tag)
        )
    )


@router.get("/tag-targets", response_model=PortfolioTagTargetsOut)
def get_tag_targets(
    user_id: int = Depends(current_user_id), db: Session = Depends(get_db)
):
    return PortfolioTagTargetsOut(
        targets=[
            PortfolioTagTargetOut.model_validate(target)
            for target in _targets(db, user_id)
        ]
    )


@router.put("/tag-targets", response_model=PortfolioTagTargetsOut)
def replace_tag_targets(
    data: PortfolioTagTargetsIn,
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """Replace every target with the ones sent."""
    db.execute(delete(PortfolioTagTarget).where(PortfolioTagTarget.user_id == user_id))
    db.add_all(
        PortfolioTagTarget(user_id=user_id, tag=target.tag, target_bp=target.target_bp)
        for target in data.targets
    )
    db.commit()
    return get_tag_targets(user_id, db)


@router.get("/allocation/tags", response_model=PortfolioTagAllocationOut)
def get_tag_allocation(
    invest_cents: int = Query(0, ge=0, le=MAX_AMOUNT_CENTS),
    user_id: int = Depends(current_user_id),
    db: Session = Depends(get_db),
):
    """The real depots' value by tag, and where `invest_cents` would go."""
    today = local_today()
    ledger_, book, _ = _priced_ledger(db, user_id, None, since=today)
    tags = {
        setting.instrument_id: setting.tag
        for setting in _settings(db, user_id)
        if setting.tag is not None
    }
    targets = {target.tag: target.target_bp for target in _targets(db, user_id)}
    allocation = insights.tag_allocation(
        ledger_, book, today, tags, targets, invest_cents
    )
    return PortfolioTagAllocationOut(
        value_cents=allocation.value_cents,
        invest_cents=allocation.invest_cents,
        unassigned_cents=allocation.unassigned_cents,
        rows=[
            PortfolioTagRowOut(
                tag=row.tag,
                value_cents=row.value_cents,
                target_bp=row.target_bp,
                suggested_cents=row.suggested_cents,
                instruments=row.instruments,
            )
            for row in allocation.rows
        ],
        unpriced=allocation.unpriced,
    )
