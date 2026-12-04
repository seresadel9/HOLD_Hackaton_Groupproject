from __future__ import annotations
import re
from collections import defaultdict
from src.gpa.models import Member

_NOREPLY_RE = re.compile(r"^\d+\+(.+)@users\.noreply\.github\.com$")
_BOT_LOGIN_RE = re.compile(r"\[bot\]$")
_BOT_EMAIL_RE = re.compile(r"dependabot")


def merge_identities(
    authors: list[tuple[str, str | None]],  # (email, login)
    members: list[Member],
) -> dict:
    login_to_id: dict[str, str] = {}
    email_to_id: dict[str, str] = {}

    for m in members:
        for e in m.emails:
            email_to_id[e.lower()] = m.id
        if m.github_login:
            login_to_id[m.github_login.lower()] = m.id

    mapping: dict[str, str] = {}
    by_login: dict[str, str] = {}
    commit_counts: dict[tuple[str, str | None], int] = defaultdict(int)

    for email, login in authors:
        commit_counts[(email, login)] += 1

    unassigned_map: dict[tuple[str, str | None], int] = {}

    for (email, login), count in commit_counts.items():
        email_l = email.lower()
        login_l = (login or "").lower()

        # skip bots
        if login and _BOT_LOGIN_RE.search(login):
            continue
        if _BOT_EMAIL_RE.search(email):
            continue

        mid = None

        # A GitHub account is a stronger identity than an e-mail: two people committing from one
        # shared lab address must not be merged into one member (one got 100%, the other 0%).
        if login_l and login_l in login_to_id:
            mid = login_to_id[login_l]
            by_login[login_l] = mid
        # direct email match
        elif email_l in email_to_id:
            mid = email_to_id[email_l]
        else:
            # noreply email extraction
            m_re = _NOREPLY_RE.match(email_l)
            if m_re:
                extracted_login = m_re.group(1).lower()
                if extracted_login in login_to_id:
                    mid = login_to_id[extracted_login]

        if mid is not None:
            mapping.setdefault(email, mid)
        else:
            unassigned_map[(email, login)] = count

    unassigned = [(e, l, c) for (e, l), c in unassigned_map.items()]

    return {"mapping": mapping, "by_login": by_login, "unassigned": unassigned}
