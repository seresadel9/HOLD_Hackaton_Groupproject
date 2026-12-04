"""Squash-merged / large commits are scored fairly.  Owner: C (Mia), scoring owner A (Reina).

FINDING (Mia, 23:00): a squash-merged PR is one commit with many files. The old flat
300-per-commit cap discarded most of it, and files whose diff GitHub omits (patch=None)
scored 0, so the PR author looked like a free rider.
"""
from datetime import datetime, timezone

from src.gpa import config
from src.gpa.models import Commit, FileChange, RepoActivity
from src.gpa.tools.scoring import score_commits

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def lines(prefix, n):
    return "\n".join(f"+{prefix}_value_{i} = compute_{prefix}({i})" for i in range(n))


def score(files, message="work"):
    c = Commit(sha="s1", author_email="a@x.com", authored_at=NOW, message=message, files=files)
    return score_commits(RepoActivity(repo="team/app", commits=[c]), {"mapping": {"a@x.com": "m1"}})[0]


def test_squash_merge_of_many_files_is_not_capped_at_300():
    files = [FileChange(path=f"src/f{k}.py", additions=200, deletions=0, patch=lines(f"f{k}", 200))
             for k in range(5)]
    s = score(files, "C: email channel, tests (#12)")
    assert s.weighted_lines == 1000            # 5 x 200, previously capped to 300
    assert "squash_merge" in s.flags and "capped" not in s.flags


def test_single_giant_file_is_still_capped():
    s = score([FileChange(path="src/dump.py", additions=400, deletions=0, patch=lines("d", 400))])
    assert s.weighted_lines == config.PER_FILE_CAP
    assert "capped" in s.flags


def test_whole_commit_ceiling_still_bounds_many_file_dumps():
    files = [FileChange(path=f"gen/g{k}.py", additions=300, deletions=0, patch=lines(f"g{k}", 300))
             for k in range(15)]
    s = score(files)
    assert s.weighted_lines == config.PER_COMMIT_MAX
    assert "capped" in s.flags


def test_file_without_patch_is_estimated_not_zero():
    s = score([FileChange(path="evals/heldout_cases.json", additions=120, deletions=20, patch=None)])
    assert s.weighted_lines == 130             # 120 + 0.5 * 20
    assert "no_patch_estimate" in s.flags


def test_lockfile_without_patch_still_ignored():
    s = score([FileChange(path="package-lock.json", additions=5000, deletions=0, patch=None)])
    assert s.weighted_lines == 0
