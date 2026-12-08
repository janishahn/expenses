"""OpenFIGI's mapping API: Xetra tickers for ISINs."""

import logging
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from expenses.core.app_logging import get_logger, log_event
from expenses.infra.market_data import MarketDataError, send

logger = get_logger("expenses.market_data")

_MAPPING_URL = "https://api.openfigi.com/v3/mapping"
# Without an API key, OpenFIGI takes up to 10 jobs per request.
_MAX_JOBS = 10


@dataclass(frozen=True)
class FigiListing:
    ticker: str
    name: str | None
    # Such as "Common Stock", "ETP" or "Open-End Fund".
    security_type: str | None


class _Listing(BaseModel):
    ticker: str | None = None
    name: str | None = None
    securityType: str | None = None


class _Job(BaseModel):
    # A job without data carries a warning ("No identifier found.") or an error.
    data: list[_Listing] | None = None
    error: str | None = None


_JOBS = TypeAdapter(list[_Job])


def map_isins(client: httpx.Client, isins: list[str]) -> dict[str, list[FigiListing]]:
    """Xetra listings (exchange code GR) per ISIN, empty when OpenFIGI knows none.

    ISINs whose request or job failed are missing from the result, so they can
    be tried again later without holding up the others.
    """
    out: dict[str, list[FigiListing]] = {}
    for start in range(0, len(isins), _MAX_JOBS):
        batch = isins[start : start + _MAX_JOBS]
        try:
            jobs = _map_batch(client, batch)
        except MarketDataError as exc:
            log_event(
                logger,
                logging.WARNING,
                "openfigi_mapping_failed",
                isins=len(batch),
                reason=str(exc),
            )
            continue
        for isin, job in zip(batch, jobs, strict=True):
            # Errors include transient ones ("There was an error while
            # processing this request."), so they never mean "no listing".
            if job.error is not None:
                log_event(
                    logger,
                    logging.WARNING,
                    "openfigi_mapping_failed",
                    isins=1,
                    reason=job.error,
                )
                continue
            out[isin] = [
                FigiListing(
                    ticker=listing.ticker,
                    name=(listing.name or "").strip() or None,
                    security_type=listing.securityType,
                )
                for listing in job.data or []
                if listing.ticker
            ]
    return out


def _map_batch(client: httpx.Client, batch: list[str]) -> list[_Job]:
    response = send(
        client,
        "POST",
        _MAPPING_URL,
        json=[
            {"idType": "ID_ISIN", "idValue": isin, "exchCode": "GR"} for isin in batch
        ],
    )
    if response.status_code != 200:
        raise MarketDataError(f"OpenFIGI answered {response.status_code}")
    try:
        jobs = _JOBS.validate_json(response.content)
    except ValidationError as exc:
        raise MarketDataError("OpenFIGI sent an unexpected shape") from exc
    if len(jobs) != len(batch):
        raise MarketDataError("OpenFIGI answered a different number of jobs")
    return jobs
