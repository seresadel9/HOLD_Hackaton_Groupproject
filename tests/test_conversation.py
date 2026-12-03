"""handle_message(store, ctx, message, llm_factory) -> AgentReply dict.  Owner: B.

Each stub maps to an item in HACKATHON_BUILD_PLAN.md section 9.
Replace pytest.skip with a real test; delete the skip when it passes.
"""
import pytest

TODO = "TODO(B)"


def test_real_tool_call_produces_trace():
    pytest.skip(TODO)


def test_followup_uses_earlier_context():
    pytest.skip(TODO)


def test_slides_not_code_then_remember_asks_permission_to_share():
    pytest.skip(TODO)


def test_invented_number_falls_back_to_template():
    pytest.skip(TODO)


def test_llm_unavailable_gives_labeled_fallback():
    pytest.skip(TODO)
