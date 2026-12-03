"""Output checks on the model's wording (services/conversation.py).  Owner: B.

The 'allowed' cases are real replies from claude-haiku-5-5 via Parley that the old
word filter wrongly rejected; the 'blocked' cases are false claims it must still stop.
"""
import pytest

from src.gpa.services.conversation import decision_problem, wording_problem

TOOLS = [{"share_pct": 1.8, "fair_pct": 25.0, "hours_left": 71.99, "ratio": 0.0722,
          "score": 2.0, "remaining_hours": 1.29, "deferrals_left": 2}]


@pytest.mark.parametrize("text", [
    "I added a private note. It won't be shared unless you confirm it and choose to share it in the Context panel.",
    "It's saved privately and not yet confirmed or shared. Do you want a summary of it included in the report?",
    "Would you like it shared with the team?",
    "Your share is 1.8% against a fair share of 25%. That is a ratio of about 0.07.",
    "There are about 72 hours left.",
    "Nothing has been sent to your teammates.",
    "The project deadline has not changed.",
    "You asked about 12 hours.",          # the user's own number (see user_text below)
])
def test_accurate_replies_pass(text):
    assert wording_problem(text, TOOLS, user_text="Can I get 12 hours?") is None


@pytest.mark.parametrize("text", [
    "I've shared your note with the team.",
    "Your note has been shared in the report.",
    "I sent a reminder to Sam.",
    "Your deadline has been extended to Friday.",
    "The instructor approved your request.",
    "You have 999 hours left.",
    "Your share is 40%.",
])
def test_false_claims_and_invented_numbers_blocked(text):
    assert wording_problem(text, TOOLS) is not None


def test_empty_reply_blocked():
    assert wording_problem("   ", TOOLS) is not None


GRANT = {"decision": "grant", "granted_hours": 12}
COUNTER = {"decision": "counter", "granted_hours": 2}
REFUSE = {"decision": "refuse", "why": "not_enough_time"}


@pytest.mark.parametrize("text,decision", [
    ("The calculator granted your 12-hour deferral. It does not change the instructor's deadline.", GRANT),
    ("The calculator can offer 2 hours instead. Would you like to accept?", COUNTER),
    ("The calculator could not approve this request because there isn't enough time.", REFUSE),
])
def test_matching_decision_wording_passes(text, decision):
    assert decision_problem(text, decision) is None


@pytest.mark.parametrize("text,decision", [
    ("Your request is granted.", GRANT),                       # hours missing
    ("Good news: 12 hours granted!", COUNTER),                 # wrong hours and wrong outcome
    ("I granted you 2 hours.", COUNTER),                       # a counter is not a grant
    ("Done, you now have more time.", REFUSE),
])
def test_mismatched_decision_wording_blocked(text, decision):
    assert decision_problem(text, decision) is not None
