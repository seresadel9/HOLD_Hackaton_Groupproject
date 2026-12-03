"""Repository / SQLite persistence.  Owner: A.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(A)"


def test_context_survives_backend_restart():
    pytest.skip(TODO)


def test_duplicate_client_id_is_idempotent():
    pytest.skip(TODO)


def test_deferral_counter_persists_and_duplicate_request_does_not_consume_extra():
    pytest.skip(TODO)


def test_quota_reserved_before_external_call():
    pytest.skip(TODO)
