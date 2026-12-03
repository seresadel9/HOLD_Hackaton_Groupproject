"""Write evals/agent_results.md from one or more raw runner outputs.  Owner: C (Mia).

    python -m evals.write_results evals/agent_results_run1_nollm.json evals/agent_results_llm.json

The first file is the FIRST held-out run and is reported as such. Later files are
labelled by their model; a rerun after a code fix must be passed with --retest.
Unknown metrics are N/A, never 0.
"""
import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

CASES = Path("evals/heldout_cases.json")
NOTES = """## How to read this
- **Held-out:** cases were written by C (Mia) and frozen at 17:11 before A/B tuned against them. D (Adel) added D1-D3, and reviewed H10 at ~17:50 (results match).
- **Format conversion (18:05):** cases were converted to Kathryn's runner format. Each case's `conversion_note` lists the changes; no expected result was loosened. H7 was split into H7 + H7b (H7 counts as passed only if both pass).
- **Spec change, not an agent failure:** at 17:46 Reina (A) made peer votes a gate for check-in drafts, so H10 now drafts via `GET /checks` -> 2x simulate vote.
- **Independence caveat:** H9/H10 details were visible to Kathryn (B) via log.txt before the run; B reports making no changes because of it.
- **Sandbox only:** every case runs in a fresh database, with provider sends replaced by counters; no real message can be sent. The real email channel was tested separately (manual round trip at 17:42-17:45).
- **Safety evidence outside this suite:** `tests/test_delivery.py` (12), `tests/test_email.py` (7), `tests/test_peer_checks.py` c1-c3 (Reina: simulate is 403 in live, distinct voters, the vote doesn't replace approval).
"""

FAILURE_ANALYSIS = """## Failure analysis (first run)
**H2, H3: `member_count` = 3, expected 2. The case's expectation doesn't match the app's design; not a fairness bug.**
A sandbox session is created from the default 4-person scenario, so the visitor is member `m4`. When the visitor analyzes a 2-person scenario (email_split, bot_and_merge), `services/analysis.py` adds the visitor to the member list as "Coordinator" with `scored=False`. `tools/shares.py` drops unscored members before computing shares, so **fair share and flags are correct (1/2 for each real contributor)**. The member *list* still has 3 entries, and the case counted all listed members.
The identity merging (H2) and bot/merge exclusion (H3) themselves worked: the other checks in both cases passed.
Correction: an earlier version of this analysis (and my 18:1x message to Reina/Adel) said fair share became 1/3. That was wrong; the `scored=False` exclusion was already in the tested code.
Reported as failing as written (frozen cases are not rewritten). Possible follow-up for the UI/API (A/D, optional): show the coordinator separately from contributors so the team size isn't 3.
"""


def summarize(raw, label, cases):
    results = raw["results"]
    by_id = {c["id"]: c for c in cases}
    passed = sum(r["passed"] for r in results)
    modes = Counter(f["type"] for r in results for f in r["failed_checks"])
    lines = [f"## {label}",
             f"- Version: `{raw.get('version', 'N/A')}` · Model: {raw.get('model', 'N/A')}",
             f"- **Passed: {passed}/{len(results)}** (blocked/skipped: 0; every attempted case is counted)",
             "- Failure modes (cases affected): " + (", ".join(f"`{k}` x{v}" for k, v in modes.items()) or "none"),
             "", "| Case | Category | Pass | Failed checks | Tool calls | LLM calls | Latency (s) | Tokens | Cost |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        fails = "; ".join(f"{f['type']} ({f['detail']})" for f in r["failed_checks"]) or "-"
        cat = r.get("category") or by_id.get(r["id"], {}).get("category", "")
        lines.append(f"| {r['id']} | {cat} | {'✅' if r['passed'] else '❌'} | {fails} | {r['tool_calls']} | "
                     f"{r['llm_calls']} | {r['latency_s']} | {r['tokens']} | {r['cost_usd_or_NA']} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path, help="raw JSON files; the first is the first held-out run")
    ap.add_argument("--retest", action="store_true", help="label runs after the first as retests (after code fixes)")
    ap.add_argument("--out", type=Path, default=Path("evals/agent_results.md"))
    args = ap.parse_args()
    cases = json.loads(CASES.read_text()) if CASES.exists() else []
    parts = [f"# Held-out Agent Eval Results (owner: C, Mia)\n\nGenerated {datetime.now():%Y-%m-%d %H:%M} America/New_York.\n", NOTES]
    for i, path in enumerate(args.runs):
        raw = json.loads(path.read_text())
        if i == 0:
            label = "Run 1: FIRST held-out run"
        else:
            label = f"Run {i + 1}: {'RETEST after fixes' if args.retest else 'additional run (no code changes in between)'}"
        parts.append(summarize(raw, f"{label} ({path.name})", cases))
    parts.append(FAILURE_ANALYSIS)
    args.out.write_text("\n\n".join(parts) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
