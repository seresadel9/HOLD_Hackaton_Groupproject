"""Wire contracts. Identity and mode are always resolved by the server."""
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from src.gpa import config


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class RequestContext(StrictModel):
    project_id: str
    member_id: str
    session_hash: str
    role: Literal["coordinator", "member"] = "coordinator"
    mode: Literal["sandbox", "live"] = "sandbox"


class AnalysisInput(StrictModel):
    fixture: str = config.SANDBOX_FIXTURE_DEFAULT
    repo: str = Field(default="", max_length=150)
    hours_left: int = Field(default=72, ge=0, le=336)
    # GitHub logins of the confirmed team for a real repository. Empty = unconfirmed authors only.
    team: list[str] = Field(default_factory=list, max_length=config.PROJECT_MEMBER_LIMIT)

    @field_validator("team")
    @classmethod
    def team_logins(cls, value):
        """Accept "@name", "github.com/name" or "name"; drop blanks and duplicates (case-insensitive)."""
        out, seen = [], set()
        for raw in value:
            login = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", str(raw).strip(), flags=re.I)
            login = login.strip("/").lstrip("@").strip()
            if not login:
                continue
            if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
                raise ValueError(f"'{login[:40]}' is not a GitHub username")
            if login.lower() not in seen:
                seen.add(login.lower())
                out.append(login)
        return out

    @field_validator("repo")
    @classmethod
    def owner_name(cls, value):
        """Accept a pasted URL (https://github.com/owner/name, .git, /tree/main, ...) as owner/name."""
        value = value.strip()
        value = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", value, flags=re.I)
        parts = [p for p in value.split("/") if p][:2]
        if len(parts) == 2 and parts[1].lower().endswith(".git"):
            parts[1] = parts[1][:-4]
        return "/".join(parts) if len(parts) == 2 else value


class MessageInput(StrictModel):
    text: str = Field(min_length=1, max_length=config.MESSAGE_MAX_CHARS)
    client_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Message must not be blank")
        return value.strip()


class ContextConfirmation(StrictModel):
    summary: str = Field(min_length=1, max_length=config.NOTE_MAX_CHARS)
    share: bool = False


class ActionInput(StrictModel):
    member_id: str = Field(max_length=100)


class ApprovalInput(StrictModel):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class ActionEdit(StrictModel):
    body: str = Field(min_length=1, max_length=config.MESSAGE_MAX_CHARS)


class DeferralInput(StrictModel):
    requested_hours: int = Field(ge=1, le=168)
    reason_category: Literal["exam", "illness", "other_course", "family", "none"] = "none"


class NoteInput(StrictModel):
    summary: str = Field(min_length=1, max_length=config.NOTE_MAX_CHARS)
    category: Literal["blocker", "availability", "off_git_work", "other"] = "other"


class AgentReply(StrictModel):
    text: str
    mode: Literal["llm", "deterministic", "fallback"]
    skill: str
    decision: dict | None = None
    trace_id: str
    context_note_ids: list[str] = Field(default_factory=list)
    warning: str | None = None


class VoteInput(StrictModel):
    vote: bool


class ClaimCheckInput(StrictModel):
    note_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9a-f]+$")
