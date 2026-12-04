"""Repository content stops here: only numeric summaries enter the agent."""
import json
import os
import re
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from src.gpa import config
from src.gpa.models import Commit, FileChange, Member, Project, RepoActivity, Review
from src.gpa.storage.repository import ServiceError
from src.gpa.services.peer_checks import open_nudge_checks
from src.gpa.tools.deadline import check_deadline
from src.gpa.tools.identities import merge_identities
from src.gpa.tools.nudges import nudge_decision
from src.gpa.tools.scoring import score_commits
from src.gpa.tools.shares import compute_shares
from src.gpa.tools import survival

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "repos"
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def fixture_names():
    return sorted(p.stem for p in FIXTURES.glob("*.json"))


def fixture_activity(name):
    if name not in fixture_names():
        raise ServiceError("Unknown fixture.")
    return RepoActivity.model_validate_json((FIXTURES / f"{name}.json").read_text())


# Public-repo results are shared across sessions for a short time: one live analysis costs
# ~30 GitHub API calls, so without a cache a handful of visitors exhausts the server's quota.
_ACTIVITY_CACHE: dict[str, tuple[float, RepoActivity]] = {}


def _github_headers():
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    # Server-side token: a fine-grained token with no permissions (public read only).
    # It only raises the rate limit; it never grants access to private repositories,
    # and the public route still refuses repositories whose metadata says private.
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token and not token.startswith("your_"):
        headers["Authorization"] = f"Bearer {token}"
    return headers


def public_activity(repo):
    if not REPO_PATTERN.fullmatch(repo) or any(p in (".", "..") for p in repo.split("/")):
        raise ServiceError("Use a public GitHub repository in owner/name format.")
    key = repo.lower()
    cached = _ACTIVITY_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < config.GITHUB_CACHE_SECONDS:
        return cached[1].model_copy(deep=True)
    activity = _fetch_public_activity(repo)
    if len(_ACTIVITY_CACHE) >= config.GITHUB_CACHE_ENTRIES:
        _ACTIVITY_CACHE.pop(min(_ACTIVITY_CACHE, key=lambda k: _ACTIVITY_CACHE[k][0]))
    _ACTIVITY_CACHE[key] = (time.monotonic(), activity)
    return activity.model_copy(deep=True)


def _fetch_public_activity(repo):
    started = time.monotonic()
    base = f"https://api.github.com/repos/{repo}"
    with httpx.Client(timeout=config.PROVIDER_TIMEOUT_SECONDS, follow_redirects=False,
                      headers=_github_headers()) as client:
        def get(path, params=None):
            if time.monotonic() - started > config.TURN_TIMEOUT_SECONDS / 2:
                raise ServiceError("GitHub analysis timed out. Try a smaller repository.", 504)
            with client.stream("GET", base + path, params=params) as response:
                if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
                    raise ServiceError("GitHub rate limit reached for this demo server. "
                                       "Try a demo scenario, or retry in a few minutes.", 429)
                if response.status_code != 200:
                    raise ServiceError("GitHub unavailable, rate limited, or repository not public.", 502)
                chunks, total = [], 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > config.GITHUB_BODY_LIMIT:
                        raise ServiceError("Repository response exceeds the demo size limit.", 413)
                    chunks.append(chunk)
                return json.loads(b"".join(chunks))

        try:
            metadata = get("")
            if metadata.get("private"):
                raise ServiceError("Only public repositories are supported.")
            # Members are built from the commits we read, so a newest-N sample hides anyone who committed
            # earlier (and a zero-commit member entirely). Read every branch (work on unmerged branches
            # counts too), drop duplicates by SHA, keep the newest `limit`: up to MAX_COMMITS with a
            # GitHub token, the small sample without one (60 requests/hour unauthenticated). Details are
            # fetched in parallel. Caveat: a squash-merged branch's original commits are still on that
            # branch, so that work can be counted twice (shown as a UI limitation).
            limit = config.MAX_COMMITS if os.environ.get("GITHUB_TOKEN") else config.LIVE_COMMIT_LIMIT
            per_page = min(100, limit)
            branches = get("/branches", {"per_page": config.LIVE_BRANCH_LIMIT + 1})
            seen = {}
            for br in branches[:config.LIVE_BRANCH_LIMIT]:
                page, read = 1, 0
                while read < limit:
                    rows = get("/commits", {"sha": br["name"], "per_page": per_page, "page": page})
                    for item in rows:
                        seen.setdefault(item["sha"], item)
                    read += len(rows)
                    if len(rows) < per_page:
                        break
                    page += 1
            batch = sorted(seen.values(), key=lambda i: i["commit"]["author"]["date"], reverse=True)[:limit]
            incomplete = len(seen) > limit or len(branches) > config.LIVE_BRANCH_LIMIT
            commits, reviews = [], []
            with ThreadPoolExecutor(max_workers=config.GITHUB_FETCH_WORKERS) as pool:
                details = list(pool.map(lambda item: get("/commits/" + item["sha"]), batch))
            for item, detail in zip(batch, details):
                author = item["commit"]["author"]
                files = detail.get("files", [])
                incomplete |= len(files) >= 300 or any("patch" not in f for f in files)
                commits.append(Commit(
                    sha=item["sha"], author_email=author.get("email", ""),
                    author_login=(item.get("author") or {}).get("login"),
                    authored_at=datetime.fromisoformat(author["date"].replace("Z", "+00:00")),
                    message="", parents=len(item.get("parents", [])),
                    files=[FileChange(path=f["filename"], additions=f.get("additions", 0),
                                      deletions=f.get("deletions", 0), patch=f.get("patch")) for f in files],
                ))
            # Reviews are bounded too; the UI labels this as a sample, not a full audit.
            prs = get("/pulls", {"state": "all", "per_page": config.LIVE_REVIEW_PR_LIMIT})
            for pr in prs:
                for rev in get(f"/pulls/{pr['number']}/reviews", {"per_page": 30}):
                    if rev.get("submitted_at"):
                        reviews.append(Review(reviewer_login=(rev.get("user") or {}).get("login"),
                                              submitted_at=datetime.fromisoformat(
                                                  rev["submitted_at"].replace("Z", "+00:00"))))
            return RepoActivity(repo=repo, commits=commits, reviews=reviews, truncated=incomplete)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ServiceError("GitHub returned an unavailable or invalid response.", 502) from exc


# Blame counts per public repo (e-mail -> surviving lines), cached like the activity above:
# one survival run clones the repository.
_SURVIVAL_CACHE: dict[str, tuple[float, dict]] = {}


def _repo_size_kb(repo):
    r = httpx.get(f"https://api.github.com/repos/{repo}", headers=_github_headers(), timeout=10)
    r.raise_for_status()
    meta = r.json()
    if meta.get("private"):
        raise ServiceError("Only public repositories are supported.", 400)
    return meta.get("size", 0)


def _blame_public(repo):
    key = repo.lower()
    cached = _SURVIVAL_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < config.GITHUB_CACHE_SECONDS:
        return cached[1]
    if _repo_size_kb(repo) > config.SURVIVAL_MAX_REPO_KB:
        raise ServiceError("Repository is too large for code survival (limit 50 MB).")
    with tempfile.TemporaryDirectory(prefix="fairshare-") as tmp:
        blame = survival.blame_lines(survival.clone_public(repo, tmp, timeout=config.SURVIVAL_CLONE_SECONDS),
                                     budget_seconds=config.SURVIVAL_BLAME_SECONDS)
    if len(_SURVIVAL_CACHE) >= config.GITHUB_CACHE_ENTRIES:
        _SURVIVAL_CACHE.pop(min(_SURVIVAL_CACHE, key=lambda k: _SURVIVAL_CACHE[k][0]))
    _SURVIVAL_CACHE[key] = (time.monotonic(), blame)
    return blame


def code_survival(request, members):
    """Who wrote the code still in HEAD. Extra evidence only: never changes the scores,
    and never fails the analysis (it reports why it is unavailable instead)."""
    try:
        if request.repo:
            blame = _blame_public(request.repo)
        elif request.fixture == survival.DEMO_FIXTURE:
            blame = survival.demo_blame()
        else:
            return survival.unavailable("This demo scenario has no real git history. "
                                        "Try the code_survival scenario or a public repository.")
        return survival.survival_shares(blame, members)
    except ServiceError as exc:
        return survival.unavailable(str(exc))
    except FileNotFoundError:
        return survival.unavailable("git is not installed on this server.")
    except subprocess.TimeoutExpired:
        return survival.unavailable("Cloning the repository took too long.")
    except (subprocess.CalledProcessError, httpx.HTTPError, OSError, ValueError):
        return survival.unavailable("Could not read the repository history.")


def members_for(activity):
    groups = {}
    for c in activity.commits:
        if "[bot]" in (c.author_login or "") or "dependabot" in c.author_email.lower():
            continue
        key = c.author_login or c.author_email
        if key not in groups and len(groups) >= config.PROJECT_MEMBER_LIMIT:
            continue
        entry = groups.setdefault(key, {"login": c.author_login, "emails": set()})
        entry["emails"].add(c.author_email)
    # A teammate who only reviewed pull requests is still a teammate: without this they vanished
    # from the roster and their review credit (shares.py adds it by login) was dropped.
    for r in activity.reviews:
        login = r.reviewer_login
        if not login or "[bot]" in login or login in groups:
            continue
        if any(v["login"] == login for v in groups.values()) or len(groups) >= config.PROJECT_MEMBER_LIMIT:
            continue
        groups[login] = {"login": login, "emails": set()}
    if not groups:
        return [Member(id="m1", name="Coordinator", opted_in=True)]
    return [Member(id=f"m{i+1}", name=(v["login"] or f"Contributor {i+1}")[:80],
                   github_login=v["login"], emails=sorted(v["emails"]), opted_in=True)
            for i, (_, v) in enumerate(sorted(groups.items()))]


def initial_project():
    activity = fixture_activity(config.SANDBOX_FIXTURE_DEFAULT)
    members = members_for(activity)
    now = datetime.now(timezone.utc)
    return Project(name="My FairShare sandbox", start=now - timedelta(days=14),
                   deadline=now + timedelta(hours=72), members=members).model_dump(mode="json")


def analyze(store, ctx, request):
    store.begin_analysis(ctx)
    try:
        activity = public_activity(request.repo) if request.repo else fixture_activity(request.fixture)
        old = store.project(ctx)
        members = members_for(activity)
        authors = [{"id": m.id, "name": m.name} for m in members if m.github_login or m.emails]
        chosen = {t.lower() for t in request.team} if request.repo else set()
        if chosen:
            # The coordinator picked the team (QA F3 fix): only those authors are scored, flagged
            # or asked about. Everyone else in the sample is left out of the shares entirely.
            for m in members:
                keys = {(m.github_login or "").lower(), m.name.lower(), *(e.lower() for e in m.emails)}
                m.scored = bool(keys & chosen)
            if not any(m.scored for m in members):
                raise ServiceError("None of the chosen team members are authors in this repository sample.", 400)
        # Keep the principal and counters stable even if a scenario has fewer authors.
        old_counts = {m["id"]: m.get("deferrals_used", 0) for m in old["data"]["members"]}
        if ctx.member_id not in {m.id for m in members}:
            # The coordinator is a principal, not an author: never a phantom 0% teammate.
            members.append(Member(id=ctx.member_id, name="Coordinator", opted_in=True, scored=False))
        for m in members:
            m.deferrals_used = old_counts.get(m.id, 0)
        now = datetime.now(timezone.utc)
        if not request.repo and activity.commits:
            latest = max(c.authored_at for c in activity.commits)
            shift = now - latest - timedelta(hours=2)
            activity = activity.model_copy(deep=True)
            for commit in activity.commits:
                commit.authored_at += shift
            for review in activity.reviews:
                review.submitted_at += shift
        project = Project(name=request.repo or f"Demo: {request.fixture}",
                          start=now - timedelta(days=14),
                          deadline=now + timedelta(hours=request.hours_left), members=members)
        mapping = merge_identities([(c.author_email, c.author_login) for c in activity.commits], members)
        scores = score_commits(activity, mapping)
        stats = compute_shares(scores, activity, members, now)
        public = bool(request.repo) and not chosen
        if public:
            # A public repository's authors are not a confirmed student team (drive-by contributors,
            # maintainers, bots): never flag or name them as behind, never open check-ins about them.
            for s in stats:
                s.flagged_low = False
                s.flags = []
        deadline = check_deadline(project, stats, now)
        counts = Counter(s.member_id for s in scores)
        snapshot = {
            "analyzed_at": now.isoformat(), "source": "github_sample" if request.repo else "synthetic",
            "total_commits": len(scores), "truncated": activity.truncated,
            "unassigned_count": len(mapping["unassigned"]),
            "noise": dict(Counter(flag for s in scores for flag in s.flags)),
            "stats": [{**s.model_dump(), "commits": counts[s.member_id]} for s in stats],
            "scores": [s.model_dump() for s in scores],
            "deadline": deadline,
            "survival": code_survival(request, members),
            "nudges": {s.member_id: nudge_decision(next(m for m in members if m.id == s.member_id),
                                                s, deadline, [], now) for s in stats},
            "team_confirmed": not public,
            # Public repos: every author in the sample and whether the coordinator chose them.
            "authors": [{**a, "in_team": next(m.scored for m in members if m.id == a["id"])}
                        for a in authors] if request.repo else [],
            "alert_ratio": config.NUDGE_THRESHOLD,
            "deadline_passed": deadline["deadline_passed"],
            "limitations": ("These are repository authors, not a confirmed team: FairShare shows their shares "
                            "but flags nobody and opens no check-ins until the coordinator chooses the team. "
                            if public else
                            f"Team chosen by the coordinator: {sum(m.scored for m in members if m.github_login or m.emails)}"
                            f" of {len(authors)} authors in the sample; other authors are not counted. "
                            if chosen else "") +
                           "Git activity is not total effort. Public repositories use a bounded recent sample. "
                           "Author matching and equal shares should be reviewed by the coordinator.",
        }
        store.finish_analysis(ctx, project.model_dump(mode="json"), snapshot)
        # Teammates confirm before any nudge is drafted (see services/peer_checks.py).
        try:
            snapshot["peer_checks_opened"] = len(open_nudge_checks(store, ctx, members, stats, deadline))
        except ServiceError:
            # The saved analysis stays valid even if the open-check limit is reached.
            snapshot["peer_checks_opened"] = 0
        store.trace(ctx, {"skill": "audit-repo", "mode": "deterministic", "steps": [
            {"tool": "fetch_repo_activity", "transport": "local",
             "output": {"commits": len(scores), "truncated": activity.truncated}},
            {"tool": "merge_identities", "transport": "local",
             "output": {"assigned": len(mapping["mapping"]), "unassigned_count": len(mapping["unassigned"])}},
            {"tool": "score_commits", "transport": "local", "output": snapshot["noise"]},
            {"tool": "compute_shares", "transport": "local", "output": snapshot["stats"]},
            {"tool": "check_deadline", "transport": "local", "output": deadline},
        ]})
        return snapshot
    except ServiceError:
        # Unknown repository, GitHub down or rate limited: nothing was analysed, so no quota is spent.
        store.finish_analysis(ctx, refund=True)
        raise
    except BaseException:
        store.finish_analysis(ctx)
        raise
