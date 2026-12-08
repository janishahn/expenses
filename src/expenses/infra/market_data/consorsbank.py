"""Consorsbank's public market data: the ISIN and name of a WKN.

Unofficial and unauthenticated; its answers are untrusted input.
"""

from dataclasses import dataclass

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from expenses.infra.market_data import MarketDataError, send

_URL = "https://www.consorsbank.de/web-financialinfo-service/api/marketdata/stocks"


@dataclass(frozen=True)
class Security:
    isin: str
    name: str | None


class _Ids(BaseModel):
    ISIN: str | None = None
    WKN: str | None = None


class _Basic(BaseModel):
    ID: _Ids
    NAME_SECURITY: str | None = None


class _Entry(BaseModel):
    BasicV1: _Basic | None = None


_ENTRIES = TypeAdapter(list[_Entry])


def security_for_wkn(client: httpx.Client, wkn: str) -> Security | None:
    """The security with this WKN, or None when Consorsbank knows none.

    One try without retries; raises MarketDataError when it fails.
    """
    response = send(
        client, "GET", _URL, params={"id": wkn, "field": "BasicV1"}, retries=False
    )
    if response.status_code != 200:
        raise MarketDataError(f"Consorsbank answered {response.status_code}")
    try:
        entries = _ENTRIES.validate_json(response.content)
    except ValidationError as exc:
        raise MarketDataError("Consorsbank answered in an unknown shape") from exc
    basic = entries[0].BasicV1 if entries else None
    # An unknown WKN comes back with empty fields and an error.
    if basic is None or wkn != basic.ID.WKN or not basic.ID.ISIN:
        return None
    return Security(basic.ID.ISIN, basic.NAME_SECURITY)
