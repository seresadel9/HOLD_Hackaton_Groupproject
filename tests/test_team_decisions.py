"""A team decision can't be faked, rewritten or silently lost (QA F1, F2, F4, F20).  Owner: C (Mia).

Service-level tests: real SQLite (temp file), no HTTP, no LLM, no network. The same rules
are tested through the HTTP routes in tests/test_peer_checks.py.
"""
import time

import pytest

from src.gpa.contracts import AnalysisInput
from src.gpa.services import delivery, peer_checks
from src.gpa.services.analysis import analyze, initial_project
from src.gpa.storage.db import Database
from src.gpa.storage.repository import SUPERSEDED, Repository, ServiceError


@pytest.fixture
def store(tmp_path):
    return Repository(Database(str(tmp_path / "t.sqlite3")))


def freerider(store):
    """Sandbox visitor is m4 (dave), the member the freerider scenario flags."""
    project = initial_project()
    _, ctx = store.create_session(project, project["members"][-1]["id"], "127.0.0.1")
    analyze(store, ctx, AnalysisInput(fixture="freerider"))
    check = next(c for c in store.peer_checks(ctx) if c["kind"] == "nudge" and c["status"] == "open")
    return ctx, check


def as_member(ctx, member_id):
    """Sandbox "Act as": same session and project, speaking as another member."""
    return ctx.model_copy(update={"member_id": member_id})


def confirm_by_simulation(store, ctx, check_id):
    alice = as_member(ctx, "m1")
    result = None
    for _ in range(2):
        result = peer_checks.simulate_vote(store, alice, check_id, True)
    assert result["decided"] == "confirmed"
    return alice, result["outbox_action_id"]


def actions(store, ctx):
    with store.db.connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM actions WHERE project_id=? ORDER BY created",
                                             (ctx.project_id,))]


# ---------------------------------------------------------------- F1: votes vouch for exact text
def shared_note(store, ctx, text="Designed the Figma screens for onboarding (about 6 hours)"):
    nid = store.note(ctx, "msg-1", text, "off_git_work")
    store.confirm_note(ctx, nid, text, True)
    return nid


def test_f1_editing_a_confirmed_claim_reopens_it_with_zero_votes(store):
    ctx, _ = freerider(store)
    nid = shared_note(store, ctx)
    cid = peer_checks.open_claim_check(store, ctx, nid)
    for mid in ("m1", "m2"):
        peer_checks.vote(store, as_member(ctx, mid), cid, True)
    assert store.peer_check(ctx, cid)["status"] == "confirmed"

    assert store.confirm_note(ctx, nid, "Wrote the entire backend and 70% of the final codebase", True) is True
    check = store.peer_check(ctx, cid)
    assert check["status"] == "open" and check["votes"]["yes"] == 0 and check["votes"]["no"] == 0
    assert check["question"] == "Wrote the entire backend and 70% of the final codebase"


def test_f1_reconfirming_the_same_text_keeps_the_vote(store):
    ctx, _ = freerider(store)
    nid = shared_note(store, ctx)
    cid = peer_checks.open_claim_check(store, ctx, nid)
    for mid in ("m1", "m2"):
        peer_checks.vote(store, as_member(ctx, mid), cid, True)
    assert store.confirm_note(ctx, nid, "Designed the Figma screens for onboarding (about 6 hours)", True) is False
    assert store.peer_check(ctx, cid)["status"] == "confirmed"


# ---------------------------------------------------------------- F4: not about yourself
def test_f4_subject_cannot_simulate_votes_about_themselves(store):
    ctx, check = freerider(store)
    assert check["subject_member_id"] == ctx.member_id
    with pytest.raises(ServiceError) as e:
        peer_checks.simulate_vote(store, ctx, check["id"], True)
    assert e.value.status == 403
    assert store.peer_check(ctx, check["id"])["votes"]["yes"] == 0


def test_f4_subject_cannot_simulate_votes_on_their_own_work_claim(store):
    ctx, _ = freerider(store)
    cid = peer_checks.open_claim_check(store, ctx, shared_note(store, ctx))
    with pytest.raises(ServiceError) as e:
        peer_checks.simulate_vote(store, ctx, cid, True)
    assert e.value.status == 403


@pytest.mark.parametrize("route", ["approve", "reject", "edit"])
def test_f4_recipient_cannot_approve_reject_or_edit_their_own_draft(store, route):
    ctx, check = freerider(store)
    _, aid = confirm_by_simulation(store, ctx, check["id"])
    action = next(a for a in actions(store, ctx) if a["id"] == aid)
    assert action["member_id"] == ctx.member_id          # the draft is addressed to dave
    call = {"approve": lambda: delivery.approve(store, ctx, aid, action["fingerprint"]),
            "reject": lambda: delivery.reject(store, ctx, aid),
            "edit": lambda: delivery.edit(store, ctx, aid, "please reply to http://evil.example")}[route]
    with pytest.raises(ServiceError) as e:
        call()
    assert e.value.status == 403
    after = next(a for a in actions(store, ctx) if a["id"] == aid)
    assert after["status"] == "pending" and after["body"] == action["body"]


def test_f4_another_coordinator_can_still_approve(store):
    ctx, check = freerider(store)
    alice, aid = confirm_by_simulation(store, ctx, check["id"])
    action = next(a for a in actions(store, ctx) if a["id"] == aid)
    assert delivery.approve(store, alice, aid, action["fingerprint"])["status"] == "simulated"


def test_f4_a_non_coordinator_still_cannot_edit(store):
    ctx, check = freerider(store)
    _, aid = confirm_by_simulation(store, ctx, check["id"])
    member = as_member(ctx, "m2").model_copy(update={"role": "member"})
    with pytest.raises(ServiceError) as e:
        delivery.edit(store, member, aid, "changed")
    assert e.value.status == 403


# ---------------------------------------------------------------- F2: re-analysis keeps the decision
def test_f2_reanalysis_with_same_numbers_redrafts_the_confirmed_checkin(store):
    ctx, check = freerider(store)
    _, first = confirm_by_simulation(store, ctx, check["id"])
    analyze(store, ctx, AnalysisInput(fixture="freerider"))        # "Refresh"
    rows = actions(store, ctx)
    old = next(a for a in rows if a["id"] == first)
    assert old["status"] == "rejected" and old["detail"] == SUPERSEDED
    pending = [a for a in rows if a["status"] == "pending"]
    assert len(pending) == 1 and pending[0]["member_id"] == ctx.member_id
    # The manual route returns that fresh draft, not the rejected one.
    assert peer_checks.draft_checkin(store, ctx, ctx.member_id)["id"] == pending[0]["id"]
    assert store.peer_check(ctx, check["id"])["status"] == "confirmed"


def test_f2_manual_route_can_redraft_after_a_superseded_draft(store):
    ctx, check = freerider(store)
    _, first = confirm_by_simulation(store, ctx, check["id"])
    with store.db.transaction() as con:          # as finish_analysis does
        con.execute("UPDATE actions SET status='rejected', detail=? WHERE id=?", (SUPERSEDED, first))
    fresh = peer_checks.draft_checkin(store, ctx, ctx.member_id)
    assert fresh["id"] != first and fresh["status"] == "pending"
    assert peer_checks.draft_checkin(store, ctx, ctx.member_id)["id"] == fresh["id"]   # no duplicates


def test_f2_a_coordinator_rejection_is_respected(store):
    ctx, check = freerider(store)
    alice, first = confirm_by_simulation(store, ctx, check["id"])
    delivery.reject(store, alice, first)
    assert peer_checks.draft_checkin(store, ctx, ctx.member_id)["id"] == first   # still the rejected one
    assert len(actions(store, ctx)) == 1


def test_f2_an_approved_draft_is_not_redrafted(store):
    ctx, check = freerider(store)
    alice, aid = confirm_by_simulation(store, ctx, check["id"])
    fp = next(a for a in actions(store, ctx) if a["id"] == aid)["fingerprint"]
    delivery.approve(store, alice, aid, fp)
    analyze(store, ctx, AnalysisInput(fixture="freerider"))
    assert [a["status"] for a in actions(store, ctx)] == ["simulated"]


# ---------------------------------------------------------------- F20: old votes never sit by new numbers
def test_f20_confirmed_check_expires_when_new_analysis_clears_the_member(store):
    ctx, check = freerider(store)
    confirm_by_simulation(store, ctx, check["id"])
    analyze(store, ctx, AnalysisInput(fixture="even_4"))
    assert store.peer_check(ctx, check["id"])["status"] == "expired"
    assert peer_checks.list_checks(store, ctx, "confirmed") == []
    with pytest.raises(ServiceError) as e:
        peer_checks.draft_checkin(store, ctx, ctx.member_id)
    assert e.value.status == 409
    assert not [a for a in actions(store, ctx) if a["status"] == "pending"]


def test_f20_member_flagged_again_gets_a_new_check_needing_new_votes(store):
    ctx, check = freerider(store)
    confirm_by_simulation(store, ctx, check["id"])
    analyze(store, ctx, AnalysisInput(fixture="even_4"))
    analyze(store, ctx, AnalysisInput(fixture="freerider"))
    live = [c for c in store.peer_checks(ctx) if c["kind"] == "nudge" and c["status"] != "expired"]
    assert len(live) == 1 and live[0]["id"] != check["id"]
    assert live[0]["status"] == "open" and live[0]["votes"]["yes"] == 0


def test_f20_changed_numbers_expire_the_old_check(store):
    ctx, check = freerider(store)
    confirm_by_simulation(store, ctx, check["id"])
    with store.db.transaction() as con:          # pretend the team voted on different numbers
        con.execute("UPDATE peer_checks SET facts=json_set(facts,'$.share_pct',12.5) WHERE id=?", (check["id"],))
    analyze(store, ctx, AnalysisInput(fixture="freerider"))
    assert store.peer_check(ctx, check["id"])["status"] == "expired"
    new = [c for c in store.peer_checks(ctx) if c["kind"] == "nudge" and c["status"] == "open"]
    assert len(new) == 1 and new[0]["votes"]["yes"] == 0


# ---------------------------------------------------------------- sandbox votes look independent
def test_unscored_coordinator_is_not_a_voter_in_a_two_person_team(store):
    project = initial_project()
    _, ctx = store.create_session(project, project["members"][-1]["id"], "127.0.0.1")
    analyze(store, ctx, AnalysisInput(fixture="email_split"))
    data = store.project(ctx)["data"]
    me = next(m for m in data["members"] if m["id"] == ctx.member_id)
    assert me.get("scored", True) is False                     # visitor = unscored coordinator
    scored = [m["id"] for m in data["members"] if m.get("scored", True)]
    assert len(scored) == 2
    subject, teammate = scored
    with store.db.transaction() as con:
        con.execute("INSERT INTO peer_checks(id,project_id,subject_member_id,kind,source_id,question,facts,created) "
                    "VALUES ('c2p',?,?,'nudge','test','q?','{}',?)", (ctx.project_id, subject, time.time()))
    # The coordinator cannot vote: it is not a teammate.
    with pytest.raises(ServiceError) as e:
        peer_checks.vote(store, ctx, "c2p", True)
    assert e.value.status == 403
    # One simulated vote comes from the only real teammate, never from the coordinator.
    peer_checks.simulate_vote(store, ctx, "c2p", False)
    with store.db.connect() as con:
        voters = [r["voter_member_id"] for r in con.execute("SELECT voter_member_id FROM peer_votes WHERE check_id='c2p'")]
    assert voters == [teammate]
