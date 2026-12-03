"""Text from broker PDFs, and which broker's parser reads it."""

import threading
from typing import Literal

import pypdfium2 as pdfium

from expenses.services.portfolio.imports import consorsbank, ing
from expenses.services.portfolio.imports._common import Draft, SkipDocument

# A broker statement has a few pages; this bounds the work per upload.
MAX_PAGES = 20
# PDFium is not thread-safe, even across documents, and sync routes run in a
# thread pool.
_pdfium_lock = threading.Lock()


def read_statement(
    content: bytes,
) -> tuple[Literal["consorsbank_pdf", "ing_pdf"], Draft]:
    """The booking a statement PDF holds. Raises SkipDocument with the reason."""
    text = _text(content)
    # BNP Paribas Wealth Management sends Consorsbank's statements.
    is_consorsbank = "Consorsbank" in text or "BNP Paribas Wealth Management" in text
    is_ing = "ING-DiBa" in text
    if is_consorsbank and not is_ing:
        return "consorsbank_pdf", consorsbank.parse(text)
    if is_ing and not is_consorsbank:
        return "ing_pdf", ing.parse(text)
    raise SkipDocument("Not a Consorsbank or ING statement")


def _text(content: bytes) -> str:
    with _pdfium_lock:
        try:
            pdf = pdfium.PdfDocument(content)
        except pdfium.PdfiumError as exc:
            raise SkipDocument("Not a readable PDF") from exc
        try:
            if len(pdf) > MAX_PAGES:
                raise SkipDocument(
                    f"More than {MAX_PAGES} pages; not a single statement"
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
