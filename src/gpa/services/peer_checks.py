"""Teammate checks: a human gate in front of nudges and self-reported credit.  Owner: A.

Flow for nudges:
  analysis flags a member behind pace -> open a `nudge` check (nothing is proposed yet)
  -> other teammates vote -> majority yes -> C's delivery.propose() drafts the nudge
  -> the outbox item still needs the coordinator's approval; sandbox sends are simulated.

Flow for work claims:
  a member's own confirmed AND shared note -> member asks the team -> majority yes
  -> the report marks it "peer-confirmed". Git scores are never changed.

Voting is a trusted UI action: no LLM tool can open, cast or simulate votes.
"""
from datetime import datetime

import pytz

from src.gpa import config
from src.gpa.contracts import RequestContext
from src.gpa.services.delivery import propose
from src.gpa.storage.repository import SUPERSEDED, ServiceError


def _today():
    return datetime.now(pytz.timezone(config.TIMEZONE)).date().isoformat()


def open_nudge_checks(store, ctx, members, stats, deadline):
    """Open one nudge check per flagged member per day; expire checks for members who caught up."""
    names = {m.id: m.name for m in members}
    opted = {m.id for m in members if m.opted_in}
    hours_left = deadline.get("hours_left", 0) or 0
    flagged = [s for s in stats if s.flagged_low and s.member_id in opted and hours_left > 0]
    # F20: checks about members who caught up, or whose numbers changed, are expired.
    store.supersede_nudge_checks(ctx, {s.member_id: (round(s.share * 100, 1), round(s.fair_share * 100, 1))
                                       for s in flagged})
    opened = []
    for s in flagged:
        per = deadline.get("per_member", {}).get(s.member_id, {})
        facts = {
            "name": names.get(s.member_id, s.member_id).split()[0],
            "share_pct": round(s.share * 100, 1), "fair_pct": round(s.fair_share * 100, 1),
            "hours_left": round(hours_left, 1), "remaining_hours": round(per.get("remaining_hours", 0), 1),
            "tone": _tone(deadline.get("fraction_left", 1.0)),
        }
        question = (f"{facts['name']} is at {facts['share_pct']:.1f}% of the work against a "
                    f"{facts['fair_pct']:.0f}% fair share, with {facts['hours_left']:.0f}h to the deadline. "
                    f"Should FairShare draft a {facts['tone']} check-in for them?")
        # The numbers are part of the key: same evidence -> the same check (and its votes) is kept;
        # new evidence -> a new check that needs a new vote.
        source = f"nudge:{_today()}:{facts['share_pct']}:{facts['fair_pct']}"
        cid = store.open_peer_check(ctx, s.member_id, "nudge", source, question, facts)
        opened.append(cid)
        # F2: re-analysis rejected every pending draft. If the team had already confirmed this
        # check (same numbers), make a fresh pending draft instead of losing the decision.
        confirmed = store.confirmed_nudge_check(ctx, s.member_id)
        if confirmed and confirmed["id"] == cid:
            _draft(store, ctx, confirmed)
    return opened


def _tone(fraction_left):
    if fraction_left > 0.5:
        return "gentle"
    return "firm" if fraction_left >= 0.2 else "strict"


def open_claim_check(store, ctx, note_id):
    note = store.note_for_claim(ctx, note_id)
    # A private note must never be shown to teammates.
    if not (note["confirmed"] and note["shared"]):
        raise ServiceError("Confirm the note and choose to share it before asking your team.", 409)
    return store.open_peer_check(ctx, ctx.member_id, "work_claim", f"note:{note_id}", note["summary"],
                                 {"note_id": note_id, "category": note["category"]})


def checkin_text(share, fair_share):
    """Neutral wording (same as C's manual check-in): evidence and a question, not a verdict."""
    return (f"Your recorded Git share is {share * 100:.1f}% compared with an equal "
            f"share of {fair_share * 100:.1f}%. Git activity misses some kinds of work. "
            "Could you share any blockers or off-Git work and a next step?")


def outbox_tag(check_id, member_id):
    # C's format. delivery.propose() itself prefixes the project id, so the stored
    # source_id is "<project_id>:peercheck:<check_id>:<member_id>".
    return f"peercheck:{check_id}:{member_id}"


def _fresh_tag(store, ctx, check):
    """F2: the draft tag for a confirmed check. If its draft was thrown away by a re-analysis
    (not by a person), use a new tag so a fresh draft can be made. A draft a coordinator
    rejected, or one already approved/sent, is returned as is (no duplicate)."""
    base = outbox_tag(check["id"], check["subject_member_id"])
    tag = base
    for n in range(1, 100):
        old = store.action_by_source(ctx, tag)
        if not old or not (old["status"] == "rejected" and old["detail"] == SUPERSEDED):
            return tag
        tag = f"{base}:redraft{n}"
    raise ServiceError("Too many redrafts for this check.", 429)


def _draft(store, ctx, check):
    facts = check["facts"]
    body = checkin_text(facts["share_pct"] / 100, facts["fair_pct"] / 100)
    # Server-built context: the peer vote is the trusted action that unlocks a draft,
    # and the draft still waits in the outbox for the coordinator's approval.
    system = RequestContext(project_id=ctx.project_id, member_id=ctx.member_id,
                            session_hash=ctx.session_hash, role="coordinator", mode=ctx.mode)
    return propose(store, system, check["subject_member_id"], body, source_id=_fresh_tag(store, ctx, check))


def draft_checkin(store, ctx, member_id):
    """The ONLY way to draft a proactive check-in: requires a peer-confirmed nudge check.

    Used by the coordinator's manual "prepare check-in" route as well, so the peer
    vote is a real gate and cannot be skipped by calling the outbox directly."""
    check = store.confirmed_nudge_check(ctx, member_id)
    if not check:
        raise ServiceError("Teammates have not confirmed a check-in for this member yet. "
                           "Open the teammate check and collect the votes first.", 409)
    return _draft(store, ctx, check)


def vote(store, ctx, check_id, value, *, voter_member_id=None, simulated=False):
    view, decided = store.cast_vote(ctx, check_id, value, voter_member_id, simulated)
    result = {"check": _public(view), "decided": decided, "outbox_action_id": None}
    if decided == "confirmed" and view["kind"] == "nudge":
        result["outbox_action_id"] = _draft(store, ctx, view)["id"]
    store.trace(ctx, {"skill": "peer-check", "mode": "deterministic", "steps": [{
        "tool": "cast_vote", "transport": "local",
        "output": {"check_id": check_id, "kind": view["kind"], "status": view["status"],
                   "votes": view["votes"], "simulated": simulated,
                   "outbox_action_id": result["outbox_action_id"]}}]})
    return result


def simulate_vote(store, ctx, check_id, value):
    if ctx.mode != "sandbox":
        raise ServiceError("Simulated teammates exist only in the sandbox.", 403)
    if ctx.role != "coordinator":
        raise ServiceError("Only the sandbox coordinator may simulate teammates.", 403)
    if store.peer_check(ctx, check_id)["subject_member_id"] == ctx.member_id:
        # F4: the person a check is about cannot produce votes on it, simulated or not.
        raise ServiceError("This check is about you, so you can't simulate votes on it. "
                           "Switch to a teammate first.", 403)
    voter = store.next_simulated_voter(ctx, check_id)
    return vote(store, ctx, check_id, value, voter_member_id=voter, simulated=True)


def list_checks(store, ctx, status=None):
    return [_public(c) for c in store.peer_checks(ctx, status)]


def _public(view):
    return {k: v for k, v in view.items() if k != "facts"}
