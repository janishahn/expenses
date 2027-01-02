import asyncio
import json
import tempfile
import threading
from dataclasses import replace
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelMessagesTypeAdapter,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import DeltaThinkingPart, DeltaToolCall, FunctionModel
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import expenses.app as app_main
from expenses.ai import assistant, assistant_tools
from expenses.ai import service as ai_service
from expenses.ai.assistant import (
    ITEMS,
    AssistantConflictError,
    AssistantModel,
    AssistantNotFoundError,
    AssistantService,
    stream_turn,
)
from expenses.ai.assistant_actions import (
    ActionConflict,
    BudgetRequest,
    BudgetScope,
    CategoryName,
    InvalidProposal,
    NewCategory,
    NewTransaction,
    TransactionEdit,
    apply_action,
    propose_allocate,
    propose_archive,
    propose_budgets,
    propose_create,
    propose_create_categories,
    propose_edit,
    propose_end_recurring,
    propose_remove_budgets,
    propose_rename_categories,
    propose_trash,
    propose_undo,
)
from expenses.ai.assistant_tools import AssistantReader
from expenses.ai.client import LLMOutputError
from expenses.ai.schemas import ChatTitleOutput
from expenses.api import assistant_routes
from expenses.api.common import get_db
from expenses.core.config import get_settings
from expenses.core.localization import language
from expenses.db.models import (
    AIFeatureSetting,
    AssistantAction,
    AssistantChat,
    AssistantTurn,
    BudgetFrequency,
    BudgetOverride,
    Category,
    IntervalUnit,
    LLMJob,
    MonthlyRollup,
    ReceiptAttachment,
    ReceiptItem,
    ReimbursementAllocation,
    RuleMatchType,
    Tag,
    Transaction,
    TransactionType,
    User,
)
from expenses.db.session import Base, _enable_sqlite_pragmas
from expenses.schemas.budgets import (
    BudgetOverrideIn,
    BudgetTemplateApplyFromIn,
    BudgetTemplateIn,
)
from expenses.schemas.categories import CategoryIn
from expenses.schemas.recurring import RecurringRuleIn
from expenses.schemas.rules import RuleIn
from expenses.schemas.transactions import TransactionIn
from expenses.services.budgets import BudgetService
from expenses.services.categories import CategoryService
from expenses.services.recurring_rules import RecurringRuleService
from expenses.services.reimbursements import ReimbursementService
from expenses.services.rules import RuleService
from expenses.services.transactions import TransactionService


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _configure_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXPENSES_AI_BACKENDS", "local")
    monkeypatch.setenv("EXPENSES_AI_LOCAL_KIND", "openai-compatible")
    monkeypatch.setenv("EXPENSES_AI_LOCAL_BASE_URL", "http://llm.local/v1")
    get_settings.cache_clear()


def _enable_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_backend(monkeypatch)
    monkeypatch.setattr(assistant_routes, "reads_images", lambda backend, model: None)
    sessions = app_main.app.dependency_overrides[get_db]()
    session = next(sessions)
    session.add(
        AIFeatureSetting(
            feature="spending_chat",
            enabled=True,
            backend="local",
            model="local-model",
            thinking="auto",
        )
    )
    session.commit()
    sessions.close()


def make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", _enable_sqlite_pragmas)
    Base.metadata.create_all(engine)
    return Session(engine)


def _create_txn(
    service: TransactionService,
    *,
    title: str,
    amount_cents: int,
    txn_date: date,
    category_id: int,
    txn_type: TransactionType = TransactionType.expense,
    tags: list[str] | None = None,
    is_reimbursement: bool | None = None,
):
    return service.create(
        TransactionIn(
            date=txn_date,
            occurred_at=datetime.combine(txn_date, datetime.min.time()),
            type=txn_type,
            is_reimbursement=is_reimbursement,
            amount_cents=amount_cents,
            category_id=category_id,
            title=title,
            tags=tags or [],
        )
    )


def _seed_spending_fixture(session: Session) -> dict[str, int]:
    category_service = CategoryService(session, user_id=1)
    groceries = category_service.create(
        CategoryIn(name="Groceries", type=TransactionType.expense, order=0)
    )
    leisure = category_service.create(
        CategoryIn(name="Free time", type=TransactionType.expense, order=1)
    )
    salary = category_service.create(
        CategoryIn(name="Salary", type=TransactionType.income, order=0)
    )
    transaction_service = TransactionService(session, user_id=1)
    _create_txn(
        transaction_service,
        title="Weekly supermarket",
        amount_cents=9_000,
        txn_date=date(2026, 6, 2),
        category_id=groceries.id,
        tags=["Food"],
    )
    _create_txn(
        transaction_service,
        title="Big grocery run",
        amount_cents=22_000,
        txn_date=date(2026, 6, 8),
        category_id=groceries.id,
        tags=["Food"],
    )
    concert = _create_txn(
        transaction_service,
        title="Concert weekend",
        amount_cents=30_000,
        txn_date=date(2026, 6, 15),
        category_id=leisure.id,
        tags=["Fun"],
    )
    reimbursement = _create_txn(
        transaction_service,
        title="Friend paid back ticket",
        amount_cents=12_000,
        txn_date=date(2026, 6, 18),
        category_id=salary.id,
        txn_type=TransactionType.income,
        is_reimbursement=True,
    )
    ReimbursementService(session, user_id=1).upsert_allocation(
        reimbursement.id, concert.id, 12_000
    )
    _create_txn(
        transaction_service,
        title="May groceries",
        amount_cents=24_000,
        txn_date=date(2026, 5, 9),
        category_id=groceries.id,
    )
    BudgetService(session, user_id=1).upsert_template(
        BudgetTemplateIn(
            frequency=BudgetFrequency.monthly,
            category_id=groceries.id,
            amount_cents=35_000,
            starts_on=date(2026, 1, 1),
        )
    )
    BudgetService(session, user_id=1).upsert_template(
        BudgetTemplateIn(
            frequency=BudgetFrequency.monthly,
            category_id=leisure.id,
            amount_cents=12_000,
            starts_on=date(2026, 1, 1),
        )
    )
    return {
        "groceries_id": groceries.id,
        "leisure_id": leisure.id,
        "concert_id": concert.id,
        "reimbursement_id": reimbursement.id,
    }


def _reader(session: Session, today: date = date(2026, 6, 27)) -> AssistantReader:
    return AssistantReader(
        session,
        user_id=1,
        now=datetime.combine(today, datetime.min.time()),
        client="web",
    )


def test_sql_query_reads_only_the_users_rows_with_net_amounts() -> None:
    with make_session() as session:
        ids = _seed_spending_fixture(session)
        other = CategoryService(session, user_id=2).create(
            CategoryIn(name="Groceries", type=TransactionType.expense, order=0)
        )
        _create_txn(
            TransactionService(session, user_id=2),
            title="Someone else's groceries",
            amount_cents=99_900,
            txn_date=date(2026, 6, 3),
            category_id=other.id,
        )
        TransactionService(session, user_id=1).soft_delete(
            _create_txn(
                TransactionService(session, user_id=1),
                title="Deleted dinner",
                amount_cents=5_000,
                txn_date=date(2026, 6, 4),
                category_id=ids["leisure_id"],
            ).id
        )
        reader = _reader(session)

        by_category = reader.sql_query(
            sql="select category, sum(net_cents) from transactions "
            "where kind = 'expense' and date like '2026-06%' "
            "group by category order by 2 desc"
        )
        assert by_category == {
            "ok": True,
            "columns": ["category", "sum(net_cents)"],
            "rows": [["Groceries", 31_000], ["Free time", 18_000]],
        }
        concert = reader.sql_query(
            sql="select amount_cents, reimbursed_cents, net_cents from transactions "
            f"where id = {ids['concert_id']}"
        )
        assert concert == {
            "ok": True,
            "columns": [
                "amount_cents",
                "amount",
                "reimbursed_cents",
                "reimbursed",
                "net_cents",
                "net",
            ],
            "rows": [[30_000, "300,00", 12_000, "120,00", 18_000, "180,00"]],
        }
        assert reader.sql_query(
            sql="select 123456 as total_cents, -5 as change_cents, 'x' as odd_cents"
        )["rows"] == [[123_456, "1 234,56", -5, "−0,05", "x", None]]
        fuzzy = reader.sql_query(
            sql="select title from transactions where fuzzy(title, 'grocerry run')"
        )
        assert fuzzy["rows"] == [["Big grocery run"]]
        assert reader.sql_query(sql="select title, kind from trash")["rows"] == [
            ["Deleted dinner", "expense"]
        ]
        assert reader.sql_query(
            sql="with transactions as (select * from main.transactions) "
            "select count(*) from transactions"
        )["rows"] == [[5]]


def test_sql_query_reads_receipt_items_in_euro_with_their_transaction() -> None:
    with make_session() as session:
        ids = _seed_spending_fixture(session)
        service = TransactionService(session, user_id=1)
        market = _create_txn(
            service,
            title="Rewe",
            amount_cents=618,
            txn_date=date(2026, 6, 5),
            category_id=ids["groceries_id"],
        )
        abroad = _create_txn(
            service,
            title="Whole Foods",
            amount_cents=900,
            txn_date=date(2026, 6, 6),
            category_id=ids["groceries_id"],
        )
        abroad.source_currency_code = "USD"
        abroad.source_amount_cents = 1000
        trashed = _create_txn(
            service,
            title="Edeka",
            amount_cents=299,
            txn_date=date(2026, 6, 7),
            category_id=ids["groceries_id"],
        )
        for txn, lines in (
            (market, [("Eier", "item", 299), ("Rabatt", "discount", -50)]),
            (abroad, [("Eggs", "item", 1000)]),
            (trashed, [("Eier", "item", 299)]),
        ):
            attachment = ReceiptAttachment(
                user_id=1,
                transaction_id=txn.id,
                storage_key=f"txn_{txn.id}/receipt.jpg",
                original_filename="receipt.jpg",
                mime_type="image/jpeg",
                size_bytes=1,
                sha256_hex="0" * 64,
                items_status="read",
            )
            for position, (product, kind, cents) in enumerate(lines):
                attachment.items.append(
                    ReceiptItem(
                        user_id=1,
                        position=position,
                        label=product.upper(),
                        product=product,
                        kind=kind,
                        amount_cents=cents,
                    )
                )
            session.add(attachment)
        session.commit()
        service.soft_delete(trashed.id)

        result = _reader(session).sql_query(
            sql="select store, date, product, kind, amount_cents from receipt_items "
            "order by date, position"
        )

    assert result["rows"] == [
        ["Rewe", "2026-06-05", "Eier", "item", 299, "2,99"],
        ["Rewe", "2026-06-05", "Rabatt", "discount", -50, "−0,50"],
        ["Whole Foods", "2026-06-06", "Eggs", "item", 900, "9,00"],
    ]


def test_sql_query_refuses_writes_and_runaway_queries_then_deletes_its_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with make_session() as session:
        _seed_spending_fixture(session)
        reader = _reader(session)

        assert reader.sql_query(sql="delete from transactions") == {
            "ok": False,
            "status": "invalid_sql",
            "message": "Only a SELECT can run; it can't change data or settings.",
        }
        assert reader.sql_query(sql="attach ':memory:' as other")["ok"] is False
        assert reader.sql_query(sql="select * from users")["message"] == (
            "no such table: users"
        )
        assert reader.sql_query(sql="select 1; select 2")["ok"] is False
        many = reader.sql_query(
            sql="with recursive n(i) as (select 1 union all select i + 1 from n "
            "where i < 150) select i from n"
        )
        assert (len(many["rows"]), many["more"]) == (100, True)
        wide = reader.sql_query(
            sql="with recursive n(i) as (select 1 union all select i + 1 from n "
            "where i < 150) select printf('%.*c', 90000, 'x') as a, "
            "printf('%.*c', 90000, 'x') as b from n"
        )
        assert wide["more"] is True
        assert len(wide["rows"]) < 10
        assert "too large" in wide["message"]
        assert reader.sql_query(
            sql="select " + ", ".join(f"{i} as c{i}" for i in range(200))
        )["status"] == ("invalid_sql")

        monkeypatch.setattr(assistant_tools, "SQL_SECONDS", 0.05)
        endless = reader.sql_query(
            sql="with recursive n(i) as (select 1 union all select i + 1 from n) "
            "select count(*) from n"
        )
        assert endless["status"] == "invalid_sql"
        assert endless["message"].startswith("The query ran longer than")
        assert reader.sql_query(sql="select count(*) from tags")["rows"] == [[2]]

        assert len(list(tmp_path.iterdir())) == 1
        reader.close()
        assert list(tmp_path.iterdir()) == []


def test_reader_reports_budgets_balance_and_reference() -> None:
    with make_session() as session:
        ids = _seed_spending_fixture(session)
        reader = _reader(session)

        budgets = {
            row["scope_category_id"]: row
            for row in reader.get_budgets(year=2026, month=6)["budgets"]
        }
        assert budgets[ids["groceries_id"]]["remaining_cents"] == 4_000
        assert budgets[ids["leisure_id"]]["remaining_cents"] == -6_000
        assert budgets[ids["leisure_id"]]["remaining"] == "−60,00"

        history = reader.get_balance(months_back=2, months_ahead=0)
        assert [row["month"] for row in history["history"]] == ["2026-05", "2026-06"]
        assert "forecast" not in history
        forecast = reader.get_balance(months_back=0, months_ahead=3)
        assert len(forecast["forecast"]["months"]) == 3
        assert "history" not in forecast

        reference = assistant_tools.reference_block(reader.reference())
        assert "Today is Saturday, 2026-06-27." in reference
        assert "The user is in the web app." in reference
        assert f"- {ids['groceries_id']}: Groceries, expense" in reference
        assert ": Food" in reference


def _session_factory(path: Path | None = None):
    engine = (
        create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
        if path
        else create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    )
    event.listen(engine, "connect", _enable_sqlite_pragmas)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        session.commit()
    return factory


def _test_model(stream_function) -> AssistantModel:
    return AssistantModel(
        model=FunctionModel(stream_function=stream_function, model_name="test-model"),
        settings={},
        backend="test",
        llm_provider="test",
    )


def _after_tool(messages: list[ModelMessage]) -> bool:
    return any(isinstance(part, ToolReturnPart) for part in messages[-1].parts)


def _prompts(messages: list[ModelMessage]) -> str:
    return "\n".join(
        part.content
        for message in messages
        for part in message.parts
        if isinstance(part, UserPromptPart) and isinstance(part.content, str)
    )


def _apply(items: dict[str, dict], row: dict) -> None:
    if row["type"] == "item":
        items[row["item"]["id"]] = row["item"]
    elif row["type"] == "delta":
        items[row["id"]]["text"] += row["text"]


async def _collect(
    factory, stream_function, text: str, *, chat_id: str | None = None
) -> list[dict]:
    with factory() as session:
        service = AssistantService(session, user_id=1)
        turn = service.new_turn(chat_id=chat_id, text=text)
    return [
        json.loads(line)
        async for line in stream_turn(
            turn,
            model=_test_model(stream_function),
            session_factory=factory,
            client="web",
        )
    ]


def _final_items(events: list[dict]) -> list[dict]:
    items: dict[str, dict] = {}
    for row in events:
        _apply(items, row)
    return list(items.values())


def test_assistant_route_streams_and_saves_a_turn(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    answer = "Nothing matched in June.\n\n- No transactions"
    heard: list[dict] = []

    async def stream(messages, info):
        if returns := _tool_returns(messages):
            heard.append(returns[-1].content)
        else:
            assert "The user is in the web app." in _prompts(messages)
            yield {0: DeltaThinkingPart(content="Look up June.")}
            yield "Checking June."
            yield _call(
                "sql_query",
                {
                    "label": "June spending",
                    "sql": "select count(*) from transactions "
                    "where date like '2026-06%'",
                },
                "call-1",
            )
            return
        yield answer[:10]
        yield answer[10:]

    sessions = app_main.app.dependency_overrides[get_db]
    db_engine = next(sessions()).get_bind()
    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: _test_model(stream)
    )
    app_main.app.dependency_overrides[assistant_routes.get_stream_session_factory] = (
        lambda: factory
    )
    with api_client.stream(
        "POST",
        "/api/assistant/messages/stream",
        headers=csrf_headers,
        data={"message": "What did I spend most on?"},
    ) as response:
        assert response.status_code == 200
        assert response.headers.get("content-encoding") == "identity"
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]

    assert events[-1] == {"type": "end", "status": "completed"}
    items = _final_items(events)
    assert [(item["kind"], item["state"]) for item in items] == [
        ("thinking", "done"),
        ("note", "done"),
        ("tool", "done"),
        ("text", "done"),
    ]
    assert items[2]["label"] == "June spending"
    assert items[3]["text"] == answer
    assert heard == [{"ok": True, "columns": ["count(*)"], "rows": [[0]]}]

    chat_url = f"/api/assistant/chats/{events[0]['chat_id']}"
    chat = api_client.get(chat_url).json()
    [turn] = chat["turns"]
    assert turn["status"] == "completed"
    assert turn["items"] == items
    assert chat["running"] is None
    assert api_client.get(f"{chat_url}/stream").status_code == 204
    assert api_client.post(f"{chat_url}/stop", headers=csrf_headers).status_code == 204

    with factory() as session:
        job = session.scalars(select(LLMJob)).one()
    assert (
        job.feature,
        job.status,
        job.usage_tool_call_count,
        job.backend,
        job.chat_id,
    ) == ("spending_chat", "completed", 1, "test", events[0]["chat_id"])
    assert "What did I spend most on?" not in (job.input_json or "")


def _png() -> bytes:
    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (8, 4), "red").save(out, format="PNG")
    return out.getvalue()


def _image_counts(messages: list[ModelMessage]) -> list[int]:
    return [
        sum(isinstance(content, BinaryContent) for content in part.content)
        for message in messages
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
    ]


def test_assistant_keeps_images_for_retries_and_later_turns(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    seen: list[list[int]] = []

    async def stream(messages, info):
        seen.append(_image_counts(messages))
        yield "A receipt."

    sessions = app_main.app.dependency_overrides[get_db]
    db_engine = next(sessions()).get_bind()
    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: _test_model(stream)
    )
    app_main.app.dependency_overrides[assistant_routes.get_stream_session_factory] = (
        lambda: factory
    )

    def run(path: str, **request) -> list[dict]:
        with api_client.stream(
            "POST", path, headers=csrf_headers, **request
        ) as response:
            assert response.status_code == 200
            return [json.loads(line) for line in response.iter_lines() if line.strip()]

    images = [("images", (f"{name}.png", _png(), "image/png")) for name in "ab"]
    events = run(
        "/api/assistant/messages/stream",
        data={"message": "What is this?"},
        files=images,
    )
    chat_id = events[0]["chat_id"]
    sent = api_client.get(f"/api/assistant/chats/{chat_id}").json()["turns"][0]
    run(f"/api/assistant/chats/{chat_id}/retry/stream")
    run(
        "/api/assistant/messages/stream",
        data={"chat_id": chat_id, "message": "And the total?"},
    )

    assert seen == [[2], [2], [2]]
    first, second = api_client.get(f"/api/assistant/chats/{chat_id}").json()["turns"]
    assert first["images"] == sent["images"]
    assert len(first["images"]) == 2
    assert second["images"] == []
    image_path = f"/api/assistant/images/{first['images'][0]}"
    image = api_client.get(image_path)
    assert image.headers["content-type"] == "image/jpeg"
    assert image.content.startswith(b"\xff\xd8")
    with factory() as session:
        session.add(User(id=2, username="other", password_hash="unused"))
        session.flush()
        session.query(AssistantChat).update({AssistantChat.user_id: 2})
        session.commit()
    assert api_client.get(image_path).status_code == 404
    with factory() as session:
        session.query(AssistantChat).update({AssistantChat.user_id: 1})
        session.commit()
    with factory() as session:
        stored = session.scalars(select(AssistantTurn.messages_json)).all()
    assert not any("image/jpeg" in messages for messages in stored)

    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: replace(_test_model(stream), reads_images=False)
    )
    with factory() as session:
        session.query(AssistantTurn).filter(AssistantTurn.seq == 2).delete()
        session.commit()
    refused = api_client.post(
        f"/api/assistant/chats/{chat_id}/retry/stream", headers=csrf_headers
    )
    assert refused.status_code == 400
    api_client.delete(f"/api/assistant/chats/{chat_id}", headers=csrf_headers)
    assert api_client.get(image_path).status_code == 404


def test_assistant_history_skips_images_of_failed_turns(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    seen: list[list[int]] = []

    async def stream(messages, info):
        seen.append(_image_counts(messages))
        if seen[-1][-1:] == [4]:
            raise ModelHTTPError(status_code=500, model_name="test-model")
        yield "A receipt."

    sessions = app_main.app.dependency_overrides[get_db]
    db_engine = next(sessions()).get_bind()
    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: _test_model(stream)
    )
    app_main.app.dependency_overrides[assistant_routes.get_stream_session_factory] = (
        lambda: sessionmaker(bind=db_engine, expire_on_commit=False)
    )

    def ask(chat_id: str | None, count: int) -> str:
        with api_client.stream(
            "POST",
            "/api/assistant/messages/stream",
            headers=csrf_headers,
            data={
                "message": "What is this?",
                **({"chat_id": chat_id} if chat_id else {}),
            },
            files=[("images", (f"{n}.png", _png(), "image/png")) for n in range(count)],
        ) as response:
            lines = [json.loads(line) for line in response.iter_lines() if line.strip()]
        return lines[0]["chat_id"]

    chat_id = ask(None, 1)
    ask(chat_id, 4)
    ask(chat_id, 4)
    ask(chat_id, 0)

    assert seen[-1] == [1]


def test_assistant_reports_a_model_that_doesnt_accept_images(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    assert api_client.get("/api/assistant/capabilities").json() == {"images": True}
    monkeypatch.setattr(assistant_routes, "reads_images", lambda backend, model: False)
    assert api_client.get("/api/assistant/capabilities").json() == {"images": False}

    error = ModelHTTPError(
        status_code=400,
        model_name="test-model",
        body={"error": {"message": "This model does not support image input."}},
    )

    async def stream(messages, info):
        raise error
        yield

    sessions = app_main.app.dependency_overrides[get_db]
    db_engine = next(sessions()).get_bind()
    app_main.app.dependency_overrides[assistant_routes.get_stream_session_factory] = (
        lambda: sessionmaker(bind=db_engine, expire_on_commit=False)
    )
    question = {
        "data": {"message": "What is this?"},
        "files": [("images", ("a.png", _png(), "image/png"))],
    }
    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: replace(_test_model(stream), reads_images=False)
    )
    refused = api_client.post(
        "/api/assistant/messages/stream", headers=csrf_headers, **question
    )
    assert refused.status_code == 400
    assert refused.json()["detail"] == "The Assistant's model doesn't accept images."

    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: _test_model(stream)
    )
    with api_client.stream(
        "POST", "/api/assistant/messages/stream", headers=csrf_headers, **question
    ) as response:
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]
    assert events[-1] == {
        "type": "end",
        "status": "failed",
        "message": "The Assistant's model doesn't accept images. "
        "Send the question without them.",
    }
    error = ModelHTTPError(status_code=402, model_name="test-model", body="No credits")
    with api_client.stream(
        "POST", "/api/assistant/messages/stream", headers=csrf_headers, **question
    ) as response:
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]
    assert (
        events[-1]["message"] == "The Assistant couldn't finish this answer. Try again."
    )


def test_assistant_allows_mobile_bearer_without_csrf(
    anonymous_api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = anonymous_api_client.post(
        "/api/mobile/auth/setup",
        json={
            "username": "bootstrap",
            "password": "pw-12345",
            "device_id": "iphone-1",
            "device_name": "Test iPhone",
        },
    )
    assert setup.status_code == 200
    token = setup.json()["token"]
    _enable_chat(monkeypatch)
    anonymous_api_client.cookies.clear()

    async def stream(messages, info):
        assert "The user is in the iOS app." in _prompts(messages)
        yield "Net spending is down."

    sessions = app_main.app.dependency_overrides[get_db]
    db_engine = next(sessions()).get_bind()
    app_main.app.dependency_overrides[assistant_routes.get_assistant_model] = (
        lambda: _test_model(stream)
    )
    app_main.app.dependency_overrides[assistant_routes.get_stream_session_factory] = (
        lambda: sessionmaker(bind=db_engine, expire_on_commit=False)
    )
    with anonymous_api_client.stream(
        "POST",
        "/api/assistant/messages/stream",
        headers={"Authorization": f"Bearer {token}"},
        data={"message": "How does my spending look?"},
    ) as response:
        assert response.status_code == 200
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]

    assert events[-1] == {"type": "end", "status": "completed"}
    assert _final_items(events)[0]["text"] == "Net spending is down."


def test_assistant_chats_belong_to_their_user(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    now = datetime(2026, 6, 1, 12, 0)
    db_session.add(User(id=2, username="other", password_hash="unused"))
    db_session.flush()
    db_session.add_all(
        [
            AssistantChat(
                id="a" * 32, user_id=1, title="Mine", created_at=now, updated_at=now
            ),
            AssistantChat(
                id="b" * 32, user_id=2, title="Theirs", created_at=now, updated_at=now
            ),
        ]
    )
    db_session.commit()

    assert [
        chat["title"] for chat in api_client.get("/api/assistant/chats").json()
    ] == ["Mine"]
    assert api_client.get(f"/api/assistant/chats/{'b' * 32}").status_code == 404
    other = api_client.post(
        "/api/assistant/messages/stream",
        headers=csrf_headers,
        data={"chat_id": "b" * 32, "message": "Hi"},
    )
    assert other.status_code == 404
    assert (
        api_client.delete(
            f"/api/assistant/chats/{'b' * 32}", headers=csrf_headers
        ).status_code
        == 404
    )
    assert (
        api_client.delete(
            f"/api/assistant/chats/{'a' * 32}", headers=csrf_headers
        ).status_code
        == 204
    )
    assert api_client.get("/api/assistant/chats").json() == []


def test_assistant_keeps_chats_for_the_chosen_days(
    api_client: TestClient,
    csrf_headers: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_chat(monkeypatch)
    assert api_client.get("/api/assistant/settings").json() == {"chat_days": 14}
    odd = api_client.put(
        "/api/assistant/settings", headers=csrf_headers, json={"chat_days": 10}
    )
    assert odd.status_code == 422
    saved = api_client.put(
        "/api/assistant/settings", headers=csrf_headers, json={"chat_days": 7}
    )
    assert saved.json() == {"chat_days": 7}

    now = datetime(2026, 6, 30, 4, 20)
    db_session.add(User(id=2, username="other", password_hash="unused"))
    db_session.flush()
    for name, user_id, age, last_message_age in [
        ("a", 1, 3, 3),
        ("b", 1, 8, 8),
        ("c", 2, 8, 8),
        ("d", 1, 20, 3),
    ]:
        at = now - timedelta(days=age)
        chat_id = name * 32
        db_session.add(
            AssistantChat(
                id=chat_id,
                user_id=user_id,
                title=name,
                created_at=at,
                updated_at=now - timedelta(days=last_message_age),
            )
        )
        db_session.flush()
        db_session.add_all(
            [
                AssistantTurn(
                    chat_id=chat_id,
                    seq=1,
                    user_text="Hi",
                    items_json="[]",
                    messages_json="[]",
                    status="completed",
                    created_at=at,
                ),
                AssistantAction(
                    user_id=user_id,
                    chat_id=chat_id,
                    tool_call_id="call",
                    kind="create_transactions",
                    summary="Added Lunch",
                    plan_json="{}",
                    status="applied",
                    created_at=at,
                ),
            ]
        )
    db_session.commit()

    assert assistant.prune_chats(db_session, now) == 1
    kept = {"a" * 32, "c" * 32, "d" * 32}
    assert set(db_session.scalars(select(AssistantChat.id))) == kept
    assert set(db_session.scalars(select(AssistantTurn.chat_id))) == kept
    assert set(db_session.scalars(select(AssistantAction.chat_id))) == kept


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("chunks", "calls_tool", "kind"),
    [
        (["Checking ", "June."], True, "note"),
        (["Net spending ", "is down."], False, "text"),
        (["June looks calm.\n", "- Groceries"], True, "text"),
        (["  " + "x" * 160], True, "text"),
    ],
)
async def test_assistant_text_before_a_tool_call_is_a_note(
    chunks: list[str], calls_tool: bool, kind: str
) -> None:
    async def stream(messages, info):
        if _after_tool(messages):
            yield "Done."
            return
        for chunk in chunks:
            yield chunk
        if calls_tool:
            yield {
                1: DeltaToolCall(
                    name="get_budgets",
                    json_args='{"year": 2026, "month": 6}',
                    tool_call_id="call-1",
                )
            }

    events = await _collect(_session_factory(), stream, "How is June?")

    first = _final_items(events)[0]
    assert first["kind"] == kind
    assert first["text"] == "".join(chunks).strip()


@pytest.mark.anyio
async def test_assistant_follow_up_and_retry_use_earlier_turns() -> None:
    factory = _session_factory()
    histories: list[list[str]] = []

    async def stream(messages, info):
        histories.append(
            [
                part.content.split("</reference>\n\n", 1)[-1]
                for message in messages
                for part in message.parts
                if isinstance(part, UserPromptPart | TextPart)
            ]
        )
        yield f"Answer {len(histories)}."

    first = await _collect(factory, stream, "First question")
    chat_id = first[0]["chat_id"]
    await _collect(factory, stream, "Second question", chat_id=chat_id)
    with factory() as session:
        retry = AssistantService(session, user_id=1).retry_turn(chat_id)
    events = [
        json.loads(line)
        async for line in stream_turn(
            retry, model=_test_model(stream), session_factory=factory, client="web"
        )
    ]

    assert histories == [
        ["First question"],
        ["First question", "Answer 1.", "Second question"],
        ["First question", "Answer 1.", "Second question"],
    ]
    assert _final_items(events)[0]["text"] == "Answer 3."
    with factory() as session:
        chat = AssistantService(session, user_id=1).chat_out(chat_id)
    assert [(turn.user_text, turn.items[0].text) for turn in chat.turns] == [
        ("First question", "Answer 1."),
        ("Second question", "Answer 3."),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("enabled", "reply", "title", "job_status"),
    [
        (True, "Groceries in May\n", "Groceries in May", "completed"),
        (True, "x" * 90, "x" * 79 + "…", "completed"),
        (True, None, "How much on groceries?", "failed"),
        (False, "Groceries in May", "How much on groceries?", None),
    ],
)
async def test_assistant_titles_a_new_chat_from_its_first_message(
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    reply: str | None,
    title: str,
    job_status: str | None,
) -> None:
    _configure_backend(monkeypatch)
    factory = _session_factory()
    with factory() as session:
        session.add(
            AIFeatureSetting(
                feature="chat_titles",
                enabled=enabled,
                backend="local",
                model="small-model",
                thinking="off",
            )
        )
        session.commit()
    payloads: list[dict] = []

    class TitleRunner:
        model_name = "small-model"

        def __init__(self, resolved) -> None:
            self.resolved = resolved

        async def run(self, *, payload, **kwargs) -> ChatTitleOutput:
            payloads.append(payload)
            if reply is None:
                raise LLMOutputError("no title")
            return ChatTitleOutput(title=reply)

    monkeypatch.setattr(ai_service, "PydanticAILLMRunner", TitleRunner)

    async def stream(messages, info):
        yield "800 euros."

    message = "How much on groceries?\nIn May, please."
    events = await _collect(factory, stream, message)
    chat_id = events[0]["chat_id"]
    await asyncio.gather(*assistant._TITLES)
    await _collect(factory, stream, "And in June?", chat_id=chat_id)
    await asyncio.gather(*assistant._TITLES)

    assert events[-1] == {"type": "end", "status": "completed"}
    assert payloads == ([{"message": message}] if enabled else [])
    with factory() as session:
        assert session.scalars(select(AssistantChat.title)).one() == title
        job = session.scalars(
            select(LLMJob).where(LLMJob.feature == "chat_titles")
        ).one_or_none()
    assert (job.status if job else None) == job_status
    if job is not None:
        assert (job.chat_id, job.input_json, job.output_json) == (None, None, None)


@pytest.mark.anyio
async def test_assistant_drops_a_retry_whose_turn_was_saved_again() -> None:
    factory = _session_factory()
    answers = 0

    async def stream(messages, info):
        nonlocal answers
        answers += 1
        yield f"Answer {answers}."

    first = await _collect(factory, stream, "Question")
    chat_id = first[0]["chat_id"]
    with factory() as session:
        stale = AssistantService(session, user_id=1).retry_turn(chat_id)
        newer = AssistantService(session, user_id=1).retry_turn(chat_id)
    for retry in (newer, stale):
        async for _ in stream_turn(
            retry, model=_test_model(stream), session_factory=factory, client="web"
        ):
            pass

    with factory() as session:
        [turn] = AssistantService(session, user_id=1).chat_out(chat_id).turns
    assert turn.items[0].text == "Answer 2."


@pytest.mark.anyio
async def test_assistant_turn_finishes_for_a_client_that_stopped_reading() -> None:
    factory = _session_factory()
    chunks = 2 * assistant.STREAM_BUFFER_LINES

    async def stream(messages, info):
        for _ in range(chunks):
            yield "word "

    with factory() as session:
        turn = AssistantService(session, user_id=1).new_turn(
            chat_id=None, text="Summarize June"
        )
    lines = stream_turn(
        turn, model=_test_model(stream), session_factory=factory, client="web"
    )
    assert json.loads(await anext(lines))["type"] == "start"
    task = assistant._LIVE[turn.chat_id].task
    assert task is not None
    await asyncio.wait_for(task, timeout=5)

    with factory() as session:
        saved = session.scalars(select(AssistantTurn)).one()
        assert session.scalars(select(LLMJob)).one().status == "completed"
    assert saved.status == "completed"
    [item] = ITEMS.validate_json(saved.items_json)
    assert item.text == " ".join(["word"] * chunks)
    assert [line async for line in lines] == []
    assert turn.chat_id not in assistant._LIVE


@pytest.mark.anyio
async def test_assistant_follows_and_stops_a_running_turn() -> None:
    factory = _session_factory()
    wrote = asyncio.Event()

    async def stream(messages, info):
        yield "Partial "
        yield "answer"
        wrote.set()
        await asyncio.sleep(30)
        yield " never sent"

    with factory() as session:
        turn = AssistantService(session, user_id=1).new_turn(
            chat_id=None, text="Summarize June"
        )
        assert [chat.id for chat in AssistantService(session, user_id=1).chats()] == [
            turn.chat_id
        ]
    lines = stream_turn(
        turn, model=_test_model(stream), session_factory=factory, client="web"
    )
    assert json.loads(await anext(lines))["type"] == "start"
    await asyncio.wait_for(wrote.wait(), timeout=5)
    await lines.aclose()
    assert turn.chat_id in assistant._LIVE

    with factory() as session:
        service = AssistantService(session, user_id=1)
        chat = service.chat_out(turn.chat_id)
        with pytest.raises(AssistantConflictError):
            service.new_turn(chat_id=turn.chat_id, text="And July?")
    assert chat.turns == []
    assert chat.running is not None
    assert chat.running.user_text == "Summarize June"
    assert [item.text for item in chat.running.items] == ["Partial answer"]

    follower = assistant.follow_turn(turn.chat_id)
    assert follower is not None
    start = json.loads(await anext(follower))
    assert (start["type"], start["chat_id"]) == ("start", turn.chat_id)
    so_far = json.loads(await anext(follower))
    assert (so_far["type"], so_far["item"]["text"]) == ("item", "Partial answer")
    assistant.stop_turn(turn.chat_id)
    rest = [json.loads(line) async for line in follower]

    assert (rest[-1]["type"], rest[-1]["status"]) == ("end", "stopped")
    assert assistant.follow_turn(turn.chat_id) is None
    with factory() as session:
        saved = session.scalars(select(AssistantTurn)).one()
        job = session.scalars(select(LLMJob)).one()
        chat = AssistantService(session, user_id=1).chat_out(turn.chat_id)
    assert saved.status == "stopped"
    [item] = ITEMS.validate_json(saved.items_json)
    assert (item.kind, item.state, item.text) == ("text", "done", "Partial answer")
    assert job.status == "stopped"
    assert chat.running is None
    assert [saved_turn.status for saved_turn in chat.turns] == ["stopped"]


@pytest.mark.anyio
async def test_assistant_keeps_a_chat_deleted_during_a_turn_deleted() -> None:
    factory = _session_factory()
    streaming = asyncio.Event()
    release = asyncio.Event()

    async def stream(messages, info):
        if len(messages) > 1:
            streaming.set()
            await release.wait()
        yield "Answer."

    first = await _collect(factory, stream, "First question")
    chat_id = first[0]["chat_id"]
    with factory() as session:
        follow_up = AssistantService(session, user_id=1).new_turn(
            chat_id=chat_id, text="And now?"
        )
    lines = stream_turn(
        follow_up, model=_test_model(stream), session_factory=factory, client="web"
    )
    assert json.loads(await anext(lines))["type"] == "start"
    await streaming.wait()
    with factory() as session:
        AssistantService(session, user_id=1).delete_chat(chat_id)
    release.set()
    rest = [json.loads(line) async for line in lines]

    assert rest[-1] == {"type": "end", "status": "completed"}
    with factory() as session:
        assert session.scalars(select(AssistantChat)).all() == []
        assert session.scalars(select(AssistantTurn)).all() == []
        assert len(session.scalars(select(LLMJob)).all()) == 2


@pytest.mark.anyio
async def test_assistant_failure_ends_with_a_message() -> None:
    factory = _session_factory()

    async def stream(messages, info):
        raise ModelHTTPError(status_code=429, model_name="test-model")
        yield

    events = await _collect(factory, stream, "Summarize June")

    assert events[-1] == {
        "type": "end",
        "status": "failed",
        "message": "The AI backend is busy or over its limit. Try again in a moment.",
    }
    with factory() as session:
        saved = session.scalars(select(AssistantTurn)).one()
        job = session.scalars(select(LLMJob)).one()
    assert saved.status == "failed"
    assert saved.error_message == events[-1]["message"]
    assert saved.messages_json == "[]"
    assert job.status == "failed"
    assert "429" in (job.error or "")


@pytest.mark.anyio
async def test_assistant_tools_are_not_strict() -> None:
    factory = _session_factory()
    tools = []

    async def stream(messages, info):
        tools.extend(info.function_tools)
        yield "Done."

    await _collect(factory, stream, "Summarize June")

    assert {tool.name for tool in tools} >= {"sql_query", "propose_change"}
    assert not [tool.name for tool in tools if tool.strict]


@pytest.mark.anyio
async def test_assistant_dates_use_the_configured_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXPENSES_TIMEZONE", "Etc/GMT-14")
    get_settings.cache_clear()
    seen_prompts: list[str] = []

    async def stream(messages, info):
        seen_prompts.append(_prompts(messages))
        yield "Done."

    try:
        await _collect(_session_factory(), stream, "What day is it?")
    finally:
        get_settings.cache_clear()

    today = datetime.now(ZoneInfo("Etc/GMT-14")).date()
    assert f"{today.isoformat()}." in seen_prompts[0]


NBSP = " "


def _seed_trip(session: Session) -> dict[str, int]:
    category_service = CategoryService(session, user_id=1)
    travel = category_service.create(
        CategoryIn(name="Travel", type=TransactionType.expense, order=0)
    )
    refunds = category_service.create(
        CategoryIn(name="Refunds", type=TransactionType.income, order=0)
    )
    service = TransactionService(session, user_id=1)
    hotel = _create_txn(
        service,
        title="Hotel",
        amount_cents=11_680,
        txn_date=date(2026, 6, 3),
        category_id=travel.id,
    )
    train = _create_txn(
        service,
        title="Train",
        amount_cents=5_841,
        txn_date=date(2026, 6, 2),
        category_id=travel.id,
    )
    refund = _create_txn(
        service,
        title="Trip refund",
        amount_cents=8_761,
        txn_date=date(2026, 6, 20),
        category_id=refunds.id,
        txn_type=TransactionType.income,
    )
    return {
        "travel_id": travel.id,
        "hotel_id": hotel.id,
        "train_id": train.id,
        "refund_id": refund.id,
    }


def _tool_returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [part for part in messages[-1].parts if isinstance(part, ToolReturnPart)]


def _call(name: str, args: dict, call_id: str) -> dict[int, DeltaToolCall]:
    if name == "propose_change":
        args = {"change": args}
    return {
        1: DeltaToolCall(name=name, json_args=json.dumps(args), tool_call_id=call_id)
    }


async def _decide(
    factory, stream_function, chat_id: str, item_id: str, *, approve: bool
) -> list[dict]:
    with factory() as session:
        turn = AssistantService(session, user_id=1).decide(
            chat_id, item_id, approve=approve
        )
    return [
        json.loads(line)
        async for line in stream_turn(
            turn,
            model=_test_model(stream_function),
            session_factory=factory,
            client="web",
        )
    ]


def _wire(instructions: str | None, messages: list[ModelMessage]) -> list:
    return [
        instructions,
        *(
            (
                part.part_kind,
                repr(getattr(part, "content", getattr(part, "args", None))),
            )
            for message in messages
            for part in message.parts
        ),
    ]


@pytest.mark.anyio
async def test_assistant_requests_keep_their_prefix_across_approvals() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    requests: list[list] = []

    async def stream(messages, info):
        requests.append(_wire(info.instructions, messages))
        if _tool_returns(messages):
            yield "Done."
        elif len(requests) == 1:
            yield {0: DeltaThinkingPart(content="Trash the hotel.")}
            yield _call(
                "propose_change",
                {"kind": "trash_transactions", "transaction_ids": [ids["hotel_id"]]},
                "call-1",
            )
        else:
            yield "You're welcome."

    events = await _collect(factory, stream, "Trash the hotel")
    chat_id = events[0]["chat_id"]
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    await _decide(factory, stream, chat_id, approval["id"], approve=True)
    await _collect(factory, stream, "Thanks", chat_id=chat_id)
    await _collect(factory, stream, "Thanks again", chat_id=chat_id)

    assert len(requests) == 4
    for earlier, later in zip(requests, requests[1:], strict=False):
        assert later[: len(earlier)] == earlier
    assert "Categories (" in requests[0][-1][1]
    assert "<changes>\\nChanges you made recently" in requests[0][-1][1]
    assert "- none\\n</changes>" in requests[0][-1][1]
    assert "<changes>\\nChanges you made recently" in requests[2][-1][1]
    assert "- none\\n</changes>" not in requests[2][-1][1]
    assert "Categories (" not in requests[2][-1][1]
    assert requests[3][-1] == ("user-prompt", repr("Thanks again"))


@pytest.mark.anyio
async def test_assistant_applies_an_approved_allocation_and_undoes_it() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    heard: list[dict] = []
    prompts: list[str] = []

    async def stream(messages, info):
        prompts.append(_prompts(messages))
        if returns := _tool_returns(messages):
            heard.append(returns[-1].content)
            yield "Done."
            return
        if len(heard) == 0:
            yield "Allocating half of each."
            yield _call(
                "propose_change",
                {
                    "kind": "allocate_reimbursement",
                    "reimbursement_id": ids["refund_id"],
                    "expense_ids": [ids["hotel_id"], ids["train_id"]],
                    "split": "share",
                    "share_percent": 50,
                },
                "call-1",
            )
            return
        yield _call(
            "propose_change",
            {"kind": "undo", "action_id": heard[0]["action_id"]},
            "call-2",
        )

    events = await _collect(factory, stream, "The refund covers half of the trip")
    chat_id = events[0]["chat_id"]
    items = _final_items(events)
    assert events[-1] == {"type": "end", "status": "completed"}
    assert [(item["kind"], item["state"]) for item in items] == [
        ("note", "done"),
        ("tool", "done"),
        ("approval", "pending"),
    ]
    card = items[2]["card"]
    assert card["title"] == f"Allocate 87,61{NBSP}€ from Trip refund"
    assert card["meta"] == "Marks it as a reimbursement"
    assert [
        (row["title"], row["amount_cents"], row["of_cents"]) for row in card["rows"]
    ] == [("Hotel", 5_840, 11_680), ("Train", 2_921, 5_841)]
    assert (card["total_cents"], card["total_of_cents"]) == (8_761, 8_761)
    assert (card["verb"], card["done"]) == ("Allocate", "Allocated")
    with factory() as session:
        reimbursements = ReimbursementService(session, user_id=1)
        assert reimbursements.allocated_total_for_reimbursement(ids["refund_id"]) == 0
        assert session.scalars(select(AssistantAction)).one().status == "proposed"

    decided = await _decide(factory, stream, chat_id, items[2]["id"], approve=True)

    assert decided[-1] == {"type": "end", "status": "completed"}
    assert [(item["kind"], item["state"]) for item in _final_items(decided)] == [
        ("approval", "applied"),
        ("text", "done"),
    ]
    assert heard[0]["status"] == "applied"
    assert heard[0]["allocated_cents"] == 8_761
    with factory() as session:
        reimbursements = ReimbursementService(session, user_id=1)
        assert (
            reimbursements.allocated_total_for_reimbursement(ids["refund_id"]) == 8_761
        )
        assert session.get(Transaction, ids["refund_id"]).is_reimbursement
        service = AssistantService(session, user_id=1)
        [turn] = service.chat_out(chat_id).turns
        assert [(item.kind, item.state) for item in turn.items] == [
            ("note", "done"),
            ("tool", "done"),
            ("approval", "applied"),
            ("text", "done"),
        ]
        with pytest.raises(AssistantConflictError):
            service.decide(chat_id, items[2]["id"], approve=True)
        with pytest.raises(AssistantConflictError):
            service.retry_turn(chat_id)

    events = await _collect(factory, stream, "Undo that", chat_id=chat_id)
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    assert f"- {heard[0]['action_id']}: Allocated 87,61{NBSP}€" in prompts[-1]
    assert approval["card"]["title"] == f"Undo: Allocated 87,61{NBSP}€ from Trip refund"
    await _decide(factory, stream, chat_id, approval["id"], approve=True)

    assert heard[1]["status"] == "applied"
    with factory() as session:
        reimbursements = ReimbursementService(session, user_id=1)
        assert reimbursements.allocated_total_for_reimbursement(ids["refund_id"]) == 0
        assert not session.get(Transaction, ids["refund_id"]).is_reimbursement
        assert [
            action.status
            for action in session.scalars(
                select(AssistantAction).order_by(AssistantAction.id)
            )
        ] == ["undone", "applied"]


@pytest.mark.anyio
async def test_assistant_dismissed_or_ignored_proposals_change_nothing() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    heard: list[dict] = []

    async def stream(messages, info):
        returns = _tool_returns(messages)
        prompts = [
            part.content
            for part in messages[-1].parts
            if isinstance(part, UserPromptPart)
        ]
        if returns:
            heard.append(returns[-1].content)
        if returns or prompts == ["Never mind"]:
            yield "Okay."
            return
        yield _call(
            "propose_change",
            {
                "kind": "create_transactions",
                "transactions": [
                    {
                        "date": "2026-06-21",
                        "kind": "expense",
                        "amount_cents": 1_250,
                        "title": "Lunch",
                        "category_id": ids["travel_id"],
                        "tags": ["Work"],
                    }
                ],
            },
            "call-1",
        )

    events = await _collect(factory, stream, "Add lunch for 12,50")
    chat_id = events[0]["chat_id"]
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    assert approval["card"]["title"] == "Add 1 transaction"
    assert approval["card"]["rows"][0]["detail"] == "Travel"
    assert approval["card"]["rows"][0]["tags"] == ["Work"]
    decided = await _decide(factory, stream, chat_id, approval["id"], approve=False)
    assert _final_items(decided)[0]["state"] == "dismissed"
    assert heard[-1]["status"] == "dismissed"

    events = await _collect(factory, stream, "Add it after all", chat_id=chat_id)
    await _collect(factory, stream, "Never mind", chat_id=chat_id)

    assert heard[-1]["status"] == "dismissed"
    assert "moved on" in heard[-1]["message"]
    with factory() as session:
        chat = AssistantService(session, user_id=1).chat_out(chat_id)
        assert [
            item.state
            for turn in chat.turns
            for item in turn.items
            if item.kind == "approval"
        ] == ["dismissed", "dismissed"]
        assert [
            action.status for action in session.scalars(select(AssistantAction))
        ] == [
            "dismissed",
            "dismissed",
        ]
        assert not session.scalars(
            select(Transaction).where(Transaction.title == "Lunch")
        ).all()


def _lunch(ids: dict[str, int]) -> dict[int, DeltaToolCall]:
    return _call(
        "propose_change",
        {
            "kind": "create_transactions",
            "transactions": [
                {
                    "date": "2026-06-21",
                    "kind": "expense",
                    "amount_cents": 1_250,
                    "title": "Lunch",
                    "category_id": ids["travel_id"],
                    "tags": [],
                }
            ],
        },
        "call-1",
    )


@pytest.mark.anyio
async def test_assistant_shows_a_running_retry_in_its_turns_place() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    asked = 0
    retrying = asyncio.Event()
    release = asyncio.Event()

    async def stream(messages, info):
        nonlocal asked
        asked += 1
        if asked == 2:
            retrying.set()
            await release.wait()
            yield "Answer again."
            return
        yield _lunch(ids)

    events = await _collect(factory, stream, "Add lunch for 12,50")
    chat_id = events[0]["chat_id"]
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    with factory() as session:
        retry = AssistantService(session, user_id=1).retry_turn(chat_id)
    lines = stream_turn(
        retry, model=_test_model(stream), session_factory=factory, client="web"
    )
    await retrying.wait()

    with factory() as session:
        chat = AssistantService(session, user_id=1).chat_out(chat_id)
    assert chat.turns == []
    assert chat.running is not None
    assert (chat.running.user_text, chat.running.items) == ("Add lunch for 12,50", [])
    with pytest.raises(AssistantConflictError):
        await _decide(factory, stream, chat_id, approval["id"], approve=True)
    release.set()
    async for _ in lines:
        pass

    with factory() as session:
        [turn] = AssistantService(session, user_id=1).chat_out(chat_id).turns
        assert [(item.kind, item.text) for item in turn.items] == [
            ("text", "Answer again.")
        ]
        assert session.scalars(select(AssistantAction)).one().status == "dismissed"
        assert not session.scalars(
            select(Transaction).where(Transaction.title == "Lunch")
        ).all()


@pytest.mark.anyio
async def test_assistant_shows_a_running_continuation_in_its_turns_place() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    continuing = asyncio.Event()
    release = asyncio.Event()

    async def stream(messages, info):
        if _tool_returns(messages):
            continuing.set()
            await release.wait()
            yield "Added."
            return
        yield _lunch(ids)

    events = await _collect(factory, stream, "Add lunch for 12,50")
    chat_id = events[0]["chat_id"]
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    deciding = asyncio.create_task(
        _decide(factory, stream, chat_id, approval["id"], approve=True)
    )
    await continuing.wait()

    with factory() as session:
        chat = AssistantService(session, user_id=1).chat_out(chat_id)
    assert chat.turns == []
    assert chat.running is not None
    assert chat.running.user_text == "Add lunch for 12,50"
    assert [(item.kind, item.state) for item in chat.running.items] == [
        ("tool", "done"),
        ("approval", "applied"),
    ]
    release.set()
    assert (await deciding)[-1] == {"type": "end", "status": "completed"}


@pytest.mark.anyio
async def test_assistant_does_not_apply_a_change_the_data_outgrew() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_spending_fixture(session)
        supermarket = session.scalars(
            select(Transaction).where(Transaction.title == "Weekly supermarket")
        ).one()
    heard: list[dict] = []

    async def stream(messages, info):
        if returns := _tool_returns(messages):
            heard.append(returns[-1].content)
            yield "It changed meanwhile."
            return
        yield _call(
            "propose_change",
            {
                "kind": "edit_transactions",
                "edits": [
                    {
                        "transaction_ids": [supermarket.id],
                        "category_id": ids["leisure_id"],
                    }
                ],
            },
            "call-1",
        )

    events = await _collect(factory, stream, "Move the supermarket run to free time")
    chat_id = events[0]["chat_id"]
    [approval] = [item for item in _final_items(events) if item["kind"] == "approval"]
    assert approval["card"]["rows"][0]["lines"] == ["Category: Groceries → Free time"]
    with factory() as session:
        session.get(Transaction, supermarket.id).title = "Supermarket"
        session.commit()

    decided = await _decide(factory, stream, chat_id, approval["id"], approve=True)

    [card, _] = _final_items(decided)
    assert card["state"] == "failed"
    assert card["message"] == "Supermarket changed since this was proposed."
    assert heard == [
        {
            "ok": False,
            "status": "conflict",
            "message": "Supermarket changed since this was proposed.",
        }
    ]
    with factory() as session:
        assert (
            session.get(Transaction, supermarket.id).category_id == ids["groceries_id"]
        )
        assert session.scalars(select(AssistantAction)).one().status == "failed"


def test_assistant_proposals_refuse_what_they_cannot_do_exactly() -> None:
    with make_session() as session:
        ids = _seed_spending_fixture(session)
        reader = _reader(session)
        supermarket = session.scalars(
            select(Transaction).where(Transaction.title == "Weekly supermarket")
        ).one()
        salary = CategoryService(session, user_id=1).list_all()[2]

        def refused(build) -> str:
            with pytest.raises(InvalidProposal) as caught:
                build()
            return caught.value.status

        assert (
            refused(
                lambda: propose_allocate(
                    reader,
                    reimbursement_id=ids["reimbursement_id"],
                    expense_ids=[supermarket.id],
                    split="share",
                    share_percent=50,
                    amounts_cents=[],
                )
            )
            == "exceeds_reimbursement"
        )
        assert (
            refused(
                lambda: propose_edit(
                    reader,
                    [
                        TransactionEdit(
                            transaction_ids=[supermarket.id],
                            category_id=salary.id,
                        )
                    ],
                )
            )
            == "category_type"
        )
        assert (
            refused(
                lambda: propose_edit(
                    reader,
                    [
                        TransactionEdit(
                            transaction_ids=[supermarket.id],
                            add_tags=["food"],
                        )
                    ],
                )
            )
            == "no_change"
        )
        assert (
            refused(
                lambda: propose_edit(
                    reader,
                    [
                        TransactionEdit(transaction_ids=[supermarket.id], title="A"),
                        TransactionEdit(transaction_ids=[supermarket.id], notes="B"),
                    ],
                )
            )
            == "repeated"
        )


def _apply_proposal(session: Session, proposal) -> AssistantAction:
    now = datetime(2026, 6, 27, 12, 0)
    action = AssistantAction(
        user_id=1,
        chat_id="c" * 32,
        tool_call_id=f"call-{session.scalar(select(func.count(AssistantAction.id)))}",
        kind=proposal.plan.kind,
        summary=proposal.summary,
        plan_json=proposal.plan.model_dump_json(),
        status="applied",
        created_at=now,
        decided_at=now,
    )
    session.add(action)
    session.flush()
    apply_action(session, action)
    session.commit()
    return action


def test_assistant_undo_restores_the_exact_earlier_state() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_spending_fixture(session)
        reader = _reader(session)
        budgets = BudgetService(session, user_id=1)

        def classification(title: str) -> tuple[int, list[str], str | None]:
            txn = session.scalars(
                select(Transaction).where(Transaction.title == title)
            ).one()
            return (
                txn.category_id,
                sorted(tag.name for tag in txn.tags),
                txn.description,
            )

        def july_budgets() -> dict[int | None, int]:
            return {
                row.scope_category_id: row.amount_cents
                for row in budgets.effective_budgets_for_month(2026, 7)
            }

        create = propose_create(
            reader,
            [
                NewTransaction(
                    date=date(2026, 6, 26),
                    kind="expense",
                    amount_cents=4_200,
                    title="Taxi",
                    tags=["Trip"],
                    notes=" Late flight ",
                )
            ],
        )
        assert [(row.detail, row.tags, row.lines) for row in create.card.rows] == [
            ("Uncategorized", ["Trip"], ["Late flight"])
        ]
        created = _apply_proposal(session, create)
        assert classification("Taxi")[2] == "Late flight"
        supermarket = session.scalars(
            select(Transaction).where(Transaction.title == "Weekly supermarket")
        ).one()
        big_run = session.scalars(
            select(Transaction).where(Transaction.title == "Big grocery run")
        ).one()
        edit = propose_edit(
            reader,
            [
                TransactionEdit(
                    transaction_ids=[supermarket.id],
                    category_id=ids["leisure_id"],
                    add_tags=["trip", "Festival"],
                    remove_tags=["Food"],
                    notes=" Split with Anna ",
                ),
                TransactionEdit(
                    transaction_ids=[big_run.id],
                    add_tags=["festival"],
                    title="Costco",
                    notes="Stock-up",
                ),
            ],
        )
        assert edit.card.meta is None
        assert {row.title: row.lines for row in edit.card.rows} == {
            "Weekly supermarket": [
                "Category: Groceries → Free time",
                "Add tag Festival",
                "Add tag Trip",
                "Remove tag Food",
                "Notes: Split with Anna",
            ],
            "Big grocery run": ["Add tag Festival", "Title: Costco", "Notes: Stock-up"],
        }
        edited = _apply_proposal(session, edit)
        assert classification("Weekly supermarket") == (
            ids["leisure_id"],
            ["Festival", "Trip"],
            "Split with Anna",
        )
        assert classification("Costco") == (
            ids["groceries_id"],
            ["Festival", "Food"],
            "Stock-up",
        )
        supermarket.amount_cents += 100
        budgets.upsert_override(
            BudgetOverrideIn(
                year=2026, month=7, category_id=ids["groceries_id"], amount_cents=38_000
            )
        )
        before_budgets = july_budgets()
        set_budgets = _apply_proposal(
            session,
            propose_budgets(
                reader,
                [
                    BudgetRequest(
                        category_id=ids["groceries_id"],
                        month="2026-07",
                        amount_cents=40_000,
                        applies="onward",
                    ),
                    BudgetRequest(
                        month="2026-07", amount_cents=100_000, applies="month"
                    ),
                ],
            ),
        )
        assert july_budgets() == {
            None: 100_000,
            **before_budgets,
            ids["groceries_id"]: 40_000,
        }
        assert {
            row.scope_category_id: row.amount_cents
            for row in budgets.effective_budgets_for_month(2026, 6)
        }[ids["groceries_id"]] == 35_000

        undo_budgets = propose_undo(reader, set_budgets.id)
        assert [
            (row.title, row.detail, row.amount_cents) for row in undo_budgets.card.rows
        ] == [
            ("Groceries", "From Jan 2026 on instead of Jan 2026 – Jun 2026", 35_000),
            ("Groceries", "Removes the budget from Jul 2026 on", 40_000),
            ("Groceries", "Restores Jul 2026 only", 38_000),
            ("Overall budget", "Removes the Jul 2026 change", 100_000),
        ]
        _apply_proposal(session, undo_budgets)
        for action in (edited, created):
            _apply_proposal(session, propose_undo(reader, action.id))

        assert classification("Big grocery run") == (
            ids["groceries_id"],
            ["Food"],
            None,
        )
        tagged = _apply_proposal(
            session,
            propose_edit(
                reader,
                [
                    TransactionEdit(
                        transaction_ids=[big_run.id],
                        add_tags=["Bulk"],
                    )
                ],
            ),
        )
        tagged.undo_json = tagged.undo_json.replace(',"notes":null', "")
        assert '"notes"' not in tagged.undo_json
        _apply_proposal(session, propose_undo(reader, tagged.id))
        assert [tag.name for tag in big_run.tags] == ["Food"]

        assert july_budgets() == before_budgets
        assert classification("Weekly supermarket") == (
            ids["groceries_id"],
            ["Food"],
            None,
        )
        taxi = session.scalars(
            select(Transaction).where(Transaction.title == "Taxi")
        ).one()
        assert taxi.deleted_at is not None
        assert {created.status, edited.status, set_budgets.status} == {"undone"}
        with pytest.raises(InvalidProposal):
            propose_undo(reader, created.id)


def test_assistant_destructive_changes_undo_exactly() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_spending_fixture(session)
        reader = _reader(session)

        def refused(build) -> str:
            with pytest.raises(InvalidProposal) as caught:
                build()
            return caught.value.status

        supermarket = session.scalars(
            select(Transaction).where(Transaction.title == "Weekly supermarket")
        ).one()
        trash = propose_trash(reader, [supermarket.id])
        assert (trash.card.title, trash.card.rows[0].detail) == (
            "Move 1 transaction to Trash",
            "Groceries",
        )
        trashed = _apply_proposal(session, trash)
        assert supermarket.deleted_at is not None
        restore = propose_undo(reader, trashed.id)
        assert [row.detail for row in restore.card.rows] == ["Restores from Trash"]
        _apply_proposal(session, restore)
        assert supermarket.deleted_at is None

        food = session.scalars(select(Tag).where(Tag.name == "Food")).one()
        uncategorized = CategoryService(session, user_id=1).get_or_create_uncategorized(
            TransactionType.expense
        )
        assert (
            refused(
                lambda: propose_archive(
                    reader, category_ids=[uncategorized.id], tag_ids=[]
                )
            )
            == "uncategorized"
        )
        archive = propose_archive(
            reader, category_ids=[ids["leisure_id"]], tag_ids=[food.id]
        )
        assert archive.card.title == "Archive 1 category and 1 tag"
        archived = _apply_proposal(session, archive)
        leisure = session.get_one(Category, ids["leisure_id"])
        assert leisure.archived_at is not None
        assert food.archived_at is not None
        _apply_proposal(session, propose_undo(reader, archived.id))
        assert leisure.archived_at is None
        assert food.archived_at is None

        budgets = BudgetService(session, user_id=1)
        budgets.apply_template_from(
            BudgetTemplateApplyFromIn(
                frequency=BudgetFrequency.monthly,
                category_id=ids["leisure_id"],
                amount_cents=15_000,
                starts_on=date(2026, 9, 1),
            )
        )
        budgets.upsert_override(
            BudgetOverrideIn(
                year=2026, month=8, category_id=ids["leisure_id"], amount_cents=20_000
            )
        )

        def leisure_budgets() -> list[int | None]:
            return [
                {
                    row.scope_category_id: row.amount_cents
                    for row in budgets.effective_budgets_for_month(2026, month)
                }.get(ids["leisure_id"])
                for month in (6, 7, 8, 9)
            ]

        assert leisure_budgets() == [12_000, 12_000, 20_000, 15_000]
        july_on = [BudgetScope(category_id=ids["leisure_id"], month="2026-07")]
        remove = propose_remove_budgets(reader, july_on)
        assert [
            (row.title, row.detail, row.amount_cents) for row in remove.card.rows
        ] == [("Free time", "From Jul 2026 on", 12_000)]
        removed = _apply_proposal(session, remove)
        assert leisure_budgets() == [12_000, None, None, None]
        assert refused(lambda: propose_remove_budgets(reader, july_on)) == "no_budget"
        undo_removal = propose_undo(reader, removed.id)
        assert [(row.detail, row.amount_cents) for row in undo_removal.card.rows] == [
            ("Jan 2026 – Aug 2026 instead of Jan 2026 – Jun 2026", 12_000),
            ("Restores the budget from Sep 2026 on", 15_000),
            ("Restores Aug 2026 only", 20_000),
        ]
        _apply_proposal(session, undo_removal)
        assert leisure_budgets() == [12_000, 12_000, 20_000, 15_000]

        gym = RecurringRuleService(session, user_id=1).create(
            RecurringRuleIn(
                name="Gym",
                type=TransactionType.expense,
                amount_cents=3_000,
                category_id=ids["leisure_id"],
                anchor_date=date(2026, 1, 5),
                interval_unit=IntervalUnit.month,
                interval_count=1,
                next_occurrence=date(2026, 7, 5),
            )
        )
        end = propose_end_recurring(
            reader, recurring_ids=[gym.id], end_date=date(2026, 6, 30)
        )
        assert [(row.title, row.detail, row.amount_cents) for row in end.card.rows] == [
            ("Gym", "Last on 30 Jun 2026", 3_000)
        ]
        ended = _apply_proposal(session, end)
        assert gym.end_date == date(2026, 6, 30)
        _apply_proposal(session, propose_undo(reader, ended.id))
        assert gym.end_date is None


def test_assistant_changes_untitled_transactions_and_keeps_them_untitled() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_spending_fixture(session)
        reader = _reader(session)
        untitled = Transaction(
            user_id=1,
            date=date(2026, 6, 20),
            occurred_at=datetime(2026, 6, 20, 12, 0),
            type=TransactionType.expense,
            amount_cents=999,
            category_id=ids["groceries_id"],
            title=None,
        )
        session.add(untitled)
        session.commit()

        edit = propose_edit(
            reader,
            [
                TransactionEdit(
                    transaction_ids=[untitled.id],
                    category_id=ids["leisure_id"],
                )
            ],
        )
        assert edit.card.rows[0].title == "Groceries"
        edited = _apply_proposal(session, edit)
        assert (untitled.category_id, untitled.title) == (ids["leisure_id"], None)
        _apply_proposal(session, propose_undo(reader, edited.id))
        assert (untitled.category_id, untitled.title) == (ids["groceries_id"], None)

        trash = propose_trash(reader, [untitled.id])
        assert trash.card.rows[0].title == "Groceries"
        trashed = _apply_proposal(session, trash)
        assert untitled.deleted_at is not None
        _apply_proposal(session, propose_undo(reader, trashed.id))
        assert (untitled.deleted_at, untitled.title) == (None, None)


def test_assistant_changes_amounts_and_undoes_them() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        hotel = session.get_one(Transaction, ids["hotel_id"])
        train = session.get_one(Transaction, ids["train_id"])

        def june_expenses() -> int:
            return session.scalars(
                select(MonthlyRollup.expense_cents).where(
                    MonthlyRollup.year == 2026, MonthlyRollup.month == 6
                )
            ).one()

        assert june_expenses() == 17_521
        proposal = propose_edit(
            reader,
            [
                TransactionEdit(transaction_ids=[hotel.id], amount_cents=123_456),
                TransactionEdit(
                    transaction_ids=[train.id], amount_cents=5_000, title="Night train"
                ),
            ],
        )
        assert [
            ([line.replace("\xa0", " ") for line in row.lines], row.amount_cents)
            for row in proposal.card.rows
        ] == [
            (["Amount: 116,80 € → 1 234,56 €"], 123_456),
            (["Amount: 58,41 € → 50,00 €", "Title: Night train"], 5_000),
        ]
        assert (hotel.amount_cents, train.amount_cents) == (11_680, 5_841)

        edited = _apply_proposal(session, proposal)
        assert (hotel.amount_cents, train.amount_cents) == (123_456, 5_000)
        assert june_expenses() == 128_456

        hotel.amount_cents = 100_000
        session.commit()
        undo = propose_undo(reader, edited.id)
        assert undo.card.meta == "1 transaction changed since and stay as they are"
        _apply_proposal(session, undo)
        assert (hotel.amount_cents, train.amount_cents) == (100_000, 5_841)
        assert train.title == "Train"
        assert june_expenses() == 105_841


def test_assistant_keeps_amounts_at_or_above_their_allocations() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        hotel = session.get_one(Transaction, ids["hotel_id"])

        def amount(txn_id: int, cents: int):
            return propose_edit(
                reader, [TransactionEdit(transaction_ids=[txn_id], amount_cents=cents)]
            )

        def allocate(cents: int):
            return propose_allocate(
                reader,
                reimbursement_id=ids["refund_id"],
                expense_ids=[hotel.id],
                split="amounts",
                share_percent=0,
                amounts_cents=[cents],
            )

        stale = amount(hotel.id, 4_000)
        _apply_proposal(session, allocate(5_000))
        with pytest.raises(ActionConflict):
            _apply_proposal(session, stale)
        session.rollback()

        for txn_id in (hotel.id, ids["refund_id"]):
            with pytest.raises(InvalidProposal) as caught:
                amount(txn_id, 4_999)
            assert caught.value.status == "below_allocations"
            assert "50,00\xa0€" in caught.value.message

        _apply_proposal(session, amount(hotel.id, 5_000))
        assert hotel.amount_cents == 5_000

        train = session.get_one(Transaction, ids["train_id"])
        raised = _apply_proposal(session, amount(hotel.id, 8_000))
        both = _apply_proposal(
            session,
            propose_edit(
                reader,
                [
                    TransactionEdit(
                        transaction_ids=[hotel.id, train.id], amount_cents=9_000
                    )
                ],
            ),
        )
        _apply_proposal(session, allocate(8_500))
        undo = propose_undo(reader, both.id)
        assert undo.card.meta == "1 transaction changed since and stay as they are"
        _apply_proposal(session, undo)
        assert (hotel.amount_cents, train.amount_cents) == (9_000, 5_841)

        hotel.amount_cents = 8_000
        session.commit()
        with pytest.raises(InvalidProposal) as caught:
            propose_undo(reader, raised.id)
        assert caught.value.status == "below_allocations"


def test_assistant_trash_approval_can_be_applied_in_another_language() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        session.flush()
        category = CategoryService(session, user_id=1).get_or_create_uncategorized(
            TransactionType.expense
        )
        txn = Transaction(
            user_id=1,
            date=date(2026, 8, 5),
            occurred_at=datetime(2026, 8, 5, 12),
            type=TransactionType.expense,
            amount_cents=1000,
            category_id=category.id,
        )
        session.add(txn)
        session.commit()

        token = language.set("de")
        try:
            proposal = propose_trash(_reader(session), [txn.id])
            [row] = proposal.card.rows
            assert row.title == row.detail == "Ohne Kategorie"
        finally:
            language.reset(token)

        _apply_proposal(session, proposal)
        assert txn.deleted_at is not None
        assert category.name == "Uncategorized"


def test_assistant_adds_and_renames_categories_and_undoes_both() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_spending_fixture(session)
        reader = _reader(session)
        uncategorized = CategoryService(session, user_id=1).get_or_create_uncategorized(
            TransactionType.expense
        )

        def refused(build) -> str:
            with pytest.raises(InvalidProposal) as caught:
                build()
            return caught.value.status

        def add(*names: tuple[str, str]):
            return propose_create_categories(
                reader, [NewCategory(name=name, kind=kind) for name, kind in names]
            )

        def rename(category_id: int, name: str):
            return propose_rename_categories(
                reader, [CategoryName(category_id=category_id, name=name)]
            )

        assert refused(lambda: add(("groceries", "expense"))) == "name_taken"
        assert refused(lambda: add(("Trips", "expense"), ("trips", "expense"))) == (
            "duplicate"
        )
        assert refused(lambda: rename(uncategorized.id, "Misc")) == "uncategorized"
        assert refused(lambda: rename(ids["leisure_id"], "GROCERIES")) == "name_taken"

        create = add((" Trips ", "expense"), ("Groceries", "income"))
        assert create.card.title == "Add 2 categories"
        assert [(row.title, row.detail) for row in create.card.rows] == [
            ("Trips", "Expense category"),
            ("Groceries", "Income category"),
        ]
        created = _apply_proposal(session, create)
        trips = session.scalars(select(Category).where(Category.name == "Trips")).one()
        assert trips.type == TransactionType.expense

        renaming = rename(ids["groceries_id"], "Food")
        assert [(row.title, row.detail, row.lines) for row in renaming.card.rows] == [
            ("Groceries", "Expense category", ["Renamed to Food"])
        ]
        renamed = _apply_proposal(session, renaming)
        groceries = session.get_one(Category, ids["groceries_id"])
        assert groceries.name == "Food"

        undo_create = propose_undo(reader, created.id)
        assert [row.detail for row in undo_create.card.rows] == [
            "Archives the category",
            "Archives the category",
        ]
        _apply_proposal(session, undo_create)
        assert trips.archived_at is not None
        _apply_proposal(session, propose_undo(reader, renamed.id))
        assert groceries.name == "Groceries"


def test_assistant_adds_transactions_exactly_as_the_card_shows() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        RuleService(session, 1).create(
            RuleIn(
                name="Lunch is travel",
                match_type=RuleMatchType.contains,
                match_value="lunch",
                set_category_id=ids["travel_id"],
            )
        )
        proposal = propose_create(
            _reader(session),
            [
                NewTransaction(
                    date=date(2026, 6, 21),
                    kind="expense",
                    amount_cents=1_250,
                    title="Lunch",
                )
            ],
        )
        assert proposal.card.rows[0].detail == "Uncategorized"

        _apply_proposal(session, proposal)

        lunch = session.scalars(
            select(Transaction).where(Transaction.title == "Lunch")
        ).one()
        assert lunch.category.name == "Uncategorized"


def test_assistant_undo_leaves_expenses_in_trash_as_they_are() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        allocated = _apply_proposal(
            session,
            propose_allocate(
                reader,
                reimbursement_id=ids["refund_id"],
                expense_ids=[ids["hotel_id"], ids["train_id"]],
                split="share",
                share_percent=50,
                amounts_cents=[],
            ),
        )
        TransactionService(session, user_id=1).soft_delete(ids["train_id"])

        undo = propose_undo(reader, allocated.id)
        assert [row.title for row in undo.card.rows] == ["Hotel"]
        assert undo.card.meta == "Skips 1 expense in Trash"
        _apply_proposal(session, undo)

        assert session.scalars(
            select(ReimbursementAllocation.expense_transaction_id).where(
                ReimbursementAllocation.reimbursement_transaction_id == ids["refund_id"]
            )
        ).all() == [ids["train_id"]]


def test_assistant_allocation_does_not_bring_back_an_earlier_one_over_the_limit() -> (
    None
):
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        service = TransactionService(session, user_id=1)
        reimbursements = ReimbursementService(session, user_id=1)
        refund = session.get_one(Transaction, ids["refund_id"])
        income_id = refund.category_id

        def save_refund(kind: TransactionType, is_reimbursement: bool) -> None:
            service.update(
                refund.id,
                TransactionIn(
                    date=refund.date,
                    occurred_at=refund.occurred_at,
                    type=kind,
                    is_reimbursement=is_reimbursement,
                    amount_cents=refund.amount_cents,
                    category_id=income_id
                    if kind == TransactionType.income
                    else ids["travel_id"],
                    title="Trip refund",
                ),
            )

        save_refund(TransactionType.income, True)
        reimbursements.upsert_allocation(refund.id, ids["train_id"], 5_841)
        service.soft_delete(ids["train_id"])
        save_refund(TransactionType.expense, False)
        save_refund(TransactionType.income, False)
        service.restore(ids["train_id"])
        other = _create_txn(
            service,
            title="Second refund",
            amount_cents=5_841,
            txn_date=date(2026, 6, 21),
            category_id=income_id,
            txn_type=TransactionType.income,
            is_reimbursement=True,
        )
        reimbursements.upsert_allocation(other.id, ids["train_id"], 5_841)

        def allocate():
            return propose_allocate(
                reader,
                reimbursement_id=refund.id,
                expense_ids=[ids["hotel_id"]],
                split="amounts",
                share_percent=0,
                amounts_cents=[2_000],
            )

        with pytest.raises(ActionConflict, match='expense "Train".*116,82 €'):
            _apply_proposal(session, allocate())
        session.rollback()
        assert reimbursements.reimbursed_total_for_expense(ids["train_id"]) == 5_841
        assert reimbursements.reimbursed_total_for_expense(ids["hotel_id"]) == 0

        for allocation in reimbursements.allocations_for_reimbursement(other.id):
            reimbursements.delete_allocation(allocation.id)
        _apply_proposal(session, allocate())
        assert reimbursements.reimbursed_total_for_expense(ids["train_id"]) == 5_841
        assert reimbursements.reimbursed_total_for_expense(ids["hotel_id"]) == 2_000


def test_assistant_approvals_refuse_a_category_archived_since_the_card() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        create = propose_create(
            reader,
            [
                NewTransaction(
                    date=date(2026, 6, 21),
                    kind="expense",
                    amount_cents=1_250,
                    title="Taxi",
                    category_id=ids["travel_id"],
                )
            ],
        )
        budget = propose_budgets(
            reader,
            [
                BudgetRequest(
                    category_id=ids["travel_id"],
                    month="2026-06",
                    amount_cents=5_000,
                    applies="month",
                )
            ],
        )
        CategoryService(session, user_id=1).archive(ids["travel_id"])

        for proposal in (create, budget):
            with pytest.raises(ActionConflict):
                _apply_proposal(session, proposal)
            session.rollback()
        assert session.scalar(select(func.count(BudgetOverride.id))) == 0
        assert not session.scalars(
            select(Transaction).where(Transaction.title == "Taxi")
        ).all()


def test_assistant_budget_proposals_stay_in_the_ledger_years() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        session.commit()
        with pytest.raises(InvalidProposal) as caught:
            propose_budgets(
                _reader(session),
                [
                    BudgetRequest(
                        category_id=None,
                        month="2200-01",
                        amount_cents=5_000,
                        applies="month",
                    )
                ],
            )
        assert caught.value.status == "invalid_month"
        with pytest.raises(InvalidProposal) as caught:
            propose_remove_budgets(
                _reader(session), [BudgetScope(category_id=None, month="2301-01")]
            )
        assert caught.value.status == "invalid_month"


def test_assistant_approvals_refuse_amounts_changed_since_the_card() -> None:
    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        proposal = propose_allocate(
            _reader(session),
            reimbursement_id=ids["refund_id"],
            expense_ids=[ids["hotel_id"]],
            split="share",
            share_percent=50,
            amounts_cents=[],
        )
        session.get(Transaction, ids["refund_id"]).amount_cents = 9_000
        session.commit()

        with pytest.raises(ActionConflict):
            _apply_proposal(session, proposal)

    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_spending_fixture(session)
        proposal = propose_budgets(
            _reader(session),
            [
                BudgetRequest(
                    category_id=ids["groceries_id"],
                    month="2026-07",
                    amount_cents=40_000,
                    applies="month",
                )
            ],
        )
        BudgetService(session, user_id=1).upsert_override(
            BudgetOverrideIn(
                year=2026, month=7, category_id=ids["groceries_id"], amount_cents=38_000
            )
        )

        with pytest.raises(ActionConflict):
            _apply_proposal(session, proposal)

    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        proposal = propose_edit(
            _reader(session),
            [
                TransactionEdit(
                    transaction_ids=[ids["hotel_id"]],
                    add_tags=["Trip"],
                )
            ],
        )
        session.get(Transaction, ids["hotel_id"]).amount_cents = 12_000
        session.commit()

        with pytest.raises(ActionConflict):
            _apply_proposal(session, proposal)

    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        created = _apply_proposal(
            session,
            propose_create(
                reader,
                [
                    NewTransaction(
                        date=date(2026, 6, 21),
                        kind="expense",
                        amount_cents=1_250,
                        title="Lunch",
                    )
                ],
            ),
        )
        proposal = propose_undo(reader, created.id)
        session.scalars(
            select(Transaction).where(Transaction.title == "Lunch")
        ).one().date = date(2026, 6, 22)
        session.commit()

        with pytest.raises(ActionConflict):
            _apply_proposal(session, proposal)

    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        categories = CategoryService(session, user_id=1)
        lodging = categories.create(
            CategoryIn(name="Lodging", type=TransactionType.expense, order=1)
        )
        proposal = propose_edit(
            _reader(session),
            [
                TransactionEdit(
                    transaction_ids=[ids["hotel_id"]],
                    category_id=lodging.id,
                )
            ],
        )
        categories.archive(lodging.id)

        with pytest.raises(ActionConflict):
            _apply_proposal(session, proposal)

    with make_session() as session:
        session.add(User(id=1, username="owner", password_hash="unused"))
        ids = _seed_trip(session)
        reader = _reader(session)
        created = _apply_proposal(
            session,
            propose_create(
                reader,
                [
                    NewTransaction(
                        date=date(2026, 6, 21),
                        kind="expense",
                        amount_cents=1_250,
                        title="Lunch",
                    )
                ],
            ),
        )
        created.undo_json = json.dumps(
            {"kind": "trash_transactions", "transaction_ids": [ids["hotel_id"]]}
        )
        with pytest.raises(InvalidProposal) as caught:
            propose_undo(reader, created.id)
        assert caught.value.status == "outdated"

        classification = {"category_id": ids["travel_id"], "tags": [], "title": "Hotel"}
        created.plan_json = json.dumps(
            {
                "kind": "edit_transactions",
                "rows": [
                    {
                        "transaction_id": ids["hotel_id"],
                        "before": classification,
                        "after": {**classification, "title": "Hostel"},
                    }
                ],
            }
        )
        with pytest.raises(ActionConflict):
            apply_action(session, created)


@pytest.mark.anyio
async def test_assistant_cards_with_reused_call_ids_apply_only_their_change() -> None:
    factory = _session_factory()
    with factory() as session:
        ids = _seed_trip(session)
    lunch = {
        "kind": "create_transactions",
        "transactions": [
            {
                "date": "2026-06-21",
                "kind": "expense",
                "amount_cents": 1_250,
                "title": "Lunch",
                "category_id": ids["travel_id"],
            }
        ],
    }

    async def stream(messages, info):
        prompts = " ".join(
            part.content
            for part in messages[-1].parts
            if isinstance(part, UserPromptPart)
        )
        if "Trash the hotel" in prompts:
            change = {
                "kind": "trash_transactions",
                "transaction_ids": [ids["hotel_id"]],
            }
        elif "Add lunch" in prompts:
            change = lunch
        else:
            change = {
                "kind": "trash_transactions",
                "transaction_ids": [ids["train_id"]],
            }
        yield _call("propose_change", change, "call-1")

    events = await _collect(factory, stream, "Add lunch and trash the train")
    chat_id = events[0]["chat_id"]
    [add_card] = [item for item in _final_items(events) if item["kind"] == "approval"]
    decided = await _decide(factory, stream, chat_id, add_card["id"], approve=True)
    [train_card] = [
        item
        for item in _final_items(decided)
        if item["kind"] == "approval" and item["id"] != add_card["id"]
    ]

    with factory() as session:
        service = AssistantService(session, user_id=1)
        [turn] = service.chat_out(chat_id).turns
        assert [
            (item.card.title, item.state)
            for item in turn.items
            if item.kind == "approval"
        ] == [
            ("Add 1 transaction", "applied"),
            ("Move 1 transaction to Trash", "pending"),
        ]
        with pytest.raises(AssistantConflictError):
            service.retry_turn(chat_id)

    await _collect(factory, stream, "Trash the hotel", chat_id=chat_id)

    with factory() as session:
        with pytest.raises(AssistantNotFoundError):
            AssistantService(session, user_id=1).decide(
                chat_id, train_card["id"], approve=True
            )
        assert not session.scalars(
            select(Transaction).where(Transaction.deleted_at.is_not(None))
        ).all()
        assert (
            len(
                session.scalars(
                    select(Transaction).where(Transaction.title == "Lunch")
                ).all()
            )
            == 1
        )


@pytest.mark.anyio
async def test_assistant_concurrent_approvals_keep_both_cards(tmp_path: Path) -> None:
    factory = _session_factory(tmp_path / "chat.db")
    with factory() as session:
        ids = _seed_trip(session)

    async def stream(messages, info):
        if _tool_returns(messages):
            yield "Done."
            return
        yield {
            **_call(
                "propose_change",
                {"kind": "trash_transactions", "transaction_ids": [ids["hotel_id"]]},
                "call-1",
            ),
            2: _call(
                "propose_change",
                {"kind": "trash_transactions", "transaction_ids": [ids["train_id"]]},
                "call-2",
            )[1],
        }

    events = await _collect(factory, stream, "Trash the hotel and the train")
    chat_id = events[0]["chat_id"]
    cards = [item for item in _final_items(events) if item["kind"] == "approval"]
    assert len(cards) == 2

    second_read_the_turn = threading.Event()
    go_on = threading.Event()

    class HeldService(AssistantService):
        def _claim(self, action, status):
            second_read_the_turn.set()
            go_on.wait(5)
            return super()._claim(action, status)

    def decide_second() -> None:
        with factory() as session:
            HeldService(session, user_id=1).decide(
                chat_id, cards[1]["id"], approve=True
            )

    def decide_first() -> None:
        with factory() as session:
            AssistantService(session, user_id=1).decide(
                chat_id, cards[0]["id"], approve=True
            )

    second = threading.Thread(target=decide_second)
    second.start()
    assert second_read_the_turn.wait(5)
    first = threading.Thread(target=decide_first)
    first.start()
    first.join(1)
    go_on.set()
    second.join(10)
    first.join(10)

    with factory() as session:
        turn = session.scalars(select(AssistantTurn)).one()
        assert [
            item.state
            for item in ITEMS.validate_json(turn.items_json)
            if item.kind == "approval"
        ] == ["applied", "applied"]
        assert sorted(
            part.tool_call_id
            for message in ModelMessagesTypeAdapter.validate_json(turn.messages_json)
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ) == ["call-1", "call-2"]


@pytest.mark.anyio
async def test_assistant_turn_holds_no_connection_while_the_model_runs(
    tmp_path: Path,
) -> None:
    factory = _session_factory(tmp_path / "chat.db")
    engine = factory.kw["bind"]
    checked_out: list[int] = []

    async def stream(messages, info):
        checked_out.append(engine.pool.checkedout())
        if _tool_returns(messages):
            yield "No budgets."
            return
        yield _call("get_budgets", {"year": 2026, "month": 6}, "call-1")

    events = await _collect(factory, stream, "What are my budgets?")

    assert events[-1] == {"type": "end", "status": "completed"}
    assert checked_out == [0, 0]
