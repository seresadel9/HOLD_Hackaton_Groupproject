"""Connectivity test: send ONE WhatsApp message to your own phone via the Twilio sandbox.

This deliberately bypasses the app's approval gate. It only proves the credentials
work. Real app messages always go through outbox propose -> approve.

Setup (.env in the repo root, never committed):
    TWILIO_ACCOUNT_SID=AC...
    TWILIO_AUTH_TOKEN=...
    TWILIO_WHATSAPP_FROM=whatsapp:+14155238886     # sandbox number from the Twilio console
    TEST_WHATSAPP_TO=+1XXXXXXXXXX                  # YOUR phone, with country code

Your phone must first send "join <two-words>" to the sandbox number in WhatsApp.

Run from the repo root:
    python scripts/send_test_whatsapp.py
    python scripts/send_test_whatsapp.py "custom message text"
    python scripts/send_test_whatsapp.py --template HXxxxxxxxx   # trial sender: templates only

Free text needs the classic sandbox (+14155238886) or an upgraded account.
The Twilio trial sender ("join twilio-trial") accepts only Twilio-provided templates (ContentSid HX...).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from src.gpa.channels.twilio_whatsapp import send  # noqa: E402


def send_template(to, content_sid):
    """Trial-sender path: send a Twilio-provided template by its HX... ContentSid."""
    import httpx
    if not content_sid.startswith("HX"):
        sys.exit("Give the template id: --template HX... (find it in Console > Messaging > Content Template Builder,"
                 " or on the Try out WhatsApp page).")
    sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", auth=(sid, token),
                   data={"From": os.environ["TWILIO_WHATSAPP_FROM"], "To": f"whatsapp:{to}",
                         "ContentSid": content_sid}, timeout=15)
    r.raise_for_status()
    return r.json()["sid"]


def main():
    to = os.environ.get("TEST_WHATSAPP_TO", "").strip()
    if not to:
        sys.exit("Set TEST_WHATSAPP_TO=+1XXXXXXXXXX in .env (your phone, with country code).")
    args = sys.argv[1:]
    try:
        if args and args[0] == "--template":
            sid = send_template(to, args[1] if len(args) > 1 else os.environ.get("TWILIO_CONTENT_SID", ""))
        else:
            sid = send(to, args[0] if args else "FairShare test: Twilio WhatsApp is connected. (mock message)")
    except Exception as exc:  # show the useful part of Twilio's error
        detail = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        sys.exit(f"Send failed: {detail}")
    print(f"Sent. Twilio message id: {sid}. Check WhatsApp on {to[:-4]}****.")


if __name__ == "__main__":
    main()
