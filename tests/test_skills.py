"""Skill routing (agent/skills.py).  Owner: B.  These run today — extend them."""
import pytest

from src.gpa.agent.skills import choose_skill, instructions
from src.gpa.agent.tool_registry import ToolRegistry, is_recall_only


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


@pytest.mark.parametrize("skill,only_tool", [
    ("audit-repo", "get_project_summary"),
    ("negotiate-deferral", "negotiate_deferral"),
    ("teammate-checkin", "propose_context_note"),
])
def test_skill_limits_available_tools(skill, only_tool):
    schemas, impls = ToolRegistry(None, None, {"text": ""}, skill).tools()
    names = {s["name"] for s in schemas}
    assert names == {"get_my_status", "get_my_context", only_tool}
    assert set(impls) == names


@pytest.mark.parametrize("text,recall", [
    ("Can you remember that for our report?", True),
    ("What did I tell you earlier?", True),
    ("I worked on the slides, please remember that", False),
    ("I worked on the slides, not code", False),
])
def test_recall_questions_detected(text, recall):
    assert is_recall_only(text) is recall
