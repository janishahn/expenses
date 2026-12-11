import runpy
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import expenses.cli.mock_db as mock_db
from expenses.auth.security import verify_password
from expenses.cli.mock_db import _seed
from expenses.core.config import get_settings
from expenses.db.models import (
    Instrument,
    InstrumentSplit,
    PriceDaily,
    Transaction,
    User,
)
from expenses.db.session import Base
from expenses.services import market_data
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.bank_reconciliation import BankReconciliationService
from expenses.services.durable_purchases import DurablePurchaseService
from expenses.services.portfolio import analytics
from expenses.services.portfolio.valuation import PriceBook


@contextmanager
def seeded_session(tmp_path: Path, monkeypatch) -> Iterator[Session]:
    monkeypatch.setenv("EXPENSES_ENV", "test")
    monkeypatch.setenv("EXPENSES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSES_RECEIPTS_DIR", str(tmp_path / "receipts"))
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    session = session_local()
    try:
        _seed(session)
        yield session
    finally:
        session.close()
        get_settings.cache_clear()


def test_mock_db_seed_has_active_amortized_and_ended_durable_purchases(
    tmp_path, monkeypatch
) -> None:
    with seeded_session(tmp_path, monkeypatch) as session:
        durable_items = DurablePurchaseService(session).list_computed()

    assert len(durable_items) == 3

    by_title = {str(item["title"]): item for item in durable_items}
    assert by_title["MacBook Pro 14"]["fully_amortized"] is False
    assert by_title["Ergonomic office chair"]["fully_amortized"] is True
    assert by_title["Ergonomic office chair"]["ended_on"] is None
    assert by_title["Espresso machine"]["ended_on"] is not None


def test_mock_db_seed_creates_test_account_for_local_login(
    tmp_path, monkeypatch
) -> None:
    with seeded_session(tmp_path, monkeypatch) as session:
        user = session.query(User).filter(User.username == "test").one()

    assert user.id == 1
    assert user.is_admin is True
    assert verify_password("test", user.password_hash)


def test_mock_db_seed_balance_anchor_predates_all_transactions(
    tmp_path, monkeypatch
) -> None:
    with seeded_session(tmp_path, monkeypatch) as session:
        anchors = BalanceAnchorService(session).list_all()
        earliest_transaction = (
            session.query(Transaction)
            .order_by(Transaction.occurred_at.asc(), Transaction.id.asc())
            .first()
        )

    assert len(anchors) == 1
    assert earliest_transaction is not None
    assert anchors[0].as_of_at < earliest_transaction.occurred_at


def test_mock_db_seed_does_not_create_future_transactions(
    tmp_path, monkeypatch
) -> None:
    today = mock_db.date(2026, 5, 18)
    monkeypatch.setattr("expenses.core.clock.local_today", lambda: today)

    with seeded_session(tmp_path, monkeypatch) as session:
        future_transaction = (
            session.query(Transaction)
            .filter(Transaction.date > today)
            .order_by(Transaction.date.asc(), Transaction.id.asc())
            .first()
        )

    assert future_transaction is None


def test_mock_db_seed_leaves_later_current_month_schedule_unposted(
    tmp_path, monkeypatch
) -> None:
    today = mock_db.date(2026, 12, 1)
    monkeypatch.setattr("expenses.core.clock.local_today", lambda: today)

    with seeded_session(tmp_path, monkeypatch) as session:
        titles_today = {
            title
            for (title,) in session.query(Transaction.title).filter(
                Transaction.date == today, Transaction.deleted_at.is_(None)
            )
        }

    # Rent is scheduled for the 2nd and the farmers market for the 27th.
    assert "Salary transfer - ACME GmbH" in titles_today
    assert "Rent - Sonnenallee apartment" not in titles_today
    assert "Farmers market" not in titles_today


def test_mock_db_seed_counts_only_reconcile_rows_it_lists(
    tmp_path, monkeypatch
) -> None:
    with seeded_session(tmp_path, monkeypatch) as session:
        open_rows = BankReconciliationService(session, user_id=1).list_rows(
            view="open", outcome=None, account=None, page=1, limit=50
        )

    # The To review count and its three bands come from the same rows.
    assert open_rows["total"] == len(open_rows["items"]) > 0
    assert {row["status"] for row in open_rows["items"]} <= {
        "suggested",
        "ambiguous",
        "missing",
    }


def test_mock_db_seed_portfolio_matches_the_offline_market(
    tmp_path, monkeypatch
) -> None:
    today = mock_db.date(2026, 12, 3)
    monkeypatch.setattr("expenses.core.clock.local_today", lambda: today)
    # After Xetra's close, so the sync asks for today's close as well.
    monkeypatch.setattr(
        market_data,
        "_now",
        lambda: datetime.combine(today, time(20), ZoneInfo("Europe/Berlin")),
    )
    hook = runpy.run_path(str(Path(__file__).parent / "e2e_market_provider.py"))

    with seeded_session(tmp_path, monkeypatch) as session:

        def stored() -> tuple[list, list, list]:
            prices = select(PriceDaily.instrument_id, PriceDaily.trade_date)
            instruments = select(
                Instrument.isin,
                Instrument.symbol_status,
                Instrument.prices_synced_through,
                Instrument.has_logo,
            )
            return (
                session.execute(
                    prices.add_columns(PriceDaily.close_micros).order_by(
                        PriceDaily.instrument_id, PriceDaily.trade_date
                    )
                ).all(),
                session.execute(instruments.order_by(Instrument.isin)).all(),
                session.execute(
                    select(
                        InstrumentSplit.instrument_id,
                        InstrumentSplit.split_on,
                        InstrumentSplit.numerator,
                        InstrumentSplit.denominator,
                    ).order_by(InstrumentSplit.instrument_id)
                ).all(),
            )

        seeded = stored()
        # Fetch every close, split and the logo again, as for a new instrument.
        session.execute(delete(PriceDaily))
        session.execute(delete(InstrumentSplit))
        session.execute(update(Instrument).values(prices_synced_through=None))
        logo = next(s for s in mock_db.DEMO_SECURITIES if s.logo)
        session.execute(
            update(Instrument)
            .where(Instrument.isin == logo.isin)
            .values(logo_png=None, logo_checked_at=None)
        )
        session.commit()
        statuses: list[int] = []
        with hook["client"]() as client:
            client.event_hooks["response"].append(
                lambda response: statuses.append(response.status_code)
            )
            market_data.run_market_daily_sync(session.get_bind(), client=client)
        # The fake knows every seeded listing and serves what the seed stores.
        assert statuses
        assert set(statuses) == {200}
        session.expire_all()
        assert stored() == seeded

        ledger = analytics.load_ledger(session, 1)
        held = analytics.holdings(
            ledger, PriceBook.load(session, 1, ledger.instrument_ids), today
        )

    stale = next(s for s in mock_db.DEMO_SECURITIES if s.stale)
    assert [h.instrument.isin for h in held.holdings if h.price.stale] == [stale.isin]
    assert [u.instrument.isin for u in held.unpriced] == [mock_db.DEMO_UNPRICED_ISIN]
    assert all(h.pending_split is None for h in held.holdings)
