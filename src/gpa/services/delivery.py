import json
import os
import time

import httpx

from src.gpa.storage.repository import ServiceError, digest, uid


def fingerprint(pid, mid, channel, recipient, body):
    return digest(json.dumps([pid, mid, channel, recipient, body]))


def actions(store, ctx):
    with store.db.connect() as con:
        rows = con.execute("SELECT * FROM actions WHERE project_id=? ORDER BY created DESC",
                           (ctx.project_id,)).fetchall()
    return [dict(r) for r in rows if ctx.role == "coordinator" or r["member_id"] == ctx.member_id]


def propose(store, ctx, member_id, body, channel="mock", source_id=None):
    project = store.project(ctx)
    if member_id not in {m["id"] for m in project["data"]["members"]}:
        raise ServiceError("Unknown recipient.", 404)
    if ctx.role != "coordinator" and member_id != ctx.member_id:
        raise ServiceError("Cannot propose for another member.", 403)
    if ctx.mode == "sandbox":
        channel = "mock"
    recipient = member_id
    if channel != "mock":
        with store.db.connect() as con:
            binding = con.execute("SELECT address FROM bindings WHERE project_id=? AND member_id=? AND channel=?",
                                  (ctx.project_id, member_id, channel)).fetchone()
        if not binding:
            raise ServiceError("Recipient is not enrolled in this channel.", 403)
        recipient = binding["address"]
    aid = uid()
    # source_id is UNIQUE across the whole table, so namespace it by project. Without this, a
    # reused id (e.g. "peercheck:1:m1") in another project returned that project's action.
    if source_id:
        source_id = f"{ctx.project_id}:{source_id}"
    with store.db.transaction() as con:
        if source_id:
            old = con.execute("SELECT * FROM actions WHERE source_id=? AND project_id=?",
                              (source_id, ctx.project_id)).fetchone()
            if old:
                return dict(old)
        con.execute("INSERT INTO actions(id,project_id,member_id,body,fingerprint,channel,recipient,created,source_id) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (aid, ctx.project_id, member_id, body,
                     fingerprint(ctx.project_id, member_id, channel, recipient, body),
                     channel, recipient, time.time(), source_id))
        return dict(con.execute("SELECT * FROM actions WHERE id=?", (aid,)).fetchone())


def edit(store, ctx, aid, body):
    if ctx.role != "coordinator":
        raise ServiceError("Coordinator approval is required.", 403)
    with store.db.transaction() as con:
        row = con.execute("SELECT * FROM actions WHERE id=? AND project_id=?", (aid, ctx.project_id)).fetchone()
        if not row:
            raise ServiceError("Action not found.", 404)
        if row["status"] not in {"pending", "approved", "rejected"}:
            raise ServiceError("This action can no longer be edited.", 409)
        fp = fingerprint(ctx.project_id, row["member_id"], row["channel"], row["recipient"], body)
        con.execute("UPDATE actions SET body=?,fingerprint=?,status='pending' WHERE id=?", (body, fp, aid))
    return next(a for a in actions(store, ctx) if a["id"] == aid)


def approve(store, ctx, aid, expected_fingerprint):
    if ctx.role != "coordinator":
        raise ServiceError("Coordinator approval is required.", 403)
    with store.db.transaction() as con:
        row = con.execute("SELECT * FROM actions WHERE id=? AND project_id=?", (aid, ctx.project_id)).fetchone()
        if not row:
            raise ServiceError("Action not found.", 404)
        action = dict(row)
        if action["fingerprint"] != expected_fingerprint:
            raise ServiceError("Draft changed. Review the latest recipient and content.", 409)
        if action["status"] in {"simulated", "provider_accepted", "delivered", "sending", "uncertain"}:
            return action
        if action["status"] != "pending":
            raise ServiceError("Action is not pending approval.", 409)
        if action["channel"] == "mock":
            con.execute("UPDATE actions SET status='simulated',detail='No external message was sent' WHERE id=?", (aid,))
            return {**action, "status": "simulated", "detail": "No external message was sent"}
        if ctx.mode != "live" or os.environ.get("ENABLE_REAL_SENDS") != "true":
            raise ServiceError("Real sending is disabled by the operator.", 403)
        binding = con.execute("SELECT * FROM bindings WHERE channel=? AND address=? AND project_id=? AND member_id=?",
                              (action["channel"], action["recipient"], ctx.project_id, action["member_id"])).fetchone()
        if not binding:
            raise ServiceError("Recipient binding no longer exists.", 403)
        if action["channel"] == "whatsapp" and time.time() - binding["last_inbound"] >= 24 * 3600:
            raise ServiceError("WhatsApp reply window expired. Ask the teammate to message first.", 409)
        # Atomic claim: concurrent clicks cannot contact the provider twice.
        con.execute("UPDATE actions SET status='sending' WHERE id=?", (aid,))
    try:
        if action["channel"] == "whatsapp":
            from src.gpa.channels.whatsapp import send
        elif action["channel"] == "email":
            from src.gpa.channels.email import send
        else:
            raise ServiceError("Unsupported channel.")
        provider_id = send(action["recipient"], action["body"])
        status, detail = "provider_accepted", "Provider accepted the message; recipient delivery is not confirmed."
    except ServiceError:
        provider_id, status, detail = None, "failed", "Provider configuration is missing."
    except Exception:
        provider_id, status, detail = None, "uncertain", "Provider outcome is uncertain. Check provider logs; do not resend automatically."
    with store.db.transaction() as con:
        con.execute("UPDATE actions SET status=?,provider_id=?,detail=? WHERE id=?",
                    (status, provider_id, detail, aid))
    return {**action, "status": status, "provider_id": provider_id, "detail": detail}


def reject(store, ctx, aid):
    if ctx.role != "coordinator":
        raise ServiceError("Coordinator approval is required.", 403)
    with store.db.transaction() as con:
        result = con.execute("UPDATE actions SET status='rejected' WHERE id=? AND project_id=? AND status='pending'",
                             (aid, ctx.project_id))
        if not result.rowcount:
            raise ServiceError("Pending action not found.", 404)
    return {"status": "rejected"}
