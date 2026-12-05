"""Depot bookings from a generic CSV or from Consorsbank and ING PDF statements.

Reading an upload never touches the database. `choose_depot` picks the depot it
goes to from the depot numbers its documents name, `bind` keeps the documents
of that depot, `preview_import` marks duplicates and checks the depot with the
new bookings, and `commit_import` stores them.

A row the depot already holds from another source (a manual entry, or the
same trade from CSV and PDF) is matched by kind, date, security, shares and
net amount, each stored booking matching one row, and is left out.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import BinaryIO, Literal

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from expenses.db.models import Instrument, PortfolioAccount, PortfolioTransaction
from expenses.schemas import PortfolioTransactionIn
from expenses.services.portfolio.imports import consorsbank, routing
from expenses.services.portfolio.imports._common import Draft, SkipDocument
from expenses.services.portfolio.imports.generic_csv import parse_csv
from expenses.services.portfolio.imports.pdf import read_statement
from expenses.services.portfolio.imports.upload import (
    MAX_DOCUMENTS,
    UploadRefusedError,
    documents,
)
from expenses.services.portfolio.ledger import (
    LedgerError,
    check_fields,
    create_transactions,
    depot_transactions,
    ledger_order,
    replay_depot,
    user_account,
)

__all__ = ["MAX_DOCUMENTS", "UploadRefusedError"]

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
    # The depot the document names, if it names one.
    depot_number: str | None = None


@dataclass(frozen=True)
class Statement:
    """A PDF statement's booking, not yet in a depot."""

    file_name: str
    source: Literal["consorsbank_pdf", "ing_pdf"]
    depot_number: str | None
    draft: Draft


@dataclass(frozen=True)
class Upload:
    """What an upload holds, read without a depot."""

    csv: bytes | None
    documents: list[Statement | SkippedDocument]  # in upload order
    # Documents of a type without bookings, such as account statements.
    not_booking_count: int
    # The depot number of each document that names one.
    depot_numbers: list[str]
    # The broker of most statements, to name a new depot.
    bank: str | None


@dataclass(frozen=True)
class OtherDepot:
    number_ending: str
    document_count: int


@dataclass(frozen=True)
class ParsedImport:
    account_id: int
    bookings: list[ImportedBooking]
    skipped: list[SkippedDocument]
    # Each blocks the commit: unreadable CSV rows and limits.
    errors: list[str]
    not_booking_count: int = 0
    # Documents left out because they name another depot.
    other_depots: list[OtherDepot] = field(default_factory=list)


@dataclass(frozen=True)
class PreviewRow:
    imported: ImportedBooking
    # Already stored, or earlier in this import.
    duplicate: bool
    # The stored booking from another source this row repeats; left out.
    matches_transaction_id: int | None


@dataclass(frozen=True)
class ImportPreview:
    rows: list[PreviewRow]  # in file order
    parsed: ParsedImport
    errors: list[str]  # parse errors, then booking and holdings checks

    @property
    def new_count(self) -> int:
        return sum(
            not row.duplicate and row.matches_transaction_id is None
            for row in self.rows
        )

    @property
    def duplicate_count(self) -> int:
        return sum(row.duplicate for row in self.rows)

    @property
    def matched_count(self) -> int:
        return sum(row.matches_transaction_id is not None for row in self.rows)


@dataclass(frozen=True)
class ImportResult:
    imported: list[ImportedBooking]  # the stored ones, in ledger order
    duplicate_count: int
    matched_count: int
    skipped: list[SkippedDocument]

    @property
    def imported_count(self) -> int:
        return len(self.imported)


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


_BANKS = {"consorsbank_pdf": "Consorsbank", "ing_pdf": "ING"}


def read_upload(csv: bytes | None, files: list[tuple[str, BinaryIO]]) -> Upload:
    """The CSV file and every PDF statement in the files and their ZIP archives.

    Documents are read one at a time, and only those whose file name does not
    mark them as a type without bookings. Raises UploadRefusedError.
    """
    read: list[Statement | SkippedDocument] = []
    not_bookings = 0
    numbers = []
    banks: Counter[str] = Counter()
    for document in documents(files):
        kind, name_number = consorsbank.file_name_parts(document.file_name) or (
            None,
            None,
        )
        if kind in consorsbank.NOT_BOOKINGS:
            not_bookings += 1
            numbers += [name_number] if name_number else []
            continue
        if kind in consorsbank.UNSUPPORTED:
            found: Statement | SkippedDocument = SkippedDocument(
                document.file_name, consorsbank.UNSUPPORTED[kind], name_number
            )
        else:
            try:
                statement = read_statement(document.read())
            except SkipDocument as exc:
                found = SkippedDocument(document.file_name, str(exc), name_number)
            else:
                banks[_BANKS[statement.source]] += 1
                number = statement.depot_number or name_number
                found = (
                    SkippedDocument(document.file_name, str(statement.draft), number)
                    if isinstance(statement.draft, SkipDocument)
                    else Statement(
                        document.file_name, statement.source, number, statement.draft
                    )
                )
        if found.depot_number:
            numbers.append(found.depot_number)
        read.append(found)
    # Only Consorsbank's documents name their depot.
    bank = "Consorsbank" if numbers else next(iter(banks.most_common(1)), (None,))[0]
    return Upload(csv, read, not_bookings, numbers, bank)


def choose_depot(
    db: Session,
    user_id: int,
    upload: Upload,
    *,
    account_id: int | None,
    suggested_account_id: int | None = None,
    new_depot_name: str | None = None,
) -> routing.Target:
    """The depot the upload goes to: the one chosen, else the one its depot
    numbers name, else a proposal (see `routing.choose`)."""
    if account_id is not None:
        user_account(db, user_id, account_id)
    sources: dict[int, set[str]] = defaultdict(set)
    for account_id_, source in db.execute(
        select(PortfolioTransaction.account_id, PortfolioTransaction.source)
        .where(
            PortfolioTransaction.user_id == user_id,
            PortfolioTransaction.source != "manual",
        )
        .distinct()
    ):
        sources[account_id_].add(source)
    depots = [
        routing.Depot(
            id=account.id,
            name=account.name,
            institution=account.institution,
            paper=account.kind == "paper",
            archived=account.archived_at is not None,
            depot_number=account.depot_number,
            import_sources=frozenset(sources[account.id]),
        )
        for account in db.scalars(
            select(PortfolioAccount)
            .where(PortfolioAccount.user_id == user_id)
            .order_by(PortfolioAccount.id)
        )
    ]
    return routing.choose(
        depots,
        upload.depot_numbers,
        upload.bank,
        account_id=account_id,
        suggested_account_id=suggested_account_id,
        new_depot_name=new_depot_name,
    )


def open_depot(db: Session, user_id: int, target: routing.Target) -> PortfolioAccount:
    """The target depot, flushed; a new one is added to the session.

    A real depot without a number takes the target's number. The caller
    commits, or rolls back after a preview.
    """
    if target.account_id is None:
        account = PortfolioAccount(
            user_id=user_id,
            name=target.name,
            kind="real",
            depot_number=target.depot_number,
        )
        db.add(account)
    else:
        account = user_account(db, user_id, target.account_id)
        if account.kind == "real" and account.depot_number is None:
            account.depot_number = target.depot_number
    db.flush()
    return account


def bind(
    upload: Upload, account_id: int, target: routing.Target, *, max_rows: int
) -> ParsedImport:
    """The upload's bookings for the target depot; documents that name
    another depot are left out and counted."""
    key = routing.number_key(target.depot_number) if target.depot_number else None
    others: Counter[str] = Counter()
    endings: dict[str, str] = {}
    parsed = (
        read_csv(upload.csv, account_id=account_id, max_rows=max_rows)
        if upload.csv is not None
        else ParsedImport(account_id, [], [], [])
    )
    bookings, skipped = list(parsed.bookings), []
    for document in upload.documents:
        number = document.depot_number
        if number is not None and routing.number_key(number) != key:
            others[routing.number_key(number)] += 1
            endings[routing.number_key(number)] = routing.number_ending(number)
            continue
        if isinstance(document, SkippedDocument):
            skipped.append(document)
            continue
        try:
            # One statement per file, so an equal one elsewhere is a duplicate.
            imported = _imported(
                document.file_name, document.source, account_id, document.draft, {}
            )
            # A booking the ledger refuses skips its file, not the whole upload.
            txn = _transaction(0, imported, datetime.min)
            txn.instrument_id = 0 if document.draft.isin else None
            check_fields(txn)
            bookings.append(imported)
        except LedgerError as exc:
            skipped.append(
                SkippedDocument(document.file_name, f"{exc} Enter it by hand.")
            )
        except ValueError as exc:
            skipped.append(
                SkippedDocument(document.file_name, f"Unrecognized values: {exc}")
            )
    return ParsedImport(
        account_id,
        bookings,
        skipped,
        parsed.errors,
        upload.not_booking_count,
        [OtherDepot(endings[key], count) for key, count in others.most_common()],
    )


def preview_import(db: Session, user_id: int, parsed: ParsedImport) -> ImportPreview:
    """Mark duplicates and check the depot with the new bookings. Writes nothing."""
    planned, matched, errors = _plan(db, user_id, parsed)
    new = {id(imported) for imported, _ in planned}
    rows = [
        PreviewRow(
            imported,
            duplicate=id(imported) not in new and id(imported) not in matched,
            matches_transaction_id=matched.get(id(imported)),
        )
        for imported in parsed.bookings
    ]
    return ImportPreview(rows, parsed, parsed.errors + errors)


def commit_import(db: Session, user_id: int, parsed: ParsedImport) -> ImportResult:
    """Store the new bookings. Flushes and checks the depot; the caller commits.

    Raises ImportRejectedError when the preview would show errors, and
    LedgerError if the depot changed in between so that a check now fails.
    """
    planned, matched, errors = _plan(db, user_id, parsed)
    errors = parsed.errors + errors
    if errors:
        raise ImportRejectedError(errors)
    # In ledger order, so same-day bookings get ids in the order the preview
    # checked.
    create_transactions(
        db,
        user_id,
        [
            (imported.booking, imported.source, imported.import_hash)
            for imported, _ in planned
        ],
    )
    return ImportResult(
        imported=[imported for imported, _ in planned],
        duplicate_count=len(parsed.bookings) - len(planned) - len(matched),
        matched_count=len(matched),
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
    # imported before. The note stays out, so editing it keeps a row the same,
    # and so does the depot, so a booking moved back still counts as imported.
    payload = "|".join(
        str(value)
        for value in (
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
) -> tuple[
    list[tuple[ImportedBooking, PortfolioTransaction]], dict[int, int], list[str]
]:
    """The new bookings in ledger order, the stored booking each row from
    another source repeats (by the row's `id()`), and what is wrong with them.

    Each new booking comes with an unsaved stand-in for the depot check; it is
    never added to the session.
    """
    user_account(db, user_id, parsed.account_id)
    incoming = {imported.import_hash for imported in parsed.bookings}
    seen = set(
        db.scalars(
            select(PortfolioTransaction.import_hash).where(
                PortfolioTransaction.account_id == parsed.account_id,
                PortfolioTransaction.import_hash.in_(incoming),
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
    stored_bookings = depot_transactions(db, parsed.account_id)
    # Stored bookings by what a row from another source must repeat.
    repeats: dict[tuple, list[PortfolioTransaction]] = defaultdict(list)
    for txn in sorted(stored_bookings, key=lambda txn: txn.id):
        # A stored booking that a row repeats exactly matches no other row.
        if txn.import_hash in incoming:
            continue
        repeats[
            (
                txn.kind,
                txn.occurred_on,
                txn.instrument_id,
                txn.quantity_e8,
                txn.net_cents,
            )
        ].append(txn)

    planned = []
    matched: dict[int, int] = {}
    errors = []
    for imported in parsed.bookings:
        if imported.import_hash in seen:
            continue
        seen.add(imported.import_hash)
        booking = imported.booking
        candidates = repeats[
            (
                booking.kind,
                booking.occurred_on,
                # A new security's stand-in id matches no stored booking.
                stand_ins[booking.isin].id if booking.isin else None,
                booking.quantity_e8,
                booking.net_cents,
            )
        ]
        repeated = next(
            (txn for txn in candidates if txn.source != imported.source), None
        )
        if repeated is not None:
            candidates.remove(repeated)
            matched[id(imported)] = repeated.id
            continue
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
            replay_depot([*stored_bookings] + [txn for _, txn in planned])
        except LedgerError as exc:
            errors.append(str(exc))
    return planned, matched, errors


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
