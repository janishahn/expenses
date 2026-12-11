"""Seed the local SQLite DB with realistic mock data for development.

Usage:
    uv run mock-db [--yes]

If the database already contains data, prompts for confirmation before
overwriting.  Pass --yes (or -y) to skip the prompt.
"""

import argparse
import hashlib
import math
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_DOWN, Decimal
from io import BytesIO
from pathlib import Path
from typing import Literal

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

# ── helpers ──────────────────────────────────────────────────────────────────


def db_path_from_url(url: str) -> Path | None:
    for prefix in ("sqlite+pysqlite:///", "sqlite:///"):
        if url.startswith(prefix):
            return Path(url[len(prefix) :])
    return None


def db_is_empty(db_path: Path) -> bool:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return True
    con = sqlite3.connect(str(db_path))
    try:
        count = con.execute(
            "select count(*) from sqlite_master"
            " where type='table' and name not like 'sqlite_%'"
        ).fetchone()[0]
        return count == 0
    finally:
        con.close()


def _run_migrations(root_dir: Path) -> None:
    from alembic.config import Config

    from alembic import command as alembic_command
    from expenses.core.config import get_settings

    cfg = Config(str(root_dir / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    alembic_command.upgrade(cfg, "head")


# ── demo market ───────────────────────────────────────────────────────────────
# Invented securities for the demo portfolio. The unassigned XX prefix and
# five-letter tickers keep them from matching a real listing.
# tests/e2e_market_provider.py serves the same closes offline, so the app's
# sync leaves the seeded prices as they are.


@dataclass(frozen=True)
class DemoSecurity:
    isin: str
    ticker: str  # OpenFIGI's Xetra ticker; Yahoo lists it as <ticker>.DE
    name: str
    figi_type: str  # OpenFIGI's securityType
    yahoo_type: str  # Yahoo's instrumentType
    kind: str  # what the app derives from the two types
    level: float  # price in EUR at the start of 2024
    drift: float  # yearly
    split: bool = False  # 4:1 on demo_split_on
    stale: bool = False  # last traded 30 days ago
    logo: bool = False

    @property
    def symbol(self) -> str:
        return f"{self.ticker}.DE"


DEMO_SECURITIES = (
    DemoSecurity(
        "XXDEMO000015",
        "MERWE",
        "Meridian World Equity UCITS ETF",
        "ETP",
        "ETF",
        "etf",
        92.0,
        0.08,
        logo=True,
    ),
    DemoSecurity(
        "XXDEMO000023",
        "MEREM",
        "Meridian Emerging Markets UCITS ETF",
        "ETP",
        "ETF",
        "etf",
        31.0,
        0.04,
    ),
    DemoSecurity(
        "XXDEMO000031",
        "KESGB",
        "Kestrel Euro Government Bond UCITS ETF",
        "ETP",
        "ETF",
        "etf",
        48.0,
        0.01,
    ),
    DemoSecurity(
        "XXDEMO000049",
        "SOLGD",
        "Solvar Physical Gold ETC",
        "ETP",
        "EQUITY",
        "etc",
        71.0,
        0.12,
    ),
    DemoSecurity(
        "XXDEMO000056",
        "HALRB",
        "Halvard Robotik AG",
        "Common Stock",
        "EQUITY",
        "stock",
        45.0,
        0.18,
        split=True,
    ),
    DemoSecurity(
        "XXDEMO000064",
        "NORLE",
        "Nordlicht Energie SE",
        "Common Stock",
        "EQUITY",
        "stock",
        24.0,
        0.02,
    ),
    DemoSecurity(
        "XXDEMO000072",
        "VERPH",
        "Verden Pharma AG",
        "Common Stock",
        "EQUITY",
        "stock",
        86.0,
        -0.03,
    ),
    DemoSecurity(
        "XXDEMO000080",
        "QUISW",
        "Quillon Software SE",
        "Common Stock",
        "EQUITY",
        "stock",
        132.0,
        0.15,
    ),
    DemoSecurity(
        "XXDEMO000098",
        "TALVK",
        "Talvik Versicherung AG",
        "Common Stock",
        "EQUITY",
        "stock",
        210.0,
        0.06,
    ),
    DemoSecurity(
        "XXDEMO000106",
        "BRENW",
        "Brennwald Logistik AG",
        "Common Stock",
        "EQUITY",
        "stock",
        18.0,
        -0.05,
        stale=True,
    ),
)
# Booked, but no market knows it: it stays unresolved and unpriced.
DEMO_UNPRICED_ISIN = "XXDEMO000114"
_DEMO_EPOCH = date(2024, 1, 1)


def demo_close(security: DemoSecurity, day: date) -> Decimal:
    """Yahoo's close for `day` in EUR, adjusted for later splits."""
    t = (day - _DEMO_EPOCH).days
    phase = int(security.isin[-4:-1])
    digest = hashlib.sha256(f"{security.isin}{day}".encode()).digest()
    noise = int.from_bytes(digest[:4]) / 2**32 - 0.5
    factor = (1 + security.drift) ** (t / 365) * (
        1
        + 0.07 * math.sin(t / 61 + phase)
        + 0.03 * math.sin(t / 17 + 2 * phase)
        + 0.012 * noise
    )
    return Decimal(f"{security.level * factor:.2f}")


def demo_close_micros(security: DemoSecurity, day: date, today: date) -> int:
    """The close as the app stores it: in micros, before any later split."""
    ratio = 4 if security.split and day < demo_split_on(today) else 1
    return int(demo_close(security, day) * ratio * 10**6)


def demo_split_on(today: date) -> date:
    """The Monday about 100 days ago."""
    day = today - timedelta(days=100)
    return day - timedelta(days=day.weekday())


def demo_last_close(security: DemoSecurity, today: date) -> date:
    return _weekday_on_or_before(today - timedelta(days=30 if security.stale else 1))


def demo_trading_days(start: date, end: date) -> list[date]:
    days = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in days if day.weekday() < 5]


def demo_logo_png() -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (100, 100), (29, 78, 216))
    ImageDraw.Draw(image).ellipse((25, 25, 74, 74), fill="white")
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _weekday_on_or_before(day: date) -> date:
    return day - timedelta(days=max(0, day.weekday() - 4))


# ── seeding ───────────────────────────────────────────────────────────────────


def _seed(session: Session) -> None:  # noqa: C901
    from expenses.auth.security import hash_password
    from expenses.core.clock import local_today
    from expenses.db.models import (
        BankStatementRow,
        BudgetFrequency,
        CurrencyCode,
        IntervalUnit,
        MonthDayPolicy,
        ReceiptItem,
        RuleMatchType,
        Transaction,
        TransactionType,
        User,
    )
    from expenses.schemas.budgets import BudgetOverrideIn, BudgetTemplateIn
    from expenses.schemas.categories import CategoryIn
    from expenses.schemas.durable_purchases import DurablePurchaseIn
    from expenses.schemas.recurring import RecurringRuleIn
    from expenses.schemas.rules import RuleIn
    from expenses.schemas.settings import BalanceAnchorIn
    from expenses.schemas.templates import TransactionTemplateIn
    from expenses.schemas.transactions import TransactionIn
    from expenses.services.attachments import ReceiptAttachmentService
    from expenses.services.balance_anchors import BalanceAnchorService
    from expenses.services.bank_reconciliation import (
        COMMERZBANK_CSV_SOURCE,
        BankReconciliationService,
    )
    from expenses.services.budgets import BudgetService
    from expenses.services.categories import CategoryService
    from expenses.services.durable_purchases import DurablePurchaseService
    from expenses.services.recurrence import RecurringEngine
    from expenses.services.recurring_rules import RecurringRuleService
    from expenses.services.reimbursements import ReimbursementService
    from expenses.services.rules import RuleService
    from expenses.services.tags import TagService
    from expenses.services.templates import TransactionTemplateService
    from expenses.services.transactions import TransactionService

    today = local_today()

    session.add(
        User(
            id=1,
            username="test",
            password_hash=hash_password("test"),
            is_admin=True,
        )
    )
    session.flush()

    # ── categories ────────────────────────────────────────────────────────────
    cat_svc = CategoryService(session)

    expense_cat_names = [
        "Housing",
        "Food & Groceries",
        "Restaurants",
        "Transport",
        "Subscriptions",
        "Healthcare",
        "Shopping",
        "Entertainment",
        "Travel",
        "Utilities",
    ]
    income_cat_names = ["Salary", "Freelance", "Other Income"]

    expense_cats: dict[str, int] = {}
    for i, name in enumerate(expense_cat_names):
        cat = cat_svc.create(
            CategoryIn(name=name, type=TransactionType.expense, order=i)
        )
        expense_cats[name] = cat.id

    income_cats: dict[str, int] = {}
    for i, name in enumerate(income_cat_names):
        cat = cat_svc.create(
            CategoryIn(name=name, type=TransactionType.income, order=i)
        )
        income_cats[name] = cat.id

    # ── tags ──────────────────────────────────────────────────────────────────
    tag_svc = TagService(session)
    tags_spec: list[tuple[str, bool]] = [
        ("Work", False),
        ("Personal", False),
        ("Reimbursable", False),
        ("Travel", False),
        ("Streaming", False),
        ("Commute", False),
        ("Essential", False),
        ("Health", False),
        ("Family", False),
        ("Vacation", False),
        ("Online", False),
        (
            "Recurring",
            True,
        ),  # hidden from budget – exercises is_hidden_from_budget flag
    ]
    for name, hidden in tags_spec:
        tag_svc.create(name, is_hidden_from_budget=hidden)

    # ── auto-categorisation rules ─────────────────────────────────────────────
    rule_svc = RuleService(session)
    for rule_data in [
        RuleIn(
            name="Netflix → Subscriptions",
            enabled=True,
            priority=10,
            match_type=RuleMatchType.contains,
            match_value="netflix",
            transaction_type=TransactionType.expense,
            set_category_id=expense_cats["Subscriptions"],
            add_tags=["Streaming"],
        ),
        RuleIn(
            name="Spotify → Subscriptions",
            enabled=True,
            priority=10,
            match_type=RuleMatchType.contains,
            match_value="spotify",
            transaction_type=TransactionType.expense,
            set_category_id=expense_cats["Subscriptions"],
            add_tags=["Streaming"],
        ),
        RuleIn(
            name="Uber / Bolt → Transport",
            enabled=True,
            priority=20,
            match_type=RuleMatchType.regex,
            match_value=r"uber|bolt",
            transaction_type=TransactionType.expense,
            set_category_id=expense_cats["Transport"],
            add_tags=["Commute"],
        ),
        RuleIn(
            name="Amazon → Shopping",
            enabled=True,
            priority=30,
            match_type=RuleMatchType.contains,
            match_value="amazon",
            transaction_type=TransactionType.expense,
            set_category_id=expense_cats["Shopping"],
            add_tags=["Online"],
        ),
        RuleIn(
            name="Supermarket → Food & Groceries",
            enabled=True,
            priority=40,
            match_type=RuleMatchType.regex,
            match_value=r"rewe|lidl|aldi",
            transaction_type=TransactionType.expense,
            set_category_id=expense_cats["Food & Groceries"],
            add_tags=[],
        ),
    ]:
        rule_svc.create(rule_data)

    # ── recurring rules ───────────────────────────────────────────────────────
    # Fixed payments are rules that start with the ledger, so their whole history
    # is posted by the rules themselves (see the catch-up below the ledger).
    rec_svc = RecurringRuleService(session)
    current_month = today.replace(day=1)

    def add_months(month_start: date, delta: int) -> date:
        year = month_start.year + (month_start.month - 1 + delta) // 12
        month = (month_start.month - 1 + delta) % 12 + 1
        return date(year, month, 1)

    # The month in progress and twelve full months before it.
    first_month = add_months(current_month, -12)
    recurring_rules = {}
    for name, txn_type, amount_cents, category_id, day in [
        (
            "Salary transfer - ACME GmbH",
            TransactionType.income,
            425_000,
            income_cats["Salary"],
            1,
        ),
        (
            "Rent - Sonnenallee apartment",
            TransactionType.expense,
            125_000,
            expense_cats["Housing"],
            2,
        ),
        (
            "Deutschlandticket",
            TransactionType.expense,
            5_800,
            expense_cats["Transport"],
            3,
        ),
        ("Internet bill", TransactionType.expense, 3_999, expense_cats["Utilities"], 5),
        (
            "Gym membership",
            TransactionType.expense,
            3_000,
            expense_cats["Healthcare"],
            5,
        ),
        ("Phone plan", TransactionType.expense, 1_499, expense_cats["Utilities"], 7),
        ("Spotify", TransactionType.expense, 1_099, expense_cats["Subscriptions"], 10),
        (
            "Home insurance",
            TransactionType.expense,
            1_650,
            expense_cats["Utilities"],
            12,
        ),
        ("iCloud+", TransactionType.expense, 299, expense_cats["Subscriptions"], 12),
        ("Netflix", TransactionType.expense, 1_799, expense_cats["Subscriptions"], 15),
        (
            "Amazon Prime",
            TransactionType.expense,
            899,
            expense_cats["Subscriptions"],
            19,
        ),
    ]:
        anchor = first_month.replace(day=day)
        recurring_rules[name] = rec_svc.create(
            RecurringRuleIn(
                name=name,
                type=txn_type,
                currency_code=CurrencyCode.eur,
                amount_cents=amount_cents,
                category_id=category_id,
                anchor_date=anchor,
                interval_unit=IntervalUnit.month,
                interval_count=1,
                next_occurrence=anchor,
                end_date=None,
                auto_post=True,
                skip_weekends=False,
                month_day_policy=MonthDayPolicy.snap_to_end,
            )
        )

    # ── transactions (13 months) ──────────────────────────────────────────────
    txn_svc = TransactionService(session)

    def txn_date(month_start: date, day: int) -> date:
        latest_day = (
            min(today.day, 28)
            if month_start.year == today.year and month_start.month == today.month
            else 28
        )
        return date(month_start.year, month_start.month, min(day, latest_day))

    seeded_expense_txns: list[Transaction] = []
    receipt_examples: list[tuple[Transaction, str, str, list[tuple[str, int]]]] = []
    suggested_grocery_txn: Transaction | None = None

    def create_txn(
        *,
        month_start: date,
        day: int,
        hour: int,
        minute: int,
        txn_type: TransactionType,
        amount_cents: int,
        category_id: int,
        title: str,
        tags: list[str] | None = None,
        description: str | None = None,
        latitude: Decimal | None = None,
        longitude: Decimal | None = None,
        is_reimbursement: bool = False,
    ) -> Transaction | None:
        # The current month only holds what has happened so far; piling the
        # rest of its schedule onto today would distort the budget pace.
        if month_start == current_month and day > today.day:
            return None
        actual_date = txn_date(month_start, day)
        txn = txn_svc.create(
            TransactionIn(
                date=actual_date,
                occurred_at=datetime.combine(actual_date, time(hour, minute)),
                type=txn_type,
                is_reimbursement=is_reimbursement,
                amount_cents=amount_cents,
                category_id=category_id,
                title=title,
                description=description,
                latitude=latitude,
                longitude=longitude,
                tags=tags or [],
            )
        )
        if txn_type == TransactionType.expense:
            seeded_expense_txns.append(txn)
        return txn

    for offset in range(13):
        month_start = add_months(first_month, offset)
        month_number = offset + 1

        if offset % 3 == 1:
            create_txn(
                month_start=month_start,
                day=16,
                hour=10,
                minute=15,
                txn_type=TransactionType.income,
                amount_cents=62_000 + offset * 1_500,
                category_id=income_cats["Freelance"],
                title="Freelance invoice paid",
                tags=["Work"],
            )
        if offset % 4 == 2:
            create_txn(
                month_start=month_start,
                day=24,
                hour=17,
                minute=45,
                txn_type=TransactionType.income,
                amount_cents=11_000 + offset * 750,
                category_id=income_cats["Other Income"],
                title="Sold household item",
                tags=["Personal"],
            )

        # A variable bill that has no rule; the budget-hidden tag keeps it out
        # of budgets.
        create_txn(
            month_start=month_start,
            day=4,
            hour=7,
            minute=45,
            txn_type=TransactionType.expense,
            amount_cents=8_200 + (offset % 3) * 350,
            category_id=expense_cats["Utilities"],
            title="Electricity bill",
            tags=["Essential", "Recurring"],
        )

        for day, title, amount in [
            (3, "Rewe weekly shop", 8_200 + month_number * 45),
            (9, "Lidl grocery run", 6_850 + (offset % 2) * 600),
            (15, "Edeka household restock", 9_400 + (offset % 4) * 350),
            (21, "Aldi grocery run", 7_200 + (offset % 3) * 420),
            (27, "Farmers market", 4_800 + (offset % 5) * 250),
        ]:
            txn = create_txn(
                month_start=month_start,
                day=day,
                hour=18,
                minute=(day * 3) % 60,
                txn_type=TransactionType.expense,
                amount_cents=amount,
                category_id=expense_cats["Food & Groceries"],
                title=title,
                tags=["Essential"],
            )
            if txn is not None and title == "Rewe weekly shop":
                suggested_grocery_txn = txn
            if (
                txn is not None
                and offset in {2, 7, 11}
                and title == "Edeka household restock"
            ):
                receipt_examples.append(
                    (
                        txn,
                        f"groceries-{month_start:%Y-%m}.png",
                        "Edeka mock receipt",
                        [
                            ("Fruit and vegetables", amount // 3),
                            ("Pantry staples", amount // 3),
                            ("Household items", amount - (amount // 3) * 2),
                        ],
                    )
                )

        for day, title, amount in [
            (6, "Morning coffee", 390 + (offset % 2) * 40),
            (8, "Lunch near office", 1_450 + (offset % 4) * 120),
            (13, "Dinner with friends", 4_600 + (offset % 3) * 550),
            (18, "Pizza delivery", 2_850 + (offset % 5) * 160),
            (23, "Weekend brunch", 3_400 + (offset % 3) * 300),
            (26, "Thai food takeaway", 2_950 + (offset % 2) * 250),
        ]:
            create_txn(
                month_start=month_start,
                day=day,
                hour=12 if "Lunch" in title else 19,
                minute=(day * 5) % 60,
                txn_type=TransactionType.expense,
                amount_cents=amount,
                category_id=expense_cats["Restaurants"],
                title=title,
                tags=["Personal"],
            )

        for day, title, amount in [
            (11, "Bolt ride home", 1_650 + (offset % 4) * 180),
            (20, "Bike repair and parts", 3_200 + (offset % 3) * 350),
        ]:
            create_txn(
                month_start=month_start,
                day=day,
                hour=17,
                minute=(day * 7) % 60,
                txn_type=TransactionType.expense,
                amount_cents=amount,
                category_id=expense_cats["Transport"],
                title=title,
                tags=["Commute"],
            )

        if offset % 2 == 0:
            create_txn(
                month_start=month_start,
                day=22,
                hour=13,
                minute=20,
                txn_type=TransactionType.expense,
                amount_cents=1_850 + offset * 60,
                category_id=expense_cats["Healthcare"],
                title="Pharmacy",
                tags=["Health"],
            )

        for day, title, amount, tags in [
            (6, "Amazon household supplies", 4_200 + (offset % 4) * 380, ["Online"]),
            (14, "Clothing basics", 6_900 + (offset % 3) * 500, ["Personal"]),
            (25, "Hardware store", 3_800 + (offset % 5) * 450, ["Personal"]),
        ]:
            create_txn(
                month_start=month_start,
                day=day,
                hour=16,
                minute=(day * 11) % 60,
                txn_type=TransactionType.expense,
                amount_cents=amount,
                category_id=expense_cats["Shopping"],
                title=title,
                tags=tags,
            )

        for day, title, amount in [
            (9, "Cinema tickets", 2_600 + (offset % 2) * 500),
            (17, "Books and magazines", 2_300 + (offset % 3) * 300),
        ]:
            create_txn(
                month_start=month_start,
                day=day,
                hour=20,
                minute=(day * 13) % 60,
                txn_type=TransactionType.expense,
                amount_cents=amount,
                category_id=expense_cats["Entertainment"],
                title=title,
                tags=["Personal"],
            )

        travel_amount = 4_900 + (offset % 4) * 750
        travel_title = "Regional train weekend trip"
        travel_tags = ["Travel"]
        if offset in {1, 6, 10}:
            travel_amount = 24_000 + offset * 1_200
            travel_title = "Weekend hotel booking"
            travel_tags = ["Travel", "Vacation"]
        travel_txn = create_txn(
            month_start=month_start,
            day=24,
            hour=11,
            minute=35,
            txn_type=TransactionType.expense,
            amount_cents=travel_amount,
            category_id=expense_cats["Travel"],
            title=travel_title,
            tags=travel_tags,
        )
        if travel_txn is not None and offset in {6, 10}:
            receipt_examples.append(
                (
                    travel_txn,
                    f"travel-{month_start:%Y-%m}.png",
                    "Hotel mock receipt",
                    [
                        ("Room", travel_amount - 3_500),
                        ("City tax", 1_200),
                        ("Breakfast", 2_300),
                    ],
                )
            )

    # ── recurring postings ────────────────────────────────────────────────────
    # The scheduler's catch-up, so every rule posts its occurrences up to today
    # with origin_rule_id set, exactly as the running app would.
    RecurringEngine(session).post_due_rules(today=today)
    session.commit()
    matched_salary_txn = session.scalars(
        select(Transaction).where(
            Transaction.origin_rule_id
            == recurring_rules["Salary transfer - ACME GmbH"].id,
            Transaction.date == current_month,
        )
    ).one()

    # ── soft-delete a handful of transactions ─────────────────────────────────
    kept = {suggested_grocery_txn, *(example[0] for example in receipt_examples)}
    for index in (7, 73, 141, 209, 277):
        if index >= len(seeded_expense_txns) or seeded_expense_txns[index] in kept:
            continue
        txn = seeded_expense_txns[index]
        txn_svc.soft_delete(txn.id)

    # ── reimbursement example ─────────────────────────────────────────────────
    # One fully-linked expense → reimbursement income pair for this month.
    expense_day = min(today.day, 10)
    income_day = min(today.day, 20)
    reimb_expense = txn_svc.create(
        TransactionIn(
            date=today.replace(day=expense_day),
            occurred_at=datetime.combine(today.replace(day=expense_day), time(14, 30)),
            type=TransactionType.expense,
            amount_cents=15_000,
            category_id=expense_cats["Travel"],
            title="Work conference travel (reimbursable)",
            description=(
                "Client trip to Berlin.\n\n"
                "- train tickets\n"
                "- hotel\n"
                "- submitted for reimbursement"
            ),
            tags=["Work", "Reimbursable"],
        )
    )
    reimb_income = txn_svc.create(
        TransactionIn(
            date=today.replace(day=income_day),
            occurred_at=datetime.combine(today.replace(day=income_day), time(10, 0)),
            type=TransactionType.income,
            is_reimbursement=True,
            amount_cents=15_000,
            category_id=income_cats["Other Income"],
            title="Conference travel reimbursement from employer",
            description=(
                "Matched against the original travel expense.\n\n"
                "> Paid via monthly payroll adjustment."
            ),
            tags=["Work"],
        )
    )
    ReimbursementService(session).upsert_allocation(
        reimbursement_transaction_id=reimb_income.id,
        expense_transaction_id=reimb_expense.id,
        amount_cents=15_000,
    )
    receipt_examples.append(
        (
            reimb_expense,
            "work-conference-travel.png",
            "Conference travel mock receipt",
            [
                ("Train tickets", 7_200),
                ("Hotel", 6_800),
                ("Local transport", 1_000),
            ],
        )
    )

    # ── receipt image attachments ────────────────────────────────────────────
    def render_mock_receipt_png(
        merchant: str,
        txn: Transaction,
        line_items: list[tuple[str, int]],
    ) -> bytes:
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (640, 880), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 640, 120), fill=(28, 37, 46))
        draw.text((44, 34), "MOCK RECEIPT", fill="white")
        draw.text((44, 72), merchant, fill=(221, 228, 236))
        draw.text((44, 150), txn.date.isoformat(), fill=(28, 37, 46))
        draw.text((44, 185), txn.title or "Expense", fill=(28, 37, 46))
        y = 260
        for label, amount in line_items:
            draw.text((44, y), label, fill=(28, 37, 46))
            draw.text((470, y), f"EUR {amount / 100:.2f}", fill=(28, 37, 46))
            y += 46
        draw.line((44, y + 16, 596, y + 16), fill=(158, 169, 181), width=2)
        draw.text((44, y + 48), "Total", fill=(28, 37, 46))
        draw.text(
            (470, y + 48),
            f"EUR {txn.amount_cents // 100}.{txn.amount_cents % 100:02d}",
            fill=(28, 37, 46),
        )
        draw.text(
            (44, 790),
            "Generated sample image for local development.",
            fill=(93, 103, 114),
        )
        draw.text((44, 825), "Not a real merchant receipt.", fill=(93, 103, 114))

        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()

    attachment_svc = ReceiptAttachmentService(session)
    mock_receipts_dir = attachment_svc.path_for_storage_key("mock")
    if mock_receipts_dir.exists():
        shutil.rmtree(mock_receipts_dir)
    for txn, filename, merchant, line_items in receipt_examples:
        storage_key = f"mock/txn_{txn.id}/{filename}"
        content = render_mock_receipt_png(merchant, txn, line_items)
        path = attachment_svc.path_for_storage_key(storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        attachment = attachment_svc.create_metadata(
            transaction_id=txn.id,
            storage_key=storage_key,
            original_filename=filename,
            mime_type="image/png",
            size_bytes=len(content),
            sha256_hex=hashlib.sha256(content).hexdigest(),
        )
        # The lines printed on the image, as a receipt reading would store them.
        attachment.items_status = "read"
        for position, (label, amount) in enumerate(line_items):
            attachment.items.append(
                ReceiptItem(
                    user_id=1,
                    position=position,
                    label=label.upper(),
                    product=label,
                    kind="item",
                    amount_cents=amount,
                )
            )
    session.commit()

    # ── bank reconciliation examples ─────────────────────────────────────────
    assert matched_salary_txn is not None
    assert suggested_grocery_txn is not None

    def bank_hash(label: str) -> str:
        return hashlib.sha256(label.encode("utf-8")).hexdigest()

    bank_rows = [
        BankStatementRow(
            user_id=1,
            source=COMMERZBANK_CSV_SOURCE,
            account_label="Checking account",
            booking_date=matched_salary_txn.date,
            value_date=matched_salary_txn.date,
            amount_cents=matched_salary_txn.amount_cents,
            currency="EUR",
            payee="ACME GmbH",
            booking_text="SEPA credit transfer",
            purpose="Salary",
            raw_description="ACME GmbH salary transfer",
            import_hash=bank_hash(f"salary-{matched_salary_txn.id}"),
        ),
        BankStatementRow(
            user_id=1,
            source=COMMERZBANK_CSV_SOURCE,
            account_label="Checking account",
            booking_date=suggested_grocery_txn.date,
            value_date=suggested_grocery_txn.date,
            amount_cents=-suggested_grocery_txn.amount_cents,
            currency="EUR",
            payee="REWE Markt GmbH",
            booking_text="Card payment",
            purpose="Groceries",
            raw_description="REWE weekly shop card payment",
            import_hash=bank_hash(f"rewe-{suggested_grocery_txn.id}"),
        ),
        BankStatementRow(
            user_id=1,
            source=COMMERZBANK_CSV_SOURCE,
            account_label="Checking account",
            booking_date=txn_date(current_month, 13),
            value_date=txn_date(current_month, 13),
            amount_cents=-8_888,
            currency="EUR",
            payee="Unknown merchant",
            booking_text="Card payment",
            purpose="Needs manual category",
            raw_description="Unknown merchant card payment",
            import_hash=bank_hash(f"missing-{today.isoformat()}"),
        ),
        BankStatementRow(
            user_id=1,
            source=COMMERZBANK_CSV_SOURCE,
            account_label="Checking account",
            booking_date=txn_date(current_month, 14),
            value_date=txn_date(current_month, 14),
            amount_cents=-4_321,
            currency="EUR",
            payee="Cash point Hermannplatz",
            booking_text="Cash withdrawal",
            purpose="Cash withdrawal",
            raw_description="Cash withdrawal at Hermannplatz",
            import_hash=bank_hash(f"cash-{today.isoformat()}"),
        ),
    ]
    session.add_all(bank_rows)
    session.commit()
    # Resolved through the same paths as Match and Ignore in Reconcile; the
    # REWE and unknown merchant rows stay to review.
    reconciliation = BankReconciliationService(session, user_id=1)
    reconciliation.match_transaction(bank_rows[0].id, matched_salary_txn.id)
    reconciliation.ignore(bank_rows[3].id, "Cash withdrawal")

    # ── location-tagged transactions ────────────────────────────────────────
    for (
        days_ago,
        hour,
        minute,
        cat_name,
        amount_cents,
        title,
        tags,
        latitude,
        longitude,
    ) in [
        (
            2,
            8,
            20,
            "Restaurants",
            420,
            "Coffee near Berlin Hauptbahnhof",
            ["Personal"],
            Decimal("52.525084"),
            Decimal("13.369402"),
        ),
        (
            4,
            18,
            45,
            "Restaurants",
            3_850,
            "Dinner in Kreuzberg",
            ["Personal"],
            Decimal("52.498600"),
            Decimal("13.403400"),
        ),
        (
            6,
            9,
            5,
            "Transport",
            1_099,
            "BVG top-up at Alexanderplatz",
            ["Commute"],
            Decimal("52.521918"),
            Decimal("13.413215"),
        ),
        (
            11,
            12,
            35,
            "Restaurants",
            2_480,
            "Lunch at Marienplatz",
            ["Personal"],
            Decimal("48.137393"),
            Decimal("11.575448"),
        ),
        (
            16,
            17,
            10,
            "Transport",
            390,
            "U-Bahn ticket at Sendlinger Tor",
            ["Commute"],
            Decimal("48.133991"),
            Decimal("11.566546"),
        ),
        (
            23,
            20,
            15,
            "Travel",
            12_900,
            "Hotel near München Hbf",
            ["Travel", "Vacation"],
            Decimal("48.140229"),
            Decimal("11.558335"),
        ),
    ]:
        txn_date = today - timedelta(days=days_ago)
        txn_svc.create(
            TransactionIn(
                date=txn_date,
                occurred_at=datetime.combine(txn_date, time(hour, minute)),
                type=TransactionType.expense,
                amount_cents=amount_cents,
                category_id=expense_cats[cat_name],
                title=title,
                latitude=latitude,
                longitude=longitude,
                tags=tags,
            )
        )

    # ── quick-add templates ──────────────────────────────────────────────────
    template_svc = TransactionTemplateService(session)
    for template in [
        TransactionTemplateIn(
            name="Morning coffee",
            type=TransactionType.expense,
            category_id=expense_cats["Restaurants"],
            default_amount_cents=350,
            title="Coffee to go",
            tags=["Personal"],
        ),
        TransactionTemplateIn(
            name="Weekly groceries",
            type=TransactionType.expense,
            category_id=expense_cats["Food & Groceries"],
            default_amount_cents=None,
            title="Supermarket",
            tags=["Essential"],
        ),
        TransactionTemplateIn(
            name="Commute ticket",
            type=TransactionType.expense,
            category_id=expense_cats["Transport"],
            default_amount_cents=320,
            title="Local transport",
            tags=["Commute"],
        ),
        TransactionTemplateIn(
            name="Freelance invoice paid",
            type=TransactionType.income,
            category_id=income_cats["Freelance"],
            default_amount_cents=None,
            title="Client payment",
            tags=["Work"],
        ),
    ]:
        template_svc.create(template)

    # ── durable purchase examples ────────────────────────────────────────────
    laptop_txn = txn_svc.create(
        TransactionIn(
            date=today - timedelta(days=142),
            occurred_at=datetime.combine(today - timedelta(days=142), time(11, 15)),
            type=TransactionType.expense,
            amount_cents=120_000,
            category_id=expense_cats["Shopping"],
            title="MacBook Pro 14",
            description=(
                "Replacement work machine.\n\n"
                "**Specs**\n"
                "- 14-inch display\n"
                "- 1TB SSD\n"
                "- Apple silicon\n\n"
                "[Warranty](https://example.com/warranty)"
            ),
            tags=["Work"],
        )
    )
    DurablePurchaseService(session).upsert(
        laptop_txn.id,
        DurablePurchaseIn(
            expected_lifespan_days=730,
            acquired_on=today - timedelta(days=142),
        ),
    )
    chair_txn = txn_svc.create(
        TransactionIn(
            date=today - timedelta(days=980),
            occurred_at=datetime.combine(today - timedelta(days=980), time(16, 45)),
            type=TransactionType.expense,
            amount_cents=42_000,
            category_id=expense_cats["Shopping"],
            title="Ergonomic office chair",
            description=(
                "Daily workstation chair.\n\n"
                "- lumbar support\n"
                "- fully amortized in the dashboard seed state"
            ),
            tags=["Work"],
        )
    )
    DurablePurchaseService(session).upsert(
        chair_txn.id,
        DurablePurchaseIn(
            expected_lifespan_days=730,
            acquired_on=today - timedelta(days=980),
        ),
    )
    espresso_txn = txn_svc.create(
        TransactionIn(
            date=today - timedelta(days=410),
            occurred_at=datetime.combine(today - timedelta(days=410), time(10, 5)),
            type=TransactionType.expense,
            amount_cents=54_900,
            category_id=expense_cats["Shopping"],
            title="Espresso machine",
            description="Broke after a year, so it ended before its lifespan.",
            tags=[],
        )
    )
    DurablePurchaseService(session).upsert(
        espresso_txn.id,
        DurablePurchaseIn(
            expected_lifespan_days=1095,
            acquired_on=today - timedelta(days=410),
            ended_on=today - timedelta(days=35),
        ),
    )

    # ── balance anchor ────────────────────────────────────────────────────────
    # Pre-dates all seeded transactions so the running-balance report has a
    # clean starting point.
    oldest_seeded_transaction = (
        session.query(Transaction)
        .order_by(Transaction.occurred_at.asc(), Transaction.id.asc())
        .first()
    )
    assert oldest_seeded_transaction is not None
    anchor_dt = oldest_seeded_transaction.occurred_at - timedelta(days=3)
    BalanceAnchorService(session).create(
        BalanceAnchorIn(
            as_of_at=anchor_dt,
            balance_cents=500_000,
            note="Opening balance (mock data)",
        )
    )

    # ── budgets ───────────────────────────────────────────────────────────────
    budget_svc = BudgetService(session)
    budget_start = date(today.year - 1, 1, 1)

    # Overall monthly budget
    budget_svc.upsert_template(
        BudgetTemplateIn(
            frequency=BudgetFrequency.monthly,
            category_id=None,
            amount_cents=270_000,
            starts_on=budget_start,
        )
    )

    # Per-category monthly budgets
    for cat_name, amount in [
        ("Food & Groceries", 45_000),
        ("Restaurants", 20_000),
        ("Transport", 15_000),
        ("Entertainment", 15_000),
        ("Shopping", 40_000),
        ("Travel", 80_000),
    ]:
        budget_svc.upsert_template(
            BudgetTemplateIn(
                frequency=BudgetFrequency.monthly,
                category_id=expense_cats[cat_name],
                amount_cents=amount,
                starts_on=budget_start,
            )
        )

    # Current-month override: bumped grocery budget (exercises the overrides UI)
    budget_svc.upsert_override(
        BudgetOverrideIn(
            year=today.year,
            month=today.month,
            category_id=expense_cats["Food & Groceries"],
            amount_cents=60_000,
        )
    )

    _seed_portfolio(session, today)
    _seed_portfolio_reports(session)
    _seed_cfds(session, today)


def _seed_portfolio(session: Session, today: date) -> None:
    """Three depots and a paper depot of DEMO_SECURITIES with their stored closes, so
    the portfolio shows without network access. The third depot starts from the bank's
    holdings file, so its gaps show as derived entries."""
    from expenses.core.clock import utc_now
    from expenses.db.models import (
        Instrument,
        InstrumentSplit,
        PortfolioAccount,
        PortfolioPreference,
        PriceDaily,
    )
    from expenses.schemas.portfolio import PortfolioTransactionIn
    from expenses.services import market_data
    from expenses.services.portfolio.ledger import (
        SnapshotPosition,
        create_snapshot,
        create_transactions,
    )

    session.add(
        PortfolioPreference(user_id=1, portfolio_enabled=True, expenses_enabled=True)
    )
    long_term = PortfolioAccount(user_id=1, name="Long-term", institution="Harbor Bank")
    trading = PortfolioAccount(user_id=1, name="Trading", institution="Northbroker")
    ideas = PortfolioAccount(user_id=1, name="Ideas", kind="paper")
    family = PortfolioAccount(user_id=1, name="Family", institution="Riverside Bank")
    session.add_all([long_term, trading, ideas, family])
    session.flush()

    isin = {security.ticker: security.isin for security in DEMO_SECURITIES}
    by_isin = {security.isin: security for security in DEMO_SECURITIES}
    bookings: list[PortfolioTransactionIn] = []

    def ago(days: int) -> date:
        return _weekday_on_or_before(today - timedelta(days=days))

    def close(ticker: str, on: date) -> Decimal:
        return Decimal(demo_close_micros(by_isin[isin[ticker]], on, today)).scaleb(-6)

    def cents(euros: Decimal) -> int:
        return int(euros.quantize(Decimal("0.01")).scaleb(2))

    def capital_gains_tax(gain_cents: int) -> int:
        return max(0, int((gain_cents * Decimal("0.26375")).quantize(Decimal(1))))

    def trade(
        kind: Literal["buy", "sell"],
        account: PortfolioAccount,
        security_isin: str,
        on: date,
        quantity: Decimal,
        price: Decimal,
        *,
        fee_cents: int = 495,
        tax_cents: int = 0,
    ) -> int:
        gross = cents(quantity * price)
        net = -(gross + fee_cents) if kind == "buy" else gross - fee_cents - tax_cents
        bookings.append(
            PortfolioTransactionIn(
                account_id=account.id,
                kind=kind,
                occurred_on=on,
                isin=security_isin,
                quantity_e8=int(quantity.scaleb(8)),
                price_micros=int(price.scaleb(6)),
                gross_cents=gross,
                fee_cents=fee_cents,
                tax_cents=tax_cents,
                net_cents=net,
            )
        )
        return gross + fee_cents if kind == "buy" else gross - fee_cents

    def buy(account: PortfolioAccount, ticker: str, on: date, shares: int) -> int:
        return trade(
            "buy", account, isin[ticker], on, Decimal(shares), close(ticker, on)
        )

    def sell(
        account: PortfolioAccount, ticker: str, on: date, shares: int, cost_cents: int
    ) -> None:
        price = close(ticker, on)
        proceeds = cents(shares * price) - 495
        trade(
            "sell",
            account,
            isin[ticker],
            on,
            Decimal(shares),
            price,
            tax_cents=capital_gains_tax(proceeds - cost_cents),
        )

    def savings_plan(
        account: PortfolioAccount, ticker: str, euros: int, months: int
    ) -> None:
        for back in range(months, -1, -1):
            year, month = divmod(today.year * 12 + today.month - 1 - back, 12)
            on = date(year, month + 1, 2)
            on += timedelta(days=(7 - on.weekday()) % 7 if on.weekday() > 4 else 0)
            if on >= today:
                continue
            price = close(ticker, on)
            shares = (euros / price).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
            trade("buy", account, isin[ticker], on, shares, price, fee_cents=0)

    def dividends(
        account: PortfolioAccount,
        ticker: str,
        dates: list[tuple[int, int]],
        held_from: date,
        held_until: date,
        shares: int,
        per_share: str,
    ) -> None:
        for year in range(today.year - 3, today.year + 1):
            for month, day in dates:
                on = _weekday_on_or_before(date(year, month, day))
                if not held_from < on < min(held_until, today):
                    continue
                gross = cents(shares * Decimal(per_share))
                tax = capital_gains_tax(gross)
                bookings.append(
                    PortfolioTransactionIn(
                        account_id=account.id,
                        kind="dividend",
                        occurred_on=on,
                        isin=isin[ticker],
                        quantity_e8=shares * 10**8,
                        price_micros=int(Decimal(per_share).scaleb(6)),
                        gross_cents=gross,
                        tax_cents=tax,
                        net_cents=gross - tax,
                    )
                )

    # Long-term: an ETF core with savings plans, a bond ETF, gold and a fund
    # no market lists.
    buy(long_term, "MERWE", ago(720), 40)
    savings_plan(long_term, "MERWE", 250, 23)
    savings_plan(long_term, "MEREM", 75, 17)
    bond_from = ago(600)
    buy(long_term, "KESGB", bond_from, 45)
    dividends(long_term, "KESGB", [(6, 15), (12, 15)], bond_from, today, 45, "0.62")
    buy(long_term, "SOLGD", ago(420), 20)
    trade("buy", long_term, DEMO_UNPRICED_ISIN, ago(270), Decimal(15), Decimal("64.2"))
    for year, tax_cents in ((today.year - 1, 1_840), (today.year, 2_315)):
        on = _weekday_on_or_before(date(year, 1, 2))
        if on < ago(720) or on >= today:
            continue
        bookings.append(
            PortfolioTransactionIn(
                account_id=long_term.id,
                kind="tax",
                occurred_on=on,
                isin=isin["MERWE"],
                tax_cents=tax_cents,
                net_cents=-tax_cents,
                note=f"Vorabpauschale {year - 1}",
            )
        )

    # Trading: single stocks, with a split, sales, dividends and a stale price.
    buy(trading, "HALRB", ago(500), 12)
    bookings.append(
        PortfolioTransactionIn(
            account_id=trading.id,
            kind="split",
            occurred_on=demo_split_on(today),
            isin=isin["HALRB"],
            split_numerator=4,
            split_denominator=1,
        )
    )
    buy(trading, "HALRB", ago(40), 20)
    energy_from = ago(650)
    buy(trading, "NORLE", energy_from, 80)
    dividends(trading, "NORLE", [(5, 12)], energy_from, today, 80, "0.85")
    pharma_from = ago(480)
    buy(trading, "VERPH", pharma_from, 25)
    dividends(trading, "VERPH", [(4, 24)], pharma_from, today, 25, "2.10")
    software_cost = buy(trading, "QUISW", ago(560), 30)
    sell(trading, "QUISW", ago(150), 12, software_cost * 12 // 30)
    insurance_from, insurance_until = ago(700), ago(220)
    insurance_cost = buy(trading, "TALVK", insurance_from, 15)
    dividends(trading, "TALVK", [(5, 6)], insurance_from, insurance_until, 15, "9.40")
    sell(trading, "TALVK", insurance_until, 15, insurance_cost)
    buy(trading, "BRENW", ago(330), 60)
    bookings.append(
        PortfolioTransactionIn(
            account_id=trading.id,
            kind="fee",
            occurred_on=ago(200),
            fee_cents=1_200,
            net_cents=-1_200,
            note="Custody fee",
        )
    )

    # Ideas: a paper depot, left out of the real totals.
    buy(ideas, "VERPH", ago(60), 10)
    buy(ideas, "NORLE", ago(30), 40)

    # Family: starts from the bank's holdings file. Two sales of shares never
    # booked, and a later file that holds more of one security and less of
    # another than the bookings.
    first_file, second_file = ago(120), ago(15)
    buy(family, "SOLGD", ago(80), 5)
    for ticker, on, shares in (("VERPH", ago(45), 6), ("NORLE", ago(30), 4)):
        trade("sell", family, isin[ticker], on, Decimal(shares), close(ticker, on))

    create_transactions(session, 1, [(booking, "manual", None) for booking in bookings])

    files = {
        first_file: (("MERWE", 30), ("SOLGD", 10)),
        second_file: (("MERWE", 32), ("SOLGD", 13)),
    }
    for taken_on, held in files.items():
        create_snapshot(
            session,
            1,
            family.id,
            taken_on=taken_on,
            source="consorsbank_csv",
            content_hash=hashlib.sha256(str(taken_on).encode()).hexdigest(),
            quantity_decimals=3,
            positions=[
                SnapshotPosition(
                    isin=isin[ticker],
                    quantity_e8=shares * 10**8,
                    cost_cents=cents(shares * close(ticker, first_file)),
                )
                for ticker, shares in held
            ],
        )

    now = utc_now()
    earliest: dict[str, date] = {}
    for booking in bookings:
        if booking.isin is not None:
            earliest[booking.isin] = min(
                earliest.get(booking.isin, booking.occurred_on), booking.occurred_on
            )
    instruments = {
        instrument.isin: instrument
        for instrument in session.scalars(select(Instrument))
    }
    for security in DEMO_SECURITIES:
        instrument = instruments[security.isin]
        last = demo_last_close(security, today)
        instrument.name = security.name
        instrument.kind = security.kind
        instrument.yahoo_symbol = security.symbol
        instrument.symbol_status = "resolved"
        instrument.symbol_checked_at = now
        instrument.prices_synced_through = last
        instrument.logo_checked_at = now
        if security.logo:
            instrument.logo_png = demo_logo_png()
        if security.split:
            session.add(
                InstrumentSplit(
                    instrument_id=instrument.id,
                    split_on=demo_split_on(today),
                    numerator=4,
                    denominator=1,
                )
            )
        # From where the app's backfill starts.
        session.execute(
            insert(PriceDaily),
            [
                {
                    "instrument_id": instrument.id,
                    "trade_date": day,
                    "close_micros": demo_close_micros(security, day, today),
                }
                for day in demo_trading_days(
                    market_data.history_start(earliest[security.isin]), last
                )
            ],
        )
    # The performance chart compares with the world ETF.
    preference = session.get(PortfolioPreference, 1)
    assert preference is not None
    preference.benchmark_instrument_id = instruments[isin["MERWE"]].id
    unpriced = instruments[DEMO_UNPRICED_ISIN]
    unpriced.symbol_status = "unresolved"
    unpriced.symbol_checked_at = now
    unpriced.logo_checked_at = now
    session.commit()


# ── CFDs in the paper depot ─────────────────────────────────────────────────────


def _seed_cfds(session: Session, today: date) -> None:
    """CFDs in the Ideas paper depot on fictitious USD underlyings, with their
    closes and the dollar's rate stored, so they show without network access: a
    long at 1x, a short at 2x, one closed at 5x, and a fee."""

    from expenses.db.models import (
        MarketSeries,
        MarketSeriesClose,
        PortfolioAccount,
        PortfolioCfd,
        PortfolioCfdFee,
    )
    from expenses.services import market_data

    ideas = session.scalars(
        select(PortfolioAccount).where(PortfolioAccount.name == "Ideas")
    ).one()
    last = today - timedelta(days=1)
    created = datetime(today.year, today.month, today.day)

    def series(symbol: str, name: str, currency: str, base: float, start: date):
        row = MarketSeries(
            symbol=symbol, name=name, currency=currency, synced_through=last
        )
        session.add(row)
        session.flush()
        days = [start + timedelta(days=n) for n in range((last - start).days + 1)]
        # Prices to the cent and rates to 1e-4, as quotes come.
        scale = 10**4 if currency == "EUR" else 100
        session.add_all(
            MarketSeriesClose(
                series_id=row.id,
                trade_date=day,
                close_micros=round(
                    base * (1 + 0.12 * math.sin(day.toordinal() / 23)) * scale
                )
                * (10**6 // scale),
            )
            for day in days
        )
        return row

    start = market_data.history_start(today - timedelta(days=150))
    series("USDEUR=X", "USD/EUR", "EUR", 0.92, start)
    gold = series("AURUM-DEMO", "Aurum Spot", "USD", 2_300, start)
    coin = series("NOVA-USD", "Novacoin", "USD", 64_000, start)
    chips = series("HTEC-DEMO", "Halvard Tech", "USD", 150, start)

    def cfd(row, direction, units, open_price, opened, margin, **closed):
        session.add(
            PortfolioCfd(
                user_id=1,
                account_id=ideas.id,
                series_id=row.id,
                direction=direction,
                units_e8=round(units * 10**8),
                open_price_micros=round(open_price * 10**6),
                opened_on=today - timedelta(days=opened),
                margin_cents=round(margin * 100),
                margin_currency="USD",
                created_at=created,
                **closed,
            )
        )

    cfd(gold, "long", 2.5, 2_150, 140, 5_375)
    cfd(coin, "short", 0.08, 70_500, 60, 2_820)
    cfd(
        chips,
        "long",
        40,
        142,
        90,
        1_136,
        closed_on=today - timedelta(days=12),
        close_price_micros=161_500_000,
    )
    session.add(
        PortfolioCfdFee(
            user_id=1,
            account_id=ideas.id,
            series_id=coin.id,
            charged_on=today - timedelta(days=20),
            amount_cents=1_240,
            note="Overnight fees",
        )
    )
    session.commit()


# ── portfolio reports (team T): tags, targets and a note ───────────────────────


def _seed_portfolio_reports(session: Session) -> None:
    """Tags with targets and a note on the demo securities, for the allocation
    by tag."""
    from expenses.db.models import (
        Instrument,
        PortfolioInstrumentSetting,
        PortfolioTagTarget,
    )

    ids = dict(session.execute(select(Instrument.isin, Instrument.id)).tuples().all())
    by_ticker = {security.ticker: ids[security.isin] for security in DEMO_SECURITIES}
    settings = {
        "MERWE": ("World", "Core holding, bought by savings plan."),
        "MEREM": ("Emerging", None),
        "KESGB": ("Bonds", None),
        "SOLGD": ("Gold", None),
        "HALRB": ("Stocks", None),
        "NORLE": ("Stocks", None),
        "VERPH": ("Stocks", None),
        "QUISW": ("Stocks", None),
    }
    session.add_all(
        PortfolioInstrumentSetting(
            user_id=1,
            instrument_id=by_ticker[ticker],
            tag=tag,
            note=note,
        )
        for ticker, (tag, note) in settings.items()
    )
    session.add_all(
        PortfolioTagTarget(user_id=1, tag=tag, target_bp=target_bp)
        for tag, target_bp in (
            ("World", 6_000),
            ("Emerging", 1_000),
            ("Bonds", 1_500),
            ("Gold", 500),
            ("Stocks", 1_000),
        )
    )
    session.commit()


def _worst_case(session: Session) -> None:
    """Swap the demo names for the longest and oddest values real data produces.

    Names are renamed in place so every page keeps its normal shape; the extra
    transactions go through TransactionService so rollups stay consistent.
    """
    from expenses.core.clock import local_today
    from expenses.db.models import (
        BankStatementRow,
        Category,
        RecurringRule,
        Rule,
        RuleMatchType,
        Tag,
        TransactionTemplate,
        TransactionType,
    )
    from expenses.schemas.transactions import TransactionIn
    from expenses.services.transactions import TransactionService

    category_names = {
        # 100 characters: the column and schema limit.
        "Housing": "Wohnen, Nebenkosten & Grundsteuer – Mietwohnung Prenzlauer Berg"
        " (inkl. Hausgeld & Rücklagen 2026)",
        "Food & Groceries": "Lebensmittel",
        "Restaurants": "🍜 Restaurants & Lieferdienste",
        "Transport": "Öffentlicher Personennahverkehr (Deutschlandticket)",
        "Subscriptions": "Abos",
        "Healthcare": "Здоровье и медицина",
        "Shopping": "X",
        "Salary": "Gehalt Northwind Industries Holdings GmbH & Co. KGaA",
    }
    for category in session.scalars(select(Category)):
        if category.name in category_names:
            category.name = category_names[category.name][:100]

    tag_names = {
        # 50 characters: the column and schema limit.
        "Reimbursable": "Steuerlich absetzbar – Arbeitszimmer (Anlage N)",
        "Work": "Arbeit",
        "Travel": "✈️ Reisen",
        "Family": "Familie Wiśniewska-Kowalczyk",
        "Health": "健康",
        "Online": "a",
    }
    for tag in session.scalars(select(Tag)):
        if tag.name in tag_names:
            tag.name = tag_names[tag.name][:50]

    for rule in session.scalars(select(Rule)):
        if rule.name.startswith("Netflix"):
            rule.name = (
                "Streaming-Abos (Netflix, Disney+, Spotify Premium Family,"
                " YouTube Premium) → Abos & Mitgliedschaften"
            )
            rule.match_type = RuleMatchType.regex
            rule.match_value = r"netflix|disney|spotify|youtube premium|apple\.com/bill"

    for recurring in session.scalars(select(RecurringRule)):
        if recurring.name == "Netflix":
            recurring.name = (
                "Kfz-Versicherung HUK-COBURG Vollkasko Vertragsnummer"
                " 123/456789-K (halbjährlich, SEPA-Lastschrift)"
            )
        elif recurring.name == "iCloud+":
            recurring.name = "Ö"

    for template in session.scalars(select(TransactionTemplate)):
        if template.name == "Weekly groceries":
            template.name = (
                "Wocheneinkauf Großmarkt Metro Cash & Carry Berlin-Friedrichshain"
                " (Familie + Nachbarn)"
            )
            template.title = template.name

    for row in session.scalars(select(BankStatementRow)):
        if row.payee == "Unknown merchant":
            row.payee = "PAYPAL *bartholomew.fitzgerald@northwind-industries-holdings.example.com"
            row.purpose = (
                "SEPA-Lastschrift Vodafone GmbH Kundennummer 123456789 Rechnung vom"
                " 01.12.2026 Mandatsreferenz VF-DE-000123456789-0001"
                " Gläubiger-ID DE12ZZZ00000123456 End-to-End-Ref. NOTPROVIDED"
            )
    session.commit()

    today = local_today()
    categories = {c.name: c.id for c in session.scalars(select(Category))}
    housing = categories[category_names["Housing"][:100]]
    salary = categories[category_names["Salary"]]
    txn_svc = TransactionService(session)
    for days_ago, txn_type, amount_cents, category_id, title, tags, description in [
        (
            1,
            TransactionType.expense,
            124_999_999,
            housing,
            "Kaufpreis Eigentumswohnung Kastanienallee 12, 10435 Berlin"
            " – Notaranderkonto Dr. Wiśniewska-Kowalczyk",
            [
                "Steuerlich absetzbar – Arbeitszimmer (Anlage N)",
                "Familie Wiśniewska-Kowalczyk",
                "Essential",
                "Personal",
                "Arbeit",
                "✈️ Reisen",
                "健康",
                "a",
            ],
            "Notarvertrag UR-Nr. 1234/2026 vom 14.11.2026. "
            + "Zahlung in zwei Raten laut § 3 des Kaufvertrags; " * 12,
        ),
        (
            2,
            TransactionType.expense,
            1,
            housing,
            "PAYPAL *bartholomew.fitzgerald@northwind-industries-holdings.example.com",
            ["a"],
            None,
        ),
        (
            3,
            TransactionType.income,
            98_765_432,
            salary,
            "J",
            [],
            None,
        ),
        (
            4,
            TransactionType.expense,
            4_299,
            categories["Здоровье и медицина"],
            "Аптека «Здоровье» на Невском проспекте — витамины и лекарства",
            ["健康"],
            None,
        ),
    ]:
        day = today - timedelta(days=days_ago)
        txn_svc.create(
            TransactionIn(
                date=day,
                occurred_at=datetime.combine(day, time(12, 0)),
                type=txn_type,
                amount_cents=amount_cents,
                category_id=category_id,
                title=title[:200],
                description=description,
                tags=tags,
            )
        )


# ── public entry points ───────────────────────────────────────────────────────


def seed(yes: bool = False, worst_case: bool = False) -> int:
    """Create schema and seed mock data. Returns 0 on success, non-zero on abort."""
    root_dir = Path(__file__).resolve().parents[3]

    from expenses.core.config import get_settings

    settings = get_settings()
    db_path = db_path_from_url(settings.database_url)

    if db_path is None:
        print(
            f"Non-SQLite database URL configured ({settings.database_url}),"
            " cannot create mock DB.",
            file=sys.stderr,
        )
        return 1

    if not db_is_empty(db_path):
        if not yes:
            try:
                answer = (
                    input(
                        f"DB already exists at {db_path} and contains data.\n"
                        "Overwrite? [y/N] "
                    )
                    .strip()
                    .lower()
                )
            except EOFError:
                answer = "n"
            if answer not in ("y", "yes"):
                print("Aborted. Existing database left untouched.")
                return 0
        # Delete existing file and WAL/SHM companions
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(db_path) + suffix)
            if p.exists():
                p.unlink()
        print(f"Deleted {db_path}")
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)

    print("Running migrations…")
    _run_migrations(root_dir)
    print("Schema ready.")

    print("Seeding mock data…")
    from expenses.db.session import SessionLocal

    session = SessionLocal()
    try:
        _seed(session)
        if worst_case:
            _worst_case(session)
    finally:
        session.close()

    print(
        f"Done. Mock database created at {db_path}\n"
        "  → ~400 semi-realistic transactions: this month so far and 12 full"
        " months\n"
        "  → 10 expense categories, 3 income categories\n"
        "  → 6 transactions with stored coordinates around Berlin and Munich\n"
        "  → 12 tags, 5 auto-categorisation rules\n"
        "  → 11 recurring rules that posted salary, rent, and bills\n"
        "  → budgets, a balance anchor, templates, and three durable purchases\n"
        "  → linked reimbursement example and soft-deleted transaction sample\n"
        "  → generated PNG receipt attachments and bank reconciliation examples\n"
        "  → a portfolio in three depots and a paper depot: savings plans, sales,"
        " dividends, taxes, a split, a stale and an unpriced security, a"
        " comparison ETF, offline closes, and a depot from holdings files with gaps"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a local SQLite DB populated with realistic mock data."
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Overwrite existing database without prompting.",
    )
    parser.add_argument(
        "--worst-case",
        action="store_true",
        help="Replace demo names and amounts with realistic worst-case values.",
    )
    args = parser.parse_args()
    return seed(yes=args.yes, worst_case=args.worst_case)


if __name__ == "__main__":
    raise SystemExit(main())
