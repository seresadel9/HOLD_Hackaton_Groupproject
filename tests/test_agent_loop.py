import pytest
from src.gpa.agent.loop import run_agent
from src.gpa import config


class _TextOnlyLLM:
    class _Resp:
        stop_reason = "end_turn"
        class _Block:
            type = "text"
            text = "Done."
        content = [_Block()]
    def create(self, system, messages, tools=None, max_tokens=1024):
        return self._Resp()


class _AlwaysToolCallLLM:
    def __init__(self, tool_name="noop"):
        self.tool_name = tool_name

    class _Resp:
        stop_reason = "tool_use"
        def __init__(self, name):
            class B:
                type = "tool_use"
                id = "tid_" + name
                input = {}
            B.name = name
            self.content = [B()]

    class _TextResp:
        stop_reason = "end_turn"
        class B:
            type = "text"
            text = "Done."
        content = [B()]

    def create(self, system, messages, tools=None, max_tokens=1024):
        return self._Resp(self.tool_name)


def test_text_only_response():
    result = run_agent("sys", "user", tools=[], tool_impls={}, llm=_TextOnlyLLM())
    assert result.text == "Done."
    assert result.steps == 1


def test_stops_at_max_steps():
    result = run_agent("sys", "user", tools=[], tool_impls={"noop": lambda: {}},
                       llm=_AlwaysToolCallLLM("noop"), max_steps=3)
    assert result.steps == 3
    assert "step limit" in result.text.lower()


def test_unknown_tool_returns_error_not_crash():
    result = run_agent("sys", "user", tools=[], tool_impls={},
                       llm=_AlwaysToolCallLLM("unknown_tool"), max_steps=2)
    assert result is not None
    assert any("unknown_tool" in t["tool"] for t in result.trace)
    assert any("error" in t["output"].lower() for t in result.trace)


def test_tool_exception_returns_error():
    def bad_tool():
        raise ValueError("tool exploded")
    result = run_agent("sys", "user", tools=[], tool_impls={"noop": bad_tool},
                       llm=_AlwaysToolCallLLM("noop"), max_steps=2)
    assert any("tool exploded" in t["output"] for t in result.trace)


def test_long_result_truncated():
    def big_tool():
        return {"data": "x" * 100000}
    result = run_agent("sys", "user", tools=[], tool_impls={"noop": big_tool},
                       llm=_AlwaysToolCallLLM("noop"), max_steps=2)
    for t in result.trace:
        assert len(t["output"]) <= config.TOOL_RESULT_MAX_CHARS + 100  # small overhead for truncation msg
