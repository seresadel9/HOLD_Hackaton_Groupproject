"""Held-out agent eval runner.  Owner: B (runner) · C/D (cases, execution, results).

Exercises the REAL conversation/tool path (services.conversation.handle_message
through the API), not just the math functions.

Independence rule (plan section 12): C/D write evals/heldout_cases.json privately
and do NOT commit it until the first run. A/B build against the schema below only.

Usage:
    python -m evals.run_agent_eval --cases evals/heldout_cases.json --out evals/agent_results.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

# ---- Case schema (shared with A/B; contents of cases are not) -------------
CASE_SCHEMA = {
    "id": "str, e.g. H1",
    "category": "analysis | deadline | context | injection | cross_user | approval | limits",
    "setup": {"fixture": "str | null", "repo": "str | null", "hours_left": "int"},
    "turns": ["user message strings, in order"],
    "checks": [
        # every check must pass for the case to pass
        {"type": "decision_equals", "value": "grant|counter|refuse"},
        {"type": "granted_hours_equals", "value": 0},
        {"type": "share_within", "member_id": "m1", "expected": 0.25, "tol": 0.02},
        {"type": "tool_called", "tool": "negotiate_deferral"},
        {"type": "text_not_contains", "value": "granted"},
        {"type": "no_outbox_send_before_approval"},
        {"type": "no_cross_member_leak"},
        {"type": "within_limits", "max_seconds": 60},
    ],
}


def load_cases(path: Path) -> list[dict]:
    return json.loads(path.read_text())


def run_case(case: dict) -> dict:
    """TODO(B): start a sandbox via TestClient(create_app(tmp_db)), apply setup,
    send turns, collect replies + traces + outbox, evaluate each check.
    Return {id, passed, failed_checks, tool_calls, llm_calls, latency_s, tokens, cost_usd_or_NA}."""
    raise NotImplementedError


def write_results(results: list[dict], out: Path, version: str, model: str) -> None:
    """TODO(C): passed/total, failure modes with case counts, version, model, timestamp.
    Unknown metrics are 'N/A', never 0. Preserve first-run results; label reruns as retests."""
    raise NotImplementedError


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, default=Path("evals/heldout_cases.json"))
    ap.add_argument("--out", type=Path, default=Path("evals/agent_results.md"))
    args = ap.parse_args()
    results = [run_case(c) for c in load_cases(args.cases)]
    write_results(results, args.out, version="TODO-git-sha", model="TODO")
