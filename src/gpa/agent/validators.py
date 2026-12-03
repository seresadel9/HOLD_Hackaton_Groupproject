from __future__ import annotations
import re

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")
_GRANT_PHRASES = re.compile(r"\b(granted|extended|you now have|i.ll give you)\b", re.IGNORECASE)
_REFUSE_PHRASES = re.compile(r"\b(grant|extend|you now have|i.ll give you)\b", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    return set(_NUMBER_RE.findall(text))


def _normalise_num(n: str) -> float:
    return float(n.rstrip("%"))


def validate_message(text: str, allowed_numbers: set[str]) -> bool:
    allowed_vals = {_normalise_num(n) for n in allowed_numbers}
    for n in numbers_in(text):
        v = _normalise_num(n)
        if v in {1.0, 2.0}:
            continue
        if not any(abs(v - a) < 0.5 for a in allowed_vals):
            return False
    return True


def validate_decision_text(text: str, decision: str, granted_hours: int | None = None) -> bool:
    if decision == "refuse":
        if _GRANT_PHRASES.search(text):
            return False
    elif decision in ("grant", "counter"):
        if granted_hours is not None:
            if str(granted_hours) not in text:
                return False
    return True
