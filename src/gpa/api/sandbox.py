import os
from typing import Optional
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from src.gpa import config
from src.gpa.api.auth import context, coordinator
from src.gpa.contracts import AnalysisInput
from src.gpa.services.analysis import initial_project, analyze

router = APIRouter()


def client_ip(request: Request) -> str:
    """The visitor's IP for the per-IP session limit.

    The Procfile runs uvicorn with --forwarded-allow-ips="*", so request.client.host is the
    LEFTMOST X-Forwarded-For entry, which a visitor can write themselves; if the proxy appends
    rather than replaces, a fake value per request skips the per-IP limit and lets one machine
    use up the whole daily session cap. Railway's edge sets X-Real-IP to the real remote
    address and overwrites any client copy, so trust it only when running on Railway."""
    if config.TRUST_X_REAL_IP:
        real = request.headers.get("x-real-ip", "").strip()
        if real:
            return real
    return request.client.host if request.client else "unknown"


class SessionInput(BaseModel):
    member_id: Optional[str] = Field(default=None, max_length=100)


@router.post("/sandbox/sessions")
def create_session(request: Request, response: Response, body: SessionInput = SessionInput()):
    store = request.app.state.store
    project = initial_project()
    member_ids = [m["id"] for m in project["members"]]
    chosen = body.member_id if body.member_id in member_ids else project["members"][-1]["id"]
    ip = client_ip(request)
    token, ctx = store.create_session(project, chosen, ip)
    response.set_cookie("fairshare_session", token, httponly=True, samesite="strict",
                        secure=os.environ.get("COOKIE_SECURE", "false") == "true",
                        max_age=config.SESSION_HOURS * 3600, path="/")
    return {"token": token, "project_id": ctx.project_id, "member_id": ctx.member_id, "mode": ctx.mode}


class ActAsInput(BaseModel):
    member_id: str = Field(max_length=100)


@router.post("/sandbox/act-as")
def act_as(body: ActAsInput, request: Request):
    """Sandbox only: switch which team member this session speaks as, inside the SAME project.
    Keeps the analysis, votes and approvals, and uses no new session (no quota)."""
    store = request.app.state.store
    ctx = context(request)
    coordinator(ctx)
    store.act_as(ctx, body.member_id)
    return {"member_id": body.member_id}


@router.get("/session")
def session(request: Request):
    ctx = context(request)
    return {"project_id": ctx.project_id, "member_id": ctx.member_id, "mode": ctx.mode,
            "role": ctx.role, "usage": request.app.state.store.usage(ctx)}


@router.post("/sandbox/reset")
def reset(request: Request):
    ctx = context(request)
    coordinator(ctx)
    request.app.state.store.reset(ctx, initial_project())
    return {"status": "reset", "usage": request.app.state.store.usage(ctx)}


@router.post("/projects")
def create_project(body: AnalysisInput, request: Request):
    # The existing scoped project becomes a coordinator's public-repository workspace.
    # Changing its source does not create an unmetered session or enable real sending.
    ctx = context(request)
    coordinator(ctx)
    snap = analyze(request.app.state.store, ctx, body)
    return {"project_id": ctx.project_id, "snapshot": snap}
