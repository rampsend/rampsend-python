# FastAPI: pip install fastapi uvicorn "rampsend[async]"
import os

from fastapi import FastAPI, HTTPException, Request, Response

from rampsend import AsyncRampsend, RampsendError, WebhookVerificationError, verify_webhook

app = FastAPI()
client = AsyncRampsend()


@app.post("/signup")
async def signup(email: str):
    try:
        sent = await client.emails.send(
            {"from": "Acme <hello@acme.com>", "to": email, "subject": "Welcome to Acme", "html": "<p>Thanks for joining.</p>"},
            idempotency_key=f"welcome/{email}",
        )
    except RampsendError as e:
        raise HTTPException(502, e.code)
    return {"id": sent["id"]}


@app.post("/webhooks/rampsend")
async def rampsend_webhook(request: Request):
    raw = await request.body()  # the raw bytes: don't parse before verifying
    try:
        event = verify_webhook(raw, request.headers, os.environ["RAMPSEND_WEBHOOK_SECRET"])
    except WebhookVerificationError:
        raise HTTPException(400, "invalid signature")
    print(event["type"])
    return Response(status_code=204)
