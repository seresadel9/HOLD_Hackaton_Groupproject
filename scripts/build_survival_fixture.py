"""Regenerate fixtures/repos/code_survival.json from the demo git history in tools/survival.py.

    python scripts/build_survival_fixture.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.gpa.tools.survival import DEMO_AUTHORS, DEMO_BLAME_FILE, blame_lines, build_demo_repo

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "repos" / "code_survival.json"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def main():
    login = {email: name for name, email in DEMO_AUTHORS.items()}
    with tempfile.TemporaryDirectory() as d:
        repo = build_demo_repo(d)
        DEMO_BLAME_FILE.parent.mkdir(parents=True, exist_ok=True)
        DEMO_BLAME_FILE.write_text(json.dumps(blame_lines(repo), indent=2, sort_keys=True) + "\n")
        commits = []
        for line in git(repo, "log", "--reverse", "--format=%H|%ae|%aI|%P").splitlines():
            sha, email, date, parents = line.split("|")
            files = []
            for stat in git(repo, "show", "--format=", "--numstat", sha).splitlines():
                add, delete, path = stat.split("\t")
                diff = git(repo, "show", "--format=", "-U3", sha, "--", path)
                patch = diff[diff.index("@@"):] if "@@" in diff else None
                files.append({"path": path, "additions": int(add), "deletions": int(delete), "patch": patch})
            commits.append({"sha": sha, "author_email": email, "author_login": login[email],
                            "authored_at": date, "message": "", "parents": len(parents.split()),
                            "files": files})
    OUT.write_text(json.dumps({"repo": "demo/code_survival", "commits": commits, "reviews": [],
                               "truncated": False}, indent=2) + "\n")
    print(f"wrote {OUT} ({len(commits)} commits) and {DEMO_BLAME_FILE.name}")


if __name__ == "__main__":
    main()
