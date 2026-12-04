"""Application factory. One process owns a durable, serialized message queue."""
import asyncio
import logging
import os
from urllib.parse import urlsplit
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from src.gpa import config
from src.gpa.agent.llm import llm_configured
from src.gpa.api import chat, outbox, projects, sandbox, whatsapp
from src.gpa.services.analysis import fixture_names
from src.gpa.services.conversation import handle_message
from src.gpa.services.delivery import propose
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError

load_dotenv()
LOG = logging.getLogger("fairshare")
ROOT = Path(__file__).resolve().parents[3]


def process_one(store, llm_factory=None):
    message = store.claim_message()
    if not message:
        return False
    try:
        ctx = store.context_for_message(message)
        reply = handle_message(store, ctx, message, llm_factory)
        if message["channel"] in {"whatsapp", "email"}:
            action = propose(store, ctx, ctx.member_id, reply["text"], message["channel"], message["id"])
            reply["outbox_action_id"] = action["id"]
        store.complete_message(message["id"], reply)
    except Exception as exc:
        # Do not expose provider payloads, API keys, or private input via exception strings.
        LOG.warning("Message processing failed (%s)", type(exc).__name__)
        store.complete_message(message["id"], {
            "text": "This turn could not be completed. No external message was sent. Please try again.",
            "mode": "fallback", "skill": "teammate-checkin", "decision": None,
            "trace_id": None, "context_note_ids": [], "warning": "processing_failed",
        })
    return True


def create_app(db_path=None, *, start_worker=True, llm_factory=None):
    @asynccontextmanager
    async def lifespan(app):
        path = db_path or os.environ.get("DATABASE_PATH", str(Path.home() / ".fairshare" / "fairshare.sqlite3"))
        store = Repository(Database(path))
        store.recover()
        app.state.store = store
        stop = asyncio.Event()

        async def work():
            while not stop.is_set():
                try:
                    handled = await asyncio.to_thread(process_one, store, llm_factory)
                except Exception as exc:
                    LOG.error("Worker failed (%s)", type(exc).__name__)
                    handled = False
                if not handled:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=config.WORKER_POLL_SECONDS)
                    except asyncio.TimeoutError:
                        pass

        task = asyncio.create_task(work()) if start_worker else None
        try:
            yield
        finally:
            stop.set()
            if task:
                await task

    app = FastAPI(title="FairShare", version="0.2.0", lifespan=lifespan)

    @app.exception_handler(ServiceError)
    async def service_error(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.middleware("http")
    async def boundaries(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            expected = os.environ.get("PUBLIC_API_BASE_URL", str(request.base_url).rstrip("/")).rstrip("/")
            # Same-origin is also fine: the page served by this server, whatever host or port it was
            # opened on (localhost vs 127.0.0.1, or the deployed domain behind a proxy).
            same_host = origin and urlsplit(origin).netloc == request.headers.get("host", "")
            if origin and origin != expected and not same_host:
                return JSONResponse({"detail": "Cross-origin writes are not allowed."}, status_code=403)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > config.REQUEST_MAX_BYTES:
                    return JSONResponse({"detail": "Request body too large."}, status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/")
    def root():
        return FileResponse(ROOT / "index.html")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/demo")
    def demo():
        return {"fixtures": fixture_names(), "llm_configured": llm_configured(),
                "limits": {"message_chars": config.MESSAGE_MAX_CHARS,
                           "session_messages": config.SESSION_MESSAGES,
                           "session_llm_calls": config.SESSION_LLM_CALLS,
                           "turn_seconds": config.TURN_TIMEOUT_SECONDS},
                "delivery": "Sandbox actions are simulated. No third party is contacted."}

    for router in (sandbox.router, projects.router, chat.router, outbox.router, whatsapp.router):
        app.include_router(router)
    return app


app = create_app()
