import pytest
from src.gpa.models import Member
from src.gpa.tools import outbox


def setup_function():
    outbox._reset()


def test_deliver_pending_raises():
    action = outbox.propose("nudge", "alice", "Hey Alice!")
    with pytest.raises(PermissionError):
        outbox.deliver(action.id)


def test_deliver_after_approve_works():
    action = outbox.propose("nudge", "alice", "Hey Alice!")
    outbox.approve(action.id, "supervisor")
    delivered = outbox.deliver(action.id)
    assert delivered.status == "delivered"


def test_report_delivery_raises_until_all_acknowledged():
    members = [
        Member(id="m1", name="Alice", emails=["alice@t.com"], acknowledged_report=False),
        Member(id="m2", name="Bob", emails=["bob@t.com"], acknowledged_report=False),
    ]
    action = outbox.propose("report", "team", "Here is the report.")
    outbox.approve(action.id, "supervisor")
    with pytest.raises(PermissionError):
        outbox.deliver(action.id, members=members)


def test_report_delivery_succeeds_when_all_acknowledged():
    members = [
        Member(id="m1", name="Alice", emails=["alice@t.com"], acknowledged_report=True),
        Member(id="m2", name="Bob", emails=["bob@t.com"], acknowledged_report=True),
    ]
    action = outbox.propose("report", "team", "Here is the report.")
    outbox.approve(action.id, "supervisor")
    delivered = outbox.deliver(action.id, members=members)
    assert delivered.status == "delivered"


def test_reject_sets_status():
    action = outbox.propose("nudge", "alice", "nudge text")
    outbox.reject(action.id)
    assert outbox.get_action(action.id).status == "rejected"
