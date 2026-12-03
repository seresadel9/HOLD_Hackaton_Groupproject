import hmac
import json
import os
import time
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from src.gpa import config
from src.gpa.channels.whatsapp import verify_signature
from src.gpa.storage.repository import ServiceError

router = APIRouter()


@router.get("/webhooks/whatsapp")
def verify(request: Request):
    expected = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    token = request.query_params.get("hub.verify_token", "")
    if not expected or request.query_params.get("hub.mode") != "subscribe" or not hmac.compare_digest(token, expected):
        raise ServiceError("Webhook verification failed.", 403)
    return PlainTextResponse(request.query_params.get("hub.challenge", ""))


@router.post("/webhooks/whatsapp")
async def inbound(request: Request):
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("x-hub-signature-256")):
        raise ServiceError("Invalid webhook signature.", 403)
    store = request.app.state.store
    try:
        payload = json.loads(raw)
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                if value.get("metadata", {}).get("phone_number_id") != os.environ.get("WHATSAPP_PHONE_NUMBER_ID"):
                    continue
                for event in value.get("messages", []):
                    binding = store.binding("whatsapp", event.get("from", ""))
                    if not binding or event.get("type") != "text":
                        continue
                    text = event.get("text", {}).get("body", "").strip()
                    if not text or len(text) > config.MESSAGE_MAX_CHARS:
                        continue
                    try:
                        ctx = store.context_for_message({"session_hash": binding["session_hash"]})
                        if ctx.mode != "live":
                            continue
                        store.enqueue(ctx, text, "wa_" + event["id"], "whatsapp")
                        with store.db.transaction() as con:
                            con.execute("UPDATE bindings SET last_inbound=? WHERE channel='whatsapp' AND address=?",
                                        (min(float(event.get("timestamp", time.time())), time.time()), binding["address"]))
                    except ServiceError:
                        # A permanent quota/enrollment failure must not create a retry storm.
                        continue
                for status in value.get("statuses", []):
                    state = {"delivered": "delivered", "read": "delivered", "failed": "failed"}.get(status.get("status"))
                    if state:
                        with store.db.transaction() as con:
                            con.execute("UPDATE actions SET status=? WHERE provider_id=? AND channel='whatsapp' "
                                        "AND status IN ('provider_accepted','uncertain')",
                                        (state, status.get("id", "")))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ServiceError("Invalid webhook event.")
    return {"received": True}
