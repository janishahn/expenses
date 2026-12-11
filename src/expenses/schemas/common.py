from __future__ import annotations

from datetime import date

from expenses.core.response_model import OutModel

MAX_AMOUNT_CENTS = 1_000_000_000_000


MIN_LEDGER_DATE = date(1900, 1, 1)


MAX_LEDGER_DATE = date(2199, 12, 31)


class PeriodOut(OutModel):
    slug: str
    start: date
    end: date


class DateRangeOut(OutModel):
    start: date
    end: date


class ErrorDetailOut(OutModel):
    detail: str


class IdOut(OutModel):
    id: int


class StatusOut(OutModel):
    status: str
