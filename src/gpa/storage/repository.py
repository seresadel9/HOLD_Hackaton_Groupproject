import hashlib
import json
import secrets
import time
import uuid
from datetime import datetime, timezone

from src.gpa import config
from src.gpa.contracts import RequestContext
from src.gpa.storage.db import Database


# Detail set on drafts that a re-analysis made stale; such drafts may be redrafted (F2).
SUPERSEDED = "Analysis changed; create a fresh draft"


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
        # Answer as the member who SENT the message, even if the sandbox switched persona since.
        return RequestContext(project_id=row["project_id"], member_id=msg.get("member_id") or row["member_id"],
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

    def finish_analysis(self, ctx, data=None, snapshot=None, refund=False):
        with self.db.transaction() as con:
            if data is not None:
                con.execute("UPDATE projects SET data=?,snapshot=?,busy=0 WHERE id=?",
                            (json.dumps(data), json.dumps(snapshot), ctx.project_id))
                con.execute("UPDATE actions SET status='rejected', detail=? "
                            "WHERE project_id=? AND status IN ('pending','approved')", (SUPERSEDED, ctx.project_id))
            else:
                con.execute("UPDATE projects SET busy=0 WHERE id=?", (ctx.project_id,))
                if refund:
                    # A failed fetch produced nothing: give the analysis back, a few times per session.
                    fails = con.execute("SELECT value FROM usage WHERE key=?",
                                        (f"analysis_fail:{ctx.session_hash}",)).fetchone()
                    if (fails["value"] if fails else 0) < config.SESSION_FAILED_ANALYSES:
                        reserve(con, f"analysis_fail:{ctx.session_hash}", config.SESSION_FAILED_ANALYSES)
                        con.execute("UPDATE usage SET value=MAX(value-1, 0) WHERE key=?",
                                    (f"analysis:{ctx.session_hash}",))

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
            for table in ("messages", "notes", "traces", "decisions", "actions", "peer_votes", "peer_checks"):
                con.execute(f"DELETE FROM {table} WHERE project_id=?", (ctx.project_id,))
            con.execute("UPDATE projects SET data=?,snapshot='{}' WHERE id=?",
                        (json.dumps(data), ctx.project_id))
        # Session and daily quotas deliberately survive reset.

    def act_as(self, ctx, member_id):
        if ctx.mode != "sandbox":
            raise ServiceError("Switching members is only available in the sandbox.", 403)
        with self.db.transaction() as con:
            self._idle(con, ctx)          # never switch while a turn is queued or running
            row = con.execute("SELECT data FROM projects WHERE id=?", (ctx.project_id,)).fetchone()
            if member_id not in {m["id"] for m in json.loads(row["data"])["members"]}:
                raise ServiceError("Unknown member.", 404)
            con.execute("UPDATE sessions SET member_id=? WHERE hash=?", (member_id, ctx.session_hash))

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
        """Returns True if a teammate check on this note was reset because its text changed."""
        with self.db.transaction() as con:
            old = con.execute("SELECT summary FROM notes WHERE id=? AND project_id=? AND member_id=?",
                              (nid, ctx.project_id, ctx.member_id)).fetchone()
            if not old:
                raise ServiceError("Note not found.", 404)
            con.execute("UPDATE notes SET summary=?,confirmed=1,shared=? WHERE id=?", (summary, int(share), nid))
            if old["summary"] == summary:
                return False
            # F1: teammates voted on the OLD text. A changed claim goes back to an open check
            # with zero votes, so "peer-confirmed" can never sit above text nobody voted on.
            check = con.execute("SELECT id FROM peer_checks WHERE project_id=? AND subject_member_id=? "
                                "AND kind='work_claim' AND source_id=?",
                                (ctx.project_id, ctx.member_id, f"note:{nid}")).fetchone()
            if not check:
                return False
            con.execute("DELETE FROM peer_votes WHERE check_id=?", (check["id"],))
            con.execute("UPDATE peer_checks SET status='open', decided_at=NULL, question=?, created=? WHERE id=?",
                        (summary, time.time(), check["id"]))
            return True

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

    # ---- Peer checks: teammates confirm a nudge or a self-reported claim -------------
    # Rules live here, in the data layer, so no route or LLM tool can skip them:
    # one vote per person (primary key), never about yourself, project-scoped,
    # and the decision is computed in code from the vote counts.

    @staticmethod
    def _expire_checks(con, project_id):
        cutoff = time.time() - config.PEER_TIMEOUT_HOURS * 3600
        con.execute("UPDATE peer_checks SET status='expired', decided_at=? "
                    "WHERE project_id=? AND status='open' AND created<?",
                    (time.time(), project_id, cutoff))

    def open_peer_check(self, ctx, subject_member_id, kind, source_id, question, facts=None):
        """Create a check, or return the existing one for the same subject/kind/source."""
        with self.db.transaction() as con:
            existing = con.execute(
                "SELECT id FROM peer_checks WHERE project_id=? AND subject_member_id=? AND kind=? AND source_id=?",
                (ctx.project_id, subject_member_id, kind, source_id)).fetchone()
            if existing:
                return existing["id"]
            open_count = con.execute("SELECT count(*) FROM peer_checks WHERE project_id=? AND status='open'",
                                     (ctx.project_id,)).fetchone()[0]
            if open_count >= config.PEER_OPEN_CHECKS:
                raise ServiceError("Too many open teammate checks. Resolve some first.", 429)
            cid = uid()
            con.execute("INSERT INTO peer_checks(id,project_id,subject_member_id,kind,source_id,question,facts,created) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (cid, ctx.project_id, subject_member_id, kind, source_id, question,
                         json.dumps(facts or {}), time.time()))
        return cid

    def supersede_nudge_checks(self, ctx, current):
        """F20: a new analysis replaces the evidence teammates voted on.

        `current` maps each member flagged by the NEW analysis to (share_pct, fair_pct).
        Any open or confirmed nudge check whose member is no longer flagged, or whose numbers
        changed, is expired, so old votes never sit next to new numbers. Its source_id is
        retired so a fresh check can be opened for the new numbers."""
        now = time.time()
        with self.db.transaction() as con:
            rows = con.execute("SELECT id, subject_member_id, source_id, facts FROM peer_checks "
                               "WHERE project_id=? AND kind='nudge' AND status IN ('open','confirmed')",
                               (ctx.project_id,)).fetchall()
            expired = []
            for row in rows:
                facts = json.loads(row["facts"])
                if current.get(row["subject_member_id"]) != (facts.get("share_pct"), facts.get("fair_pct")):
                    con.execute("UPDATE peer_checks SET status='expired', decided_at=?, source_id=? WHERE id=?",
                                (now, f"{row['source_id']}:superseded:{row['id']}", row["id"]))
                    expired.append(row["id"])
        return expired

    def action_by_source(self, ctx, source_id):
        """The outbox action created with this (un-prefixed) source_id, if any."""
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM actions WHERE project_id=? AND source_id=?",
                              (ctx.project_id, f"{ctx.project_id}:{source_id}")).fetchone()
        return dict(row) if row else None

    def expire_open_nudge_checks(self, ctx, keep_subjects):
        """A fresh analysis supersedes open nudge checks for members no longer behind."""
        with self.db.transaction() as con:
            rows = con.execute("SELECT id, subject_member_id FROM peer_checks "
                               "WHERE project_id=? AND kind='nudge' AND status='open'",
                               (ctx.project_id,)).fetchall()
            for row in rows:
                if row["subject_member_id"] not in keep_subjects:
                    con.execute("UPDATE peer_checks SET status='expired', decided_at=? WHERE id=?",
                                (time.time(), row["id"]))

    def _check_view(self, con, row, viewer_id, eligible):
        votes = con.execute("SELECT voter_member_id, vote, simulated FROM peer_votes WHERE check_id=?",
                            (row["id"],)).fetchall()
        yes = sum(v["vote"] for v in votes)
        mine = next((bool(v["vote"]) for v in votes if v["voter_member_id"] == viewer_id), None)
        return {
            "id": row["id"], "kind": row["kind"], "subject_member_id": row["subject_member_id"],
            "question": row["question"], "status": row["status"], "created": row["created"],
            "decided_at": row["decided_at"],
            # Counts only: who voted which way is never revealed to teammates.
            "votes": {"yes": yes, "no": len(votes) - yes, "simulated": sum(v["simulated"] for v in votes),
                      "needed": min(config.PEER_MIN_RESPONSES, len(eligible))},
            "my_vote": mine,
            "can_vote": row["status"] == "open" and mine is None and viewer_id in eligible,
            # Only ever true in the sandbox: live mode hides nudge checks about the viewer.
            "about_you": row["subject_member_id"] == viewer_id,
        }

    @staticmethod
    def _hidden_from(ctx, row):
        """In a real team, nobody sees the "should we nudge you?" deliberation about
        themselves; they only see the outcome (an approved check-in). The sandbox
        visitor plays every role on synthetic data, so it stays visible there."""
        return ctx.mode == "live" and row["kind"] == "nudge" and row["subject_member_id"] == ctx.member_id

    @staticmethod
    def _member_ids(con, project_id):
        row = con.execute("SELECT data FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise ServiceError("Project not found.", 404)
        # Only scored teammates vote. An unscored coordinator (e.g. the sandbox visitor added to a
        # 2-person scenario) is not a teammate, so it can't supply a deciding vote, real or simulated.
        return [m["id"] for m in json.loads(row["data"])["members"] if m.get("scored", True)]

    def peer_checks(self, ctx, status=None):
        with self.db.transaction() as con:
            self._expire_checks(con, ctx.project_id)
            members = self._member_ids(con, ctx.project_id)
            query = "SELECT * FROM peer_checks WHERE project_id=?"
            args = [ctx.project_id]
            if status:
                query += " AND status=?"
                args.append(status)
            rows = con.execute(query + " ORDER BY created", args).fetchall()
            return [self._check_view(con, r, ctx.member_id,
                                     [m for m in members if m != r["subject_member_id"]])
                    for r in rows if not self._hidden_from(ctx, r)]

    def peer_check(self, ctx, check_id):
        with self.db.transaction() as con:
            self._expire_checks(con, ctx.project_id)
            row = con.execute("SELECT * FROM peer_checks WHERE id=? AND project_id=?",
                              (check_id, ctx.project_id)).fetchone()
            if not row or self._hidden_from(ctx, row):
                raise ServiceError("Check not found.", 404)
            members = self._member_ids(con, ctx.project_id)
            view = self._check_view(con, row, ctx.member_id,
                                    [m for m in members if m != row["subject_member_id"]])
            view["facts"] = json.loads(row["facts"])
            return view

    def cast_vote(self, ctx, check_id, vote, voter_member_id=None, simulated=False):
        """Record one vote and settle the check atomically.

        Returns (view, newly_decided_status_or_None). voter_member_id differs from the
        caller only for sandbox-simulated teammates; callers must enforce that."""
        voter = voter_member_id or ctx.member_id
        with self.db.transaction() as con:
            self._expire_checks(con, ctx.project_id)
            row = con.execute("SELECT * FROM peer_checks WHERE id=? AND project_id=?",
                              (check_id, ctx.project_id)).fetchone()
            if not row or self._hidden_from(ctx, row):
                raise ServiceError("Check not found.", 404)
            if row["status"] != "open":
                raise ServiceError(f"This check is already {row['status']}.", 409)
            members = self._member_ids(con, ctx.project_id)
            if voter not in members:
                raise ServiceError("Only teammates being scored can vote.", 403)
            if voter == row["subject_member_id"]:
                raise ServiceError("You cannot vote on a check about yourself.", 403)
            if con.execute("SELECT 1 FROM peer_votes WHERE check_id=? AND voter_member_id=?",
                           (check_id, voter)).fetchone():
                raise ServiceError("You have already voted on this check.", 409)
            con.execute("INSERT INTO peer_votes VALUES (?,?,?,?,?,?)",
                        (check_id, ctx.project_id, voter, int(bool(vote)), int(simulated), time.time()))
            eligible = [m for m in members if m != row["subject_member_id"]]
            decided = self._settle(con, row["id"], eligible)
            view = self._check_view(con, con.execute("SELECT * FROM peer_checks WHERE id=?",
                                                     (check_id,)).fetchone(), ctx.member_id, eligible)
            view["facts"] = json.loads(row["facts"])
            return view, decided

    @staticmethod
    def _settle(con, check_id, eligible):
        votes = [v["vote"] for v in con.execute("SELECT vote FROM peer_votes WHERE check_id=?", (check_id,))]
        needed = min(config.PEER_MIN_RESPONSES, len(eligible))
        yes, no = sum(votes), len(votes) - sum(votes)
        status = None
        if len(votes) >= needed and yes != no:
            status = "confirmed" if yes > no else "rejected"
        elif len(votes) >= len(eligible):
            # Everyone voted and it is a tie: no majority, so nothing is sent.
            status = "rejected"
        if status:
            con.execute("UPDATE peer_checks SET status=?, decided_at=? WHERE id=? AND status='open'",
                        (status, time.time(), check_id))
        return status

    def next_simulated_voter(self, ctx, check_id):
        """A synthetic teammate who may still vote (sandbox demo only)."""
        with self.db.connect() as con:
            row = con.execute("SELECT subject_member_id FROM peer_checks WHERE id=? AND project_id=?",
                              (check_id, ctx.project_id)).fetchone()
            if not row:
                raise ServiceError("Check not found.", 404)
            voted = {v["voter_member_id"] for v in con.execute(
                "SELECT voter_member_id FROM peer_votes WHERE check_id=?", (check_id,))}
            for mid in self._member_ids(con, ctx.project_id):
                if mid not in voted and mid not in (row["subject_member_id"], ctx.member_id):
                    return mid
        raise ServiceError("No simulated teammate is left to vote on this check.", 409)

    def confirmed_nudge_check(self, ctx, member_id):
        """Most recent nudge check about member_id that teammates confirmed recently."""
        cutoff = time.time() - config.PEER_TIMEOUT_HOURS * 3600
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM peer_checks WHERE project_id=? AND subject_member_id=? "
                              "AND kind='nudge' AND status='confirmed' AND decided_at>=? "
                              "ORDER BY decided_at DESC LIMIT 1",
                              (ctx.project_id, member_id, cutoff)).fetchone()
        if not row:
            return None
        return {**dict(row), "facts": json.loads(row["facts"])}

    def note_for_claim(self, ctx, note_id):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM notes WHERE id=? AND project_id=? AND member_id=?",
                              (note_id, ctx.project_id, ctx.member_id)).fetchone()
        if not row:
            raise ServiceError("Note not found.", 404)
        return dict(row)
