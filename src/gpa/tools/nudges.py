from __future__ import annotations
from datetime import datetime
import pytz
from src.gpa.models import Member, MemberStats
from src.gpa import config


def nudge_decision(
    member: Member,
    stats_i: MemberStats,
    deadline_info: dict,
    history: list[dict],
    now: datetime,
) -> dict:
    if not member.opted_in:
        return {"should_nudge": False, "tone": "gentle", "reason": "not_opted_in"}

    if not stats_i.flagged_low:
        return {"should_nudge": False, "tone": "gentle", "reason": "not_flagged"}

    hours_left = deadline_info.get("hours_left", 0)
    if hours_left <= 0:
        return {"should_nudge": False, "tone": "gentle", "reason": "deadline_passed"}

    # quiet hours check
    tz = pytz.timezone(config.TIMEZONE)
    local_now = now.astimezone(tz)
    hour = local_now.hour
    in_quiet = False
    if config.QUIET_START > config.QUIET_END:
        # wraps midnight e.g. 22..8
        in_quiet = hour >= config.QUIET_START or hour < config.QUIET_END
    else:
        in_quiet = config.QUIET_START <= hour < config.QUIET_END
    if in_quiet:
        return {"should_nudge": False, "tone": "gentle", "reason": "quiet_hours"}

    # count today's nudges and last nudge time
    today = local_now.date()
    today_count = 0
    last_nudge_time: datetime | None = None
    for h in history:
        h_time = h.get("sent_at")
        if h_time is None:
            continue
        if isinstance(h_time, str):
            from datetime import datetime as dt
            h_time = dt.fromisoformat(h_time)
        h_local = h_time.astimezone(tz)
        if h_local.date() == today:
            today_count += 1
        if last_nudge_time is None or h_time > last_nudge_time:
            last_nudge_time = h_time

    if today_count >= config.NUDGES_PER_DAY:
        return {"should_nudge": False, "tone": "gentle", "reason": "daily_cap"}

    if last_nudge_time is not None:
        hours_since = (now - last_nudge_time).total_seconds() / 3600
        if hours_since < config.MIN_HOURS_BETWEEN_NUDGES:
            return {"should_nudge": False, "tone": "gentle", "reason": "too_soon"}

    fraction_left = deadline_info.get("fraction_left", 1.0)
    if fraction_left > 0.5:
        tone = "gentle"
    elif fraction_left >= 0.2:
        tone = "firm"
    else:
        tone = "strict"

    return {"should_nudge": True, "tone": tone, "reason": "below_threshold"}
