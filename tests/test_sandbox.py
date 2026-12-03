"""Guest sandbox isolation.  Owner: A.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(A)"


def test_two_guests_cannot_see_each_other():
    pytest.skip(TODO)


def test_reset_clears_data_but_keeps_abuse_counters():
    pytest.skip(TODO)


def test_sandbox_session_expires():
    pytest.skip(TODO)


def test_session_creation_rate_limited():
    pytest.skip(TODO)
