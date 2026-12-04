from __future__ import annotations
import math
from src.gpa.models import Member
from src.gpa import config

VALID_REASON_CATEGORIES = {"exam", "illness", "other_course", "family", "none"}


def negotiate_deferral(
    member: Member,
    requested_hours: float,
    reason_category: str,
    deadline_info: dict,
) -> dict:
    if requested_hours <= 0 or requested_hours > 168:
        return {"decision": "invalid", "reason": "out_of_range"}

    if member.deferrals_used >= config.MAX_DEFERRALS:
        return {"decision": "refuse", "why": "deferral_limit"}

    hours_left = deadline_info.get("hours_left", 0)
    per_member = deadline_info.get("per_member", {})
    member_info = per_member.get(member.id, {})
    # Work still needed (not capped at the hours left, so the delay maths stays exact).
    remaining_hours = member_info.get("needed_hours", member_info.get("remaining_hours", 0))
    usable_rate = deadline_info.get("usable_rate", config.WORKING_HOURS_PER_DAY / 24)

    need = remaining_hours * (1 + config.DEFER_BUFFER)
    max_D_raw = min(
        hours_left - config.MIN_HOURS_BEFORE_DEADLINE,
        hours_left - need / usable_rate if usable_rate > 0 else -float("inf"),
    )
    max_D = math.floor(max_D_raw)

    result = {
        "hours_left": hours_left,
        "remaining_hours": remaining_hours,
        "need": round(need, 2),
        "max_D": max_D,
        "reason_category": reason_category,
    }

    if max_D >= requested_hours:
        result["decision"] = "grant"
        result["granted_hours"] = int(requested_hours)
    elif max_D >= 1:
        result["decision"] = "counter"
        result["granted_hours"] = max_D
    else:
        result["decision"] = "refuse"
        result["why"] = "not_enough_time"

    return result


def record_deferral(member: Member, result: dict) -> None:
    """Count a deferral against the member's limit. Only grants use one up; a counter-offer
    counts only once the member accepts it (re-run the calculator for the offered hours,
    which then grants). Refusals and invalid requests are free."""
    if result.get("decision") == "grant":
        member.deferrals_used += 1
