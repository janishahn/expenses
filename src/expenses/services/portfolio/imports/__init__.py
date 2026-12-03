"""Depot bookings from a generic CSV or from Consorsbank and ING PDF statements.

Reading a file never touches the database. `preview_import` marks duplicates
and checks the depot with the new bookings; `commit_import` stores them.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.db.models import Instrument, PortfolioTransaction
from expenses.schemas import PortfolioTransactionIn
from expenses.services.portfolio.imports._common import Draft, SkipDocument
from expenses.services.portfolio.imports.generic_csv import parse_csv
from expenses.services.portfolio.imports.pdf import read_statement
from expenses.services.portfolio.instruments import ensure_instrument
from expenses.services.portfolio.ledger import (
    LedgerError,
    check_fields,
    depot_transactions,
    ledger_order,
    replay_depot,
    user_account,
)

ImportSource = Literal["csv", "consorsbank_pdf", "ing_pdf"]


@dataclass(frozen=True)
class ImportedBooking:
    origin: str  # "Row 4" of the CSV, or the PDF's file name
    source: ImportSource
    booking: PortfolioTransactionIn
    import_hash: str


@dataclass(frozen=True)
class SkippedDocument:
    file_name: str
    reason: str


@dataclass(frozen=True)
class ParsedImport:
    account_id: int
    bookings: list[ImportedBooking]
    skipped: list[SkippedDocument]
    # Each blocks the commit: unreadable CSV rows and limits.
    errors: list[str]


@dataclass(frozen=True)
class PreviewRow:
    imported: ImportedBooking
    # Already stored, or earlier in this import.
    duplicate: bool


@dataclass(frozen=True)
class ImportPreview:
    rows: list[PreviewRow]  # in file order
    skipped: list[SkippedDocument]
    errors: list[str]  # parse errors, then booking and holdings checks

    @property
    def new_count(self) -> int:
        return sum(not row.duplicate for row in self.rows)

    @property
    def duplicate_count(self) -> int:
        return sum(row.duplicate for row in self.rows)


@dataclass(frozen=True)
class ImportResult:
    imported_count: int
    duplicate_count: int
    skipped: list[SkippedDocument]


class ImportRejectedError(ValueError):
    """The import has errors; nothing was stored."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def read_csv(content: bytes, *, account_id: int, max_rows: int) -> ParsedImport:
    drafts, errors = parse_csv(content, max_rows=max_rows)
    bookings = []
    occurrences: dict[str, int] = {}
    for number, draft in drafts:
        try:
            bookings.append(
                _imported(f"Row {number}", "csv", account_id, draft, occurrences)
            )
        except ValueError as exc:
            errors.append(f"Row {number}: {exc}")
    return ParsedImport(account_id, bookings, [], errors)


def read_pdfs(files: Iterable[tuple[str, bytes]], *, account_id: int) -> ParsedImport:
    """One booking per statement; other documents are skipped with a reason.

    Files are read one at a time, so a lazy iterable keeps one in memory.
    """
    bookings = []
    skipped = []
    for file_name, content in files:
        try:
            source, draft = read_statement(content)
            # One statement per file, so an equal one elsewhere is a duplicate.
            bookings.append(_imported(file_name, source, account_id, draft, {}))
        except SkipDocument as exc:
            skipped.append(SkippedDocument(file_name, str(exc)))
        except ValueError as exc:
            skipped.append(SkippedDocument(file_name, f"Unrecognized values: {exc}"))
    return ParsedImport(account_id, bookings, skipped, [])


def preview_import(db: Session, user_id: int, parsed: ParsedImport) -> ImportPreview:
    """Mark duplicates and check the depot with the new bookings. Writes nothing."""
    planned, errors = _plan(db, user_id, parsed)
    new = {id(imported) for imported, _ in planned}
    rows = [
        PreviewRow(imported, duplicate=id(imported) not in new)
        for imported in parsed.bookings
    ]
    return ImportPreview(rows, parsed.skipped, parsed.errors + errors)


def commit_import(db: Session, user_id: int, parsed: ParsedImport) -> ImportResult:
    """Store the new bookings. Flushes and checks the depot; the caller commits.

    Raises ImportRejectedError when the preview would show errors, and
    LedgerError if the depot changed in between so that a check now fails.
    """
    planned, errors = _plan(db, user_id, parsed)
    errors = parsed.errors + errors
    if errors:
        raise ImportRejectedError(errors)
    created_at = datetime.now(UTC).replace(tzinfo=None)
    for imported, _ in planned:
        booking = imported.booking
        txn = _transaction(user_id, imported, created_at)
        txn.instrument_id = (
            ensure_instrument(db, booking.isin).id if booking.isin else None
        )
        db.add(txn)
    # As the ledger does for a single booking: the flush takes SQLite's write
    # lock, so the reload sees every committed booking of the depot.
    db.flush()
    db.expire_all()
    replay_depot(depot_transactions(db, parsed.account_id))
    return ImportResult(
        imported_count=len(planned),
        duplicate_count=len(parsed.bookings) - len(planned),
        skipped=parsed.skipped,
    )


def _imported(
    origin: str,
    source: ImportSource,
    account_id: int,
    draft: Draft,
    occurrences: dict[str, int],
) -> ImportedBooking:
    try:
        booking = PortfolioTransactionIn(
            account_id=account_id,
            kind=draft.kind,
            occurred_on=draft.occurred_on,
            isin=draft.isin,
            quantity_e8=draft.quantity_e8,
            price_micros=draft.price_micros,
            gross_cents=draft.gross_cents,
            fee_cents=draft.fee_cents,
            tax_cents=draft.tax_cents,
            net_cents=draft.net_cents,
            note=draft.note,
        )
    except ValidationError as exc:
        raise ValueError(
            "; ".join(
                f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
                for error in exc.errors()
            )
        ) from None
    # Stored: changing these fields or their format breaks re-imports of files
    # imported before. The note stays out, so editing it keeps a row the same.
    payload = "|".join(
        str(value)
        for value in (
            account_id,
            booking.kind,
            booking.occurred_on.isoformat(),
            booking.isin or "",
            booking.quantity_e8 or "",
            booking.price_micros or "",
            booking.gross_cents,
            booking.fee_cents,
            booking.tax_cents,
            booking.net_cents,
            draft.reference,
        )
    )
    import_hash = hashlib.sha256(payload.encode()).hexdigest()
    # Equal rows in one file are separate bookings, such as two partial fills;
    # the first keeps the plain hash, so a re-import still matches it.
    occurrence = occurrences.get(import_hash, 0) + 1
    occurrences[import_hash] = occurrence
    if occurrence > 1:
        import_hash = hashlib.sha256(f"{import_hash}|{occurrence}".encode()).hexdigest()
    return ImportedBooking(origin, source, booking, import_hash)


def _plan(
    db: Session, user_id: int, parsed: ParsedImport
) -> tuple[list[tuple[ImportedBooking, PortfolioTransaction]], list[str]]:
    """The new bookings in ledger order, and what is wrong with them.

    Each comes with an unsaved stand-in for the depot check; it is never added
    to the session.
    """
    user_account(db, user_id, parsed.account_id)
    hashes = [imported.import_hash for imported in parsed.bookings]
    seen = set(
        db.scalars(
            select(PortfolioTransaction.import_hash).where(
                PortfolioTransaction.user_id == user_id,
                PortfolioTransaction.import_hash.in_(hashes),
            )
        )
    )
    isins = {
        imported.booking.isin for imported in parsed.bookings if imported.booking.isin
    }
    stored = {
        row.isin: row.id
        for row in db.execute(
            select(Instrument.isin, Instrument.id).where(Instrument.isin.in_(isins))
        )
    }
    # Unsaved instruments get ids no stored one has.
    stand_ins = {
        isin: Instrument(id=stored.get(isin, -index), isin=isin)
        for index, isin in enumerate(sorted(isins), start=1)
    }
    # New rows get ids after every stored one, in file order, as inserts will.
    next_id = (db.scalar(select(func.max(PortfolioTransaction.id))) or 0) + 1
    created_at = datetime.now(UTC).replace(tzinfo=None)

    planned = []
    errors = []
    for imported in parsed.bookings:
        if imported.import_hash in seen:
            continue
        seen.add(imported.import_hash)
        txn = _transaction(user_id, imported, created_at)
        txn.id = next_id + len(planned)
        isin = imported.booking.isin
        if isin is not None:
            txn.instrument = stand_ins[isin]
            txn.instrument_id = stand_ins[isin].id
        try:
            check_fields(txn)
        except LedgerError as exc:
            errors.append(f"{imported.origin}: {exc}")
        planned.append((imported, txn))
    planned.sort(key=lambda pair: ledger_order(pair[1]))
    if not errors:
        try:
            replay_depot(
                [*depot_transactions(db, parsed.account_id)]
                + [txn for _, txn in planned]
            )
        except LedgerError as exc:
            errors.append(str(exc))
    return planned, errors


def _transaction(
    user_id: int, imported: ImportedBooking, created_at: datetime
) -> PortfolioTransaction:
    booking = imported.booking
    return PortfolioTransaction(
        user_id=user_id,
        account_id=booking.account_id,
        kind=booking.kind,
        occurred_on=booking.occurred_on,
        quantity_e8=booking.quantity_e8,
        price_micros=booking.price_micros,
        gross_cents=booking.gross_cents,
        fee_cents=booking.fee_cents,
        tax_cents=booking.tax_cents,
        net_cents=booking.net_cents,
        source=imported.source,
        import_hash=imported.import_hash,
        note=booking.note,
        created_at=created_at,
    )
