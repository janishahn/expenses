from datetime import date, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from expenses.core.periods import Period
from expenses.db.models import Category, TransactionType
from expenses.db.session import Base
from expenses.schemas.settings import BalanceAnchorIn
from expenses.schemas.transactions import TransactionIn
from expenses.services.balance_anchors import BalanceAnchorService
from expenses.services.metrics import MetricsService
from expenses.services.transactions import TransactionService


def make_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return SessionLocal()


def test_balance_anchor_is_point_in_time_same_day() -> None:
    session = make_session()

    cat = Category(name="General", type=TransactionType.income, order=0)
    session.add(cat)
    session.commit()
    session.refresh(cat)

    txns = TransactionService(session)
    txns.create(
        TransactionIn(
            date=date(2025, 1, 1),
            occurred_at=datetime(2025, 1, 1, 10, 0),
            type=TransactionType.income,
            amount_cents=5_000,
            category_id=cat.id,
            title="Morning",
        )
    )

    anchors = BalanceAnchorService(session)
    anchors.create(
        BalanceAnchorIn(
            as_of_at=datetime(2025, 1, 1, 12, 0),
            balance_cents=10_000,
            note=None,
        )
    )

    txns.create(
        TransactionIn(
            date=date(2025, 1, 1),
            occurred_at=datetime(2025, 1, 1, 15, 0),
            type=TransactionType.income,
            amount_cents=2_000,
            category_id=cat.id,
            title="Afternoon",
        )
    )

    assert anchors.balance_as_of(datetime(2025, 1, 1, 11, 0)) == 5_000
    assert anchors.balance_as_of(datetime(2025, 1, 1, 12, 0)) == 10_000
    assert anchors.balance_as_of(datetime(2025, 1, 1, 23, 59, 59)) == 12_000

    metrics = MetricsService(session).kpis(
        Period("custom", date(2025, 1, 1), date(2025, 1, 1))
    )
    assert metrics["income"] == 7_000
    assert metrics["expenses"] == 0
    assert metrics["balance"] == 12_000


def test_multiple_anchors_per_day_last_anchor_wins() -> None:
    session = make_session()

    income = Category(name="Income", type=TransactionType.income, order=0)
    expense = Category(name="Expense", type=TransactionType.expense, order=0)
    session.add_all([income, expense])
    session.commit()
    session.refresh(income)
    session.refresh(expense)

    txns = TransactionService(session)
    txns.create(
        TransactionIn(
            date=date(2025, 1, 1),
            occurred_at=datetime(2025, 1, 1, 9, 0),
            type=TransactionType.income,
            amount_cents=3_000,
            category_id=income.id,
            title="Pay",
        )
    )
    txns.create(
        TransactionIn(
            date=date(2025, 1, 1),
            occurred_at=datetime(2025, 1, 1, 9, 30),
            type=TransactionType.expense,
            amount_cents=1_000,
            category_id=expense.id,
            title="Coffee",
        )
    )

    anchors = BalanceAnchorService(session)
    anchors.create(
        BalanceAnchorIn(
            as_of_at=datetime(2025, 1, 1, 12, 0),
            balance_cents=10_000,
            note="Noon reconcile",
        )
    )
    anchors.create(
        BalanceAnchorIn(
            as_of_at=datetime(2025, 1, 1, 18, 0),
            balance_cents=20_000,
            note="Evening reconcile",
        )
    )

    txns.create(
        TransactionIn(
            date=date(2025, 1, 1),
            occurred_at=datetime(2025, 1, 1, 20, 0),
            type=TransactionType.expense,
            amount_cents=500,
            category_id=expense.id,
            title="Snack",
        )
    )

    assert anchors.balance_as_of(datetime(2025, 1, 1, 17, 0)) == 10_000
    assert anchors.balance_as_of(datetime(2025, 1, 1, 19, 0)) == 20_000
    assert anchors.balance_as_of(datetime(2025, 1, 1, 23, 59, 59)) == 19_500
    assert anchors.balances_as_of(
        [
            datetime(2025, 1, 1, 20, 0),
            datetime(2025, 1, 1, 9, 0),
            datetime(2025, 1, 1, 12, 0),
            datetime(2025, 1, 1, 9, 30),
            datetime(1969, 12, 31),
            datetime(2025, 1, 1, 20, 0),
        ]
    ) == [19_500, 3_000, 10_000, 2_000, 0, 19_500]

    metrics = MetricsService(session).kpis(
        Period("custom", date(2025, 1, 1), date(2025, 1, 1))
    )
    assert metrics["income"] == 3_000
    assert metrics["expenses"] == 1_500
    assert metrics["balance"] == 19_500


def test_settings_balance_anchor_time_is_timezone_aware(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    response = api_client.post(
        "/api/settings/balance-anchors",
        headers=csrf_headers,
        json={"as_of_at": "2026-01-01T10:00:00", "balance_cents": 12_345},
    )
    assert response.status_code == 200

    response = api_client.get("/api/settings")
    assert response.status_code == 200
    parsed = datetime.fromisoformat(response.json()["balance_anchors"][0]["as_of_at"])
    assert parsed.utcoffset() is not None
    assert parsed.replace(tzinfo=None) == datetime(2026, 1, 1, 10, 0)


def test_settings_balance_anchor_rejects_out_of_range_values(
    api_client: TestClient, csrf_headers: dict[str, str]
) -> None:
    def create(as_of_at: str, balance_cents: int):
        return api_client.post(
            "/api/settings/balance-anchors",
            headers=csrf_headers,
            json={"as_of_at": as_of_at, "balance_cents": balance_cents},
        )

    assert create("2026-01-01T10:00:00", 10**19).status_code == 422
    assert create("2026-01-01T10:00:00", -(10**19)).status_code == 422
    assert create("9999-12-31T10:00:00", 100).status_code == 422
    assert create("2026-01-01T10:00:00", -1_000_000_000_000).status_code == 200
