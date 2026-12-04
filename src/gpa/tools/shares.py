from __future__ import annotations
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from src.gpa.models import RepoActivity, CommitScore, MemberStats, Member
from src.gpa import config


def compute_shares(
    scores: list[CommitScore],
    activity: RepoActivity,
    members: list[Member],
    now: datetime,
) -> list[MemberStats]:
    members = [m for m in members if m.scored]
    member_ids = [m.id for m in members]
    n = len(members)
    if n == 0:
        return []

    # aggregate scores per member
    member_scores: dict[str, float] = defaultdict(float)
    for cs in scores:
        if cs.member_id in member_ids:
            member_scores[cs.member_id] += cs.weighted_lines

    # add review scores
    login_to_id = {m.github_login: m.id for m in members if m.github_login}
    email_to_id: dict[str, str] = {}
    for m in members:
        for e in m.emails:
            email_to_id[e] = m.id

    for review in activity.reviews:
        mid = None
        if review.reviewer_login and review.reviewer_login in login_to_id:
            mid = login_to_id[review.reviewer_login]
        elif review.reviewer_email and review.reviewer_email in email_to_id:
            mid = email_to_id[review.reviewer_email]
        if mid in member_ids:
            member_scores[mid] += config.REVIEW_WEIGHT

    total = sum(member_scores[mid] for mid in member_ids)
    fair = 1.0 / n

    # timing flags
    surge_window = now - timedelta(hours=48)

    # per-member commit timestamps and scores for burst detection
    member_commits: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    sha_to_score = {cs.sha: cs for cs in scores}
    for commit in activity.commits:
        cs = sha_to_score.get(commit.sha)
        if cs and cs.member_id in member_ids:
            member_commits[cs.member_id].append((commit.authored_at, cs.weighted_lines))

    # late_surge compares a member with the rest of the team: when everyone commits in the same
    # final window (a compressed demo history, a team that works at the last minute together)
    # nobody is singled out, and one commit is never a "surge".
    late = {mid: sum(wl for ts, wl in member_commits[mid] if ts >= surge_window) for mid in member_ids}

    def late_fraction(ids):
        done = sum(member_scores.get(i, 0.0) for i in ids)
        return sum(late[i] for i in ids) / done if done > 0 else 0.0

    stats_list: list[MemberStats] = []
    for m in members:
        mid = m.id
        score = member_scores.get(mid, 0.0)
        share = score / total if total > 0 else 0.0
        ratio = share / fair if fair > 0 else 0.0
        flagged_low = (ratio < config.NUDGE_THRESHOLD) if total > 0 else False

        member_flags: list[str] = []

        # late_surge flag: most of the member's work is in the last 48 h, at a much higher rate than
        # their own earlier pace (someone who simply started later and kept a steady pace is not
        # surging), and clearly later than the rest of the team.
        if score > 0 and len(member_commits[mid]) >= config.LATE_SURGE_MIN_COMMITS:
            own = late[mid] / score
            others = late_fraction([i for i in member_ids if i != mid])
            early = [(ts, wl) for ts, wl in member_commits[mid] if ts < surge_window]
            if early and own >= config.LATE_SURGE_FRACTION and own - others >= config.LATE_SURGE_MARGIN:
                early_hours = max((surge_window - min(ts for ts, _ in early)).total_seconds() / 3600, 1.0)
                early_rate = sum(wl for _, wl in early) / early_hours
                late_rate = late[mid] / 48
                if late_rate >= config.LATE_SURGE_RATE * early_rate:
                    member_flags.append("late_surge")

        # micro_commit_burst flag
        commits_sorted = sorted(member_commits[mid], key=lambda x: x[0])
        for i in range(len(commits_sorted)):
            burst_count = 0
            for j in range(i, len(commits_sorted)):
                delta = (commits_sorted[j][0] - commits_sorted[i][0]).total_seconds() / 60
                if delta > config.BURST_MINUTES:
                    break
                if commits_sorted[j][1] <= 3:
                    burst_count += 1
            if burst_count >= config.BURST_COMMITS:
                member_flags.append("micro_commit_burst")
                break

        stats_list.append(MemberStats(
            member_id=mid,
            score=score,
            share=share,
            fair_share=fair,
            ratio=ratio,
            flagged_low=flagged_low,
            flags=member_flags,
        ))

    return stats_list
