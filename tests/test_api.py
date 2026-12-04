"""HTTP API scoping and request boundaries.  Owner: A.

Each test maps to an item in HACKATHON_BUILD_PLAN.md section 9.
"""
import secrets
import time

import pytest
from fastapi.testclient import TestClient

from src.gpa import config
from src.gpa.api.main import create_app
from src.gpa.storage.repository import digest


@pytest.fixture
def app(tmp_path, monkeypatch):
    # .env may point PUBLIC_API_BASE_URL at localhost; the test client is http://testserver.
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://testserver")
    application = create_app(str(tmp_path / "t.sqlite3"), start_worker=False)
    with TestClient(application) as client:
        yield client


def sandbox(client):
    s = client.post("/sandbox/sessions").json()
    return s["project_id"], {"Authorization": f"Bearer {s['token']}"}, s["member_id"]


def member_session(client, project_id, member_id, mode="live", role="member"):
    token = secrets.token_urlsafe(32)
    with client.app.state.store.db.transaction() as con:
        con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                    (digest(token), project_id, member_id, role, mode, time.time() + 3600))
    return {"Authorization": f"Bearer {token}"}, client.app.state.store.authenticate(token)


def message_count(client, project_id):
    with client.app.state.store.db.connect() as con:
        return con.execute("SELECT count(*) FROM messages WHERE project_id=?", (project_id,)).fetchone()[0]


def test_health_is_public_and_has_no_secrets(app, monkeypatch):
    secret_values = ["sk-parley-test-should-never-leak", "ghp_test_should_never_leak"]
    monkeypatch.setenv("PARLEY_API_KEY", secret_values[0])
    monkeypatch.setenv("GITHUB_TOKEN", secret_values[1])
    health = app.get("/health")                      # no session, no cookie
    assert health.status_code == 200 and health.json() == {"status": "ok"}
    demo = app.get("/demo")
    assert demo.status_code == 200
    for response in (health, demo):
        assert not any(v in response.text for v in secret_values)
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Frame-Options"] == "DENY"


def test_member_a_cannot_read_member_b_messages_notes_or_traces(app):
    pid, auth_a, a = sandbox(app)
    store = app.app.state.store
    ctx_a = store.authenticate(auth_a["Authorization"].removeprefix("Bearer "))
    sent = app.post(f"/projects/{pid}/messages", json={"text": "private to A", "client_id": "a1"},
                    headers=auth_a).json()
    store.note(ctx_a, "src-a", "A's unconfirmed note", "other")
    store.trace(ctx_a, {"skill": "test", "steps": []})

    # B is a real teammate in the SAME project: project scoping alone does not protect A.
    auth_b, _ = member_session(app, pid, "m1")
    assert app.get(f"/projects/{pid}/messages", headers=auth_b).json() == []
    assert app.get(f"/projects/{pid}/messages/{sent['id']}", headers=auth_b).status_code == 404
    assert app.get(f"/projects/{pid}/traces", headers=auth_b).json() == []
    assert app.get(f"/projects/{pid}", headers=auth_b).json()["notes"] == []
    # A still sees all of it.
    assert len(app.get(f"/projects/{pid}/messages", headers=auth_a).json()) == 1
    assert len(app.get(f"/projects/{pid}/traces", headers=auth_a).json()) == 1
    assert len(app.get(f"/projects/{pid}", headers=auth_a).json()["notes"]) == 1


def test_guessing_other_project_id_returns_404(app):
    victim_pid, victim, _ = sandbox(app)
    app.post(f"/projects/{victim_pid}/analysis", json={"fixture": "freerider"}, headers=victim)
    _, attacker, _ = sandbox(app)
    reads = ["", "/messages", "/traces", "/report", "/checks", "/outbox"]
    for path in reads:
        assert app.get(f"/projects/{victim_pid}{path}", headers=attacker).status_code == 404, path
    writes = [("/analysis", {"fixture": "even_4"}), ("/messages", {"text": "hi", "client_id": "x"})]
    for path, body in writes:
        assert app.post(f"/projects/{victim_pid}{path}", json=body, headers=attacker).status_code == 404, path
    assert message_count(app, victim_pid) == 0
    # Same answer as a project that does not exist at all: nothing to tell them apart.
    assert app.get("/projects/" + "0" * 32, headers=attacker).status_code == 404


def test_cross_origin_write_is_rejected(app):
    pid, auth, _ = sandbox(app)
    body = {"text": "hi", "client_id": "c1"}
    evil = app.post(f"/projects/{pid}/messages", json=body, headers={**auth, "Origin": "https://evil.example"})
    assert evil.status_code == 403
    assert message_count(app, pid) == 0
    # Session creation is a write too.
    assert app.post("/sandbox/sessions", headers={"Origin": "https://evil.example"}).status_code == 403
    same = app.post(f"/projects/{pid}/messages", json=body, headers={**auth, "Origin": "http://testserver"})
    assert same.status_code == 202 and message_count(app, pid) == 1


def test_oversized_body_returns_413(app):
    pid, auth, _ = sandbox(app)
    padding = "x" * (config.REQUEST_MAX_BYTES + 1)
    r = app.post(f"/projects/{pid}/messages", content=('{"text":"' + padding + '","client_id":"big"}'),
                 headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 413
    assert message_count(app, pid) == 0
    # Under the byte limit but over the character limit: rejected by validation instead.
    long_text = "y" * (config.MESSAGE_MAX_CHARS + 1)
    assert app.post(f"/projects/{pid}/messages", json={"text": long_text, "client_id": "long"},
                    headers=auth).status_code == 422


def test_unscored_viewer_is_listed_separately_not_as_a_teammate(app):
    # Held-out H2/H3: a 2-person repo viewed by the sandbox visitor is a 2-member team.
    pid, auth, me = sandbox(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "email_split"}, headers=auth)
    body = app.get(f"/projects/{pid}", headers=auth).json()
    assert [m["name"] for m in body["members"]] == ["alice", "bob"]
    assert body["observers"] == [{"id": me, "name": "Coordinator"}]
    assert {s["member_id"] for s in body["snapshot"]["stats"]} == {m["id"] for m in body["members"]}


def test_same_origin_page_can_write_even_if_public_url_differs(app, monkeypatch):
    # Opened as 127.0.0.1 while .env says localhost, or a deploy whose PUBLIC_API_BASE_URL is stale.
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://localhost:8000")
    r = app.post("/sandbox/sessions", headers={"Origin": "http://testserver"})   # Host: testserver
    assert r.status_code == 200
    assert app.post("/sandbox/sessions", headers={"Origin": "https://evil.example"}).status_code == 403
