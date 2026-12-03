from __future__ import annotations
import uuid
from typing import Literal
from pydantic import BaseModel
from src.gpa.models import Member


class Action(BaseModel):
    id: str
    kind: Literal["nudge", "report", "checkin"]
    recipient: str
    body: str
    status: Literal["pending", "approved", "delivered", "rejected"]
    approved_by: str | None = None


_actions: dict[str, Action] = {}


def _reset():
    _actions.clear()


def propose(kind: Literal["nudge", "report", "checkin"], recipient: str, body: str) -> Action:
    action = Action(
        id=str(uuid.uuid4()),
        kind=kind,
        recipient=recipient,
        body=body,
        status="pending",
        approved_by=None,
    )
    _actions[action.id] = action
    return action


def reject(action_id: str) -> Action:
    action = _actions[action_id]
    _actions[action_id] = action.model_copy(update={"status": "rejected"})
    return _actions[action_id]


def approve(action_id: str, approver: str) -> Action:
    action = _actions[action_id]
    _actions[action_id] = action.model_copy(update={"status": "approved", "approved_by": approver})
    return _actions[action_id]


def deliver(action_id: str, members: list[Member] | None = None) -> Action:
    action = _actions[action_id]
    if action.status != "approved":
        raise PermissionError(f"Action {action_id} is not approved (status: {action.status})")
    if action.kind == "report":
        if members:
            unacked = [m.name for m in members if not m.acknowledged_report]
            if unacked:
                raise PermissionError(f"Report not acknowledged by: {', '.join(unacked)}")
    _actions[action_id] = action.model_copy(update={"status": "delivered"})
    return _actions[action_id]


def get_action(action_id: str) -> Action | None:
    return _actions.get(action_id)


def list_actions() -> list[Action]:
    return list(_actions.values())
