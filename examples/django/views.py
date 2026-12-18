# Django: send on sign-up and receive webhooks. settings.RAMPSEND_WEBHOOK_SECRET = "whsec_…"
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from rampsend import Rampsend, RampsendError, WebhookVerificationError, verify_webhook

client = Rampsend()  # RAMPSEND_API_KEY from the environment


@require_POST
def signup(request):
    email = request.POST["email"]
    try:
        sent = client.emails.send(
            {"from": "Acme <hello@acme.com>", "to": email, "subject": "Welcome to Acme", "html": "<p>Thanks for joining.</p>"},
            idempotency_key=f"welcome/{email}",
        )
    except RampsendError as e:
        return JsonResponse({"error": e.code}, status=502)
    return JsonResponse({"id": sent["id"]})


@csrf_exempt  # webhooks are authenticated by their signature instead
@require_POST
def rampsend_webhook(request):
    try:
        event = verify_webhook(request.body, request.headers, settings.RAMPSEND_WEBHOOK_SECRET)
    except WebhookVerificationError:
        return HttpResponse(status=400)
    if event["type"] in ("email.bounced", "email.complained"):
        pass  # stop emailing this address in your own records
    return HttpResponse(status=204)
