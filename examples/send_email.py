"""python examples/send_email.py  (needs RAMPSEND_API_KEY and a verified sending domain)"""
from rampsend import Rampsend, RampsendError

client = Rampsend()
try:
    email = client.emails.send({
        "from": "Acme <hello@acme.com>",
        "to": "ada@example.com",
        "subject": "Your order is on its way",
        "html": "<p>Hi Ada, your order shipped today.</p>",
        "tags": {"type": "shipping"},
    })
    print("Accepted:", email["id"], email.get("status"))
except RampsendError as e:
    raise SystemExit(f"{e.code}: {e.message} (request {e.request_id})")
