from datetime import datetime, timedelta, timezone
import pytest
from src.gpa.models import RepoActivity, Commit, FileChange, CommitScore, Member
from src.gpa.tools.shares import compute_shares
from src.gpa import config


NOW = datetime(2024, 12, 1, 12, 0, tzinfo=timezone.utc)
MEMBERS = [
    Member(id="m1", name="Alice", emails=["alice@test.com"]),
    Member(id="m2", name="Bob", emails=["bob@test.com"]),
    Member(id="m3", name="Carol", emails=["carol@test.com"]),
    Member(id="m4", name="Dave", emails=["dave@test.com"]),
]


def _activity(commits):
    return RepoActivity(repo="test/repo", commits=commits)


def _commit(sha, email, offset_hours=0):
    return Commit(
        sha=sha, author_email=email, author_login=None,
        authored_at=NOW - timedelta(hours=100) + timedelta(hours=offset_hours),
        message="test", parents=1, files=[],
    )


def test_shares_sum_to_one():
    scores = [
        CommitScore(sha="a", member_id="m1", weighted_lines=100),
        CommitScore(sha="b", member_id="m2", weighted_lines=50),
        CommitScore(sha="c", member_id="m3", weighted_lines=75),
        CommitScore(sha="d", member_id="m4", weighted_lines=25),
    ]
    commits = [_commit(cs.sha, f"{cs.member_id}@t.com") for cs in scores]
    stats = compute_shares(scores, _activity(commits), MEMBERS, NOW)
    total_share = sum(s.share for s in stats)
    assert abs(total_share - 1.0) < 1e-9


def test_zero_activity_no_flags():
    scores: list[CommitScore] = []
    stats = compute_shares(scores, _activity([]), MEMBERS, NOW)
    for s in stats:
        assert not s.flagged_low
        assert s.score == 0.0


def test_threshold_boundary():
    # ratio exactly 0.60 should NOT be flagged (flagged_low = ratio < threshold)
    # With 2 members, fair = 0.5. For ratio=0.60, score ratio = 0.60
    # score_1/total = 0.60 * 0.5 = 0.30, score_2/total = 0.40 * 0.5 = 0.70 (doesn't matter)
    # With N=2 members, fair=0.5. ratio = share/fair = share/0.5
    # For ratio=0.60: share=0.30, so score1=30, score2=70 -> total=100
    members2 = MEMBERS[:2]
    scores = [
        CommitScore(sha="a", member_id="m1", weighted_lines=30),
        CommitScore(sha="b", member_id="m2", weighted_lines=70),
    ]
    commits = [_commit("a", "alice@test.com"), _commit("b", "bob@test.com")]
    stats = compute_shares(scores, _activity(commits), members2, NOW)
    m1 = next(s for s in stats if s.member_id == "m1")
    assert abs(m1.ratio - 0.60) < 0.01
    assert not m1.flagged_low  # exactly 0.60 is NOT flagged


def test_late_surge_flag():
    # Bob makes 80% of score in last 48h
    commits = []
    scores = []
    # bob early: small score
    c1 = _commit("b_early", "bob@test.com", offset_hours=0)
    commits.append(c1)
    scores.append(CommitScore(sha="b_early", member_id="m2", weighted_lines=5))
    # bob late (within 48h of NOW)
    c2 = _commit("b_late", "bob@test.com", offset_hours=90)  # close to NOW
    c2 = c2.model_copy(update={"authored_at": NOW - timedelta(hours=10)})
    commits.append(c2)
    scores.append(CommitScore(sha="b_late", member_id="m2", weighted_lines=50))
    # alice normal
    c3 = _commit("a_work", "alice@test.com", offset_hours=50)
    commits.append(c3)
    scores.append(CommitScore(sha="a_work", member_id="m1", weighted_lines=20))

    stats = compute_shares(scores, _activity(commits), MEMBERS[:2], NOW)
    bob_stats = next(s for s in stats if s.member_id == "m2")
    assert "late_surge" in bob_stats.flags


def test_micro_commit_burst_flag():
    # 6 small commits within 60 minutes
    commits = []
    scores = []
    base_time = NOW - timedelta(hours=5)
    for i in range(7):
        sha = f"burst_{i}"
        t = base_time + timedelta(minutes=i * 8)
        c = Commit(sha=sha, author_email="bob@test.com", author_login=None,
                   authored_at=t, message="tiny", parents=1, files=[])
        commits.append(c)
        scores.append(CommitScore(sha=sha, member_id="m2", weighted_lines=2.0))
    stats = compute_shares(scores, _activity(commits), MEMBERS[:2], NOW)
    bob_stats = next(s for s in stats if s.member_id == "m2")
    assert "micro_commit_burst" in bob_stats.flags


def test_single_commit_is_never_a_late_surge():
    # F9: dave got late_surge for one commit.
    commits = [_commit("d1", "dave@test.com").model_copy(update={"authored_at": NOW - timedelta(hours=2)}),
               _commit("a1", "alice@test.com", offset_hours=0)]
    scores = [CommitScore(sha="d1", member_id="m4", weighted_lines=10),
              CommitScore(sha="a1", member_id="m1", weighted_lines=10)]
    stats = compute_shares(scores, _activity(commits), [MEMBERS[0], MEMBERS[3]], NOW)
    assert all("late_surge" not in s.flags for s in stats)


def test_steady_late_starter_is_not_a_surge():
    # Someone who started later and kept a steady pace is not surging, even if most work is recent.
    commits, scores = [], []
    for i, h in enumerate([52, 40, 30, 20, 10]):          # carol: steady, one commit before the window
        commits.append(_commit(f"c{i}", "carol@test.com").model_copy(update={"authored_at": NOW - timedelta(hours=h)}))
        scores.append(CommitScore(sha=f"c{i}", member_id="m3", weighted_lines=10))
    for i, h in enumerate([110, 100, 90, 80, 70]):        # alice: earlier
        commits.append(_commit(f"a{i}", "alice@test.com").model_copy(update={"authored_at": NOW - timedelta(hours=h)}))
        scores.append(CommitScore(sha=f"a{i}", member_id="m1", weighted_lines=10))
    stats = compute_shares(scores, _activity(commits), [MEMBERS[0], MEMBERS[2]], NOW)
    assert all("late_surge" not in s.flags for s in stats)
