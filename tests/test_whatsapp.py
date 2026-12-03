"""Meta webhook.  Owner: C.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(C)"


def test_get_verify_challenge_checks_token():
    pytest.skip(TODO)


def test_post_with_bad_signature_rejected():
    pytest.skip(TODO)


def test_unknown_sender_rejected():
    pytest.skip(TODO)


def test_retried_provider_message_processed_once():
    pytest.skip(TODO)


def test_webhook_acks_before_llm_finishes():
    pytest.skip(TODO)
