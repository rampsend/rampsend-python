from __future__ import annotations

import os
from typing import Any, Mapping, Optional

from ._generated.resources import AsyncResources, Resources
from ._transport import DEFAULT_BASE_URL, AsyncTransport, SyncTransport, check_base_url


def _key(api_key: Optional[str]) -> str:
    key = api_key if api_key is not None else os.environ.get("RAMPSEND_API_KEY")
    if not key or not isinstance(key, str):
        raise ValueError("Rampsend: missing API key. Pass Rampsend(api_key=...) or set RAMPSEND_API_KEY.")
    if any(c.isspace() for c in key):
        raise ValueError("Rampsend: the API key contains whitespace")
    return key


class Rampsend(Resources):
    """The Rampsend API client (synchronous). Server-side only: never ship an API key to a browser or app.

    >>> client = Rampsend()  # reads RAMPSEND_API_KEY
    >>> client.emails.send({"from": "Acme <hello@acme.com>", "to": "ada@example.com", "subject": "Hi", "html": "<p>Hi</p>"})
    """

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, timeout: float = 30.0,
                 max_retries: int = 2, default_headers: Optional[Mapping[str, str]] = None) -> None:
        self.base_url = check_base_url(base_url or os.environ.get("RAMPSEND_BASE_URL") or DEFAULT_BASE_URL)
        self._transport = SyncTransport(_key(api_key), self.base_url, timeout, max_retries, default_headers)
        self._mount(self._transport)

    def __repr__(self) -> str:
        return f"Rampsend(base_url={self.base_url!r})"

    def __enter__(self) -> "Rampsend":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


class AsyncRampsend(AsyncResources):
    """The Rampsend API client for asyncio (needs ``pip install 'rampsend[async]'``)."""

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, timeout: float = 30.0,
                 max_retries: int = 2, default_headers: Optional[Mapping[str, str]] = None, http_client: Any = None) -> None:
        self.base_url = check_base_url(base_url or os.environ.get("RAMPSEND_BASE_URL") or DEFAULT_BASE_URL)
        self._transport = AsyncTransport(_key(api_key), self.base_url, timeout, max_retries, default_headers, http_client=http_client)
        self._mount(self._transport)

    def __repr__(self) -> str:
        return f"AsyncRampsend(base_url={self.base_url!r})"

    async def aclose(self) -> None:
        await self._transport.aclose()

    async def __aenter__(self) -> "AsyncRampsend":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()
