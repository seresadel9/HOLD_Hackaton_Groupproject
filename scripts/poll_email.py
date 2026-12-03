"""Poll the bot inbox and queue enrolled senders' emails for the agent.

    python scripts/poll_email.py            # every 30 s until Ctrl+C
    python scripts/poll_email.py --once

The backend (uvicorn) worker answers queued messages; the reply is drafted into the
outbox and is ONLY sent after a coordinator approves it (scripts/outbox.py approve).
Needs the same DATABASE_PATH as the backend, and EMAIL_* / IMAP_HOST in .env.
"""
import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from src.gpa.channels.email import poll_once  # noqa: E402
from src.gpa.storage.db import Database  # noqa: E402
from src.gpa.storage.repository import Repository  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every", type=int, default=30)
    args = ap.parse_args()
    path = os.environ.get("DATABASE_PATH", str(Path.home() / ".fairshare" / "fairshare.sqlite3"))
    store = Repository(Database(path))
    print(f"Polling {os.environ.get('EMAIL_USER')} -> {path}. Ctrl+C to stop.")
    while True:
        try:
            poll_once(store)
            print(time.strftime("%H:%M:%S"), "polled")
        except Exception as exc:  # keep polling; never print credentials or message bodies
            print(time.strftime("%H:%M:%S"), f"poll failed: {type(exc).__name__}: {str(exc)[:120]}")
        if args.once:
            break
        time.sleep(args.every)


if __name__ == "__main__":
    main()
