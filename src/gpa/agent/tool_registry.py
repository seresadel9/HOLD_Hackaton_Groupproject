import re
from datetime import datetime, timezone
from pydantic import ValidationError

from src.gpa import config
from src.gpa.contracts import DeferralInput, NoteInput
from src.gpa.models import Member, Project, MemberStats
from src.gpa.services.context import scoped_context
from src.gpa.tools.deadline import check_deadline
from src.gpa.tools.negotiation import negotiate_deferral


def requested_duration(text):
    matches = re.findall(r"(?<![\w.-])(\d+(?:\.\d+)?)\s*(hours?|hrs?|days?)\b", text, re.I)
    if len(matches) != 1:
        return None
    number, unit = matches[0]
    hours = float(number) * (24 if unit.lower().startswith("day") else 1)
    return int(hours) if hours.is_integer() and 1 <= hours <= 168 else None


# "Can you remember that?" refers back to something already said; it carries no new facts.
_RECALL = re.compile(r"\b(remember|recall|what did i (?:say|tell you|mention)|you saved|my notes?)\b", re.I)
# Words that mean the message itself reports work, a blocker or availability worth noting.
NEW_INFO = re.compile(r"\b(worked|working|work on|blocker|blocked|exam|research|slides|design|busy|sick|away|"
                      r"travell?ing|debugg\w*|wrote|built|made|finished)\b", re.I)


def is_recall_only(text):
    """True when a message asks about earlier context without adding new information."""
    return bool(_RECALL.search(text)) and not NEW_INFO.search(text)


def tool_schema(name, description, model=None):
    schema = model.model_json_schema() if model else {"type": "object", "properties": {}, "additionalProperties": False}
    return {"name": name, "description": description, "input_schema": schema}


class ToolRegistry:
    def __init__(self, store, ctx, message, skill):
        self.store, self.ctx, self.message, self.skill = store, ctx, message, skill
        self.decision = None
        self.note_ids = []
        self.outputs = []

    def deadline(self):
        project = self.store.project(self.ctx)
        stats = [MemberStats.model_validate(s) for s in project["snapshot"].get("stats", [])]
        return check_deadline(Project.model_validate(project["data"]), stats, datetime.now(timezone.utc))

    def status(self):
        project = self.store.project(self.ctx)
        stat = next((s for s in project["snapshot"].get("stats", [])
                     if s["member_id"] == self.ctx.member_id), None)
        member = next(m for m in project["data"]["members"] if m["id"] == self.ctx.member_id)
        deadline = self.deadline()
        return {
            "analysis_available": bool(project["snapshot"]), "member_id": self.ctx.member_id,
            "score": round(stat["score"], 2) if stat else None,
            "share_pct": round(stat["share"] * 100, 1) if stat else None,
            "fair_pct": round(stat["fair_share"] * 100, 1) if stat else None,
            "hours_left": deadline["hours_left"],
            "remaining_hours": deadline["per_member"].get(self.ctx.member_id, {}).get("remaining_hours"),
            "deferrals_left": max(0, config.MAX_DEFERRALS - member.get("deferrals_used", 0)),
        }

    def summary(self):
        snap = self.store.project(self.ctx)["snapshot"]
        return {key: snap.get(key) for key in
                ("source", "total_commits", "truncated", "unassigned_count", "noise", "stats", "limitations")}

    def negotiate(self, **kwargs):
        parsed = DeferralInput.model_validate(kwargs)
        expected = requested_duration(self.message["text"])
        if expected is None or expected != parsed.requested_hours:
            return {"error": "Ask the teammate to specify one unambiguous duration in hours or days."}
        if not self.status()["analysis_available"]:
            return {"error": "Run analysis first."}
        deadline = self.deadline()
        self.decision = self.store.record_decision(
            self.ctx, self.message["id"],
            lambda member: negotiate_deferral(Member.model_validate(member), expected,
                                              parsed.reason_category, deadline),
        )
        return self.decision

    def note(self, **kwargs):
        parsed = NoteInput.model_validate(kwargs)
        # Refuse before acting: a recall question is not new context and must not become a note.
        if is_recall_only(self.message["text"]):
            return {"error": "Not saved: this message asks about earlier context and adds nothing new.",
                    "next": "Read get_my_context, quote the member's earlier note, and ask whether they want "
                            "a summary of it shared. Do not propose a new note."}
        nid = self.store.note(self.ctx, self.message["id"], parsed.summary, parsed.category)
        if nid not in self.note_ids:
            self.note_ids.append(nid)
        return {"note_id": nid, "status": "private_unconfirmed",
                "instruction": "The owner must confirm and explicitly choose sharing in the Context panel."}

    def tools(self):
        base = [
            (tool_schema("get_my_status", "Get numeric status for the authenticated member."), self.status),
            (tool_schema("get_my_context", "Read only this member's private and confirmed shared context."),
             lambda: scoped_context(self.store, self.ctx)),
        ]
        if self.skill == "audit-repo":
            base.append((tool_schema("get_project_summary", "Read sanitized repository summary, not raw content."),
                         self.summary))
        elif self.skill == "negotiate-deferral":
            base.append((tool_schema("negotiate_deferral", "Calculate the explicit duration requested by this member.",
                                     DeferralInput), self.negotiate))
        else:
            base.append((tool_schema("propose_context_note", "Propose a private note, never approve sharing.",
                                     NoteInput), self.note))
        impls = {}
        for schema, func in base:
            def guarded(_fn=func, **kwargs):
                try:
                    result = _fn(**kwargs)
                except (ValidationError, TypeError, ValueError):
                    result = {"error": "Invalid tool arguments."}
                self.outputs.append(result)
                return result
            impls[schema["name"]] = guarded
        return [s for s, _ in base], impls
