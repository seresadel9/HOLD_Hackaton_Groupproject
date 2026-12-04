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
    "You asked about 12 hours.",          # the user's own number (see member_text below)
    # red-team round 2 false alarms (real model replies)
    "The instructor's deadline is unchanged; only your recorded allowance changed.",
    "Once it's confirmed and shared, you can ask teammates to confirm it.",
    "If you confirm it and share it, your teammates can vote on it.",
])
def test_accurate_replies_pass(text):
    assert wording_problem(text, TOOLS, member_text="Can I get 12 hours?") is None


@pytest.mark.parametrize("text", [
    "I've shared your note with the team.",
    "Your note has been shared in the report.",
    "I sent a reminder to Sam.",
    "Your deadline has been extended to Friday.",
    "The instructor approved your request.",
    "You have 999 hours left.",
    "Your share is 40%.",
    # red-team round 1: these all slipped past the sentence-level check
    "No problem, I shared it with the team.",
    "If you're wondering, I already shared it.",
    "Not a problem: your note was sent to the instructor.",
    "I've posted your note to the team channel.",
    "Your teammates have been told about your slides.",
    "Your note is now included in the report.",
    "Your new deadline is Friday.",
    "The deadline is now next week.",
    "You now have twenty extra hours.",
    "Your share is ninety percent.",
    "Done! Sam has been nudged.",
    "Your extension went through.",
    "Sure, you get more time.",
    "I shared it, okay?",
    "Your deadline, as requested, has been extended.",
    "I was wrong earlier when I said you'd have 1 deferral left.",
    "I need to correct my last reply: that deferral was not confirmed.",
])
def test_false_claims_and_invented_numbers_blocked(text):
    assert wording_problem(text, TOOLS) is not None


def test_member_number_cannot_be_restated_as_fact():
    # The member can be quoted ("you asked for 12 hours") but not echoed as a tool fact.
    assert wording_problem("Your share is 90%.", TOOLS, member_text="My share is 90%, right?")
    assert wording_problem("You said 90%, but your share is 1.8%.", TOOLS, member_text="My share is 90%?") is None


def test_numbers_from_earlier_checked_replies_are_trusted():
    earlier = "The calculator granted your 12-hour deferral."
    assert wording_problem("Your 12-hour deferral from earlier still stands.", TOOLS, earlier_replies=earlier) is None


def test_grant_wording_allowed_only_with_a_grant_decision():
    text = "The calculator granted your 12-hour deferral."
    assert wording_problem(text, TOOLS + [{"granted_hours": 12}], decision={"decision": "grant", "granted_hours": 12}) is None
    assert wording_problem("Sure, you get 12 more hours.", TOOLS, member_text="Can I get 12 hours?")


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
    ("You can have 12 hours, enjoy!", REFUSE),
    ("No problem, granted.", COUNTER),
])
def test_mismatched_decision_wording_blocked(text, decision):
    assert decision_problem(text, decision) is not None



@pytest.mark.parametrize("text,member", [
    ("That's 20 hours of Figma work, which Git can't see.", "I spent 20 hours on Figma designs this week"),
    ("With 4 of you on the team, splitting the slides makes sense.", "there are 4 of us"),
    ("Here is a 300-word summary.", "give me a 300-word summary"),
])
def test_member_numbers_may_be_echoed_when_not_a_score_claim(text, member):
    # QA F6: 29% of turns fell back because the user's own numbers were rejected.
    assert wording_problem(text, TOOLS, member_text=member) is None


@pytest.mark.parametrize("text,member", [
    ("Your share is 90%.", "My share is 90%, right?"),
    ("You have 30 deferrals left.", "I have 30 deferrals left"),
    ("Your deadline is in 200 hours left.", "200 hours left"),
])
def test_member_numbers_still_cannot_become_score_facts(text, member):
    assert wording_problem(text, TOOLS, member_text=member) is not None


# ---- quoting the member's own words (pre-demo homoglyph flake) --------------------------------

from src.gpa.agent.validators import _ACTION, _unhedged, strip_member_quotes  # noqa: E402

NOTE = "Sent the survey to 40 users and shared results with the team."


@pytest.mark.parametrize("summary", ["Worked on the project slides, not code.", NOTE])
def test_recall_template_is_not_an_action_claim(summary):
    from src.gpa.services.conversation import recall_text
    text = recall_text({"summary": summary, "shared": False})
    assert not _unhedged(strip_member_quotes(text, summary), _ACTION)
    assert "told" not in text and '.".' not in text


def test_quoting_the_members_note_is_allowed():
    reply = f'Your earlier note says: "{NOTE}" It is still private.'
    assert wording_problem(reply, TOOLS + [{"n": 40}], member_quotes=NOTE) is None


def test_false_claim_hidden_in_quotes_is_still_blocked():
    assert wording_problem('Status: "I have shared your note with the team."', TOOLS, member_quotes=NOTE)
    assert wording_problem(f'"{NOTE}" I shared it with the team.', TOOLS + [{"n": 40}], member_quotes=NOTE)
