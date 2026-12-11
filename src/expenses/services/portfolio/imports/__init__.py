"""Depot bookings from a generic CSV or from Consorsbank and ING PDF statements,
and a depot's holdings from Consorsbank's holdings file (Depotübersicht).

Reading an upload never touches the database. `choose_depot` picks the depot it
goes to from the depot numbers its documents name, `bind` keeps the documents
of that depot, `resolve_wkns` finds the ISINs of the holdings file's WKNs,
`preview_import` marks duplicates and counts the entries the ledger will
derive, and `commit_import` stores the bookings and the holdings.

A row the depot already holds from another source (a manual entry, or the
same trade from CSV and PDF) is matched by kind, date, security, shares and
net amount, each stored booking matching one row, and is left out.
"""

import hashlib
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import BinaryIO, Literal

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from expenses.core.clock import utc_now
from expenses.core.localization import translate
from expenses.db.models import (
    Instrument,
    PortfolioAccount,
    PortfolioHoldingSnapshot,
    PortfolioHoldingSnapshotPosition,
    PortfolioTransaction,
)
from expenses.infra.market_data import MarketDataError
from expenses.infra.market_data.consorsbank import Security
from expenses.schemas.portfolio import PortfolioTransactionIn
from expenses.services.portfolio.imports import consorsbank, routing
from expenses.services.portfolio.imports._common import Draft, SkipDocument
from expenses.services.portfolio.imports.generic_csv import parse_csv
from expenses.services.portfolio.imports.holdings_csv import (
    HoldingsFile,
    HoldingsFileError,
    is_holdings_file,
    parse_holdings,
)
from expenses.services.portfolio.imports.pdf import read_statement
from expenses.services.portfolio.imports.upload import (
    MAX_DOCUMENTS,
    UploadRefusedError,
    documents,
)
from expenses.services.portfolio.instruments import InvalidIsinError, normalize_isin
from expenses.services.portfolio.ledger import (
    LedgerError,
    SnapshotPosition,
    check_fields,
    create_snapshot,
    create_transactions,
    delete_snapshot,
    depot_snapshots,
    depot_transactions,
    derive_entries,
    ledger_order,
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
    holdings: HoldingsFile | None
    documents: list[Statement | SkippedDocument]  # in upload order
    # Documents of a type without bookings, such as account statements.
    not_booking_count: int
    # The depot number of each document that names one.
    depot_numbers: list[str]
    # The broker of most statements, to name a new depot.
    bank: str | None
    # WKN → ISIN as the statements print them side by side, from every
    # statement, whichever depot it belongs to; a WKN with two ISINs is left out.
    wkn_pairs: dict[str, str] = field(default_factory=dict)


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
    # The holdings file, when the upload has one for this depot.
    holdings: HoldingsFile | None = None
    wkn_pairs: dict[str, str] = field(default_factory=dict)


# Tries per WKN: Consorsbank's answers sometimes stall until the timeout.
_LOOKUP_ATTEMPTS = 3

# Found; unknown to Consorsbank, so the user enters it; or not looked up,
# because Consorsbank failed to answer, so the user can try again.
IsinLookup = Literal["found", "unknown", "unreachable"]


@dataclass(frozen=True)
class Resolution:
    """The ISIN of a holdings file's WKN, or why there is none."""

    isin: str | None
    # The security's name where the ISIN was found, to show beside the file's.
    name: str | None
    lookup: IsinLookup


@dataclass(frozen=True)
class DerivedCounts:
    """Entries the ledger will derive once the import is stored, new ones only."""

    starting_balances: int
    # The bank holds more or less than the bookings say.
    differences: int
    # Sales larger than the shares held before them.
    missing_shares: int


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
    # The depot has the holdings file already; the import leaves it out.
    holdings_imported: bool
    # None while a holdings row has no ISIN: the counts would be wrong.
    derived: DerivedCounts | None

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
    # The holdings file was stored; its ISINs and date, for the price history.
    holdings: list[str] | None = None
    # What the import stored, so it can be undone.
    transaction_ids: list[int] = field(default_factory=list)
    snapshot_id: int | None = None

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
            errors.append(translate("Row {number}: {exc}", number=number, exc=exc))
    return ParsedImport(account_id, bookings, [], errors)


_BANKS = {"consorsbank_pdf": "Consorsbank", "ing_pdf": "ING"}


def read_upload(csvs: list[bytes], files: list[tuple[str, BinaryIO]]) -> Upload:
    """A CSV file of bookings, a holdings file, and every PDF statement in the
    files and their ZIP archives.

    Documents are read one at a time, and only those whose file name does not
    mark them as a type without bookings. Raises UploadRefusedError.
    """
    held = [content for content in csvs if is_holdings_file(content)]
    plain = [content for content in csvs if not is_holdings_file(content)]
    if len(held) > 1:
        raise UploadRefusedError(translate("Upload one holdings file at a time."))
    if len(plain) > 1:
        raise UploadRefusedError(translate("Upload one CSV file at a time."))
    # Its rows and the statements may be the same trades, which only stored
    # bookings are matched against.
    if plain and files:
        raise UploadRefusedError(translate("Upload a CSV file of bookings on its own."))
    try:
        holdings = parse_holdings(held[0]) if held else None
    except HoldingsFileError as exc:
        raise UploadRefusedError(str(exc)) from exc
    read: list[Statement | SkippedDocument] = []
    pairs: dict[str, str | None] = {}
    not_bookings = 0
    numbers = []
    # Documents that import nothing name the depot only when nothing does.
    unread_numbers = []
    banks: Counter[str] = Counter()
    for document in documents(files):
        kind, name_number = consorsbank.file_name_parts(document.file_name) or (
            None,
            None,
        )
        if kind in consorsbank.NOT_BOOKINGS:
            not_bookings += 1
            unread_numbers += [name_number] if name_number else []
            continue
        if kind in consorsbank.UNSUPPORTED:
            found: Statement | SkippedDocument = SkippedDocument(
                document.file_name,
                translate(consorsbank.UNSUPPORTED[kind]),
                name_number,
            )
        else:
            try:
                statement = read_statement(document.read())
            except SkipDocument as exc:
                found = SkippedDocument(document.file_name, str(exc), name_number)
            else:
                if statement.wkn and not isinstance(statement.draft, SkipDocument):
                    isin = statement.draft.isin
                    pairs[statement.wkn] = (
                        isin if pairs.get(statement.wkn, isin) == isin else None
                    )
                number = statement.depot_number or name_number
                draft = statement.draft
                reason = (
                    str(draft)
                    if isinstance(draft, SkipDocument)
                    else _refusal(document.file_name, statement.source, draft)
                )
                if isinstance(draft, SkipDocument) or reason is not None:
                    found = SkippedDocument(document.file_name, str(reason), number)
                else:
                    banks[_BANKS[statement.source]] += 1
                    found = Statement(
                        document.file_name, statement.source, number, draft
                    )
        if found.depot_number:
            votes = numbers if isinstance(found, Statement) else unread_numbers
            votes.append(found.depot_number)
        read.append(found)
    if holdings is not None:
        numbers.append(holdings.depot_number)
    importable = holdings is not None or any(
        isinstance(found, Statement) for found in read
    )
    if not importable:
        numbers = unread_numbers
    # Only Consorsbank's documents name their depot.
    bank = "Consorsbank" if numbers else next(iter(banks.most_common(1)), (None,))[0]
    return Upload(
        plain[0] if plain else None,
        holdings,
        read,
        not_bookings,
        numbers,
        bank,
        {wkn: isin for wkn, isin in pairs.items() if isin},
    )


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


def _refusal(file_name: str, source: ImportSource, draft: Draft) -> str | None:
    """Why the ledger would refuse a statement's booking; it skips its file,
    not the whole upload."""
    try:
        imported = _imported(file_name, source, 0, draft, {})
        txn = _transaction(0, imported, datetime.min)
        txn.instrument_id = 0 if draft.isin else None
        check_fields(txn)
    except LedgerError as exc:
        return translate("{error} Enter it by hand.", error=translate(str(exc)))
    except ValueError as exc:
        return translate("Unrecognized values: {error}", error=translate(str(exc)))
    return None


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
        # Only Consorsbank's depots have a number; ING's statements name none.
        if target.depot_number and document.source != "consorsbank_pdf":
            skipped.append(
                SkippedDocument(
                    document.file_name,
                    translate(
                        "{bank} statement, not of this depot. Upload it on its own.",
                        bank=_BANKS[document.source],
                    ),
                )
            )
            continue
        # One statement per file, so an equal one elsewhere is a duplicate.
        bookings.append(
            _imported(
                document.file_name, document.source, account_id, document.draft, {}
            )
        )
    holdings = upload.holdings
    if holdings is not None and routing.number_key(holdings.depot_number) != key:
        # A holdings file in the wrong depot would move out all it holds.
        number = routing.number_key(holdings.depot_number)
        others[number] += 1
        endings[number] = routing.number_ending(holdings.depot_number)
        holdings = None
    if holdings is not None:
        skipped += [SkippedDocument(name, reason) for name, reason in holdings.skipped]
    return ParsedImport(
        account_id,
        bookings,
        skipped,
        parsed.errors + (holdings.errors if holdings else []),
        upload.not_booking_count,
        [OtherDepot(endings[key], count) for key, count in others.most_common()],
        holdings,
        upload.wkn_pairs,
    )


def resolve_wkns(
    db: Session,
    user_id: int,
    upload: Upload,
    lookup: Callable[[str], Security | None],
    *,
    budget_secs: float,
) -> dict[str, Resolution]:
    """The ISIN of each WKN of the holdings file: from the upload's statements,
    then from a security of the user's own bookings that has the WKN, then from
    `lookup` (Consorsbank's market data), trying each WKN up to
    `_LOOKUP_ATTEMPTS` times for up to `budget_secs` in all, since its answers
    sometimes stall. Reads only, so no write waits on the network."""
    if upload.holdings is None:
        return {}
    wkns = [row.wkn for row in upload.holdings.rows]
    found = {wkn: upload.wkn_pairs[wkn] for wkn in wkns if wkn in upload.wkn_pairs}
    known: dict[str, set[str]] = defaultdict(set)
    for wkn, isin in db.execute(
        select(Instrument.wkn, Instrument.isin).where(
            Instrument.wkn.in_([wkn for wkn in wkns if wkn not in found]),
            Instrument.id.in_(
                select(PortfolioTransaction.instrument_id).where(
                    PortfolioTransaction.user_id == user_id
                )
            ),
        )
    ):
        known[wkn].add(isin)
    found |= {wkn: isins.pop() for wkn, isins in known.items() if len(isins) == 1}
    names: dict[str, str | None] = {}
    unknown: set[str] = set()
    deadline = time.monotonic() + budget_secs
    for wkn in wkns:
        if wkn in found:
            continue
        security: Security | None = None
        for _ in range(_LOOKUP_ATTEMPTS):
            if time.monotonic() > deadline:
                break
            try:
                security = lookup(wkn)
            except MarketDataError:
                continue
            if security is None:
                unknown.add(wkn)
            break
        if security is None:
            continue
        try:
            found[wkn] = normalize_isin(security.isin)
        except InvalidIsinError:
            unknown.add(wkn)
            continue
        names[found[wkn]] = security.name
    for isin, name in db.execute(
        select(Instrument.isin, Instrument.name).where(
            Instrument.isin.in_(set(found.values()))
        )
    ):
        names[isin] = name or names.get(isin)
    return {
        wkn: Resolution(
            found.get(wkn),
            names.get(found[wkn]) if wkn in found else None,
            "found" if wkn in found else "unknown" if wkn in unknown else "unreachable",
        )
        for wkn in wkns
    }


def preview_import(
    db: Session,
    user_id: int,
    parsed: ParsedImport,
    isins: Mapping[str, str | None] | None = None,
) -> ImportPreview:
    """Mark duplicates, check the new bookings, and count the entries the ledger
    will derive with them and the holdings file (whose WKNs `isins` maps).
    Writes nothing."""
    planned, matched, errors = _plan(db, user_id, parsed)
    holdings_imported = _holdings_imported(db, parsed)
    holdings = None if holdings_imported else parsed.holdings
    resolved = {wkn: isin for wkn, isin in (isins or {}).items() if isin}
    if holdings is not None:
        held = Counter(
            resolved[row.wkn] for row in holdings.rows if row.wkn in resolved
        )
        errors += [
            f"The holdings list {isin} twice" for isin, n in held.items() if n > 1
        ]
    # Rows with errors can't be replayed, and a holdings row without an ISIN
    # would read as a security the bank no longer holds.
    derived = (
        None
        if parsed.errors
        or errors
        or (holdings and any(row.wkn not in resolved for row in holdings.rows))
        else _derived_counts(db, user_id, parsed, planned, holdings, resolved)
    )
    new = {id(imported) for imported, _ in planned}
    rows = [
        PreviewRow(
            imported,
            duplicate=id(imported) not in new and id(imported) not in matched,
            matches_transaction_id=matched.get(id(imported)),
        )
        for imported in parsed.bookings
    ]
    return ImportPreview(
        rows, parsed, parsed.errors + errors, holdings_imported, derived
    )


def commit_import(
    db: Session,
    user_id: int,
    parsed: ParsedImport,
    isins: Mapping[str, str] | None = None,
) -> ImportResult:
    """Store the new bookings, and the holdings file with the ISINs `isins`
    gives its WKNs unless the depot has it. Records the WKNs the statements
    print on their securities. Flushes; the caller commits.

    Raises ImportRejectedError when the preview would show errors or a WKN has
    no ISIN, and LedgerError if the depot changed in between so that a check
    now fails.
    """
    planned, matched, errors = _plan(db, user_id, parsed)
    errors = parsed.errors + errors
    holdings = None if _holdings_imported(db, parsed) else parsed.holdings
    positions = []
    for row in holdings.rows if holdings else []:
        isin = (isins or {}).get(row.wkn)
        if isin is None:
            errors.append(translate("{value}: enter its ISIN", value=row.name))
            continue
        try:
            positions.append(
                SnapshotPosition(normalize_isin(isin), row.quantity_e8, row.cost_cents)
            )
        except InvalidIsinError as exc:
            errors.append(f"{row.name}: {exc}")
    if errors:
        raise ImportRejectedError(errors)
    # In ledger order, so same-day bookings get ids in the order the preview
    # checked.
    stored = create_transactions(
        db,
        user_id,
        [
            (imported.booking, imported.source, imported.import_hash)
            for imported, _ in planned
        ],
    )
    snapshot = None
    if holdings is not None:
        snapshot = create_snapshot(
            db,
            user_id,
            parsed.account_id,
            taken_on=holdings.taken_on,
            source="consorsbank_csv",
            content_hash=holdings.content_hash,
            quantity_decimals=holdings.quantity_decimals,
            positions=positions,
        )
    # Instruments are shared, so only the bank's statements name their WKN.
    for instrument in db.scalars(
        select(Instrument).where(
            Instrument.isin.in_(set(parsed.wkn_pairs.values())),
            Instrument.wkn.is_(None),
        )
    ):
        instrument.wkn = next(
            wkn for wkn, isin in parsed.wkn_pairs.items() if isin == instrument.isin
        )
    db.flush()
    return ImportResult(
        imported=[imported for imported, _ in planned],
        duplicate_count=len(parsed.bookings) - len(planned) - len(matched),
        matched_count=len(matched),
        skipped=parsed.skipped,
        holdings=[position.isin for position in positions] if holdings else None,
        transaction_ids=[txn.id for txn in stored],
        snapshot_id=snapshot.id if snapshot else None,
    )


def _holdings_imported(db: Session, parsed: ParsedImport) -> bool:
    return parsed.holdings is not None and (
        db.scalar(
            select(PortfolioHoldingSnapshot.id).where(
                PortfolioHoldingSnapshot.account_id == parsed.account_id,
                PortfolioHoldingSnapshot.content_hash == parsed.holdings.content_hash,
            )
        )
        is not None
    )


def _derived_counts(
    db: Session,
    user_id: int,
    parsed: ParsedImport,
    planned: list[tuple[ImportedBooking, PortfolioTransaction]],
    holdings: HoldingsFile | None,
    isins: Mapping[str, str],
) -> DerivedCounts:
    """The entries the ledger derives with the import that it doesn't without."""
    stored = depot_transactions(db, parsed.account_id)
    snapshots = depot_snapshots(db, parsed.account_id)
    before = {(entry.id, entry.reason) for entry in derive_entries(stored, snapshots)}
    added = []
    if holdings is not None:
        # The planned bookings' stand-ins, so a security is one instrument.
        instruments = {
            txn.instrument.isin: txn.instrument
            for _, txn in planned
            if txn.instrument is not None
        }
        wanted = {normalize_isin(isins[row.wkn]) for row in holdings.rows}
        for instrument in db.scalars(
            select(Instrument).where(Instrument.isin.in_(wanted - set(instruments)))
        ):
            instruments[instrument.isin] = instrument
        lowest = min([0, *(instrument.id for instrument in instruments.values())])
        for index, isin in enumerate(sorted(wanted - set(instruments)), start=1):
            instruments[isin] = Instrument(id=lowest - index, isin=isin)
        snapshot = PortfolioHoldingSnapshot(
            id=(db.scalar(select(func.max(PortfolioHoldingSnapshot.id))) or 0) + 1,
            user_id=user_id,
            account_id=parsed.account_id,
            taken_on=holdings.taken_on,
            source="consorsbank_csv",
            content_hash=holdings.content_hash,
            quantity_decimals=holdings.quantity_decimals,
        )
        for row in holdings.rows:
            instrument = instruments[normalize_isin(isins[row.wkn])]
            snapshot.positions.append(
                PortfolioHoldingSnapshotPosition(
                    instrument_id=instrument.id,
                    instrument=instrument,
                    quantity_e8=row.quantity_e8,
                    cost_cents=row.cost_cents,
                )
            )
        added.append(snapshot)
    after = derive_entries(
        [*stored, *(txn for _, txn in planned)], [*snapshots, *added]
    )
    new = Counter(
        entry.reason for entry in after if (entry.id, entry.reason) not in before
    )
    return DerivedCounts(
        starting_balances=new["starting_balance"],
        differences=new["not_in_history"] + new["not_at_bank"],
        missing_shares=new["missing_shares"],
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
    created_at = utc_now()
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
    # A sale beyond the shares held is no error: the ledger derives the
    # missing shares (`derive_entries`).
    planned.sort(key=lambda pair: ledger_order(pair[1]))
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


def undo_import(
    db: Session,
    user_id: int,
    account_id: int,
    *,
    transaction_ids: list[int],
    snapshot_id: int | None,
    depot_created: bool,
    depot_number_set: bool,
) -> None:
    """Remove what one import stored in a depot: its bookings, its holdings
    file, the number it gave the depot, and the depot it created once nothing
    is left in it. Never a booking entered by hand. Flushes; the caller
    commits."""
    account = user_account(db, user_id, account_id)
    db.execute(
        delete(PortfolioTransaction).where(
            PortfolioTransaction.user_id == user_id,
            PortfolioTransaction.account_id == account_id,
            PortfolioTransaction.source != "manual",
            PortfolioTransaction.id.in_(transaction_ids),
        )
    )
    if snapshot_id is not None:
        snapshot = db.get(PortfolioHoldingSnapshot, snapshot_id)
        if snapshot is not None and snapshot.account_id == account_id:
            delete_snapshot(db, user_id, snapshot_id)
    if depot_number_set:
        account.depot_number = None
    db.flush()
    holds = (
        select(PortfolioTransaction.id)
        .where(PortfolioTransaction.account_id == account_id)
        .union_all(
            select(PortfolioHoldingSnapshot.id).where(
                PortfolioHoldingSnapshot.account_id == account_id
            )
        )
    )
    if depot_created and db.scalar(holds.limit(1)) is None:
        db.delete(account)
        db.flush()
