"""Outbox approval gate (services/delivery.py).  Owner: C.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(C)"


def test_no_send_before_approval():
    pytest.skip(TODO)


def test_edited_body_invalidates_fingerprint():
    pytest.skip(TODO)


def test_sandbox_approval_is_simulated_never_delivered():
    pytest.skip(TODO)


def test_duplicate_approve_does_not_send_twice():
    pytest.skip(TODO)


def test_uncertain_send_is_not_auto_retried():
    pytest.skip(TODO)
