"""DEMO_EMAIL_TO: approved sandbox drafts are emailed to ONE fixed demo inbox.  Owner: C (Mia).

Safety: off unless the operator sets DEMO_EMAIL_TO; the recipient is never the teammate or a
user-supplied address; still requires coordinator approval + fingerprint; capped per session/day.
"""
import pytest

import src.gpa.channels.email as email_channel
from src.gpa.services import delivery
from src.gpa.services.analysis import initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError

DEMO = "demo-inbox@example.com"


@pytest.fixture
def store(tmp_path):
    return Repository(Database(str(tmp_path / "t.sqlite3")))


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(email_channel, "send", lambda to, body: calls.append((to, body)) or f"msg-{len(calls)}")
    return calls


def session(store, ip="10.0.0.1"):
    project = initial_project()
    _, ctx = store.create_session(project, project["members"][-1]["id"], ip)
    return ctx, project["members"][0]["id"]


def test_off_by_default_nothing_sent(store, sent, monkeypatch):
    monkeypatch.delenv("DEMO_EMAIL_TO", raising=False)
    ctx, m = session(store)
    a = delivery.propose(store, ctx, m, "hi")
    assert delivery.approve(store, ctx, a["id"], a["fingerprint"])["status"] == "simulated"
    assert sent == []


def test_approved_draft_goes_only_to_demo_inbox(store, sent, monkeypatch):
    monkeypatch.setenv("DEMO_EMAIL_TO", DEMO)
    ctx, m = session(store)
    a = delivery.propose(store, ctx, m, "Please share your slides.")
    assert sent == []                                   # nothing before approval
    r = delivery.approve(store, ctx, a["id"], a["fingerprint"])
    assert r["status"] == "provider_accepted"
    assert [to for to, _ in sent] == [DEMO]             # never the teammate's address
    assert "Please share your slides." in sent[0][1] and "[FairShare demo]" in sent[0][1]
    delivery.approve(store, ctx, a["id"], a["fingerprint"])   # double approve
    assert len(sent) == 1


def test_still_needs_coordinator_and_current_fingerprint(store, sent, monkeypatch):
    monkeypatch.setenv("DEMO_EMAIL_TO", DEMO)
    ctx, m = session(store)
    a = delivery.propose(store, ctx, m, "original")
    edited = delivery.edit(store, ctx, a["id"], "edited")
    with pytest.raises(ServiceError):
        delivery.approve(store, ctx, a["id"], a["fingerprint"])        # stale fingerprint
    with pytest.raises(ServiceError):
        delivery.approve(store, ctx.model_copy(update={"role": "member"}), a["id"], edited["fingerprint"])
    assert sent == []
    delivery.approve(store, ctx, a["id"], edited["fingerprint"])
    assert "edited" in sent[0][1]                       # the approved (edited) text is what's sent


def test_per_session_cap(store, sent, monkeypatch):
    monkeypatch.setenv("DEMO_EMAIL_TO", DEMO)
    ctx, m = session(store)
    results = []
    for i in range(delivery.DEMO_EMAIL_PER_SESSION + 2):
        a = delivery.propose(store, ctx, m, f"msg {i}")
        results.append(delivery.approve(store, ctx, a["id"], a["fingerprint"]))
    assert len(sent) == delivery.DEMO_EMAIL_PER_SESSION
    assert results[-1]["status"] == "simulated" and "limit" in results[-1]["detail"]


def test_send_failure_is_recorded_not_retried(store, monkeypatch):
    monkeypatch.setenv("DEMO_EMAIL_TO", DEMO)
    calls = []

    def boom(to, body):
        calls.append(to)
        raise TimeoutError("smtp timeout")
    monkeypatch.setattr(email_channel, "send", boom)
    ctx, m = session(store)
    a = delivery.propose(store, ctx, m, "x")
    assert delivery.approve(store, ctx, a["id"], a["fingerprint"])["status"] == "uncertain"
    assert delivery.approve(store, ctx, a["id"], a["fingerprint"])["status"] == "uncertain"
    assert len(calls) == 1
