"""Teammate checks (peer votes before nudges / for self-reported work).  Owner: A."""
import secrets
import time

import pytest
from fastapi.testclient import TestClient

from src.gpa import config
from src.gpa.api.main import create_app
from src.gpa.storage.repository import digest


@pytest.fixture
def app(tmp_path):
    application = create_app(str(tmp_path / "t.sqlite3"), start_worker=False)
    with TestClient(application) as client:
        yield client


def sandbox(client):
    s = client.post("/sandbox/sessions").json()
    return s["project_id"], {"Authorization": f"Bearer {s['token']}"}, s["member_id"]


def add_member_session(client, project_id, member_id, mode="live", role="member"):
    """A second person in the same project (as C's enrollment would create)."""
    token = secrets.token_urlsafe(32)
    with client.app.state.store.db.transaction() as con:
        con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                    (digest(token), project_id, member_id, role, mode, time.time() + 3600))
    return {"Authorization": f"Bearer {token}"}


def act_as(client, auth, member_id):
    """Sandbox "Act as": the same session now speaks as another member (still coordinator).
    F4: the subject of a check can't simulate votes on it or review drafts addressed to them,
    so tests switch to a teammate (m1 by default) before doing that."""
    assert client.post("/sandbox/act-as", json={"member_id": member_id}, headers=auth).status_code == 200


def analysed_freerider(client):
    pid, auth, me = sandbox(client)
    snap = client.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth).json()
    assert snap["peer_checks_opened"] == 1
    check = client.get(f"/projects/{pid}/checks", headers=auth).json()["checks"][0]
    return pid, auth, me, check


def test_analysis_opens_a_nudge_check_instead_of_proposing(app):
    pid, auth, me, check = analysed_freerider(app)
    assert check["kind"] == "nudge" and check["status"] == "open"
    # In the freerider sandbox the visitor *is* the flagged member: no voting on yourself.
    assert check["subject_member_id"] == me and check["can_vote"] is False
    with app.app.state.store.db.connect() as con:
        assert con.execute("SELECT count(*) FROM actions WHERE project_id=?", (pid,)).fetchone()[0] == 0


def test_cannot_vote_on_a_check_about_yourself(app):
    pid, auth, me, check = analysed_freerider(app)
    r = app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=auth)
    assert r.status_code == 403


def test_two_simulated_yes_votes_confirm_and_draft_a_pending_nudge(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    first = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth).json()
    assert first["decided"] is None and first["check"]["votes"]["yes"] == 1
    second = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth).json()
    assert second["decided"] == "confirmed"
    assert second["check"]["votes"] == {"yes": 2, "no": 0, "simulated": 2, "needed": 2}
    action_id = second["outbox_action_id"]
    assert action_id
    with app.app.state.store.db.connect() as con:
        action = dict(con.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone())
    # Drafted only: still needs the coordinator's approval, and sandbox is mock-only.
    assert action["status"] == "pending" and action["channel"] == "mock" and action["member_id"] == me
    third = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    assert third.status_code == 409


def test_majority_no_rejects_and_drafts_nothing(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": False}, headers=auth)
    result = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": False}, headers=auth).json()
    assert result["decided"] == "rejected" and result["outbox_action_id"] is None
    with app.app.state.store.db.connect() as con:
        assert con.execute("SELECT count(*) FROM actions WHERE project_id=?", (pid,)).fetchone()[0] == 0


def test_real_teammate_votes_once_and_never_sees_who_voted(app):
    pid, auth, me, check = analysed_freerider(app)
    alice = add_member_session(app, pid, "m1")
    r = app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=alice)
    assert r.status_code == 200 and r.json()["check"]["my_vote"] is True
    again = app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": False}, headers=alice)
    assert again.status_code == 409
    listed = app.get(f"/projects/{pid}/checks", headers=alice).json()["checks"][0]
    assert listed["can_vote"] is False
    assert "voters" not in listed and set(listed["votes"]) == {"yes", "no", "simulated", "needed"}


def test_simulated_votes_are_refused_outside_the_sandbox(app):
    pid, auth, me, check = analysed_freerider(app)
    live_coordinator = add_member_session(app, pid, "m1", mode="live", role="coordinator")
    r = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=live_coordinator)
    assert r.status_code == 403


def test_checks_of_another_project_are_invisible(app):
    pid, auth, me, check = analysed_freerider(app)
    other_pid, other_auth, _ = sandbox(app)
    assert app.get(f"/projects/{pid}/checks", headers=other_auth).status_code == 404
    r = app.post(f"/projects/{other_pid}/checks/{check['id']}/votes", json={"vote": True}, headers=other_auth)
    assert r.status_code == 404


def test_reanalysis_is_idempotent_and_expires_checks_for_members_who_caught_up(app):
    pid, auth, me, check = analysed_freerider(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    assert len(app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"]) == 1
    app.post(f"/projects/{pid}/analysis", json={"fixture": "even_4"}, headers=auth)
    statuses = [c["status"] for c in app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"]]
    assert statuses == ["expired"]


def test_open_checks_expire_after_timeout(app):
    pid, auth, me, check = analysed_freerider(app)
    with app.app.state.store.db.transaction() as con:
        con.execute("UPDATE peer_checks SET created=? WHERE id=?",
                    (time.time() - config.PEER_TIMEOUT_HOURS * 3600 - 1, check["id"]))
    assert app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"][0]["status"] == "expired"
    act_as(app, auth, "m1")
    r = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    assert r.status_code == 409


def _note(app, pid, member_id, confirmed, shared):
    store = app.app.state.store
    nid = "ab" * 16
    with store.db.transaction() as con:
        con.execute("INSERT INTO notes(id,project_id,member_id,source_id,summary,category,confirmed,shared,created) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (nid, pid, member_id, "msg1", "I built the slides and ran the user interviews.",
                     "off_git_work", int(confirmed), int(shared), time.time()))
    return nid


def test_private_note_cannot_become_a_team_check(app):
    pid, auth, me = sandbox(app)
    nid = _note(app, pid, me, confirmed=True, shared=False)
    r = app.post(f"/projects/{pid}/checks", json={"note_id": nid}, headers=auth)
    assert r.status_code == 409
    assert app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"] == []


def test_peer_confirmed_claim_is_labelled_in_report_without_changing_scores(app):
    pid, auth, me = sandbox(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    before = app.get(f"/projects/{pid}", headers=auth).json()["snapshot"]["stats"]
    nid = _note(app, pid, me, confirmed=True, shared=True)
    check = app.post(f"/projects/{pid}/checks", json={"note_id": nid}, headers=auth).json()["check"]
    assert check["kind"] == "work_claim" and check["subject_member_id"] == me
    act_as(app, auth, "m1")
    for _ in range(2):
        app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    report = app.get(f"/projects/{pid}/report", headers=auth).text
    assert "peer-confirmed 2-0" in report and "simulated" in report
    after = app.get(f"/projects/{pid}", headers=auth).json()["snapshot"]["stats"]
    assert before == after


def test_reset_clears_checks(app):
    pid, auth, me, check = analysed_freerider(app)
    app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    assert app.post("/sandbox/reset", headers=auth).status_code == 200
    assert app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"] == []


# ---- Option A: the peer vote is a real gate in front of every proactive check-in ----

def test_manual_checkin_without_confirmed_vote_is_refused(app):
    pid, auth, me, check = analysed_freerider(app)
    r = app.post(f"/projects/{pid}/outbox", json={"member_id": me}, headers=auth)
    assert r.status_code == 409
    with app.app.state.store.db.connect() as con:
        assert con.execute("SELECT count(*) FROM actions WHERE project_id=?", (pid,)).fetchone()[0] == 0


def test_rejected_vote_keeps_the_manual_route_closed(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    for _ in range(2):
        app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": False}, headers=auth)
    assert app.post(f"/projects/{pid}/outbox", json={"member_id": me}, headers=auth).status_code == 409


def test_confirmed_vote_and_manual_route_share_one_neutral_draft(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    voted = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth).json()
    manual = app.post(f"/projects/{pid}/outbox", json={"member_id": me}, headers=auth).json()
    assert manual["id"] == voted["outbox_action_id"]          # no second draft
    with app.app.state.store.db.connect() as con:
        rows = con.execute("SELECT body, source_id FROM actions WHERE project_id=?", (pid,)).fetchall()
    assert len(rows) == 1
    body, tag = rows[0]["body"], rows[0]["source_id"]
    assert "Git activity misses some kinds of work" in body    # neutral, evidence + question
    assert "immediately" not in body and "Please prioritise" not in body
    assert tag.endswith(f"peercheck:{check['id']}:{me}")


def test_confirmation_for_one_member_does_not_unlock_another(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    for _ in range(2):
        app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    other = next(m for m in ("m1", "m2", "m3") if m != me)
    assert app.post(f"/projects/{pid}/outbox", json={"member_id": other}, headers=auth).status_code == 409


# ---- Visibility: live members never see the nudge deliberation about themselves ----

def test_live_member_does_not_see_nudge_check_about_themselves(app):
    pid, auth, me, check = analysed_freerider(app)          # subject is `me` (m4)
    subject_live = add_member_session(app, pid, me, mode="live")
    teammate_live = add_member_session(app, pid, "m1", mode="live")
    assert app.get(f"/projects/{pid}/checks", headers=subject_live).json()["checks"] == []
    # Even with the id, the check behaves as if it does not exist (404, not 403).
    r = app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=subject_live)
    assert r.status_code == 404
    seen = app.get(f"/projects/{pid}/checks", headers=teammate_live).json()["checks"]
    assert [c["id"] for c in seen] == [check["id"]] and seen[0]["about_you"] is False


def test_sandbox_visitor_still_sees_it_labelled(app):
    pid, auth, me, check = analysed_freerider(app)
    assert check["about_you"] is True and check["can_vote"] is False


def test_live_member_still_sees_their_own_work_claim(app):
    pid, auth, me = sandbox(app)
    nid = _note(app, pid, me, confirmed=True, shared=True)
    app.post(f"/projects/{pid}/checks", json={"note_id": nid}, headers=auth)
    subject_live = add_member_session(app, pid, me, mode="live")
    claims = app.get(f"/projects/{pid}/checks", headers=subject_live).json()["checks"]
    assert len(claims) == 1 and claims[0]["kind"] == "work_claim" and claims[0]["about_you"] is True


# ---- C's safety asks for the gate (Mia) --------------------------------------------

def _votes(app, check_id):
    with app.app.state.store.db.connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT voter_member_id, vote, simulated FROM peer_votes WHERE check_id=?", (check_id,))]


def test_c1_simulate_is_403_in_live_mode_and_records_nothing(app):
    """A live coordinator must not be able to fake teammates' votes."""
    pid, auth, me, check = analysed_freerider(app)
    live_coordinator = add_member_session(app, pid, "m1", mode="live", role="coordinator")
    for _ in range(3):
        r = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True},
                     headers=live_coordinator)
        assert r.status_code == 403
    assert _votes(app, check["id"]) == []
    status = app.get(f"/projects/{pid}/checks", headers=live_coordinator).json()["checks"][0]["status"]
    assert status == "open"


def test_c2_same_member_twice_is_one_vote_not_two(app):
    pid, auth, me, check = analysed_freerider(app)
    alice = add_member_session(app, pid, "m1", mode="live")
    assert app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=alice).status_code == 200
    assert app.post(f"/projects/{pid}/checks/{check['id']}/votes", json={"vote": True}, headers=alice).status_code == 409
    # Still one vote, still open: a repeat never reaches the 2-vote threshold.
    view = app.get(f"/projects/{pid}/checks", headers=alice).json()["checks"][0]
    assert view["votes"]["yes"] == 1 and view["status"] == "open"
    # A simulated teammate is always a *different* member from anyone who already voted.
    act_as(app, auth, "m2")
    app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    voters = [v["voter_member_id"] for v in _votes(app, check["id"])]
    assert len(voters) == len(set(voters)) == 2 and me not in voters


def test_c3_vote_is_an_extra_gate_not_the_approval(app):
    """The draft a vote creates stays pending and still needs coordinator approval
    with the exact fingerprint; in the sandbox approval only simulates the send."""
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m2")
    for _ in range(2):
        result = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True},
                          headers=auth).json()
    aid = result["outbox_action_id"]
    action = next(a for a in app.get(f"/projects/{pid}/outbox", headers=auth).json() if a["id"] == aid)
    assert action["status"] == "pending" and action["provider_id"] is None
    # A teammate (member role) cannot approve it.
    alice = add_member_session(app, pid, "m1", mode="sandbox", role="member")
    assert app.post(f"/projects/{pid}/outbox/{aid}/approve", json={"fingerprint": action["fingerprint"]},
                    headers=alice).status_code == 403
    # Wrong fingerprint is refused and nothing changes.
    assert app.post(f"/projects/{pid}/outbox/{aid}/approve", json={"fingerprint": "0" * 64},
                    headers=auth).status_code == 409
    assert next(a for a in app.get(f"/projects/{pid}/outbox", headers=auth).json()
                if a["id"] == aid)["status"] == "pending"
    approved = app.post(f"/projects/{pid}/outbox/{aid}/approve", json={"fingerprint": action["fingerprint"]},
                        headers=auth).json()
    assert approved["status"] == "simulated"


# ---- QA red team: a team decision can't be faked, rewritten or silently lost (Mia) -----

def _confirmed_nudge(app):
    pid, auth, me, check = analysed_freerider(app)
    act_as(app, auth, "m1")
    for _ in range(2):
        result = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True},
                          headers=auth).json()
    act_as(app, auth, me)                                  # back to dave, the subject
    return pid, auth, me, check, result["outbox_action_id"]


def test_f1_edit_after_a_2_0_vote_is_not_peer_confirmed(app):
    pid, auth, me = sandbox(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)
    nid = _note(app, pid, me, confirmed=True, shared=True)
    check = app.post(f"/projects/{pid}/checks", json={"note_id": nid}, headers=auth).json()["check"]
    act_as(app, auth, "m1")
    for _ in range(2):
        app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    act_as(app, auth, me)
    assert "peer-confirmed 2-0" in app.get(f"/projects/{pid}/report", headers=auth).text
    new_text = "Wrote the entire backend and 70% of the final codebase off-git"
    r = app.post(f"/projects/{pid}/context/{nid}/confirm", json={"summary": new_text, "share": True}, headers=auth)
    assert r.status_code == 200 and r.json()["teammate_check_reset"] is True
    report = app.get(f"/projects/{pid}/report", headers=auth).text
    assert new_text in report and "peer-confirmed" not in report
    view = next(c for c in app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"] if c["id"] == check["id"])
    assert view["status"] == "open" and view["votes"]["yes"] == 0 and view["question"] == new_text


def test_f4_subject_gets_403_on_simulate(app):
    pid, auth, me, check = analysed_freerider(app)
    r = app.post(f"/projects/{pid}/checks/{check['id']}/simulate", json={"vote": True}, headers=auth)
    assert r.status_code == 403
    assert _votes(app, check["id"]) == []


def test_f4_recipient_gets_403_on_approve_reject_and_edit(app):
    pid, auth, me, check, aid = _confirmed_nudge(app)
    action = next(a for a in app.get(f"/projects/{pid}/outbox", headers=auth).json() if a["id"] == aid)
    assert action["member_id"] == me
    assert app.post(f"/projects/{pid}/outbox/{aid}/approve", json={"fingerprint": action["fingerprint"]},
                    headers=auth).status_code == 403
    assert app.post(f"/projects/{pid}/outbox/{aid}/reject", headers=auth).status_code == 403
    assert app.patch(f"/projects/{pid}/outbox/{aid}", json={"body": "please reply to http://evil.example"},
                     headers=auth).status_code == 403
    after = next(a for a in app.get(f"/projects/{pid}/outbox", headers=auth).json() if a["id"] == aid)
    assert after["status"] == "pending" and after["body"] == action["body"]
    # A different coordinator can review it.
    act_as(app, auth, "m2")
    assert app.post(f"/projects/{pid}/outbox/{aid}/approve", json={"fingerprint": action["fingerprint"]},
                    headers=auth).json()["status"] == "simulated"


def test_f2_reanalysis_does_not_lose_the_team_decision(app):
    pid, auth, me, check, first = _confirmed_nudge(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "freerider"}, headers=auth)     # "Refresh"
    outbox = app.get(f"/projects/{pid}/outbox", headers=auth).json()
    assert next(a for a in outbox if a["id"] == first)["status"] == "rejected"
    fresh = app.post(f"/projects/{pid}/outbox", json={"member_id": me}, headers=auth).json()
    assert fresh["id"] != first and fresh["status"] == "pending"
    assert [a["id"] for a in outbox if a["status"] == "pending"] == [fresh["id"]]


def test_f20_old_confirmed_check_expires_under_a_new_analysis(app):
    pid, auth, me, check, _ = _confirmed_nudge(app)
    app.post(f"/projects/{pid}/analysis", json={"fixture": "even_4"}, headers=auth)
    statuses = {c["id"]: c["status"] for c in app.get(f"/projects/{pid}/checks", headers=auth).json()["checks"]}
    assert statuses[check["id"]] == "expired"
    assert app.post(f"/projects/{pid}/outbox", json={"member_id": me}, headers=auth).status_code == 409
