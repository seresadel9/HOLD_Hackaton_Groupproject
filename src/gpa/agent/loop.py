from __future__ import annotations
import json
import time
from dataclasses import dataclass, field
from src.gpa import config
from src.gpa.agent.llm import LLMClient, BudgetExceeded


@dataclass
class AgentResult:
    text: str
    trace: list[dict] = field(default_factory=list)
    steps: int = 0
    error: str | None = None


def _truncate(s: str, max_chars: int) -> str:
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + f"... [truncated, {len(s) - max_chars} chars omitted]"


def _final_text(resp) -> str:
    for block in resp.content:
        if hasattr(block, "text"):
            return block.text
    return ""


def run_agent(
    system: str,
    user_content: str | list,
    tools: list[dict],
    tool_impls: dict,
    llm: LLMClient | None = None,
    max_steps: int = config.MAX_AGENT_STEPS,
    history: list[dict] | None = None,
    deadline: float | None = None,
) -> AgentResult:
    if llm is None:
        llm = LLMClient()

    messages = list(history or []) + [{"role": "user", "content": user_content}]

    trace: list[dict] = []
    tool_calls = 0

    try:
        for step in range(max_steps):
            if deadline is not None and time.monotonic() >= deadline:
                return AgentResult(text="Turn time limit reached.", trace=trace, error="timeout")
            resp = llm.create(system=system, tools=tools, messages=messages)
            messages.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason != "tool_use":
                return AgentResult(text=_final_text(resp), trace=trace, steps=step + 1)

            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                tool_calls += 1
                if tool_calls > config.MAX_AGENT_STEPS or (
                    deadline is not None and time.monotonic() >= deadline
                ):
                    return AgentResult(text="Tool budget reached.", trace=trace, error="tool_limit")
                tool_name = block.name
                tool_input = block.input

                if tool_name not in tool_impls:
                    out = {"error": f"Unknown tool: {tool_name}"}
                else:
                    try:
                        out = tool_impls[tool_name](**tool_input)
                    except Exception as e:
                        out = {"error": str(e)}

                out_str = _truncate(json.dumps(out), config.TOOL_RESULT_MAX_CHARS)
                trace.append({"tool": tool_name, "input": tool_input, "output": out_str})
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": out_str,
                })

            messages.append({"role": "user", "content": results})

        return AgentResult(
            text="Stopped: step limit reached.",
            trace=trace,
            steps=max_steps,
        )

    except BudgetExceeded as e:
        return AgentResult(text=str(e), trace=trace, steps=len(trace), error=str(e))
    except Exception as e:
        return AgentResult(text=f"Agent error: {e}", trace=trace, steps=len(trace), error=str(e))
