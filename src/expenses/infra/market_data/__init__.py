"""HTTP access to Yahoo Finance and OpenFIGI. Their responses are untrusted input."""

import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

# Yahoo answers 429 to library user agents such as httpx's default.
USER_AGENT = "Mozilla/5.0"


class MarketDataError(Exception):
    """A request failed or its response had an unexpected shape; try again later."""


def new_client(*, pace_secs: float = 0.0, timeout: float = 10.0) -> httpx.Client:
    """A client with a generic User-Agent that waits `pace_secs` between requests."""
    last_sent = 0.0

    def pace(_request: httpx.Request) -> None:
        nonlocal last_sent
        delay = last_sent + pace_secs - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        last_sent = time.monotonic()

    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
        event_hooks={"request": [pace]} if pace_secs > 0 else None,
    )


def _send_once(
    client: httpx.Client, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    response = client.request(method, url, **kwargs)
    if response.status_code == 429 or response.status_code >= 500:
        response.raise_for_status()
    return response


def _is_transient(exc: BaseException) -> bool:
    return isinstance(exc, httpx.TransportError | httpx.HTTPStatusError)


_send_with_retries = retry(
    retry=retry_if_exception(_is_transient),
    wait=wait_exponential(multiplier=2, max=16),
    stop=stop_after_attempt(3),
    reraise=True,
)(_send_once)


def send(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    retries: bool = True,
    **kwargs: Any,
) -> httpx.Response:
    """Send a request. Network errors, 429 and 5xx raise MarketDataError, after
    backoff retries unless `retries` is false; other statuses are returned."""
    try:
        if retries:
            return _send_with_retries(client, method, url, **kwargs)
        return _send_once(client, method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise MarketDataError(f"{method} {url} failed: {exc}") from exc
