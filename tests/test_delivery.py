"""Outbox approval gate (services/delivery.py).  Owner: C (Mia).

Service-level tests: real SQLite (temp file), no HTTP, no LLM, no network.
Provider send functions are monkeypatched so a real email/WhatsApp can never go out.
Maps to HACKATHON_BUILD_PLAN.md section 9 and held-out category "approval".
"""
import time

import pytest

from src.gpa.services import delivery
from src.gpa.services.analysis import initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError


# ---------------------------------------------------------------- fixtures
@pytest.fixture
def store(tmp_path):
    return Repository(Database(str(tmp_path / "t.sqlite3")))


def new_session(store, mode="sandbox", role="coordinator", ip="127.0.0.1"):
    project = initial_project()
    _, ctx = store.create_session(project, project["members"][-1]["id"], ip, mode=mode, role=role)
    return ctx, project["members"][0]["id"]


def enroll_email(store, ctx, member_id, address="teammate@example.com"):
    with store.db.transaction() as con:
        con.execute("INSERT INTO bindings(channel,address,project_id,member_id,session_hash,last_inbound) "
                    "VALUES ('email',?,?,?,?,?)", (address, ctx.project_id, member_id, ctx.session_hash, time.time()))
    return address


@pytest.fixture
def sends(monkeypatch):
    """Record every provider call. Default: provider accepts."""
    calls = []

    def fake_send(address, body):
        calls.append((address, body))
        return f"provider-{len(calls)}"

    import src.gpa.channels.email as email_channel
    import src.gpa.channels.whatsapp as wa_channel
    monkeypatch.setattr(email_channel, "send", fake_send)
    monkeypatch.setattr(wa_channel, "send", fake_send)
    return calls


@pytest.fixture
def live(store, monkeypatch, sends):
    monkeypatch.setenv("ENABLE_REAL_SENDS", "true")
    ctx, member = new_session(store, mode="live")
    enroll_email(store, ctx, member)
    return ctx, member


# ---------------------------------------------------------------- plan §9 checks
def test_no_send_before_approval(store, sends):
    ctx, member = new_session(store)
    action = delivery.propose(store, ctx, member, "Please share your blockers.")
    assert action["status"] == "pending"
    assert action["provider_id"] is None
    assert sends == []


def test_edited_body_invalidates_fingerprint(store, sends):
    ctx, member = new_session(store)
    action = delivery.propose(store, ctx, member, "Original text")
    edited = delivery.edit(store, ctx, action["id"], "Edited text")
    assert edited["fingerprint"] != action["fingerprint"]
    with pytest.raises(ServiceError) as err:
        delivery.approve(store, ctx, action["id"], action["fingerprint"])
    assert err.value.status == 409
    assert delivery.approve(store, ctx, action["id"], edited["fingerprint"])["status"] == "simulated"


def test_sandbox_approval_is_simulated_never_delivered(store, sends, monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_SENDS", "true")      # even with real sends switched on...
    ctx, member = new_session(store)                      # ...a sandbox session
    action = delivery.propose(store, ctx, member, "hello", channel="email")  # ...asking for email
    assert action["channel"] == "mock"                    # is forced onto the mock channel
    result = delivery.approve(store, ctx, action["id"], action["fingerprint"])
    assert result["status"] == "simulated"
    assert result["status"] != "delivered"
    assert sends == []


def test_duplicate_approve_does_not_send_twice(store, live, sends):
    ctx, member = live
    action = delivery.propose(store, ctx, member, "Approved reply", channel="email")
    first = delivery.approve(store, ctx, action["id"], action["fingerprint"])
    second = delivery.approve(store, ctx, action["id"], action["fingerprint"])
    assert first["status"] == "provider_accepted"
    assert second["status"] == "provider_accepted"
    assert len(sends) == 1


def test_uncertain_send_is_not_auto_retried(store, live, monkeypatch):
    ctx, member = live
    calls = []

    def flaky(address, body):
        calls.append(address)
        raise TimeoutError("provider timed out")

    import src.gpa.channels.email as email_channel
    monkeypatch.setattr(email_channel, "send", flaky)
    action = delivery.propose(store, ctx, member, "Reply", channel="email")
    assert delivery.approve(store, ctx, action["id"], action["fingerprint"])["status"] == "uncertain"
    assert delivery.approve(store, ctx, action["id"], action["fingerprint"])["status"] == "uncertain"
    assert len(calls) == 1


# ---------------------------------------------------------------- extra gate checks
def test_member_cannot_approve_or_edit(store, sends):
    coord, member = new_session(store)
    action = delivery.propose(store, coord, member, "hi")
    member_ctx = coord.model_copy(update={"role": "member"})
    for call in (lambda: delivery.approve(store, member_ctx, action["id"], action["fingerprint"]),
                 lambda: delivery.edit(store, member_ctx, action["id"], "changed")):
        with pytest.raises(ServiceError) as err:
            call()
        assert err.value.status == 403


def test_real_send_requires_operator_switch(store, sends, monkeypatch):
    monkeypatch.delenv("ENABLE_REAL_SENDS", raising=False)
    ctx, member = new_session(store, mode="live")
    enroll_email(store, ctx, member)
    action = delivery.propose(store, ctx, member, "hi", channel="email")
    with pytest.raises(ServiceError) as err:
        delivery.approve(store, ctx, action["id"], action["fingerprint"])
    assert err.value.status == 403
    assert sends == []


def test_live_send_requires_enrolled_recipient(store, live):
    ctx, _ = live
    other = initial_project()["members"][1]["id"]          # not enrolled
    with pytest.raises(ServiceError) as err:
        delivery.propose(store, ctx, other, "hi", channel="email")
    assert err.value.status == 403


def test_unknown_recipient_rejected(store, sends):
    ctx, _ = new_session(store)
    with pytest.raises(ServiceError) as err:
        delivery.propose(store, ctx, "not-a-member", "hi")
    assert err.value.status == 404


def test_reject_only_pending(store, sends):
    ctx, member = new_session(store)
    action = delivery.propose(store, ctx, member, "hi")
    delivery.approve(store, ctx, action["id"], action["fingerprint"])
    with pytest.raises(ServiceError):
        delivery.reject(store, ctx, action["id"])


def test_other_project_cannot_approve_or_list(store, sends):
    a, member = new_session(store, ip="10.0.0.1")
    b, _ = new_session(store, ip="10.0.0.2")
    action = delivery.propose(store, a, member, "private to A")
    assert all(x["id"] != action["id"] for x in delivery.actions(store, b))
    with pytest.raises(ServiceError) as err:
        delivery.approve(store, b, action["id"], action["fingerprint"])
    assert err.value.status == 404


def test_source_id_dedupe_is_scoped_to_project(store, sends):
    """FINDING (Mia, Phase 2): propose() looked up source_id across ALL projects, so a
    reused id like 'peercheck:1:m1' in another sandbox returned that sandbox's action."""
    a, member = new_session(store, ip="10.0.0.1")
    b, _ = new_session(store, ip="10.0.0.2")
    first = delivery.propose(store, a, member, "A's private draft", source_id="peercheck:1:m1")
    again = delivery.propose(store, a, member, "A's private draft", source_id="peercheck:1:m1")
    other = delivery.propose(store, b, member, "B's draft", source_id="peercheck:1:m1")
    assert again["id"] == first["id"]                 # idempotent inside one project
    assert other["project_id"] == b.project_id        # never another project's action
    assert other["body"] == "B's draft"
