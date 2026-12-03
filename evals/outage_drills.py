"""Outage and limit drills through the real app stack.  Owner: B.

Checks that the chat degrades to labelled, tool-backed template replies (never hangs or crashes)
when Parley is unreachable or silent and when session limits are used up, and measures how much of
the daily LLM budget one real turn reserves. Drill 3 calls the LLM (needs PARLEY_* in .env).

Usage:  PYTHONPATH=. python evals/outage_drills.py
"""
import os, socket, tempfile, threading, time
from dotenv import load_dotenv; load_dotenv(".env", override=True)
os.environ["PUBLIC_API_BASE_URL"] = "http://testserver"
from fastapi.testclient import TestClient
from src.gpa import config
from src.gpa.api.main import create_app, process_one
from src.gpa.storage.repository import day


def sandbox():
    app = create_app(tempfile.mktemp(suffix=".db"), start_worker=False)
    c = TestClient(app, headers={"origin": "http://testserver"}); c.__enter__()
    s = c.post("/sandbox/sessions").json(); c.headers["Authorization"] = "Bearer " + s["token"]
    c.post(f"/projects/{s['project_id']}/analysis", json={"fixture": "freerider", "hours_left": 72})
    return app, c, s["project_id"]


def send(app, c, pid, text):
    t = time.monotonic()
    r = c.post(f"/projects/{pid}/messages", json={"text": text, "client_id": f"d{time.time_ns()}"})
    if r.status_code != 202:
        return r.status_code, r.json(), time.monotonic() - t
    mid = r.json()["id"]
    while c.get(f"/projects/{pid}/messages/{mid}").json()["state"] != "done":
        process_one(app.state.store)
    return 202, c.get(f"/projects/{pid}/messages/{mid}").json()["reply"], time.monotonic() - t


def report(label, res, expect_fallback=True):
    code, body, secs = res
    ok = code == 202 and (body["mode"] == "fallback" and bool(body.get("warning"))) == expect_fallback
    print(f"{'PASS' if ok else 'FAIL'} {label:34} {secs:5.1f}s mode={body.get('mode')} text={body.get('text', '')[:60]!r}")
    return ok


def usage(store, key):
    with store.db.connect() as con:
        return (con.execute("SELECT value FROM usage WHERE key=?", (key,)).fetchone() or [0])[0]


results = []
real = os.environ.get("PARLEY_BASE_URL", "")
os.environ["PARLEY_API_KEY"] = os.environ.get("PARLEY_API_KEY") or "sk-parley-v1-drill"
os.environ["PARLEY_BASE_URL"] = "https://parley.invalid"
app, c, pid = sandbox()
results.append(report("1. Parley unreachable", send(app, c, pid, "What is my contribution share?")))

srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5)
threading.Thread(target=lambda: [srv.accept() for _ in range(5)], daemon=True).start()
os.environ["PARLEY_BASE_URL"] = f"https://127.0.0.1:{srv.getsockname()[1]}"
app, c, pid = sandbox()
res = send(app, c, pid, "What is my contribution share?")
results.append(report("2. Parley silent (timeout)", res) and res[2] <= config.TURN_TIMEOUT_SECONDS)

os.environ["PARLEY_BASE_URL"] = real
app, c, pid = sandbox(); store = app.state.store
if real:
    before = usage(store, f"tokens:{day()}")
    results.append(report("3. one real turn", send(app, c, pid, "I worked on the slides, not code"), expect_fallback=False))
    used = usage(store, f"tokens:{day()}") - before
    calls = c.get(f"/projects/{pid}/traces").json()[0]["usage"]["calls"]
    print(f"     reserved {used} for {calls} call(s): ~{config.DAILY_RESERVED_TOKENS // max(used, 1)} such turns/day "
          f"for the whole deployment, ~{config.SESSION_LLM_CALLS // max(calls, 1)} per session")

with store.db.connect() as con:
    sess = con.execute("SELECT hash FROM sessions").fetchone()[0]
with store.db.transaction() as tx:
    tx.execute("INSERT OR REPLACE INTO usage VALUES (?,?)", (f"llm:{sess}", config.SESSION_LLM_CALLS))
results.append(report("4. session AI calls used up", send(app, c, pid, "What is my contribution share?")))
with store.db.transaction() as tx:
    tx.execute("INSERT OR REPLACE INTO usage VALUES (?,?)", (f"messages:{sess}", config.SESSION_MESSAGES))
code, body, secs = send(app, c, pid, "hello")
ok = code == 429 and "limit" in str(body.get("detail", "")).lower()
print(f"{'PASS' if ok else 'FAIL'} {'5. session messages used up':34} {secs:5.1f}s http={code} detail={body.get('detail')!r}")
results.append(ok)
print(f"{sum(results)}/{len(results)} drills passed")
