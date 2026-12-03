# Team Contribution Guide

For the upcoming four-person, 12-hour sprint, use [HACKATHON_BUILD_PLAN.md](HACKATHON_BUILD_PLAN.md) for file ownership, parallel handoffs, MVP gates, and public deployment. The ownership map below describes the original module split.

This codebase is designed to be split across a team of 4. Each module is independent with clear interfaces and its own test file.

---

## Module ownership map (suggested split)

### Person A — Scoring & Analysis Engine
**Files:**
- `src/gpa/tools/scoring.py` — commit scoring, noise filters
- `src/gpa/tools/shares.py` — fair-share computation, timing flags
- `src/gpa/tools/identities.py` — git author → member mapping
- `src/gpa/models.py` — data models
- `tests/test_scoring.py`, `tests/test_shares.py`
- `scripts/make_fixtures.py`, `fixtures/repos/`
- `evals/run_eval.py` (12.1 fixture accuracy)

**Key invariant:** Scoring is fully deterministic — no LLM, no network. Pure functions in, structured data out.

---

### Person B — Time, Decisions & Negotiation
**Files:**
- `src/gpa/tools/deadline.py` — deadline arithmetic
- `src/gpa/tools/nudges.py` — nudge decision logic
- `src/gpa/tools/negotiation.py` — deferral grant/counter/refuse
- `src/gpa/clock.py` — injectable clock
- `src/gpa/config.py` — all tunables
- `tests/test_deadline.py`, `tests/test_nudges.py`, `tests/test_negotiation.py`
- `evals/negotiation_cases.json`, `evals/run_eval.py` (12.2)

**Key invariant:** All decisions are computed by formula. `reason_category` affects wording only, never outcomes. The negotiation formula must match the spec worked examples exactly.

---

### Person C — Agent, Validators & Outbox
**Files:**
- `src/gpa/agent/llm.py` — Anthropic client wrapper + budget
- `src/gpa/agent/loop.py` — tool-use agent loop
- `src/gpa/agent/prompts.py` — system prompts + templates
- `src/gpa/agent/tool_schemas.py` — JSON schemas for tools
- `src/gpa/agent/validators.py` — number and decision validators
- `src/gpa/tools/outbox.py` — approval gate
- `src/gpa/tools/report.py` — markdown report generator
- `tests/test_agent_loop.py`, `tests/test_validators.py`, `tests/test_outbox.py`
- `tests/test_injection.py` (red-team suite)

**Key invariant:** The outbox gate (`deliver`) must enforce approval and acknowledgement in code — the LLM cannot bypass it. Validators must reject invented numbers and wrong grant/refuse language.

---

### Person D — GitHub Integration & UI
**Files:**
- `src/gpa/tools/github.py` — GitHub REST API client + demo fixture loader
- `app.py` — all 5 Streamlit tabs
- `Procfile`, deployment config
- `tests/` — integration smoke tests (optional)

**Key invariant:** Commit messages from the API are stored in the model but **never passed to any prompt**. The UI shows decision badges taken from tool results in code — never parsed from LLM text.

---

## Shared conventions

- All tunables live in `config.py`. No magic numbers elsewhere.
- Functions take explicit inputs and return JSON-serialisable dicts. No global state except `config` and `clock`.
- Tests use `pytest -q`. All tests must pass before merging.
- Never put commit messages, diffs, or usernames in a prompt. Only pass numbers and structured summaries to the LLM.
- Run `python -m evals.run_eval` to verify accuracy. Results go to `evals/results.md`.

---

## Running everything

```bash
pip install -r requirements.txt
python scripts/make_fixtures.py   # generate fixtures
pytest -q                          # run tests
python -m evals.run_eval           # run evals
streamlit run app.py               # start the app
```
