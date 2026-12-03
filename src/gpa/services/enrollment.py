"""Operator-only enrollment of a real email address into a LIVE project.  Owner: C (Mia).

Nothing else creates `mode="live"` sessions or `bindings` rows, so without this step
inbound email is dropped as "unknown sender" and real sends are impossible.

Never exposed over HTTP. Called by scripts/enroll_member.py and by tests.
Demo limitation: one live project with one coordinator session; the enrolled address
is bound to that coordinator member (each create_session() makes its own project).
"""
import secrets
import time

from src.gpa.contracts import AnalysisInput
from src.gpa.services.analysis import analyze, initial_project
from src.gpa.storage.repository import ServiceError, digest


def enroll_email(store, address, *, fixture="freerider", hours_valid=72, run_analysis=True, replace=False):
    address = address.strip().lower()
    if "@" not in address or len(address) > 254:
        raise ServiceError("Give a valid email address.")
    with store.db.connect() as con:
        existing = con.execute("SELECT 1 FROM bindings WHERE channel='email' AND address=?", (address,)).fetchone()
    if existing and not replace:
        raise ServiceError("Address already enrolled. Re-run with --replace to move it to a new live project.", 409)

    project = initial_project()
    member_id = project["members"][-1]["id"]
    token, ctx = store.create_session(project, member_id, "operator-cli", mode="live", role="coordinator")
    thread_token = secrets.token_urlsafe(12)
    with store.db.transaction() as con:
        con.execute("UPDATE sessions SET expires=? WHERE hash=?", (time.time() + hours_valid * 3600, ctx.session_hash))
        if existing:
            con.execute("DELETE FROM bindings WHERE channel='email' AND address=?", (address,))
        con.execute(
            "INSERT INTO bindings(channel,address,project_id,member_id,session_hash,secret_hash,last_inbound) "
            "VALUES ('email',?,?,?,?,?,0)",
            (address, ctx.project_id, member_id, ctx.session_hash, digest(thread_token)),
        )
    if run_analysis:
        analyze(store, ctx, AnalysisInput(fixture=fixture))
    return {"project_id": ctx.project_id, "member_id": member_id, "address": address,
            "coordinator_token": token, "thread_token": thread_token,
            "subject_tag": f"[FairShare {thread_token}]", "ctx": ctx}
