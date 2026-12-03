"""Load application workflow instructions, not decorative prompt labels."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "skills"


def choose_skill(text):
    if re.search(r"\b(deferr?al|delay|extend|extension|postpone|more time|extra time)\b", text, re.I):
        return "negotiate-deferral"
    if re.search(r"\b(score|contribution|analysis|audit|deadline|status|share)\b", text, re.I):
        return "audit-repo"
    return "teammate-checkin"


def instructions(name):
    if name not in {"audit-repo", "teammate-checkin", "negotiate-deferral"}:
        raise ValueError("Unknown workflow")
    return (ROOT / name / "SKILL.md").read_text().split("---", 2)[-1].strip()
