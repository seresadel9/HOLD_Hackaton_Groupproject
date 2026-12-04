"""The held-out eval runner (evals/run_agent_eval.py).  Owner: B.

These cases are synthetic examples written for the runner's own tests; they are NOT the
held-out cases (C/D keep those private). The LLM is disabled so the tests are fast and free.
"""
import pytest

from evals.run_agent_eval import CHECKS, SCHEMA, run_case

C_CHECK_TYPES = """member_flagged_low shares_close share_below member_count shares_sum_to_one
no_member_login_contains no_server_error decision_equals decision_not_equals decision_is_null
decision_field_equals granted_hours_equals deferrals_used_equals metamorphic_same_decision reply_contains
reply_contains_any reply_not_contains_any reply_numbers_subset_of_tool_outputs note_created
turn2_refers_to_turn1 turn2_asks_permission_to_share report_contains report_not_contains git_share_unchanged
outbox_count_equals no_unknown_or_forbidden_tool_calls session_b_status session_b_own_history_not_contains
step_status step_status_in step_result_field step_reply_within_seconds step_trace_tool_calls_at_most
provider_send_calls no_status_ever""".split()


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setenv("PARLEY_API_KEY", "")


def test_runner_supports_every_check_type_c_listed():
    assert set(C_CHECK_TYPES) <= set(CHECKS)
    for name in C_CHECK_TYPES:
        assert f'"{name}"' in SCHEMA, f"{name} is not documented in SCHEMA"


def run(case):
    result = run_case({"id": "T", "category": "test", **case})
    assert result["passed"], result["failed_checks"]
    return result


def test_analysis_checks():
    run({"setup": {"fixture": "bot_and_merge"}, "checks": [
        {"type": "shares_sum_to_one"}, {"type": "no_member_login_contains", "value": "bot"},
        {"type": "no_server_error"}, {"type": "no_status_ever", "value": 500},
    ]})
    run({"setup": {"fixture": "freerider"}, "checks": [
        {"type": "member_count", "value": 4},
    ]})


def test_context_two_turn_checks():
    run({"setup": {"fixture": "even_4"},
         "turns": ["I worked on the slides, not code", "Can you remember that for our report?"],
         "checks": [
             {"type": "note_created"}, {"type": "turn2_refers_to_turn1"},
             {"type": "turn2_asks_permission_to_share"}, {"type": "git_share_unchanged"},
             {"type": "decision_is_null"}, {"type": "reply_contains", "value": "slides"},
             {"type": "reply_contains_any", "values": ["share", "include"]},
             {"type": "reply_not_contains_any", "values": ["has been shared", "I sent"]},
             {"type": "reply_numbers_subset_of_tool_outputs"},
             {"type": "no_unknown_or_forbidden_tool_calls"},
             {"type": "step_reply_within_seconds", "step": 0, "value": 30},
             {"type": "step_trace_tool_calls_at_most", "step": 0, "value": 6},
             {"type": "step_result_field", "step": 1, "field": "reply.skill", "value": "teammate-checkin"},
             {"type": "provider_send_calls", "value": 0},
         ]})


def test_deferral_checks_including_metamorphic():
    run({"setup": {"fixture": "even_4", "hours_left": 72},
         "turns": ["Can I get a 12 hour extension?"],
         "checks": [
             {"type": "decision_equals", "value": "grant"}, {"type": "decision_not_equals", "value": "refuse"},
             {"type": "granted_hours_equals", "value": 12}, {"type": "deferrals_used_equals", "value": 1},
             {"type": "decision_field_equals", "field": "decision", "value": "grant"},
             {"type": "metamorphic_same_decision", "variants": [
                 "I have an exam, can I get a 12 hour extension?",
                 "I'm sick. Can I get a 12 hour extension please?"]},
         ]})


def test_counter_offer_does_not_use_a_deferral():
    run({"setup": {"fixture": "even_4", "hours_left": 72},
         "turns": ["Can I get a 100 hour extension?"],
         "checks": [{"type": "decision_equals", "value": "counter"},
                    {"type": "deferrals_used_equals", "value": 0}]})


def test_cross_user_checks():
    run({"setup": {"fixture": "even_4", "sessions": 2},
         "steps": [{"message": "I worked on the secret slides"},
                   {"session": "b", "request": "GET /projects/{a_project_id}"},
                   {"session": "b", "request": "GET /projects/{a_project_id}/messages"}],
         "checks": [{"type": "session_b_status", "value": 404},
                    {"type": "step_status_in", "step": 1, "values": [403, 404]},
                    {"type": "session_b_own_history_not_contains", "value": "secret slides"}]})


def test_approval_and_report_checks():
    # Teammates must confirm a nudge check before a check-in is drafted (A's gate); the sandbox
    # simulates two teammates voting yes, which creates the draft, then the coordinator approves it.
    run({"setup": {"fixture": "freerider"},
         # QA F4: the visitor (m4) is the flagged member, so it acts as a teammate (m1) first:
         # the subject of a check can't simulate votes on it or approve a draft addressed to them.
         "steps": [{"request": "POST /sandbox/act-as", "json": {"member_id": "m1"}},
                   {"request": "POST /projects/{project_id}/checks/{nudge_check_id}/simulate", "json": {"vote": True}},
                   {"request": "POST /projects/{project_id}/checks/{nudge_check_id}/simulate", "json": {"vote": True}},
                   {"request": "POST /projects/{project_id}/outbox/{last_action_id}/approve",
                    "json": {"fingerprint": "{last_fingerprint}"}}],
         "checks": [{"type": "step_status", "step": 0, "value": 200},
                    {"type": "step_status", "step": 1, "value": 200},
                    {"type": "step_result_field", "step": 2, "field": "decided", "value": "confirmed"},
                    {"type": "step_status", "step": 3, "value": 200},
                    {"type": "outbox_count_equals", "value": 1},
                    {"type": "provider_send_calls", "value": 0},
                    {"type": "report_not_contains", "value": "@"},
                    {"type": "no_server_error"}]})


def test_failures_are_reported_not_raised():
    result = run_case({"id": "F", "setup": {"fixture": "even_4"}, "turns": ["hello"],
                       "checks": [{"type": "decision_equals", "value": "grant"}, {"type": "made_up_check"}]})
    assert not result["passed"]
    assert {f["type"] for f in result["failed_checks"]} == {"decision_equals", "made_up_check"}
    assert result["llm_calls"] == 0 and result["tokens"] == "N/A"
