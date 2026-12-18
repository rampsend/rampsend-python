import base64

import pytest

from rampsend import Rampsend, WebhookVerificationError, verify_webhook

SECRET = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
ID = "msg_p5jXN8AQM9LWM0D4loKWxJek"
TS = 1614265330
BODY = '{"test": 2432232314}'
SIG = "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="


def h(sig=SIG, ts=str(TS)):
    return {"webhook-id": ID, "webhook-timestamp": ts, "webhook-signature": sig}


def test_reference_vector():
    assert verify_webhook(BODY, h(), SECRET, now=TS) == {"test": 2432232314}


def test_on_the_client_with_bytes_and_any_case_headers():
    c = Rampsend("rs_test_x")
    headers = {"Webhook-Id": ID, "Webhook-Timestamp": str(TS), "Webhook-Signature": SIG}
    assert c.webhooks.verify(BODY.encode(), headers, SECRET, now=TS + 10) == {"test": 2432232314}


def test_any_of_several_signatures():
    assert verify_webhook(BODY, h(f"v1,Zm9v v2,abc {SIG}"), SECRET, now=TS)


@pytest.mark.parametrize("kwargs", [
    dict(payload=BODY.replace("2", "3")),
    dict(secret="whsec_" + base64.b64encode(bytes(24)).decode()),
    dict(now=TS + 301),
    dict(now=TS - 301),
    dict(headers={"webhook-id": ID}),
    dict(headers=h(SIG.replace("v1", "v2"))),
    dict(payload={"test": 1}),
    dict(headers=h(SIG, "12abc")),
])
def test_rejects(kwargs):
    args = dict(payload=BODY, headers=h(), secret=SECRET, now=TS) | kwargs
    with pytest.raises(WebhookVerificationError) as e:
        verify_webhook(args["payload"], args["headers"], args["secret"], now=args["now"])
    assert SECRET[6:] not in str(e.value)
