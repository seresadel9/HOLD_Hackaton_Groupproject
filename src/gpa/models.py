from __future__ import annotations
from datetime import datetime
from typing import Literal
from pydantic import BaseModel


class Member(BaseModel):
    id: str
    name: str
    emails: list[str] = []
    github_login: str | None = None
    opted_in: bool = False
    acknowledged_report: bool = False
    deferrals_used: int = 0
    # False for a principal who is not an author of the repository (e.g. the sandbox
    # coordinator added for a public repo). Unscored members never enter share,
    # fair-share or deadline denominators.
    scored: bool = True


class FileChange(BaseModel):
    path: str
    additions: int
    deletions: int
    patch: str | None = None


class Commit(BaseModel):
    sha: str
    author_email: str
    author_login: str | None = None
    authored_at: datetime
    message: str
    parents: int = 1
    files: list[FileChange] = []


class Review(BaseModel):
    reviewer_login: str | None = None
    reviewer_email: str | None = None
    submitted_at: datetime


class RepoActivity(BaseModel):
    repo: str
    commits: list[Commit]
    reviews: list[Review] = []
    truncated: bool = False


class CommitScore(BaseModel):
    sha: str
    member_id: str | None = None
    weighted_lines: float
    flags: list[str] = []


class MemberStats(BaseModel):
    member_id: str
    score: float
    share: float
    fair_share: float
    ratio: float
    flagged_low: bool
    flags: list[str] = []


class Project(BaseModel):
    name: str
    start: datetime
    deadline: datetime
    members: list[Member]
    expected_total_score: float | None = None
