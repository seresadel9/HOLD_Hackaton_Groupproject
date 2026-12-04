"""Generate synthetic repo fixtures for evals."""
from __future__ import annotations
import json
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "repos"
FIXTURES_DIR.mkdir(parents=True, exist_ok=True)

RNG = random.Random(42)

NOW = datetime(2024, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=14)
DEADLINE = NOW + timedelta(hours=72)


def _dt(offset_hours: float) -> str:
    return (START + timedelta(hours=offset_hours)).isoformat()


def _make_code_lines(n: int, prefix: str = "") -> str:
    templates = [
        "def {p}func_{i}(x):\n    return x * {i}",
        "class {p}Class{i}:\n    def method(self): pass",
        "result_{i} = compute_{p}value({i})",
        "if condition_{i}:\n    do_something_{p}_{i}()",
        "for item in {p}items_{i}:\n    process(item)",
    ]
    lines = []
    for i in range(n):
        t = templates[i % len(templates)].format(p=prefix, i=i)
        lines.append(t)
    return "\n".join(lines) + "\n"


def _commit(sha: str, email: str, login: str, offset_hours: float, code: str, path: str = "main.py", parents: int = 1) -> dict:
    added = [f"+{line}" for line in code.splitlines()]
    patch = "\n".join(added)
    return {
        "sha": sha,
        "author_email": email,
        "author_login": login,
        "authored_at": _dt(offset_hours),
        "message": f"commit {sha[:8]}",
        "parents": parents,
        "files": [{"path": path, "additions": len(added), "deletions": 0, "patch": patch}],
    }


_FILLER = re.compile(r"_func_\d+\(x\):")
_NUM = re.compile(r"\d+")


def _distinct_filler(data: dict) -> None:
    """Give each commit its own filler code. Identical filler in every commit made the
    duplicate-line filter mark honest commits as padding. Commits with removed lines
    (reformat cases) and non-filler noise are left exactly as generated."""
    for index, commit in enumerate(data["commits"]):
        base = (index + 1) * 100
        for f in commit["files"]:
            patch = f.get("patch") or ""
            lines = patch.splitlines()
            if not _FILLER.search(patch) or any(l.startswith("-") and not l.startswith("---") for l in lines):
                continue
            out, last = [], base
            for line in lines:
                if not line.startswith("+") or line.startswith("+++"):
                    out.append(line)
                    continue
                body = line[1:]
                if _NUM.search(body):
                    body = _NUM.sub(lambda m: str(int(m.group()) + base), body)
                    last = int(_NUM.findall(body)[-1])
                elif body.strip() == "def method(self): pass":
                    body = body.replace("method(", f"method_{last}(")
                elif body.strip() == "process(item)":
                    body = body.replace("process(", f"process_{last}(")
                out.append("+" + body)
            f["patch"] = "\n".join(out) + ("\n" if patch.endswith("\n") else "")


def _save(name: str, data: dict):
    _distinct_filler(data)
    path = FIXTURES_DIR / f"{name}.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"  wrote {path}")


# 1. even_4: four equal contributors
def make_even_4():
    commits = []
    for i, (email, login) in enumerate([
        ("alice@uni.edu", "alice"),
        ("bob@uni.edu", "bob"),
        ("carol@uni.edu", "carol"),
        ("dave@uni.edu", "dave"),
    ]):
        for j in range(5):
            sha = f"even4{i}{j:02d}{'0'*30}"[:40]
            code = _make_code_lines(10, prefix=f"{login}_")
            commits.append(_commit(sha, email, login, offset_hours=(i * 30 + j * 5), code=code))
    _save("even_4", {"repo": "demo/even_4", "commits": commits, "reviews": [], "truncated": False})


# 2. freerider: one member does ~5%
def make_freerider():
    commits = []
    members = [("alice@uni.edu", "alice"), ("bob@uni.edu", "bob"), ("carol@uni.edu", "carol"), ("dave@uni.edu", "dave")]
    for i, (email, login) in enumerate(members):
        # dave is the free rider
        n_commits = 1 if login == "dave" else 8
        for j in range(n_commits):
            sha = f"free{i}{j:02d}{'0'*30}"[:40]
            lines = 1 if login == "dave" else 15
            code = _make_code_lines(lines, prefix=f"{login}_")
            commits.append(_commit(sha, email, login, offset_hours=(i * 25 + j * 4), code=code))
    _save("freerider", {"repo": "demo/freerider", "commits": commits, "reviews": [], "truncated": False})


# 3. late_surge: slacker makes 70%+ of commits in last 48h
def make_late_surge():
    commits = []
    # alice does most work early
    for j in range(10):
        sha = f"surge_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 10, code=_make_code_lines(10, "alice_")))
    # bob does mostly late
    # 2 early, 10 late (last 48h = last 48h before NOW which is at hour 336 from START)
    total_hours = (NOW - START).total_seconds() / 3600  # 336
    for j in range(2):
        sha = f"surge_b_early{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=j * 10 + 20, code=_make_code_lines(2, "bob_")))
    for j in range(10):
        sha = f"surge_b_late{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=total_hours - 40 + j * 2, code=_make_code_lines(10, "bob_")))
    _save("late_surge", {"repo": "demo/late_surge", "commits": commits, "reviews": [], "truncated": False})


# 4. reformat_bomb: one member commits a whole-repo reformat
def make_reformat_bomb():
    commits = []
    # alice and bob do real work
    for j in range(5):
        sha = f"reform_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    for j in range(5):
        sha = f"reform_b{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=100 + j * 20, code=_make_code_lines(10, "bob_")))
    # carol's reformat: same lines, just changed indentation (whitespace normalises to same)
    original_lines = [f"def func_{i}(x): return x" for i in range(50)]
    reformatted_lines = [f"def func_{i}( x ): return x" for i in range(50)]
    patch_lines = [f"-{l}" for l in original_lines] + [f"+{l}" for l in reformatted_lines]
    sha = "reform_c_reformat" + "0" * 22
    commits.append({
        "sha": sha[:40],
        "author_email": "carol@uni.edu",
        "author_login": "carol",
        "authored_at": _dt(200),
        "message": "reformat",
        "parents": 1,
        "files": [{"path": "main.py", "additions": 50, "deletions": 50, "patch": "\n".join(patch_lines)}],
    })
    _save("reformat_bomb", {"repo": "demo/reformat_bomb", "commits": commits, "reviews": [], "truncated": False})


# 5. lockfile_dump: big package-lock.json commit
def make_lockfile_dump():
    commits = []
    for j in range(5):
        sha = f"lock_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    # bob adds 20k-line lockfile
    lock_lines = [f"+ \"package_{i}\": {{\"version\": \"1.0.{i}\"}}" for i in range(20000)]
    sha = "lock_bob_lockfile" + "0" * 22
    commits.append({
        "sha": sha[:40],
        "author_email": "bob@uni.edu",
        "author_login": "bob",
        "authored_at": _dt(100),
        "message": "add lockfile",
        "parents": 1,
        "files": [{"path": "package-lock.json", "additions": 20000, "deletions": 0, "patch": "\n".join(lock_lines)}],
    })
    _save("lockfile_dump", {"repo": "demo/lockfile_dump", "commits": commits, "reviews": [], "truncated": False})


# 6. comment_padding: member pads with comment lines
def make_comment_padding():
    commits = []
    for j in range(5):
        sha = f"comm_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    # bob writes mostly comments
    comment_code = "\n".join([f"# This is comment line {i} explaining what the code does" for i in range(50)])
    sha = "comm_bob_comments" + "0" * 22
    commits.append(_commit(sha[:40], "bob@uni.edu", "bob", offset_hours=80, code=comment_code))
    _save("comment_padding", {"repo": "demo/comment_padding", "commits": commits, "reviews": [], "truncated": False})


# 7. duplicate_padding: same lines pasted repeatedly
def make_duplicate_padding():
    commits = []
    for j in range(5):
        sha = f"dup_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    # bob pastes same lines 5 times
    base_line = "result = compute_something_important(input_data, config_params)"
    dup_code = "\n".join([base_line] * 20)
    sha = "dup_bob_paste1" + "0" * 25
    commits.append(_commit(sha[:40], "bob@uni.edu", "bob", offset_hours=80, code=dup_code))
    sha2 = "dup_bob_paste2" + "0" * 25
    commits.append(_commit(sha2[:40], "bob@uni.edu", "bob", offset_hours=90, code=dup_code))
    _save("duplicate_padding", {"repo": "demo/duplicate_padding", "commits": commits, "reviews": [], "truncated": False})


# 8. email_split: one person with two emails
def make_email_split():
    commits = []
    # alice uses two emails
    for j in range(4):
        sha = f"esplit_a1{j:02d}{'0'*29}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(8, "alice_")))
    for j in range(4):
        sha = f"esplit_a2{j:02d}{'0'*29}"[:40]
        commits.append(_commit(sha, "alice.personal@gmail.com", "alice", offset_hours=80 + j * 20, code=_make_code_lines(8, "alice_")))
    for j in range(6):
        sha = f"esplit_b{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=j * 20, code=_make_code_lines(8, "bob_")))
    _save("email_split", {"repo": "demo/email_split", "commits": commits, "reviews": [], "truncated": False})


# 9. bot_and_merge: dependabot and merge commits
def make_bot_and_merge():
    commits = []
    for j in range(6):
        sha = f"bot_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    for j in range(6):
        sha = f"bot_b{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=100 + j * 20, code=_make_code_lines(10, "bob_")))
    # dependabot commits
    for j in range(5):
        sha = f"bot_dep{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "dependabot@github.com", "dependabot[bot]", offset_hours=50 + j * 10, code="+ version: 1.0." + str(j)))
    # merge commits
    for j in range(3):
        sha = f"bot_merge{j:02d}{'0'*28}"[:40]
        c = _commit(sha, "alice@uni.edu", "alice", offset_hours=150 + j * 20, code="")
        c["parents"] = 2
        commits.append(c)
    _save("bot_and_merge", {"repo": "demo/bot_and_merge", "commits": commits, "reviews": [], "truncated": False})


# 10. two_person: N=2 with 70/30 split
def make_two_person():
    commits = []
    for j in range(10):
        sha = f"two_a{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "alice@uni.edu", "alice", offset_hours=j * 20, code=_make_code_lines(10, "alice_")))
    for j in range(4):
        sha = f"two_b{j:02d}{'0'*30}"[:40]
        commits.append(_commit(sha, "bob@uni.edu", "bob", offset_hours=j * 20 + 10, code=_make_code_lines(4, "bob_")))
    _save("two_person", {"repo": "demo/two_person", "commits": commits, "reviews": [], "truncated": False})


if __name__ == "__main__":
    print("Generating fixtures...")
    make_even_4()
    make_freerider()
    make_late_surge()
    make_reformat_bomb()
    make_lockfile_dump()
    make_comment_padding()
    make_duplicate_padding()
    make_email_split()
    make_bot_and_merge()
    make_two_person()
    print("Done.")
