from fastapi import APIRouter, Request
from src.gpa.api.auth import scoped
from src.gpa.contracts import MessageInput

router = APIRouter()


@router.post("/projects/{project_id}/messages", status_code=202)
def send_message(project_id: str, body: MessageInput, request: Request):
    ctx = scoped(request, project_id)
    return request.app.state.store.enqueue(ctx, body.text, body.client_id)


@router.get("/projects/{project_id}/messages")
def history(project_id: str, request: Request):
    ctx = scoped(request, project_id)
    return request.app.state.store.messages(ctx)


@router.get("/projects/{project_id}/messages/{message_id}")
def result(project_id: str, message_id: str, request: Request):
    ctx = scoped(request, project_id)
    return request.app.state.store.message(ctx, message_id)
