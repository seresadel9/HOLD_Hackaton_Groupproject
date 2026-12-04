from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from src.gpa.api.auth import scoped, coordinator
from src.gpa.contracts import AnalysisInput, ClaimCheckInput, ContextConfirmation, VoteInput
from src.gpa.models import Project, MemberStats, CommitScore
from src.gpa.services import peer_checks
from src.gpa.services.analysis import analyze
from src.gpa.tools.report import generate_report

router = APIRouter()


@router.get("/projects/{project_id}")
def project(project_id: str, request: Request):
    ctx = scoped(request, project_id)
    store = request.app.state.store
    result = store.project(ctx)
    # Never return emails, channel addresses, credentials, or other members' counters.
    data = result["data"]
    # "members" is the team being scored. A coordinator who is not a repository author
    # (e.g. the sandbox visitor, scored=False) is listed separately, not as a teammate.
    members = [{"id": m["id"], "name": m["name"]} for m in data["members"] if m.get("scored", True)]
    observers = [{"id": m["id"], "name": m["name"]} for m in data["members"] if not m.get("scored", True)]
    return {"id": project_id, "name": data["name"], "members": members, "observers": observers,
            "member_id": ctx.member_id, "mode": ctx.mode, "role": ctx.role,
            "snapshot": result["snapshot"], "notes": store.notes(ctx), "usage": store.usage(ctx)}


@router.post("/projects/{project_id}/analysis")
def analysis(project_id: str, body: AnalysisInput, request: Request):
    ctx = scoped(request, project_id)
    coordinator(ctx)
    return analyze(request.app.state.store, ctx, body)


@router.post("/projects/{project_id}/context/{note_id}/confirm")
def confirm(project_id: str, note_id: str, body: ContextConfirmation, request: Request):
    ctx = scoped(request, project_id)
    # F1: changing the text of a note that teammates voted on reopens its check with zero votes.
    reset = request.app.state.store.confirm_note(ctx, note_id, body.summary, body.share)
    return {"status": "confirmed", "shared": body.share, "teammate_check_reset": reset}


@router.get("/projects/{project_id}/traces")
def traces(project_id: str, request: Request):
    ctx = scoped(request, project_id)
    return request.app.state.store.traces(ctx)


def survival_section(result, names):
    if not result:
        return ""
    text = "\n## Code Survival (who wrote the code in the final version)\n\n"
    if not result.get("available"):
        return text + f"Not available: {result.get('reason', 'unknown')}\n"
    text += ("| Member | Surviving lines | Share |\n|---|---|---|\n" +
             "".join(f"| {names.get(mid, mid)} | {v['lines']} | {v['share'] * 100:.1f}% |\n"
                     for mid, v in result["members"].items()))
    text += (f"\nMethod: {result['method']}. {result['files']} files"
             f"{' (sample)' if result.get('truncated') else ''}; {result['unassigned_lines']} lines from "
             "authors not matched to a member. Reindenting, moving or copying code does not count as "
             "writing it; code that was later deleted does not survive. Extra evidence only: it does not "
             "change the scores above.\n")
    return text


@router.get("/projects/{project_id}/report", response_class=PlainTextResponse)
def report(project_id: str, request: Request):
    ctx = scoped(request, project_id)
    store = request.app.state.store
    p = store.project(ctx)
    snap = p["snapshot"]
    text = generate_report(
        Project.model_validate(p["data"]),
        [MemberStats.model_validate(s) for s in snap.get("stats", [])],
        [CommitScore.model_validate(s) for s in snap.get("scores", [])],
        snap.get("deadline", {}),
    )
    text += survival_section(snap.get("survival"), {m["id"]: m["name"] for m in p["data"]["members"]})
    notes = store.notes(ctx, shared_only=True)
    if notes:
        confirmed = {c["id"] for c in store.peer_checks(ctx, "confirmed") if c["kind"] == "work_claim"}
        by_note = {}
        for c in store.peer_checks(ctx):
            if c["kind"] == "work_claim":
                by_note[store.peer_check(ctx, c["id"])["facts"].get("note_id")] = c
        text += "\n## Confirmed, Explicitly Shared Context\n\n"
        for n in notes:
            # Escape Markdown syntax so a note cannot impersonate report sections.
            quoted = n["summary"].replace("\n", "\n> ")
            check = by_note.get(n["id"])
            # A vote only vouches for the exact text voted on (F1); anything else is not peer-confirmed.
            if check and check["id"] in confirmed and check["question"] == n["summary"]:
                label = f"self-reported, peer-confirmed {check['votes']['yes']}-{check['votes']['no']}"
                if check["votes"]["simulated"]:
                    label += ", includes simulated sandbox votes"
            elif check and check["question"] != n["summary"]:
                label = "self-reported; edited after the teammate check, not peer-confirmed"
            elif check:
                label = f"self-reported; teammate check {check['status']}"
            else:
                label = "self-reported"
            text += f"Member {n['member_id']} ({label}; source {n['source_id']}):\n\n> {quoted}\n\n"
    text += "\nExternal instructor delivery is disabled. Context does not alter Git scores.\n"
    return PlainTextResponse(text, headers={"Content-Disposition": 'attachment; filename="fairshare-report.md"'})


# ---- Teammate checks ---------------------------------------------------------------
# Vote counts are shown, never who voted which way. Voting is a UI action only.

@router.get("/projects/{project_id}/checks")
def list_checks(project_id: str, request: Request, status: str | None = None):
    ctx = scoped(request, project_id)
    if status not in (None, "open", "confirmed", "rejected", "expired"):
        status = None
    return {"checks": peer_checks.list_checks(request.app.state.store, ctx, status)}


@router.post("/projects/{project_id}/checks", status_code=201)
def ask_team(project_id: str, body: ClaimCheckInput, request: Request):
    """A member asks teammates to confirm their own confirmed-and-shared note."""
    ctx = scoped(request, project_id)
    store = request.app.state.store
    cid = peer_checks.open_claim_check(store, ctx, body.note_id)
    return {"check": peer_checks._public(store.peer_check(ctx, cid))}


@router.post("/projects/{project_id}/checks/{check_id}/votes")
def cast_vote(project_id: str, check_id: str, body: VoteInput, request: Request):
    ctx = scoped(request, project_id)
    return peer_checks.vote(request.app.state.store, ctx, check_id, body.vote)


@router.post("/projects/{project_id}/checks/{check_id}/simulate")
def simulate_teammate_vote(project_id: str, check_id: str, body: VoteInput, request: Request):
    """Sandbox only: one synthetic teammate votes, stored and shown as simulated."""
    ctx = scoped(request, project_id)
    return peer_checks.simulate_vote(request.app.state.store, ctx, check_id, body.vote)
