from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from src.gpa.api.auth import scoped, coordinator
from src.gpa.contracts import AnalysisInput, ContextConfirmation
from src.gpa.models import Project, MemberStats, CommitScore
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
    members = [{"id": m["id"], "name": m["name"]} for m in data["members"]]
    return {"id": project_id, "name": data["name"], "members": members,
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
    request.app.state.store.confirm_note(ctx, note_id, body.summary, body.share)
    return {"status": "confirmed", "shared": body.share}


@router.get("/projects/{project_id}/traces")
def traces(project_id: str, request: Request):
    ctx = scoped(request, project_id)
    return request.app.state.store.traces(ctx)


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
    notes = store.notes(ctx, shared_only=True)
    if notes:
        text += "\n## Confirmed, Explicitly Shared Context\n\n"
        for n in notes:
            # Escape Markdown syntax so a note cannot impersonate report sections.
            quoted = n["summary"].replace("\n", "\n> ")
            text += f"Member {n['member_id']} (self-reported; source {n['source_id']}):\n\n> {quoted}\n\n"
    text += "\nExternal instructor delivery is disabled. Context does not alter Git scores.\n"
    return PlainTextResponse(text, headers={"Content-Disposition": 'attachment; filename="fairshare-report.md"'})
