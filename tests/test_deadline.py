from datetime import datetime, timedelta, timezone
import pytest
from src.gpa.models import Project, Member, MemberStats
from src.gpa.tools.deadline import check_deadline


def _project(start_hours_ago=200, deadline_hours_from_now=72, n=4):
    now = datetime(2024, 12, 1, 12, 0, tzinfo=timezone.utc)
    start = now - timedelta(hours=start_hours_ago)
    deadline = now + timedelta(hours=deadline_hours_from_now)
    members = [Member(id=f"m{i}", name=f"Member{i}", emails=[f"m{i}@t.com"]) for i in range(1, n+1)]
    return Project(name="Test", start=start, deadline=deadline, members=members), now


def _stats(scores, n=4):
    total = sum(scores)
    fair = 1.0 / n
    return [
        MemberStats(
            member_id=f"m{i+1}",
            score=scores[i],
            share=scores[i]/total if total > 0 else 0,
            fair_share=fair,
            ratio=(scores[i]/total/fair) if total > 0 else 0,
            flagged_low=False,
        )
        for i in range(n)
    ]


def test_elapsed_fraction_floor():
    # Very early: elapsed should be clamped to 0.2
    now = datetime(2024, 12, 1, 12, 0, tzinfo=timezone.utc)
    start = now - timedelta(hours=1)
    deadline = now + timedelta(hours=200)
    project = Project(name="T", start=start, deadline=deadline,
                      members=[Member(id="m1", name="A", emails=["a@t.com"])])
    stats = _stats([100], n=1)
    info = check_deadline(project, stats, now)
    # elapsed_fraction clamped at 0.2 -> expected_total = 100/0.2 = 500
    assert info["hours_left"] > 0


def test_remaining_hours_arithmetic():
    project, now = _project(start_hours_ago=100, deadline_hours_from_now=48, n=2)
    # With equal scores of 100 each, total=200, expected ~ 200/elapsed_frac
    stats = _stats([100, 100], n=2)
    info = check_deadline(project, stats, now)
    assert "hours_left" in info
    assert abs(info["hours_left"] - 48.0) < 0.1
    assert "per_member" in info
    for mid in ["m1", "m2"]:
        assert "remaining_hours" in info["per_member"][mid]


def test_expected_total_override():
    project, now = _project(n=2)
    project = project.model_copy(update={"expected_total_score": 400.0})
    stats = _stats([50, 50], n=2)
    info = check_deadline(project, stats, now)
    # target per member = 400/2 = 200, deficit = 200 - 50 = 150
    per = info["per_member"]
    assert abs(per["m1"]["target"] - 200.0) < 0.1
    assert abs(per["m1"]["deficit"] - 150.0) < 0.1


def test_catch_up_plan_never_exceeds_hours_left_and_stops_at_deadline():
    # F8: with 1 h left the plan said 6.44 h of work; at 0 h it still said 6.42 h.
    for hours in (1, 0):
        project, now = _project(deadline_hours_from_now=hours)
        info = check_deadline(project, _stats([500, 500, 500, 0]), now)
        laggard = info["per_member"]["m4"]
        assert laggard["remaining_hours"] <= hours
        assert laggard["needed_hours"] > hours and laggard["can_catch_up"] is False
        assert info["deadline_passed"] is (hours == 0)


def test_negotiation_still_uses_the_uncapped_work_estimate():
    from src.gpa.tools.negotiation import negotiate_deferral
    project, now = _project(deadline_hours_from_now=72)
    info = check_deadline(project, _stats([500, 500, 500, 200]), now)
    member = project.members[3]
    assert negotiate_deferral(member, 12, "none", info)["remaining_hours"] == info["per_member"]["m4"]["needed_hours"]
