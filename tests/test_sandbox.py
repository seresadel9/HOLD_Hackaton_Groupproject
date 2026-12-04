"""Guest sandbox isolation.  Owner: A.

Each test maps to an item in HACKATHON_BUILD_PLAN.md section 9.
"""
import pytest
from fastapi.testclient import TestClient

from src.gpa import config
from src.gpa.api.main import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://testserver")
    application = create_app(str(tmp_path / "t.sqlite3"), start_worker=False)
    with TestClient(application) as client:
        yield client


def guest(client):
    r = client.post("/sandbox/sessions")
    assert r.status_code == 200, r.text
    s = r.json()
    return s["project_id"], {"Authorization": f"Bearer {s['token']}"}


def test_two_guests_cannot_see_each_other(app):
    pid_a, a = guest(app)
    pid_b, b = guest(app)
    assert pid_a != pid_b
    app.post(f"/projects/{pid_a}/analysis", json={"fixture": "freerider"}, headers=a)
    app.post(f"/projects/{pid_a}/messages", json={"text": "guest A's secret", "client_id": "a1"}, headers=a)

    # B's own sandbox is untouched by anything A did.
    own = app.get(f"/projects/{pid_b}", headers=b).json()
    assert own["snapshot"] == {} and own["notes"] == []
    assert app.get(f"/projects/{pid_b}/messages", headers=b).json() == []
    assert app.get(f"/projects/{pid_b}/checks", headers=b).json()["checks"] == []
    assert app.get(f"/projects/{pid_b}/outbox", headers=b).json() == []
    # And B cannot reach A's sandbox in either direction, even with A's project id.
    assert app.get(f"/projects/{pid_a}/messages", headers=b).status_code == 404
    assert app.get(f"/projects/{pid_b}/messages", headers=a).status_code == 404
    assert "guest A's secret" not in app.get(f"/projects/{pid_b}/messages", headers=b).text


def test_reset_clears_data_but_keeps_abuse_counters(app, monkeypatch):
    monkeypatch.setattr(config, "SESSION_ANALYSES", 2)
    pid, auth = guest(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    check = app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"][0]
    for _ in range(2):
        app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    # Queued last: a pending message blocks analysis (and reset) until the worker handles it.
    app.post(f"/projects/{pid}/messages", json={"text": "hello", "client_id": "m1"}, headers=auth)
    app.app.state.store.complete_message(app.app.state.store.claim_message()["id"], {"text": "ok"})
    before = app.get("/session", headers=auth).json()["usage"]
    assert before == {"analysis": 2, "messages": 1}

    r = app.post("/sandbox/reset", headers=auth)
    assert r.status_code == 200

    # Data is gone...
    project = app.get(f"/projects/{pid}", headers=auth).json()
    assert project["snapshot"] == {} and project["notes"] == []
    assert app.get(f"/projects/{pid}/messages", headers=auth).json() == []
    assert app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"] == []
    assert app.get(f"/projects/{pid}/outbox", headers=auth).json() == []
    # ...but the counters are not, so reset is not a way to get a fresh quota.
    assert r.json()["usage"] == before
    assert app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"},
                    headers=auth).status_code == 429


def test_sandbox_session_expires(app):
    pid, auth = guest(app)
    assert app.get("/session", headers=auth).status_code == 200
    with app.app.state.store.db.transaction() as con:
        con.execute("UPDATE sessions SET expires=? WHERE project_id=?", (0, pid))
    assert app.get("/session", headers=auth).status_code == 401
    assert app.get(f"/projects/{pid}", headers=auth).status_code == 401
    assert app.post(f"/projects/{pid}/messages", json={"text": "hi", "client_id": "late"},
                    headers=auth).status_code == 401
    # The cookie set at creation has the same lifetime as the server-side session.
    cookie = app.post("/sandbox/sessions").headers["set-cookie"].lower()
    assert f"max-age={config.SESSION_HOURS * 3600}" in cookie
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_session_creation_rate_limited(app, monkeypatch):
    monkeypatch.setattr(config, "SESSIONS_PER_IP_DAY", 3)
    for _ in range(3):
        guest(app)
    r = app.post("/sandbox/sessions")
    assert r.status_code == 429
    # A refused attempt creates nothing.
    with app.app.state.store.db.connect() as con:
        assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 3
        assert con.execute("SELECT count(*) FROM projects").fetchone()[0] == 3


def test_fake_forwarded_for_does_not_skip_the_per_ip_limit_on_railway(app, monkeypatch):
    # Behind Railway, X-Real-IP is the edge's view of the client; a visitor-written
    # X-Forwarded-For must not give each request a fresh per-IP allowance.
    monkeypatch.setattr(config, "TRUST_X_REAL_IP", True)
    monkeypatch.setattr(config, "SESSIONS_PER_IP_DAY", 2)
    same = {"X-Real-IP": "203.0.113.7"}
    for i in range(2):
        assert app.post("/sandbox/sessions", headers={**same, "X-Forwarded-For": f"10.0.0.{i}"}).status_code == 200
    r = app.post("/sandbox/sessions", headers={**same, "X-Forwarded-For": "10.0.0.99"})
    assert r.status_code == 429
    # A different real visitor still gets in.
    assert app.post("/sandbox/sessions", headers={"X-Real-IP": "198.51.100.4"}).status_code == 200


def test_x_real_ip_is_ignored_off_railway(app, monkeypatch):
    # Without Railway's edge in front, anyone can write X-Real-IP, so the socket peer is used.
    monkeypatch.setattr(config, "TRUST_X_REAL_IP", False)
    monkeypatch.setattr(config, "SESSIONS_PER_IP_DAY", 1)
    assert app.post("/sandbox/sessions", headers={"X-Real-IP": "1.1.1.1"}).status_code == 200
    assert app.post("/sandbox/sessions", headers={"X-Real-IP": "2.2.2.2"}).status_code == 429


def test_daily_session_cap_applies_across_ips(app, monkeypatch):
    monkeypatch.setattr(config, "SESSIONS_PER_DAY", 2)
    store = app.app.state.store
    from src.gpa.services.analysis import initial_project
    store.create_session(initial_project(), "m4", "10.0.0.1")
    store.create_session(initial_project(), "m4", "10.0.0.2")
    with pytest.raises(Exception) as exc:
        store.create_session(initial_project(), "m4", "10.0.0.3")
    assert getattr(exc.value, "status", None) == 429


def test_act_as_switches_member_in_the_same_project_without_a_new_session(app):
    pid, auth = guest(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    check = app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"][0]
    assert check["about_you"] and not check["can_vote"]          # visitor starts as dave (m4)
    assert app.post("/sandbox/act-as", json={"member_id": "m1"}, headers=auth).status_code == 200
    assert app.get("/session", headers=auth).json()["member_id"] == "m1"
    # Same project, same analysis; alice can now really vote on dave's check.
    as_alice = app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"][0]
    assert as_alice["id"] == check["id"] and as_alice["can_vote"]
    assert app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=auth).status_code == 200
    with app.app.state.store.db.connect() as con:
        assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1
    assert app.post("/sandbox/act-as", json={"member_id": "nobody"}, headers=auth).status_code == 404


def test_act_as_is_refused_outside_the_sandbox(app):
    pid, auth = guest(app)
    with app.app.state.store.db.transaction() as con:
        con.execute("UPDATE sessions SET mode='live'")
    assert app.post("/sandbox/act-as", json={"member_id": "m1"}, headers=auth).status_code == 403


def test_per_ip_session_limit_allows_a_shared_campus_network():
    # QA F7 needs a per-IP cap, but many visitors share one campus IP: 5/day locked out the demo room.
    from src.gpa import config
    assert 20 <= config.SESSIONS_PER_IP_DAY <= 60
