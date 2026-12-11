import httpx

from expenses.infra.market_data import MarketDataError

_LOGO_URL = "https://assets.parqet.com/logos/isin/{isin}"
LOGO_MAX_BYTES = 64 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def fetch_logo(client: httpx.Client, isin: str) -> bytes | None:
    try:
        with client.stream(
            "GET",
            _LOGO_URL.format(isin=isin),
            params={"format": "png"},
            headers={"Accept-Encoding": "identity"},
        ) as response:
            if response.status_code == 404:
                return None
            if response.status_code != 200:
                raise MarketDataError(f"Parqet answered {response.status_code}")
            if "content-encoding" in response.headers:
                return None
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > LOGO_MAX_BYTES:
                    return None
                body += chunk
    except httpx.HTTPError as exc:
        raise MarketDataError(f"Parqet could not be reached: {exc}") from exc
    return bytes(body) if body.startswith(_PNG_SIGNATURE) else None
