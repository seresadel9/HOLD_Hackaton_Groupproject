"""Email channel: inbound poller + enrollment + reply routing.  Owner: C (Mia).

A fake IMAP server replaces Gmail, so no real mailbox or network is touched.
Maps to HACKATHON_BUILD_PLAN.md section 9 "Email fallback".
"""
from email.message import EmailMessage

import pytest

import src.gpa.channels.email as email_channel
from src.gpa.services import delivery
from src.gpa.services.enrollment import enroll_email
from src.gpa.storage.db import Database
from src.gpa.storage.repository import Repository, ServiceError

ME = "mia@example.com"


def raw_email(sender, subject, body, **headers):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, "bot@example.com", subject
    m["Message-ID"] = f"<{abs(hash((sender, subject, body)))}@example.com>"
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m.as_bytes()


class FakeIMAP:
    """Just enough of imaplib.IMAP4_SSL for poll_once()."""
    def __init__(self, mailbox, mark_seen=True):
        self.mailbox, self.mark_seen = mailbox, mark_seen  # {uid(bytes): {"raw": bytes, "seen": bool}}

    def __call__(self, host, timeout=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        return "OK", [b"logged in"]

    def select(self, box):
        return "OK", [b"1"]

    def response(self, code):
        return "OK", [b"777"]

    def uid(self, cmd, *args):
        if cmd == "search":
            return "OK", [b" ".join(u for u, m in self.mailbox.items() if not m["seen"])]
        if cmd == "fetch":
            uid, what = args
            raw = self.mailbox[uid]["raw"]
            if what == "(RFC822.SIZE)":
                return "OK", [uid + b" (RFC822.SIZE %d)" % len(raw)]
            return "OK", [(uid + b" (BODY[] {%d}" % len(raw), raw), b")"]
        if cmd == "store":
            if self.mark_seen:
                self.mailbox[args[0]]["seen"] = True
            return "OK", [b""]
        raise AssertionError(cmd)


@pytest.fixture
def store(tmp_path, monkeypatch):
    for k, v in {"IMAP_HOST": "imap.test", "EMAIL_USER": "bot@example.com", "EMAIL_PASSWORD": "x"}.items():
        monkeypatch.setenv(k, v)
    return Repository(Database(str(tmp_path / "t.sqlite3")))


@pytest.fixture
def enrolled(store):
    return enroll_email(store, ME, run_analysis=False)


def poll(store, monkeypatch, messages, mark_seen=True):
    box = {str(i + 1).encode(): {"raw": raw, "seen": False} for i, raw in enumerate(messages)}
    monkeypatch.setattr(email_channel.imaplib, "IMAP4_SSL", FakeIMAP(box, mark_seen))
    email_channel.poll_once(store)
    return box


def queued(store, info):
    return [m["text"] for m in store.messages(info["ctx"])]


# ---------------------------------------------------------------- plan §9 checks
def test_thread_token_and_enrolled_sender_required(store, enrolled, monkeypatch):
    tag = enrolled["subject_tag"]
    poll(store, monkeypatch, [
        raw_email(ME, f"{tag} hello", "Valid: enrolled sender with the right token."),
        raw_email(ME, "[FairShare WRONGTOKEN] hi", "Wrong token."),
        raw_email(ME, "no tag at all", "Missing token."),
        raw_email("stranger@evil.com", f"{tag} hi", "Right token, unknown sender."),
    ])
    assert queued(store, enrolled) == ["Valid: enrolled sender with the right token."]


def test_repeated_poll_does_not_duplicate(store, enrolled, monkeypatch):
    msg = raw_email(ME, f"{enrolled['subject_tag']} once", "Process me once.")
    box = poll(store, monkeypatch, [msg], mark_seen=False)   # server fails to mark it seen
    monkeypatch.setattr(email_channel.imaplib, "IMAP4_SSL", FakeIMAP(box, mark_seen=False))
    email_channel.poll_once(store)                            # same UID seen again
    assert queued(store, enrolled) == ["Process me once."]


def test_quoted_history_and_autoreplies_ignored(store, enrolled, monkeypatch):
    tag = enrolled["subject_tag"]
    poll(store, monkeypatch, [
        raw_email(ME, f"{tag} out of office", "I am away.", Auto_Submitted="auto-replied"),
        raw_email(ME, f"{tag} re: status", "I finished the slides.\n> old quoted line\n> another quoted line"),
    ])
    assert queued(store, enrolled) == ["I finished the slides."]


def test_reply_goes_to_stored_address_not_reply_to(store, enrolled, monkeypatch):
    poll(store, monkeypatch, [
        raw_email(ME, f"{enrolled['subject_tag']} hi", "Where should replies go?", Reply_To="attacker@evil.com"),
    ])
    ctx = enrolled["ctx"]
    action = delivery.propose(store, ctx, ctx.member_id, "Bot reply", "email", source_id="msg-1")
    assert action["recipient"] == ME
    assert action["status"] == "pending"


# ---------------------------------------------------------------- enrollment
def test_enrollment_creates_live_coordinator_session_and_binding(store, enrolled):
    ctx = enrolled["ctx"]
    assert ctx.mode == "live" and ctx.role == "coordinator"
    binding = store.binding("email", ME)
    assert binding["project_id"] == ctx.project_id
    assert binding["secret_hash"] and enrolled["thread_token"] not in binding["secret_hash"]


def test_enrolling_same_address_twice_requires_replace(store, enrolled):
    with pytest.raises(ServiceError) as err:
        enroll_email(store, ME, run_analysis=False)
    assert err.value.status == 409
    moved = enroll_email(store, ME, run_analysis=False, replace=True)
    assert store.binding("email", ME)["project_id"] == moved["project_id"] != enrolled["project_id"]


def test_new_mail_is_not_starved_by_old_unread_mail(store, enrolled, monkeypatch):
    """FINDING (Mia, Phase 3): the poller read only the 10 OLDEST unread emails. Ignored mail stays
    unread, so in a real inbox with hundreds of unread emails new messages were never processed."""
    junk = [raw_email("newsletter@shop.com", f"Sale {i}", "Buy now") for i in range(15)]
    newest = raw_email(ME, f"{enrolled['subject_tag']} hi", "Newest message must be processed.")
    poll(store, monkeypatch, junk + [newest])
    assert queued(store, enrolled) == ["Newest message must be processed."]
