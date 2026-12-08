"""Consorsbank statements: order statements, dividends and the Vorabpauschale.

Fields are found by their labels; extracted text may order or join lines
differently from the printed page.
"""

import re
from datetime import date

from expenses.core.localization import translate
from expenses.services.portfolio.imports._common import (
    DATE,
    NUMBER,
    TAX_WORD,
    Draft,
    SkipDocument,
    cents,
    check_market_value,
    find,
    german_date,
    german_decimal,
    only_isin,
    residual_fee,
    scaled,
    the_total,
    trade_price_micros,
)

_TRADE = rf"^((?i:KAUF|VERKAUF))\b.*?\bAM ({DATE})(.*)$"
# Tax amounts in EUR, last on their line.
_TAX_LINES = (
    re.compile(
        rf"^abzgl\. *(?:Kapitalertrags?steuer|Solidaritätszuschlag|Kirchensteuer"
        rf"|Quellensteuer)\b.*?({NUMBER}) EUR *$"
    ),
    re.compile(rf"^Quellensteuer in EUR ({NUMBER}) EUR *$"),
    re.compile(rf"^(?:KAPST|SOLZ|KIST)(?![-\w]).*EUR +({NUMBER}) *$"),
    # Financial transaction taxes on buys, such as France's and Spain's.
    re.compile(rf"^.*[Tt]ransaktionssteuer\b.*?({NUMBER}) EUR *$"),
    re.compile(rf"^.*[Tt]ransaktionssteuer\b.*?EUR ({NUMBER}) *$"),
)
# Lines that name a tax without taking it: bases, offsets, credits, and the
# withholding tax in the dividend's own currency (taken again in EUR below it).
_TAX_INFO = re.compile(
    r"Bemessungsgrundlage|Verrechnungstopf|verrechnet|Anrechenbare|KAPST-PFL"
    r"|steuerpflichtig|Steuerfrei|Steuerbescheinigung|^abzgl\. *Quellensteuer\b.* (?!EUR)[A-Z]{3} *$",
    re.IGNORECASE,
)


# Labels before the depot's 10 digits, which may be grouped by spaces.
_DEPOT_NUMBER = re.compile(r"(?:Depotnummer:?|\bDepot Nr\.) *(\d{4} ?\d{3} ?\d{3})\b")
# File names start with the document type, then the depot number's last nine digits:
# KAUF_<9>_ord…, DIVIDENDENGUTSCHRIFT_<9>_wkn…, KONTOAUSZUG_VERRECHNUNGSKONTO_<9>_dat….
_FILE_NAME = re.compile(
    r"([A-Z][A-Z_-]*?)_(?:(\d{9})_)?(?:ord|wkn|dat)[0-9A-Z]", re.IGNORECASE
)
# Document types without a booking, counted but never read.
NOT_BOOKINGS = (
    "KONTOAUSZUG_VERRECHNUNGSKONTO",
    "KONTOABSCHLUSS_VERRECHNUNGSKONTO",
    "ZINSINFORMATION_VERRECHNUNGSKONTO",
    "QUARTALSDEPOTAUSZUG_WERTPAPIERE",
    "JAHRESKOSTENREPORT_WERTPAPIERE",
    "VERTRAGSRELEVANTE_DOKUMENTE",
    "WICHTIGE_MITTEILUNG",
)
# Document types that change holdings but are not imported, and why.
UNSUPPORTED = {
    "KUNDENBELEG_KAPITALMASSNAHME": (
        "Corporate action: not imported yet; a newer holdings file accounts for it"
    ),
    # Fractions sold for cash after a reverse split, often for less than the fee.
    "VERK_TEIL-_BEZUGSR": "Sale of fractions after a reverse split: not imported",
}


def file_name_parts(file_name: str) -> tuple[str, str | None] | None:
    """The document type and the depot number's last nine digits a file name
    carries, if it is named the way Consorsbank names its documents."""
    match = _FILE_NAME.match(file_name)
    return (match[1].upper(), match[2]) if match else None


def depot_number(text: str) -> str | None:
    """The depot number a statement names, unless it names several."""
    found = {match[1].replace(" ", "") for match in _DEPOT_NUMBER.finditer(text)}
    return found.pop() if len(found) == 1 else None


def parse(text: str) -> Draft:
    if find(r"^ *STORNO\b", text):
        raise SkipDocument(
            "Cancellation (Storno): the booking it cancels stays; delete it by hand"
        )
    if find(r"^Kurs +[\d.,]+ *%|Letzte Fälligkeit|Stückzinsen", text):
        raise SkipDocument("Bonds are not supported")
    # Some dividend statements print an amount on the line above a label
    # without one.
    paired = re.sub(
        rf"^({NUMBER} [A-Z]{{3}}) *\n(?!.*{NUMBER} [A-Z]{{3}} *$)(.+?) *$",
        r"\2 \1",
        text,
        flags=re.M,
    )
    the_total(
        rf"^(?:Netto )?(?:zulasten|zugunsten)\b.* EUR *$|^Netto in EUR\b"
        rf"|^Wert +{DATE} +EUR\b",
        paired,
    )
    if trade := find(_TRADE, text):
        return _trade(text, trade)
    if find(r"^(?i:Dividendengutschrift|Ertragsgutschrift)\b", text):
        return _dividend(paired)
    if find(r"^Vorabpauschale *$", text):
        return _vorabpauschale(text)
    raise SkipDocument("Unsupported Consorsbank document")


def _trade(text: str, trade: re.Match[str]) -> Draft:
    isin = only_isin(text)
    kind = "buy" if trade[1].upper() == "KAUF" else "sell"
    quantity = find(rf"^(?:Einheit Umsatz *)?ST +({NUMBER})", text)
    price = find(rf"^(?:Preis pro Anteil|Kurs) +({NUMBER}) +([A-Z]{{3}})\b", text)
    # Funds state their market value as the net asset value of the order.
    gross = find(
        rf"^(?:Kurswert(?: in EUR)?|Nettoinventarwert) +"
        rf"(?:({NUMBER}) +EUR|EUR +({NUMBER})) *$",
        text,
    )
    direction = "zulasten" if kind == "buy" else "zugunsten"
    net = the_total(
        rf"^(?:{direction}\b.*? ({NUMBER}) EUR|Wert +{DATE} +EUR +({NUMBER})) *$", text
    )
    gross_text = (gross[1] or gross[2]) if gross else None
    if gross_text is None and net is not None:
        # A foreign market value converted to EUR. After the total, the same
        # label converts the total instead.
        converted = find(
            rf"^umger\. zum Devisenkurs\b.* EUR +({NUMBER}) *$", text[: net.start()]
        )
        gross_text = converted[1] if converted else None
    if price and price[2] != "EUR" and gross_text is None:
        raise SkipDocument("Foreign-currency trade without amounts in EUR")
    if not (quantity and price and gross_text and net):
        raise SkipDocument("Unrecognized layout")
    quantity_e8 = scaled(german_decimal(quantity[1]), 8)
    gross_cents = cents(gross_text)
    if price[2] == "EUR":
        check_market_value(quantity_e8, german_decimal(price[1]), gross_cents)
    tax_cents = _taxes(text, net.start())
    net_cents = -cents(net[1] or net[2]) if kind == "buy" else cents(net[1] or net[2])
    reference = re.search(r"NR\. ?([\d.]+)", trade[3])
    return Draft(
        kind=kind,
        occurred_on=german_date(trade[2]),
        isin=isin,
        quantity_e8=quantity_e8,
        price_micros=trade_price_micros(
            german_decimal(price[1]), price[2], gross_cents, quantity_e8
        ),
        gross_cents=gross_cents,
        fee_cents=residual_fee(kind, gross_cents, tax_cents, net_cents),
        tax_cents=tax_cents,
        net_cents=net_cents,
        reference=reference[1] if reference else "",
    )


def _dividend(text: str) -> Draft:
    isin = only_isin(text)
    gross = find(rf"^Brutto(?: in EUR)? +({NUMBER}) EUR *$", text)
    net = the_total(rf"^Netto (?:in EUR|zugunsten\b.*?) ?({NUMBER}) EUR *$", text)
    if find(r"^Netto zulasten\b", text):
        raise SkipDocument("Dividend statement that debits the account")
    if not (gross and net):
        raise SkipDocument("Dividend without amounts in EUR")
    quantity = find(rf"^({NUMBER}) Stück *$", text) or find(rf"^ST +({NUMBER})\b", text)
    gross_cents = cents(gross[1])
    tax_cents = _taxes(text, net.start())
    net_cents = cents(net[1])
    return Draft(
        kind="dividend",
        occurred_on=_value_date(text),
        isin=isin,
        quantity_e8=scaled(german_decimal(quantity[1]), 8) if quantity else None,
        gross_cents=gross_cents,
        fee_cents=residual_fee("dividend", gross_cents, tax_cents, net_cents),
        tax_cents=tax_cents,
        net_cents=net_cents,
    )


def _vorabpauschale(text: str) -> Draft:
    net = the_total(rf"^Netto zulasten\b.*? ({NUMBER}) EUR *$", text)
    if net is None:
        raise SkipDocument("Vorabpauschale without tax: nothing to book")
    tax_cents = _taxes(text, net.start())
    if tax_cents != cents(net[1]):
        raise SkipDocument(
            "The taxes and booked amount don't add up; enter this booking by hand"
        )
    return Draft(
        kind="tax",
        occurred_on=_value_date(text),
        isin=only_isin(text),
        tax_cents=tax_cents,
        net_cents=-tax_cents,
        note="Vorabpauschale",
    )


def _value_date(text: str) -> date:
    found = find(rf"^Valuta ({DATE})\b", text) or find(rf"Datum: *({DATE})", text)
    if found is None:
        raise SkipDocument("Unrecognized layout")
    return german_date(found[1])


def _taxes(text: str, end: int) -> int:
    """The EUR taxes the statement takes before its booked amount."""
    total = 0
    for line in text[:end].splitlines():
        line = line.strip()
        if not TAX_WORD.search(line):
            continue
        for pattern in _TAX_LINES:
            if match := pattern.match(line):
                total += cents(match[1])
                break
        else:
            if not _TAX_INFO.search(line):
                raise SkipDocument(
                    translate("Unrecognized tax line: {line}", line=line[:80])
                )
    # A tax printed after the booked amount would otherwise count as a fee.
    for line in text[end:].splitlines()[1:]:
        if any(pattern.match(line.strip()) for pattern in _TAX_LINES):
            raise SkipDocument("Tax line after the booked amount; enter this by hand")
    return total
