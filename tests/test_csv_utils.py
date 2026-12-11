from datetime import date, datetime

from hypothesis import example, given, settings
from hypothesis import strategies as st

from expenses.db.models import Category, Transaction, TransactionType
from expenses.schemas.common import MAX_AMOUNT_CENTS
from expenses.services.csv_utils import (
    export_transactions,
    parse_amount,
    parse_csv,
    sanitize_csv_value,
)

# Export prefixes text that could run in a spreadsheet, so it does not read
# back unchanged; the import strips titles and category names.
text = st.text(
    st.characters(exclude_categories=["Cs"], exclude_characters="\x00"), max_size=40
)
plain = text.filter(lambda value: sanitize_csv_value(value) == value)
name = plain.map(str.strip).filter(bool)


@given(
    rows=st.lists(
        st.tuples(
            st.dates(date(1900, 1, 1), date(2199, 12, 31)),
            st.sampled_from(TransactionType),
            st.booleans(),
            st.integers(0, MAX_AMOUNT_CENTS),
            name,
            name,
            plain,
        ),
        max_size=5,
    )
)
# Whitespace in a note is kept, such as Markdown indentation and a hard break.
@example(
    rows=[
        (
            date(2026, 3, 8),
            TransactionType.expense,
            False,
            1_250,
            "Groceries",
            "Coffee",
            "  code block\n\nline with hard break  ",
        )
    ]
)
def test_exported_transactions_import_unchanged(rows) -> None:
    transactions = [
        Transaction(
            date=day,
            occurred_at=datetime.combine(day, datetime.min.time()),
            type=kind,
            is_reimbursement=reimbursement,
            amount_cents=cents,
            category=Category(name=category, type=kind),
            title=title,
            description=description,
        )
        for day, kind, reimbursement, cents, category, title, description in rows
    ]

    parsed, errors = parse_csv(export_transactions(transactions))

    assert errors == []
    assert [
        (
            r.date,
            r.type,
            r.is_reimbursement,
            r.amount_cents,
            r.category,
            r.title,
            r.description or "",
        )
        for r in parsed
    ] == [row[:6] + (row[6],) for row in rows]


def test_parse_csv_enforces_row_limit() -> None:
    csv_content = (
        "Date,Type,IsReimbursement,Amount,Category,Title,Description\n"
        "2026-03-08,expense,0,10.00,Groceries,Coffee,\n"
        "2026-03-09,expense,0,11.00,Groceries,Lunch,\n"
    )

    rows, errors = parse_csv(csv_content, max_rows=1)

    assert len(rows) == 1
    assert errors == ["CSV row limit exceeded (max 1)"]


# Cells a broken or hostile file may hold: separators, quotes, line breaks, NUL,
# signs and currency marks, numbers in every grouping, impossible dates, a cell
# past the csv module's field limit, and random text.
hostile_cell = st.one_of(
    st.sampled_from(
        [
            "",
            " ",
            ",",
            ";",
            '"',
            '"unclosed',
            "\r\n",
            "\x00",
            "\ufeff",
            "\u2028",
            "-",
            "+-1",
            "€",
            "1.000",
            "1,000",
            "1.234,56",
            "1,234.56",
            "0,005",
            "12,50S",
            "9" * 40,
            "NaN",
            "Infinity",
            "1e5",
            "31.02.2026",
            "2026-02-30",
            "00.00.0000",
            "=SUM(A1)",
            "x" * 140_000,
        ]
    ),
    st.from_regex(r"[-+]?[0-9.,€ ]{0,14}", fullmatch=True),
    st.text(max_size=12),
)


def written_amount(cents: int, style: str) -> str:
    """cents as a person or a bank writes them, with or without grouping."""
    whole, fraction = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    if style == "plain":
        return f"{sign}{whole}.{fraction:02d}"
    if style == "comma":
        return f"{sign}{whole},{fraction:02d} €"
    if style == "german":
        return f"{sign}{whole:,}".replace(",", ".") + f",{fraction:02d}"
    return f"{sign}{whole:,}.{fraction:02d}"


@settings(max_examples=150)
@given(
    rows=st.lists(st.lists(hostile_cell, max_size=9), max_size=6),
    delimiter=st.sampled_from([",", ";", "\t"]),
)
# A cell past the csv module's field limit raised instead of naming its row.
@example(rows=[["x" * 140_000]], delimiter=",")
def test_any_ledger_csv_reads_rows_or_names_their_errors(rows, delimiter) -> None:
    content = (
        "Date,Type,IsReimbursement,Amount,Category,Title,Description\n"
        + "\n".join(delimiter.join(cells) for cells in rows)
    )

    parsed, errors = parse_csv(content, max_rows=5)

    assert all(isinstance(error, str) for error in errors)
    assert all(
        type(row.amount_cents) is int and 0 <= row.amount_cents <= MAX_AMOUNT_CENTS
        for row in parsed
    )


@settings(max_examples=100)
@given(
    amounts=st.lists(
        st.tuples(
            st.integers(0, MAX_AMOUNT_CENTS),
            st.sampled_from(["plain", "comma", "german", "english"]),
        ),
        min_size=1,
        max_size=5,
    ),
    noise=hostile_cell,
)
def test_written_amounts_import_to_the_exact_cent(amounts, noise) -> None:
    content = "Date,Type,IsReimbursement,Amount,Category,Title,Description\n" + "".join(
        f'2026-03-08,expense,0,"{written_amount(cents, style)}",Food,Lunch,\n'
        for cents, style in amounts
    )

    parsed, errors = parse_csv(content)

    assert errors == []
    assert sum(row.amount_cents for row in parsed) == sum(cents for cents, _ in amounts)
    # Any other text is an amount or a clean error.
    try:
        cents = parse_amount(noise, allow_negative=True)
    except ValueError:
        return
    assert type(cents) is int
    assert abs(cents) <= MAX_AMOUNT_CENTS
