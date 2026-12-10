from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from expenses.core.config import get_settings


def utc_now() -> datetime:
    """The current time as naive UTC, the form every stored datetime uses."""
    return datetime.now(UTC).replace(tzinfo=None)


def local_now() -> datetime:
    return datetime.now(ZoneInfo(get_settings().timezone))


def local_today() -> date:
    return local_now().date()
