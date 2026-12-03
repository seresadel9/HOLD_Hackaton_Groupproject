import hashlib
import json
import secrets
import time
import uuid
from datetime import datetime, timezone

from src.gpa import config
from src.gpa.contracts import RequestContext
from src.gpa.storage.db import Database


class ServiceError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def uid():
    return uuid.uuid4().hex


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def day():
    return datetime.now(timezone.utc).date().isoformat()


def reserve(con, key, limit, amount=1):
    row = con.execute("SELECT value FROM usage WHERE key=?", (key,)).fetchone()
    current = row["value"] if row else 0
    if current + amount > limit:
        raise ServiceError("Usage limit reached. Try again later.", 429)
    con.execute(
        "INSERT INTO usage VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, current + amount),
    )


class Repository:
    def __init__(self, db: Database):
        self.db = db

    def recover(self):
        with self.db.transaction() as con:
            con.execute("UPDATE projects SET busy=0")
            con.execute("UPDATE messages SET state='pending' WHERE state='running'")
            # Never repeat a provider call whose outcome was lost during a restart.
            con.execute("UPDATE actions SET status='uncertain' WHERE status='sending'")

    def create_session(self, project, member_id, ip, mode="sandbox", role="coordinator"):
        token, pid = secrets.token_urlsafe(32), uid()
        with self.db.transaction() as con:
            reserve(con, f"new:{day()}:{digest(ip)}", config.SESSIONS_PER_IP_DAY)
            reserve(con, f"new:{day()}", config.SESSIONS_PER_DAY)
            con.execute("INSERT INTO projects(id,data,created) VALUES (?,?,?)",
                        (pid, json.dumps(project), time.time()))
            con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                        (digest(token), pid, member_id, role, mode,
                         time.time() + config.SESSION_HOURS * 3600))
        return token, self.authenticate(token)

    def authenticate(self, token):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM sessions WHERE hash=? AND expires>?",
                              (digest(token), time.time())).fetchone()
        if not row:
            raise ServiceError("Session expired or invalid. Start a new session.", 401)
        return RequestContext(project_id=row["project_id"], member_id=row["member_id"],
                              session_hash=row["hash"], role=row["role"], mode=row["mode"])

    def context_for_message(self, msg):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM sessions WHERE hash=? AND expires>?",
                              (msg["session_hash"], time.time())).fetchone()
        if not row:
            raise ServiceError("Session expired before processing.", 401)
        return RequestContext(project_id=row["project_id"], member_id=row["member_id"],
                              session_hash=row["hash"], role=row["role"], mode=row["mode"])

    def project(self, ctx):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM projects WHERE id=?", (ctx.project_id,)).fetchone()
        if not row:
            raise ServiceError("Project not found.", 404)
        return {**dict(row), "data": json.loads(row["data"]), "snapshot": json.loads(row["snapshot"])}

    def begin_analysis(self, ctx):
        with self.db.transaction() as con:
            self._idle(con, ctx)
            reserve(con, f"analysis:{ctx.session_hash}", config.SESSION_ANALYSES)
            con.execute("UPDATE projects SET busy=1 WHERE id=?", (ctx.project_id,))

    def finish_analysis(self, ctx, data=None, snapshot=None):
        with self.db.transaction() as con:
            if data is not None:
                con.execute("UPDATE projects SET data=?,snapshot=?,busy=0 WHERE id=?",
                            (json.dumps(data), json.dumps(snapshot), ctx.project_id))
                con.execute("UPDATE actions SET status='rejected', detail='Analysis changed; create a fresh draft' "
                            "WHERE project_id=? AND status IN ('pending','approved')", (ctx.project_id,))
            else:
                con.execute("UPDATE projects SET busy=0 WHERE id=?", (ctx.project_id,))

    def _idle(self, con, ctx):
        row = con.execute("SELECT busy FROM projects WHERE id=?", (ctx.project_id,)).fetchone()
        pending = con.execute("SELECT 1 FROM messages WHERE project_id=? AND state IN ('pending','running')",
                              (ctx.project_id,)).fetchone()
        sending = con.execute("SELECT 1 FROM actions WHERE project_id=? AND status='sending'",
                              (ctx.project_id,)).fetchone()
        if not row or row["busy"] or pending or sending:
            raise ServiceError("Project is processing work. Please wait.", 409)

    def reset(self, ctx, data):
        if ctx.mode != "sandbox":
            raise ServiceError("Only sandbox projects can be reset.", 403)
        with self.db.transaction() as con:
            self._idle(con, ctx)
            for table in ("messages", "notes", "traces", "decisions", "actions"):
                con.execute(f"DELETE FROM {table} WHERE project_id=?", (ctx.project_id,))
            con.execute("UPDATE projects SET data=?,snapshot='{}' WHERE id=?",
                        (json.dumps(data), ctx.project_id))
        # Session and daily quotas deliberately survive reset.

    def enqueue(self, ctx, text, client_id, channel="web"):
        with self.db.transaction() as con:
            existing = con.execute(
                "SELECT * FROM messages WHERE project_id=? AND member_id=? AND client_id=?",
                (ctx.project_id, ctx.member_id, client_id),
            ).fetchone()
            if existing:
                if existing["text"] != text:
                    raise ServiceError("Message ID was already used with different content.", 409)
                return self._message(existing)
            p = con.execute("SELECT busy FROM projects WHERE id=?", (ctx.project_id,)).fetchone()
            if p["busy"]:
                raise ServiceError("Analysis is running. Please wait.", 409)
            reserve(con, f"messages:{ctx.session_hash}", config.SESSION_MESSAGES)
            mid = uid()
            con.execute("INSERT INTO messages(id,project_id,member_id,session_hash,client_id,text,created,channel) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (mid, ctx.project_id, ctx.member_id, ctx.session_hash, client_id, text, time.time(), channel))
            return self._message(con.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone())

    @staticmethod
    def _message(row):
        result = dict(row)
        result.pop("session_hash", None)
        result["reply"] = json.loads(result["reply"]) if result["reply"] else None
        return result

    def messages(self, ctx):
        with self.db.connect() as con:
            rows = con.execute("SELECT * FROM messages WHERE project_id=? AND member_id=? ORDER BY created",
                               (ctx.project_id, ctx.member_id)).fetchall()
        return [self._message(r) for r in rows]

    def message(self, ctx, mid):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM messages WHERE id=? AND project_id=? AND member_id=?",
                              (mid, ctx.project_id, ctx.member_id)).fetchone()
        if not row:
            raise ServiceError("Message not found.", 404)
        return self._message(row)

    def claim_message(self):
        with self.db.transaction() as con:
            row = con.execute("SELECT * FROM messages WHERE state='pending' ORDER BY created LIMIT 1").fetchone()
            if row:
                con.execute("UPDATE messages SET state='running' WHERE id=?", (row["id"],))
        return dict(row) if row else None

    def complete_message(self, mid, reply):
        with self.db.transaction() as con:
            con.execute("UPDATE messages SET state='done',reply=? WHERE id=?", (json.dumps(reply), mid))

    def note(self, ctx, source_id, summary, category):
        with self.db.transaction() as con:
            existing = con.execute("SELECT id FROM notes WHERE project_id=? AND member_id=? AND source_id=?",
                                   (ctx.project_id, ctx.member_id, source_id)).fetchone()
            if existing:
                return existing["id"]
            count = con.execute("SELECT count(*) FROM notes WHERE project_id=? AND member_id=?",
                                (ctx.project_id, ctx.member_id)).fetchone()[0]
            if count >= config.CONTEXT_NOTES:
                raise ServiceError("Context note limit reached.", 429)
            nid = uid()
            con.execute("INSERT INTO notes(id,project_id,member_id,source_id,summary,category,created) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (nid, ctx.project_id, ctx.member_id, source_id, summary, category, time.time()))
        return nid

    def notes(self, ctx, shared_only=False):
        with self.db.connect() as con:
            if shared_only:
                rows = con.execute("SELECT * FROM notes WHERE project_id=? AND confirmed=1 AND shared=1",
                                   (ctx.project_id,)).fetchall()
            else:
                rows = con.execute("SELECT * FROM notes WHERE project_id=? AND "
                                   "(member_id=? OR (confirmed=1 AND shared=1)) ORDER BY created",
                                   (ctx.project_id, ctx.member_id)).fetchall()
        return [dict(r) for r in rows]

    def confirm_note(self, ctx, nid, summary, share):
        with self.db.transaction() as con:
            result = con.execute("UPDATE notes SET summary=?,confirmed=1,shared=? "
                                 "WHERE id=? AND project_id=? AND member_id=?",
                                 (summary, int(share), nid, ctx.project_id, ctx.member_id))
            if not result.rowcount:
                raise ServiceError("Note not found.", 404)

    def trace(self, ctx, data):
        tid = uid()
        with self.db.transaction() as con:
            con.execute("INSERT INTO traces VALUES (?,?,?,?,?)",
                        (tid, ctx.project_id, ctx.member_id, json.dumps(data), time.time()))
        return tid

    def traces(self, ctx):
        with self.db.connect() as con:
            rows = con.execute("SELECT id,data,created FROM traces WHERE project_id=? AND member_id=? "
                               "ORDER BY created DESC LIMIT 30", (ctx.project_id, ctx.member_id)).fetchall()
        return [{"id": r["id"], "created": r["created"], **json.loads(r["data"])} for r in rows]

    def reserve_llm(self, ctx, input_bytes):
        with self.db.transaction() as con:
            reserve(con, f"llm:{ctx.session_hash}", config.SESSION_LLM_CALLS)
            reserve(con, f"llm:{day()}", config.DAILY_LLM_CALL_CAP)
            reserve(con, f"tokens:{day()}", config.DAILY_RESERVED_TOKENS,
                    input_bytes + config.LLM_OUTPUT_TOKENS)

    def usage(self, ctx):
        with self.db.connect() as con:
            rows = con.execute("SELECT key,value FROM usage WHERE key IN (?,?,?)",
                               tuple(f"{kind}:{ctx.session_hash}" for kind in ("llm", "messages", "analysis"))).fetchall()
        return {r["key"].split(":")[0]: r["value"] for r in rows}

    def record_decision(self, ctx, message_id, calculate):
        with self.db.transaction() as con:
            old = con.execute("SELECT data FROM decisions WHERE message_id=? AND project_id=? AND member_id=?",
                              (message_id, ctx.project_id, ctx.member_id)).fetchone()
            if old:
                return json.loads(old["data"])
            row = con.execute("SELECT data FROM projects WHERE id=?", (ctx.project_id,)).fetchone()
            data = json.loads(row["data"])
            member = next(m for m in data["members"] if m["id"] == ctx.member_id)
            decision = calculate(member)
            if decision.get("decision") == "grant":
                member["deferrals_used"] = member.get("deferrals_used", 0) + 1
                member.pop("pending_offer", None)
            elif decision.get("decision") == "counter":
                # A counter-offer is only an offer: it uses no deferral until the member accepts it,
                # and accepting re-runs the calculator (see ToolRegistry.accept).
                member["pending_offer"] = {"hours": decision["granted_hours"], "message_id": message_id}
            con.execute("UPDATE projects SET data=? WHERE id=?", (json.dumps(data), ctx.project_id))
            con.execute("INSERT INTO decisions VALUES (?,?,?,?)",
                        (message_id, ctx.project_id, ctx.member_id, json.dumps(decision)))
        return decision

    def binding(self, channel, address):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM bindings WHERE channel=? AND address=?",
                              (channel, address)).fetchone()
        return dict(row) if row else None
