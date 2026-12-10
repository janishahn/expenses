import io
import zipfile
from datetime import date

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_csv_utils import hostile_cell, written_amount
from test_market_data import _user

from expenses.db.models import Base, Instrument, PortfolioTransaction
from expenses.infra.market_data import MarketDataError
from expenses.infra.market_data.consorsbank import Security
from expenses.schemas import MAX_AMOUNT_CENTS, MAX_QUANTITY_E8, PortfolioTransactionIn
from expenses.services.portfolio import imports
from expenses.services.portfolio.imports import (
    consorsbank,
    generic_csv,
    holdings_csv,
    ing,
    routing,
)
from expenses.services.portfolio.imports._common import Draft, SkipDocument
from expenses.services.portfolio.imports.pdf import Statement
from expenses.services.portfolio.imports.upload import MAX_DOCUMENTS, MAX_PDF_BYTES
from expenses.services.portfolio.imports.upload import documents as upload_documents
from expenses.services.portfolio.ledger import create_transaction, depot_shortfalls

SAP = "DE0007164600"
APPLE = "US0378331005"
WORLD = "IE00B4L5Y983"


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    event.listen(
        engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    with sessionmaker(engine, autoflush=False, expire_on_commit=False)() as session:
        yield session


def _upload(*files: tuple[str, bytes]) -> imports.Upload:
    return imports.read_upload(
        [], [(name, io.BytesIO(content)) for name, content in files]
    )


def _bound(upload: imports.Upload, account_id: int) -> imports.ParsedImport:
    return imports.bind(
        upload, account_id, routing.Target(account_id, "Depot", None, ""), max_rows=100
    )


def _zip(*entries: tuple[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            method = zipfile.ZIP_BZIP2 if name == "packed.pdf" else None
            archive.writestr(name, content, compress_type=method)
    return buffer.getvalue()


def _stored(db: Session) -> list[PortfolioTransaction]:
    return list(
        db.scalars(select(PortfolioTransaction).order_by(PortfolioTransaction.id))
    )


def test_csv_import_previews_commits_and_ignores_a_reimport(db):
    account = _user(db)
    content = (
        "Datum;ISIN;Art;Stück;Kurs;Brutto;Gebühr;Steuer;Netto;Notiz\n"
        f"02.01.2026;{SAP};Kauf;10;100,00;1.000,00;5,00;0;-1.005,00;Erster Teil\n"
        # The kind signs a net amount written without its sign.
        f"02.01.2026;{SAP};Kauf;10;100,00;1.000,00;5,00;0;1.005,00;\n"
        f"10.03.2026;{SAP};Verkauf;5;120,5;602,50;5,00;10,00;587,50;\n"
        f"15.04.2026;{SAP};Dividende;;;30,00;;7,91;22,09;\n"
        "31.12.2026;;Gebühr;;;;12,00;;12,00;Depotgebühr\n"
        "31.12.2026;;Steuer;;;;;4,50;4,50;Vorabpauschale\n"
    ).encode("cp1252")
    parsed = imports.read_csv(content, account_id=account.id, max_rows=100)

    preview = imports.preview_import(db, account.user_id, parsed)
    assert preview.errors == []
    assert (preview.new_count, preview.duplicate_count) == (6, 0)
    imports.commit_import(db, account.user_id, parsed)
    db.commit()

    stored = _stored(db)
    assert [(t.kind, t.quantity_e8, t.net_cents, t.note) for t in stored] == [
        ("buy", 10 * 10**8, -100_500, "Erster Teil"),
        ("buy", 10 * 10**8, -100_500, None),
        ("sell", 5 * 10**8, 58_750, None),
        ("dividend", None, 2_209, None),
        ("fee", None, -1_200, "Depotgebühr"),
        ("tax", None, -450, "Vorabpauschale"),
    ]
    assert stored[2].price_micros == 120_500_000
    assert {t.source for t in stored} == {"csv"}
    # The equal buys are two bookings with their own hashes.
    assert len({t.import_hash for t in stored}) == 6
    assert db.scalar(select(Instrument.symbol_status)) == "pending"

    again = imports.read_csv(content, account_id=account.id, max_rows=100)
    assert imports.preview_import(db, account.user_id, again).duplicate_count == 6
    assert imports.commit_import(db, account.user_id, again).imported_count == 0
    assert len(_stored(db)) == 6


def test_the_csv_template_imports_one_booking_per_kind(db):
    account = _user(db)
    parsed = imports.read_csv(
        generic_csv.TEMPLATE.encode(), account_id=account.id, max_rows=100
    )
    preview = imports.preview_import(db, account.user_id, parsed)
    assert preview.errors == []
    assert [row.imported.booking.net_cents for row in preview.rows] == [
        -95_650,
        39_120,
        2_209,
        -1_200,
        -450,
    ]


def test_csv_errors_name_their_row_and_block_the_commit(db):
    account = _user(db)
    content = (
        "date,isin,kind,quantity,price,gross,fee,tax,net\n"
        f"2026-01-02,{APPLE},buy,1.500,100.00,150.00,0,0,-150.00\n"
        "2026-01-03,US0378331006,buy,1,100,100,0,0,-100\n"
        f"2026-01-04,{APPLE},swap,1,100,100,0,0,-100\n"
        "2026-01-05,,fee,,,10,0,0,-10\n"
        f'2026-01-06,{APPLE},buy,"1,000.5",10.00,"10,005.00",0,0,"-10,005.00"\n'
    ).encode()
    parsed = imports.read_csv(content, account_id=account.id, max_rows=100)

    errors = imports.preview_import(db, account.user_id, parsed).errors
    assert [error.split(":")[0] for error in errors] == [
        "Row 2",
        "Row 3",
        "Row 4",
        "Row 5",
    ]
    assert "Ambiguous quantity '1.500'" in errors[0]
    assert "with no gross amount" in errors[3]
    assert parsed.bookings[-1].booking.quantity_e8 == 100_050_000_000
    with pytest.raises(imports.ImportRejectedError):
        imports.commit_import(db, account.user_id, parsed)
    assert _stored(db) == []

    too_long = imports.read_csv(content, account_id=account.id, max_rows=2)
    assert too_long.errors[-1] == "More than 2 rows"

    two_nets = "Datum;Art;Betrag;Netto\n01.02.2026;Dividende;10,00;8,00\n".encode()
    assert imports.read_csv(two_nets, account_id=account.id, max_rows=10).errors == [
        "The CSV file has several columns for net"
    ]
    # Equal fills from separate files stay apart by their order numbers.
    fills = [
        f"date;isin;kind;quantity;price;gross;net;order_number\n"
        f"2026-01-02;{SAP};buy;1;100;100;-100;{order}\n".encode()
        for order in ("A-1", "A-2")
    ]
    hashes = {
        imports.read_csv(fill, account_id=account.id, max_rows=10)
        .bookings[0]
        .import_hash
        for fill in fills
    }
    assert len(hashes) == 2

    no_gross = f"Datum;ISIN;Art;Steuer;Netto\n01.02.2026;{SAP};Dividende;2;8\n"
    assert imports.read_csv(
        no_gross.encode(), account_id=account.id, max_rows=10
    ).errors == ["Row 2: A dividend needs its gross amount"]

    # A written sign that contradicts the kind is refused, not flipped.
    wrong_sign = (
        "date;isin;kind;quantity;price;gross;fee;net\n"
        f"2026-01-02;{SAP};sell;1;2;2;7;-5\n"
        f"2026-01-02;{SAP};buy;1;100;100;0;+100\n"
    )
    assert imports.read_csv(
        wrong_sign.encode(), account_id=account.id, max_rows=10
    ).errors == [
        "Row 2: A sell's net amount is received, so it cannot be negative",
        "Row 3: A buy's net amount is paid, so it cannot be positive",
    ]


@pytest.mark.parametrize(
    ("row", "error"),
    [
        # An unquoted English amount splits at its thousands separator.
        (f"2026-01-02,{APPLE},buy,1,1005,1005.00,0,-1,005.00", "more cells"),
        (f'2026-01-02,{APPLE},buy,1,10,10,0,"-10', "unexpected end"),
        (f"03/08/2026,{APPLE},buy,1,10,10,0,-10", "Ambiguous date '03/08/2026'"),
    ],
)
def test_csv_rows_that_dont_fit_the_columns_are_errors(row, error):
    content = f"date,isin,kind,quantity,price,gross,fee,net\n{row}\n"
    parsed = imports.read_csv(content.encode(), account_id=1, max_rows=10)
    assert parsed.bookings == []
    assert parsed.errors[0].startswith("Row 2: ")
    assert error in parsed.errors[0]


@settings(max_examples=150)
@given(
    header=st.sampled_from(
        [
            generic_csv.TEMPLATE.split("\n", 1)[0],
            "date,kind,net",
            "Datum;Art;Betrag",
            "",
        ]
    ),
    rows=st.lists(st.lists(hostile_cell, max_size=11), max_size=6),
    delimiter=st.sampled_from([";", ","]),
    encoding=st.sampled_from(["utf-8", "cp1252", "utf-16"]),
    tail=st.binary(max_size=16),
    fees=st.lists(
        st.tuples(
            st.integers(0, 10**12), st.sampled_from(["plain", "german", "english"])
        ),
        min_size=1,
        max_size=4,
    ),
)
def test_any_bookings_csv_reads_rows_or_names_their_errors(
    header, rows, delimiter, encoding, tail, fees
):
    text = "\n".join([header, *(delimiter.join(cells) for cells in rows)])

    parsed = imports.read_csv(
        text.encode(encoding, errors="replace") + tail, account_id=1, max_rows=5
    )

    assert all(isinstance(error, str) for error in parsed.errors)
    assert all(
        type(value) is int
        for booking in parsed.bookings
        for value in (booking.gross_cents, booking.fee_cents, booking.net_cents)
    )
    # Well-formed fees among them import to the exact cent.
    content = "date;kind;net\n" + "".join(
        f'2026-12-31;fee;"{written_amount(cents, style)}"\n' for cents, style in fees
    )
    drafts, errors = generic_csv.parse_csv(content.encode(), max_rows=10)
    assert errors == []
    assert sum(draft.net_cents for _, draft in drafts) == -sum(c for c, _ in fees)


# Whole numbers as Consorsbank writes them, such as 1.234,56, up to far past
# what the ledger stores.
german_number = st.tuples(st.integers(0, 10**22), st.integers(0, 99)).map(
    lambda parts: f"{parts[0]:,}".replace(",", ".") + f",{parts[1]:02d}"
)


@settings(max_examples=100)
@given(
    position=st.tuples(
        hostile_cell,
        st.one_of(st.just("716460"), hostile_cell),
        st.one_of(german_number, hostile_cell),
        st.one_of(german_number, hostile_cell),
    ),
    depot=st.one_of(st.just("123456789"), hostile_cell),
    day=st.one_of(st.just("05.12.2026"), hostile_cell),
    cut=st.integers(0, 2000),
)
# A cost past what the ledger stores read as a position.
@example(
    position=("", "716460", "0,01", "10.000.000.000,01"),
    depot="123456789",
    day="05.12.2026",
    cut=0,
)
def test_any_holdings_file_reads_or_is_refused(position, depot, day, cut):
    content = holdings_file(position, depot=depot, day=day)

    for candidate in (content, content[:cut]):
        try:
            parsed = holdings_csv.parse_holdings(candidate)
        except holdings_csv.HoldingsFileError:
            continue
        # Within what the ledger stores.
        assert all(
            0 < row.quantity_e8 <= MAX_QUANTITY_E8
            and 0 <= row.cost_cents <= MAX_AMOUNT_CENTS
            for row in parsed.rows
        )


def test_a_row_repeating_a_booking_from_another_source_is_left_out(db):
    account = _user(db)
    manual = create_transaction(
        db,
        account.user_id,
        PortfolioTransactionIn(
            account_id=account.id,
            kind="buy",
            occurred_on=date(2026, 2, 2),
            isin=SAP,
            quantity_e8=10 * 10**8,
            price_micros=100_000_000,
            gross_cents=100_000,
            net_cents=-100_000,
        ),
    )
    db.commit()
    # The same trade twice in the file: the manual booking matches one row,
    # the other is a second fill. A different price still matches.
    content = (
        "date;isin;kind;quantity;price;gross;net\n"
        f"2026-02-02;{SAP};buy;10;100,01;1000;-1000\n"
        f"2026-02-02;{SAP};buy;10;100;1000;-1000\n"
        f"2026-02-02;{SAP};buy;10;100;1000;-1001\n"
    ).encode()
    parsed = imports.read_csv(content, account_id=account.id, max_rows=100)
    preview = imports.preview_import(db, account.user_id, parsed)
    assert [(row.duplicate, row.matches_transaction_id) for row in preview.rows] == [
        (False, manual.id),
        (False, None),
        (False, None),
    ]
    assert (preview.new_count, preview.matched_count) == (2, 1)
    result = imports.commit_import(db, account.user_id, parsed)
    db.commit()
    assert (result.imported_count, result.matched_count) == (2, 1)

    # Again: the first row still matches the manual booking, the stored rows
    # are plain duplicates.
    again = imports.preview_import(
        db,
        account.user_id,
        imports.read_csv(content, account_id=account.id, max_rows=100),
    )
    assert [row.duplicate for row in again.rows] == [False, True, True]
    assert again.matched_count == 1


def test_a_stored_booking_its_own_row_repeats_matches_no_other_row(db):
    account = _user(db)
    header = "date;isin;kind;quantity;price;gross;net;reference\n"
    fill = f"2026-02-02;{SAP};buy;2,5;100;250;-250;"
    first = imports.read_csv(
        f"{header}{fill}A\n".encode(), account_id=account.id, max_rows=10
    )
    imports.commit_import(db, account.user_id, first)
    # As if it came from a statement with the same order number.
    _stored(db)[0].source = "consorsbank_pdf"
    db.commit()
    # The stored fill again, and an equal second fill, in either order.
    for order, expected in (
        ("AB", [(True, None), (False, None)]),
        ("BA", [(False, None), (True, None)]),
    ):
        both = imports.read_csv(
            (header + "".join(f"{fill}{ref}\n" for ref in order)).encode(),
            account_id=account.id,
            max_rows=10,
        )
        preview = imports.preview_import(db, account.user_id, both)
        assert [
            (row.duplicate, row.matches_transaction_id) for row in preview.rows
        ] == expected


def test_a_tax_of_a_new_security_never_matches_a_tax_without_one(db):
    account = _user(db)
    create_transaction(
        db,
        account.user_id,
        PortfolioTransactionIn(
            account_id=account.id,
            kind="tax",
            occurred_on=date(2026, 1, 2),
            tax_cents=500,
            net_cents=-500,
        ),
    )
    db.commit()
    content = f"date;isin;kind;tax;net\n2026-01-02;{WORLD};tax;5;-5\n".encode()
    parsed = imports.read_csv(content, account_id=account.id, max_rows=10)
    preview = imports.preview_import(db, account.user_id, parsed)
    assert (preview.new_count, preview.matched_count) == (1, 0)


def test_a_statement_the_ledger_refuses_skips_only_its_file(monkeypatch):
    statements = {
        b"refused": Draft(
            kind="buy", occurred_on=date(2026, 3, 2), isin=SAP, net_cents=5
        ),
        b"fine": Draft(
            kind="tax",
            occurred_on=date(2026, 1, 2),
            isin=None,
            tax_cents=923,
            net_cents=-923,
        ),
    }
    # The refused one names a depot, but doesn't choose it.
    monkeypatch.setattr(
        imports,
        "read_statement",
        lambda content: Statement(
            "consorsbank_pdf",
            "987654321" if content == b"refused" else None,
            statements[content],
        ),
    )
    upload = _upload(("a.pdf", b"refused"), ("b.pdf", b"fine"))
    assert upload.depot_numbers == []
    target = routing.Target(1, "Depot", "987654321", "")
    parsed = imports.bind(upload, 1, target, max_rows=100)
    assert [booking.origin for booking in parsed.bookings] == ["b.pdf"]
    assert [(s.file_name, s.reason) for s in parsed.skipped] == [
        ("a.pdf", "A buy needs a quantity. Enter it by hand.")
    ]


def test_preview_checks_holdings_in_ledger_order(db):
    account = _user(db)
    create_transaction(
        db,
        account.user_id,
        PortfolioTransactionIn(
            account_id=account.id,
            kind="buy",
            occurred_on=date(2026, 2, 2),
            isin=SAP,
            quantity_e8=10 * 10**8,
            price_micros=100_000_000,
            gross_cents=100_000,
            net_cents=-100_000,
        ),
    )
    db.commit()
    header = "date;isin;kind;quantity;price;gross;net\n"
    # A same-day sell before its buy in the file, and a buy on the day of the
    # stored one: the ledger orders both.
    fine = (
        header + f"2026-02-03;{SAP};sell;15;110;1650;1650\n"
        f"2026-02-03;{SAP};buy;5;100;500;-500\n"
        f"2026-02-02;{SAP};buy;1;100;100;-100\n"
    ).encode()
    parsed = imports.read_csv(fine, account_id=account.id, max_rows=100)
    assert imports.preview_import(db, account.user_id, parsed).errors == []

    # A sale beyond the shares held never blocks: it gets missing shares.
    short = (header + f"2026-02-04;{APPLE};sell;5;100;500;500\n").encode()
    parsed = imports.read_csv(short, account_id=account.id, max_rows=100)
    assert imports.preview_import(db, account.user_id, parsed).errors == []
    imports.commit_import(db, account.user_id, parsed)
    db.commit()
    [sale] = [txn for txn in _stored(db) if txn.kind == "sell"]
    assert depot_shortfalls(db, {account.id}) == {sale.id: 5 * 10**8}


CONSORSBANK_BUY = f"""Consorsbank
ORDERABRECHNUNG
KAUF AM 02.03.2026 UM 10:15:00 XETRA NR. 555000111.001
Datum: 02.03.2026
Bezeichnung WKN ISIN
MUSTER AG NAMENS-AKTIEN O.N. 716460 {SAP}
Einheit Umsatz ST 12
Preis pro Anteil 80,250000 EUR
Kurswert 963,00 EUR
Provision 4,95 EUR
Handelsplatzgebühr 1,50 EUR
zulasten Konto-Nr. 1234567890 969,45 EUR
"""

CONSORSBANK_FOREIGN_BUY = f"""Consorsbank
ORDERABRECHNUNG
KAUF AM 04.03.2026 UM 16:00:00 NEW YORK NR. 555000112.001
Wertpapier WKN ISIN
MUSTER INC. 865985 {APPLE}
Einheit Umsatz
ST 10,00000
Kurs 20,000000 USD P.ST.
Kurswert USD 200,00
umger. zum Devisenkurs USD 1,250000 EUR 160,00
Provision EUR 5,00
Wert 06.03.2026 EUR 165,00
"""

# Amounts may sit on the line above their label.
CONSORSBANK_DIVIDEND = f"""Consorsbank
Dividendengutschrift
Datum: 21.03.2026
Wertpapierbezeichnung WKN ISIN
MUSTER INC. 865985 {APPLE}
Bestand
40 Stück
Dividende pro Stück 0,26 USD Schlusstag 10.03.2026
Brutto in USD 10,40 USD
abzgl. Quellensteuer 15,00 % von 10,40 USD 1,56 USD
Devisenkurs 1,040000 USD / EUR
10,00 EUR
Brutto in EUR
Quellensteuer in EUR 1,50 EUR
abzgl. Kapitalertragsteuer 25,00 % von 1,00 EUR 0,25 EUR
abzgl. Solidaritätszuschlag 5,50 % von 0,25 EUR 0,01 EUR
Netto in EUR 8,24 EUR
Netto in USD zugunsten IBAN DE00 1234 8,57 USD
Valuta 20.03.2026 BIC TESTDEFFXXX
Anrechenbare Quellensteuer 15,00 % von 10,40 USD 1,50 EUR
"""

ING_JOINT_SELL = f"""ING-DiBa AG
Wertpapierabrechnung Verkauf
Ordernummer 77700011.001
ISIN (WKN) {SAP} (716460)
Nominale Stück 10,00
Kurs EUR 100,00
Ausführungstag / -zeit 05.05.2026 um 12:00:00 Uhr
Kurswert EUR 1.000,00
KapSt anteilig 50,00 % 25,00% EUR 20,00
Solidaritätszuschlag 5,50 % EUR 1,10
KapSt anteilig 50,00 % 25,00% EUR 20,00
Solidaritätszuschlag 5,50 % EUR 1,10
Provision EUR 5,00
Endbetrag zu Ihren Gunsten EUR 952,80
Valuta 07.05.2026
Steuernummer: 000 000
"""

ING_SAVINGS_PLAN_BUY = f"""ING-DiBa AG
Wertpapierabrechnung Kauf aus Sparplan
Ordernummer 77700012.001
ISIN (WKN) {SAP} (716460)
Wertpapierbezeichnung BNP Paribas Easy Muster
Nominale Stück 2,50
Kurs EUR 120,00
Ausführungstag 02.06.2026
Kurswert EUR 300,00
Provision EUR 1,75
Endbetrag zu Ihren Lasten EUR 301,75
Valuta 04.06.2026
"""

ING_FOREIGN_DIVIDEND = f"""ING-DiBa AG
Dividendengutschrift
ISIN (WKN) {APPLE} (865985)
Nominale 40,00 Stück
Zahltag 15.05.2026
Brutto USD 10,40
QuSt 15,00 % (EUR 1,50) USD 1,56
Umg. z. Dev.-Kurs (1,040000) EUR 8,50
Kapitalertragsteuer 25,00% EUR 0,25
Solidaritätszuschlag 5,50% EUR 0,01
Gesamtbetrag zu Ihren Gunsten EUR 8,24
Valuta 15.05.2026
"""

ING_VORABPAUSCHALE = f"""ING-DiBa AG
Ertragsgutschrift
ISIN (WKN) {WORLD} (A0RPWH)
Nominale 100,00 Stück
Vorabpauschale per Stück 0,50 EUR
Kapitalertragsteuer 25,00% EUR 8,75
Solidaritätszuschlag 5,50% EUR 0,48
Gesamtbetrag zu Ihren Lasten EUR - 9,23
Valuta 02.01.2026
"""


@pytest.mark.parametrize(
    ("parse", "text", "expected"),
    [
        (
            consorsbank.parse,
            CONSORSBANK_BUY,
            Draft(
                kind="buy",
                occurred_on=date(2026, 3, 2),
                isin=SAP,
                quantity_e8=12 * 10**8,
                price_micros=80_250_000,
                gross_cents=96_300,
                fee_cents=645,
                net_cents=-96_945,
                reference="555000111.001",
            ),
        ),
        (
            consorsbank.parse,
            CONSORSBANK_FOREIGN_BUY,
            Draft(
                kind="buy",
                occurred_on=date(2026, 3, 4),
                isin=APPLE,
                quantity_e8=10 * 10**8,
                price_micros=16_000_000,
                gross_cents=16_000,
                fee_cents=500,
                net_cents=-16_500,
                reference="555000112.001",
            ),
        ),
        (
            consorsbank.parse,
            CONSORSBANK_DIVIDEND,
            Draft(
                kind="dividend",
                occurred_on=date(2026, 3, 20),
                isin=APPLE,
                quantity_e8=40 * 10**8,
                gross_cents=1_000,
                tax_cents=176,
                net_cents=824,
            ),
        ),
        (
            ing.parse,
            ING_JOINT_SELL,
            Draft(
                kind="sell",
                occurred_on=date(2026, 5, 5),
                isin=SAP,
                quantity_e8=10 * 10**8,
                price_micros=100_000_000,
                gross_cents=100_000,
                fee_cents=500,
                tax_cents=4_220,
                net_cents=95_280,
                reference="77700011.001",
            ),
        ),
        (
            ing.parse,
            ING_FOREIGN_DIVIDEND,
            Draft(
                kind="dividend",
                occurred_on=date(2026, 5, 15),
                isin=APPLE,
                quantity_e8=40 * 10**8,
                gross_cents=1_000,
                tax_cents=176,
                net_cents=824,
            ),
        ),
        (
            ing.parse,
            ING_VORABPAUSCHALE,
            Draft(
                kind="tax",
                occurred_on=date(2026, 1, 2),
                isin=WORLD,
                tax_cents=923,
                net_cents=-923,
                note="Vorabpauschale",
            ),
        ),
    ],
)
def test_statements_read_into_bookings(parse, text, expected):
    assert parse(text) == expected


@pytest.mark.parametrize(
    ("parse", "text", "reason"),
    [
        (consorsbank.parse, "STORNO\n" + CONSORSBANK_DIVIDEND, "Cancellation"),
        (
            consorsbank.parse,
            CONSORSBANK_BUY.replace("Kurswert 963,00", "Kurswert 9,63"),
            "isn't quantity × price",
        ),
        (
            consorsbank.parse,
            f"Consorsbank\nVorabpauschale\n{WORLD}\nValuta 02.01.2026\n",
            "Vorabpauschale without tax",
        ),
        (
            # The dividend prints its amount above its label.
            consorsbank.parse,
            CONSORSBANK_BUY + f"Dividendengutschrift\n{SAP}\nBrutto 10,00 EUR\n"
            "10,00 EUR\nNetto zugunsten IBAN DE00 1234\nValuta 20.03.2026\n",
            "Several statements in one file",
        ),
        (
            ing.parse,
            ING_JOINT_SELL.replace("Provision", "Börsenumsatzsteuer"),
            "Unrecognized tax line: Börsenumsatzsteuer",
        ),
        (
            ing.parse,
            ING_JOINT_SELL.replace("Kurs EUR", "Kurs USD"),
            "Foreign-currency trade without amounts in EUR",
        ),
        (ing.parse, "ING-DiBa AG\nJahresdepotauszug\n", "Unsupported ING document"),
        (
            ing.parse,
            ING_SAVINGS_PLAN_BUY.replace("Lasten", "Gunsten"),
            "A buy whose booked amount goes the other way",
        ),
        (
            ing.parse,
            ING_SAVINGS_PLAN_BUY + ING_SAVINGS_PLAN_BUY.replace("77700012", "77700013"),
            "Several statements in one file",
        ),
        (
            ing.parse,
            ING_SAVINGS_PLAN_BUY + ING_FOREIGN_DIVIDEND.replace(APPLE, SAP),
            "Several statements in one file",
        ),
        (
            ing.parse,
            ING_FOREIGN_DIVIDEND.replace("EUR 8,24", "EUR 1 008,24"),
            "Unrecognized layout",
        ),
    ],
)
def test_statements_without_a_booking_are_skipped(parse, text, reason):
    with pytest.raises(SkipDocument, match=reason):
        parse(text)


def _pdf(text: str) -> bytes:
    """A one-page PDF that prints each line of text in Helvetica."""
    lines = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in text.splitlines()
    ]
    content = "BT /F1 9 Tf 11 TL 40 800 Td\n"
    content += "".join(f"({line}) Tj T*\n" for line in lines) + "ET"
    stream = content.encode("cp1252")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]"
        b" /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
        b" /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(pdf)


def test_pdf_import_reads_statements_and_archives_and_skips_other_files(db):
    account = _user(db)
    statement = _pdf(ING_SAVINGS_PLAN_BUY)
    empty = _pdf(
        CONSORSBANK_BUY.replace("ST 12", "ST 0").replace(
            "80,250000 EUR", "80,250000 USD\nKurswert in EUR 963,00 EUR"
        )
    )
    archive = _zip(
        ("2026/", b""),
        ("2026/consorsbank.pdf", _pdf(CONSORSBANK_BUY)),
        ("copy.pdf", statement),
        ("__MACOSX/._copy.pdf", b"resource fork"),
        ("vorabpauschale.pdf", _pdf(ING_VORABPAUSCHALE)),
        ("notes.pdf", b"not a pdf"),
        ("empty.pdf", empty),
        ("other.pdf", _pdf("Musterbank AG\nWertpapierabrechnung Kauf\n")),
        ("readme.txt", b"hello"),
        ("packed.pdf", b"bzip2"),
        ("../huge.pdf", b"\0" * (MAX_PDF_BYTES + 1)),
        # Types without bookings are counted without being read.
        ("KONTOAUSZUG_VERRECHNUNGSKONTO_123456789_dat20260101_id1.pdf", b"x"),
        ("VERTRAGSRELEVANTE_DOKUMENTE_dat20260101_id2.pdf", b"x"),
        ("KUNDENBELEG_KAPITALMASSNAHME_wkn716460_id3.pdf", b"x"),
    )
    upload = _upload(
        ("ing.pdf", statement), ("archive.zip", archive), ("broken.zip", b"PK..")
    )
    assert upload.not_booking_count == 2
    # Documents that import nothing don't name the depot of those that do.
    target = imports.choose_depot(db, account.user_id, upload, account_id=account.id)
    assert target.depot_number is None
    parsed = imports.bind(upload, account.id, target, max_rows=100)
    assert [(s.file_name, s.reason) for s in parsed.skipped] == [
        ("notes.pdf", "Not a readable PDF"),
        ("empty.pdf", "Unrecognized values"),
        ("other.pdf", "Not a Consorsbank or ING statement"),
        ("readme.txt", "Not a PDF statement"),
        ("packed.pdf", "Packed in an unsupported way"),
        ("huge.pdf", "Larger than 5 MB; not a single statement"),
        (
            "KUNDENBELEG_KAPITALMASSNAHME_wkn716460_id3.pdf",
            "Corporate action: not imported yet; a newer holdings file accounts for it",
        ),
        ("broken.zip", "Not a readable ZIP file"),
    ]

    preview = imports.preview_import(db, account.user_id, parsed)
    assert [row.duplicate for row in preview.rows] == [False, False, True, False]
    result = imports.commit_import(db, account.user_id, parsed)
    db.commit()
    assert (result.imported_count, result.duplicate_count) == (3, 1)
    # Stored in ledger order.
    assert [
        (t.occurred_on, t.kind, t.source, t.fee_cents, t.tax_cents, t.net_cents)
        for t in _stored(db)
    ] == [
        (date(2026, 1, 2), "tax", "ing_pdf", 0, 923, -923),
        (date(2026, 3, 2), "buy", "consorsbank_pdf", 645, 0, -96_945),
        (date(2026, 6, 2), "buy", "ing_pdf", 175, 0, -30_175),
    ]
    assert db.scalar(select(func.count()).select_from(Instrument)) == 2


def _depot(id: int, name: str, number: str | None = None, **flags) -> routing.Depot:
    return routing.Depot(
        id=id,
        name=name,
        institution=flags.get("institution"),
        paper=flags.get("paper", False),
        archived=flags.get("archived", False),
        depot_number=number,
        import_sources=frozenset(flags.get("sources", ())),
    )


A, B = "1123456789", "2987654321"


@pytest.mark.parametrize(
    ("depots", "numbers", "choice", "expected"),
    [
        # The depot with the most common number, over the suggested one.
        (
            [_depot(1, "ING"), _depot(2, "Consors", A)],
            [B, A[1:], A],
            {"suggested_account_id": 1},
            routing.Target(2, "Consors", A, "Consorsbank", True),
        ),
        # Else the only real depot without a number takes it; the full number
        # wins over a file name's nine digits.
        (
            [_depot(1, "Mine"), _depot(2, "Paper", paper=True), _depot(3, "Old", B)],
            [A[1:], A],
            {},
            routing.Target(1, "Mine", A, "Consorsbank"),
        ),
        # Not one holding another bank's imports or naming another bank;
        # manual bookings and the same bank's imports are fine.
        (
            [_depot(1, "Mine", sources={"ing_pdf"}), _depot(2, "Hand")],
            [A],
            {},
            routing.Target(2, "Hand", A, "Consorsbank"),
        ),
        (
            [
                _depot(1, "Broker", sources={"consorsbank_pdf"}),
                _depot(2, "Other", institution="ING"),
            ],
            [A],
            {},
            routing.Target(1, "Broker", A, "Consorsbank"),
        ),
        (
            [
                _depot(1, "Mine", institution="Musterbroker"),
                _depot(2, "Paper", paper=True),
            ],
            [A],
            {},
            routing.Target(None, "Consorsbank", A, "Consorsbank", True),
        ),
        (
            [_depot(1, "ING"), _depot(2, "Paper", paper=True)],
            [A],
            {},
            routing.Target(None, "Consorsbank", A, "Consorsbank", True),
        ),
        (
            [_depot(1, "Mine", sources={"csv"}), _depot(2, "Paper", paper=True)],
            [A],
            {},
            routing.Target(None, "Consorsbank", A, "Consorsbank", True),
        ),
        # Of several, the one named after the bank.
        (
            [_depot(1, "ING"), _depot(2, "Broker", institution="consorsbank")],
            [A[1:]],
            {},
            routing.Target(2, "Broker", A[1:], "Consorsbank"),
        ),
        # Of several without a hint, none: a new depot, which the user confirms.
        (
            [_depot(1, "Mine"), _depot(2, "Hand")],
            [A],
            {},
            routing.Target(None, "Consorsbank", A, "Consorsbank"),
        ),
        # Else a new depot named after the bank, told apart from one so named.
        (
            [_depot(1, "Consorsbank", B), _depot(2, "Paper", paper=True)],
            [A],
            {},
            routing.Target(None, "Consorsbank 6789", A, "Consorsbank 6789", True),
        ),
        # A chosen depot takes the most common number no other depot holds.
        (
            [_depot(1, "Mine"), _depot(2, "Other", A)],
            [A, A, B],
            {"account_id": 1},
            routing.Target(1, "Mine", B, "Consorsbank", True),
        ),
        (
            [_depot(1, "Mine", B)],
            [A],
            {"new_depot_name": "New"},
            routing.Target(None, "New", A, "Consorsbank", True),
        ),
        # Without numbers, the suggested depot, else the first real one.
        (
            [_depot(1, "Paper", paper=True), _depot(2, "Mine"), _depot(3, "Two")],
            [],
            {"suggested_account_id": 3},
            routing.Target(3, "Two", None, "Consorsbank"),
        ),
        (
            [_depot(1, "Paper", paper=True), _depot(2, "Mine"), _depot(3, "Two")],
            [],
            {},
            routing.Target(2, "Mine", None, "Consorsbank"),
        ),
        ([], [], {}, routing.Target(None, "Consorsbank", None, "Consorsbank")),
    ],
)
def test_an_upload_goes_to_the_depot_its_numbers_name(
    depots, numbers, choice, expected
):
    assert (
        routing.choose(
            depots,
            numbers,
            "Consorsbank",
            account_id=choice.get("account_id"),
            suggested_account_id=choice.get("suggested_account_id"),
            new_depot_name=choice.get("new_depot_name"),
        )
        == expected
    )


def test_another_banks_statements_stay_out_of_numbered_depots():
    def choose(depots, suggested):
        return routing.choose(
            depots, [], "ING", account_id=None, suggested_account_id=suggested
        )

    consors = _depot(1, "Consors", A)
    assert choose([consors, _depot(2, "Mine")], 1) == routing.Target(
        2, "Mine", None, "ING"
    )
    assert choose([consors], 1) == routing.Target(None, "ING", None, "ING")
    # Nor one marked as another bank's, nor a paper depot.
    marked = _depot(1, "Broker", institution="Consorsbank")
    paper = _depot(3, "Paper", paper=True)
    assert choose([marked, paper, _depot(2, "Mine")], 1) == routing.Target(
        2, "Mine", None, "ING"
    )
    assert choose([paper], 3) == routing.Target(None, "ING", None, "ING")
    # The bank's own depot stays its own after a CSV import.
    own = _depot(4, "Broker", institution="ING", sources={"csv"})
    assert choose([own, paper], None) == routing.Target(4, "Broker", None, "ING")


def test_documents_of_another_depot_are_counted_and_left_out(db):
    account = _user(db)
    number = "Depotnummer: 1123 456 789\n"
    upload = _upload(
        ("buy.pdf", _pdf(number + CONSORSBANK_BUY)),
        (
            "KAUF_123456789_ord555000112_001_wkn865985.pdf",
            _pdf(CONSORSBANK_FOREIGN_BUY),
        ),
        ("dividend.pdf", _pdf("Depotnummer 2987654321\n" + CONSORSBANK_DIVIDEND)),
        ("VERK_TEIL-_BEZUGSR_987654321_ord1_001_wknA0RPWH.pdf", b"x"),
        ("ing.pdf", _pdf(ING_SAVINGS_PLAN_BUY)),
    )
    target = imports.choose_depot(
        db, account.user_id, upload, account_id=None, suggested_account_id=None
    )
    assert target == routing.Target(account.id, "Depot", "1123456789", "Consorsbank")
    depot = imports.open_depot(db, account.user_id, target)
    assert depot.depot_number == "1123456789"
    parsed = imports.bind(upload, depot.id, target, max_rows=100)
    assert [booking.origin for booking in parsed.bookings] == [
        "buy.pdf",
        "KAUF_123456789_ord555000112_001_wkn865985.pdf",
    ]
    # ING's statements name no depot, so a numbered one never takes them.
    assert [(s.file_name, s.reason) for s in parsed.skipped] == [
        ("ing.pdf", "ING statement, not of this depot. Upload it on its own.")
    ]
    assert parsed.other_depots == [imports.OtherDepot("…4321", 2)]

    # A new depot is named after the bank and holds the number.
    target = routing.Target(None, "Consorsbank", "2987654321", "Consorsbank")
    depot = imports.open_depot(db, account.user_id, target)
    assert (depot.name, depot.kind, depot.depot_number) == (
        "Consorsbank",
        "real",
        "2987654321",
    )


def test_an_upload_of_too_many_documents_is_refused():
    # Folders and the copies macOS adds don't count.
    archive = _zip(
        *(
            entry
            for index in range(MAX_DOCUMENTS)
            for entry in ((f"{index}.pdf", b"x"), (f"__MACOSX/._{index}.pdf", b"x"))
        )
    )
    assert len(upload_documents([("archive.zip", io.BytesIO(archive))])) == 1000
    with pytest.raises(imports.UploadRefusedError, match="at most 1000 documents"):
        _upload(("archive.zip", archive), ("one.pdf", b"x"))
    # A list of entries too large to read is refused before it is read.
    huge = _zip(*((f"{index:0200}.pdf", b"") for index in range(6000)))
    with pytest.raises(imports.UploadRefusedError, match="too many files"):
        _upload(("huge.zip", huge))


# The real export's 20 column names; several end in "Währung".
_HOLDINGS_HEADER = ";".join(
    [
        "Name",
        "WKN",
        "Gattung",
        "Stück/Nominal",
        "Einstandskurs inkl. NK",
        "Einstandskurs inkl. NK Währung/Prozent",
        "Einstandswert",
        "Einstandswert Währung",
        "Kurs",
        "Kurs Währung/Prozent",
        "Datum/Uhrzeit",
        "Handelsplatz",
        "Gesamtwert",
        "Gesamtwert Währung",
        "Entwicklung absolut (Heute)",
        "Entwicklung absolut (Heute) Währung",
        "Entwicklung prozentual (Heute)",
        "Entwicklung absolut (Seit Kauf)",
        "Entwicklung absolut (Seit Kauf) Währung",
        "Entwicklung prozentual (Seit Kauf)",
    ]
)


def holdings_file(
    *rows: tuple[str, str, str, str],
    depot: str = "123456789",
    day: str = "05.12.2026",
    price: str = "10,00",
    currency: str = "EUR",
) -> bytes:
    """A synthetic Depotübersicht: (name, WKN, Stück, Einstandswert) rows."""
    lines = [
        "Depot;Inhaber;Portfolio Ansicht;Exportdatum",
        f"{depot};Erika Muster;Alle Positionen;{day}, 14:03:22",
        "",
        "Gesamtdepot",
        "Gesamtwert;Währung;Entwicklung absolut;Währung",
        "1.234,56;EUR;12,34;EUR",
        "",
        "Positionen",
        _HOLDINGS_HEADER,
    ]
    for name, wkn, quantity, cost in rows:
        lines.append(
            f"{name};{wkn};Aktie;{quantity};9,500000;EUR;{cost};{currency};{price};"
            f"EUR;{day} 17:30:00;Xetra;999,99;EUR;1,00;EUR;0,10;0,01;EUR;0,01"
        )
    return ("﻿" + "\n".join(lines) + "\n").encode()


def test_a_holdings_file_reads_into_positions():
    content = holdings_file(
        ("MUSTER AG", "716460", "12,00", "1.140,50"),
        ("WELT ETF", "a0rpwh", "3,125", "300,00"),
        ("SOLD AG", "514000", "0,00", "0,00"),
    )
    assert holdings_csv.is_holdings_file(content)
    assert not holdings_csv.is_holdings_file(generic_csv.TEMPLATE.encode())
    parsed = holdings_csv.parse_holdings(content)
    assert (parsed.depot_number, parsed.taken_on, parsed.quantity_decimals) == (
        "123456789",
        date(2026, 12, 5),
        3,
    )
    assert parsed.rows == [
        holdings_csv.HoldingsRow("MUSTER AG", "716460", 12 * 10**8, 114_050),
        holdings_csv.HoldingsRow("WELT ETF", "A0RPWH", 312_500_000, 30_000),
    ]
    assert parsed.errors == []
    # Prices change between exports of the same day; the holdings don't.
    again = holdings_csv.parse_holdings(
        holdings_file(
            ("MUSTER AG", "716460", "12,00", "1.140,50"),
            ("WELT ETF", "A0RPWH", "3,125", "300,00"),
            price="11,00",
        )
    )
    assert again.content_hash == parsed.content_hash
    # A bond's Nominal is its face value, not shares: it is left out and listed.
    with_bond = holdings_file(
        ("MUSTER AG", "716460", "12,00", "1.140,50"),
        ("BUND 2030", "113546", "1.000,00", "990,00"),
    ).replace(b"Aktie;1.000,00;9,500000;EUR", b"Anleihe;1.000,00;99,000000;%")
    bond = holdings_csv.parse_holdings(with_bond)
    assert ([row.wkn for row in bond.rows], bond.errors) == (["716460"], [])
    target = routing.Target(1, "Depot", "123456789", "")
    bound = imports.bind(imports.read_upload([with_bond], []), 1, target, max_rows=10)
    assert [(s.file_name, s.reason) for s in bound.skipped] == [
        ("BUND 2030", "Bonds are not supported")
    ]
    # With only bonds, nothing is left to import, so the file is refused.
    only_bond = holdings_file(("BUND 2030", "113546", "1.000,00", "990,00")).replace(
        b"Aktie;1.000,00;9,500000;EUR", b"Anleihe;1.000,00;99,000000;%"
    )
    assert holdings_csv.parse_holdings(only_bond).errors == [
        "No position in this file can be imported"
    ]
    # A stray quote would join rows into one.
    with pytest.raises(holdings_csv.HoldingsFileError, match="not readable"):
        holdings_csv.parse_holdings(
            content.replace(b";Aktie;12,00", b';"Aktie;12,00', 1)
        )
    with pytest.raises(holdings_csv.HoldingsFileError, match="not readable"):
        holdings_csv.parse_holdings(
            content.replace(b"MUSTER AG;", b'"MUSTER AG;', 1).replace(
                b"WELT ETF;", b'"WELT ETF";', 1
            )
        )
    # So would an extra field.
    wide = holdings_csv.parse_holdings(
        content.replace(b";Aktie;12,00", b";Aktie;;12,00", 1)
    )
    assert [error.split(":")[0] for error in wide.errors] == ["MUSTER AG"]
    foreign = holdings_csv.parse_holdings(
        holdings_file(("MUSTER INC", "865985", "1,00", "10,00"), currency="USD")
    )
    assert foreign.errors == ["MUSTER INC: cost in USD; only EUR is read"]
    with pytest.raises(holdings_csv.HoldingsFileError, match="no positions"):
        holdings_csv.parse_holdings(content.split(b"\nPositionen")[0])
    # Cut short after the header, it would store an empty depot.
    with pytest.raises(holdings_csv.HoldingsFileError, match="no positions"):
        holdings_csv.parse_holdings(holdings_file())
    with pytest.raises(holdings_csv.HoldingsFileError, match="currency"):
        holdings_csv.parse_holdings(
            content.replace(
                "Einstandswert;Einstandswert Währung".encode(), b"Einstandswert;Kurs", 1
            )
        )


def test_holdings_wkns_resolve_from_statements_then_securities_then_the_bank(db):
    account = _user(db)
    # Securities give their WKN only to users who booked them.
    db.add(Instrument(isin=WORLD, wkn="A0RPWH", name="World ETF"))
    db.add(Instrument(isin=APPLE, wkn="865985", name="Apple"))
    db.flush()
    create_transaction(
        db,
        account.user_id,
        PortfolioTransactionIn(
            account_id=account.id,
            kind="dividend",
            occurred_on=date(2026, 1, 2),
            isin=WORLD,
            gross_cents=100,
            net_cents=100,
        ),
    )
    upload = imports.read_upload(
        [
            holdings_file(
                ("MUSTER AG", "716460", "12,00", "963,00"),
                ("WELT ETF", "A0RPWH", "3,00", "300,00"),
                ("BANK AG", "514000", "1,00", "10,00"),
                ("UNBEKANNT AG", "999999", "1,00", "10,00"),
                ("FREMD AG", "865985", "1,00", "10,00"),
            )
        ],
        [("buy.pdf", io.BytesIO(_pdf(CONSORSBANK_BUY)))],
    )
    assert upload.wkn_pairs == {"716460": SAP}
    target = imports.choose_depot(db, account.user_id, upload, account_id=account.id)
    parsed = imports.bind(upload, account.id, target, max_rows=100)
    asked = []

    def lookup(wkn: str) -> Security | None:
        asked.append(wkn)
        # The bank's first answer stalls; a second try finds the security.
        if wkn == "514000" and asked.count(wkn) > 1:
            return Security("DE0005140008", "BANK AG")
        if wkn == "999999":
            return None
        raise MarketDataError("timed out")

    resolved = imports.resolve_wkns(db, account.user_id, upload, lookup, budget_secs=10)
    # A failure ends neither the lookup nor the next WKN's.
    assert asked == ["514000", "514000", "999999", *["865985"] * 3]
    assert resolved == {
        "716460": imports.Resolution(SAP, None, "found"),
        "A0RPWH": imports.Resolution(WORLD, "World ETF", "found"),
        "514000": imports.Resolution("DE0005140008", "BANK AG", "found"),
        "999999": imports.Resolution(None, None, "unknown"),
        "865985": imports.Resolution(None, None, "unreachable"),
    }

    # Without a WKN's ISIN the commit is refused; with all of them the
    # holdings and the statement's WKN are stored.
    isins = {wkn: found.isin for wkn, found in resolved.items()}
    preview = imports.preview_import(db, account.user_id, parsed, isins)
    assert preview.derived is None
    with pytest.raises(
        imports.ImportRejectedError, match="UNBEKANNT AG: enter its ISIN"
    ):
        imports.commit_import(db, account.user_id, parsed, {})
    isins |= {"999999": "DE0009999995", "865985": APPLE}
    preview = imports.preview_import(db, account.user_id, parsed, isins)
    # The buy is booked; the four others start from the file.
    assert preview.derived == imports.DerivedCounts(4, 0, 0)
    result = imports.commit_import(db, account.user_id, parsed, isins)
    db.commit()
    assert sorted(result.holdings or []) == sorted(isins.values())
    assert db.scalar(select(Instrument.wkn).where(Instrument.isin == SAP)) == "716460"
    again = imports.preview_import(db, account.user_id, parsed, isins)
    assert (again.holdings_imported, again.new_count, again.derived) == (
        True,
        0,
        imports.DerivedCounts(0, 0, 0),
    )


def test_an_upload_refuses_bookings_csv_with_statements_and_derives_nothing_from_bad_rows(
    db,
):
    account = _user(db)
    csv = (
        f"date;isin;kind;quantity;price;gross;net\n2026-03-02;{SAP};buy;;80;963;-963\n"
    )
    with pytest.raises(imports.UploadRefusedError, match="on its own"):
        imports.read_upload(
            [csv.encode()], [("buy.pdf", io.BytesIO(_pdf(CONSORSBANK_BUY)))]
        )
    # Documents without bookings don't outvote the holdings file's depot.
    statements = _zip(
        *(
            (f"KONTOAUSZUG_VERRECHNUNGSKONTO_987654321_dat2026110{i}_id{i}.pdf", b"x")
            for i in range(3)
        ),
        *(
            (f"KUNDENBELEG_KAPITALMASSNAHME_987654321_wkn716460_id{i}.pdf", b"x")
            for i in range(3)
        ),
    )
    mixed = imports.read_upload(
        [holdings_file(("MUSTER AG", "716460", "1,00", "1,00"))],
        [("archive.zip", io.BytesIO(statements))],
    )
    assert mixed.depot_numbers == ["123456789"]
    # Nor do they send an ING statement to a Consorsbank depot.
    ing = imports.read_upload(
        [],
        [
            ("archive.zip", io.BytesIO(statements)),
            ("sell.pdf", io.BytesIO(_pdf(ING_JOINT_SELL))),
        ],
    )
    assert (ing.depot_numbers, ing.bank) == ([], "ING")
    upload = imports.read_upload([csv.encode()], [])
    preview = imports.preview_import(db, account.user_id, _bound(upload, account.id))
    assert preview.errors
    assert preview.derived is None
