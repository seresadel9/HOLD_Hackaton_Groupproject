"""Explain why the poller does or doesn't queue each of the newest unread bot emails.

    python scripts/debug_email.py

Read-only: uses BODY.PEEK (does not mark mail read), prints no bodies or secrets.
"""
import email
import email.policy
import imaplib
import os
import re
import sqlite3
import sys
import time
from email.utils import parseaddr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from src.gpa import config  # noqa: E402
from src.gpa.storage.repository import digest  # noqa: E402

db = os.environ.get("DATABASE_PATH", str(Path.home() / ".fairshare" / "fairshare.sqlite3"))
con = sqlite3.connect(db)
con.row_factory = sqlite3.Row
print("DB:", db)
print("FAIRSHARE_PROJECT in .env:", os.environ.get("FAIRSHARE_PROJECT"))
bindings = {r["address"]: dict(r) for r in con.execute("SELECT * FROM bindings WHERE channel='email'")}
for a, b in bindings.items():
    sess = con.execute("SELECT mode, role, expires FROM sessions WHERE hash=?", (b["session_hash"],)).fetchone()
    state = "MISSING" if not sess else f"{sess['mode']}/{sess['role']}, expires in {(sess['expires'] - time.time()) / 3600:.1f} h"
    print(f"binding: {a} -> project {b['project_id']} | session {state}")
rows = con.execute("SELECT project_id, state, substr(text,1,40) t FROM messages WHERE channel='email'").fetchall()
print("email messages already in DB:", [(r["project_id"][:8], r["state"], r["t"]) for r in rows] or "none")

inbox = imaplib.IMAP4_SSL(os.environ["IMAP_HOST"])
inbox.login(os.environ["EMAIL_USER"], os.environ["EMAIL_PASSWORD"])
inbox.select("INBOX")
_, ids = inbox.uid("search", None, "UNSEEN")
uids = (ids[0] or b"").split()
print(f"\nunread in bot inbox: {len(uids)}; the poller checks the newest 10:\n")
for uid in uids[-10:]:
    _, sizes = inbox.uid("fetch", uid, "(RFC822.SIZE)")
    size = int(re.search(rb"RFC822.SIZE (\d+)", sizes[0])[1])
    _, data = inbox.uid("fetch", uid, "(BODY.PEEK[])")
    raw = next((p[1] for p in data if isinstance(p, tuple)), b"")
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    sender = parseaddr(msg.get("From", ""))[1].lower()
    subject = str(msg.get("Subject", ""))
    tag = re.search(r"\[FairShare ([A-Za-z0-9_-]+)\]", subject)
    b = bindings.get(sender)
    if size > config.REQUEST_MAX_BYTES:
        why = f"SKIP: too large ({size} bytes > {config.REQUEST_MAX_BYTES})"
    elif msg.get("Auto-Submitted", "no") != "no":
        why = "SKIP: auto-reply"
    elif not b:
        why = "SKIP: sender not enrolled"
    elif not tag:
        why = "SKIP: no [FairShare <tag>] in subject"
    elif digest(tag[1]) != b["secret_hash"]:
        why = "SKIP: tag does not match the LATEST enrollment for this sender"
    else:
        part = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
        why = "OK: would be queued" if part is not None and part.get_content_type() == "text/plain" \
            else "SKIP: no plain-text part"
    print(f"  uid {uid.decode():>6} | {size:>6} B | from {sender:<28} | {subject[:45]:<45} | {why}")
inbox.logout()
