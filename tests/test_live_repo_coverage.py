"""Real-repo analysis must not hide members who only committed earlier in the history.

Simulates GitHub with httpx.MockTransport: `main` has 150 commits, newest first, and 'early' only
authored the oldest 20; an unmerged `feature` branch shares main's history plus 5 newer commits by
'branchy'. A newest-N sample (the old behaviour) never sees 'early', so they vanished from the team.
"""
import json

import httpx
import pytest

from src.gpa import config
from src.gpa.services import analysis

N = 150
EXTRA = 5      # commits only on the feature branch


def main_row(i):
    who = "early" if i >= N - 20 else ("ana", "ben", "cara")[i % 3]
    return {"sha": f"{i:040d}", "parents": [{}], "author": {"login": who},
            "commit": {"author": {"email": f"{who}@x.edu", "date": f"2026-11-{30 - i // 6:02d}T12:00:00Z"}}}


def feature_row(j):
    return {"sha": f"f{j:039d}", "parents": [{}], "author": {"login": "branchy"},
            "commit": {"author": {"email": "branchy@x.edu", "date": "2026-12-02T12:00:00Z"}}}


def fake_github(request: httpx.Request) -> httpx.Response:
    path, params = request.url.path, dict(request.url.params)
    if path.endswith("/repos/team/project"):
        return httpx.Response(200, json={"private": False, "size": 10})
    if path.endswith("/branches"):
        return httpx.Response(200, json=[{"name": "main"}, {"name": "feature"}])
    if path.endswith("/commits"):
        per_page, page = int(params.get("per_page", 30)), int(params.get("page", 1))
        history = ([feature_row(j) for j in range(EXTRA)] if params.get("sha") == "feature" else []) + \
                  [main_row(i) for i in range(N)]
        return httpx.Response(200, json=history[(page - 1) * per_page: page * per_page])
    if "/commits/" in path:
        return httpx.Response(200, json={"files": [{"filename": f"src/{path[-6:]}.py", "additions": 20,
                                                     "deletions": 0, "patch": "\n".join(
                                                         f"+line {path[-6:]} {k}" for k in range(20))}]})
    if path.endswith("/pulls"):
        return httpx.Response(200, json=[])
    return httpx.Response(404, json={})


@pytest.fixture
def mocked(monkeypatch):
    real_client = httpx.Client
    monkeypatch.setattr(analysis.httpx, "Client",
                        lambda *a, **kw: real_client(*a, **{**kw, "transport": httpx.MockTransport(fake_github)}))
    analysis._ACTIVITY_CACHE.clear()


def authors(activity):
    return {c.author_login for c in activity.commits}


def test_with_token_every_committer_is_seen(mocked, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    activity = analysis._fetch_public_activity("team/project")
    assert len(activity.commits) == N + EXTRA, "shared history is counted once (deduplicated by SHA)"
    assert authors(activity) == {"ana", "ben", "cara", "early", "branchy"}
    assert not activity.truncated


def test_without_token_stays_within_the_small_sample(mocked, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    activity = analysis._fetch_public_activity("team/project")
    assert len(activity.commits) == config.LIVE_COMMIT_LIMIT
    assert activity.truncated, "a partial sample must be labelled as truncated"


def test_with_token_history_longer_than_the_cap_is_truncated(mocked, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(config, "MAX_COMMITS", 120)
    activity = analysis._fetch_public_activity("team/project")
    assert len(activity.commits) == 120 and activity.truncated
    assert "branchy" in authors(activity), "the newest commits (unmerged branch) are kept first"
