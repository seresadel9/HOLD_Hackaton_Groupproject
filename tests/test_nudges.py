from datetime import datetime, timedelta, timezone
import pytest
import pytz
from src.gpa.models import Member, MemberStats
from src.gpa.tools.nudges import nudge_decision
from src.gpa import config

ET = pytz.timezone("America/New_York")
# A known weekday afternoon in ET (3pm ET = 20:00 UTC)
AFTERNOON = datetime(2024, 12, 2, 20, 0, tzinfo=timezone.utc)
# A known quiet hour in ET (11pm ET = 04:00 UTC next day)
QUIET_TIME = datetime(2024, 12, 3, 4, 0, tzinfo=timezone.utc)


def _member(opted_in=True, deferrals=0):
    return Member(id="m1", name="Alice", emails=["alice@t.com"], opted_in=opted_in)


def _stats(ratio=0.5, flagged=True):
    return MemberStats(
        member_id="m1", score=50, share=0.25, fair_share=0.5,
        ratio=ratio, flagged_low=flagged,
    )


def _deadline_info(hours_left=72, fraction_left=0.6):
    return {"hours_left": hours_left, "fraction_left": fraction_left}


def test_no_nudge_not_opted_in():
    result = nudge_decision(_member(opted_in=False), _stats(), _deadline_info(), [], AFTERNOON)
    assert not result["should_nudge"]
    assert result["reason"] == "not_opted_in"


def test_no_nudge_not_flagged():
    result = nudge_decision(_member(), _stats(ratio=1.0, flagged=False), _deadline_info(), [], AFTERNOON)
    assert not result["should_nudge"]
    assert result["reason"] == "not_flagged"


def test_quiet_hours_no_nudge():
    result = nudge_decision(_member(), _stats(), _deadline_info(), [], QUIET_TIME)
    assert not result["should_nudge"]
    assert result["reason"] == "quiet_hours"


def test_daily_cap():
    history = [
        {"sent_at": AFTERNOON - timedelta(hours=2)},
        {"sent_at": AFTERNOON - timedelta(hours=5)},
    ]
    result = nudge_decision(_member(), _stats(), _deadline_info(), history, AFTERNOON)
    assert not result["should_nudge"]
    assert result["reason"] == "daily_cap"


def test_too_soon():
    history = [{"sent_at": AFTERNOON - timedelta(hours=2)}]
    result = nudge_decision(_member(), _stats(), _deadline_info(), history, AFTERNOON)
    assert not result["should_nudge"]
    assert result["reason"] == "too_soon"


def test_tone_gentle():
    result = nudge_decision(_member(), _stats(), _deadline_info(hours_left=72, fraction_left=0.7), [], AFTERNOON)
    assert result["should_nudge"]
    assert result["tone"] == "gentle"


def test_tone_firm():
    result = nudge_decision(_member(), _stats(), _deadline_info(hours_left=36, fraction_left=0.35), [], AFTERNOON)
    assert result["should_nudge"]
    assert result["tone"] == "firm"


def test_tone_strict():
    result = nudge_decision(_member(), _stats(), _deadline_info(hours_left=10, fraction_left=0.1), [], AFTERNOON)
    assert result["should_nudge"]
    assert result["tone"] == "strict"


def test_deadline_passed_no_nudge():
    result = nudge_decision(_member(), _stats(), _deadline_info(hours_left=0), [], AFTERNOON)
    assert not result["should_nudge"]
