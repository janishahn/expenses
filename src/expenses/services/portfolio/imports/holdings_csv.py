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
MAX_POSITIONS = 1000
_MAX_STORED = 2**63 - 1


class HoldingsFileError(ValueError):
    pass


@dataclass(frozen=True)
class HoldingsRow:
    name: str
    wkn: str
    quantity_e8: int
    cost_cents: int


@dataclass(frozen=True)
class HoldingsFile:
    depot_number: str
    taken_on: date
    rows: list[HoldingsRow]
    quantity_decimals: int
    content_hash: str
    errors: list[str]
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


_GERMAN = re.compile(r"\d{1,3}(?:\.\d{3})*(?:,\d+)?|\d+(?:,\d+)?")


def _german(text: str, what: str) -> Decimal:
    if not _GERMAN.fullmatch(text.strip()):
        raise ValueError(translate("invalid {what} '{text}'", what=what, text=text))
    return german_decimal(text.strip())


def _decimals(text: str) -> int:
    _, _, fraction = text.strip().partition(",")
    return len(fraction) if fraction.isdigit() else 0
