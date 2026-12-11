"""The generic CSV: one booking per row, in the ledger's own fields.

The net amount may be signed or not: the kind signs it, as the booking dialog does.
"""

import csv
import re
from datetime import date, datetime
from io import StringIO

from expenses.core.localization import translate
from expenses.schemas.portfolio import PortfolioTransactionKind
from expenses.services.portfolio.imports._common import Draft, exact, parse_decimal
from expenses.services.portfolio.instruments import normalize_isin

# Normalized header names (lower case, umlauts spelled out, letters and digits only).
_COLUMNS = {
    "date": {"date", "datum"},
    "isin": {"isin"},
    "kind": {"kind", "type", "art", "typ"},
    "quantity": {"quantity", "shares", "stueck", "anzahl", "menge"},
    "price": {"price", "kurs", "preis"},
    "gross": {"gross", "brutto", "kurswert"},
    "fee": {"fee", "fees", "gebuehr", "gebuehren"},
    "tax": {"tax", "taxes", "steuer", "steuern"},
    "net": {"net", "netto", "betrag"},
    "note": {"note", "notes", "notiz"},
    # Optional: keeps equal fills from separate files apart in the import hash.
    "reference": {
        "reference",
        "order",
        "ordernumber",
        "ordernummer",
        "auftragsnummer",
    },
}
_REQUIRED = ("date", "kind", "net")
# The template the import dialog offers: every column, one example per kind the reader takes.
TEMPLATE = (
    "date;isin;kind;quantity;price;gross;fee;tax;net;note;reference\n"
    "2026-01-02;IE00B4L5Y983;buy;10;95,50;955,00;1,50;0;956,50;Savings plan;\n"
    "2026-03-02;IE00B4L5Y983;sell;4;101,25;405,00;1,50;12,30;391,20;;\n"
    "2026-04-15;IE00B4L5Y983;dividend;;;30,00;0;7,91;22,09;;\n"
    "2026-12-31;;fee;;;;12,00;0;12,00;Depot fee;\n"
    "2026-01-05;IE00B4L5Y983;tax;;;;;4,50;4,50;Vorabpauschale;\n"
)
_KINDS: dict[str, PortfolioTransactionKind] = {
    "buy": "buy",
    "kauf": "buy",
    "sell": "sell",
    "verkauf": "sell",
    "dividend": "dividend",
    "dividende": "dividend",
    "fee": "fee",
    "gebuehr": "fee",
    "tax": "tax",
    "steuer": "tax",
    "transferin": "transfer_in",
    "transferout": "transfer_out",
    "split": "split",
}


def parse_csv(
    content: bytes, *, max_rows: int
) -> tuple[list[tuple[int, Draft]], list[str]]:
    """(row number, booking) per data row, and errors that name their row."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError:
            return [], ["The CSV file is neither UTF-8 nor Windows-1252 text"]
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return [], ["The CSV file is empty"]
    delimiter = ";" if lines[0].count(";") >= lines[0].count(",") else ","
    rows = csv.reader(StringIO("\n".join(lines)), delimiter=delimiter, strict=True)
    try:
        header = [_normalize(cell) for cell in next(rows)]
    except csv.Error as exc:
        return [], [f"Row 1: {exc}"]
    columns: dict[str, int] = {}
    for index, cell in enumerate(header):
        name = next((name for name, names in _COLUMNS.items() if cell in names), None)
        if name in columns:
            return [], [f"The CSV file has several columns for {name}"]
        if name is not None:
            columns[name] = index
    missing = [name for name in _REQUIRED if name not in columns]
    if missing:
        optional = [name for name in _COLUMNS if name not in _REQUIRED]
        return [], [
            f"The CSV file needs the columns {', '.join(missing)}. "
            f"Other columns: {', '.join(optional)}"
        ]

    drafts: list[tuple[int, Draft]] = []
    errors: list[str] = []
    number = 1
    try:
        for number, cells in enumerate(rows, start=2):
            if number - 1 > max_rows:
                errors.append(translate("More than {max_rows} rows", max_rows=max_rows))
                break
            # An unquoted 1,005.00 in a comma-separated file splits into cells.
            if len(cells) > len(header):
                errors.append(
                    translate(
                        "Row {number}: more cells than columns; quote values that contain '{delimiter}'",
                        number=number,
                        delimiter=delimiter,
                    )
                )
                continue
            values = {
                name: cells[index].strip() if index < len(cells) else ""
                for name, index in columns.items()
            }
            try:
                drafts.append((number, _draft(values)))
            except ValueError as exc:
                errors.append(translate("Row {number}: {exc}", number=number, exc=exc))
    except csv.Error as exc:
        errors.append(translate("Row {value}: {exc}", value=number + 1, exc=exc))
    if not drafts and not errors:
        errors.append(translate("The CSV file has no rows"))
    return drafts, errors


def _draft(values: dict[str, str]) -> Draft:
    kind = _KINDS.get(_normalize(values["kind"]))
    if kind is None:
        raise ValueError(translate("Unknown kind '{value}'", value=values["kind"]))
    if kind in ("buy", "sell", "dividend") and not values.get("gross"):
        raise ValueError(translate("A {kind} needs its gross amount", kind=kind))
    quantity, price = values.get("quantity", ""), values.get("price", "")
    tax = _amount(values.get("tax", ""), "tax")
    net = exact(parse_decimal(values["net"], "net amount"), 2, "net amount")
    # The kind signs a net amount written without its sign; a written sign must agree.
    signed = values["net"].strip()[:1] in ("-", "+")
    if kind in ("buy", "fee"):
        if signed and net > 0:
            raise ValueError(
                translate(
                    "A {kind}'s net amount is paid, so it cannot be positive", kind=kind
                )
            )
        net = -abs(net)
    elif kind in ("sell", "dividend"):
        if signed and net < 0:
            raise ValueError(
                translate(
                    "A {kind}'s net amount is received, so it cannot be negative",
                    kind=kind,
                )
            )
        net = abs(net)
    elif kind == "tax" and abs(net) == abs(tax):
        # A tax takes its amount; a refund (a negative tax) returns it.
        net = -tax
    return Draft(
        kind=kind,
        occurred_on=_date(values["date"]),
        isin=normalize_isin(values["isin"]) if values.get("isin") else None,
        quantity_e8=exact(parse_decimal(quantity, "quantity"), 8, "quantity")
        if quantity
        else None,
        price_micros=exact(parse_decimal(price, "price"), 6, "price")
        if price
        else None,
        gross_cents=_amount(values.get("gross", ""), "gross amount"),
        fee_cents=_amount(values.get("fee", ""), "fee"),
        tax_cents=tax,
        net_cents=net,
        note=values.get("note") or None,
        reference=values.get("reference", ""),
    )


def _amount(value: str, what: str) -> int:
    return exact(parse_decimal(value, what), 2, what) if value else 0


def _date(value: str) -> date:
    for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    try:
        parsed = datetime.strptime(value, "%d/%m/%Y").date()
    except ValueError:
        raise ValueError(translate("Invalid date '{value}'", value=value)) from None
    # 03/08/2026 is March or August depending on who wrote it.
    if parsed.day <= 12 and parsed.day != parsed.month:
        raise ValueError(
            translate("Ambiguous date '{value}'; write it as YYYY-MM-DD", value=value)
        )
    return parsed


def _normalize(header: str) -> str:
    lowered = header.strip().lower()
    for umlaut, spelled in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        lowered = lowered.replace(umlaut, spelled)
    return re.sub(r"[^a-z0-9]", "", lowered)
