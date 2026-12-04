"""Code survival (git blame on HEAD).  Owner: A.  No network: repos are built locally."""
import pytest
from fastapi.testclient import TestClient

from src.gpa.api.main import create_app
from src.gpa.models import Member
from src.gpa.services import analysis
from src.gpa.tools import survival

MEMBERS = [Member(id=f"m{i}", name=n, github_login=n, emails=[f"{n}@uni.edu"])
           for i, n in enumerate(["alice", "bob", "carol", "dave"], start=1)]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://testserver")
    analysis._SURVIVAL_CACHE.clear()
    with TestClient(create_app(str(tmp_path / "t.sqlite3"), start_worker=False)) as client:
        s = client.post("/sandbox/sessions").json()
        client.pid, client.hdrs = s["project_id"], {"Authorization": f"Bearer {s['token']}"}
        yield client


def test_reindent_move_copy_and_deleted_code_do_not_count_as_authorship(tmp_path):
    blame = survival.blame_lines(survival.build_demo_repo(tmp_path))
    result = survival.survival_shares(blame, MEMBERS)
    lines = {mid: v["lines"] for mid, v in result["members"].items()}
    # alice: her 10 lines, plus the 3 that dave copy-pasted from her file.
    # bob only reindented (-w); carol's code was deleted; dave keeps only what he wrote.
    assert lines == {"m1": 13, "m2": 0, "m3": 0, "m4": 5}
    assert result["available"] and result["total_lines"] == 18 and result["unassigned_lines"] == 0


def test_unmatched_authors_and_unscored_coordinator_are_not_shared_out(tmp_path):
    blame = survival.blame_lines(survival.build_demo_repo(tmp_path))
    members = [MEMBERS[0], Member(id="m9", name="Coordinator", scored=False, emails=["dave@uni.edu"])]
    result = survival.survival_shares(blame, members)
    assert set(result["members"]) == {"m1"}
    assert result["members"]["m1"]["share"] == 1.0
    assert result["unassigned_lines"] == 5


def test_demo_scenario_shows_line_counts_and_survival_disagree(app):
    snap = app.post(f"/projects/{app.pid}/analysis", json={"fixture": "code_survival"}, headers=app.hdrs).json()
    line_share = {s["member_id"]: s["share"] for s in snap["stats"]}
    kept = {mid: v["share"] for mid, v in snap["survival"]["members"].items()}
    # Line counting credits carol for code she later deleted; the final code has none of hers.
    assert line_share["m3"] > 0.3 and kept["m3"] == 0
    assert kept["m1"] > line_share["m1"]
    # The existing score is unchanged by survival: it is extra evidence only.
    assert snap["survival"]["method"].startswith("git blame -w -M -C -C")
    report = app.get(f"/projects/{app.pid}/report", headers=app.hdrs).text
    assert "## Code Survival" in report and "| carol | 0 | 0.0% |" in report


def test_fixture_without_history_says_why_and_analysis_still_works(app):
    r = app.post(f"/projects/{app.pid}/analysis", json={"fixture": "freerider"}, headers=app.hdrs)
    assert r.status_code == 200
    assert r.json()["survival"]["available"] is False
    assert "no real git history" in r.json()["survival"]["reason"]


@pytest.mark.parametrize("name", ["../etc", "a/b;rm -rf /", "a b/c", "owner/repo/extra", "-u/x"])
def test_clone_refuses_anything_but_owner_slash_repo(tmp_path, name, monkeypatch):
    called = []
    monkeypatch.setattr(survival, "_git", lambda *a, **k: called.append(a))
    with pytest.raises(ValueError):
        survival.clone_public(name, tmp_path)
    assert called == []


def _offline_public_repo(monkeypatch, size_kb=100):
    clones = []
    monkeypatch.setattr(analysis, "public_activity", lambda repo: analysis.fixture_activity("code_survival"))
    monkeypatch.setattr(analysis, "_repo_size_kb", lambda repo: size_kb)

    def fake_clone(repo, dest, timeout):
        clones.append(repo)
        return survival.build_demo_repo(dest)
    monkeypatch.setattr(survival, "clone_public", fake_clone)
    return clones


def test_public_repo_is_cloned_once_and_cached(app, monkeypatch):
    clones = _offline_public_repo(monkeypatch)
    for _ in range(2):
        snap = app.post(f"/projects/{app.pid}/analysis", json={"repo": "someone/project"}, headers=app.hdrs).json()
        assert snap["survival"]["available"] and snap["survival"]["total_lines"] == 18
    assert clones == ["someone/project"]


def test_large_repo_or_missing_git_degrades_without_failing_analysis(app, monkeypatch):
    clones = _offline_public_repo(monkeypatch, size_kb=10**7)
    snap = app.post(f"/projects/{app.pid}/analysis", json={"repo": "big/repo"}, headers=app.hdrs).json()
    assert snap["survival"] == {"available": False, "reason": "Repository is too large for code survival (limit 50 MB)."}
    assert clones == [] and snap["stats"]

    monkeypatch.setattr(analysis, "_repo_size_kb", lambda repo: 1)
    monkeypatch.setattr(survival, "clone_public", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    snap = app.post(f"/projects/{app.pid}/analysis", json={"repo": "other/repo"}, headers=app.hdrs).json()
    assert snap["survival"]["reason"] == "git is not installed on this server." and snap["stats"]


def test_demo_survival_works_without_git_using_the_recorded_real_blame(app, monkeypatch):
    # The recorded file must be exactly what git blame gives today (regenerate with
    # scripts/build_survival_fixture.py if the demo history changes).
    import json, tempfile
    with tempfile.TemporaryDirectory() as d:
        live = survival.blame_lines(survival.build_demo_repo(d))
    assert json.loads(survival.DEMO_BLAME_FILE.read_text()) == live
    # A server without git (Railway's default image) still shows the demo card.
    monkeypatch.setattr(survival, "build_demo_repo", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    snap = app.post(f"/projects/{app.pid}/analysis", json={"fixture": "code_survival"}, headers=app.hdrs).json()
    assert snap["survival"]["available"] and snap["survival"]["total_lines"] == sum(live["lines"].values())
