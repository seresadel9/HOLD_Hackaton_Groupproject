"""Direct Meta WhatsApp Cloud API adapter. No browser automation or private-chat access."""
import hashlib
import hmac
import os
import re
import httpx
from src.gpa import config
from src.gpa.storage.repository import ServiceError


def verify_signature(body, signature):
    secret = os.environ.get("META_APP_SECRET", "")
    if not secret or not signature:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def send(address, body):
    token, phone_id = os.environ.get("WHATSAPP_ACCESS_TOKEN"), os.environ.get("WHATSAPP_PHONE_NUMBER_ID")
    version = os.environ.get("WHATSAPP_API_VERSION", "v22.0")
    if not token or not phone_id or not phone_id.isdigit() or not re.fullmatch(r"v\d+\.\d+", version):
        raise ServiceError("WhatsApp credentials are not configured.", 503)
    response = httpx.post(
        f"https://graph.facebook.com/{version}/{phone_id}/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"messaging_product": "whatsapp", "to": address, "type": "text", "text": {"body": body}},
        timeout=config.PROVIDER_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()["messages"][0]["id"]
