"""Repository / SQLite persistence.  Owner: A.

Each test maps to an item in HACKATHON_BUILD_PLAN.md section 9.
"""
import pytest
from fastapi.testclient import TestClient

from src.gpa import config
from src.gpa.api.main import create_app
from src.gpa.services import conversation
from src.gpa.services.analysis import initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError


@pytest.fixture
def store(tmp_path):
    return Repository(Database(str(tmp_path / "t.sqlite3")))


def new_guest(store):
    project = initial_project()
    return store.create_session(project, project["members"][-1]["id"], "127.0.0.1")


def test_context_survives_backend_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://testserver")
    path = str(tmp_path / "t.sqlite3")
    with TestClient(create_app(path, start_worker=False)) as first:
        s = first.post("/sandbox/sessions").json()
        pid, auth = s["project_id"], {"Authorization": f"Bearer {s['token']}"}
        first.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
        store = first.app.state.store
        ctx = store.authenticate(s["token"])
        nid = store.note(ctx, "src-1", "I wrote the slides", "other")
        store.confirm_note(ctx, nid, "I wrote the slides", True)
        first.post(f"/projects/{pid}/messages", json={"text": "hello", "client_id": "c1"}, headers=auth)
        # Simulate a crash mid-turn: the worker had claimed the message.
        claimed = store.claim_message()
        assert store.message(ctx, claimed["id"])["state"] == "running"

    with TestClient(create_app(path, start_worker=False)) as second:   # new process, same file
        project = second.get(f"/projects/{pid}", headers=auth)
        assert project.status_code == 200                     # the same token still works
        body = project.json()
        assert [n["summary"] for n in body["notes"]] == ["I wrote the slides"]
        assert body["snapshot"]["stats"]                      # analysis survived
        assert len(second.get(f"/projects/{pid}/checks", headers=auth).json()["checks"]) == 1
        # The interrupted turn is put back in the queue, not lost and not stuck "running".
        (message,) = second.get(f"/projects/{pid}/messages", headers=auth).json()
        assert message["state"] == "pending"


def test_duplicate_client_id_is_idempotent(store):
    _, ctx = new_guest(store)
    first = store.enqueue(ctx, "hello", "same-id")
    again = store.enqueue(ctx, "hello", "same-id")          # e.g. a browser retry
    assert first["id"] == again["id"]
    assert len(store.messages(ctx)) == 1
    assert store.usage(ctx)["messages"] == 1                  # the retry is not charged
    with pytest.raises(ServiceError) as exc:
        store.enqueue(ctx, "different text", "same-id")
    assert exc.value.status == 409


def test_deferral_counter_persists_and_duplicate_request_does_not_consume_extra(tmp_path):
    path = str(tmp_path / "t.sqlite3")
    store = Repository(Database(path))
    _, ctx = new_guest(store)
    calls = []

    def grant(member):
        calls.append(member["id"])
        return {"decision": "grant", "granted_hours": 12}

    first = store.record_decision(ctx, "msg-1", grant)
    replay = store.record_decision(ctx, "msg-1", grant)       # same message processed twice
    assert first == replay and len(calls) == 1

    def used(repo):
        member = next(m for m in repo.project(ctx)["data"]["members"] if m["id"] == ctx.member_id)
        return member.get("deferrals_used", 0)

    assert used(store) == 1
    assert used(Repository(Database(path))) == 1             # after a restart
    store.record_decision(ctx, "msg-2", grant)                # a genuinely new request does count
    assert used(Repository(Database(path))) == 2


class FakeProvider:
    """Stands in for the Parley client and records the quota at the moment it is called."""

    def __init__(self, store, ctx):
        self.store, self.ctx, self.seen = store, ctx, []
        self.messages = self

    def create(self, **_):
        self.seen.append(self.store.usage(self.ctx).get("llm", 0))

        class Usage:
            input_tokens, output_tokens = 10, 5

        class Response:
            usage, content, stop_reason = Usage(), [], "end_turn"
        return Response()


def test_quota_reserved_before_external_call(store, monkeypatch):
    _, ctx = new_guest(store)
    provider = FakeProvider(store, ctx)
    monkeypatch.setattr(conversation, "parley_client", lambda **_: provider)
    monkeypatch.setattr(config, "SESSION_LLM_CALLS", 2)
    import time
    llm = conversation.BudgetedLLM(store, ctx, time.monotonic() + 30)

    llm.create(system="s", messages=[{"role": "user", "content": "hi"}])
    llm.create(system="s", messages=[{"role": "user", "content": "hi"}])
    # The counter was already incremented when the provider was reached.
    assert provider.seen == [1, 2]
    # Over the limit: refused before any external call is made.
    with pytest.raises(ServiceError) as exc:
        llm.create(system="s", messages=[{"role": "user", "content": "hi"}])
    assert exc.value.status == 429
    assert len(provider.seen) == 2
