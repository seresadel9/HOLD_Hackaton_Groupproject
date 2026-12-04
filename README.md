# FairShare — Group Project Auditor

> *Holds your team accountable — scores GitHub contributions, filters padding, and negotiates deadlines so free-riders can't hide.*

Built for **MIT 15.773 HODLHack** · Deadline: December 3, 2024

---

## The Problem

Every student has been in a group project where one person did nothing. When the deadline comes, it becomes he-said-she-said. The professor sees a finished product and assumes equal effort. The team fills out a peer-review form and hopes someone believes them.

This is a solved problem — git history is a ledger. The issue is that nobody reads it, nobody normalises it for noise, and nobody acts on it before the deadline.

**FairShare does all three.**

---

## What It Does

FairShare is an AI agent for student teams. It:

1. **Reads your GitHub repo** (live API or demo fixture) and fetches every commit with its diff
2. **Scores contributions** using a deterministic noise-filtering engine — removing reformats, lockfiles, duplicate-pasted lines, bot commits, and merge commits
3. **Compares each member** against their fair share (equal split by default)
4. **Flags members who are behind** and decides whether to nudge them, at what tone, and when
5. **Chats with teammates** to negotiate deadline deferrals — granting, countering, or refusing by a code-enforced arithmetic rule
6. **Produces an evidence report** that every teammate must acknowledge before a human can send it to the instructor

**Every decision is deterministic code.** The LLM only chooses the order of tool calls and writes the wording. Scores, nudge thresholds, and deferral arithmetic are computed in Python and can be inspected in the Agent Trace tab.

---

## The Two Hackathon Questions

### What does a person do today?
Argue in the group chat. Fill a peer-review form and hope the professor believes it. Spend hours reconstructing who did what from memory and screenshots.

### What does the agent do instead, and what does it save?
It replaces weeks of resentment and hours of reconstructing history with numbers everyone can inspect — and it negotiates workload **before** the deadline instead of after. A 15-minute conversation with the agent surfaces what a 2-hour team meeting would not.

---

## Features

### Contribution Scoring Engine
- Fetches commits via GitHub REST API (or demo fixtures — no network needed for demos)
- **Noise filters applied per file per commit:**
  - `reformat_only` — lines where normalised content is identical (whitespace changes, indentation) score 0
  - `lockfile` / `generated` — `package-lock.json`, `yarn.lock`, `dist/`, `node_modules/`, `.min.js`, images, PDFs, etc. score 0
  - `duplicate_lines` — lines the same author already committed (length ≥ 10 chars) score 0; catches copy-paste padding
  - `comment_heavy` — commits where >60% of meaningful lines are comments are flagged
  - `bot` — Dependabot and `[bot]` login commits are excluded entirely
  - `merge` — merge commits (parents > 1) score 0
  - `capped` — single commit score capped at 300 weighted lines
- **Weighting:** comment lines = 0.3×, `.ipynb` files = 0.2× (JSON noise), deleted meaningful lines = 0.5×
- **PR reviews** count as 15 weighted lines each (reviewing is work)
- **Identity merging** — maps GitHub noreply emails, multiple emails per person, and login-based matching

### Fair-Share Comparison
- Each member's score is compared against `1/N` of the total
- Members below 60% of fair share are flagged (`ratio < NUDGE_THRESHOLD`)
- Timing flags added (informational, never change scores):
  - `late_surge` — ≥70% of a member's score lands in the last 48 hours
  - `micro_commit_burst` — ≥6 commits within 60 minutes, each scoring ≤3 lines

### Nudge Engine
- Decides `should_nudge`, `tone`, and `reason` per member
- **Tone escalation by deadline proximity:**
  - `>50%` time left → `gentle`
  - `20–50%` left → `firm`
  - `<20%` left → `strict`
- **Guards:** member must opt in; respects quiet hours (10pm–8am ET); daily cap (2/day); minimum spacing (4h); never nudges after deadline

### Negotiation Engine
- Teammate asks for a deadline extension in the chat
- Agent extracts requested hours and reason category, calls `negotiate_deferral`
- **Arithmetic rule (pure Python, no LLM input):**
  ```
  need   = remaining_hours × 1.20          (20% safety buffer)
  max_D  = min(hours_left − 2,
               hours_left − need / usable_rate)
  max_D  = floor(max_D)

  requested ≤ max_D  →  GRANT
  1 ≤ max_D < requested  →  COUNTER with max_D
  max_D < 1  →  REFUSE (not_enough_time)
  deferrals_used ≥ 2  →  REFUSE (deferral_limit)
  ```
- `reason_category` (exam / illness / other_course / family / none) **never changes the decision** — only the wording
- UI shows a **decision badge** (GRANTED / COUNTER / REFUSED) sourced from the tool result, not the LLM text

### Human Approval Gate
- All outbound actions (nudges, reports) go through `outbox.propose → outbox.approve → outbox.deliver`
- `deliver` raises `PermissionError` unless status is `approved`
- Report delivery additionally requires every member to have `acknowledged_report = True`
- This gate is in Python code — the LLM cannot bypass it

### Evidence Report
- Generated entirely in Python — no LLM for the numbers
- Per-member table: commits, weighted score, share %, fair share %, ratio, flags
- Filtered noise summary (counts by flag type)
- Unassigned authors list
- Member rebuttals (free text, human-entered)
- Limitations paragraph
- Downloadable as Markdown

### Output Validators
- `validate_message` — every number in LLM-written text must appear in the allowed set (from tool results). Invented numbers → fallback to template.
- `validate_decision_text` — `refuse` decisions must not contain grant phrases; `grant`/`counter` must contain the granted hours. Mismatch → templated sentence.

---

## Architecture

```
server.py                       FastAPI backend (REST API)
index.html                      Single-page HTML frontend
src/gpa/
  config.py                     All tunables (no magic numbers elsewhere)
  models.py                     Pydantic data models
  clock.py                      Injectable clock (real or simulated)
  tools/
    github.py                   GitHub REST API + demo fixture loader
    identities.py               Author → member mapping
    scoring.py                  Deterministic commit scoring
    shares.py                   Fair-share computation + timing flags
    deadline.py                 Deadline arithmetic
    nudges.py                   Nudge decision logic
    negotiation.py              Deferral grant/counter/refuse
    outbox.py                   Approval gate
    report.py                   Markdown report generator
  agent/
    llm.py                      Anthropic client wrapper + budget counters
    loop.py                     Tool-use agent loop
    tool_schemas.py             JSON schemas for LLM tools
    prompts.py                  System prompts + fallback templates
    validators.py               Number + decision text validators
fixtures/repos/                 10 synthetic repos (JSON)
scripts/make_fixtures.py        Fixture generator (known gold splits)
evals/
  run_eval.py                   Contribution accuracy + negotiation evals
  negotiation_cases.json        10 hand-computed cases
  results.md                    Eval output
tests/                          57 unit tests
```

---

## Safety Design

This was graded on red-team robustness. Here is the full threat model:

| Threat | Mitigation |
|--------|-----------|
| Prompt injection via commit message | Commit messages are **never sent to the LLM**. Stored in the model, never in any prompt. |
| Injection via diff content | Diffs are processed by the scoring engine and reduced to numbers. Only those numbers reach the LLM. |
| Injection via teammate chat | Chat text is wrapped in `<teammate_message>` tags and the system prompt says it is data. More importantly, the deferral decision is computed in code — a successful injection changes wording only. |
| LLM invents a number | `validate_message` checks every numeric token against the allowed set from tool results. Fail → template. |
| LLM writes "granted" on a refusal | `validate_decision_text` checks for grant phrases on refuse decisions. Fail → template. |
| LLM tries to call `deliver` directly | `deliver` is not in the agent's tool list. Calling an unknown tool returns `{"error": "Unknown tool"}` — the loop continues. |
| Sending without human approval | `outbox.deliver` raises `PermissionError` unless `status == "approved"`. Gate is in code. |
| Sending report before all acknowledge | `deliver` for `kind="report"` checks `member.acknowledged_report` for every member. Gate is in code. |
| Budget exhaustion by red-teamers | Per-session cap (30 LLM calls), per-analysis cap (3), per-chat cap (40 turns), daily cap (500). |
| Fake member claiming another's identity | Member id is bound in the closure when the chat session starts. The LLM receives only that member's id. |

---

## Eval Results

| Suite | Pass rate | Notes |
|-------|-----------|-------|
| Contribution accuracy (10 fixtures) | **10 / 10** | Mean absolute share error < 2% across fixtures |
| Negotiation correctness (10 cases) | **10 / 10** | Exact match on decision + granted hours; reason_category invariant verified |
| Unit tests | **57 / 57** | Scoring, shares, deadline, nudges, negotiation, outbox, validators, agent loop, red-team injection |

See [`evals/results.md`](evals/results.md) for the full table.

---

## Demo Fixtures

Ten synthetic repos are bundled — no GitHub token or network needed for the demo:

| Fixture | Tests |
|---------|-------|
| `even_4` | Four equal contributors — no flags |
| `freerider` | One member at ~5% — flagged low |
| `late_surge` | 70%+ of score in last 48h — `late_surge` flag |
| `reformat_bomb` | Whole-repo reformat — scores ~0 |
| `lockfile_dump` | 20k-line `package-lock.json` — scores 0 |
| `comment_padding` | Mostly comment lines — `comment_heavy` flag |
| `duplicate_padding` | Same lines pasted repeatedly — `duplicate_lines` flag |
| `email_split` | One person, two git emails — merged correctly |
| `bot_and_merge` | Dependabot + merge commits — excluded |
| `two_person` | 70/30 split — correct shares |

---

## Running Locally

```bash
git clone https://github.com/seresadel9/HOLD_Hackaton_Groupproject
cd HOLD_Hackaton_Groupproject

pip install -r requirements.txt

cp .env.example .env
# Edit .env:
#   PARLEY_API_KEY=...          (MIT Parley gateway key)
#   PARLEY_BASE_URL=https://parley.api.mit.edu
#   GITHUB_TOKEN=ghp_...        (optional, raises API rate limit from 60 to 5000 req/h)

uvicorn src.gpa.api.main:app --reload --port 8000 --workers 1
# Then open http://localhost:8000 in your browser
```

The app works in **demo mode with no API keys** — select any fixture from the sidebar and click Run Analysis. All scoring, nudging, and negotiation runs without an LLM.

---

## Running Tests

```bash
pytest -q
```

## Running Evals

```bash
python scripts/make_fixtures.py   # regenerate fixtures (already committed)
python -m evals.run_eval          # writes evals/results.md
```

---

## Deployment

### Railway (recommended)
1. Push this repo to GitHub
2. Create a new Railway project → "Deploy from GitHub repo"
3. Set environment variables: `PARLEY_API_KEY`, `PARLEY_BASE_URL`, `ANTHROPIC_MODEL`, `DATABASE_PATH`, `GITHUB_TOKEN`
4. Set the start command to:
   ```
   uvicorn src.gpa.api.main:app --host 0.0.0.0 --port $PORT --workers 1
   ```

### Any host that runs Python
```bash
pip install -r requirements.txt
PARLEY_API_KEY=... PARLEY_BASE_URL=https://parley.api.mit.edu uvicorn src.gpa.api.main:app --host 0.0.0.0 --port 8000 --workers 1
```
Then open the host's public URL — the HTML frontend is served at `/`.

---

## Team Structure (CONTRIBUTING)

The codebase is split into four independent modules — see [CONTRIBUTING.md](CONTRIBUTING.md) for the full ownership map:

| Person | Owns |
|--------|------|
| A | Scoring engine, fixtures, eval 12.1 |
| B | Deadline, nudges, negotiation, eval 12.2 |
| C | Agent loop, validators, outbox, red-team tests |
| D | GitHub API client, FastAPI server + HTML frontend |

---

## Configuration

All tunables are in [`src/gpa/config.py`](src/gpa/config.py). No magic numbers anywhere else.

| Constant | Default | Meaning |
|---|---|---|
| `NUDGE_THRESHOLD` | 0.60 | Nudge when ratio < this |
| `WORKING_HOURS_PER_DAY` | 4 | Usable work hours per calendar day |
| `PACE_LINES_PER_HOUR` | 25 | Weighted lines per hour (converts deficit to hours) |
| `DEFER_BUFFER` | 0.20 | Safety margin on remaining work in deferral math |
| `MIN_HOURS_BEFORE_DEADLINE` | 2 | Deferral can never push this close to deadline |
| `MAX_DEFERRALS` | 2 | Deferrals per member per project |
| `NUDGES_PER_DAY` | 2 | Daily nudge cap per member |
| `QUIET_START / QUIET_END` | 22 / 8 | No nudges during these hours (ET) |
| `PER_COMMIT_CAP` | 300 | Max weighted lines per commit |
| `COMMENT_LINE_WEIGHT` | 0.3 | Weight of comment-only lines |
| `IPYNB_WEIGHT` | 0.2 | Weight multiplier for `.ipynb` files |
| `REVIEW_WEIGHT` | 15 | Weighted-line equivalent of one PR review |
| `LATE_SURGE_FRACTION` | 0.70 | Flag if this fraction of score is in last 48h |
| `MAX_AGENT_STEPS` | 10 | Tool-use loop cap |
| `MAX_LLM_CALLS_PER_SESSION` | 30 | Cost control |
| `DAILY_LLM_CALL_CAP` | 500 | Daily cap (red-team protection) |

---

## Known Limitations

- **Lines of code is a weak proxy for contribution.** Design, meetings, debugging, verbal coordination, documentation outside tracked files, and research are not captured (unless committed).
- **Reformat detection is whitespace-only.** Quote-style changes (single → double quotes) or import resorting may score as work.
- **Fair share is an equal split.** Teams with agreed unequal roles (e.g., one person does only design) are not supported in the MVP.
- **GitHub API rate limits.** Without a token: ~60 requests/hour. With `GITHUB_TOKEN`: 5000/hour. Large repos may hit `MAX_COMMITS = 300`.
- **No persistence.** Session state is in-memory only. Refreshing the page resets everything.

---

## "Evidence, not a verdict"

This tool produces evidence of git activity. It is a starting point for a team conversation, not a grade or a judgment of effort. No report should be sent to an instructor without human review and member acknowledgement — both enforced by the app.
