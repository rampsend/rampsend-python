from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional


class RampsendError(Exception):
    """Every failure the SDK raises. ``code`` is the API's stable code, or a client-side one:
    ``network_error``, ``timeout``, ``invalid_response``, ``unexpected_redirect``,
    ``payload_too_large``. Never contains your API key."""

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "unknown",
        request_id: Optional[str] = None,
        errors: Optional[List[Dict[str, Any]]] = None,
        retry_after: Optional[int] = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.request_id = request_id
        self.errors: List[Dict[str, Any]] = errors or []
        self.retry_after = retry_after
        self.body = body

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status!r}, code={self.code!r}, message={self.message!r}, request_id={self.request_id!r})"

    def __str__(self) -> str:
        rid = f" (request {self.request_id})" if self.request_id else ""
        return f"{self.code}: {self.message}{rid}"


class AuthenticationError(RampsendError): ...
class PermissionDeniedError(RampsendError): ...
class NotFoundError(RampsendError): ...
class ConflictError(RampsendError): ...
class ValidationError(RampsendError): ...
class RateLimitError(RampsendError): ...
class ServerError(RampsendError): ...
class APIConnectionError(RampsendError): ...
class APITimeoutError(APIConnectionError): ...


def error_class(status: int, code: str) -> "type[RampsendError]":
    if code == "timeout":
        return APITimeoutError
    if status == 0:
        return APIConnectionError
    return {401: AuthenticationError, 403: PermissionDeniedError, 404: NotFoundError, 409: ConflictError, 429: RateLimitError}.get(
        status, ValidationError if status in (400, 413, 415, 422) else ServerError if status >= 500 else RampsendError
    )


def make_error(message: str, *, status: int, code: str, **kw: Any) -> RampsendError:
    cls: type[RampsendError] = error_class(status, code)
    return cls(message, status=status, code=code, **kw)


def error_from_response(status: int, body: Any, headers: Mapping[str, str]) -> RampsendError:
    b = body if isinstance(body, dict) else {}
    raw_code = b.get("code")
    code: str = raw_code if isinstance(raw_code, str) else ("internal_error" if status >= 500 else f"http_{status}")
    message = next((b[k] for k in ("error", "detail", "title") if isinstance(b.get(k), str) and b[k]), f"The API answered {status}")
    ra = (headers.get("retry-after") or "").strip()
    retry_after = int(ra) if ra.isdigit() else None
    instance = b.get("instance") if isinstance(b.get("instance"), str) else None
    errors = b.get("errors") if isinstance(b.get("errors"), list) else []
    err: RampsendError = make_error(message, status=status, code=code, request_id=headers.get("x-request-id") or instance, errors=errors, retry_after=retry_after, body=body)
    return err


# CONVENTIONS.md §6.6: the only codes retried on their own. Quota answers never are.
ALWAYS_RETRY = frozenset({"rate_limited", "recipient_rate_limited", "service_unavailable", "idempotency_conflict"})


def is_retryable(e: RampsendError, retry_safe: bool, max_retry_after: int = 60) -> bool:
    if e.retry_after is not None and e.retry_after > max_retry_after:
        return False
    if e.code in ALWAYS_RETRY:
        return True
    if not retry_safe:
        return False
    return e.code in ("network_error", "timeout") or e.status in (500, 502, 504)
