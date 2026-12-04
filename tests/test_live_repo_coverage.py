"""Real-repo analysis must not hide members who only committed earlier in the history.

Simulates GitHub with httpx.MockTransport: 150 commits, newest first; 'early' only authored the
oldest 20. A newest-N sample (the old behaviour) never sees them, so they vanished from the team.
"""
import json

import httpx
import pytest

from src.gpa import config
from src.gpa.services import analysis

N = 150


def fake_github(request: httpx.Request) -> httpx.Response:
    path, params = request.url.path, dict(request.url.params)
    if path.endswith("/repos/team/project"):
        return httpx.Response(200, json={"private": False, "size": 10})
    if path.endswith("/commits"):
        per_page, page = int(params.get("per_page", 30)), int(params.get("page", 1))
        start = (page - 1) * per_page
        rows = []
        for i in range(start, min(start + per_page, N)):
            who = "early" if i >= N - 20 else ("ana", "ben", "cara")[i % 3]
            rows.append({"sha": f"{i:040d}", "parents": [{}],
                         "author": {"login": who},
                         "commit": {"author": {"email": f"{who}@x.edu", "date": "2026-12-01T12:00:00Z"}}})
        return httpx.Response(200, json=rows)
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
    assert len(activity.commits) == N
    assert authors(activity) == {"ana", "ben", "cara", "early"}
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
