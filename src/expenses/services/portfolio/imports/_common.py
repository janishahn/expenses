"""What every import format produces, and the number and date helpers they share."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from expenses.core.localization import translate
from expenses.schemas.portfolio import PortfolioTransactionKind
from expenses.services.portfolio.instruments import InvalidIsinError, normalize_isin


class SkipDocument(Exception):
    """A PDF that is not imported; the message tells the user why."""

    def __init__(self, message: str) -> None:
        super().__init__(translate(message))


@dataclass(frozen=True)
class Draft:
    """One booking as a file states it, with the signs of the ledger."""

    kind: PortfolioTransactionKind
    occurred_on: date
    isin: str | None  # normalized
    quantity_e8: int | None = None
    price_micros: int | None = None
    gross_cents: int = 0
    fee_cents: int = 0
    tax_cents: int = 0
    net_cents: int = 0
    note: str | None = None
    # The broker's order number, so two equal orders on one day stay apart.
    reference: str = ""


# A German number as statements print it: 2.345,67, 12,30, 7 or ,85; never the
# start of a number grouped by spaces, such as 1 008,24.
NUMBER = r"(?<![\d.,])(?:(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?|,\d+)(?! \d)"
DATE = r"\d{2}\.\d{2}\.\d{4}"
_ISIN_CANDIDATE = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}[0-9]\b")
# Words that mark a line about a tax. A parser must read every such line as a
# tax it takes or as information, or skip the statement: an unread tax would
# otherwise count as a fee.
TAX_WORD = re.compile(r"steuer|KapSt|SolZ|KiSt|Solidarit|QuSt", re.IGNORECASE)


def german_decimal(text: str) -> Decimal:
    return Decimal(text.replace(".", "").replace(",", "."))


def german_date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()


def scaled(value: Decimal, places: int) -> int:
    """value × 10^places, rounded to a whole number."""
    return int(value.scaleb(places).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def cents(text: str) -> int:
    return scaled(german_decimal(text), 2)


def find(pattern: str, text: str) -> re.Match[str] | None:
    """The first line match of pattern; `^` and `$` match at line breaks."""
    return re.search(pattern, text, re.MULTILINE)


def the_total(pattern: str, text: str) -> re.Match[str] | None:
    """The statement's booked amount; a file with several holds several statements."""
    found = list(re.finditer(pattern, text, re.MULTILINE))
    if len(found) > 1:
        raise SkipDocument("Several statements in one file; upload each as its own PDF")
    return found[0] if found else None


def only_isin(text: str) -> str:
    """The one valid ISIN the statement names."""
    found = set()
    for candidate in _ISIN_CANDIDATE.findall(text):
        try:
            found.add(normalize_isin(candidate))
        except InvalidIsinError:
            continue
    if len(found) != 1:
        raise SkipDocument(
            "No ISIN found" if not found else "The statement names several ISINs"
        )
    return found.pop()


def wkn_of(text: str, isin: str) -> str | None:
    """The WKN a statement prints beside the ISIN: "716460 DE0007164600" or
    "DE0007164600 (716460)"."""
    match = re.search(
        rf"\b([A-Z0-9]{{6}}) +{isin}\b|\b{isin} +\(([A-Z0-9]{{6}})\)", text
    )
    return (match[1] or match[2]) if match else None


def trade_price_micros(
    price: Decimal, currency: str, gross_cents: int, quantity_e8: int
) -> int:
    """The price per share in EUR micros.

    A price quoted in another currency becomes the EUR market value per share.
    """
    if currency == "EUR":
        return scaled(price, 6)
    return scaled(Decimal(gross_cents) * 10**12 / quantity_e8, 0)


def check_market_value(quantity_e8: int, price: Decimal, value_cents: int) -> None:
    """Refuse a market value that is not quantity × price, give or take rounding."""
    expected = Decimal(quantity_e8) * price / 10**6
    if abs(expected - value_cents) > max(Decimal(2), expected / 1000):
        raise SkipDocument(
            "The market value isn't quantity × price; enter this booking by hand"
        )


def residual_fee(kind: str, gross_cents: int, tax_cents: int, net_cents: int) -> int:
    """The fees as the gap between market value, taxes and the booked amount.

    Brokers name fees in many ways (commission, exchange and venue fees, issue
    surcharge), while the market value and the booked amount are fixed labels.
    """
    if kind == "buy":
        fee = -net_cents - gross_cents - tax_cents
    else:
        fee = gross_cents - tax_cents - net_cents
    if fee < 0:
        raise SkipDocument(
            "The market value, taxes and booked amount don't add up; "
            "enter this booking by hand"
        )
    return fee


def parse_decimal(value: str, what: str) -> Decimal:
    """A number in German (1.234,5) or English (1,234.5) notation."""
    clean = value.strip().replace(" ", "").replace("\xa0", "")
    negative = clean.startswith("-")
    clean = clean.removeprefix("-").removeprefix("+")
    if not clean:
        raise ValueError(translate("Missing {what}", what=what))
    if _AMBIGUOUS.fullmatch(clean):
        raise ValueError(
            translate(
                "Ambiguous {what} '{value}': write it with more or fewer decimals, such as 1,5 or 1500",
                what=what,
                value=value.strip(),
            )
        )
    if _PLAIN.fullmatch(clean):
        number = clean.replace(",", ".")
    elif _GERMAN_GROUPED.fullmatch(clean):
        number = clean.replace(".", "").replace(",", ".")
    elif _ENGLISH_GROUPED.fullmatch(clean):
        number = clean.replace(",", "")
    else:
        raise ValueError(
            translate("Invalid {what} '{value}'", what=what, value=value.strip())
        )
    try:
        parsed = Decimal(number)
    except InvalidOperation as exc:
        raise ValueError(
            translate("Invalid {what} '{value}'", what=what, value=value.strip())
        ) from exc
    return -parsed if negative else parsed


def exact(value: Decimal, places: int, what: str) -> int:
    """value × 10^places, which must come out whole."""
    result = value.scaleb(places)
    if result != result.to_integral_value():
        raise ValueError(
            translate(
                "The {what} has more than {places} decimals", what=what, places=places
            )
        )
    return int(result)


_PLAIN = re.compile(r"\d+(?:[.,]\d+)?|[.,]\d+")
_GERMAN_GROUPED = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_ENGLISH_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")
# One separator before exactly three digits reads as a thousand or as a fraction.
_AMBIGUOUS = re.compile(r"[1-9]\d{0,2}[.,]\d{3}")
