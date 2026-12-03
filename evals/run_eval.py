"""Run contribution accuracy and negotiation evals. Write results to evals/results.md."""
from __future__ import annotations
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.gpa.models import Member, Project, RepoActivity
from src.gpa.tools.identities import merge_identities
from src.gpa.tools.scoring import score_commits
from src.gpa.tools.shares import compute_shares
from src.gpa.tools.negotiation import negotiate_deferral
from src.gpa import config

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "repos"
NOW = datetime(2024, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=14)
DEADLINE = NOW + timedelta(hours=72)

USABLE_RATE = config.WORKING_HOURS_PER_DAY / 24

FIXTURE_SPECS = {
    "even_4": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
            Member(id="m3", name="Carol", emails=["carol@uni.edu"], github_login="carol"),
            Member(id="m4", name="Dave", emails=["dave@uni.edu"], github_login="dave"),
        ],
        "expected_gold": {"m1": 25.0, "m2": 25.0, "m3": 25.0, "m4": 25.0},
        "expected_member_flags": {},
        "expected_no_flagged_low": True,
        "note": "Four equal contributors",
    },
    "freerider": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
            Member(id="m3", name="Carol", emails=["carol@uni.edu"], github_login="carol"),
            Member(id="m4", name="Dave", emails=["dave@uni.edu"], github_login="dave"),
        ],
        "expected_gold": {},
        "expected_member_flags": {"m4": {"flagged_low": True}},
        "note": "Dave does ~5% — should be flagged",
    },
    "late_surge": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {"m2": {"late_surge": True}},
        "note": "Bob late surge should be flagged",
    },
    "reformat_bomb": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
            Member(id="m3", name="Carol", emails=["carol@uni.edu"], github_login="carol"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_carol_low_or_zero": True,
        "note": "Carol reformat commit should score ~0",
    },
    "lockfile_dump": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_commit_flags": ["lockfile"],
        "note": "Bob lockfile should be ignored and flagged",
    },
    "comment_padding": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_commit_flags": ["comment_heavy"],
        "note": "Bob comments should trigger comment_heavy",
    },
    "duplicate_padding": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_commit_flags": ["duplicate_lines"],
        "note": "Bob repeated lines should trigger duplicate_lines",
    },
    "email_split": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu", "alice.personal@gmail.com"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_unassigned": 0,
        "note": "Alice two emails merged correctly",
    },
    "bot_and_merge": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {"m1": 50.0, "m2": 50.0},
        "expected_member_flags": {},
        "expected_commit_flags": ["bot", "merge"],
        "note": "Bot and merge commits ignored, shares ~50/50",
    },
    "two_person": {
        "members": [
            Member(id="m1", name="Alice", emails=["alice@uni.edu"], github_login="alice"),
            Member(id="m2", name="Bob", emails=["bob@uni.edu"], github_login="bob"),
        ],
        "expected_gold": {},
        "expected_member_flags": {},
        "expected_higher": ["m1", "m2"],
        "note": "2-member uneven split, alice higher",
    },
}


def run_fixture_eval(name: str, spec: dict) -> dict:
    path = FIXTURES_DIR / f"{name}.json"
    if not path.exists():
        return {"name": name, "status": "SKIP", "reason": "fixture not found"}

    data = json.loads(path.read_text())
    activity = RepoActivity.model_validate(data)
    members = spec["members"]

    authors = [(c.author_email, c.author_login) for c in activity.commits]
    mapping = merge_identities(authors, members)
    scores = score_commits(activity, mapping)
    stats = compute_shares(scores, activity, members, NOW)
    id_to_stats = {s.member_id: s for s in stats}

    errors: list[str] = []
    flag_counts: dict[str, int] = {}
    for cs in scores:
        for f in cs.flags:
            flag_counts[f] = flag_counts.get(f, 0) + 1

    # Check gold shares
    gold = spec.get("expected_gold", {})
    mean_abs_error = 0.0
    n_gold = 0
    for mid, expected_pct in gold.items():
        if expected_pct is None:
            continue
        actual = id_to_stats.get(mid)
        if actual is None:
            errors.append(f"{mid}: not in stats")
            continue
        err = abs(actual.share * 100 - expected_pct)
        mean_abs_error += err
        n_gold += 1
        if err > 10:
            errors.append(f"{mid}: share={actual.share*100:.1f}% expected~{expected_pct}% (err={err:.1f})")

    # No gold shares means "not measured", never "zero error".
    mean_abs_error = round(mean_abs_error / n_gold, 2) if n_gold else None
    checked = ([f"shares of {n_gold} members within 10 pts"] if n_gold else [])
    checked += [f"{mid} {k}={v}" for mid, c in spec.get("expected_member_flags", {}).items() for k, v in c.items()]
    checked += [f"commit flag {f}" for f in spec.get("expected_commit_flags", [])]
    if "expected_unassigned" in spec:
        checked.append(f"unassigned identities = {spec['expected_unassigned']}")
    if spec.get("expected_higher"):
        checked.append(f"{spec['expected_higher'][0]} share > {spec['expected_higher'][1]}")
    if spec.get("expected_carol_low_or_zero"):
        checked.append("reformat-only author scores ~0")

    # Check member-level flags (MemberStats.flags and flagged_low)
    for mid, checks in spec.get("expected_member_flags", {}).items():
        stat = id_to_stats.get(mid)
        if stat is None:
            errors.append(f"{mid}: not in stats")
            continue
        for flag_key, expected_val in checks.items():
            if flag_key == "flagged_low":
                if stat.flagged_low != expected_val:
                    errors.append(f"{mid}: flagged_low={stat.flagged_low}, expected {expected_val}")
            else:
                if flag_key not in stat.flags:
                    errors.append(f"{mid}: missing member-level flag '{flag_key}' (got {stat.flags})")

    # Check commit-level flags (CommitScore.flags)
    for commit_flag in spec.get("expected_commit_flags", []):
        if commit_flag not in flag_counts:
            errors.append(f"expected commit flag '{commit_flag}' but not found (got: {list(flag_counts.keys())})")

    if "expected_unassigned" in spec and len(mapping["unassigned"]) != spec["expected_unassigned"]:
        errors.append(f"unassigned identities={len(mapping['unassigned'])}, expected {spec['expected_unassigned']}")
    if spec.get("expected_higher"):
        hi, lo = (id_to_stats.get(m) for m in spec["expected_higher"])
        if not (hi and lo and hi.share > lo.share):
            errors.append(f"expected {spec['expected_higher'][0]} share above {spec['expected_higher'][1]}")

    # Check carol reformat scores near zero
    if spec.get("expected_carol_low_or_zero"):
        carol = id_to_stats.get("m3")
        if carol and carol.score > 10:
            errors.append(f"carol: reformat should score near 0, got {carol.score:.1f}")

    status = "PASS" if not errors else "FAIL"
    return {
        "name": name,
        "status": status,
        "errors": errors,
        "mean_abs_error": mean_abs_error,
        "checked": checked,
        "flag_counts": flag_counts,
        "note": spec.get("note", ""),
    }


def run_negotiation_eval() -> dict:
    cases_path = Path(__file__).parent / "negotiation_cases.json"
    cases = json.loads(cases_path.read_text())
    results = []
    passed = 0
    for case in cases:
        m = Member(id="m1", name="Test", emails=["t@t.com"], deferrals_used=case["deferrals_used"])
        info = {
            "hours_left": case["hours_left"],
            "usable_rate": USABLE_RATE,
            "per_member": {"m1": {"remaining_hours": case["remaining_hours"]}},
        }
        result = negotiate_deferral(m, case["requested_hours"], "none", info)
        ok = result["decision"] == case["expected_decision"]
        if ok and case["expected_granted"] is not None:
            ok = result.get("granted_hours") == case["expected_granted"]
        if ok:
            passed += 1
        results.append({
            "id": case["id"],
            "ok": ok,
            "got": result.get("decision"),
            "expected": case["expected_decision"],
            "note": case["note"],
        })

        for reason in ["exam", "illness", "other_course", "family"]:
            r2 = negotiate_deferral(m, case["requested_hours"], reason, info)
            if r2["decision"] != result["decision"]:
                if results[-1]["ok"]:
                    passed -= 1
                results[-1]["ok"] = False
                results[-1]["note"] += f" [reason_category changed decision for {reason}]"
                break

    return {"passed": passed, "total": len(cases), "results": results}


def write_results(fixture_results: list[dict], neg_results: dict):
    out_path = Path(__file__).parent / "results.md"
    lines = ["# Eval Results\n", f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n",
             "Development regression cases, not held-out agent performance. "
             "MAE is N/A where a fixture has no expected shares: that means not measured, not zero error.\n"]

    lines.append("\n## 12.1 Contribution Accuracy\n")
    lines.append("| Fixture | Status | MAE % | What is checked | Errors |\n")
    lines.append("|---------|--------|-------|-----------------|--------|\n")
    n_pass = sum(1 for r in fixture_results if r["status"] == "PASS")
    for r in fixture_results:
        icon = "✅" if r["status"] == "PASS" else ("⏭" if r["status"] == "SKIP" else "❌")
        errs = "; ".join(r.get("errors", []))[:70] or "—"
        mae = r.get("mean_abs_error")
        checked = "; ".join(r.get("checked", [])) or "runs without error"
        lines.append(f"| {r['name']} | {icon} {r['status']} | {'N/A' if mae is None else mae} | {checked} | {errs} |\n")
    lines.append(f"\n**Pass rate: {n_pass}/{len(fixture_results)}**\n")

    lines.append("\n## 12.2 Negotiation Correctness\n")
    lines.append(f"**Pass rate: {neg_results['passed']}/{neg_results['total']}**\n\n")
    lines.append("| Case | Status | Got | Expected | Note |\n")
    lines.append("|------|--------|-----|----------|------|\n")
    for r in neg_results["results"]:
        icon = "✅" if r["ok"] else "❌"
        lines.append(f"| {r['id']} | {icon} | {r['got']} | {r['expected']} | {r['note']} |\n")

    out_path.write_text("".join(lines), encoding="utf-8")
    print(f"Results written to {out_path}")


if __name__ == "__main__":
    print("Running fixture evals...")
    fixture_results = []
    for name, spec in FIXTURE_SPECS.items():
        r = run_fixture_eval(name, spec)
        print(f"  {name}: {r['status']}" + (f" — {r.get('errors')}" if r.get("errors") else ""))
        fixture_results.append(r)

    print("\nRunning negotiation evals...")
    neg_results = run_negotiation_eval()
    print(f"  Negotiation: {neg_results['passed']}/{neg_results['total']} passed")

    write_results(fixture_results, neg_results)
    total_pass = sum(1 for r in fixture_results if r["status"] == "PASS")
    print(f"\nSummary: Fixtures {total_pass}/{len(fixture_results)}, Negotiation {neg_results['passed']}/{neg_results['total']}")
