import csv
import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import chain
from typing import Iterator, Literal

from rapidfuzz import fuzz
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from expenses.core.clock import utc_now
from expenses.core.localization import translate
from expenses.core.periods import Period
from expenses.db.models import BankStatementRow, Tag, Transaction, TransactionType
from expenses.schemas.reconciliation import (
    BankRowsReopenItemIn,
    BankTransactionCreateIn,
)
from expenses.schemas.transactions import TransactionIn
from expenses.services.csv_utils import unsigned_amount_cents
from expenses.services.metrics import MetricsService
from expenses.services.reimbursements import ReimbursementService
from expenses.services.rollups import recompute_monthly_rollup_for_date
from expenses.services.transactions import TransactionService

COMMERZBANK_CSV_SOURCE = "commerzbank_csv"
MATCH_WINDOW_DAYS = 5


class BankRowNotFoundError(ValueError):
    pass


class BankRowAlreadyResolvedError(ValueError):
    pass


class BankRowChangedError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ParsedBankStatementRow:
    booking_date: date
    value_date: date | None
    amount_cents: int
    currency: str
    payee: str | None
    booking_text: str | None
    purpose: str | None
    raw_description: str
    import_hash: str


BOOKING_DATE_HEADERS = {
    "buchungstag",
    "buchungsdatum",
    "buchung",
    "datum",
    "date",
}
VALUE_DATE_HEADERS = {
    "wertstellung",
    "wertstellungstag",
    "valuta",
    "valutadatum",
    "value_date",
}
AMOUNT_HEADERS = {
    "betrag",
    "betrageur",
    "betragineur",
    "umsatz",
    "umsatzineur",
    "amount",
}
CURRENCY_HEADERS = {"waehrung", "wahrung", "currency"}
PAYEE_HEADERS = {
    "auftraggeberbeguenstigter",
    "auftraggeberbegunstigter",
    "beguenstigterzahlungspflichtiger",
    "begunstigterzahlungspflichtiger",
    "empfaenger",
    "empfanger",
    "zahlungspflichtiger",
    "payee",
}
BOOKING_TEXT_HEADERS = {
    "buchungstext",
    "umsatzart",
    "vorgangverwendungszweck",
    "typ",
    "type",
}
PURPOSE_HEADERS = {"verwendungszweck", "beschreibung", "details", "purpose"}
ACCOUNT_HEADERS = {"auftragskonto", "konto", "kontonummer", "iban", "account"}


def _row_transaction_type(row: BankStatementRow) -> TransactionType:
    return TransactionType.income if row.amount_cents > 0 else TransactionType.expense


def _decode_csv(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252")


def _normalize_header(value: str) -> str:
    normalized = value.strip().lower()
    normalized = (
        normalized.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    return re.sub(r"[^a-z0-9]", "", normalized)


def _clean_cell(value: str | None) -> str:
    if value is None:
        return ""
    return " ".join(value.replace("\xa0", " ").strip().split())


def _pick(row: dict[str, str], headers: set[str]) -> str:
    for key, value in row.items():
        if _normalize_header(key) in headers:
            return _clean_cell(value)
    return ""


def _parse_date(value: str) -> date:
    clean = _clean_cell(value)
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            continue
    raise ValueError("Invalid date")


def _parse_amount(value: str) -> int:
    clean = _clean_cell(value)
    if not clean:
        raise ValueError("Missing amount")
    clean = clean.replace("EUR", "").replace("€", "").replace(" ", "")
    negative = clean.startswith("-") or clean.endswith("S")
    if clean[:1] in {"+", "-"}:
        clean = clean[1:]
    clean = clean.removesuffix("S").removesuffix("H")
    cents = unsigned_amount_cents(clean)
    return -cents if negative else cents


def _describe(booking_text: str | None, payee: str | None, purpose: str | None) -> str:
    parts = [part for part in (booking_text, payee, purpose) if part]
    # Stored, and part of the duplicate hash: changing it re-imports every statement.
    # ast-grep-ignore: no-dot-separator
    return " · ".join(dict.fromkeys(parts)) or "Bank transaction"


def _hash_row(
    *,
    account_label: str,
    booking_date: date,
    value_date: date | None,
    amount_cents: int,
    currency: str,
    raw_description: str,
) -> str:
    payload = "|".join(
        [
            account_label.strip().lower(),
            booking_date.isoformat(),
            value_date.isoformat() if value_date else "",
            str(amount_cents),
            currency.upper(),
            _clean_cell(raw_description).lower(),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# The line breaks of str.splitlines(), so rows split exactly as they always have.
_LINE = re.compile(r"[^\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]+")


def _read_csv_rows(content: bytes) -> Iterator[list[str]]:
    text = _decode_csv(content)
    lines = (
        match.group() + "\n" for match in _LINE.finditer(text) if match.group().strip()
    )
    first_line = next(lines, None)
    if first_line is None:
        return iter([])
    delimiter = ";"
    if first_line.lower().startswith("sep=") and len(first_line) >= 6:
        delimiter = first_line[-2]
        first_line = next(lines, None)
        if first_line is None:
            return iter([])
    elif first_line.count(",") > first_line.count(";"):
        delimiter = ","
    return csv.reader(chain([first_line], lines), delimiter=delimiter)


def _cell_too_long(row: int) -> str:
    # The only error a lenient reader raises on lines split as above.
    return translate(
        "Row {row}: a cell is longer than {limit} characters",
        row=row,
        limit=csv.field_size_limit(),
    )


def parse_commerzbank_csv(
    content: bytes, *, account_label: str, max_rows: int | None = None
) -> tuple[list[ParsedBankStatementRow], list[str]]:
    try:
        csv_rows = _read_csv_rows(content)
        header_cells = next(csv_rows, None)
    except UnicodeDecodeError:
        return [], [translate("The CSV file is neither UTF-8 nor Windows-1252 text")]
    except csv.Error:
        return [], [_cell_too_long(1)]
    if header_cells is None:
        return [], ["CSV file is empty"]

    headers = [_clean_cell(value) for value in header_cells]
    normalized_headers = [_normalize_header(header) for header in headers]
    use_header_mapping = bool(
        set(normalized_headers) & BOOKING_DATE_HEADERS
        and set(normalized_headers) & AMOUNT_HEADERS
    )
    # Booking text is read from the first booking-text column. When that is
    # Umsatzart and a row has no payee or purpose of its own, a later
    # Buchungstext column holds them. The import hash keeps the description
    # without it, so statements imported before match their rows again.
    booking_text_columns = [
        header for header in normalized_headers if header in BOOKING_TEXT_HEADERS
    ]
    keeps_buchungstext = (
        booking_text_columns[:1] == ["umsatzart"]
        and "buchungstext" in booking_text_columns
    )

    parsed_rows: list[ParsedBankStatementRow] = []
    errors: list[str] = []
    hash_occurrences: dict[str, int] = {}
    index = 1
    try:
        for index, raw_cells in enumerate(csv_rows, start=2):
            if max_rows is not None and index - 1 > max_rows:
                errors.append(
                    translate(
                        "CSV row limit exceeded (max {max_rows})", max_rows=max_rows
                    )
                )
                break
            if not any(_clean_cell(cell) for cell in raw_cells):
                continue
            row = dict(zip(headers, raw_cells, strict=False))
            try:
                if use_header_mapping:
                    booking_date = _parse_date(_pick(row, BOOKING_DATE_HEADERS))
                    value_date_raw = _pick(row, VALUE_DATE_HEADERS)
                    amount_cents = _parse_amount(_pick(row, AMOUNT_HEADERS))
                    currency = (_pick(row, CURRENCY_HEADERS) or "EUR").upper()
                    payee = _pick(row, PAYEE_HEADERS) or None
                    booking_text = _pick(row, BOOKING_TEXT_HEADERS) or None
                    purpose = _pick(row, PURPOSE_HEADERS) or None
                    account = _pick(row, ACCOUNT_HEADERS)
                    hash_purpose = purpose
                    if keeps_buchungstext and not payee and not purpose:
                        buchungstext = _pick(row, {"buchungstext"})
                        if buchungstext != booking_text:
                            purpose = buchungstext or None
                elif len(raw_cells) >= 5:
                    booking_date = _parse_date(raw_cells[0])
                    value_date_raw = raw_cells[1] if len(raw_cells) > 1 else ""
                    booking_text = _clean_cell(raw_cells[2]) or None
                    payee = _clean_cell(raw_cells[3]) or None
                    amount_cents = _parse_amount(raw_cells[4])
                    currency = (
                        _clean_cell(raw_cells[5]).upper()
                        if len(raw_cells) > 5
                        else "EUR"
                    )
                    purpose = (
                        _clean_cell(raw_cells[6]) or None
                        if len(raw_cells) > 6
                        else None
                    )
                    hash_purpose = purpose
                    account = ""
                else:
                    raise ValueError("Missing required Commerzbank columns")
                value_date = (
                    _parse_date(value_date_raw) if _clean_cell(value_date_raw) else None
                )
                raw_description = _describe(booking_text, payee, purpose)
                row_account_label = _clean_cell(account) or account_label
                import_hash = _hash_row(
                    account_label=row_account_label,
                    booking_date=booking_date,
                    value_date=value_date,
                    amount_cents=amount_cents,
                    currency=currency,
                    raw_description=_describe(booking_text, payee, hash_purpose),
                )
                # Identical bookings in one file are separate payments; the first
                # keeps the plain hash, so files imported before still match.
                occurrence = hash_occurrences.get(import_hash, 0) + 1
                hash_occurrences[import_hash] = occurrence
                if occurrence > 1:
                    import_hash = hashlib.sha256(
                        f"{import_hash}|{occurrence}".encode()
                    ).hexdigest()
                parsed_rows.append(
                    ParsedBankStatementRow(
                        booking_date=booking_date,
                        value_date=value_date,
                        amount_cents=amount_cents,
                        currency=currency,
                        payee=payee,
                        booking_text=booking_text,
                        purpose=purpose,
                        raw_description=raw_description,
                        import_hash=import_hash,
                    )
                )
            except ValueError as exc:
                errors.append(
                    translate(
                        "Row {index}: {exc}", index=index, exc=translate(str(exc))
                    )
                )
    except csv.Error:
        errors.append(_cell_too_long(index + 1))
    if not parsed_rows and not errors:
        errors.append(translate("No statement rows found"))
    return parsed_rows, errors


class BankReconciliationService:
    def __init__(self, session: Session, user_id: int) -> None:
        self.session = session
        self.user_id = user_id

    def preview_commerzbank_csv(
        self, content: bytes, *, account_label: str, max_rows: int | None = None
    ) -> dict[str, object]:
        rows, errors = parse_commerzbank_csv(
            content, account_label=account_label, max_rows=max_rows
        )
        existing_hashes = self._existing_hashes([row.import_hash for row in rows])
        seen_hashes = set(existing_hashes)
        preview_rows = []
        for row in rows:
            duplicate = row.import_hash in seen_hashes
            preview_rows.append(self._serialize_preview_row(row, duplicate=duplicate))
            seen_hashes.add(row.import_hash)
        return {
            "account_label": account_label,
            "rows": preview_rows,
            "errors": errors,
            "new_count": sum(1 for row in preview_rows if not bool(row["duplicate"])),
            "duplicate_count": sum(1 for row in preview_rows if bool(row["duplicate"])),
        }

    def import_commerzbank_csv(
        self, content: bytes, *, account_label: str, max_rows: int | None = None
    ) -> dict[str, int]:
        rows, errors = parse_commerzbank_csv(
            content, account_label=account_label, max_rows=max_rows
        )
        if errors:
            raise ValueError("; ".join(errors))
        existing_hashes = self._existing_hashes([row.import_hash for row in rows])
        imported_count = 0
        for parsed in rows:
            if parsed.import_hash in existing_hashes:
                continue
            existing_hashes.add(parsed.import_hash)
            self.session.add(
                BankStatementRow(
                    user_id=self.user_id,
                    source=COMMERZBANK_CSV_SOURCE,
                    account_label=account_label,
                    booking_date=parsed.booking_date,
                    value_date=parsed.value_date,
                    amount_cents=parsed.amount_cents,
                    currency=parsed.currency,
                    payee=parsed.payee,
                    booking_text=parsed.booking_text,
                    purpose=parsed.purpose,
                    raw_description=parsed.raw_description,
                    import_hash=parsed.import_hash,
                )
            )
            imported_count += 1
        self.session.commit()
        return {
            "imported_count": imported_count,
            "duplicate_count": len(rows) - imported_count,
        }

    def reconciliation(self) -> dict[str, object]:
        rows = self.session.scalars(
            select(BankStatementRow)
            .options(
                joinedload(BankStatementRow.matched_transaction).joinedload(
                    Transaction.category
                )
            )
            .where(BankStatementRow.user_id == self.user_id)
            .order_by(BankStatementRow.booking_date.desc(), BankStatementRow.id.desc())
            .limit(200)
        ).all()
        reserved_transaction_ids = {
            int(row.matched_transaction_id)
            for row in rows
            if row.matched_transaction_id is not None
        }
        row_items = []
        status_counts = {
            "matched": 0,
            "suggested": 0,
            "ambiguous": 0,
            "missing": 0,
            "reviewed": 0,
        }
        for row in rows:
            item, reserved_id = self._serialize_statement_row(
                row, reserved_transaction_ids
            )
            if reserved_id is not None:
                reserved_transaction_ids.add(reserved_id)
            status_counts[str(item["status"])] += 1
            row_items.append(item)

        only_in_expenses = self._only_in_expenses(rows, reserved_transaction_ids)
        return {
            "summary": {
                "row_count": len(row_items),
                "unresolved_count": status_counts["missing"]
                + status_counts["ambiguous"],
                "suggested_count": status_counts["suggested"],
                "matched_count": status_counts["matched"],
                "reviewed_count": status_counts["reviewed"],
                "bank_total_cents": sum(int(row.amount_cents) for row in rows),
                "only_in_expenses_count": only_in_expenses["count"],
            },
            "rows": row_items,
            "only_in_expenses": only_in_expenses["items"],
        }

    def _row_conditions(
        self, *, view: str, outcome: str | None, account: str | None
    ) -> list[ColumnElement[bool]]:
        trashed_ids = select(Transaction.id).where(
            Transaction.user_id == self.user_id, Transaction.deleted_at.is_not(None)
        )
        matched_to_trash = BankStatementRow.matched_transaction_id.in_(trashed_ids)
        # Permanently deleting the transaction sets the row's key to NULL.
        match_purged = and_(
            BankStatementRow.resolution.in_(("matched", "created")),
            BankStatementRow.matched_transaction_id.is_(None),
        )
        if view == "open":
            # The same rows `_is_unresolved` accepts actions on, so the count
            # never includes a row the To review bands cannot show.
            conditions = [
                or_(
                    and_(
                        BankStatementRow.resolution.is_(None),
                        BankStatementRow.reviewed_at.is_(None),
                        BankStatementRow.matched_transaction_id.is_(None),
                    ),
                    matched_to_trash,
                    match_purged,
                )
            ]
        else:
            conditions = [
                BankStatementRow.resolution.is_not(None),
                or_(
                    BankStatementRow.matched_transaction_id.is_(None), ~matched_to_trash
                ),
                ~match_purged,
            ]
        conditions.append(BankStatementRow.user_id == self.user_id)
        if outcome is not None:
            conditions.append(BankStatementRow.resolution == outcome)
        if account is not None:
            conditions.append(BankStatementRow.account_label == account)
        return conditions

    def list_rows(
        self,
        *,
        view: str,
        outcome: str | None,
        account: str | None,
        page: int,
        limit: int,
    ) -> dict[str, object]:
        conditions = self._row_conditions(view=view, outcome=outcome, account=account)
        order = (
            (BankStatementRow.booking_date.desc(), BankStatementRow.id.desc())
            if view == "open"
            else (BankStatementRow.resolved_at.desc(), BankStatementRow.id.desc())
        )

        total = int(
            self.session.scalar(
                select(func.count(BankStatementRow.id)).where(*conditions)
            )
            or 0
        )
        rows = self.session.scalars(
            select(BankStatementRow)
            .options(
                joinedload(BankStatementRow.matched_transaction).joinedload(
                    Transaction.category
                )
            )
            .where(*conditions)
            .order_by(*order)
            .offset((page - 1) * limit)
            .limit(limit)
        ).all()
        reserved_transaction_ids = self._reserved_transaction_ids()
        items = []
        for row in rows:
            item, reserved_id = self._serialize_statement_row(
                row, reserved_transaction_ids, trashed_match_is_open=True
            )
            if reserved_id is not None:
                reserved_transaction_ids.add(reserved_id)
            items.append(item)
        return {"items": items, "total": total, "page": page, "limit": limit}

    def accounts(self) -> dict[str, object]:
        rows = self.session.execute(
            select(
                BankStatementRow.account_label,
                func.count(BankStatementRow.id),
                func.max(BankStatementRow.created_at),
            )
            .where(BankStatementRow.user_id == self.user_id)
            .group_by(BankStatementRow.account_label)
            .order_by(BankStatementRow.account_label)
        ).all()
        return {
            "accounts": [
                {"label": label, "row_count": int(count), "last_import_at": last}
                for label, count, last in rows
            ]
        }

    def search_candidates(
        self, row_id: int, *, query: str, limit: int
    ) -> list[dict[str, object]]:
        row = self._get_row(row_id)
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == _row_transaction_type(row),
            )
            .order_by(
                func.abs(
                    func.julianday(Transaction.date)
                    - func.julianday(row.booking_date.isoformat())
                ),
                Transaction.id,
            )
            .limit(limit)
        )
        needle = query.strip()
        if needle:
            escaped = (
                needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            stmt = stmt.where(Transaction.title.ilike(f"%{escaped}%", escape="\\"))
        reserved_transaction_ids = self._reserved_transaction_ids(exclude_row_id=row.id)
        if reserved_transaction_ids:
            stmt = stmt.where(Transaction.id.not_in(reserved_transaction_ids))
        return [
            self._serialize_transaction(txn, row.booking_date)
            for txn in self.session.scalars(stmt)
        ]

    def accept_suggestion(self, row_id: int) -> int:
        row = self._get_row(row_id)
        self._require_unresolved(row)
        candidates = self._candidate_transactions(
            row, self._reserved_transaction_ids(exclude_row_id=row.id)
        )
        if len(candidates) != 1:
            raise ValueError("Bank row does not have exactly one suggested match")
        self._resolve_matched(row, candidates[0].id)
        self.session.commit()
        return candidates[0].id

    def accept_suggestions(self, row_ids: list[int]) -> list[tuple[int, int]]:
        reserved_transaction_ids = self._reserved_transaction_ids()
        rows = self.session.scalars(
            select(BankStatementRow)
            .where(
                BankStatementRow.user_id == self.user_id,
                BankStatementRow.id.in_(row_ids),
            )
            .order_by(BankStatementRow.booking_date.desc(), BankStatementRow.id.desc())
        ).all()
        accepted: list[tuple[int, int]] = []
        for row in rows:
            if not self._is_unresolved(row):
                continue
            candidates = self._candidate_transactions(row, reserved_transaction_ids)
            if len(candidates) != 1:
                continue
            self._resolve_matched(row, candidates[0].id)
            reserved_transaction_ids.add(candidates[0].id)
            accepted.append((row.id, candidates[0].id))
        self.session.commit()
        return accepted

    def match_transaction(
        self,
        row_id: int,
        transaction_id: int,
        *,
        update_amount_to_bank: bool = False,
        resolution: Literal["matched", "created"] = "matched",
    ) -> int | None:
        row = self._get_row(row_id)
        self._require_unresolved(row)
        stmt = select(Transaction).where(
            Transaction.user_id == self.user_id, Transaction.id == transaction_id
        )
        # Restoring a created row also takes its transaction back out of Trash.
        if resolution == "matched":
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        txn = self.session.scalar(stmt)
        if txn is None:
            raise ValueError("Transaction not found")
        if txn.type != _row_transaction_type(row):
            raise ValueError("Transaction type differs from the bank row")
        if transaction_id in self._reserved_transaction_ids(exclude_row_id=row.id):
            raise ValueError("Transaction is already matched to another bank row")
        if txn.deleted_at is not None:
            TransactionService(self.session, self.user_id).restore(txn.id, commit=False)
        previous_amount_cents = txn.amount_cents
        if update_amount_to_bank:
            self._set_amount_to_bank(txn, row)
        self._resolve_matched(row, transaction_id)
        row.resolution = resolution
        self.session.commit()
        # The amount the bank amount replaced, so the match can be undone.
        if txn.amount_cents == previous_amount_cents:
            return None
        return previous_amount_cents

    def ignore(self, row_id: int, reason: str | None) -> None:
        row = self._get_row(row_id)
        self._require_unresolved(row)
        self._resolve_ignored(row, reason)
        self.session.commit()

    def ignore_open(self, account: str | None) -> list[int]:
        rows = self.session.scalars(
            select(BankStatementRow).where(
                *self._row_conditions(view="open", outcome=None, account=account)
            )
        ).all()
        for row in rows:
            self._resolve_ignored(row, None)
        self.session.commit()
        return [row.id for row in rows]

    def reopen(
        self,
        row_id: int,
        *,
        trash_created_transaction: bool = False,
        expected_resolution: str | None = None,
        expected_transaction_id: int | None = None,
        restore_amount_cents: int | None = None,
    ) -> None:
        self._reopen_row(
            self._get_row(row_id),
            trash_created_transaction=trash_created_transaction,
            expected_resolution=expected_resolution,
            expected_transaction_id=expected_transaction_id,
            restore_amount_cents=restore_amount_cents,
        )
        self.session.commit()

    def reopen_many(self, rows: list[BankRowsReopenItemIn]) -> None:
        by_id = {
            row.id: row
            for row in self.session.scalars(
                select(BankStatementRow).where(
                    BankStatementRow.user_id == self.user_id,
                    BankStatementRow.id.in_([item.row_id for item in rows]),
                )
            )
        }
        for item in rows:
            row = by_id.get(item.row_id)
            if row is None:
                continue
            try:
                self._reopen_row(
                    row,
                    expected_resolution=item.expected_resolution,
                    expected_transaction_id=item.expected_transaction_id,
                )
            except BankRowChangedError:
                continue
        self.session.commit()

    def _reopen_row(
        self,
        row: BankStatementRow,
        *,
        trash_created_transaction: bool = False,
        expected_resolution: str | None = None,
        expected_transaction_id: int | None = None,
        restore_amount_cents: int | None = None,
    ) -> None:
        if (
            expected_resolution is not None and row.resolution != expected_resolution
        ) or (
            expected_transaction_id is not None
            and row.matched_transaction_id != expected_transaction_id
        ):
            raise BankRowChangedError("Bank row changed since this action")
        # An amount edited since the match stays as it is.
        txn = row.matched_transaction
        if (
            restore_amount_cents is not None
            and txn is not None
            and txn.amount_cents == abs(row.amount_cents)
        ):
            self._set_amount(txn, restore_amount_cents)
        if (
            trash_created_transaction
            and row.resolution == "created"
            and row.matched_transaction_id is not None
        ):
            TransactionService(self.session, self.user_id).soft_delete(
                row.matched_transaction_id, commit=False
            )
        row.reviewed_at = None
        row.matched_transaction_id = None
        row.resolution = None
        row.resolved_at = None
        row.ignore_reason = None

    def create_transaction(
        self, row_id: int, data: BankTransactionCreateIn | None = None
    ) -> int:
        row = self._get_row(row_id)
        self._require_unresolved(row)
        # Transaction amounts are euros; other statement currencies would need FX.
        if row.currency != "EUR":
            raise ValueError(
                translate(
                    "Only a EUR bank row can create a transaction; add this {value} payment as a transaction yourself, then match it",
                    value=row.currency,
                )
            )
        title = (
            data.title
            if data is not None
            else (row.payee or row.booking_text or row.purpose or "Bank transaction")[
                :200
            ]
        )
        transaction_date = data.date if data is not None else row.booking_date
        category_id = data.category_id if data is not None else None
        description = (
            (data.notes or data.description) if data is not None else row.purpose
        )
        tag_ids = set(data.tag_ids) if data is not None else set()
        tag_names = list(
            self.session.scalars(
                select(Tag.name)
                .where(Tag.user_id == self.user_id, Tag.id.in_(tag_ids))
                .order_by(Tag.name)
            )
        )
        if len(tag_names) != len(tag_ids):
            raise ValueError("Tag not found")
        txn = TransactionService(self.session, self.user_id).create(
            TransactionIn(
                date=transaction_date,
                occurred_at=datetime.combine(transaction_date, time(12, 0)),
                type=_row_transaction_type(row),
                amount_cents=abs(row.amount_cents),
                category_id=category_id,
                title=title,
                description=description,
                tags=tag_names,
            ),
            source="reconciliation",
            commit=False,
        )
        row.matched_transaction_id = txn.id
        row.reviewed_at = None
        row.resolution = "created"
        row.resolved_at = utc_now()
        row.ignore_reason = None
        self.session.commit()
        return txn.id

    def _resolve_ignored(self, row: BankStatementRow, reason: str | None) -> None:
        now = utc_now()
        row.matched_transaction_id = None
        row.reviewed_at = now
        row.resolution = "ignored"
        row.resolved_at = now
        row.ignore_reason = reason

    def _resolve_matched(self, row: BankStatementRow, transaction_id: int) -> None:
        row.matched_transaction_id = transaction_id
        row.reviewed_at = None
        row.resolution = "matched"
        row.resolved_at = utc_now()
        row.ignore_reason = None

    def _set_amount_to_bank(self, txn: Transaction, row: BankStatementRow) -> None:
        # Transaction amounts are euros; other statement currencies would need FX.
        if row.currency != "EUR":
            raise ValueError(
                "Only a EUR bank amount can replace the transaction amount"
            )
        self._set_amount(txn, abs(row.amount_cents))

    def _set_amount(self, txn: Transaction, amount_cents: int) -> None:
        reimbursements = ReimbursementService(self.session, self.user_id)
        if txn.type == TransactionType.expense:
            if amount_cents < reimbursements.reimbursed_total_for_expense(txn.id):
                raise ValueError("Expense amount cannot be less than reimbursed total")
        elif txn.is_reimbursement:
            if amount_cents < reimbursements.allocated_total_for_reimbursement(txn.id):
                raise ValueError(
                    "Reimbursement amount cannot be less than allocated total"
                )
        txn.amount_cents = amount_cents
        self.session.flush()
        recompute_monthly_rollup_for_date(self.session, self.user_id, txn.date)
        MetricsService(self.session, self.user_id)._invalidate_period_cache(
            Period("transaction", txn.date, txn.date)
        )

    def _reserved_transaction_ids(self, exclude_row_id: int | None = None) -> set[int]:
        stmt = select(BankStatementRow.matched_transaction_id).where(
            BankStatementRow.user_id == self.user_id,
            BankStatementRow.matched_transaction_id.is_not(None),
        )
        if exclude_row_id is not None:
            stmt = stmt.where(BankStatementRow.id != exclude_row_id)
        return set(self.session.scalars(stmt))

    def _existing_hashes(self, hashes: list[str]) -> set[str]:
        if not hashes:
            return set()
        return set(
            self.session.scalars(
                select(BankStatementRow.import_hash).where(
                    BankStatementRow.user_id == self.user_id,
                    BankStatementRow.source == COMMERZBANK_CSV_SOURCE,
                    BankStatementRow.import_hash.in_(hashes),
                )
            )
        )

    def _get_row(self, row_id: int) -> BankStatementRow:
        row = self.session.scalar(
            select(BankStatementRow).where(
                BankStatementRow.user_id == self.user_id,
                BankStatementRow.id == row_id,
            )
        )
        if row is None:
            raise BankRowNotFoundError("Bank row not found")
        return row

    @staticmethod
    def _is_unresolved(row: BankStatementRow) -> bool:
        if row.reviewed_at is not None:
            return False
        # A match to a trashed transaction no longer counts as resolved.
        return row.matched_transaction_id is None or (
            row.matched_transaction is not None
            and row.matched_transaction.deleted_at is not None
        )

    def _require_unresolved(self, row: BankStatementRow) -> None:
        if not self._is_unresolved(row):
            raise BankRowAlreadyResolvedError(
                "Bank row is already resolved; reopen it before choosing another outcome"
            )

    def _candidate_transactions(
        self, row: BankStatementRow, reserved_ids: set[int]
    ) -> list[Transaction]:
        start = row.booking_date - timedelta(days=MATCH_WINDOW_DAYS)
        end = row.booking_date + timedelta(days=MATCH_WINDOW_DAYS)
        # Transaction amounts are euros; a foreign row matches the amount entered in its currency.
        if row.currency == "EUR":
            same_amount = Transaction.amount_cents == abs(row.amount_cents)
        else:
            same_amount = and_(
                Transaction.source_currency_code == row.currency,
                Transaction.source_amount_cents == abs(row.amount_cents),
            )
        stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(
                Transaction.user_id == self.user_id,
                Transaction.deleted_at.is_(None),
                Transaction.type == _row_transaction_type(row),
                same_amount,
                Transaction.date >= start,
                Transaction.date <= end,
            )
        )
        if reserved_ids:
            stmt = stmt.where(Transaction.id.not_in(reserved_ids))
        candidates = list(self.session.scalars(stmt))
        candidates.sort(
            key=lambda txn: (
                abs((txn.date - row.booking_date).days),
                -fuzz.token_set_ratio(
                    row.raw_description.lower(), (txn.title or "").lower()
                ),
                txn.id,
            )
        )
        return candidates

    def _serialize_preview_row(
        self, row: ParsedBankStatementRow, *, duplicate: bool
    ) -> dict[str, object]:
        return {
            "booking_date": row.booking_date.isoformat(),
            "value_date": row.value_date.isoformat() if row.value_date else None,
            "amount_cents": row.amount_cents,
            "currency": row.currency,
            "payee": row.payee,
            "booking_text": row.booking_text,
            "purpose": row.purpose,
            "raw_description": row.raw_description,
            "duplicate": duplicate,
        }

    def _serialize_statement_row(
        self,
        row: BankStatementRow,
        reserved_ids: set[int],
        *,
        trashed_match_is_open: bool = False,
    ) -> tuple[dict[str, object], int | None]:
        if (
            row.matched_transaction_id is not None
            and row.matched_transaction
            and not (
                trashed_match_is_open and row.matched_transaction.deleted_at is not None
            )
        ):
            return (
                {
                    **self._serialize_bank_row_base(row),
                    "status": "matched",
                    "candidate_count": 1,
                    "candidates": [
                        self._serialize_transaction(
                            row.matched_transaction, row.booking_date
                        )
                    ],
                    "suggested_transaction": self._serialize_transaction(
                        row.matched_transaction, row.booking_date
                    ),
                },
                None,
            )
        if row.reviewed_at is not None:
            return (
                {
                    **self._serialize_bank_row_base(row),
                    "status": "reviewed",
                    "candidate_count": 0,
                    "candidates": [],
                    "suggested_transaction": None,
                },
                None,
            )

        candidates = self._candidate_transactions(row, reserved_ids)
        if len(candidates) == 1:
            candidate = candidates[0]
            return (
                {
                    **self._serialize_bank_row_base(row),
                    "status": "suggested",
                    "candidate_count": 1,
                    "candidates": [
                        self._serialize_transaction(candidate, row.booking_date)
                    ],
                    "suggested_transaction": self._serialize_transaction(
                        candidate, row.booking_date
                    ),
                },
                candidate.id,
            )
        status = "ambiguous" if candidates else "missing"
        return (
            {
                **self._serialize_bank_row_base(row),
                "status": status,
                "candidate_count": len(candidates),
                "candidates": [
                    self._serialize_transaction(candidate, row.booking_date)
                    for candidate in candidates
                ],
                "suggested_transaction": None,
            },
            None,
        )

    def _serialize_bank_row_base(self, row: BankStatementRow) -> dict[str, object]:
        return {
            "id": row.id,
            "account_label": row.account_label,
            "booking_date": row.booking_date.isoformat(),
            "value_date": row.value_date.isoformat() if row.value_date else None,
            "amount_cents": row.amount_cents,
            "currency": row.currency,
            "payee": row.payee,
            "booking_text": row.booking_text,
            "purpose": row.purpose,
            "raw_description": row.raw_description,
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "resolution": row.resolution,
            "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
            "ignore_reason": row.ignore_reason,
        }

    def _serialize_transaction(
        self, txn: Transaction, booking_date: date
    ) -> dict[str, object]:
        return {
            "id": txn.id,
            "date": txn.date.isoformat(),
            "type": txn.type.value,
            "amount_cents": txn.amount_cents,
            "signed_amount_cents": txn.amount_cents
            if txn.type == TransactionType.income
            else -txn.amount_cents,
            "title": txn.title,
            "description": txn.description,
            "category": txn.category.name if txn.category else None,
            "category_id": txn.category_id,
            "category_icon": txn.category.icon if txn.category else None,
            "date_delta_days": (booking_date - txn.date).days,
        }

    def _only_in_expenses(
        self, rows: list[BankStatementRow], reserved_transaction_ids: set[int]
    ) -> dict[str, object]:
        if not rows:
            return {"count": 0, "items": []}
        start = min(row.booking_date for row in rows) - timedelta(
            days=MATCH_WINDOW_DAYS
        )
        end = max(row.booking_date for row in rows) + timedelta(days=MATCH_WINDOW_DAYS)
        base_filters = [
            Transaction.user_id == self.user_id,
            Transaction.deleted_at.is_(None),
            Transaction.date >= start,
            Transaction.date <= end,
        ]
        count_stmt = select(func.count(Transaction.id)).where(*base_filters)
        item_stmt = (
            select(Transaction)
            .options(joinedload(Transaction.category))
            .where(*base_filters)
            .order_by(Transaction.date.desc(), Transaction.id.desc())
            .limit(30)
        )
        if reserved_transaction_ids:
            count_stmt = count_stmt.where(
                Transaction.id.not_in(reserved_transaction_ids)
            )
            item_stmt = item_stmt.where(Transaction.id.not_in(reserved_transaction_ids))
        return {
            "count": int(self.session.scalar(count_stmt) or 0),
            "items": [
                self._serialize_transaction(txn, txn.date)
                for txn in self.session.scalars(item_stmt)
            ],
        }
