# FairShare — Team Kickoff (read this first)

**Goal for today:** public URL + 2-min video submitted before the Canvas deadline (plan says **11:59 pm Thu Dec 3** — D confirms the exact time first).
The full rationale lives in `HACKATHON_BUILD_PLAN.md`. This page tells you **what you own, what already works, and what to do first**.

Fill in names:  **A = ______  B = ______  C = ______  D = ______**

---

## 1. Where things stand (as of kickoff)

| Area | Status |
|---|---|
| Scoring / shares / deadline / negotiation / nudges / report (`src/gpa/tools/`) | ✅ Done and tested. **Don't rewrite the math.** |
| FastAPI backend: sandbox, projects, chat queue, outbox, WhatsApp webhook (`src/gpa/api/`) | ✅ Mostly built |
| SQLite storage + quotas (`src/gpa/storage/`) | ✅ Built |
| Agent: loop, skills, tool registry, conversation service | ✅ Built, needs real-LLM testing + evals |
| **Frontend** | ⚠️ `app.py` was moved to `legacy/`; **new skeleton `app.py` + `src/gpa/ui/api_client.py` added** |
| Tests for API / storage / sandbox / conversation / delivery / WhatsApp | ⚠️ **Stub files added**; `test_api.py` and `test_channels.py` were deleted locally (only `.pyc` left). If that wasn't intentional, restore with `git checkout -- tests/` |
| Held-out evals, value test, red-team report, deploy runbook, submission checklist | ⚠️ **Templates added** |
| MCP (`src/gpa/mcp/`) | 💤 Stretch only, stubbed |

Known issues to fix early:
- `GET /` in `api/main.py` serves `index.html`, which no longer exists at the root → 500. **A**: change it to redirect to `/demo`, or drop the route.
- `README.md` is outdated (says 2024, "no persistence", 57 tests, `python server.py`). **D** updates it after the MVP works.

---

## 2. Who owns what (only the owner edits these files)

| Owner | Files you write | Your first deliverable |
|---|---|---|
| **A — Backend/data** | `models.py`, `contracts.py`, `config.py`, `clock.py`, `storage/*`, `services/analysis.py`, `services/context.py`, `api/main.py`, `api/auth.py`, `api/sandbox.py`, `api/projects.py`, `tools/*` (except `outbox.py`) · tests: `test_storage.py`, `test_api.py`, `test_sandbox.py`, existing tool tests · `evals/run_eval.py` | Hour 2: backend deployed with `/health` working; fix the `GET /` 500; restart-persistence test passes |
| **B — Agent** | `agent/*`, `services/conversation.py`, `api/chat.py`, `skills/*/SKILL.md`, `mcp/*` · tests: `test_conversation.py`, `test_skills.py`, `test_agent_loop.py`, `test_injection.py` · `evals/run_agent_eval.py` | Hour 4: a real LLM run chooses a skill, calls a tool, and writes a trace; "slides, not code" → "remember that?" works |
| **C — Safety/messaging** | `services/delivery.py`, `api/outbox.py`, `api/whatsapp.py`, `channels/*`, `tools/outbox.py` · tests: `test_delivery.py`, `test_whatsapp.py`, `test_email.py`, `test_outbox.py` · `evals/heldout_cases.json` (private, with D), `evals/agent_results.md`, `evals/red_team_report.md` | Hour 2: ~10 held-out cases frozen (with D); approval-gate tests green. WhatsApp go/no-go by hour 2 |
| **D — Frontend/release** | `app.py`, `ui/*`, `requirements.txt`, `.env.example`, `Procfile`, `deploy/README.md`, `SUBMISSION_CHECKLIST.md`, `README.md` · tests: `test_demo_smoke.py` · `evals/value_results.md` | Hour 2: public HTTPS preview URL; hour 6: a stranger completes the journey in a fresh browser |

Need a change in someone else's file (for example a new field in `contracts.py` or a new route)? **Message the owner.** Don't edit it yourself.

---

## 3. The interfaces between you (these are frozen; agree before changing)

```text
UI ──HTTP──▶ src/gpa/ui/api_client.py  ──▶  FastAPI routes (src/gpa/api/*)
                                                │
         store = Repository(Database(path))  ◀──┤  (A)
                                                │
 handle_message(store, ctx, message, llm_factory=None) -> AgentReply dict   (B, services/conversation.py)
 delivery.propose(store, ctx, member_id, body, channel="mock", source_id=None) (C)
 delivery.approve(store, ctx, action_id, fingerprint)                         (C)
 channels.<x>.send(address, body) -> provider_id                              (C)
 RequestContext(project_id, member_id, session_hash, role, mode)              (A, contracts.py)
```

Rules that keep you from breaking each other:
- `RequestContext` is built only by server code (`api/auth.py`). Never take a member id from LLM output.
- Commit messages, diffs, emails and GitHub usernames **never** go into a prompt or tool result.
- The sandbox always uses the `mock` channel. Approving a sandbox action can never cause a real send.
- The UI talks to the backend **only** through `api_client.py`.

---

## 4. Run it locally (everyone, first 15 minutes)

```bash
git pull
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add ANTHROPIC_API_KEY (optional; works without it in deterministic mode)

# terminal 1 — backend
uvicorn src.gpa.api.main:app --reload --port 8000 --workers 1
# terminal 2 — frontend
API_BASE_URL=http://localhost:8000 streamlit run app.py

pytest -q                       # stubs show as "skipped" — that's your TODO list
pytest -q -rs tests/test_delivery.py   # see the TODOs in one file
python -m evals.run_eval        # regression evals -> evals/results.md
```

---

## 5. Git workflow (four people, one repo, one day)

- One branch per person: `a/backend`, `b/agent`, `c/safety`, `d/frontend`. Commit small and often.
- `git pull --rebase origin main` before every push. Merge to `main` only when `pytest -q` passes.
- **D is merge coordinator** for `main`. Each owner resolves conflicts in their own files.
- Never commit `.env`, `*.sqlite3`, or held-out cases (until after the first eval run).
- A stub test turns into a real test → delete its `pytest.skip`. The skipped count is the team's progress bar.

---

## 6. Checkpoints (elapsed hours from kickoff)

| Hour | Everyone stops and checks |
|---|---|
| 0.5 | Names filled in above; everyone runs it locally; deadline verified |
| 2 | Public preview URL live (D); held-out cases frozen (C+D); WhatsApp go/no-go (C) |
| 4 | Web chat → backend → agent → stored reply works end-to-end. **If not, all four work on this.** |
| 6 | Stranger completes: sandbox → analysis → chat → approve mock send → download report |
| 8 | First held-out results in `evals/agent_results.md`; value test done |
| 10 | **Feature freeze.** Video recorded. |
| 11–12 | Submit on Canvas, record receipt, rehearse the 3-min talk |

Stop rules (from the plan): WhatsApp blocked at hour 2 → switch to email. MVP not working at hour 6 → drop messaging and MCP. No stretch work until the video exists.
