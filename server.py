"""FastAPI backend for FairShare."""
from __future__ import annotations
import os
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

import sys
sys.path.insert(0, str(Path(__file__).parent))

from src.gpa import config, clock
from src.gpa.models import Member, Project, RepoActivity, CommitScore, MemberStats
from src.gpa.tools import outbox as outbox_mod
from src.gpa.tools.identities import merge_identities
from src.gpa.tools.scoring import score_commits
from src.gpa.tools.shares import compute_shares
from src.gpa.tools.deadline import check_deadline
from src.gpa.tools.nudges import nudge_decision
from src.gpa.tools.negotiation import negotiate_deferral
from src.gpa.tools.report import generate_report
from src.gpa.tools.github import fetch_repo_activity

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "repos"

app = FastAPI(title="FairShare API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ── serve index.html at root ──────────────────────────────────────────────────
@app.get("/")
def root():
    return FileResponse(str(Path(__file__).parent / "index.html"))

# ── in-memory session (single-user demo) ─────────────────────────────────────
_session: dict[str, Any] = {
    "project": None,
    "activity": None,
    "mapping": None,
    "scores": None,
    "stats": None,
    "deadline_info": None,
    "nudge_decisions": {},
    "nudge_history": {},
    "members": [],
    "deferrals_used": {},
    "chat_history": {},
}

# ── request / response models ─────────────────────────────────────────────────
class MemberIn(BaseModel):
    id: str
    name: str
    emails: list[str] = []
    github_login: str | None = None
    opted_in: bool = False

class SetupIn(BaseModel):
    project_name: str
    start: str        # ISO date string
    deadline: str     # ISO datetime string
    members: list[MemberIn]
    fixture: str | None = None
    repo: str | None = None
    hours_before_deadline: int = 72

class ChatIn(BaseModel):
    member_id: str
    message: str
    hours_before_deadline: int = 72

class AcknowledgeIn(BaseModel):
    member_id: str

class ApproveNudgeIn(BaseModel):
    member_id: str

# ── helpers ───────────────────────────────────────────────────────────────────
def _make_members(member_list: list[MemberIn]) -> list[Member]:
    return [
        Member(
            id=m.id, name=m.name, emails=m.emails,
            github_login=m.github_login, opted_in=m.opted_in,
            acknowledged_report=False,
            deferrals_used=_session["deferrals_used"].get(m.id, 0),
        )
        for m in member_list
    ]

def _set_clock(deadline_str: str, hours_before: int):
    deadline = datetime.fromisoformat(deadline_str)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    simulated = deadline - timedelta(hours=hours_before)
    clock.set_now(simulated)

# ── endpoints ─────────────────────────────────────────────────────────────────
@app.get("/fixtures")
def list_fixtures():
    names = sorted([f.stem for f in FIXTURES_DIR.glob("*.json")]) if FIXTURES_DIR.exists() else []
    return {"fixtures": names}

@app.post("/analyse")
def analyse(body: SetupIn):
    _set_clock(body.deadline, body.hours_before_deadline)
    members = _make_members(body.members)

    start = datetime.fromisoformat(body.start).replace(tzinfo=timezone.utc)
    deadline = datetime.fromisoformat(body.deadline)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    project = Project(name=body.project_name, start=start, deadline=deadline, members=members)

    result = fetch_repo_activity(repo=body.repo or "", demo_fixture=body.fixture)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    activity = RepoActivity.model_validate(result)
    authors = [(c.author_email, c.author_login) for c in activity.commits]
    mapping = merge_identities(authors, members)
    scores = score_commits(activity, mapping)
    now = clock.now()
    stats = compute_shares(scores, activity, members, now)
    deadline_info = check_deadline(project, stats, now)

    nd = {}
    for s in stats:
        m = next((x for x in members if x.id == s.member_id), None)
        if m:
            history = _session["nudge_history"].get(s.member_id, [])
            nd[s.member_id] = nudge_decision(m, s, deadline_info, history, now)

    # store in session
    _session.update({
        "project": project, "activity": activity, "mapping": mapping,
        "scores": scores, "stats": stats, "deadline_info": deadline_info,
        "nudge_decisions": nd, "members": members,
    })
    outbox_mod._reset()

    # build response
    id_to_name = {m.id: m.name for m in members}
    flag_counts: dict[str, int] = {}
    for cs in scores:
        for f in cs.flags:
            flag_counts[f] = flag_counts.get(f, 0) + 1

    member_commit_counts: dict[str, int] = {}
    for cs in scores:
        if cs.member_id:
            member_commit_counts[cs.member_id] = member_commit_counts.get(cs.member_id, 0) + 1

    return {
        "hours_left": deadline_info.get("hours_left"),
        "fraction_left": deadline_info.get("fraction_left"),
        "total_commits": len(scores),
        "truncated": activity.truncated,
        "flag_counts": flag_counts,
        "unassigned_count": len(mapping.get("unassigned", [])),
        "stats": [
            {
                "member_id": s.member_id,
                "name": id_to_name.get(s.member_id, s.member_id),
                "score": round(s.score, 1),
                "share_pct": round(s.share * 100, 1),
                "fair_pct": round(s.fair_share * 100, 1),
                "ratio": round(s.ratio, 2),
                "flagged_low": s.flagged_low,
                "flags": s.flags,
                "commits": member_commit_counts.get(s.member_id, 0),
                "remaining_hours": round(deadline_info.get("per_member", {}).get(s.member_id, {}).get("remaining_hours", 0), 1),
                "nudge": nd.get(s.member_id, {}),
            }
            for s in stats
        ],
        "per_commit": [
            {
                "sha": cs.sha[:8],
                "member": id_to_name.get(cs.member_id, "(unassigned)") if cs.member_id else "(unassigned)",
                "score": round(cs.weighted_lines, 1),
                "flags": cs.flags,
            }
            for cs in scores[:100]
        ],
    }

@app.post("/nudge/approve")
def approve_nudge(body: ApproveNudgeIn):
    stats = _session.get("stats", [])
    members = _session.get("members", [])
    deadline_info = _session.get("deadline_info", {})
    nd = _session.get("nudge_decisions", {})

    s = next((x for x in stats if x.member_id == body.member_id), None)
    m = next((x for x in members if x.id == body.member_id), None)
    if not s or not m:
        raise HTTPException(400, "Member not found")

    tone = nd.get(body.member_id, {}).get("tone", "gentle")
    pm = deadline_info.get("per_member", {}).get(body.member_id, {})
    facts = {
        "name": m.name.split()[0],
        "share_pct": round(s.share * 100, 1),
        "fair_pct": round(s.fair_share * 100, 1),
        "hours_left": deadline_info.get("hours_left", 0),
        "remaining_hours": pm.get("remaining_hours", 0),
        "tone": tone,
    }

    from src.gpa.agent.prompts import NUDGE_TEMPLATES
    msg = NUDGE_TEMPLATES[tone].format(**facts)

    action = outbox_mod.propose("nudge", m.name, msg)
    outbox_mod.approve(action.id, "supervisor")
    outbox_mod.deliver(action.id)
    history = _session["nudge_history"].setdefault(body.member_id, [])
    history.append({"sent_at": clock.now().isoformat()})

    return {"ok": True, "message": msg, "tone": tone}

@app.post("/chat")
def chat(body: ChatIn):
    members = _session.get("members", [])
    stats = _session.get("stats", [])
    deadline_info = _session.get("deadline_info", {})
    nd = _session.get("nudge_decisions", {})

    m = next((x for x in members if x.id == body.member_id), None)
    s = next((x for x in stats if x.member_id == body.member_id), None)
    if not m or not s:
        raise HTTPException(400, "Member not found or no analysis run yet")

    _set_clock(
        _session["project"].deadline.isoformat() if _session.get("project") else datetime.now(timezone.utc).isoformat(),
        body.hours_before_deadline,
    )

    pm = deadline_info.get("per_member", {}).get(body.member_id, {})
    tone = nd.get(body.member_id, {}).get("tone", "gentle")
    deferrals_left = config.MAX_DEFERRALS - m.deferrals_used

    # parse hours from message
    import re
    nums = re.findall(r'\b(\d+)\b', body.message)
    deferral_result = None
    reply = ""

    time_words = ["hour", "time", "delay", "extend", "later", "postpone", "defer", "day", "more"]
    if any(w in body.message.lower() for w in time_words):
        req_hours = int(nums[0]) if nums else 12
        if req_hours > 24 and "day" in body.message.lower() and req_hours <= 7:
            req_hours *= 24
        req_hours = min(max(req_hours, 1), 168)
        deferral_result = negotiate_deferral(m, req_hours, "none", deadline_info)
        d = deferral_result["decision"]
        granted = deferral_result.get("granted_hours", 0)
        if d == "grant":
            m.deferrals_used += 1
            _session["deferrals_used"][body.member_id] = m.deferrals_used
            reply = f"Your request for {granted} hours has been granted. Please use this time wisely — you still have {pm.get('remaining_hours', 0):.1f}h of work to catch up."
        elif d == "counter":
            m.deferrals_used += 1
            _session["deferrals_used"][body.member_id] = m.deferrals_used
            reply = f"I can offer you {granted} hours — that's the most the schedule allows given your remaining work. Take it?"
        elif deferral_result.get("why") == "deferral_limit":
            reply = f"You've already used all {config.MAX_DEFERRALS} allowed deferrals. No more can be granted for this project."
        else:
            reply = f"There isn't enough runway to grant more time. With {deadline_info.get('hours_left', 0):.0f}h left and {pm.get('remaining_hours', 0):.1f}h of work remaining, the math doesn't work out."
    else:
        reply = (
            f"Hey {m.name.split()[0]}! You're currently at {s.share*100:.0f}% of contributions "
            f"(fair share is {s.fair_share*100:.0f}%). You have roughly {pm.get('remaining_hours', 0):.1f}h of "
            f"work remaining, and the deadline is in {deadline_info.get('hours_left', 0):.0f}h. "
            f"You have {deferrals_left} deferral(s) left if you need them."
        )

    history_key = body.member_id
    if history_key not in _session["chat_history"]:
        _session["chat_history"][history_key] = []
    _session["chat_history"][history_key].append({"role": "user", "content": body.message})
    _session["chat_history"][history_key].append({"role": "assistant", "content": reply, "decision": deferral_result})

    return {
        "reply": reply,
        "decision": deferral_result,
        "deferrals_left": config.MAX_DEFERRALS - m.deferrals_used,
    }

@app.get("/chat/{member_id}")
def get_chat(member_id: str):
    return {"messages": _session["chat_history"].get(member_id, [])}

@app.post("/acknowledge")
def acknowledge(body: AcknowledgeIn):
    members = _session.get("members", [])
    m = next((x for x in members if x.id == body.member_id), None)
    if not m:
        raise HTTPException(400, "Member not found")
    m.acknowledged_report = True
    return {"ok": True}

@app.get("/report")
def get_report():
    if not _session.get("stats"):
        raise HTTPException(400, "No analysis run yet")
    text = generate_report(
        project=_session["project"],
        stats=_session["stats"],
        scores=_session["scores"],
        deadline_info=_session["deadline_info"],
        analysed_at=clock.now(),
    )
    members = _session.get("members", [])
    all_acked = all(m.acknowledged_report for m in members)
    return {"report": text, "all_acknowledged": all_acked}

@app.post("/report/send")
def send_report():
    members = _session.get("members", [])
    if not all(m.acknowledged_report for m in members):
        raise HTTPException(400, "Not all members have acknowledged the report")
    report_text = generate_report(
        project=_session["project"], stats=_session["stats"],
        scores=_session["scores"], deadline_info=_session["deadline_info"],
        analysed_at=clock.now(),
    )
    action = outbox_mod.propose("report", "instructor", report_text)
    outbox_mod.approve(action.id, "team")
    outbox_mod.deliver(action.id, members=members)
    return {"ok": True, "message": "Report delivered (logged in outbox)"}

@app.get("/status")
def status():
    return {
        "has_analysis": _session.get("stats") is not None,
        "has_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "has_token": bool(os.environ.get("GITHUB_TOKEN")),
        "model": config.ANTHROPIC_MODEL,
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
