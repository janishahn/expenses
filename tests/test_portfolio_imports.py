from datetime import date

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_market_data import _user

from expenses.db.models import Base, Instrument, PortfolioTransaction
from expenses.schemas import PortfolioTransactionIn
from expenses.services.portfolio import imports
from expenses.services.portfolio.imports import consorsbank, generic_csv, ing
from expenses.services.portfolio.imports._common import Draft, SkipDocument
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
    monkeypatch.setattr(
        imports, "read_statement", lambda content: ("ing_pdf", statements[content])
    )
    parsed = imports.read_pdfs(
        iter([("a.pdf", b"refused"), ("b.pdf", b"fine")]), account_id=1
    )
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


def test_pdf_import_reads_statements_and_skips_other_files(db):
    account = _user(db)
    statement = _pdf(ING_SAVINGS_PLAN_BUY)
    files = [
        ("ing.pdf", statement),
        ("consorsbank.pdf", _pdf(CONSORSBANK_BUY)),
        ("copy.pdf", statement),
        ("vorabpauschale.pdf", _pdf(ING_VORABPAUSCHALE)),
        ("notes.pdf", b"not a pdf"),
        (
            "empty.pdf",
            _pdf(
                CONSORSBANK_BUY.replace("ST 12", "ST 0").replace(
                    "80,250000 EUR", "80,250000 USD\nKurswert in EUR 963,00 EUR"
                )
            ),
        ),
        ("other.pdf", _pdf("Musterbank AG\nWertpapierabrechnung Kauf\n")),
    ]
    parsed = imports.read_pdfs(iter(files), account_id=account.id)
    assert [(s.file_name, s.reason) for s in parsed.skipped] == [
        ("notes.pdf", "Not a readable PDF"),
        ("empty.pdf", "Unrecognized values"),
        ("other.pdf", "Not a Consorsbank or ING statement"),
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
