"""Small transactional SQLite store; run exactly one backend worker."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
 id TEXT PRIMARY KEY, data TEXT NOT NULL, snapshot TEXT NOT NULL DEFAULT '{}',
 busy INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 hash TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, role TEXT NOT NULL, mode TEXT NOT NULL, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
 key TEXT PRIMARY KEY, value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, session_hash TEXT NOT NULL, client_id TEXT NOT NULL,
 text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', reply TEXT,
 created REAL NOT NULL, channel TEXT NOT NULL DEFAULT 'web',
 UNIQUE(project_id, member_id, client_id)
);
CREATE TABLE IF NOT EXISTS notes (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, source_id TEXT NOT NULL, summary TEXT NOT NULL,
 category TEXT NOT NULL, confirmed INTEGER NOT NULL DEFAULT 0,
 shared INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
 UNIQUE(project_id, member_id, source_id)
);
CREATE TABLE IF NOT EXISTS traces (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
 message_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 member_id TEXT NOT NULL, body TEXT NOT NULL, fingerprint TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', channel TEXT NOT NULL DEFAULT 'mock',
 recipient TEXT NOT NULL, provider_id TEXT, created REAL NOT NULL,
 source_id TEXT UNIQUE, detail TEXT
);
CREATE TABLE IF NOT EXISTS bindings (
 channel TEXT NOT NULL, address TEXT NOT NULL, project_id TEXT NOT NULL,
 member_id TEXT NOT NULL, session_hash TEXT NOT NULL, secret_hash TEXT,
 last_inbound REAL NOT NULL DEFAULT 0, PRIMARY KEY(channel, address),
 UNIQUE(project_id, member_id, channel)
);
CREATE TABLE IF NOT EXISTS peer_checks (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 subject_member_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('nudge','work_claim')),
 source_id TEXT NOT NULL, question TEXT NOT NULL, facts TEXT NOT NULL DEFAULT '{}',
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','confirmed','rejected','expired')),
 created REAL NOT NULL, decided_at REAL,
 UNIQUE(project_id, subject_member_id, kind, source_id)
);
CREATE TABLE IF NOT EXISTS peer_votes (
 check_id TEXT NOT NULL REFERENCES peer_checks(id), project_id TEXT NOT NULL,
 voter_member_id TEXT NOT NULL, vote INTEGER NOT NULL CHECK(vote IN (0,1)),
 simulated INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
 PRIMARY KEY(check_id, voter_member_id)
);
CREATE INDEX IF NOT EXISTS message_queue ON messages(state, created);
CREATE INDEX IF NOT EXISTS peer_check_scope ON peer_checks(project_id, status);
CREATE INDEX IF NOT EXISTS note_scope ON notes(project_id, member_id);
"""


class Database:
    def __init__(self, path: str):
        self.path = str(Path(path).expanduser())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
        finally:
            con.close()

    @contextmanager
    def transaction(self):
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise
