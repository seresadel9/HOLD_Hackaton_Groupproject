from fastapi import APIRouter, Request
from src.gpa.api.auth import scoped, coordinator
from src.gpa.contracts import ActionInput, ApprovalInput, ActionEdit
from src.gpa.services import delivery, peer_checks
from src.gpa.storage.repository import ServiceError

router = APIRouter()


@router.get("/projects/{project_id}/outbox")
def list_actions(project_id: str, request: Request):
    return delivery.actions(request.app.state.store, scoped(request, project_id))


@router.post("/projects/{project_id}/outbox")
def propose(project_id: str, body: ActionInput, request: Request):
    ctx = scoped(request, project_id)
    coordinator(ctx)
    store = request.app.state.store
    snapshot = store.project(ctx)["snapshot"]
    stat = next((s for s in snapshot.get("stats", []) if s["member_id"] == body.member_id), None)
    if not stat:
        raise ServiceError("Analyze this project before preparing a check-in.")
    # Proactive check-ins are gated by a peer-confirmed teammate check (A, services/peer_checks.py):
    # same neutral wording, same outbox tag, so this route returns the draft the vote created.
    # Proactive messages stay mocked; live channels currently support replies only.
    return peer_checks.draft_checkin(store, ctx, body.member_id)


@router.patch("/projects/{project_id}/outbox/{action_id}")
def edit(project_id: str, action_id: str, body: ActionEdit, request: Request):
    return delivery.edit(request.app.state.store, scoped(request, project_id), action_id, body.body)


@router.post("/projects/{project_id}/outbox/{action_id}/approve")
def approve(project_id: str, action_id: str, body: ApprovalInput, request: Request):
    return delivery.approve(request.app.state.store, scoped(request, project_id), action_id, body.fingerprint)


@router.post("/projects/{project_id}/outbox/{action_id}/reject")
def reject(project_id: str, action_id: str, request: Request):
    return delivery.reject(request.app.state.store, scoped(request, project_id), action_id)
