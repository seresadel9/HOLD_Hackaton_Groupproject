"""Analysis service regressions.  Owner: A."""
from datetime import datetime, timedelta, timezone

import pytest

from src.gpa.contracts import AnalysisInput
from src.gpa.models import Commit, FileChange, RepoActivity
from src.gpa.services import analysis
from src.gpa.services.analysis import analyze, initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository


def _commit(sha, login, lines, when):
    patch = "\n".join(f"+value_{sha}_{i} = compute({i}, '{login}')" for i in range(lines))
    return Commit(sha=sha.ljust(40, "0"), author_email=f"{login}@example.edu", author_login=login,
                  authored_at=when, message="", files=[FileChange(path=f"src/{sha}.py",
                                                                  additions=lines, deletions=0, patch=patch)])


def _two_author_repo():
    now = datetime.now(timezone.utc) - timedelta(days=3)
    return RepoActivity(repo="someone/two-authors", commits=[
        _commit("a1", "ana", 40, now), _commit("b1", "ben", 40, now + timedelta(hours=1)),
    ])


@pytest.fixture
def session(tmp_path):
    store = Repository(Database(str(tmp_path / "t.sqlite3")))
    project = initial_project()
    # The sandbox principal is the fixture's last author; a public repo will not contain it.
    _, ctx = store.create_session(project, project["members"][-1]["id"], "127.0.0.1")
    return store, ctx


@pytest.fixture(autouse=True)
def _clear_cache():
    analysis._ACTIVITY_CACHE.clear()
    yield
    analysis._ACTIVITY_CACHE.clear()


def test_coordinator_is_not_a_phantom_teammate(session, monkeypatch):
    """Regression: a 2-author public repo used to get fair share 33% because the
    sandbox coordinator was scored as a third, 0% member."""
    store, ctx = session
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _two_author_repo())
    snap = analyze(store, ctx, AnalysisInput(repo="someone/two-authors"))
    scored = {s["member_id"] for s in snap["stats"]}
    assert ctx.member_id not in scored
    assert len(snap["stats"]) == 2
    for s in snap["stats"]:
        assert s["fair_share"] == pytest.approx(0.5)
        assert s["ratio"] == pytest.approx(1.0, abs=0.05)
        assert not s["flagged_low"]
    assert set(snap["deadline"]["per_member"]) == scored
    # The coordinator still exists as a project member, so chat/context keep working.
    members = store.project(ctx)["data"]["members"]
    coordinator = next(m for m in members if m["id"] == ctx.member_id)
    assert coordinator["scored"] is False


def test_public_repo_fetch_is_cached_across_calls(session, monkeypatch):
    store, ctx = session
    calls = []

    def fake_fetch(repo):
        calls.append(repo)
        return _two_author_repo()

    monkeypatch.setattr(analysis, "_fetch_public_activity", fake_fetch)
    analyze(store, ctx, AnalysisInput(repo="someone/two-authors"))
    analyze(store, ctx, AnalysisInput(repo="Someone/Two-Authors"))
    assert calls == ["someone/two-authors"]


def test_cached_activity_is_not_mutated_by_fixture_time_shift(monkeypatch):
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _two_author_repo())
    first = analysis.public_activity("someone/two-authors")
    first.commits[0].authored_at += timedelta(days=100)
    second = analysis.public_activity("someone/two-authors")
    assert second.commits[0].authored_at != first.commits[0].authored_at


def test_github_token_only_sent_when_configured(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert "Authorization" not in analysis._github_headers()
    monkeypatch.setenv("GITHUB_TOKEN", "your_github_token_here")
    assert "Authorization" not in analysis._github_headers()
    monkeypatch.setenv("GITHUB_TOKEN", "github_pat_test")
    assert analysis._github_headers()["Authorization"] == "Bearer github_pat_test"


def test_invalid_repo_names_are_rejected_before_any_request(monkeypatch):
    monkeypatch.setattr(analysis, "_fetch_public_activity",
                        lambda repo: pytest.fail("must not fetch"))
    for bad in ["../etc", "a/b/c", "owner", "owner/..", "http://x/y"]:
        with pytest.raises(Exception):
            analysis.public_activity(bad)


# ---- QA findings (Dec 4 red team), Person 3 -------------------------------------------------

def _lopsided_repo(reviews=()):
    now = datetime.now(timezone.utc) - timedelta(days=3)
    return RepoActivity(repo="someone/lopsided", commits=[
        _commit("a1", "ana", 200, now), _commit("b1", "ben", 3, now + timedelta(hours=1)),
    ], reviews=list(reviews))


def test_public_repo_names_nobody_as_behind_and_opens_no_checks(session, monkeypatch):
    # F3: pallets/flask flagged 19 of 20 real GitHub users and opened 19 check-ins naming them.
    store, ctx = session
    analyze(store, ctx, AnalysisInput(fixture="freerider"))            # leaves an open check about dave
    assert store.peer_checks(ctx, status="open")
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _lopsided_repo())
    snap = analyze(store, ctx, AnalysisInput(repo="someone/lopsided"))
    ben = next(s for s in snap["stats"] if s["share"] < 0.1)          # 3 lines vs 200: would be flagged
    assert not ben["flagged_low"] and ben["flags"] == []
    assert all(not s["flagged_low"] for s in snap["stats"])
    assert snap["team_confirmed"] is False and "not a confirmed team" in snap["limitations"]
    assert snap["peer_checks_opened"] == 0 and store.peer_checks(ctx, status="open") == []
    assert all(not n["should_nudge"] for n in snap["nudges"].values())
    # Demo scenarios are a known team and keep their flags.
    assert analyze(store, ctx, AnalysisInput(fixture="freerider"))["team_confirmed"] is True


def test_reviewer_without_commits_stays_on_the_roster_with_review_credit(session, monkeypatch):
    # Summary point: a teammate who only reviewed disappeared from the roster and the credit.
    from src.gpa.models import Review
    store, ctx = session
    reviews = [Review(reviewer_login="rita", submitted_at=datetime.now(timezone.utc) - timedelta(days=1))]
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _lopsided_repo(reviews))
    snap = analyze(store, ctx, AnalysisInput(repo="someone/lopsided"))
    names = {m["id"]: m["name"] for m in store.project(ctx)["data"]["members"]}
    rita = next(s for s in snap["stats"] if names[s["member_id"]] == "rita")
    assert rita["score"] > 0 and len(snap["stats"]) == 3


@pytest.mark.parametrize("pasted", ["https://github.com/pallets/flask", "github.com/pallets/flask/",
                                    "https://www.github.com/pallets/flask.git", " pallets/flask ",
                                    "https://github.com/pallets/flask/tree/main/src"])
def test_full_github_urls_are_accepted(pasted):
    # F10: a pasted https://github.com/owner/repo URL was rejected.
    assert AnalysisInput(repo=pasted).repo == "pallets/flask"


def test_failed_fetch_does_not_spend_analysis_quota_but_is_bounded(session, monkeypatch):
    # F10: 400/502 failures counted against the 8-analysis quota.
    from src.gpa import config
    from src.gpa.storage.repository import ServiceError
    store, ctx = session

    def down(repo):
        raise ServiceError("GitHub unavailable, rate limited, or repository not public.", 502)

    monkeypatch.setattr(analysis, "_fetch_public_activity", down)
    for _ in range(config.SESSION_FAILED_ANALYSES):
        with pytest.raises(ServiceError):
            analyze(store, ctx, AnalysisInput(repo="nobody/missing"))
    assert store.usage(ctx).get("analysis", 0) == 0
    # After a few free failures they count again, so bad names cannot burn GitHub quota for free.
    with pytest.raises(ServiceError):
        analyze(store, ctx, AnalysisInput(repo="nobody/missing"))
    assert store.usage(ctx)["analysis"] == 1


def test_late_surge_only_flags_a_real_surge_in_the_demo_scenarios(session):
    # F9: Balanced flagged carol and dave; Free-rider flagged 3 of 4 including dave's single commit.
    store, ctx = session
    flagged = lambda f: {s["member_id"] for s in analyze(store, ctx, AnalysisInput(fixture=f))["stats"]
                         if "late_surge" in s["flags"]}
    assert flagged("even_4") == set()
    assert flagged("freerider") == set()
    assert len(flagged("late_surge")) == 1


def test_two_github_users_sharing_one_email_are_not_merged(session, monkeypatch):
    # Summary point: equal work got a 0% / 100% split when two users committed from one lab email.
    store, ctx = session
    when = datetime.now(timezone.utc) - timedelta(days=2)
    a, b = _commit("s1", "ann", 20, when), _commit("s2", "bo", 20, when + timedelta(hours=1))
    a.author_email = b.author_email = "lab@uni.edu"
    monkeypatch.setattr(analysis, "_fetch_public_activity",
                        lambda repo: RepoActivity(repo="lab/shared", commits=[a, b]))
    snap = analyze(store, ctx, AnalysisInput(repo="lab/shared"))
    assert sorted(round(s["share"], 2) for s in snap["stats"]) == [0.5, 0.5]


# ---- Confirmed team for a real repository ----------------------------------------------------

def _repo_with_outsider():
    now = datetime.now(timezone.utc) - timedelta(days=3)
    return RepoActivity(repo="someone/team", commits=[
        _commit("a1", "ana", 200, now), _commit("b1", "ben", 3, now + timedelta(hours=1)),
        _commit("c1", "maintainer", 500, now + timedelta(hours=2)),
    ])


def test_listed_team_on_a_real_repo_is_confirmed_and_flagged(session, monkeypatch):
    store, ctx = session
    monkeypatch.setattr(analysis, "_fetch_public_activity", lambda repo: _repo_with_outsider())
    snap = analyze(store, ctx, AnalysisInput(repo="someone/team", team=["@Ana", "ben", "carol"]))
    names = {m["id"]: m["name"] for m in store.project(ctx)["data"]["members"]}
    by_name = {names[s["member_id"]]: s for s in snap["stats"]}
    # Only the listed team: the outside maintainer is not a member, a silent teammate is.
    assert "maintainer" not in by_name and {"ana", "ben", "carol"} <= set(by_name)
    assert snap["team_confirmed"] is True and "not a confirmed team" not in snap["limitations"]
    assert snap["unassigned_count"] == 1
    assert by_name["ben"]["flagged_low"] and by_name["carol"]["flagged_low"]
    assert not by_name["ana"]["flagged_low"]
    assert snap["peer_checks_opened"] >= 1


def test_team_is_ignored_for_demo_scenarios(session):
    store, ctx = session
    snap = analyze(store, ctx, AnalysisInput(fixture="freerider", team=["nobody"]))
    assert snap["team_confirmed"] is True and snap["unassigned_count"] == 0


def test_team_usernames_are_cleaned_and_validated():
    got = AnalysisInput(repo="a/b", team=[" @Ana ", "https://github.com/ben", "ana", ""]).team
    assert got == ["Ana", "ben"]
    for bad in ["has space", "semi;colon", "-leading", "x" * 40]:
        with pytest.raises(Exception):
            AnalysisInput(repo="a/b", team=[bad])
    with pytest.raises(Exception):
        AnalysisInput(repo="a/b", team=[f"u{i}" for i in range(21)])
