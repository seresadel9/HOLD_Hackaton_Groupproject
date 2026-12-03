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
