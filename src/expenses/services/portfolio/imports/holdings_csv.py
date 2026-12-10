"""Consorsbank's Depotübersicht: the depot's holdings on the day of the export.

The file is UTF-8 with `;` between fields: a row of labels (Depot, Inhaber,
Portfolio Ansicht, Exportdatum) over a row of values, a Gesamtdepot block,
then `Positionen`, its header row and one row per security. The holder's name
is never read.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from expenses.core.localization import translate
from expenses.services.portfolio.imports._common import exact, german_decimal

_FIRST_LABELS = ("Depot", "Inhaber")
_WKN = re.compile(r"[A-Z0-9]{6}")
# The most positions a file may list; a depot holds a few dozen.
MAX_POSITIONS = 1000
# The largest whole number the database stores: a snapshot may exceed the
# limits of a single booking.
_MAX_STORED = 2**63 - 1


class HoldingsFileError(ValueError):
    """The file is not a holdings list this reader understands."""


@dataclass(frozen=True)
class HoldingsRow:
    name: str  # as the file names the security
    wkn: str
    quantity_e8: int
    cost_cents: int  # Einstandswert, fees included


@dataclass(frozen=True)
class HoldingsFile:
    # The depot number's last nine digits, as the file states it.
    depot_number: str
    taken_on: date
    rows: list[HoldingsRow]
    # The decimals the file gives quantities with; the ledger compares at them.
    quantity_decimals: int
    # The same holdings on the same day hash alike, whatever else the export shows.
    content_hash: str
    # Rows that can't be read, by the security's name; each blocks the commit.
    errors: list[str]
    # Positions left out, by name, with the reason: bonds, whose Nominal is
    # a face value, not shares.
    skipped: list[tuple[str, str]]


def is_holdings_file(content: bytes) -> bool:
    first = content.decode("utf-8-sig", errors="replace").split("\n", 1)[0]
    return tuple(first.strip().split(";")[:2]) == _FIRST_LABELS


def parse_holdings(content: bytes) -> HoldingsFile:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HoldingsFileError(
            translate("The holdings file is not UTF-8 text")
        ) from exc
    try:
        # Strict, so a quote left open can't swallow the rows after it.
        rows = [
            [cell.strip() for cell in row]
            for row in csv.reader(io.StringIO(text), delimiter=";", strict=True)
        ]
    except csv.Error as exc:
        raise HoldingsFileError(
            translate("The holdings file is not readable: {exc}", exc=exc)
        ) from exc
    if len(rows) < 2:
        raise HoldingsFileError(translate("The holdings file has no depot line"))
    labels, values = rows[0], rows[1]
    head = dict(zip(labels, values, strict=False))
    depot_number = head.get("Depot", "")
    if not re.fullmatch(r"\d{9,10}", depot_number):
        raise HoldingsFileError(translate("The holdings file names no depot number"))
    try:
        # The date before the time, such as 05.12.2026, 14:03:22.
        taken_on = datetime.strptime(
            head.get("Exportdatum", "")[:10], "%d.%m.%Y"
        ).date()
    except ValueError as exc:
        raise HoldingsFileError(
            translate("The holdings file has no export date")
        ) from exc
    start = next(
        (index for index, row in enumerate(rows) if row[:1] == ["Positionen"]), None
    )
    if start is None or start + 1 >= len(rows):
        raise HoldingsFileError(translate("The holdings file lists no positions"))
    header = rows[start + 1]
    # Several columns are named Währung, so columns are found by position.
    try:
        name_at = header.index("Name")
        wkn_at = header.index("WKN")
        quantity_at = next(
            index for index, label in enumerate(header) if label.startswith("Stück")
        )
        cost_at = header.index("Einstandswert")
    except (ValueError, StopIteration) as exc:
        raise HoldingsFileError(
            translate(
                "The holdings file lacks a Name, WKN, Stück or Einstandswert column"
            )
        ) from exc
    currency_at = cost_at + 1
    # A bond is quoted in percent of its face value.
    # Currency columns are named "Einstandswert Währung", "Kurs Währung/Prozent".
    quote_currencies = [
        index + 1
        for index, label in enumerate(header)
        if (label.startswith("Einstandskurs") and "Währung" not in label)
        or label == "Kurs"
    ]
    if "Währung" not in "".join(header[currency_at : currency_at + 1]):
        raise HoldingsFileError(
            translate("The holdings file lacks the Einstandswert's currency")
        )
    positions = [row for row in rows[start + 2 :] if any(row)]
    # A file cut short would store an empty depot.
    if not positions:
        raise HoldingsFileError(translate("The holdings file lists no positions"))
    if len(positions) > MAX_POSITIONS:
        raise HoldingsFileError(
            translate(
                "The holdings file lists more than {MAX_POSITIONS} positions",
                MAX_POSITIONS=MAX_POSITIONS,
            )
        )

    holdings: list[HoldingsRow] = []
    errors: list[str] = []
    skipped: list[tuple[str, str]] = []
    decimals = 0
    for row in positions:
        name = row[name_at] if len(row) > name_at else ""
        try:
            # A stray quote joins rows into one, which would drop a position.
            if len(row) != len(header):
                raise ValueError(
                    translate(
                        "{value} fields where the header has {value2}",
                        value=len(row),
                        value2=len(header),
                    )
                )
            if any(row[index] == "%" for index in quote_currencies):
                skipped.append((name or row[wkn_at], "Bonds are not supported"))
                continue
            wkn = row[wkn_at].upper()
            if not _WKN.fullmatch(wkn):
                raise ValueError(translate("invalid WKN '{value}'", value=row[wkn_at]))
            if row[currency_at] != "EUR":
                raise ValueError(
                    translate(
                        "cost in {value}; only EUR is read",
                        value=row[currency_at] or "no currency",
                    )
                )
            quantity_text = row[quantity_at]
            quantity = _german(quantity_text, "quantity")
            cost = _german(row[cost_at], "cost")
            decimals = max(decimals, _decimals(quantity_text))
            # A position sold off may stay listed with nothing left.
            if quantity == 0:
                continue
            quantity_e8 = exact(quantity, 8, "quantity")
            cost_cents = exact(cost, 2, "cost")
            if quantity_e8 > _MAX_STORED:
                raise ValueError(translate("quantity is too large"))
            if cost_cents > _MAX_STORED:
                raise ValueError(translate("cost is too large"))
            holdings.append(
                HoldingsRow(
                    name=name or wkn,
                    wkn=wkn,
                    quantity_e8=quantity_e8,
                    cost_cents=cost_cents,
                )
            )
        except ValueError as exc:
            errors.append(f"{name or 'A position'}: {exc}")
    if not holdings and not errors:
        # Only bonds or emptied positions: importing would store an empty file.
        errors.append(translate("No position in this file can be imported"))
    content_hash = hashlib.sha256(
        "|".join(
            [taken_on.isoformat(), depot_number]
            + sorted(
                f"{row.wkn}:{row.quantity_e8}:{row.cost_cents}" for row in holdings
            )
        ).encode()
    ).hexdigest()
    return HoldingsFile(
        depot_number=depot_number,
        taken_on=taken_on,
        rows=holdings,
        quantity_decimals=min(decimals, 8),
        content_hash=content_hash,
        errors=errors,
        skipped=skipped,
    )


# Consorsbank writes German numbers: 1.234,56 and 3,125.
_GERMAN = re.compile(r"\d{1,3}(?:\.\d{3})*(?:,\d+)?|\d+(?:,\d+)?")


def _german(text: str, what: str) -> Decimal:
    if not _GERMAN.fullmatch(text.strip()):
        raise ValueError(translate("invalid {what} '{text}'", what=what, text=text))
    return german_decimal(text.strip())


def _decimals(text: str) -> int:
    """The decimals a German number is written with: 2 for "1.234,50"."""
    _, _, fraction = text.strip().partition(",")
    return len(fraction) if fraction.isdigit() else 0
