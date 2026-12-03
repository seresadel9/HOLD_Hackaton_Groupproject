from __future__ import annotations
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
import httpx
from src.gpa.models import RepoActivity, Commit, Review, FileChange
from src.gpa import config

_REPO_RE = re.compile(r"^[\w.\-]+/[\w.\-]+$")
_FIXTURES_DIR = Path(__file__).parent.parent.parent.parent / "fixtures" / "repos"

_GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


def _auth_headers() -> dict:
    token = os.environ.get("GITHUB_TOKEN") or ""
    if token:
        return {**_GITHUB_HEADERS, "Authorization": f"Bearer {token}"}
    return _GITHUB_HEADERS


def _parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch_repo_activity(
    repo: str = "",
    since: datetime | None = None,
    demo_fixture: str | None = None,
) -> dict:
    if demo_fixture:
        path = _FIXTURES_DIR / f"{demo_fixture}.json"
        if not path.exists():
            return {"error": f"Fixture not found: {demo_fixture}"}
        data = json.loads(path.read_text(encoding="utf-8"))
        activity = RepoActivity.model_validate(data)
        return activity.model_dump(mode="json")

    if not _REPO_RE.match(repo):
        return {"error": "Invalid repo format. Use owner/name"}

    headers = _auth_headers()
    commits: list[Commit] = []
    truncated = False

    try:
        with httpx.Client(timeout=15) as client:
            page = 1
            while len(commits) < config.MAX_COMMITS:
                params: dict = {"per_page": 100, "page": page}
                if since:
                    params["since"] = since.isoformat()
                resp = client.get(
                    f"https://api.github.com/repos/{repo}/commits",
                    headers=headers,
                    params=params,
                )
                if resp.status_code == 403:
                    return {"error": "GitHub API rate limit exceeded. Set GITHUB_TOKEN for higher limits."}
                if resp.status_code == 429:
                    return {"error": "GitHub API rate limited. Try again later or set GITHUB_TOKEN."}
                if resp.status_code == 404:
                    return {"error": f"Repo not found: {repo}"}
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break

                for c in batch:
                    if len(commits) >= config.MAX_COMMITS:
                        truncated = True
                        break
                    sha = c["sha"]
                    author = c.get("author") or {}
                    login = author.get("login")
                    commit_data = c.get("commit", {})
                    author_data = commit_data.get("author", {})
                    email = author_data.get("email", "")
                    authored_at_str = author_data.get("date", "")
                    message = commit_data.get("message", "")
                    parents = len(c.get("parents", []))

                    # fetch commit detail for files
                    files: list[FileChange] = []
                    try:
                        detail_resp = client.get(
                            f"https://api.github.com/repos/{repo}/commits/{sha}",
                            headers=headers,
                        )
                        if detail_resp.status_code == 200:
                            detail = detail_resp.json()
                            for f in detail.get("files", []):
                                files.append(FileChange(
                                    path=f["filename"],
                                    additions=f.get("additions", 0),
                                    deletions=f.get("deletions", 0),
                                    patch=f.get("patch"),
                                ))
                    except Exception:
                        pass

                    try:
                        authored_at = _parse_dt(authored_at_str) if authored_at_str else datetime.now(timezone.utc)
                    except ValueError:
                        authored_at = datetime.now(timezone.utc)

                    commits.append(Commit(
                        sha=sha,
                        author_email=email,
                        author_login=login,
                        authored_at=authored_at,
                        message=message,
                        parents=parents,
                        files=files,
                    ))

                page += 1
                if len(batch) < 100:
                    break

            # reviews (best effort)
            reviews: list[Review] = []
            try:
                pr_resp = client.get(
                    f"https://api.github.com/repos/{repo}/pulls",
                    headers=headers,
                    params={"state": "all", "per_page": 50},
                )
                if pr_resp.status_code == 200:
                    for pr in pr_resp.json():
                        pr_num = pr["number"]
                        try:
                            rev_resp = client.get(
                                f"https://api.github.com/repos/{repo}/pulls/{pr_num}/reviews",
                                headers=headers,
                            )
                            if rev_resp.status_code == 200:
                                for r in rev_resp.json():
                                    reviewer = r.get("user", {}) or {}
                                    submitted_at_str = r.get("submitted_at", "")
                                    try:
                                        submitted_at = _parse_dt(submitted_at_str) if submitted_at_str else datetime.now(timezone.utc)
                                    except ValueError:
                                        submitted_at = datetime.now(timezone.utc)
                                    reviews.append(Review(
                                        reviewer_login=reviewer.get("login"),
                                        reviewer_email=None,
                                        submitted_at=submitted_at,
                                    ))
                        except Exception:
                            pass
            except Exception:
                pass

    except httpx.TimeoutException:
        return {"error": "GitHub API request timed out"}
    except httpx.HTTPStatusError as e:
        return {"error": f"GitHub API error: {e.response.status_code}"}

    activity = RepoActivity(repo=repo, commits=commits, reviews=reviews, truncated=truncated)
    return activity.model_dump(mode="json")
