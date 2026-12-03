"""Twilio WhatsApp sandbox adapter.  Owner: C (Mia).

Used instead of Meta's Cloud API because Meta phone verification was blocked.
Same interface as the other channels:

    send(address, body) -> provider message id (Twilio "SM..." sid)

Config (.env, never committed):
    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM=whatsapp:+14155238886
"""
import base64
import hashlib
import hmac
import os
import re

import httpx

from src.gpa import config
from src.gpa.storage.repository import ServiceError

API = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


def _whatsapp(address: str) -> str:
    number = address.removeprefix("whatsapp:").strip()
    if not re.fullmatch(r"\+\d{8,15}", number):
        raise ServiceError("Recipient must be an E.164 number like +18605551234.", 400)
    return f"whatsapp:{number}"


def send(address: str, body: str) -> str:
    sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    sender = os.environ.get("TWILIO_WHATSAPP_FROM", "")
    if not sid.startswith("AC") or not token or not sender.startswith("whatsapp:+"):
        # ServiceError -> delivery marks the action "failed" (config missing), never "uncertain".
        raise ServiceError("Twilio credentials are not configured.", 503)
    response = httpx.post(
        API.format(sid=sid),
        auth=(sid, token),
        data={"From": sender, "To": _whatsapp(address), "Body": body},
        timeout=config.PROVIDER_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()["sid"]


def verify_signature(url: str, params: dict, signature: str | None) -> bool:
    """Twilio X-Twilio-Signature: base64(HMAC-SHA1(auth_token, url + sorted key+value pairs)).
    For the inbound webhook (Phase 3). `url` must be the exact public URL Twilio called."""
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    if not token or not signature:
        return False
    payload = url + "".join(k + params[k] for k in sorted(params))
    expected = base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(signature, expected)
