import json

import pytest

import rampsend
from rampsend import NotFoundError, RampsendError, RateLimitError, Rampsend, ValidationError
from rampsend._generated.resources import OPERATIONS

from .conftest import KEY


def test_every_operation_is_reachable(client):
    for name in OPERATIONS:
        obj = client
        for part in name.split("."):
            obj = getattr(obj, part)
        assert callable(obj), name
    assert len(OPERATIONS) > 180


def test_send_email(client, server):
    server.queue.append({"status": 200, "body": {"id": "e1", "status": "queued", "data": []}})
    out = client.emails.send({"from": "Acme <hello@acme.com>", "to": "ada@example.com", "subject": "Hi", "html": "<p>Hi</p>"})
    assert out["id"] == "e1"
    c = server.calls[0]
    assert c["method"] == "POST" and c["path"] == "/api/v1/emails"
    assert c["headers"]["authorization"] == f"Bearer {KEY}"
    assert c["headers"]["user-agent"] == f"rampsend-python/{rampsend.__version__}"
    assert c["headers"]["content-type"] == "application/json"
    assert len(c["headers"]["idempotency-key"]) == 36
    assert json.loads(c["body"]) == {"from": "Acme <hello@acme.com>", "to": "ada@example.com", "subject": "Hi", "html": "<p>Hi</p>"}


def test_caller_idempotency_key_and_header_options(client, server):
    client.emails.batch.send([{"from": "a@acme.com", "to": "b@example.com", "subject": "x", "text": "y"}], idempotency_key="order-42", batch_validation="permissive")
    h = server.calls[0]["headers"]
    assert h["idempotency-key"] == "order-42" and h["x-batch-validation"] == "permissive"


def test_path_params_are_encoded(client, server):
    client.emails.get("../domains")
    client.automations.emails.get("f/1", "n?x#y")
    assert server.calls[0]["path"] == "/api/v1/emails/%2E%2E%2Fdomains"
    assert server.calls[1]["path"] == "/api/v1/flows/f%2F1/messages/n%3Fx%23y"
    with pytest.raises(ValueError):
        client.emails.get("")


def test_query_encoding(client, server):
    server.queue.append({"status": 200, "body": {"data": [], "next_cursor": None}})
    client.emails.list({"status": "sent", "tag": {"campaign": "spring sale"}, "to": None, "limit": 50, "scheduled": True})
    assert server.calls[0]["path"] == "/api/v1/emails?status=sent&tag%5Bcampaign%5D=spring+sale&limit=50&scheduled=true"


def test_extra_headers_cannot_replace_auth(client, server):
    client.account.get(extra_headers={"Authorization": "Bearer stolen", "X-Trace": "1"})
    assert server.calls[0]["headers"]["authorization"] == f"Bearer {KEY}"
    assert server.calls[0]["headers"]["x-trace"] == "1"
    with pytest.raises(ValueError):
        client.account.get(extra_headers={"X-Bad": "a\r\nInjected: 1"})


def test_body_size_limit(client, server):
    with pytest.raises(ValidationError) as e:
        client.emails.send({"from": "a@acme.com", "to": "b@example.com", "subject": "x", "html": "x" * 4_000_001})
    assert e.value.code == "payload_too_large" and server.calls == []


def test_typed_errors(client, server):
    server.queue.append({"status": 422, "body": {"error": "to is required", "code": "validation_error", "errors": [{"pointer": "#/to", "detail": "Required"}]}})
    with pytest.raises(ValidationError) as e:
        client.emails.send({"from": "a@acme.com", "to": "", "subject": "x"})
    assert e.value.code == "validation_error" and e.value.request_id == "req_123" and e.value.errors[0]["pointer"] == "#/to"
    server.queue.append({"status": 404, "body": {"error": "No such email", "code": "not_found"}})
    with pytest.raises(NotFoundError):
        client.emails.get("x")
    server.queue.append({"status": 200, "raw": b"<html>"})
    with pytest.raises(RampsendError) as e2:
        client.account.get()
    assert e2.value.code == "invalid_response"


def test_retries_rate_limited_keeping_the_key(client, server):
    server.queue += [{"status": 429, "body": {"code": "rate_limited", "error": "x"}, "headers": {"retry-after": "0"}}, {"status": 200, "body": {"id": "e1", "data": []}}]
    assert client.emails.send({"from": "a@acme.com", "to": "b@example.com", "subject": "x", "text": "y"})["id"] == "e1"
    assert len(server.calls) == 2
    assert server.calls[0]["headers"]["idempotency-key"] == server.calls[1]["headers"]["idempotency-key"]


@pytest.mark.parametrize("code", ["plan_limit_reached", "daily_limit_reached", "trial_limit_reached", "agent_subscribe_limit", "scheduled_limit_reached"])
def test_never_retries_quota(client, server, code):
    server.queue += [{"status": 429, "body": {"code": code, "error": "limit"}, "headers": {"retry-after": "0"}}, {"status": 200, "body": {}}]
    with pytest.raises(RateLimitError) as e:
        client.emails.send({"from": "a@acme.com", "to": "b@example.com", "subject": "x", "text": "y"})
    assert e.value.code == code and len(server.calls) == 1


def test_no_retry_when_retry_after_is_long(client, server):
    server.queue.append({"status": 429, "body": {"code": "rate_limited", "error": "x"}, "headers": {"retry-after": "120"}})
    with pytest.raises(RateLimitError) as e:
        client.account.get()
    assert e.value.retry_after == 120 and len(server.calls) == 1


def test_500_retried_on_get_not_on_plain_post(server):
    c = Rampsend(KEY, base_url=server.url, max_retries=1)
    server.queue += [{"status": 500, "body": {"code": "internal_error", "error": "x"}}, {"status": 200, "body": {}}]
    c.account.get()
    assert len(server.calls) == 2
    server.calls.clear()
    server.queue += [{"status": 500, "body": {"code": "internal_error", "error": "x"}}, {"status": 200, "body": {}}]
    with pytest.raises(RampsendError):
        c.lists.create({"name": "VIP"})
    assert len(server.calls) == 1


def test_network_error_retried_then_reported():
    c = Rampsend(KEY, base_url="http://127.0.0.1:9/api/v1", max_retries=1)
    with pytest.raises(RampsendError) as e:
        c.account.get()
    assert e.value.code == "network_error"


def test_max_retries_capped(server):
    c = Rampsend(KEY, base_url=server.url, max_retries=50)
    server.queue += [{"status": 503, "body": {"code": "service_unavailable", "error": "x"}, "headers": {"retry-after": "0"}}] * 10
    with pytest.raises(RampsendError):
        c.account.get()
    assert len(server.calls) == 6


def test_base_url_rules():
    with pytest.raises(ValueError, match="https"):
        Rampsend(KEY, base_url="http://api.example.com")
    with pytest.raises(ValueError, match="credentials"):
        Rampsend(KEY, base_url="https://u:p@api.example.com")
    assert Rampsend(KEY, base_url="http://localhost:3000/api/v1").base_url == "http://localhost:3000/api/v1"


def test_needs_a_key(monkeypatch):
    monkeypatch.delenv("RAMPSEND_API_KEY", raising=False)
    with pytest.raises(ValueError, match="missing API key"):
        Rampsend()


def test_key_never_shown(client, server):
    server.queue.append({"status": 401, "body": {"error": "The API key is missing, revoked or wrong", "code": "invalid_api_key"}})
    assert "SECRET" not in repr(client) and "SECRET" not in repr(client._transport) and "SECRET" not in str(vars(client))
    with pytest.raises(RampsendError) as e:
        client.account.get()
    assert "SECRET" not in repr(e.value) and "SECRET" not in str(e.value) and "SECRET" not in str(vars(e.value))


def test_redirect_is_refused(client, server):
    server.queue.append({"status": 302, "body": None, "headers": {"location": "https://evil.example/steal"}})
    with pytest.raises(RampsendError) as e:
        client.account.get()
    assert e.value.code == "unexpected_redirect" and len(server.calls) == 1


def test_cursor_pagination(client, server):
    server.queue += [{"status": 200, "body": {"data": [{"id": "1"}, {"id": "2"}], "next_cursor": "c2"}}, {"status": 200, "body": {"data": [{"id": "3"}], "next_cursor": None}}]
    assert [e["id"] for e in client.emails.list_all({"limit": 2})] == ["1", "2", "3"]
    assert "cursor=c2" in server.calls[1]["path"]


def test_page_pagination(client, server):
    server.queue += [{"status": 200, "body": {"data": [{"id": "1"}], "page": 1, "has_more": True}}, {"status": 200, "body": {"data": [{"id": "2"}], "page": 2, "has_more": False}}]
    assert [p["id"] for p in client.profiles.list_all()] == ["1", "2"]
    assert "page=2" in server.calls[1]["path"]


def test_csv_answers_are_strings(client, server):
    server.queue.append({"status": 200, "raw": b"email,status\nada@example.com,ok\n", "headers": {"content-type": "text/csv; charset=utf-8"}})
    out = client.imports.get_results_csv("imp_1")
    assert out == "email,status\nada@example.com,ok\n"
    assert server.calls[0]["headers"]["accept"].startswith("text/csv")


def test_csv_endpoint_errors_still_raise(client, server):
    server.queue.append({"status": 404, "body": {"error": {"code": "not_found", "message": "No such import"}}})
    with pytest.raises(NotFoundError):
        client.imports.get_results_csv("imp_1")


def test_long_poll_stretches_the_timeout(server):
    from rampsend._transport import LONG_POLL_GRACE_S, Op, SyncTransport

    t = SyncTransport(KEY, server.url, 2.0, 0, None)
    op = Op("GET", "/inboxes/{id}/wait", "query", False, True, long_poll=("timeout", 25))
    p, _ = t._prepare(op, ["i1"], {"timeout": 40}, idempotency_key=None, headers={}, timeout=None, max_retries=None, extra_headers=None)
    assert p.timeout == 40 + LONG_POLL_GRACE_S
    p, _ = t._prepare(op, ["i1"], None, idempotency_key=None, headers={}, timeout=None, max_retries=None, extra_headers=None)
    assert p.timeout == 25 + LONG_POLL_GRACE_S
    p, _ = t._prepare(op, ["i1"], {"timeout": 40}, idempotency_key=None, headers={}, timeout=3, max_retries=None, extra_headers=None)
    assert p.timeout == 3.0
