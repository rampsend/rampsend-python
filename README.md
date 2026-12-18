# Rampsend for Python

The official Python SDK for the [Rampsend](https://www.rampsend.com) email API: transactional and
marketing email, events, profiles, lists, automations, inboxes and webhooks.

- Every API operation, with typed requests and responses (`TypedDict`s: plain dicts at runtime).
- No runtime dependencies for the sync client. `AsyncRampsend` uses httpx (`pip install "rampsend[async]"`).
- Safe by default: HTTPS only, automatic idempotency keys, narrow retries that never work around a limit.
- Python 3.11+.

## Install

```bash
pip install rampsend
```

## Quick start

```python
from rampsend import Rampsend

client = Rampsend()  # reads RAMPSEND_API_KEY

email = client.emails.send({
    "from": "Acme <hello@acme.com>",
    "to": "ada@example.com",
    "subject": "Welcome to Acme",
    "html": "<p>Thanks for signing up, Ada.</p>",
})
print(email["id"])
```

The sender's domain must be verified in your workspace (`client.domains.create(...)`, then add
the records it lists).

## Authentication

Create an API key in the app under Developers → API keys and pass it as `Rampsend(api_key=...)`,
or set `RAMPSEND_API_KEY`. Keys carry scopes (`send`, `read`, `contacts`, …); a call outside them
raises `PermissionDeniedError` with code `missing_scope`. Keep keys on your server.

## Sending

```python
# Up to 100 emails in one request
client.emails.batch.send([
    {"from": "Acme <hello@acme.com>", "to": "ada@example.com", "subject": "Your receipt", "html": html},
    {"from": "Acme <hello@acme.com>", "to": "alan@example.com", "subject": "Your receipt", "html": html},
], batch_validation="permissive")

# At a set time, and cancel before it goes
sent = client.emails.send({**email, "scheduled_at": "2027-01-05T09:00:00+01:00"})
client.emails.cancel(sent["id"])
```

Request and response fields are exactly the API's (`reply_to`, `scheduled_at`, `template_id`),
so the [API reference](https://www.rampsend.com/developers) applies word for word.

### Idempotency

Calls that create something send an `Idempotency-Key`: a random one per call, reused on retries,
so a retry never sends twice. Pass your own to make retries across processes safe:

```python
client.emails.send(email, idempotency_key=f"order-confirmation/{order.id}")
```

## Async

```python
from rampsend import AsyncRampsend

async with AsyncRampsend() as client:
    await client.emails.send({...})
    async for email in client.emails.list_all({"status": "bounced"}):
        print(email["id"])
```

## Errors

Failures raise `RampsendError` or a subclass: `AuthenticationError` (401),
`PermissionDeniedError` (403), `NotFoundError` (404), `ConflictError` (409), `ValidationError`
(400, 413, 415, 422), `RateLimitError` (429), `ServerError` (5xx), `APIConnectionError`,
`APITimeoutError`.

```python
from rampsend import RampsendError, ValidationError

try:
    client.emails.send(email)
except ValidationError as e:
    for problem in e.errors:          # [{"pointer": "#/to/1", "detail": "..."}]
        print(problem["pointer"], problem["detail"])
except RampsendError as e:
    print(e.status, e.code, e.message, e.request_id)
```

`code` is stable: branch on it. Client-side codes: `network_error`, `timeout`,
`invalid_response`, `unexpected_redirect`, `payload_too_large`.

## Retries

The SDK retries on its own only when waiting is the right answer: `rate_limited` and
`recipient_rate_limited` (after `Retry-After`), `service_unavailable` and `idempotency_conflict`;
plus server errors, timeouts and dropped connections when the call is safe to repeat (reads,
replacements, deletes, and anything carrying an idempotency key). It never retries a plan, daily
or trial limit, and never waits more than 60 seconds. Default 2 retries with jittered backoff;
set `max_retries` (up to 5) on the client or per call, `0` to turn them off. `timeout` (seconds,
default 30) works the same way.

## Pagination

List methods return one page. Paginated lists also have `list_all()`, which walks every page:

```python
for email in client.emails.list_all({"status": "bounced"}):
    print(email["id"], email["to"])
```

## Webhooks

Rampsend signs webhooks with the Standard Webhooks scheme. Verify with the **raw** body:

```python
from rampsend import WebhookVerificationError, verify_webhook

# Django
def rampsend_webhook(request):
    try:
        event = verify_webhook(request.body, request.headers, settings.RAMPSEND_WEBHOOK_SECRET)
    except WebhookVerificationError:
        return HttpResponse(status=400)
    if event["type"] == "email.bounced":
        ...
    return HttpResponse(status=204)
```

Retries carry the same `webhook-id`: use it to drop duplicates. `client.webhooks.verify` is the
same function.

## Two-step changes

Some changes (publishing an automation, erasing a person's data, removing a suppression, …) can
answer with a summary and a `confirm_token` instead of acting. Show the summary to a person; to
apply, repeat the call with `confirm_token` in the params. The SDK never confirms for you.

## Every resource

`account`, `analytics`, `automations`, `csat`, `domains`, `draft_feedback`, `draft_requests`,
`drafts`, `emails`, `events`, `goodwill_coupons`, `inboxes`, `inbox_labels`, `inbox_messages`,
`inbox_senders`, `lists`, `metrics`, `privacy`, `profiles`, `saved_replies`, `scheduled_replies`,
`segments`, `settings`, `slack`, `store_actions`, `suppressions`, `threads`, `webhooks`. Method
names match the Node.js SDK in snake_case (`account.get_credits`, `lists.profiles.add`); the
[Node.js reference](https://github.com/rampsend/rampsend-node/blob/main/REFERENCE.md) lists every one.

## Security

- HTTPS only (`http://localhost` for tests); redirects are refused, so the key only ever goes to the API.
- The key is never in errors, `repr()` or logs.
- Ids are percent-encoded into paths, so untrusted input can't reach another endpoint.
- No telemetry: the only thing the SDK says about itself is `User-Agent: rampsend-python/<version>`.
- No runtime dependencies for the sync client.

Found a security issue? Email security@email.rampsend.com rather than opening an issue.

## Differences from the conventions

- Errors are raised (the Python idiom), not returned.
- `list_all()` is the auto-pager (`listAll()` in Node).

## License

MIT

## About this repository

This repository is a read-only mirror. The Rampsend Python SDK is developed in Rampsend's main
repository and copied here automatically on every change, so the code you see is exactly what
we ship. Generated folders are written from the Rampsend API description (`spec/` when present);
please don't edit them by hand.

- **Bugs and ideas:** open an issue here. We read every one.
- **Pull requests:** welcome as a way to show a fix. We port it into the main repository and
  credit you; the pull request itself is then closed, because the next sync would overwrite it.
- **Security issues:** never open a public issue. See [SECURITY.md](SECURITY.md).
