# Group Project Auditor

**MIT 15.773 HODLHack** · Evidence-based team accountability agent

---

## What it does

Group Project Auditor reads a team's GitHub repo, computes each member's contribution with noise filtered out (whitespace reformats, lockfiles, duplicate-pasted lines, bot commits), compares it against a fair share, and keeps below-pace members accountable. It nudges them in chat and negotiates deadline deferrals with them.

**Every decision is deterministic code.** The LLM only chooses the order of tool calls and writes the wording. Scores, nudge thresholds, and deferral arithmetic are computed in Python and can be inspected in the Agent Trace tab.

---

## The two hackathon questions

**What does a person do today?**  
Argue in the group chat, or fill a peer-review form and hope the professor believes it.

**What does the agent do instead, and what does it save?**  
It replaces weeks of resentment and hours of reconstructing history with numbers everyone can inspect, and it negotiates workload before the deadline instead of after.

---

## Tools used

| Tool | Purpose |
|------|---------|
| GitHub REST API | Fetch commits, files, and PR reviews live |
| Commit scoring engine | Filter noise (reformats, lockfiles, duplicates, padding) and weight meaningful lines |
| Fair-share comparator | Compute each member's ratio vs equal split |
| Nudge engine | Decide tone (gentle/firm/strict) based on deadline proximity |
| Negotiation engine | Grant, counter, or refuse deferral requests by arithmetic rule |
| Outbox + approval gate | All messages go through human approval before delivery |
| Evidence report | Markdown report with per-member stats, unassigned authors, and rebuttals |
| Anthropic Claude | Chooses tool call order; writes nudge and chat wording only |

---

## Eval results

| Suite | Pass rate |
|-------|-----------|
| Contribution accuracy (10 fixtures) | **10/10** |
| Negotiation correctness (10 cases) | **10/10** |

See [`evals/results.md`](evals/results.md) for details.

---

## Safety design

- **Commit messages and diffs never reach the LLM.** Only aggregate numbers and the teammate's own chat text are sent.
- **All damaging actions are enforced in code.** A prompt injection can change wording but not scores, decisions, recipients, or whether the report is sent.
- **Human approval gate.** All nudges and reports go through `outbox.deliver`, which enforces approval status and member acknowledgement.
- **Output validators.** LLM-written text is checked for invented numbers and mismatched grant/refuse language. If validation fails, a template is used instead.
- **Budget caps.** Per-session and daily LLM call limits prevent runaway costs.

---

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env
# edit .env with your ANTHROPIC_API_KEY and optionally GITHUB_TOKEN
streamlit run app.py
```

The app works in **demo mode** (no API keys needed) using 10 synthetic fixtures.

---

## Run tests

```bash
pytest -q
```

## Run evals

```bash
python -m evals.run_eval
```

---

## Known limitations

- Lines of code is a weak proxy for contribution. Design, meetings, debugging, documentation, and research are not captured (unless committed as files).
- Reformat detection is whitespace-only. Quote-style changes or import resorting may score as work.
- "Fair share" is an equal split; teams with agreed unequal roles are not supported.
- GitHub API unauthenticated rate limit is ~60 requests/hour. Set `GITHUB_TOKEN` for 5000/hour.

---

## "Evidence, not a verdict"

This tool produces evidence of git activity. It is a starting point for a team conversation, not a grade or a judgment of effort. No report should be acted upon without human review.
