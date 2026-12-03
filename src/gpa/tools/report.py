from __future__ import annotations
from datetime import datetime, timezone
from src.gpa.models import Project, MemberStats, CommitScore


def _mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    masked = local[:2] + "***" if len(local) > 2 else "***"
    return f"{masked}@{domain}"


def generate_report(
    project: Project,
    stats: list[MemberStats],
    scores: list[CommitScore],
    deadline_info: dict,
    rebuttals: dict[str, str] | None = None,
    analysed_at: datetime | None = None,
) -> str:
    rebuttals = rebuttals or {}
    analysed_at = analysed_at or datetime.now(timezone.utc)

    lines: list[str] = []
    lines.append(f"# Group Project Auditor — Evidence Report")
    lines.append("")
    lines.append(f"**Project:** {project.name}")
    lines.append(f"**Analysed at:** {analysed_at.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append(f"**Deadline:** {project.deadline.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append(f"**Hours remaining:** {deadline_info.get('hours_left', 'N/A')}")
    lines.append("")
    lines.append("> **Evidence, not a verdict.** This report reflects git activity only.")
    lines.append("> It is not suitable for grading without human review.")
    lines.append("")

    lines.append("## Contribution Summary")
    lines.append("")
    header = "| Member | Commits | Score | Share | Fair Share | Ratio | Flags |"
    sep    = "|--------|---------|-------|-------|------------|-------|-------|"
    lines.append(header)
    lines.append(sep)

    id_to_name = {m.id: m.name for m in project.members}
    member_commit_counts: dict[str, int] = {}
    for cs in scores:
        if cs.member_id:
            member_commit_counts[cs.member_id] = member_commit_counts.get(cs.member_id, 0) + 1

    for s in stats:
        name = id_to_name.get(s.member_id, s.member_id)
        commits = member_commit_counts.get(s.member_id, 0)
        flags = ", ".join(s.flags) if s.flags else "—"
        low_marker = " ⚠" if s.flagged_low else ""
        lines.append(
            f"| {name}{low_marker} | {commits} | {s.score:.1f} | {s.share*100:.1f}% "
            f"| {s.fair_share*100:.1f}% | {s.ratio:.2f} | {flags} |"
        )

    lines.append("")

    # noise summary
    flag_counts: dict[str, int] = {}
    for cs in scores:
        for f in cs.flags:
            flag_counts[f] = flag_counts.get(f, 0) + 1

    lines.append("## Filtered Noise")
    lines.append("")
    noise_flags = ["reformat_only", "lockfile", "duplicate_lines", "capped", "merge", "bot", "generated"]
    for f in noise_flags:
        if f in flag_counts:
            lines.append(f"- **{f}:** {flag_counts[f]} commit(s)")
    if not any(f in flag_counts for f in noise_flags):
        lines.append("No noise filtered.")
    lines.append("")

    # unassigned
    unassigned = [cs for cs in scores if cs.member_id is None and "bot" not in cs.flags and "merge" not in cs.flags]
    if unassigned:
        lines.append("## Unassigned Authors")
        lines.append("")
        lines.append(f"{len(unassigned)} commit(s) could not be assigned to a team member.")
        lines.append("")

    # rebuttals
    if rebuttals:
        lines.append("## Member Rebuttals")
        lines.append("")
        for mid, text in rebuttals.items():
            name = id_to_name.get(mid, mid)
            lines.append(f"**{name}:** {text}")
            lines.append("")

    lines.append("## Limitations")
    lines.append("")
    lines.append(
        "Lines of code is a weak proxy for contribution. This report captures git commit activity "
        "and PR reviews only. Design, debugging, documentation (outside tracked files), research, "
        "and coordination work are not captured. Reformat detection is whitespace-only; "
        "quote-style or import resorting may score as work. Use this as a starting point for "
        "a team conversation, not as a final verdict."
    )
    lines.append("")

    return "\n".join(lines)
