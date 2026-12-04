from __future__ import annotations
from datetime import datetime
from src.gpa.models import Project, MemberStats
from src.gpa import config


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def check_deadline(project: Project, stats: list[MemberStats], now: datetime) -> dict:
    start = project.start
    deadline = project.deadline
    n = sum(1 for m in project.members if m.scored)

    total_hours = max((deadline - start).total_seconds() / 3600, 1e-9)
    hours_left = max((deadline - now).total_seconds() / 3600, 0.0)
    elapsed_fraction = _clamp((now - start).total_seconds() / (deadline - start).total_seconds(), 0.2, 1.0)
    fraction_left = hours_left / total_hours

    total_score = sum(s.score for s in stats)
    expected_total = project.expected_total_score or (total_score / elapsed_fraction if elapsed_fraction > 0 else 0)

    usable_rate = config.WORKING_HOURS_PER_DAY / 24  # usable hours per calendar hour

    per_member = {}
    for s in stats:
        target = expected_total / n if n > 0 else 0
        deficit = max(0.0, target - s.score)
        needed_hours = deficit / config.PACE_LINES_PER_HOUR
        # A plan can never ask for more hours than are left; after the deadline there is no plan.
        remaining_hours = min(needed_hours, hours_left)
        per_member[s.member_id] = {
            "target": round(target, 2),
            "deficit": round(deficit, 2),
            "remaining_hours": round(remaining_hours, 2),
            "needed_hours": round(needed_hours, 2),
            "can_catch_up": needed_hours <= hours_left * usable_rate,
        }

    return {
        "hours_left": round(hours_left, 2),
        "fraction_left": round(fraction_left, 4),
        "usable_rate": usable_rate,
        "total_hours": round(total_hours, 2),
        "per_member": per_member,
        "deadline_passed": hours_left <= 0,
    }
