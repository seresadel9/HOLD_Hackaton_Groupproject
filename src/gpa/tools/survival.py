"""Code survival: who wrote the lines that are still in the final code.  Owner: A.

Line counts reward activity: code that was later deleted, whitespace-only reformatting,
moving files and copy-pasting a teammate's code all add lines. `git blame -w -M -C -C`
on HEAD credits each surviving line to the commit that really introduced it:
  -w     ignore whitespace changes (reindenting does not take over a line)
  -M     follow lines moved inside a file
  -C -C  follow lines moved or copied from other files (moving or copy-pasting is not authorship)

This is extra evidence next to the line-based score. It never changes that score.
Only numbers come out of here: no code, file contents or commit messages.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

from src.gpa.tools.identities import merge_identities
from src.gpa.tools.scoring import _is_ignored_path, _is_meaningful

DEMO_FIXTURE = "code_survival"
# Real `git blame` output for the demo history, recorded by scripts/build_survival_fixture.py.
# Used only when the server has no git binary; tests check it equals a live run.
DEMO_BLAME_FILE = Path(__file__).resolve().parents[3] / "fixtures" / "survival" / "code_survival_blame.json"
REPO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.][A-Za-z0-9_.-]*$")
MAX_FILES = 200
BLAME_TIMEOUT = 5
CLONE_TIMEOUT = 20

# Never prompt, never read the user's or system git config, never follow file:// or submodules.
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ASKPASS": "true", "LC_ALL": "C"}
_SAFE = ["-c", "protocol.file.allow=never", "-c", "core.hooksPath=" + os.devnull]


def _git(args, cwd=None, timeout=BLAME_TIMEOUT, env=None):
    return subprocess.run(["git", *_SAFE, *args], cwd=cwd, timeout=timeout, check=True,
                          capture_output=True, env={**os.environ, **_GIT_ENV, **(env or {})})


def clone_public(repo: str, dest: str | Path, timeout: int = CLONE_TIMEOUT) -> Path:
    """Clone a public GitHub repo with full history (blame needs it) into dest."""
    if not REPO_PATTERN.match(repo) or repo.split("/")[1] in (".", ".."):
        raise ValueError("invalid repository name")
    dest = Path(dest) / "repo"
    _git(["clone", "--quiet", "--no-tags", "--single-branch", "--no-recurse-submodules",
          f"https://github.com/{repo}.git", str(dest)], timeout=timeout)
    return dest


def _text_files(repo_dir: Path) -> list[str]:
    # -I skips binary files; the empty pattern lists every non-empty text file in HEAD.
    out = _git(["grep", "-I", "--name-only", "-e", "", "HEAD", "--"], cwd=repo_dir, timeout=BLAME_TIMEOUT)
    files = [line.split(":", 1)[1] for line in out.stdout.decode("utf-8", "replace").splitlines() if ":" in line]
    return [f for f in files if not _is_ignored_path(f)]


def blame_lines(repo_dir: str | Path, *, max_files: int = MAX_FILES, budget_seconds: float = 20) -> dict:
    """Count surviving meaningful lines in HEAD per author e-mail."""
    repo_dir = Path(repo_dir)
    stop = time.monotonic() + budget_seconds
    files = _text_files(repo_dir)
    truncated = len(files) > max_files
    counts: Counter[str] = Counter()
    logins: dict[str, str | None] = {}
    blamed = 0
    for path in files[:max_files]:
        if time.monotonic() > stop:
            truncated = True
            break
        try:
            out = _git(["blame", "-w", "-M", "-C", "-C", "--line-porcelain", "HEAD", "--", path],
                       cwd=repo_dir).stdout.decode("utf-8", "replace")
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            truncated = True
            continue
        blamed += 1
        mail = ""
        for line in out.splitlines():
            if line.startswith("author-mail "):
                mail = line[len("author-mail "):].strip().strip("<>")
            elif line.startswith("\t") and _is_meaningful(line[1:]):
                counts[mail] += 1
    return {"lines": dict(counts), "files": blamed, "truncated": truncated}


def survival_shares(blame: dict, members) -> dict:
    """Map blamed e-mails to members and turn counts into shares (scored members only)."""
    authors = [(email, None) for email in blame["lines"]]
    mapping = merge_identities(authors, members)["mapping"]
    scored = {m.id for m in members if getattr(m, "scored", True)}
    per_member = Counter()
    unassigned = 0
    for email, n in blame["lines"].items():
        mid = mapping.get(email)
        if mid in scored:
            per_member[mid] += n
        else:
            unassigned += n
    total = sum(per_member.values())
    return {
        "available": True,
        "members": {mid: {"lines": per_member.get(mid, 0),
                          "share": round(per_member.get(mid, 0) / total, 4) if total else 0.0}
                    for mid in sorted(scored)},
        "total_lines": total, "unassigned_lines": unassigned,
        "files": blame["files"], "truncated": blame["truncated"],
        "method": "git blame -w -M -C -C on HEAD, meaningful lines only",
    }


def unavailable(reason: str) -> dict:
    return {"available": False, "reason": reason}


# ---- Demo repository -------------------------------------------------------------------
# A tiny real git history for the sandbox, so the video can show survival without network.

DEMO_AUTHORS = {
    "alice": "alice@uni.edu", "bob": "bob@uni.edu", "carol": "carol@uni.edu", "dave": "dave@uni.edu",
}

_ALICE = '''def load_scores(path):
    with open(path) as handle:
        rows = [line.split(",") for line in handle]
    return {name: float(score) for name, score in rows}


def average(scores):
    values = list(scores.values())
    return sum(values) / len(values)


def top_student(scores):
    best = max(scores, key=scores.get)
    return best, scores[best]
'''

_SCRATCH = "\n".join(f"debug_value_{i} = compute_debug_metric({i}, verbose=True)" for i in range(12)) + "\n"

_DAVE = '''def top_student(scores):
    best = max(scores, key=scores.get)
    return best, scores[best]


def report(scores):
    name, score = top_student(scores)
    lines = [f"Top: {name} ({score:.1f})"]
    lines.append(f"Average: {average(scores):.1f}")
    return "\\n".join(lines)
'''

DEMO_STEPS = [
    ("alice", "2026-11-20T10:00:00+00:00", "add scoring helpers", {"grades.py": _ALICE}, []),
    ("bob", "2026-11-21T10:00:00+00:00", "reformat", {"grades.py": _ALICE.replace("    ", "\t")}, []),
    ("carol", "2026-11-22T10:00:00+00:00", "experiments", {"scratch.py": _SCRATCH}, []),
    ("carol", "2026-11-23T10:00:00+00:00", "remove experiments", {}, ["scratch.py"]),
    ("dave", "2026-11-24T10:00:00+00:00", "add report", {"report.py": _DAVE}, []),
]


def build_demo_repo(dest: str | Path) -> Path:
    """alice writes the code; bob only reindents it; carol adds code that is later deleted;
    dave copies one of alice's functions and writes a small report on top of it."""
    repo = Path(dest) / "demo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(["init", "--quiet", "-b", "main"], cwd=repo)
    for who, when, message, writes, deletes in DEMO_STEPS:
        for name, text in writes.items():
            (repo / name).write_text(text)
        for name in deletes:
            _git(["rm", "--quiet", name], cwd=repo)
        _git(["add", "-A"], cwd=repo)
        env = {"GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": DEMO_AUTHORS[who], "GIT_AUTHOR_DATE": when,
               "GIT_COMMITTER_NAME": who, "GIT_COMMITTER_EMAIL": DEMO_AUTHORS[who], "GIT_COMMITTER_DATE": when}
        _git(["commit", "--quiet", "-m", message], cwd=repo, env=env)
    return repo


def demo_blame() -> dict:
    """Blame the demo history live; without git on the server, use the recorded real run."""
    import json
    import tempfile
    try:
        with tempfile.TemporaryDirectory(prefix="fairshare-") as tmp:
            return blame_lines(build_demo_repo(tmp))
    except FileNotFoundError:
        if not DEMO_BLAME_FILE.exists():
            raise
        return json.loads(DEMO_BLAME_FILE.read_text())
