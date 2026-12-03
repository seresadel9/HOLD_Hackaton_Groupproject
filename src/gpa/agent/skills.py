"""Load application workflow instructions, not decorative prompt labels."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "skills"


_DEFERRAL = re.compile(
    r"\b(deferr?al|delay|extend|extension|postpone|more time|extra time)\b|"
    r"\b(?:more|extra|additional)\s+(?:hours?|days?)\b|\b(?:hours?|days?)\s+(?:more|extra|longer)\b|"
    r"\b(?:can|could|may)\s+i\s+(?:get|have)\b[^.?!]{0,30}\b\d+\s*(?:hours?|hrs?|days?)\b", re.I)
# "share" alone is ambiguous ("share my note"); only "my share" / "fair share" is a contribution question.
_AUDIT = re.compile(r"\b(score|contribution|analysis|audit|deadline|status|standing)\b|"
                    r"\b(?:my|fair|equal|git)\s+share\b|\bshare\s+of\b|\bhow am i doing\b", re.I)


def choose_skill(text):
    if _DEFERRAL.search(text):
        return "negotiate-deferral"
    if _AUDIT.search(text):
        return "audit-repo"
    return "teammate-checkin"


def instructions(name):
    if name not in {"audit-repo", "teammate-checkin", "negotiate-deferral"}:
        raise ValueError("Unknown workflow")
    return (ROOT / name / "SKILL.md").read_text().split("---", 2)[-1].strip()
