"""Prices for portfolio instruments: symbol resolution, daily closes and an
in-memory intraday cache.

Daily closes come from Yahoo and are stored unadjusted in price_daily; intraday
prices never touch the disk. Every function makes its HTTP calls before it
writes, so no SQLite write lock is held while waiting on Yahoo. Callers commit.
"""

import logging
import threading
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    delete,
    func,
    or_,
    select,
    true,
    union,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, aliased

from expenses.core.app_logging import get_logger, log_event
from expenses.core.localization import translate
from expenses.db.models import (
    Instrument,
    InstrumentSplit,
    MarketSeries,
    MarketSeriesClose,
    PortfolioCfd,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioPreference,
    PortfolioTransaction,
    PriceDaily,
)
from expenses.infra.market_data import (
    MarketDataError,
    new_client,
    openfigi,
    parqet,
    yahoo,
)
from expenses.services.portfolio.cfds import EURO, rate_symbol

logger = get_logger("expenses.market_data")

BERLIN = ZoneInfo("Europe/Berlin")
# Yahoo's daily bar for today is final once its exchange has closed and
# Yahoo's 15-minute delay has passed: Xetra's closing auction ends about 17:35,
# other European exchanges (Frankfurt trades the longest) by 22:00.
_XETRA_CLOSED_AT = time(17, 55)
_OTHER_EXCHANGES_CLOSED_AT = time(22, 20)
# Intraday prices lag about 15 minutes, so the window ends 20 minutes after Xetra.
_INTRADAY_START = time(9, 0)
_INTRADAY_END = time(17, 55)
INTRADAY_TTL = timedelta(minutes=15)
_INTRADAY_TIMEOUT_SECS = 5.0
# A page waits this long for a refresh; a slower one finishes in the background.
_INTRADAY_WAIT_SECS = 2.0
SYNC_PACE_SECS = 1.0
# The sync job refetches this overlap to absorb late corrections.
_SYNC_OVERLAP = timedelta(days=5)
# A backfill starts a week early, so the first transaction day has a close.
_BACKFILL_LEAD = timedelta(days=7)


def history_start(earliest: date) -> date:
    """A week before the earliest transaction, so its day has a close."""
    return earliest - _BACKFILL_LEAD


_RECENT = timedelta(days=7)
# Search results are tried on EUR exchanges first: Xetra, Frankfurt, Paris,
# Amsterdam, Milan.
_EXCHANGE_PREFERENCE = (".DE", ".F", ".PA", ".AS", ".MI")
_NAME_MAX = 200
# A security without a logo is asked for one again after this long.
LOGO_RETRY_AFTER = timedelta(days=30)

_FIGI_KINDS = {
    "Common Stock": "stock",
    "Preferred Stock": "stock",
    "Depositary Receipt": "stock",
    "REIT": "stock",
    "Open-End Fund": "fund",
    "Closed-End Fund": "fund",
}
_YAHOO_KINDS = {"EQUITY": "stock", "ETF": "etf", "MUTUALFUND": "fund"}


class SymbolValidationError(Exception):
    """A Yahoo symbol is not a usable EUR listing; the message says why."""


@dataclass(frozen=True)
class IntradayQuote:
    price_micros: int
    # Time of the last trade, aware UTC.
    price_at: datetime
    previous_close_micros: int | None


@dataclass(frozen=True)
class _Buy:
    on: date
    price_micros: int


@dataclass(frozen=True)
class _History:
    # Closes of finished days only.
    closes: dict[date, int]
    splits: list[yahoo.Split]


def _now() -> datetime:
    return datetime.now(BERLIN)


# Symbol resolution (plan §4)


def resolve_instrument(
    db: Session, instrument: Instrument, *, client: httpx.Client
) -> None:
    """Find and validate the instrument's Yahoo symbol.

    Sets the symbol, status (resolved or unresolved), name, kind and check
    time. Raises MarketDataError when OpenFIGI or Yahoo cannot be reached;
    the instrument is then left unchanged, as it is when another request
    changed it during the lookup.
    """
    status, symbol = instrument.symbol_status, instrument.yahoo_symbol
    listings = openfigi.map_isins(client, [instrument.isin]).get(instrument.isin)
    if listings is None:
        raise MarketDataError(
            translate("OpenFIGI could not map {value}", value=instrument.isin)
        )
    found = _find_symbol(
        client, instrument.isin, listings, _latest_buy(db, instrument.id)
    )
    if _claim(
        db,
        instrument,
        Instrument.symbol_status == status,
        Instrument.yahoo_symbol.is_not_distinct_from(symbol),
    ):
        _apply_resolution(db, instrument, found, listings)


def set_instrument_symbol(
    db: Session,
    instrument: Instrument,
    symbol: str,
    *,
    user_id: int,
    client: httpx.Client,
) -> None:
    """Point the instrument at a Yahoo symbol that user `user_id` chose.

    The symbol passes the same validation as an automatic one, checked against
    that user's own latest buy, or this raises SymbolValidationError. Stored
    closes are replaced by the new listing's history. Raises MarketDataError
    when Yahoo cannot be reached.
    """
    symbol = symbol.strip().upper()
    chart = _validate(client, symbol, _latest_buy(db, instrument.id, user_id=user_id))
    earliest = _earliest_transaction(db, instrument.id)
    history = (
        _fetch_history(client, symbol, history_start(earliest))
        if earliest is not None
        else None
    )
    # The user's choice wins over changes made during the fetch.
    _claim(db, instrument)
    _set_symbol(db, instrument, symbol)
    instrument.symbol_status = "resolved"
    if instrument.name is None and chart.name:
        instrument.name = chart.name[:_NAME_MAX]
    if instrument.kind is None:
        instrument.kind = _kind(None, chart.instrument_type)
    if history is not None:
        _store_history(db, instrument, symbol, history)


def _find_symbol(
    client: httpx.Client,
    isin: str,
    listings: list[openfigi.FigiListing],
    buy: _Buy | None,
) -> tuple[str, yahoo.DailyChart] | None:
    def candidates() -> Iterator[str]:
        yield from (f"{listing.ticker}.DE" for listing in listings)
        yield from sorted(yahoo.search_symbols(client, isin), key=_exchange_rank)

    tried: set[str] = set()
    for symbol in candidates():
        if symbol in tried:
            continue
        tried.add(symbol)
        try:
            return symbol, _validate(client, symbol, buy)
        except SymbolValidationError:
            continue
    return None


def _validate(client: httpx.Client, symbol: str, buy: _Buy | None) -> yahoo.DailyChart:
    if not yahoo.SYMBOL_PATTERN.fullmatch(symbol):
        raise SymbolValidationError(
            "A Yahoo symbol has up to 32 letters, digits, dots, dashes, ^ or =."
        )
    now = _now()
    today = now.date()
    # From the latest buy through today, so later splits are in the response.
    since = min(buy.on, today) if buy is not None else today
    chart = yahoo.fetch_daily_chart(client, symbol, since - _RECENT, today)
    if chart is None:
        raise SymbolValidationError(
            translate("Yahoo has no data for {symbol}.", symbol=symbol)
        )
    if chart.currency != "EUR":
        raise SymbolValidationError(
            translate(
                "{symbol} is quoted in {value}, not EUR.",
                symbol=symbol,
                value=chart.currency or "an unknown currency",
            )
        )
    if chart.market_time is None or chart.market_time < now - _RECENT:
        raise SymbolValidationError(
            translate("{symbol} has not traded in the last 7 days.", symbol=symbol)
        )
    if buy is not None:
        close_on = max((day for day in chart.closes if day <= buy.on), default=None)
        if close_on is None:
            raise SymbolValidationError(
                translate(
                    "{symbol} has no price for {value}, the latest buy.",
                    symbol=symbol,
                    value=_day(buy.on),
                )
            )
        close = chart.closes[close_on]
        # Catches a wrong listing or unit, such as pence.
        if abs(close - buy.price_micros) * 4 > buy.price_micros:
            raise SymbolValidationError(
                translate(
                    "{symbol} closed at {value} on {value3}, more than 25 % away from the latest buy at {value4}.",
                    symbol=symbol,
                    value=_euros(close),
                    value3=_day(close_on),
                    value4=_euros(buy.price_micros),
                )
            )
    return chart


def _apply_resolution(
    db: Session,
    instrument: Instrument,
    found: tuple[str, yahoo.DailyChart] | None,
    listings: list[openfigi.FigiListing],
) -> None:
    symbol, chart = found if found is not None else (None, None)
    _set_symbol(db, instrument, symbol)
    instrument.symbol_status = "resolved" if symbol is not None else "unresolved"
    name = (chart.name if chart is not None else None) or next(
        (listing.name for listing in listings if listing.name), None
    )
    if name:
        instrument.name = name[:_NAME_MAX]
    kind = _kind(
        listings[0].security_type if listings else None,
        chart.instrument_type if chart is not None else None,
    )
    if kind is not None:
        instrument.kind = kind


def _claim(
    db: Session, instrument: Instrument, *unchanged: ColumnElement[bool]
) -> bool:
    """Lock the instrument's row for this transaction and reload it.

    Called after the HTTP calls: the update takes SQLite's write lock and checks
    `unchanged` in one step, so changes made during the fetch are seen and
    never overwritten. False when `unchanged` no longer holds.
    """
    db.flush()
    claimed = db.scalar(
        update(Instrument)
        .where(Instrument.id == instrument.id, *unchanged)
        .values(symbol_checked_at=Instrument.symbol_checked_at)
        .returning(Instrument.id),
        execution_options={"synchronize_session": False},
    )
    db.refresh(instrument)
    return claimed is not None


def _set_symbol(db: Session, instrument: Instrument, symbol: str | None) -> None:
    if symbol != instrument.yahoo_symbol:
        # Closes of another listing must not mix with the new one's.
        db.execute(delete(PriceDaily).where(PriceDaily.instrument_id == instrument.id))
        db.execute(
            delete(InstrumentSplit).where(
                InstrumentSplit.instrument_id == instrument.id
            )
        )
        instrument.yahoo_symbol = symbol
        instrument.prices_synced_through = None
    instrument.symbol_checked_at = _now().astimezone(timezone.utc).replace(tzinfo=None)


def _kind(figi_type: str | None, yahoo_type: str | None) -> str | None:
    if figi_type == "ETP":
        # OpenFIGI calls ETFs and ETCs both ETP; Yahoo lists ETCs as EQUITY.
        return "etc" if yahoo_type == "EQUITY" else "etf"
    if figi_type is not None:
        return _FIGI_KINDS.get(figi_type, "other")
    if yahoo_type is not None:
        return _YAHOO_KINDS.get(yahoo_type, "other")
    return None


def _exchange_rank(symbol: str) -> int:
    return next(
        (
            rank
            for rank, suffix in enumerate(_EXCHANGE_PREFERENCE)
            if symbol.endswith(suffix)
        ),
        len(_EXCHANGE_PREFERENCE),
    )


def _euros(micros: int) -> str:
    """Formats a price as the app does: 1 266,25 €, with more decimals only when it has them."""
    whole, _, fraction = f"{Decimal(micros).scaleb(-6):,.6f}".partition(".")
    fraction = fraction.rstrip("0").ljust(2, "0")
    return whole.replace(",", "\u00a0") + f",{fraction} €"


def _day(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def _latest_buy(
    db: Session, instrument_id: int, *, user_id: int | None = None
) -> _Buy | None:
    """The latest buy of the instrument, of one user or of anyone."""
    row = db.execute(
        select(PortfolioTransaction.occurred_on, PortfolioTransaction.price_micros)
        .where(
            PortfolioTransaction.instrument_id == instrument_id,
            PortfolioTransaction.kind == "buy",
            PortfolioTransaction.price_micros > 0,
            PortfolioTransaction.user_id == user_id if user_id is not None else true(),
        )
        .order_by(
            PortfolioTransaction.occurred_on.desc(), PortfolioTransaction.id.desc()
        )
        .limit(1)
    ).first()
    return _Buy(on=row[0], price_micros=row[1]) if row is not None else None


# Daily closes (plan §6)


def backfill_prices(
    db: Session, instrument: Instrument, *, client: httpx.Client
) -> None:
    """Fetch closes from a week before the instrument's earliest transaction (of
    any user) through the last finished trading day.

    Does nothing for an instrument without a resolved symbol or transactions.
    Raises MarketDataError when Yahoo cannot be reached.
    """
    symbol = instrument.yahoo_symbol
    earliest = _earliest_transaction(db, instrument.id)
    if instrument.symbol_status != "resolved" or symbol is None or earliest is None:
        return
    history = _fetch_history(client, symbol, history_start(earliest))
    _store_history(db, instrument, symbol, history)


def run_market_daily_sync(bind: Engine, *, client: httpx.Client | None = None) -> None:
    """The sync job: resolve pending instruments, then fetch new daily closes
    for tracked instruments, and store everything in one transaction."""
    started = _now()
    with Session(bind) as db:
        pending = [
            (instrument_id, isin, _latest_buy(db, instrument_id))
            for instrument_id, isin in db.execute(
                select(Instrument.id, Instrument.isin).where(
                    Instrument.symbol_status == "pending"
                )
            ).tuples()
        ]
        tracked = _tracked_instruments(db)
        logos_due = list(
            db.execute(
                select(Instrument.id, Instrument.isin).where(_logo_due(_utc_now()))
            ).tuples()
        )
    if not pending and not tracked and not logos_due:
        log_event(logger, logging.INFO, "market_daily_sync_completed", instruments=0)
        return

    failed = 0
    listings: dict[str, list[openfigi.FigiListing]] = {}
    resolutions: dict[int, tuple[str, yahoo.DailyChart] | None] = {}
    histories: dict[int, tuple[str, _History]] = {}
    with (
        nullcontext(client)
        if client is not None
        else new_client(pace_secs=SYNC_PACE_SECS)
    ) as http:
        if pending:
            listings = openfigi.map_isins(http, [isin for _, isin, _ in pending])
        for instrument_id, isin, buy in pending:
            if isin not in listings:
                failed += 1
                continue
            try:
                resolutions[instrument_id] = _find_symbol(
                    http, isin, listings[isin], buy
                )
            except MarketDataError:
                failed += 1

        for item in tracked:
            symbol = item.symbol
            needs_backfill = (
                item.synced_through is None
                or item.first_close is None
                or item.earliest < item.first_close
            )
            if item.instrument_id in resolutions:
                found = resolutions[item.instrument_id]
                symbol = found[0] if found is not None else None
                needs_backfill = True
            if symbol is None:
                continue
            if needs_backfill:
                start = history_start(item.earliest)
            # A closed position gets one more catch-up for days it was held
            # after the last sync.
            elif item.synced_through is not None and (
                item.held or item.latest > item.synced_through
            ):
                start = item.synced_through - _SYNC_OVERLAP
            else:
                continue
            try:
                history = _fetch_history(http, symbol, start)
            except MarketDataError:
                failed += 1
                continue
            histories[item.instrument_id] = (symbol, history)

    resolved = unresolved = synced = 0
    with Session(bind) as db, db.begin():
        for instrument_id, found in resolutions.items():
            instrument = db.get(Instrument, instrument_id)
            # Skip instruments that changed meanwhile, such as by a user's symbol.
            if instrument is None or not _claim(
                db, instrument, Instrument.symbol_status == "pending"
            ):
                continue
            _apply_resolution(db, instrument, found, listings[instrument.isin])
            if found is not None:
                resolved += 1
            else:
                unresolved += 1
        for instrument_id, (symbol, history) in histories.items():
            instrument = db.get(Instrument, instrument_id)
            if instrument is not None and _store_history(
                db, instrument, symbol, history
            ):
                synced += 1

    # After the prices, so a slow or unreachable Parqet can't hold them up.
    logos: dict[int, bytes | None] = {}
    if logos_due:
        with (
            nullcontext(client)
            if client is not None
            else new_client(pace_secs=SYNC_PACE_SECS)
        ) as http:
            for instrument_id, isin in logos_due:
                try:
                    logos[instrument_id] = parqet.fetch_logo(http, isin)
                except MarketDataError:
                    failed += 1
        with Session(bind) as db, db.begin():
            checked_at = _utc_now()
            for instrument_id, png in logos.items():
                _store_logo(db, instrument_id, png, checked_at)

    failed += sync_market_series(bind, client=client)

    log_event(
        logger,
        logging.INFO,
        "market_daily_sync_completed",
        instruments=len(tracked),
        resolved=resolved,
        unresolved=unresolved,
        synced=synced,
        logos=sum(png is not None for png in logos.values()),
        failed=failed,
        duration_secs=round((_now() - started).total_seconds(), 1),
    )


@dataclass(frozen=True)
class _Tracked:
    instrument_id: int
    symbol: str | None
    synced_through: date | None
    earliest: date
    latest: date
    first_close: date | None
    held: bool


def _snapshot_dates():
    """Per instrument in holdings snapshots, its first and last snapshot day."""
    snapshot = PortfolioHoldingSnapshot
    return (
        select(
            PortfolioHoldingSnapshotPosition.instrument_id,
            func.min(snapshot.taken_on).label("earliest"),
            func.max(snapshot.taken_on).label("latest"),
        )
        .join(snapshot, snapshot.id == PortfolioHoldingSnapshotPosition.snapshot_id)
        .group_by(PortfolioHoldingSnapshotPosition.instrument_id)
    )


def _benchmark_dates():
    """Per benchmark of users with the portfolio enabled, the earliest first
    booking or holdings snapshot of those users: its history starts there,
    like a booked one's."""
    preference = PortfolioPreference
    started = union_all(
        select(
            PortfolioTransaction.user_id, PortfolioTransaction.occurred_on.label("on")
        ),
        select(
            PortfolioHoldingSnapshot.user_id,
            PortfolioHoldingSnapshot.taken_on.label("on"),
        ),
    ).subquery()
    return (
        select(
            preference.benchmark_instrument_id.label("instrument_id"),
            func.min(started.c.on).label("earliest"),
            func.min(started.c.on).label("latest"),
        )
        .join(started, started.c.user_id == preference.user_id)
        .where(
            preference.portfolio_enabled.is_(True),
            preference.benchmark_instrument_id.is_not(None),
        )
        .group_by(preference.benchmark_instrument_id)
    )


def _tracked_instruments(db: Session) -> list[_Tracked]:
    """Instruments in the ledgers and holdings snapshots of users with the
    portfolio enabled, and their benchmarks, except unresolved ones."""
    tx = PortfolioTransaction
    enabled = PortfolioPreference.portfolio_enabled.is_(True)
    benchmarks = _benchmark_dates().subquery()
    in_snapshots = (
        select(PortfolioHoldingSnapshotPosition.instrument_id)
        .join(
            PortfolioHoldingSnapshot,
            PortfolioHoldingSnapshot.id == PortfolioHoldingSnapshotPosition.snapshot_id,
        )
        .join(
            PortfolioPreference,
            PortfolioPreference.user_id == PortfolioHoldingSnapshot.user_id,
        )
        .where(enabled)
    )
    tracked_ids = union(
        select(tx.instrument_id)
        .join(PortfolioPreference, PortfolioPreference.user_id == tx.user_id)
        .where(enabled, tx.instrument_id.is_not(None)),
        select(benchmarks.c.instrument_id),
        in_snapshots,
    )
    booked = (
        select(
            tx.instrument_id,
            func.min(tx.occurred_on).label("earliest"),
            func.max(tx.occurred_on).label("latest"),
        )
        .where(tx.instrument_id.is_not(None))
        .group_by(tx.instrument_id)
    )
    both = union_all(booked, _benchmark_dates(), _snapshot_dates()).subquery()
    dates = (
        select(
            both.c.instrument_id,
            func.min(both.c.earliest).label("earliest"),
            func.max(both.c.latest).label("latest"),
        )
        .group_by(both.c.instrument_id)
        .subquery()
    )
    first_close = (
        select(PriceDaily.instrument_id, func.min(PriceDaily.trade_date).label("on"))
        .group_by(PriceDaily.instrument_id)
        .subquery()
    )
    # Without lot logic: a position counts as open when a depot's bought minus
    # sold quantity, plus the shares missing from its history (the lowest
    # running quantity below zero), is above zero, or a split is booked. A
    # holdings snapshot settles what came before it, so only later bookings
    # count; the snapshot itself is read below.
    signed = case(
        (tx.kind.in_(("buy", "transfer_in")), tx.quantity_e8),
        (tx.kind.in_(("sell", "transfer_out")), -tx.quantity_e8),
        else_=0,
    )
    moves = (
        select(
            tx.user_id,
            tx.account_id,
            tx.instrument_id,
            tx.kind,
            signed.label("signed"),
            func.sum(signed)
            .over(
                partition_by=(tx.user_id, tx.account_id, tx.instrument_id),
                # Within a day shares come in before they go out.
                order_by=(tx.occurred_on, signed < 0, tx.id),
            )
            .label("running"),
        )
        .join(PortfolioPreference, PortfolioPreference.user_id == tx.user_id)
        .where(
            enabled,
            tx.instrument_id.is_not(None),
            ~select(PortfolioHoldingSnapshot.id)
            .where(
                PortfolioHoldingSnapshot.account_id == tx.account_id,
                PortfolioHoldingSnapshot.taken_on >= tx.occurred_on,
            )
            .exists(),
        )
        .subquery()
    )
    lowest = func.min(moves.c.running)
    held = set(
        db.scalars(
            select(moves.c.instrument_id)
            .group_by(moves.c.user_id, moves.c.account_id, moves.c.instrument_id)
            .having(
                or_(
                    func.sum(moves.c.signed) - case((lowest < 0, lowest), else_=0) > 0,
                    func.sum(case((moves.c.kind == "split", 1), else_=0)) > 0,
                )
            )
        )
    )
    # A benchmark is followed every day, like a held position.
    held.update(db.scalars(select(benchmarks.c.instrument_id)))
    # Safe side: a security in a depot's latest holdings snapshot counts as
    # held; one a newer file left out does not.
    newer = aliased(PortfolioHoldingSnapshot)
    held.update(
        db.scalars(
            in_snapshots.where(
                ~select(newer.id)
                .where(
                    newer.account_id == PortfolioHoldingSnapshot.account_id,
                    or_(
                        newer.taken_on > PortfolioHoldingSnapshot.taken_on,
                        and_(
                            newer.taken_on == PortfolioHoldingSnapshot.taken_on,
                            newer.id > PortfolioHoldingSnapshot.id,
                        ),
                    ),
                )
                .exists()
            )
        )
    )
    rows = db.execute(
        select(
            Instrument.id,
            Instrument.yahoo_symbol,
            Instrument.prices_synced_through,
            dates.c.earliest,
            dates.c.latest,
            first_close.c.on,
        )
        .join(dates, dates.c.instrument_id == Instrument.id)
        .outerjoin(first_close, first_close.c.instrument_id == Instrument.id)
        .where(
            Instrument.id.in_(tracked_ids),
            Instrument.symbol_status.in_(("pending", "resolved")),
        )
        .order_by(Instrument.id)
    ).tuples()
    return [
        _Tracked(
            instrument_id=instrument_id,
            symbol=symbol,
            synced_through=synced_through,
            earliest=earliest,
            latest=latest,
            first_close=first_close_on,
            held=instrument_id in held,
        )
        for instrument_id, symbol, synced_through, earliest, latest, first_close_on in rows
    ]


def _earliest_transaction(db: Session, instrument_id: int) -> date | None:
    """The instrument's earliest booking or holdings snapshot, or as a
    benchmark the earliest first booking or snapshot of the users comparing
    with it."""
    benchmark = _benchmark_dates().subquery()
    snapshots = _snapshot_dates().subquery()
    return min(
        (
            day
            for day in (
                db.scalar(
                    select(func.min(PortfolioTransaction.occurred_on)).where(
                        PortfolioTransaction.instrument_id == instrument_id
                    )
                ),
                db.scalar(
                    select(benchmark.c.earliest).where(
                        benchmark.c.instrument_id == instrument_id
                    )
                ),
                db.scalar(
                    select(snapshots.c.earliest).where(
                        snapshots.c.instrument_id == instrument_id
                    )
                ),
            )
            if day is not None
        ),
        default=None,
    )


def _fetch_history(client: httpx.Client, symbol: str, start: date) -> _History:
    now = _now()
    # Never store a day that is still trading.
    closed_at = (
        _XETRA_CLOSED_AT if symbol.endswith(".DE") else _OTHER_EXCHANGES_CLOSED_AT
    )
    through = now.date() if now.time() >= closed_at else now.date() - timedelta(days=1)
    # Yahoo adjusts earlier closes for every split up to now, so the request
    # runs through today to include the events of today's splits as well.
    chart = yahoo.fetch_daily_chart(client, symbol, start, now.date())
    if chart is None:
        raise MarketDataError(
            translate("Yahoo has no data for {symbol}", symbol=symbol)
        )
    # A listing whose currency changed since validation must not store as EUR.
    if chart.currency != "EUR":
        raise MarketDataError(
            translate(
                "Yahoo quotes {symbol} in {value}, not EUR",
                symbol=symbol,
                value=chart.currency,
            )
        )
    return _History(
        closes={day: close for day, close in chart.closes.items() if day <= through},
        splits=chart.splits,
    )


def _store_history(
    db: Session, instrument: Instrument, symbol: str, history: _History
) -> bool:
    """Store fetched closes; False if the instrument moved off `symbol` meanwhile."""
    if not _claim(db, instrument, Instrument.yahoo_symbol == symbol):
        return False
    # The cursor follows the newest close received, so days a stale response
    # lacks are fetched again.
    newest = max(history.closes, default=None)
    if newest is not None and (
        instrument.prices_synced_through is None
        or newest > instrument.prices_synced_through
    ):
        instrument.prices_synced_through = newest
    insert = (
        postgresql_insert
        if db.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    if history.closes:
        stmt = insert(PriceDaily)
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=[PriceDaily.instrument_id, PriceDaily.trade_date],
                set_={"close_micros": stmt.excluded.close_micros},
                # Rewriting unchanged rows of the overlap would only wear the SD card.
                where=PriceDaily.close_micros != stmt.excluded.close_micros,
            ),
            [
                {
                    "instrument_id": instrument.id,
                    "trade_date": day,
                    "close_micros": close,
                }
                for day, close in sorted(history.closes.items())
            ],
        )
    # Kept: a later sync fetches only recent days and their splits.
    if history.splits:
        stmt = insert(InstrumentSplit)
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=[
                    InstrumentSplit.instrument_id,
                    InstrumentSplit.split_on,
                ],
                set_={
                    "numerator": stmt.excluded.numerator,
                    "denominator": stmt.excluded.denominator,
                },
            ),
            [
                {
                    "instrument_id": instrument.id,
                    "split_on": on,
                    "numerator": ratio.numerator,
                    "denominator": ratio.denominator,
                }
                for on, ratio in (
                    (split.on, Fraction(split.numerator) / Fraction(split.denominator))
                    for split in history.splits
                )
            ],
        )
    return True


# Logos


def fetch_instrument_logo(
    db: Session, instrument: Instrument, *, client: httpx.Client
) -> None:
    """Fetch and store the instrument's logo when one is due. Doesn't commit.

    Logos are decoration: when Parqet can't be reached, the sync job tries
    again later.
    """
    if (
        db.scalar(
            select(Instrument.id).where(
                Instrument.id == instrument.id, _logo_due(_utc_now())
            )
        )
        is None
    ):
        return
    try:
        png = parqet.fetch_logo(client, instrument.isin)
    except MarketDataError as exc:
        log_event(
            logger,
            logging.WARNING,
            "market_logo_fetch_failed",
            isin=instrument.isin,
            reason=str(exc),
        )
        return
    _store_logo(db, instrument.id, png, _utc_now())
    db.expire(instrument)


def _logo_due(now: datetime) -> ColumnElement[bool]:
    """No logo stored, and never asked for one or not for LOGO_RETRY_AFTER."""
    return Instrument.logo_png.is_(None) & or_(
        Instrument.logo_checked_at.is_(None),
        Instrument.logo_checked_at <= now - LOGO_RETRY_AFTER,
    )


def _store_logo(
    db: Session, instrument_id: int, png: bytes | None, checked_at: datetime
) -> None:
    # A logo stored meanwhile stays.
    db.execute(
        update(Instrument)
        .where(Instrument.id == instrument_id, Instrument.logo_png.is_(None))
        .values(logo_png=png, logo_checked_at=checked_at)
    )


def _utc_now() -> datetime:
    return _now().astimezone(timezone.utc).replace(tzinfo=None)


# Intraday cache (plan §6)

# (range, symbol) -> latest series, when it was fetched, and when it was last
# requested.
_intraday: dict[tuple[str, str], yahoo.IntradaySeries] = {}
_intraday_fetched: dict[tuple[str, str], datetime] = {}
_intraday_requested: dict[tuple[str, str], datetime] = {}
_intraday_lock = threading.Lock()


def intraday_quotes(
    symbols: Iterable[str], *, client: httpx.Client | None = None
) -> dict[str, IntradayQuote]:
    """Latest delayed price per symbol, from a cache that Yahoo refreshes every
    15 minutes during Xetra hours.

    Symbols without a known price are missing from the result.
    """
    return {
        symbol: IntradayQuote(
            price_micros=series.points[-1][1],
            price_at=series.points[-1][0],
            previous_close_micros=series.previous_close_micros,
        )
        for symbol, series in _intraday_cached(symbols, "1d", client).items()
    }


def intraday_series(
    symbols: Iterable[str],
    range_: Literal["1d", "5d"],
    *,
    client: httpx.Client | None = None,
) -> dict[str, list[tuple[datetime, int]]]:
    """15-minute (time, price micros) points per symbol for the last 1 or 5
    trading days, cached like intraday_quotes."""
    return {
        symbol: series.points
        for symbol, series in _intraday_cached(symbols, range_, client).items()
    }


def _intraday_cached(
    symbols: Iterable[str],
    range_: Literal["1d", "5d"],
    client: httpx.Client | None,
) -> dict[str, yahoo.IntradaySeries]:
    wanted = list(dict.fromkeys(symbols))
    now = _now()
    in_hours = now.weekday() < 5 and _INTRADAY_START <= now.time() < _INTRADAY_END
    # The end of the latest session that has closed.
    closed_on = now.date()
    if now.time() < _INTRADAY_END:
        closed_on -= timedelta(days=1)
    while closed_on.weekday() >= 5:
        closed_on -= timedelta(days=1)
    last_close = datetime.combine(closed_on, _INTRADAY_END, now.tzinfo)
    # During trading hours an entry is fetched again after the TTL. Outside
    # them prices do not move, so an entry fetched after the latest close
    # stays until the next session; an older one, or a symbol without an
    # entry (such as after a restart), is fetched until a fetch succeeds. A
    # failed or missing symbol keeps its previous entry and waits a full TTL
    # before the next attempt. Due symbols are marked under the lock and
    # fetched outside it: other requests meanwhile get the previous entry.
    with _intraday_lock:
        due = [
            symbol
            for symbol in wanted
            if (requested := _intraday_requested.get((range_, symbol))) is None
            or (
                now - requested >= INTRADAY_TTL
                and (
                    in_hours
                    or (fetched := _intraday_fetched.get((range_, symbol))) is None
                    or fetched < last_close
                )
            )
        ]
        for symbol in due:
            _intraday_requested[(range_, symbol)] = now
    if due and client is not None:
        _refresh_intraday(due, range_, client, now)
    elif due:
        # The worker owns its client, so it may outlive this request.
        refresh = threading.Thread(
            target=_refresh_intraday, args=(due, range_, None, now), daemon=True
        )
        refresh.start()
        refresh.join(_INTRADAY_WAIT_SECS)
    return {
        symbol: series
        for symbol in wanted
        if (series := _intraday.get((range_, symbol))) is not None
    }


def _refresh_intraday(
    symbols: list[str],
    range_: Literal["1d", "5d"],
    client: httpx.Client | None,
    fetched_at: datetime,
) -> None:
    with (
        nullcontext(client)
        if client is not None
        else new_client(timeout=_INTRADAY_TIMEOUT_SECS)
    ) as http:
        for start in range(0, len(symbols), yahoo.SPARK_MAX_SYMBOLS):
            batch = symbols[start : start + yahoo.SPARK_MAX_SYMBOLS]
            try:
                fetched = yahoo.fetch_spark(http, batch, range_)
            except MarketDataError as exc:
                log_event(
                    logger,
                    logging.WARNING,
                    "market_intraday_fetch_failed",
                    range=range_,
                    symbols=len(batch),
                    reason=str(exc),
                )
                continue
            for symbol, series in fetched.items():
                _intraday[(range_, symbol)] = series
                _intraday_fetched[(range_, symbol)] = fetched_at


# Market series without an ISIN: CFD underlyings and their rates to euros


def series_through() -> date:
    """The last day whose close is final: today once the later exchanges have
    closed, else yesterday."""
    now = _now()
    if now.time() >= _OTHER_EXCHANGES_CLOSED_AT:
        return now.date()
    return now.date() - timedelta(days=1)


def series_starts(db: Session) -> dict[str, tuple[date, bool]]:
    """Per symbol the CFDs need, the earliest day they need a close for and
    whether a CFD on it is still open: each underlying, and the rate to euros of
    each underlying's and margin's currency."""
    starts: dict[str, tuple[date, bool]] = {}

    def need(symbol: str, day: date, open_: bool) -> None:
        known = starts.get(symbol)
        starts[symbol] = (
            (min(known[0], day), known[1] or open_) if known else (day, open_)
        )

    enabled = PortfolioPreference.portfolio_enabled.is_(True)
    for opened_on, closed_on, symbol, currency, margin_currency in db.execute(
        select(
            PortfolioCfd.opened_on,
            PortfolioCfd.closed_on,
            MarketSeries.symbol,
            MarketSeries.currency,
            PortfolioCfd.margin_currency,
        )
        .join(MarketSeries, MarketSeries.id == PortfolioCfd.series_id)
        .join(PortfolioPreference, PortfolioPreference.user_id == PortfolioCfd.user_id)
        .where(enabled)
    ).tuples():
        open_ = closed_on is None
        need(symbol, opened_on, open_)
        for each in {currency, margin_currency} - {EURO}:
            need(rate_symbol(each), opened_on, open_)
    return starts


def fetch_series(client: httpx.Client, symbol: str, start: date) -> yahoo.DailyChart:
    """Closes of a series from `start`; raises MarketDataError without any."""
    chart = yahoo.fetch_daily_chart(client, symbol, start, _now().date())
    if chart is None or chart.currency is None:
        raise MarketDataError(
            translate("Yahoo has no data for {symbol}", symbol=symbol)
        )
    return chart


def store_series(
    db: Session, symbol: str, chart: yahoo.DailyChart, through: date
) -> MarketSeries:
    """Store a series' final closes, adding the series when new."""
    series = db.scalar(select(MarketSeries).where(MarketSeries.symbol == symbol))
    if series is None:
        series = MarketSeries(
            symbol=symbol,
            name=(chart.name or "")[:_NAME_MAX] or None,
            currency=chart.currency,
        )
        db.add(series)
        db.flush()
    closes = {day: close for day, close in chart.closes.items() if day <= through}
    if not closes:
        return series
    newest = max(closes)
    if series.synced_through is None or newest > series.synced_through:
        series.synced_through = newest
    insert = (
        postgresql_insert
        if db.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    stmt = insert(MarketSeriesClose)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[MarketSeriesClose.series_id, MarketSeriesClose.trade_date],
            set_={"close_micros": stmt.excluded.close_micros},
            where=MarketSeriesClose.close_micros != stmt.excluded.close_micros,
        ),
        [
            {"series_id": series.id, "trade_date": day, "close_micros": close}
            for day, close in sorted(closes.items())
        ],
    )
    return series


def sync_market_series(bind: Engine, *, client: httpx.Client | None = None) -> int:
    """Fetch new closes of the series the CFDs need, from a week before the
    first day each needs, then only recent days while a CFD on it is open.
    Returns how many fetches failed."""
    through = series_through()
    with Session(bind) as db:
        starts = series_starts(db)
        if not starts:
            return 0
        synced = dict(
            db.execute(
                select(MarketSeries.symbol, MarketSeries.synced_through).where(
                    MarketSeries.symbol.in_(starts)
                )
            )
            .tuples()
            .all()
        )
        first = dict(
            db.execute(
                select(MarketSeries.symbol, func.min(MarketSeriesClose.trade_date))
                .join(MarketSeriesClose, MarketSeriesClose.series_id == MarketSeries.id)
                .where(MarketSeries.symbol.in_(starts))
                .group_by(MarketSeries.symbol)
            )
            .tuples()
            .all()
        )
    charts: dict[str, yahoo.DailyChart] = {}
    failed = 0
    with (
        nullcontext(client)
        if client is not None
        else new_client(pace_secs=SYNC_PACE_SECS)
    ) as http:
        for symbol, (needed, open_) in sorted(starts.items()):
            synced_through = synced.get(symbol)
            first_close = first.get(symbol)
            if synced_through is None or first_close is None or needed < first_close:
                start = history_start(needed)
            elif open_ and synced_through < through:
                start = synced_through - _SYNC_OVERLAP
            else:
                continue
            try:
                charts[symbol] = fetch_series(http, symbol, start)
            except MarketDataError:
                failed += 1
    if charts:
        with Session(bind) as db, db.begin():
            for symbol, chart in charts.items():
                store_series(db, symbol, chart, through)
    return failed
