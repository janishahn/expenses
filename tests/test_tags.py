import json
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from expenses.db.models import Rule, RuleMatchType, Tag, TransactionType
from expenses.db.session import Base
from expenses.schemas.categories import CategoryIn
from expenses.schemas.transactions import TransactionIn
from expenses.services.categories import CategoryService
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionService


def test_deleting_used_tag_clears_associations() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        category = CategoryService(session).create(
            CategoryIn(name="Food", type=TransactionType.expense, order=0)
        )
        txn = TransactionService(session).create(
            TransactionIn(
                date=date(2025, 1, 5),
                occurred_at=datetime(2025, 1, 5, 12, 0),
                type=TransactionType.expense,
                amount_cents=1299,
                category_id=category.id,
                title="Lunch",
                tags=["Dining"],
            )
        )
        tag = TagService(session).list_all()[0]

        TagService(session).delete(tag.id)

        txn_after = TransactionService(session).get(txn.id)
        assert txn_after.tags == []


def test_transaction_tag_inputs_are_deduplicated_case_insensitive() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        category = CategoryService(session).create(
            CategoryIn(name="Food", type=TransactionType.expense, order=0)
        )

        txn = TransactionService(session).create(
            TransactionIn(
                date=date(2025, 1, 5),
                occurred_at=datetime(2025, 1, 5, 12, 0),
                type=TransactionType.expense,
                amount_cents=1299,
                category_id=category.id,
                title="Lunch",
                tags=["Dining", "dining", " DINING "],
            )
        )

        assert len(txn.tags) == 1
        assert txn.tags[0].name == "Dining"


def test_archived_tag_round_trips_through_transaction_edit_without_restoring() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        category = CategoryService(session).create(
            CategoryIn(name="Travel", type=TransactionType.expense, order=0)
        )
        txn_service = TransactionService(session)
        txn = txn_service.create(
            TransactionIn(
                date=date(2025, 1, 5),
                occurred_at=datetime(2025, 1, 5, 12, 0),
                type=TransactionType.expense,
                amount_cents=1299,
                category_id=category.id,
                title="Museum",
                tags=["Vacation"],
            )
        )
        tag_service = TagService(session)
        tag = tag_service.list_all()[0]
        tag_service.archive(tag.id)

        resolved = tag_service.get_or_create("Vacation")
        assert resolved.archived_at is not None

        updated = txn_service.update(
            txn.id,
            TransactionIn(
                date=txn.date,
                occurred_at=txn.occurred_at,
                type=txn.type,
                amount_cents=txn.amount_cents,
                category_id=txn.category_id,
                title="Museum tickets",
                tags=["Vacation"],
            ),
        )

        assert [item.name for item in updated.tags] == ["Vacation"]
        assert tag_service.list_all() == []
        assert tag_service.list_all(include_archived=True)[0].archived_at is not None


def test_existing_non_ascii_tag_is_reused_in_any_case() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        tag_service = TagService(session)
        tag = tag_service.create("ÖPNV")

        assert tag_service.get_or_create("ÖPNV").id == tag.id
        assert tag_service.get_or_create("öpnv").id == tag.id
        with pytest.raises(ValueError, match="^Tag already exists$"):
            tag_service.create("öpnv")
        other = tag_service.create("Ärzte")
        with pytest.raises(ValueError, match="^Tag with this name already exists$"):
            tag_service.update(other.id, "öpnv", is_hidden_from_budget=False)


def test_typing_an_archived_tag_name_is_refused() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        category = CategoryService(session).create(
            CategoryIn(name="Travel", type=TransactionType.expense, order=0)
        )
        tag_service = TagService(session)
        holiday = tag_service.create("Holiday")
        travel = tag_service.create("Trips")
        tag_service.merge(holiday.id, travel.id)

        def create(tags: list[str]):
            return TransactionService(session).create(
                TransactionIn(
                    date=date(2025, 1, 5),
                    occurred_at=datetime(2025, 1, 5, 12, 0),
                    type=TransactionType.expense,
                    amount_cents=1299,
                    category_id=category.id,
                    title="Museum",
                    tags=tags,
                )
            )

        with pytest.raises(ValueError, match="archived") as refused:
            create(["holiday"])
        assert '"Holiday"' in str(refused.value)
        session.rollback()
        assert [tag.name for tag in create(["Trips"]).tags] == ["Trips"]


def test_tags_differing_only_in_case_stay_editable() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        session.add_all([Tag(user_id=1, name="ÖPNV"), Tag(user_id=1, name="öpnv")])
        session.commit()
        tag_service = TagService(session)
        lower = next(tag for tag in tag_service.list_all() if tag.name == "öpnv")

        updated = tag_service.update(lower.id, "öpnv", is_hidden_from_budget=True)

        assert updated.is_hidden_from_budget is True
        assert tag_service.get_or_create("öpnv").id == lower.id


def test_renaming_a_tag_leaves_rules_for_its_case_twin_alone() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        upper = Tag(user_id=1, name="ÖPNV")
        lower = Tag(user_id=1, name="öpnv")
        work = Tag(user_id=1, name="Work")
        rules = [
            Rule(
                user_id=1,
                name="Trains",
                match_type=RuleMatchType.contains,
                match_value="train",
                add_tags_json=json.dumps(names),
            )
            for names in (["ÖPNV"], ["öpnv"], ["ÖPNV", "öpnv", "Work"])
        ]
        session.add_all([upper, lower, work, *rules])
        session.commit()
        tag_service = TagService(session)

        tag_service.update(work.id, "Job", is_hidden_from_budget=False)
        tag_service.update(upper.id, "Metro", is_hidden_from_budget=False)
        assert [rule.add_tags_json for rule in rules] == [
            json.dumps(["Metro"]),
            json.dumps(["öpnv"]),
            json.dumps(["Metro", "öpnv", "Job"]),
        ]
