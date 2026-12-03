from fastapi import Request
from src.gpa.storage.repository import ServiceError


def context(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else request.cookies.get("fairshare_session", "")
    return request.app.state.store.authenticate(token)


def scoped(request: Request, project_id: str):
    ctx = context(request)
    if ctx.project_id != project_id:
        raise ServiceError("Project not found.", 404)
    return ctx


def coordinator(ctx):
    if ctx.role != "coordinator":
        raise ServiceError("Only the coordinator may perform this action.", 403)
