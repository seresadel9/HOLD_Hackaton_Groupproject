"""Enroll YOUR email address into a new LIVE FairShare project (operator only).

    python scripts/enroll_member.py you@example.com
    python scripts/enroll_member.py you@example.com --fixture even_4 --replace

Prints secrets to the terminal ONLY. Copy the two FAIRSHARE_* lines into .env (never commit).
Uses the same database as the backend: DATABASE_PATH from .env, else ~/.fairshare/fairshare.sqlite3.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from src.gpa.services.enrollment import enroll_email  # noqa: E402
from src.gpa.storage.db import Database  # noqa: E402
from src.gpa.storage.repository import Repository  # noqa: E402


def db_path():
    return os.environ.get("DATABASE_PATH", str(Path.home() / ".fairshare" / "fairshare.sqlite3"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--fixture", default="freerider")
    ap.add_argument("--hours", type=int, default=72, help="how long the live session stays valid")
    ap.add_argument("--replace", action="store_true", help="move an already-enrolled address to a new project")
    args = ap.parse_args()

    store = Repository(Database(db_path()))
    info = enroll_email(store, args.address, fixture=args.fixture, hours_valid=args.hours, replace=args.replace)
    print(f"Enrolled {info['address']} -> live project {info['project_id']} (member {info['member_id']})")
    print(f"Database: {db_path()}  (the backend must use the same DATABASE_PATH)\n")
    print("Add these two lines to .env (secret, never commit):")
    print(f"FAIRSHARE_TOKEN={info['coordinator_token']}")
    print(f"FAIRSHARE_PROJECT={info['project_id']}\n")
    print("To talk to the bot, email the bot address FROM this address with this tag in the SUBJECT:")
    print(f"    {info['subject_tag']} my question")
    print("Keep the tag in every email; it is the thread's password.")


if __name__ == "__main__":
    main()
