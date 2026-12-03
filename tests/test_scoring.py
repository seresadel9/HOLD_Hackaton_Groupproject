from datetime import datetime, timezone
import pytest
from src.gpa.models import RepoActivity, Commit, FileChange
from src.gpa.tools.scoring import score_commits


def _activity(commits):
    return RepoActivity(repo="test/repo", commits=commits)


def _commit(sha, email, patch, path="main.py", parents=1, login=None):
    files = [FileChange(path=path, additions=patch.count("\n+"), deletions=0, patch=patch)] if patch else []
    return Commit(
        sha=sha,
        author_email=email,
        author_login=login,
        authored_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        message="test commit",
        parents=parents,
        files=files,
    )


def _mapping(email_to_id):
    return {"mapping": email_to_id, "unassigned": []}


def test_reformat_only_scores_zero():
    # Same lines, different whitespace -> reformat_only
    patch = "-def foo(x): return x\n+def foo( x ): return x"
    c = _commit("aaa", "alice@test.com", patch)
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    assert len(scores) == 1
    assert scores[0].weighted_lines == 0.0
    assert "reformat_only" in scores[0].flags


def test_lockfile_scores_zero():
    patch = "\n".join([f"+line{i}" for i in range(100)])
    c = _commit("bbb", "alice@test.com", patch, path="package-lock.json")
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    assert scores[0].weighted_lines == 0.0


def test_comment_lines_weight():
    patch = "+# This is a comment explaining stuff\n+x = 1"
    c = _commit("ccc", "alice@test.com", patch)
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    # 0.3 (comment) + 1.0 (code) = 1.3
    assert abs(scores[0].weighted_lines - 1.3) < 0.01


def test_duplicate_lines_counted_once():
    base = "result = compute_something_important(input_data, config_params)"
    patch1 = "\n".join([f"+{base}"] * 5)
    patch2 = "\n".join([f"+{base}"] * 5)
    c1 = _commit("dup1", "alice@test.com", patch1)
    c2 = _commit("dup2", "alice@test.com", patch2)
    scores = score_commits(_activity([c1, c2]), _mapping({"alice@test.com": "m1"}))
    # First commit: line seen once -> 1.0. Second commit: same line -> 0 (duplicate)
    assert scores[0].weighted_lines > 0
    assert "duplicate_lines" in scores[1].flags
    assert scores[1].weighted_lines == 0.0


def test_per_commit_cap():
    # 400 unique meaningful lines should be capped at PER_COMMIT_CAP=300
    lines = "\n".join([f"+x_{i} = {i} * factor_coefficient" for i in range(400)])
    c = _commit("cap1", "alice@test.com", lines)
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    from src.gpa import config
    assert scores[0].weighted_lines == config.PER_COMMIT_CAP
    assert "capped" in scores[0].flags


def test_merge_commit_scores_zero():
    c = _commit("merge1", "alice@test.com", "+x = 1", parents=2)
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    assert scores[0].weighted_lines == 0.0
    assert "merge" in scores[0].flags


def test_bot_commit_scores_zero():
    c = _commit("bot1", "dependabot@github.com", "+x = 1", login="dependabot[bot]")
    scores = score_commits(_activity([c]), _mapping({"dependabot@github.com": None}))
    assert scores[0].weighted_lines == 0.0
    assert "bot" in scores[0].flags


def test_binary_no_patch_does_not_crash():
    fc = FileChange(path="image.png", additions=0, deletions=0, patch=None)
    c = Commit(
        sha="bin1", author_email="alice@test.com", author_login=None,
        authored_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        message="add image", parents=1, files=[fc],
    )
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    assert scores[0].weighted_lines == 0.0


def test_node_modules_ignored():
    patch = "\n".join([f"+line_{i} = important_function(x_{i})" for i in range(10)])
    c = _commit("node1", "alice@test.com", patch, path="node_modules/lib/index.js")
    scores = score_commits(_activity([c]), _mapping({"alice@test.com": "m1"}))
    assert scores[0].weighted_lines == 0.0
