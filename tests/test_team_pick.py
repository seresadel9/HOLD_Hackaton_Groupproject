"""Public repo: the coordinator chooses the team, then check-ins work again (QA F3 follow-up).  Owner: C (Mia).

Without a chosen team, a public repo still flags nobody (F3). With one, only those authors are
scored, flagged and voted on; drive-by authors are left out and never named in a check.
"""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from src.gpa.contracts import AnalysisInput
from src.gpa.models import Commit, FileChange, RepoActivity
from src.gpa.services import analysis, peer_checks
from src.gpa.services.analysis import analyze, initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError


def _commit(sha, login, lines, when):
    patch = "\n".join(f"+value_{sha}_{i} = compute({i}, '{login}')" for i in range(lines))
    return Commit(sha=sha.ljust(40, "0"), author_email=f"{login}@example.edu", author_login=login,
                  authored_at=when, message="", files=[FileChange(path=f"src/{sha}.py",
                                                                  additions=lines, deletions=0, patch=patch)])


def _repo():
    """ana and cal did the work, ben barely contributed, and 'stranger' is a drive-by author."""
    t = datetime.now(timezone.utc) - timedelta(days=2)
    return RepoActivity(repo="team/project", commits=[
        _commit("a1", "ana", 200, t), _commit("c1", "cal", 200, t + timedelta(hours=1)),
        _commit("b1", "ben", 3, t + timedelta(hours=2)), _commit("s1", "stranger", 5, t + timedelta(hours=3)),
    ])


@pytest.fixture
def session(tmp_path, monkeypatch):
    analysis._ACTIVITY_CACHE.clear()
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _repo())
    monkeypatch.setattr(analysis, "code_survival", lambda request, members: None)   # no git clone
    store = Repository(Database(str(tmp_path / "t.sqlite3")))
    project = initial_project()
    _, ctx = store.create_session(project, project["members"][-1]["id"], "127.0.0.1")
    yield store, ctx
    analysis._ACTIVITY_CACHE.clear()


def names(store, ctx):
    return {m["id"]: m["name"] for m in store.project(ctx)["data"]["members"]}


def test_without_a_team_nobody_is_flagged_and_authors_are_listed(session):
    store, ctx = session
    snap = analyze(store, ctx, AnalysisInput(repo="team/project"))
    assert snap["team_confirmed"] is False and snap["peer_checks_opened"] == 0
    assert {a["name"] for a in snap["authors"]} == {"ana", "ben", "cal", "stranger"}
    assert all(a["in_team"] for a in snap["authors"])        # nothing excluded yet


def test_chosen_team_flags_the_low_member_and_opens_a_check(session):
    store, ctx = session
    snap = analyze(store, ctx, AnalysisInput(repo="https://github.com/team/project", team=["ana", "Ben", "cal"]))
    n = names(store, ctx)
    assert snap["team_confirmed"] is True
    assert {n[s["member_id"]] for s in snap["stats"]} == {"ana", "ben", "cal"}      # stranger left out
    assert abs(sum(s["share"] for s in snap["stats"]) - 1) < 0.01
    ben = next(s for s in snap["stats"] if n[s["member_id"]] == "ben")
    assert ben["flagged_low"] and abs(ben["fair_share"] - 1 / 3) < 0.01
    assert snap["peer_checks_opened"] == 1
    check = store.peer_checks(ctx, status="open")[0]
    assert n[check["subject_member_id"]] == "ben" and "stranger" not in check["question"]
    stranger = next(a for a in snap["authors"] if a["name"] == "stranger")
    assert stranger["in_team"] is False and "2 of" not in snap["limitations"]
    assert "Team chosen by the coordinator: 3 of 4 authors" in snap["limitations"]


def test_only_chosen_teammates_vote_and_a_draft_follows(session):
    store, ctx = session
    analyze(store, ctx, AnalysisInput(repo="team/project", team=["ana", "ben", "cal"]))
    n = names(store, ctx)
    check = store.peer_checks(ctx, status="open")[0]
    ana = next(mid for mid, name in n.items() if name == "ana")
    as_ana = ctx.model_copy(update={"member_id": ana})
    # 3-person team: ana votes herself, the one other teammate (cal) is simulated.
    assert peer_checks.vote(store, as_ana, check["id"], True)["decided"] is None
    result = peer_checks.simulate_vote(store, as_ana, check["id"], True)
    assert result["decided"] == "confirmed" and result["outbox_action_id"]
    with store.db.connect() as con:
        voters = {r["voter_member_id"] for r in con.execute("SELECT voter_member_id FROM peer_votes")}
    assert {n[v] for v in voters} <= {"ana", "cal"}           # never the stranger or the subject


def test_team_with_no_matching_author_is_refused(session):
    store, ctx = session
    with pytest.raises(ServiceError) as e:
        analyze(store, ctx, AnalysisInput(repo="team/project", team=["nobody"]))
    assert e.value.status == 400


def test_team_list_is_bounded():
    with pytest.raises(ValidationError):
        AnalysisInput(repo="team/project", team=["x"] * 100)
    with pytest.raises(ValidationError):
        AnalysisInput(repo="team/project", team=["   "])


def test_demo_scenarios_ignore_the_team_field(session):
    store, ctx = session
    snap = analyze(store, ctx, AnalysisInput(fixture="freerider", team=["ana"]))
    assert snap["team_confirmed"] is True and snap["authors"] == [] and snap["peer_checks_opened"] == 1
