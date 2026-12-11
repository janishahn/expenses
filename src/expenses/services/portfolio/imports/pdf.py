import threading
from dataclasses import dataclass
from typing import Literal

import pypdfium2 as pdfium

from expenses.core.localization import translate
from expenses.services.portfolio.imports import consorsbank, ing
from expenses.services.portfolio.imports._common import Draft, SkipDocument, wkn_of

MAX_PAGES = 20
_pdfium_lock = threading.Lock()


@dataclass(frozen=True)
class Statement:
    source: Literal["consorsbank_pdf", "ing_pdf"]
    depot_number: str | None
    draft: Draft | SkipDocument
    wkn: str | None = None


def read_statement(content: bytes) -> Statement:
    text = _text(content)
    is_consorsbank = "Consorsbank" in text or "BNP Paribas Wealth Management" in text
    is_ing = "ING-DiBa" in text
    if is_consorsbank and not is_ing:
        source, number, parse = (
            "consorsbank_pdf",
            consorsbank.depot_number(text),
            consorsbank.parse,
        )
    elif is_ing and not is_consorsbank:
        source, number, parse = "ing_pdf", None, ing.parse
    else:
        raise SkipDocument("Not a Consorsbank or ING statement")
    try:
        draft = parse(text)
        return Statement(source, number, draft, draft.isin and wkn_of(text, draft.isin))
    except SkipDocument as exc:
        return Statement(source, number, exc)
    except ValueError as exc:
        return Statement(
            source,
            number,
            SkipDocument(
                translate("Unrecognized values: {error}", error=translate(str(exc)))
            ),
        )
    except ArithmeticError:
        return Statement(source, number, SkipDocument("Unrecognized values"))


def _text(content: bytes) -> str:
    with _pdfium_lock:
        try:
            pdf = pdfium.PdfDocument(content)
        except pdfium.PdfiumError as exc:
            raise SkipDocument("Not a readable PDF") from exc
        try:
            if len(pdf) > MAX_PAGES:
                raise SkipDocument(
                    translate(
                        "More than {pages} pages; not a single statement",
                        pages=MAX_PAGES,
                    )
                )
            pages = []
            for index in range(len(pdf)):
                page = pdf[index]
                textpage = page.get_textpage()
                pages.append(textpage.get_text_bounded())
                textpage.close()
                page.close()
        except pdfium.PdfiumError as exc:
            raise SkipDocument("Not a readable PDF") from exc
        finally:
            pdf.close()
    return "\n".join(pages).replace("\r\n", "\n").replace("\r", "\n")
