"""ING statements: Wertpapierabrechnung, dividends and the Vorabpauschale.

Fields are found by their labels; extracted text may order or join lines
differently from the printed page.
"""

import re
from datetime import date
from typing import Literal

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

_SIGNED = rf"(- ?)?({NUMBER})"
# (pattern, group holding the EUR amount); a minus before it is a refund.
_TAX_LINES = (
    re.compile(
        rf"^(?:Kapitalertragsteuer|KapSt|Solidaritätszuschlag|Kirchensteuer)\b.*?"
        rf"EUR {_SIGNED} *$"
    ),
    # Withholding tax on a foreign dividend shows its EUR amount in brackets.
    re.compile(rf"^QuSt\b.*?\(EUR {_SIGNED}\)"),
    re.compile(rf"^QuSt\b.*?EUR {_SIGNED} *$"),
    # Financial transaction taxes on buys, such as France's and Spain's.
    re.compile(rf"^.*[Tt]ransaktionssteuer\b.*?EUR {_SIGNED} *$"),
)
# Lines that name a tax without taking it: bases, offsets and credits.
_TAX_INFO = re.compile(
    r"Bemessungsgrundlage|Verrechnungstopf|verrechnet|Anrechenbare|KapSt-pflichtig"
    r"|Kirchensteuer einbehalten|Steuerbescheinigung|steuerliche",
    re.IGNORECASE,
)


def parse(text: str) -> Draft:
    if find(r"\*\*\* ?Storno ?\*\*\*", text):
        raise SkipDocument(
            "Cancellation (Storno): the booking it cancels stays; delete it by hand"
        )
    if find(rf"^Nominale +EUR\b|^Kurs +{NUMBER} *%|^Stückzinsen\b", text):
        raise SkipDocument("Bonds are not supported")
    the_total(r"^(?:Endbetrag|Gesamtbetrag zu Ihren)\b", text)
    if title := find(r"^Wertpapierabrechnung +(.+?) *$", text):
        if title[1].startswith("Kauf"):
            return _trade(text, "buy")
        if title[1].startswith("Verkauf"):
            return _trade(text, "sell")
        raise SkipDocument(
            translate(
                "Unsupported ING document: Wertpapierabrechnung {type}", type=title[1]
            )
        )
    if find(r"^Vorabpauschale *$|^Vorabpauschale per St", text):
        return _vorabpauschale(text)
    if find(r"^(?:Dividendengutschrift|Ertragsgutschrift)\b", text):
        return _dividend(text)
    raise SkipDocument("Unsupported ING document")


def _trade(text: str, kind: Literal["buy", "sell"]) -> Draft:
    isin = only_isin(text)
    executed = find(rf"^Ausführungstag(?: / -zeit)? +({DATE})", text)
    quantity = find(rf"^Nominale +(?:Stück +({NUMBER})|({NUMBER}) +Stück)", text)
    price = find(rf"^Kurs(?: \(Festpreisgeschäft\))? +([A-Z]{{3}}) +({NUMBER})", text)
    # A foreign market value is converted after any discount on it.
    converted = find(rf"^umger\. zum Devisenkurs +EUR +({NUMBER})", text)
    value = find(rf"^Kurswert +EUR +({NUMBER})", text)
    discount = find(rf"^Rabatt +EUR +- ?({NUMBER})", text)
    net = the_total(
        rf"^Endbetrag(?: zu Ihren (Lasten|Gunsten))? +EUR +{_SIGNED} *$", text
    )
    if price and price[1] != "EUR" and not converted:
        raise SkipDocument("Foreign-currency trade without amounts in EUR")
    if not (executed and quantity and price and (converted or value) and net):
        raise SkipDocument("Unrecognized layout")
    if net[2] or net[1] == ("Gunsten" if kind == "buy" else "Lasten"):
        raise SkipDocument(
            translate("A {kind} whose booked amount goes the other way", kind=kind)
        )
    quantity_e8 = scaled(german_decimal(quantity[1] or quantity[2]), 8)
    if converted:
        gross_cents = cents(converted[1])
    else:
        assert value is not None
        check_market_value(quantity_e8, german_decimal(price[2]), cents(value[1]))
        gross_cents = cents(value[1]) - (cents(discount[1]) if discount else 0)
    tax_cents = _taxes(text, net.start())
    net_cents = -cents(net[3]) if kind == "buy" else cents(net[3])
    reference = find(r"^Ordernummer +([\d.]+)", text)
    return Draft(
        kind=kind,
        occurred_on=german_date(executed[1]),
        isin=isin,
        quantity_e8=quantity_e8,
        price_micros=trade_price_micros(
            german_decimal(price[2]), price[1], gross_cents, quantity_e8
        ),
        gross_cents=gross_cents,
        fee_cents=residual_fee(kind, gross_cents, tax_cents, net_cents),
        tax_cents=tax_cents,
        net_cents=net_cents,
        reference=reference[1] if reference else "",
    )


def _dividend(text: str) -> Draft:
    isin = only_isin(text)
    net = the_total(
        rf"^Gesamtbetrag zu Ihren (Gunsten|Lasten) +EUR +{_SIGNED} *$", text
    )
    if net is None:
        raise SkipDocument("Unrecognized layout")
    if net[1] == "Lasten" or net[2]:
        raise SkipDocument("Dividend statement that debits the account")
    net_cents = cents(net[3])
    tax_cents = _taxes(text, net.start())
    if gross := find(rf"^Brutto +EUR +({NUMBER})", text):
        gross_cents = cents(gross[1])
    elif converted := find(
        rf"^Umg\. z\. Dev\.-Kurs \([\d,.]+\) +EUR +({NUMBER})", text
    ):
        # The converted amount is after withholding tax; add that tax back.
        withheld = sum(
            cents(match[2])
            for match in re.finditer(rf"^QuSt\b.*?\(EUR {_SIGNED}\)", text, re.M)
        )
        gross_cents = cents(converted[1]) + withheld
    else:
        raise SkipDocument("Dividend without amounts in EUR")
    quantity = find(rf"^Nominale +({NUMBER}) +Stück", text)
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
    net = the_total(
        rf"^Gesamtbetrag zu Ihren (Gunsten|Lasten) +EUR +{_SIGNED} *$", text
    )
    if net is None:
        raise SkipDocument("Unrecognized layout")
    tax_cents = _taxes(text, net.start())
    if not tax_cents:
        raise SkipDocument("Vorabpauschale without tax: nothing to book")
    if net[1] != "Lasten" or tax_cents != cents(net[3]):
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
    found = find(rf"^Valuta +({DATE})", text) or find(rf"^Zahltag +({DATE})", text)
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
                amount = cents(match[2])
                total += -amount if match[1] else amount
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
