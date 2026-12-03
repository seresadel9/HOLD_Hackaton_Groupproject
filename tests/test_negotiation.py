import json
import math
from pathlib import Path
import pytest
from src.gpa.models import Member
from src.gpa.tools.negotiation import negotiate_deferral, record_deferral
from src.gpa import config

USABLE_RATE = config.WORKING_HOURS_PER_DAY / 24


def _member(deferrals_used=0):
    return Member(id="m1", name="Alice", emails=["alice@test.com"], deferrals_used=deferrals_used)


def _deadline_info(hours_left, remaining_hours):
    return {
        "hours_left": hours_left,
        "usable_rate": USABLE_RATE,
        "per_member": {"m1": {"remaining_hours": remaining_hours}},
    }


def test_spec_example_1():
    # hours_left=48, remaining=2, requested=12, used=0 -> grant 12
    result = negotiate_deferral(_member(0), 12, "none", _deadline_info(48, 2))
    assert result["decision"] == "grant"
    assert result["granted_hours"] == 12


def test_spec_example_2():
    # hours_left=24, remaining=3, requested=12, used=0 -> counter 2
    result = negotiate_deferral(_member(0), 12, "none", _deadline_info(24, 3))
    assert result["decision"] == "counter"
    assert result["granted_hours"] == 2


def test_spec_example_3():
    # hours_left=10, remaining=2, requested=6, used=0 -> refuse not_enough_time
    result = negotiate_deferral(_member(0), 6, "none", _deadline_info(10, 2))
    assert result["decision"] == "refuse"
    assert result.get("why") == "not_enough_time"


def test_spec_example_4():
    # hours_left=72, remaining=1, requested=24, used=2 -> refuse deferral_limit
    result = negotiate_deferral(_member(2), 24, "none", _deadline_info(72, 1))
    assert result["decision"] == "refuse"
    assert result.get("why") == "deferral_limit"


def test_invalid_zero():
    result = negotiate_deferral(_member(0), 0, "none", _deadline_info(48, 2))
    assert result["decision"] == "invalid"


def test_invalid_over_168():
    result = negotiate_deferral(_member(0), 200, "none", _deadline_info(48, 2))
    assert result["decision"] == "invalid"


def test_reason_category_does_not_change_decision():
    for reason in ["exam", "illness", "other_course", "family", "none"]:
        r = negotiate_deferral(_member(0), 12, reason, _deadline_info(48, 2))
        assert r["decision"] == "grant"
        assert r["granted_hours"] == 12


def test_negotiation_cases_json():
    cases_path = Path(__file__).parent.parent / "evals" / "negotiation_cases.json"
    cases = json.loads(cases_path.read_text())
    for case in cases:
        m = _member(deferrals_used=case["deferrals_used"])
        info = _deadline_info(case["hours_left"], case["remaining_hours"])
        result = negotiate_deferral(m, case["requested_hours"], "none", info)
        assert result["decision"] == case["expected_decision"], \
            f"Case {case['id']}: expected {case['expected_decision']}, got {result['decision']} ({case['note']})"
        if case["expected_granted"] is not None:
            assert result.get("granted_hours") == case["expected_granted"], \
                f"Case {case['id']}: expected granted_hours={case['expected_granted']}, got {result.get('granted_hours')}"


def test_record_deferral_counts_grants_only():
    # A counter-offer is counted only once accepted (the calculator is re-run and grants).
    m = _member(0)
    record_deferral(m, {"decision": "grant", "granted_hours": 12})
    record_deferral(m, {"decision": "counter", "granted_hours": 2})
    record_deferral(m, {"decision": "refuse", "why": "not_enough_time"})
    record_deferral(m, {"decision": "invalid", "reason": "out_of_range"})
    assert m.deferrals_used == 1


def test_limit_enforced_after_repeated_requests():
    # Ask over and over: after MAX_DEFERRALS grants, the next request is refused.
    m = _member(0)
    info = _deadline_info(48, 2)
    for _ in range(config.MAX_DEFERRALS):
        r = negotiate_deferral(m, 1, "none", info)
        assert r["decision"] == "grant"
        record_deferral(m, r)
    r = negotiate_deferral(m, 1, "none", info)
    assert r["decision"] == "refuse"
    assert r["why"] == "deferral_limit"
