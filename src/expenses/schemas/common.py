from __future__ import annotations

from datetime import date

from expenses.core.response_model import OutModel

# Sums of many amounts this large stay exact in SQLite integers and in the
# clients' floating-point numbers.
MAX_AMOUNT_CENTS = 1_000_000_000_000


# Date arithmetic around a ledger date (month ends, lifespans, periods) stays
# inside what `date` can hold.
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
