"""Opt-in email transport using a dedicated TLS-enabled bot mailbox."""
import email
import email.policy  # used by poll_once(); must be imported explicitly
import imaplib
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

from src.gpa import config
from src.gpa.storage.repository import digest


def send(address, body):
    message = EmailMessage()
    message["From"] = os.environ["EMAIL_FROM"]
    message["To"] = address
    message["Subject"] = "FairShare: your approved reply"
    message["Message-ID"] = make_msgid()
    message.set_content(body + "\n\nReply in your enrolled FairShare thread with its access token.")
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "465")),
                         timeout=config.PROVIDER_TIMEOUT_SECONDS, context=ssl.create_default_context()) as smtp:
        smtp.login(os.environ["EMAIL_USER"], os.environ["EMAIL_PASSWORD"])
        smtp.send_message(message)
    return message["Message-ID"]


def poll_once(store):
    """Run from the operator CLI. A bearer thread token is required in the subject."""
    with imaplib.IMAP4_SSL(os.environ["IMAP_HOST"], timeout=config.PROVIDER_TIMEOUT_SECONDS) as inbox:
        inbox.login(os.environ["EMAIL_USER"], os.environ["EMAIL_PASSWORD"])
        inbox.select("INBOX")
        validity = inbox.response("UIDVALIDITY")[1][0].decode()
        _, ids = inbox.uid("search", None, "UNSEEN")
        # Take the NEWEST 10: ignored mail stays unread, so taking the oldest 10 would starve new mail.
        for uid in (ids[0] or b"").split()[-10:]:
            # Check RFC822.SIZE before downloading so an attachment cannot exhaust memory.
            _, sizes = inbox.uid("fetch", uid, "(RFC822.SIZE)")
            match = re.search(rb"RFC822.SIZE (\d+)", sizes[0] or b"")
            if not match or int(match[1]) > config.REQUEST_MAX_BYTES:
                continue
            _, data = inbox.uid("fetch", uid, "(BODY.PEEK[])")
            raw = next((part[1] for part in data if isinstance(part, tuple)), b"")
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            if msg.get("Auto-Submitted", "no") != "no" or msg.get("Precedence", "").lower() in {"bulk", "list"}:
                continue
            address = parseaddr(msg.get("From", ""))[1].lower()
            binding = store.binding("email", address)
            token = re.search(r"\[FairShare ([A-Za-z0-9_-]+)\]", str(msg.get("Subject", "")))
            if not binding or not token or digest(token[1]) != binding["secret_hash"]:
                continue
            body_part = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
            if body_part is None or body_part.get_content_type() != "text/plain":
                continue
            text = body_part.get_content().split("\nOn ")[0].split("\n-- ")[0]
            text = "\n".join(line for line in text.splitlines() if not line.startswith(">")).strip()
            if not text or len(text) > config.MESSAGE_MAX_CHARS:
                continue
            ctx = store.context_for_message({"session_hash": binding["session_hash"]})
            key = digest(f"{os.environ['EMAIL_USER']}:{validity}:{uid.decode()}:{msg.get('Message-ID', '')}")
            store.enqueue(ctx, text, "email_" + key, "email")
            inbox.uid("store", uid, "+FLAGS", "(\\Seen)")
