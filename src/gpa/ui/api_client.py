"""The ONLY boundary between the UI and the backend.  Owner: D.

The UI never imports storage, services, or agent code. Every call goes over HTTP
to the FastAPI backend (src/gpa/api/*), so the same client works locally and
against the deployed backend.

    API_BASE_URL=http://localhost:8000   (default)

Each method maps 1:1 to a route that already exists in src/gpa/api/.
If you need a new route, ask A (backend owner) to add it, then add a method here.
"""
from __future__ import annotations

import os
import uuid

import httpx


class APIError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class FairShareClient:
    def __init__(self, base_url: str | None = None, token: str | None = None, timeout: float = 30.0):
        self.base_url = (base_url or os.environ.get("API_BASE_URL", "http://localhost:8000")).rstrip("/")
        self.token = token
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout)

    # ---- plumbing -------------------------------------------------------
    def _req(self, method: str, path: str, **kw):
        headers = kw.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        r = self._http.request(method, path, headers=headers, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise APIError(r.status_code, str(detail))
        ctype = r.headers.get("content-type", "")
        return r.json() if ctype.startswith("application/json") else r.text

    # ---- public ---------------------------------------------------------
    def health(self) -> dict:
        return self._req("GET", "/health")

    def demo_info(self) -> dict:
        """Fixture names, whether an LLM key is configured, and quota limits."""
        return self._req("GET", "/demo")

    # ---- sandbox / session (api/sandbox.py) -----------------------------
    def start_sandbox(self) -> dict:
        """Creates an isolated guest project. Stores the bearer token on this client."""
        data = self._req("POST", "/sandbox/sessions")
        self.token = data["token"]
        return data  # {token, project_id, member_id, mode}

    def session(self) -> dict:
        return self._req("GET", "/session")

    def reset_sandbox(self) -> dict:
        return self._req("POST", "/sandbox/reset")

    def use_public_repo(self, repo: str, hours_left: int = 72) -> dict:
        """Point the coordinator's workspace at a public GitHub 'owner/repo'."""
        return self._req("POST", "/projects", json={"repo": repo, "hours_left": hours_left})

    # ---- project / analysis (api/projects.py) ---------------------------
    def project(self, project_id: str) -> dict:
        return self._req("GET", f"/projects/{project_id}")

    def analyze(self, project_id: str, fixture: str | None = None, repo: str = "", hours_left: int = 72) -> dict:
        body = {"repo": repo, "hours_left": hours_left}
        if fixture:
            body["fixture"] = fixture
        return self._req("POST", f"/projects/{project_id}/analysis", json=body)

    def confirm_note(self, project_id: str, note_id: str, summary: str, share: bool = False) -> dict:
        return self._req("POST", f"/projects/{project_id}/context/{note_id}/confirm",
                         json={"summary": summary, "share": share})

    def traces(self, project_id: str) -> list:
        return self._req("GET", f"/projects/{project_id}/traces")

    def report_markdown(self, project_id: str) -> str:
        return self._req("GET", f"/projects/{project_id}/report")

    # ---- chat (api/chat.py) — async: enqueue, then poll ----------------
    def send_message(self, project_id: str, text: str, client_id: str | None = None) -> dict:
        """Returns the queued message row; poll get_message() until state == 'done'."""
        return self._req("POST", f"/projects/{project_id}/messages",
                         json={"text": text, "client_id": client_id or uuid.uuid4().hex})

    def get_message(self, project_id: str, message_id: str) -> dict:
        return self._req("GET", f"/projects/{project_id}/messages/{message_id}")

    def history(self, project_id: str) -> list:
        return self._req("GET", f"/projects/{project_id}/messages")

    def wait_for_reply(self, project_id: str, message_id: str, timeout: float = 70.0, poll: float = 0.5) -> dict:
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            msg = self.get_message(project_id, message_id)
            if msg.get("state") == "done":
                return msg
            time.sleep(poll)
        raise APIError(504, "Timed out waiting for the agent reply.")

    # ---- outbox / approval gate (api/outbox.py) ------------------------
    def outbox(self, project_id: str) -> list:
        return self._req("GET", f"/projects/{project_id}/outbox")

    def propose_checkin(self, project_id: str, member_id: str) -> dict:
        return self._req("POST", f"/projects/{project_id}/outbox", json={"member_id": member_id})

    def edit_action(self, project_id: str, action_id: str, body: str) -> dict:
        return self._req("PATCH", f"/projects/{project_id}/outbox/{action_id}", json={"body": body})

    def approve_action(self, project_id: str, action_id: str, fingerprint: str) -> dict:
        """fingerprint must be the one shown to the approver; a changed body/recipient invalidates it."""
        return self._req("POST", f"/projects/{project_id}/outbox/{action_id}/approve",
                         json={"fingerprint": fingerprint})

    def reject_action(self, project_id: str, action_id: str) -> dict:
        return self._req("POST", f"/projects/{project_id}/outbox/{action_id}/reject")
