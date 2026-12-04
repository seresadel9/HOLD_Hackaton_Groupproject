from __future__ import annotations
import re
from collections import Counter
from src.gpa.models import RepoActivity, CommitScore, FileChange
from src.gpa import config

_IGNORE_PATHS = re.compile(
    r"(^|/)("
    r"package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Pipfile\.lock"
    r"|[^/]+\.lock"
    r"|node_modules/|vendor/|dist/|build/|\.next/|__pycache__/"
    r")|(\.(min\.js|min\.css|map|png|jpg|jpeg|gif|svg|ico|woff|woff2|ttf|eot|otf|pdf|bin|exe|zip|tar|gz)$)"
)

_IGNORE_DIRS = re.compile(r"(^|/)(node_modules|vendor|dist|build|\.next|__pycache__)/")

_COMMENT_RE = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")
_SYMBOL_ONLY_RE = re.compile(r"^[\W_]+$")

_BOT_LOGIN_RE = re.compile(r"\[bot\]$")
# GitHub squash-merge messages end with "(#123)"; informational flag only.
_SQUASH_RE = re.compile(r"\(#\d+\)\s*$", re.M)
_BOT_EMAIL_RE = re.compile(r"dependabot")


def _is_ignored_path(path: str) -> bool:
    if _IGNORE_DIRS.search(path):
        return True
    if _IGNORE_PATHS.search(path):
        return True
    return False


def _normalise(line: str) -> str:
    return "".join(line.split())


def _is_meaningful(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if _SYMBOL_ONLY_RE.match(s):
        return False
    return True


def _is_comment(line: str) -> bool:
    return bool(_COMMENT_RE.match(line))


def score_commits(activity: RepoActivity, mapping: dict) -> list[CommitScore]:
    id_map: dict[str, str | None] = mapping.get("mapping", {})
    # per-author set of normalised added lines for duplicate detection
    seen_lines: dict[str, set[str]] = {}
    results: list[CommitScore] = []

    for commit in activity.commits:
        flags: list[str] = []

        # skip bots
        login = commit.author_login or ""
        email = commit.author_email or ""
        if _BOT_LOGIN_RE.search(login) or _BOT_EMAIL_RE.search(email):
            results.append(CommitScore(sha=commit.sha, member_id=None, weighted_lines=0.0, flags=["bot"]))
            continue

        # skip merge commits
        if commit.parents > 1:
            results.append(CommitScore(sha=commit.sha, member_id=None, weighted_lines=0.0, flags=["merge"]))
            continue

        member_id = mapping.get("by_login", {}).get(login.lower()) or id_map.get(email)
        if member_id not in seen_lines:
            seen_lines[member_id] = set()
        author_seen = seen_lines[member_id]

        total_weight = 0.0
        comment_lines = 0
        total_meaningful = 0

        for fc in commit.files:
            if _is_ignored_path(fc.path):
                if "lockfile" not in flags:
                    flags.append("lockfile")
                continue

            patch = fc.patch
            if patch is None:
                # GitHub omits the diff for very large files/commits. Skipping them scored real
                # work as 0 (e.g. a squash-merged PR). Estimate from the line counts instead,
                # capped like any other file; duplicate/comment filters can't run without a patch.
                estimate = min(fc.additions + 0.5 * fc.deletions, config.PER_FILE_CAP)
                if estimate > 0:
                    total_weight += estimate
                    if "no_patch_estimate" not in flags:
                        flags.append("no_patch_estimate")
                    if estimate >= config.PER_FILE_CAP and "capped" not in flags:
                        flags.append("capped")
                continue

            is_ipynb = fc.path.endswith(".ipynb")

            added: list[str] = []
            removed: list[str] = []
            for line in patch.splitlines():
                if line.startswith("+") and not line.startswith("+++"):
                    added.append(line[1:])
                elif line.startswith("-") and not line.startswith("---"):
                    removed.append(line[1:])

            # reformat-only detection
            norm_added = Counter(_normalise(l) for l in added if _normalise(l))
            norm_removed = Counter(_normalise(l) for l in removed if _normalise(l))
            if norm_added == norm_removed and norm_added:
                flags.append("reformat_only")
                continue

            file_weight = 0.0
            for line in added:
                if not _is_meaningful(line):
                    continue
                total_meaningful += 1
                norm = _normalise(line)
                if len(norm) >= 10 and norm in author_seen:
                    flags.append("duplicate_lines") if "duplicate_lines" not in flags else None
                    continue
                if len(norm) >= 10:
                    author_seen.add(norm)
                w = config.COMMENT_LINE_WEIGHT if _is_comment(line) else 1.0
                if _is_comment(line):
                    comment_lines += 1
                file_weight += w

            # half-weight for removed meaningful lines
            for line in removed:
                if _is_meaningful(line):
                    file_weight += 0.5 * (config.COMMENT_LINE_WEIGHT if _is_comment(line) else 1.0)

            if is_ipynb:
                file_weight *= config.IPYNB_WEIGHT

            # Cap per FILE, not per commit: a squash-merged PR is many files of real work in one
            # commit, and a flat 300-per-commit cap threw most of it away. One giant dumped file
            # is still capped exactly as before.
            if file_weight > config.PER_FILE_CAP:
                file_weight = config.PER_FILE_CAP
                if "capped" not in flags:
                    flags.append("capped")

            total_weight += file_weight

        if total_meaningful > 0 and comment_lines / total_meaningful > 0.6:
            if "comment_heavy" not in flags:
                flags.append("comment_heavy")

        # Looser whole-commit ceiling so one commit dumping many junk files is still bounded.
        if total_weight > config.PER_COMMIT_MAX:
            total_weight = config.PER_COMMIT_MAX
            if "capped" not in flags:
                flags.append("capped")

        if _SQUASH_RE.search(commit.message or "") and "squash_merge" not in flags:
            flags.append("squash_merge")

        results.append(CommitScore(sha=commit.sha, member_id=member_id, weighted_lines=total_weight, flags=flags))

    return results

