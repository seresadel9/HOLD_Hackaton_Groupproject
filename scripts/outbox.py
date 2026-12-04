"""Coordinator CLI for the LIVE project's outbox and chat (approval happens here).

    python scripts/outbox.py list
    python scripts/outbox.py approve <action_id>
    python scripts/outbox.py reject <action_id>
    python scripts/outbox.py history

Reads FAIRSHARE_TOKEN / FAIRSHARE_PROJECT (from scripts/enroll_member.py) and API_BASE_URL from .env.
The backend must be running. Approving shows the exact recipient + body first and asks to confirm.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from src.gpa.ui.api_client import APIError, FairShareClient  # noqa: E402


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in {"list", "approve", "reject", "history"}:
        sys.exit(__doc__)
    token, pid = os.environ.get("FAIRSHARE_TOKEN"), os.environ.get("FAIRSHARE_PROJECT")
    if not token or not pid:
        sys.exit("Set FAIRSHARE_TOKEN and FAIRSHARE_PROJECT in .env (run scripts/enroll_member.py).")
    c = FairShareClient(token=token)
    cmd = sys.argv[1]
    try:
        if cmd == "history":
            for m in c.history(pid):
                reply = (m.get("reply") or {}).get("text", "(pending)")
                print(f"[{m['channel']}] YOU: {m['text'][:200]}\n        BOT: {reply[:300]}\n")
        elif cmd == "list":
            for a in c.outbox(pid):
                print(f"{a['id']}  {a['status']:<17} {a['channel']:<6} to={a['recipient']}\n    {a['body'][:300]}\n")
        else:
            aid = sys.argv[2]
            action = next((a for a in c.outbox(pid) if a["id"] == aid), None)
            if not action:
                sys.exit("No such action. Run: python scripts/outbox.py list")
            if cmd == "reject":
                print(c.reject_action(pid, aid))
                return
            print(f"Recipient: {action['recipient']} via {action['channel']}\n---\n{action['body']}\n---")
            if input("Send exactly this? [y/N] ").strip().lower() != "y":
                sys.exit("Not approved.")
            r = c.approve_action(pid, aid, action["fingerprint"])
            print("Result:", r["status"], "|", r.get("detail"))
    except APIError as e:
        sys.exit(f"API error {e.status}: {e.detail}")


if __name__ == "__main__":
    main()
