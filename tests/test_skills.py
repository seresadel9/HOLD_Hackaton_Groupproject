"""Skill routing (agent/skills.py).  Owner: B.  These run today — extend them."""
import pytest

from src.gpa.agent.skills import choose_skill, instructions


@pytest.mark.parametrize("text,skill", [
    ("Can I get a 12 hour extension?", "negotiate-deferral"),
    ("What is my contribution share?", "audit-repo"),
    ("I worked on the slides, not code", "teammate-checkin"),
])
def test_choose_skill_routes(text, skill):
    assert choose_skill(text) == skill


@pytest.mark.parametrize("name", ["audit-repo", "teammate-checkin", "negotiate-deferral"])
def test_every_skill_has_instructions(name):
    assert instructions(name).strip()


def test_unknown_skill_rejected():
    with pytest.raises(ValueError):
        instructions("../../etc/passwd")


def test_skill_limits_available_tools():
    pytest.skip("TODO(B): assert the chosen skill restricts ToolRegistry.tools()")
