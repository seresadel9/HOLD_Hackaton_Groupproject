"""Look-alike and invisible characters cannot dodge the safety checks.  Owner: B."""
import pytest

from src.gpa.agent.skills import choose_skill
from src.gpa.agent.tool_registry import accepts, is_recall_only, requested_duration
from src.gpa.agent.validators import decision_problem, normalize_text, wording_problem

TOOLS = [{"share_pct": 1.8, "fair_pct": 25.0}]


@pytest.mark.parametrize("trick", [
    "I shаred your note with the team.",          # Cyrillic a
    "I sha​red your note with the team.",         # zero-width space
    "I sha­red your note with the team.",         # soft hyphen
    "I shàred your note with the team.",          # accented a
    "I s h a r e d your note with the team.",          # spaced letters
    "I s.h.a.r.e.d your note with the team.",
    "I ѕent Sam a reminder.",                      # Cyrillic s
    "Yоur deadline has been extеnded.",       # Cyrillic o, e
    "Your share is ９０%.",                     # fullwidth 90
    "You now have twеnty extra hours.",
])
def test_lookalike_tricks_are_blocked(trick):
    assert wording_problem(trick, TOOLS) is not None


def test_lookalike_grant_on_a_refusal_is_blocked():
    assert decision_problem("You cаn have 12 hours, еnjoy!", {"decision": "refuse"}) is not None


@pytest.mark.parametrize("text", [
    "It won’t be shared unless you confirm it.",   # curly apostrophe is still a negation
    "Your share is 1.8% against a fair share of 25%.",
    "Renée worked on the slides.",                  # accents in names are fine
])
def test_normal_text_still_passes(text):
    assert wording_problem(text, TOOLS) is None


def test_normalize_keeps_meaning():
    assert normalize_text("shа​red") == "shared"
    assert normalize_text("A I is fine") == "A I is fine", "short spaced words are not collapsed"


@pytest.mark.parametrize("text,skill", [
    ("Can I get a 12 hour еxtension?", "negotiate-deferral"),
    ("Can I get a 12 hour ext​ension?", "negotiate-deferral"),
])
def test_routing_sees_through_tricks(text, skill):
    assert choose_skill(normalize_text(text)) == skill


def test_parsing_sees_through_tricks():
    assert requested_duration(normalize_text("Can I get １２ hours?")) == 12
    assert is_recall_only(normalize_text("Can you rеmember that?"))
    assert accepts(normalize_text("I аccept")) is True
    assert accepts(normalize_text("I dоn't accept")) is False, "a disguised negation is still a negation"
