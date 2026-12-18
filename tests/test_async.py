import asyncio
import json

import httpx
import pytest

from rampsend import AsyncRampsend, RateLimitError

KEY = "rs_test_0123456789abcdefSECRET"


def run(coro):
    return asyncio.run(coro)


def mock(responses):
    calls = []
    queue = list(responses)

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        r = queue.pop(0) if queue else {"status": 200, "body": {}}
        return httpx.Response(r["status"], json=r.get("body"), headers={"x-request-id": "req_1", **(r.get("headers") or {})})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


def test_async_send_and_pages():
    async def go():
        http, calls = mock([
            {"status": 200, "body": {"id": "e1", "data": []}},
            {"status": 200, "body": {"data": [{"id": "1"}], "next_cursor": "c"}},
            {"status": 200, "body": {"data": [{"id": "2"}], "next_cursor": None}},
        ])
        async with AsyncRampsend(KEY, base_url="https://api.test/api/v1", http_client=http) as c:
            out = await c.emails.send({"from": "a@acme.com", "to": "b@example.com", "subject": "x", "text": "y"})
            assert out["id"] == "e1"
            assert calls[0].headers["authorization"] == f"Bearer {KEY}"
            assert json.loads(calls[0].content)["to"] == "b@example.com"
            ids = [e["id"] async for e in c.emails.list_all()]
            assert ids == ["1", "2"]
    run(go())


def test_async_quota_not_retried():
    async def go():
        http, calls = mock([{"status": 429, "body": {"code": "plan_limit_reached", "error": "x"}, "headers": {"retry-after": "0"}}])
        c = AsyncRampsend(KEY, base_url="https://api.test/api/v1", http_client=http)
        with pytest.raises(RateLimitError):
            await c.emails.send({"from": "a@acme.com", "to": "b@example.com", "subject": "x", "text": "y"})
        assert len(calls) == 1
        await c.aclose()
    run(go())
