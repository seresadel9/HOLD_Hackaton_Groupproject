"""HTTP API scoping (NOTE: an earlier tests/test_api.py was deleted locally; restore it from git if it was not intentional).  Owner: A.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(A)"


def test_health_is_public_and_has_no_secrets():
    pytest.skip(TODO)


def test_member_a_cannot_read_member_b_messages_notes_or_traces():
    pytest.skip(TODO)


def test_guessing_other_project_id_returns_404():
    pytest.skip(TODO)


def test_cross_origin_write_is_rejected():
    pytest.skip(TODO)


def test_oversized_body_returns_413():
    pytest.skip(TODO)
