# Flask: pip install flask rampsend
import os

from flask import Flask, abort, request

from rampsend import Rampsend, WebhookVerificationError, verify_webhook

app = Flask(__name__)
client = Rampsend()


@app.post("/signup")
def signup():
    sent = client.emails.send({"from": "Acme <hello@acme.com>", "to": request.form["email"], "subject": "Welcome", "html": "<p>Hi!</p>"})
    return {"id": sent["id"]}


@app.post("/webhooks/rampsend")
def rampsend_webhook():
    try:
        event = verify_webhook(request.get_data(), request.headers, os.environ["RAMPSEND_WEBHOOK_SECRET"])
    except WebhookVerificationError:
        abort(400)
    print(event["type"])
    return "", 204
