import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from expenses.core.localization import translate
from expenses.db.models import Instrument

_ISIN_PATTERN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


class InvalidIsinError(ValueError):
    pass


def normalize_isin(value: str) -> str:
    """Return the ISIN in upper case, or raise when its format or check digit is wrong."""
    isin = value.strip().upper()
    if not _ISIN_PATTERN.fullmatch(isin):
        raise InvalidIsinError(translate("{value} is not an ISIN", value=f"{value!r}"))
    # Letters count as two digits (A=10 … Z=35); then the Luhn check runs over the
    # digits from the right, doubling every second one.
    digits = "".join(str(int(char, 36)) for char in isin)
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    if total % 10 != 0:
        raise InvalidIsinError(translate("{isin} has a wrong check digit", isin=isin))
    return isin


def ensure_instrument(db: Session, isin: str) -> Instrument:
    """Get or create the instrument for an ISIN. Flushes; the caller commits."""
    isin = normalize_isin(isin)
    instrument = db.scalar(select(Instrument).where(Instrument.isin == isin))
    if instrument is None:
        instrument = Instrument(isin=isin, symbol_status="pending")
        db.add(instrument)
        db.flush()
    return instrument
