"""The official Python SDK for the Rampsend email API."""
from ._client import AsyncRampsend, Rampsend
from ._errors import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RampsendError,
    RateLimitError,
    ServerError,
    ValidationError,
)
from ._generated.types import API_VERSION
from ._version import __version__
from ._webhooks import WEBHOOK_TOLERANCE_SECONDS, WebhookVerificationError, sign_webhook, verify_webhook

__all__ = [
    "Rampsend", "AsyncRampsend", "RampsendError", "AuthenticationError", "PermissionDeniedError", "NotFoundError",
    "ConflictError", "ValidationError", "RateLimitError", "ServerError", "APIConnectionError", "APITimeoutError",
    "WebhookVerificationError", "verify_webhook", "sign_webhook", "WEBHOOK_TOLERANCE_SECONDS", "API_VERSION", "__version__",
]
