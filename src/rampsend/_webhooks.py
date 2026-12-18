"""Webhook signature verification (Standard Webhooks), done locally: no request, no API key."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from typing import Any, Mapping, Optional, Union

WEBHOOK_TOLERANCE_SECONDS = 300


class WebhookVerificationError(Exception):
    """The request isn't a valid, fresh Rampsend webhook. The message never contains the secret."""


def _header(headers: Mapping[str, Any], name: str) -> Optional[str]:
    for k, v in headers.items():
        if isinstance(k, str) and k.lower() == name:
            if isinstance(v, (list, tuple)):
                return v[0] if len(v) == 1 and isinstance(v[0], str) else None
            return v if isinstance(v, str) else None
    getter = getattr(headers, "get", None)
    return getter(name) if getter else None


def _secret_bytes(secret: str) -> bytes:
    if not isinstance(secret, str) or not secret:
        raise WebhookVerificationError("No webhook secret given")
    raw = secret[6:] if secret.startswith("whsec_") else secret
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise WebhookVerificationError("The secret isn't valid base64") from None
    if len(key) < 16:
        raise WebhookVerificationError("The webhook secret is too short")
    return key


def sign_webhook(payload: Union[str, bytes], msg_id: str, timestamp: int, secret: str) -> str:
    """``v1,<base64>`` for a payload, as Rampsend signs it (for your tests)."""
    body = payload.encode() if isinstance(payload, str) else payload
    mac = hmac.new(_secret_bytes(secret), f"{msg_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()


def verify_webhook(
    payload: Union[str, bytes, bytearray],
    headers: Mapping[str, Any],
    secret: str,
    *,
    tolerance: int = WEBHOOK_TOLERANCE_SECONDS,
    now: Optional[int] = None,
) -> Any:
    """Verify a webhook and return its parsed event, or raise WebhookVerificationError.

    ``payload`` must be the RAW request body exactly as received (``request.body`` in Django,
    ``await request.body()`` in FastAPI, ``request.get_data()`` in Flask), not parsed JSON.
    """
    if isinstance(payload, (bytes, bytearray)):
        body = bytes(payload)
    elif isinstance(payload, str):
        body = payload.encode()
    else:
        raise WebhookVerificationError("Pass the raw request body (str or bytes), not a parsed object")
    msg_id = _header(headers, "webhook-id")
    ts = _header(headers, "webhook-timestamp")
    sig = _header(headers, "webhook-signature")
    if not msg_id or not ts or not sig:
        raise WebhookVerificationError("Missing webhook-id, webhook-timestamp or webhook-signature header")
    if not re.fullmatch(r"\d{1,12}", ts):
        raise WebhookVerificationError("Invalid webhook-timestamp")
    current = int(time.time()) if now is None else now
    if abs(current - int(ts)) > tolerance:
        raise WebhookVerificationError("The webhook timestamp is too old or too far in the future")
    expected = sign_webhook(body, msg_id, int(ts), secret)[3:]
    ok = False
    for part in sig.split(" "):
        version, _, value = part.partition(",")
        if version == "v1" and value and hmac.compare_digest(value.encode(), expected.encode()):
            ok = True
    if not ok:
        raise WebhookVerificationError("No matching signature")
    try:
        return json.loads(body)
    except ValueError:
        raise WebhookVerificationError("The payload isn't JSON") from None
