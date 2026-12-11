from datetime import date, datetime, time
from typing import Optional, TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from expenses.core.config import get_settings
from expenses.core.localization import translate
from expenses.core.periods import Period
from expenses.core.safe_regex import RegexBudget
from expenses.db.models import Category, Transaction, TransactionType
from expenses.schemas.common import MAX_AMOUNT_CENTS, MAX_LEDGER_DATE, MIN_LEDGER_DATE
from expenses.services.common import get_current_user_id
from expenses.services.csv_utils import export_transactions, parse_csv
from expenses.services.metrics import MetricsService
from expenses.services.rollups import recompute_monthly_rollup
from expenses.services.rules import RuleService


class CSVPreviewRow(TypedDict):
    date: date
    type: str
    is_reimbursement: bool
    amount_cents: int
    category: str
    title: str
    description: str | None
    category_id: int | None


class CSVService:
    def __init__(self, session: Session, user_id: Optional[int] = None) -> None:
        self.session = session
        self.user_id = user_id or get_current_user_id()

    def _category_lookup(self) -> dict[tuple[TransactionType, str], int]:
        stmt = select(Category.id, Category.type, Category.name).where(
            Category.user_id == self.user_id, Category.archived_at.is_(None)
        )
        lookup: dict[tuple[TransactionType, str], int] = {}
        for row in self.session.execute(stmt):
            lookup[(row.type, row.name.lower())] = row.id
        return lookup

    def preview(
        self, content: str, *, max_rows: int | None = None
    ) -> tuple[list[CSVPreviewRow], list[str]]:
        rows, errors = parse_csv(content, max_rows=max_rows)
        lookup = self._category_lookup()
        preview_rows: list[CSVPreviewRow] = []
        for row in rows:
            category_id = lookup.get((row.type, row.category.lower()))
            if not category_id:
                errors.append(
                    translate(
                        "Row {value}: Missing category '{value2}' for {value3}",
                        value=row.row_number,
                        value2=row.category,
                        value3=row.type.value,
                    )
                )
            if row.is_reimbursement and row.type != TransactionType.income:
                errors.append(
                    translate(
                        "Row {value}: IsReimbursement can only be set for income transactions",
                        value=row.row_number,
                    )
                )
            if row.amount_cents > MAX_AMOUNT_CENTS:
                errors.append(
                    translate("Row {value}: Amount is too large", value=row.row_number)
                )
            if not MIN_LEDGER_DATE <= row.date <= MAX_LEDGER_DATE:
                errors.append(
                    translate(
                        "Row {value}: Date must fall between {MIN_LEDGER_DATE} and {MAX_LEDGER_DATE}",
                        value=row.row_number,
                        MIN_LEDGER_DATE=MIN_LEDGER_DATE,
                        MAX_LEDGER_DATE=MAX_LEDGER_DATE,
                    )
                )
            preview_rows.append(
                {
                    "date": row.date,
                    "type": row.type.value,
                    "is_reimbursement": row.is_reimbursement,
                    "amount_cents": row.amount_cents,
                    "category": row.category,
                    "title": row.title,
                    "description": row.description,
                    "category_id": category_id,
                }
            )
        return preview_rows, errors

    def commit(self, content: str, *, max_rows: int | None = None) -> int:
        preview_rows, errors = self.preview(content, max_rows=max_rows)
        if errors:
            raise ValueError("; ".join(errors))
        dates = set()
        rule_service = RuleService(self.session, self.user_id)
        regex_budget = RegexBudget(get_settings().rule_regex_timeout_seconds * 60)
        months: set[tuple[int, int]] = set()
        for row in preview_rows:
            txn_type = TransactionType(row["type"])
            txn = Transaction(
                user_id=self.user_id,
                date=row["date"],
                occurred_at=datetime.combine(row["date"], time(12, 0)),
                type=txn_type,
                is_reimbursement=bool(row["is_reimbursement"])
                if txn_type == TransactionType.income
                else False,
                amount_cents=row["amount_cents"],
                category_id=row["category_id"],
                title=row["title"],
                description=row["description"],
            )
            self.session.add(txn)
            rule_service.apply_rules(txn, regex_budget=regex_budget)
            dates.add(row["date"])
            months.add((row["date"].year, row["date"].month))
        self.session.flush()
        for y, m in months:
            recompute_monthly_rollup(self.session, self.user_id, y, m)
        metrics = MetricsService(self.session, self.user_id)
        for txn_date in dates:
            period = Period("transaction", txn_date, txn_date)
            metrics._invalidate_period_cache(period)
        self.session.commit()
        return len(preview_rows)

    def export(self, transactions: list[Transaction]) -> str:
        return export_transactions(transactions)
