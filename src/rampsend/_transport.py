"""HTTP transport: sync on the standard library, async on httpx (optional extra)."""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime
from typing import Any, AsyncIterator, Dict, Iterator, List, Mapping, NamedTuple, Optional, Tuple

from ._errors import RampsendError, error_from_response, is_retryable, make_error
from ._version import __version__

DEFAULT_BASE_URL = "https://app.rampsend.com/api/v1"
MAX_BODY_BYTES = 4_000_000
MAX_RETRIES_CAP = 5
MAX_RETRY_AFTER_S = 60
MAX_PAGES = 10_000
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
RESERVED_HEADERS = frozenset({"authorization", "content-type", "user-agent", "idempotency-key"})
USER_AGENT = f"rampsend-python/{__version__}"


class Op(NamedTuple):
    method: str
    path: str
    params_in: str  # "body" | "query"
    idempotent: bool  # takes an Idempotency-Key
    retry_safe: bool
    text: bool = False  # the answer is text (e.g. CSV), returned as str
    long_poll: Optional[Tuple[str, Optional[int]]] = None  # (query param holding the wait in seconds, its default)


# Extra time past a long poll's own wait before the SDK gives up on it.
LONG_POLL_GRACE_S = 15.0


def check_base_url(raw: str) -> str:
    try:
        u = urllib.parse.urlsplit(raw)
    except ValueError:
        raise ValueError("Rampsend: base_url is not a valid URL") from None
    if not u.scheme or not u.hostname:
        raise ValueError("Rampsend: base_url is not a valid URL")
    if u.username or u.password:
        raise ValueError("Rampsend: base_url can't contain credentials")
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise ValueError("Rampsend: base_url must use https")
    if u.query or u.fragment:
        raise ValueError("Rampsend: base_url can't have a query or fragment")
    return raw.rstrip("/")


def encode_segment(v: Any) -> str:
    if not isinstance(v, str) or not v:
        raise ValueError("Rampsend: path parameters must be non-empty strings")
    return urllib.parse.quote(v, safe="").replace(".", "%2E")


def build_path(template: str, args: List[str]) -> str:
    it = iter(args)
    count = [0]

    def sub(_: "re.Match[str]") -> str:
        count[0] += 1
        try:
            return encode_segment(next(it))
        except StopIteration:
            raise ValueError("Rampsend: wrong number of path parameters") from None

    out = re.sub(r"\{[^}]+\}", sub, template)
    if count[0] != len(args):
        raise ValueError("Rampsend: wrong number of path parameters")
    return out


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v)


def build_query(params: Optional[Mapping[str, Any]]) -> str:
    if not params:
        return ""
    if not isinstance(params, Mapping):
        raise TypeError("Rampsend: query parameters must be a dict")
    pairs: List[Tuple[str, str]] = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            pairs.extend((k, _scalar(x)) for x in v)
        elif isinstance(v, Mapping):
            pairs.extend((f"{k}[{sk}]", _scalar(sv)) for sk, sv in v.items() if sv is not None)
        else:
            pairs.append((k, _scalar(v)))
    q = urllib.parse.urlencode(pairs)
    return "?" + q if q else ""


def _json_default(o: Any) -> Any:
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    raise TypeError(f"Rampsend: can't send a {type(o).__name__} as JSON")


def backoff(attempt: int) -> float:
    return random.uniform(0, min(8.0, 0.5 * 2**attempt))


def clamp_retries(n: Any) -> int:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return 0
    return max(0, min(n, MAX_RETRIES_CAP))


def filter_headers(h: Optional[Mapping[str, str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (h or {}).items():
        if k.lower() in RESERVED_HEADERS:
            continue
        if any(c in str(k) + str(v) for c in "\r\n"):
            raise ValueError("Rampsend: header names and values can't contain line breaks")
        out[str(k)] = str(v)
    return out


def redact(key: str) -> str:
    i = key.find("_", 3)
    return key[: min(8, i + 1 if i >= 0 else 3)] + "…redacted"


class _Prepared(NamedTuple):
    url: str
    body: Optional[bytes]
    headers: Dict[str, str]
    retry_safe: bool
    max_retries: int
    timeout: float
    text: bool


class _Base:
    def __init__(self, api_key: str, base_url: str, timeout: float, max_retries: int, default_headers: Optional[Mapping[str, str]]) -> None:
        self.__api_key = api_key
        self.base_url = base_url
        self.timeout = float(timeout)
        self.max_retries = clamp_retries(max_retries)
        self.default_headers = filter_headers(default_headers)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(base_url={self.base_url!r}, api_key={redact(self.__api_key)!r})"

    def _prepare(self, op: Op, path_args: List[str], params: Any, *, idempotency_key: Optional[str], headers: Mapping[str, Any],
                 timeout: Optional[float], max_retries: Optional[int], extra_headers: Optional[Mapping[str, str]]) -> Tuple[_Prepared, Optional[RampsendError]]:
        url = self.base_url + build_path(op.path, path_args)
        body: Optional[bytes] = None
        if op.params_in == "query":
            url += build_query(params)
        elif params is not None:
            body = json.dumps(params, default=_json_default, ensure_ascii=False, separators=(",", ":")).encode()
        h: Dict[str, str] = {**self.default_headers, **filter_headers(extra_headers)}
        accept = "text/csv, text/plain;q=0.9, application/json;q=0.8" if op.text else "application/json"
        h.update({"Authorization": f"Bearer {self.__api_key}", "Accept": accept, "User-Agent": USER_AGENT})
        if body is not None:
            h["Content-Type"] = "application/json"
        if op.idempotent:
            h["Idempotency-Key"] = idempotency_key or str(uuid.uuid4())
        for name, value in headers.items():
            if value is not None:
                h[name] = str(value)
        eff_timeout = self.timeout if timeout is None else float(timeout)
        if op.long_poll and timeout is None:
            param, default = op.long_poll
            wait = (params or {}).get(param, default) if isinstance(params, Mapping) or params is None else default
            if isinstance(wait, (int, float)) and wait > 0:
                eff_timeout = max(eff_timeout, float(wait) + LONG_POLL_GRACE_S)
        prep = _Prepared(url, body, h, op.retry_safe or "Idempotency-Key" in h,
                         clamp_retries(self.max_retries if max_retries is None else max_retries),
                         eff_timeout, op.text)
        too_big = None
        if body is not None and len(body) > MAX_BODY_BYTES:
            too_big = make_error("The JSON body is over 4,000,000 bytes. Send large files with emails.attachments.create.", status=413, code="payload_too_large")
        return prep, too_big


def _parse(status: int, raw: bytes, headers: Mapping[str, str], text: bool = False) -> Any:
    data: Any = None
    ctype = headers.get("content-type", "application/json").lower()
    is_json = ctype.startswith("application/json") or ("+json" in ctype and ctype.startswith("application/"))
    if text and 200 <= status < 300 and not is_json:
        return raw.decode("utf-8", errors="replace")
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            if 200 <= status < 300:
                raise make_error("The API answered with something that isn't JSON", status=status, code="invalid_response", request_id=headers.get("x-request-id"))
    if not 200 <= status < 300:
        raise error_from_response(status, data, headers)
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None  # never follow: the key must not travel to another URL


class SyncTransport(_Base):
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self._opener = urllib.request.build_opener(_NoRedirect())

    def _send_once(self, p: _Prepared, method: str) -> Any:
        req = urllib.request.Request(p.url, data=p.body, method=method, headers=p.headers)
        try:
            with self._opener.open(req, timeout=p.timeout) as res:
                hdrs = {k.lower(): v for k, v in res.headers.items()}
                return _parse(res.status, res.read(MAX_RESPONSE_BYTES + 1), hdrs, p.text)
        except urllib.error.HTTPError as e:
            hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
            if 300 <= e.code < 400:
                raise make_error("The API answered with a redirect, which the SDK never follows", status=e.code, code="unexpected_redirect", request_id=hdrs.get("x-request-id")) from None
            raw = e.read(MAX_RESPONSE_BYTES + 1) if e.fp else b""
            return _parse(e.code, raw, hdrs)
        except (TimeoutError, OSError, urllib.error.URLError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason):
                raise make_error(f"No answer within {p.timeout:g} s", status=0, code="timeout") from None
            raise make_error(f"Couldn't reach the API: {type(reason).__name__}", status=0, code="network_error") from None

    def request(self, op: Op, path_args: List[str], params: Any, **kw: Any) -> Any:
        p, too_big = self._prepare(op, path_args, params, **kw)
        if too_big:
            raise too_big
        attempt = 0
        while True:
            try:
                return self._send_once(p, op.method)
            except RampsendError as e:
                if attempt >= p.max_retries or not is_retryable(e, p.retry_safe, MAX_RETRY_AFTER_S):
                    raise
                time.sleep(e.retry_after if e.retry_after is not None else backoff(attempt))
                attempt += 1

    def paginate(self, op: Op, path_args: List[str], params: Any, *, pagination: Dict[str, Any], **kw: Any) -> Iterator[Any]:
        q: Dict[str, Any] = dict(params or {})
        for _ in range(MAX_PAGES):
            page = self.request(op, path_args, q, **kw) or {}
            items = page.get(pagination["items"])
            if isinstance(items, list):
                yield from items
            if pagination["style"] == "cursor":
                nxt = page.get(pagination.get("next") or "next_cursor")
                if not isinstance(nxt, str) or not nxt:
                    return
                q[pagination["param"]] = nxt
            else:
                if page.get(pagination.get("has_more") or "has_more") is not True or not items:
                    return
                q[pagination["param"]] = int(q.get(pagination["param"]) or page.get(pagination["param"]) or 1) + 1


class AsyncTransport(_Base):
    def __init__(self, *a: Any, http_client: Any = None, **kw: Any) -> None:
        super().__init__(*a, **kw)
        try:
            import httpx
        except ImportError:  # pragma: no cover
            raise ImportError("AsyncRampsend needs httpx: pip install 'rampsend[async]'") from None
        self._httpx = httpx
        self._client = http_client or httpx.AsyncClient(follow_redirects=False)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _send_once(self, p: _Prepared, method: str) -> Any:
        httpx = self._httpx
        try:
            res = await self._client.request(method, p.url, content=p.body, headers=p.headers, timeout=p.timeout, follow_redirects=False)
        except httpx.TimeoutException:
            raise make_error(f"No answer within {p.timeout:g} s", status=0, code="timeout") from None
        except httpx.HTTPError as e:
            raise make_error(f"Couldn't reach the API: {type(e).__name__}", status=0, code="network_error") from None
        hdrs = {k.lower(): v for k, v in res.headers.items()}
        if 300 <= res.status_code < 400:
            raise make_error("The API answered with a redirect, which the SDK never follows", status=res.status_code, code="unexpected_redirect", request_id=hdrs.get("x-request-id"))
        return _parse(res.status_code, res.content[: MAX_RESPONSE_BYTES + 1], hdrs, p.text)

    async def request(self, op: Op, path_args: List[str], params: Any, **kw: Any) -> Any:
        p, too_big = self._prepare(op, path_args, params, **kw)
        if too_big:
            raise too_big
        attempt = 0
        while True:
            try:
                return await self._send_once(p, op.method)
            except RampsendError as e:
                if attempt >= p.max_retries or not is_retryable(e, p.retry_safe, MAX_RETRY_AFTER_S):
                    raise
                await asyncio.sleep(e.retry_after if e.retry_after is not None else backoff(attempt))
                attempt += 1

    async def paginate(self, op: Op, path_args: List[str], params: Any, *, pagination: Dict[str, Any], **kw: Any) -> AsyncIterator[Any]:
        q: Dict[str, Any] = dict(params or {})
        for _ in range(MAX_PAGES):
            page = await self.request(op, path_args, q, **kw) or {}
            items = page.get(pagination["items"])
            if isinstance(items, list):
                for item in items:
                    yield item
            if pagination["style"] == "cursor":
                nxt = page.get(pagination.get("next") or "next_cursor")
                if not isinstance(nxt, str) or not nxt:
                    return
                q[pagination["param"]] = nxt
            else:
                if page.get(pagination.get("has_more") or "has_more") is not True or not items:
                    return
                q[pagination["param"]] = int(q.get(pagination["param"]) or page.get(pagination["param"]) or 1) + 1
