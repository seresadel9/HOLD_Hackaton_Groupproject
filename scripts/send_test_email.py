"""Connectivity test: send ONE email from the bot mailbox to yourself.

Bypasses the app's approval gate on purpose: it only proves the mailbox credentials work.
Real app emails always go through outbox propose -> approve.

Setup (.env in the repo root, never committed) — Gmail example:
    EMAIL_FROM=yourbot@gmail.com
    EMAIL_USER=yourbot@gmail.com
    EMAIL_PASSWORD=abcdabcdabcdabcd      # 16-char Gmail APP password, not your normal password
    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=465
    IMAP_HOST=imap.gmail.com
    TEST_EMAIL_TO=you@example.com       # where the test email should arrive

Run from the repo root:
    python scripts/send_test_email.py
    python scripts/send_test_email.py "hi Mia, this is test message 1"
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from src.gpa.channels.email import send  # noqa: E402

REQUIRED = ["EMAIL_FROM", "EMAIL_USER", "EMAIL_PASSWORD", "SMTP_HOST", "TEST_EMAIL_TO"]


def main():
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        sys.exit("Missing in .env: " + ", ".join(missing))
    to = os.environ["TEST_EMAIL_TO"].strip()
    body = sys.argv[1] if len(sys.argv) > 1 else "FairShare test: the bot mailbox is connected. (mock message)"
    try:
        message_id = send(to, body)
    except Exception as exc:
        sys.exit(f"Send failed ({type(exc).__name__}): {exc}")
    print(f"Sent to {to}. Message-ID: {message_id}. Check the inbox (and spam).")


if __name__ == "__main__":
    main()
