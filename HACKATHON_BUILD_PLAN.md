# FairShare: Four-Person, 12-Hour Build Plan

Status: proposed implementation plan; no features in this document are implemented by writing it.

This is the execution plan for the next 12 hours. It supersedes the implementation assumptions in `PRESENTATION_PLAN.md` and the original work split in `CONTRIBUTING.md` for this sprint.

Aligned to the hackathon brief supplied by the user: practical value, useful tools, robustness, and the report on another team's app. Required submission artifacts are a working public app and a two-minute screen-recorded video. The brief encourages held-out evals and sandboxed actions; this plan makes both release gates.

## 1. Product and Scope

**Primary user:** one student project coordinator. That person can analyze repository activity, add their own context, and prepare evidence-backed check-ins without requiring teammates to sign up first.

**Pitch:** FairShare helps a coordinator review contribution evidence, understand reported blockers, and prepare a feasible next action before the project deadline. Private teammate check-ins enrich this workflow when teammates opt in.

**Minimum independent journey:** open the public URL -> start an isolated interactive sandbox or a scoped project for a public GitHub repository -> run analysis -> ask a follow-up -> inspect an evidence-backed check-in draft -> approve a simulated send or download a report. No WhatsApp account, API key, or teammate acknowledgement is required to try the sandbox. Actual external report delivery remains disabled; member acknowledgement is not a prerequisite for private analysis or preview.

**Presentation:** show this complete browser journey first. If ready, demonstrate a WhatsApp message or email arriving in the same backend as an additional channel. The website shows contribution evidence, consented context, approval controls, and actual agent tool calls.

**Messaging priority:** WhatsApp first, using Meta's official WhatsApp Cloud API directly. If WhatsApp is blocked, switch to two-way email. Twilio is not a dependency. Both channels use the same agent, member context, and approval gate.

Do not describe GitHub activity as total effort. A teammate's design or research work can appear as attributed context without silently changing the code-contribution score.

### Practical value and evidence

| Today | Agent-assisted workflow | What to measure |
|---|---|---|
| Coordinator browses commits/reviews, resolves authors, discounts noisy changes, and drafts check-ins manually | GitHub fetch, identity mapping, deterministic noise filtering, share/deadline tools, and a source-backed draft | Completion time and correctness for the same task |
| Coordinator searches prior messages to recall a blocker or off-Git contribution | Scoped history retrieval and confirmed context notes inform the next response | Correct recall, attribution, and privacy |

D runs a small timed manual-versus-agent comparison on comparable tasks before hour 9. Record participant count, task/data, timings, errors, and limitations in `evals/value_results.md`. Use different equivalent cases or counterbalance order to reduce practice effects. Report observed savings, not an invented productivity claim; label this as a small demonstration, not a general study.

### Delivery tiers

| Tier | Deadline | Required outcome |
|---|---|---|
| Public preview | Hour 2 | A real HTTPS frontend URL opens a synthetic preview; explicitly not yet the completed interactive app. |
| Web MVP | Hour 6 | An outsider can independently run the agent in an isolated sandbox, change inputs, chat with memory, inspect tool results, approve a mocked send, and download a report. Scoped public-repository analysis works for the coordinator. |
| Evidence and messaging | Hour 8 | First held-out run recorded; core failure fixes underway. WhatsApp or email round trip is a secondary target, not a prerequisite for rubric compliance. |
| Submission preparation | Hours 8-10 | Evals and value measurements summarized; required two-minute video recorded. Extensions only after these and the public journey work. |
| Frozen release | Hours 10-12 | No new features. Regression, clean-browser verification, final video check, submission, and rehearsal. |

The supplied brief defines **agent = loop + prompt + tools**. It does not require MCP, skills, WhatsApp, or Zoom. Keep a lightweight workflow/skill registry as an implementation choice, but prioritize useful tool behavior over extra infrastructure. MCP is an optional team preference, not a stated judging requirement.

### Deliberately excluded from the MVP

- A React/Next.js rewrite, mobile app, Zoom OAuth/live meeting bot.
- Building both messaging channels fully in parallel; email is the contingency path, not a second mandatory integration.
- Autonomous instructor email delivery, automatic score changes based on personal explanations.
- Full multi-organization SaaS accounts, a vector database, Redis/Celery, or a public MCP endpoint.
- Automatically sending proactive WhatsApp messages outside the supported messaging window.

## 2. What We Can Reuse

Reuse the existing scoring, identity mapping, share calculation, deadline, nudge, negotiation, report, fixtures, and tests. Refactor orchestration out of `app.py`; do not rewrite the math.

Important current limitations to fix or label honestly:

- Chat history is stored for display, but each `run_agent` call starts with only the new message. Displayed history is not LLM memory.
- Streamlit session state is not a shared backend for a webhook and multiple browsers.
- `tools/outbox.py` stores actions in a process-global dictionary. Its `deliver` function does not contact a messaging provider.
- The report acknowledgement check currently runs only when a nonempty member list is supplied. The backend must instead load the authoritative roster and fail closed.
- The analysis `_fetch` wrapper returns raw activity into the agent loop. Add a sanitized result boundary so commit messages, patches, and usernames cannot reach prompts via tool results.
- The "Perspective" selector is a demo control, not member authentication.
- Current deferral counters and project objects need persistent, transactional updates. A refresh or repeated webhook must not reset or repeat a decision.

## 3. Target Codebase Structure

Keep the existing package/import layout during the hackathon. The tree below is the target, not a claim that these files already exist.

```text
app.py                              # D: existing Streamlit entry point
src/gpa/
  models.py                         # A: existing domain models
  config.py                         # A: central tunables
  clock.py                          # A: explicit real/demo time support
  contracts.py                      # A: shared request/response models
  storage/
    db.py                           # A: SQLite initialization/connections
    repository.py                   # A: project-scoped persistence
  services/
    analysis.py                     # A: existing tool pipeline, sanitized output
    context.py                      # A: scoped history and context persistence
    conversation.py                 # B: history -> skill -> agent -> draft reply
    delivery.py                     # C: approved outbox -> provider
  api/
    main.py                         # A: FastAPI application and router mounting
    auth.py                         # A: member/admin access checks
    sandbox.py                      # A: isolated guest sessions, reset, quotas
    projects.py                     # A: project, analysis, report, trace routes
    chat.py                         # B: message submission and result retrieval
    whatsapp.py                     # C: Meta webhook verification and enrollment
    outbox.py                       # C: approve/reject/send routes
  agent/
    llm.py                          # B: existing Anthropic wrapper
    loop.py                         # B: existing loop plus bounded history
    prompts.py                      # B: privacy-aware prompts
    tool_schemas.py                 # B: typed tool definitions
    validators.py                   # B: output validation/fallbacks
    skills.py                       # B: explicit skill registry/loader
    tool_registry.py                # B: trusted-context tool bindings
  tools/                            # Existing deterministic functions
    github.py                       # A: API/fixture ingestion
    scoring.py, shares.py            # A
    identities.py, deadline.py       # A
    nudges.py, negotiation.py        # A
    report.py                       # A
    outbox.py                       # C: persistent gate, compatibility wrapper
  channels/
    mock.py                         # C: sandbox-only send receipts, no network
    whatsapp.py                     # C: direct WhatsApp Cloud API adapter
    email.py                        # C: fallback IMAP receive / SMTP send
  mcp/
    server.py                       # B: optional, narrow MCP tool facade
    client.py                       # B: actual MCP adapter for agent calls
  ui/
    api_client.py                   # D: authenticated backend requests
    views.py                        # D: extracted UI sections, only as needed
skills/
  audit-repo/SKILL.md                # B: workflow instructions
  teammate-checkin/SKILL.md          # B: context capture and privacy rules
  negotiate-deferral/SKILL.md        # B: clarification and decision workflow
tests/
  test_storage.py, test_api.py       # A
  test_sandbox.py                    # A: isolation, expiry, quotas, reset
  test_conversation.py, test_skills.py # B
  test_whatsapp.py, test_delivery.py # C
  test_email.py                     # C: if email fallback is activated
  test_demo_smoke.py                # D
  ...existing tests...
evals/
  run_eval.py                       # A: existing deterministic regression evals
  run_agent_eval.py                 # B: held-out runner and trace capture
  heldout_cases.json                # C/D: freeze independent cases before testing
  agent_results.md                  # C: measured outcomes and failure counts
  value_results.md                  # D: small manual-versus-agent comparison
  red_team_report.md                # C: findings on assigned external team
deploy/
  README.md                         # D: service commands, URLs, recovery steps
SUBMISSION_CHECKLIST.md             # D: actual URL/video, access, deadlines, receipt
requirements.txt, .env.example       # D: dependency/config integration
Procfile                            # D: retain frontend entry point
```

Owners are exclusive writers for shared files. A owns `models.py`, `contracts.py`, and `config.py`; D owns dependency and deployment files. Other owners request additions rather than editing these files simultaneously.

### Runtime architecture

```text
Public browser -> Streamlit frontend -> FastAPI backend -> SQLite volume
WhatsApp -> Meta Cloud API -> signed webhook -> durable message job
Email fallback -> dedicated inbox -> IMAP poller -> same job queue
                                            |
                              conversation service / skill selection
                                            |
                               LLM + authorized tool registry
                                            |
                            deterministic tools + scoped context
                                            |
                            validated reply -> persistent outbox
                                            |
                           human approval -> active channel adapter
```

The web chat uses the same conversation service. Direct responses inside a scoped web chat are not proactive external sends. Public sandbox sessions always use the mock delivery adapter, even after approval. Only explicitly enrolled real-channel projects may send WhatsApp/email replies or nudges, still after human approval.

The frontend never opens the database directly. The backend owns data, credentials, identity checks, decisions, and action state.

## 4. State and Interfaces: Agree in the First 30 Minutes

### Shared contracts

Use Pydantic request/response models in `contracts.py`. All timestamps are UTC; all records are project-scoped; opaque IDs are not credentials.

| Contract | Minimum fields |
|---|---|
| `RequestContext` | `project_id`, authenticated member/coordinator or scoped sandbox principal, `request_id`, server-bound `mode` |
| `InboundMessage` | `message_id`, `channel`, `text`, `received_at`, optional provider message ID |
| `ContextNote` | `id`, `project_id`, `member_id`, `source_message_id`, `category`, `summary`, `visibility`, `confirmation_status` |
| `AgentReply` | `reply_id`, `text`, optional structured `decision`, `context_note_ids`, `trace_id`, optional `outbox_action_id` |
| `ToolTrace` | `trace_id`, `skill`, `tool`, `transport`, sanitized input/output, time, status |
| `OutboxAction` | project/member recipient binding, body, kind, approval state, send state, provider message ID |

`RequestContext` is constructed by trusted server code, never from an LLM-selected member ID. Every repository/tool call receives this scope.

### Minimal API

| Endpoint | Access and outcome |
|---|---|
| `GET /health` | Public, no secrets; process health. |
| `GET /demo` | Public landing/preview; links to the interactive sandbox, not a substitute for it. |
| `POST /sandbox/sessions` | Rate-limited guest entry; issue expiring scoped session and isolated synthetic project. |
| `POST /sandbox/reset` | Reset only the caller's sandbox data; preserve abuse/cost counters. |
| `POST /projects` | Scoped coordinator access; create own project with a validated public GitHub `owner/repo`, not an arbitrary fetch URL. |
| `GET /projects/{id}` | Scoped member/coordinator/sandbox project snapshot; redact other members' private data. |
| `POST /projects/{id}/analysis` | Authorized coordinator or sandbox owner; refresh allowed fixture/repository analysis within quota. |
| `POST /projects/{id}/messages` | Scoped member/coordinator/sandbox principal; enqueue once, return message/job ID. |
| `GET /projects/{id}/messages/{message_id}` | Owning conversation principal only; return processing state and reply. Coordinator role alone does not expose private member chats. |
| `POST /projects/{id}/context/{note_id}/confirm` | Note owner; confirm/correct summary and explicitly choose sharing. |
| `GET /webhooks/whatsapp` | Meta webhook subscription challenge; validate the configured verify token. |
| `POST /webhooks/whatsapp` | Validate Meta's signature over the raw body, then enrolled sender; durable insert then quick acknowledgement. |
| `GET /projects/{id}/outbox` | Authorized approver sees actions within their scope; sandbox owner sees only their project's mock actions. |
| `POST /projects/{id}/outbox/{action_id}/approve` | Authorized approver; approve exact content and recipient. Sandbox owners approve only their own simulated actions. |
| `GET /projects/{id}/report` | Scoped preview/download; public demo uses synthetic data only. |
| `GET /projects/{id}/traces` | Authorized, redacted traces only. |

Use one bounded backend job processor with a durable jobs table for the hackathon. Do not wait for the LLM inside the WhatsApp webhook. The fallback email poller inserts into the same queue without needing a public email webhook. Recover pending jobs on restart; serialize a member's turns; set timeouts and bounded retries.

### Storage decisions

SQLite on a persistent backend volume, with one backend replica and one API worker. Use short transactions, WAL/busy timeout, and do not hold database locks while waiting for external APIs.

Store projects/members, channel bindings, analysis snapshots, messages, context notes, decision records, outbox actions, jobs, and redacted traces. Keep raw repository content out of public traces and LLM tool results.

Use a uniqueness constraint on provider message IDs and on decision execution keys. Persist a grant/counter and its counter update atomically. Preserve current formula semantics for this sprint; display a counter-offer as an offer, not an accepted new deadline. Do not claim the instructor's project deadline was changed.

For outbound delivery, distinguish pending approval, approved, sending, provider-accepted, delivered, failed, and uncertain. A WhatsApp API success or SMTP acceptance is not proof of recipient delivery. Do not blindly retry an uncertain send or automatically resend it by email.

## 5. How DMs Provide More Context

This is an MVP feature, not something solved by adding MCP alone.

1. Authenticate/enroll the sender and resolve their project/member binding.
2. Load only that member's bounded conversation history, private notes, approved shared context, and current structured status.
3. Select `teammate-checkin` or `negotiate-deferral`; the chosen skill limits available tools.
4. Save the message. The LLM can propose a structured note such as blocker, availability, or self-reported off-Git work.
5. Ask the teammate to confirm/correct the note. Default visibility is private; sharing a summary requires explicit consent.
6. Subsequent messages retrieve this context. For example, "Does that change my status?" can refer to the previously mentioned design work.
7. Explanations can change questions, wording, and the contextual report section. They do not automatically change the GitHub score or the deferral formula.

Required demonstration: "I worked on the slides, not code" followed by "Can you remember that for our report?" The agent recalls the earlier message and requests permission to share a summary.

Do not expose raw private chats, phone numbers, or sensitive reasons in the public dashboard. Provide an admin cleanup action after the event. No embeddings/vector store are needed for this small conversation volume.

### LLM, tools, skills, and MCP

- **LLM:** Anthropic for language understanding and response generation; show a clear fallback label when unavailable.
- **Tools:** existing computation tools plus scoped `get_my_context` and `propose_context_note` functions. Confirmation is a trusted UI/channel action, not an LLM authorization.
- **Skills:** lightweight workflow instructions loaded by the app, with triggers, allowed tools, steps, and fallback behavior. This is our design choice, not a rubric requirement; documentation files alone do not make a working skill layer.
- **MCP:** optional protocol adapter over the same tool implementation. Start with read-only `get_my_status` and `get_my_context`, scoped to one server-bound member session.

For the MCP extension, use a private stdio server launched by the backend and an actual MCP client adapter. Bind an allowlisted scope at startup; the model cannot choose another member. Return only authorized, sanitized results. Avoid moving every existing tool across MCP in 12 hours.

Only label a trace `transport=mcp` when it actually traversed MCP. Local function calls remain `transport=local`. The frontend calls the backend, not MCP directly.

## 6. Parallel Ownership

| Person | Primary responsibility | Deliverable at hour 6 | Deliverable at hour 8 |
|---|---|---|---|
| A: Backend/data lead | Contracts, persistence, sandbox isolation, auth, analysis tools | Independent coordinator journey, fixture/public-repo analysis, durable state and quotas | Fixes to backend findings; regression/eval support |
| B: Agent lead | Loop, prompts, useful tools, lightweight skills, memory, validators | Multi-turn agent with real tool calls; held-out runner ready | Agent eval results and fixes; shared channel flow if messaging is ready |
| C: Safety/messaging lead | Mock outbox first; independent eval curation; WhatsApp/email second | Tested approval/recipient binding, real sends impossible from sandbox, frozen held-out cases | First results/failure counts; approved messaging round trip if core is stable |
| D: Frontend/release lead | Interactive public UX, deployment, value test, video, submission | Stranger completes browser journey without developer assistance | Independent user test, value measurements, two-minute video storyboard |

Do not reassign one person just to the already-written scoring engine. Most new effort is orchestration, persistence, messaging, and presentation.

### Dependency handoffs

- A publishes contract models and sample payloads by hour 0.5. B/C/D use those fixtures immediately.
- A provides repository and job interfaces by hour 2. Until then, B and C use injected in-memory test doubles.
- B provides `handle_message(context, inbound_message) -> AgentReply`; no Streamlit or messaging-provider imports in this service.
- C provides `deliver_approved_action(context, action_id)`; only trusted server code can call it.
- D uses `ui/api_client.py` as the only UI/backend boundary; mock responses switch to the deployed API by hour 4.
- Each person writes tests beside their module. D coordinates release merges; owners resolve their own conflicts.
- C/D author and freeze held-out inputs/expected results by hour 2 without exposing them to A/B for implementation tuning. A/B receive the case schema and scoring rules, not the test inputs. C's own delivery work gets independently authored cases from D.
- D owns the submission checklist and deadline verification; C owns the eval handoff and event-day red-team report. These are deliverables, not spare-time tasks.

## 7. Twelve-Hour Schedule

All times are elapsed from kickoff. Each row is parallel work, not four sequential assignments.

| Time | A: Backend/data | B: Agent | C: Messaging/outbox | D: UI/release | Exit gate |
|---|---|---|---|---|---|
| 0-0.5h | Freeze contracts, sandbox scope, DB tables | Agree tool outcomes and eval schema | Define safety checks; briefly check WhatsApp and fallback mailbox access | Verify deadlines/registration/hosting; define primary-user journey | Named owners, scope, rubric priorities |
| 0.5-2h | API preview, scoped repository/session skeleton | Loop/tools with mock storage; lightweight skill wiring | Freeze independent cases with D; mock delivery gate; select channel contingency | Deploy preview/backend; finish independent eval cases | Public preview URL; held-out cases frozen |
| 2-4h | Persistent analysis/context/jobs; public-repo validation | Real history, tool dispatch and validators; eval runner | Outbox approval/recipient checks, dedupe, no-send sandbox tests | Start/reset sandbox, change inputs, chat and trace UI | First integrated interactive agent run |
| 4-6h | Isolation/restart tests, quotas, sanitized tool boundary | Complete coordinator journey and clarify ambiguous requests | Finish safety gates; channel adapter only once core is safe | Report/download, clean-browser access test, video storyboard | Interactive web MVP accepted |
| 6-8h | Fix backend eval failures; support live repo path | Run held-out version, record results, fix agent failures | Execute eval checklist and count failures; messaging integration if time | Independent user/value test; prepare public access instructions | First eval results and value measurements; channel status explicit |
| 8-10h | Stabilize release; optional feature support only after evidence gates | Final regression and updated results; narrow MCP only if gates pass | Final safety tests, eval summary; finish selected channel if feasible | Record required two-minute video; submission package and runbook | Video and eval handoff ready; feature freeze |
| 10-11h | Regression/restart verification on deployed build | Verify deployed tool journey and latency/budget limits | Check approval/privacy and selected channel; prepare red-team template | Verify video playback and URL from fresh browser; rehearse live talk | Release candidate, no critical safety failures |
| 11-12h | Fix only release blockers; monitor backend | Prepare limitations/tool explanation; reserve eval evidence | Check red-team access and deliver eval summary | Submit URL/video on Canvas, verify receipt, final rehearsal | Submission verified before confirmed deadline |

### Stop rules

- Hosting blocked at hour 1: D starts the fallback deployment immediately.
- WhatsApp API/account setup blocked at hour 2: C selects email using the prechecked mailbox and stops WhatsApp setup. Implement the selected channel after the core safety work; do not spend the day on account setup.
- Check messaging access early, but finish the mock approval gate and eval curation before implementing either real channel. WhatsApp implementation still blocked after a one-hour integration attempt: switch to email; do not let messaging consume the evidence/video window.
- Integration incomplete at hour 4: everyone prioritizes web chat -> backend -> agent -> stored reply. Pause optional UI work.
- Web MVP fails its hour-6 gate: all four people prioritize the browser journey and safety; defer real messaging, MCP, and transcripts.
- By hour 8, declare whether WhatsApp or email works. If neither does, mark this user-requested extension incomplete and demonstrate the working web agent; do not claim the email fallback was delivered.
- No MCP, transcripts, or other optional feature work until the interactive MVP passes, held-out results/failure counts exist, and the required video is recorded. Messaging may proceed in C's spare capacity after safety/eval preparation, but cannot delay these deliverables.
- Hour 10: freeze features regardless of progress.
- Shift the entire schedule earlier if needed to leave submission time before the verified Canvas deadline. The 12-hour plan is build time, not the event-day schedule.

## 8. Public URL and Deployment

**Recommended:** two Railway services from the same repository. This reuses Python/Streamlit and avoids a frontend rewrite. An account, available capacity, and any required hosting payment must be confirmed at kickoff.

| Service | Planned start command | Configuration |
|---|---|---|
| Frontend | `streamlit run app.py --server.address 0.0.0.0 --server.port $PORT` | `API_BASE_URL`; no messaging-provider or LLM keys |
| Backend | `uvicorn src.gpa.api.main:app --host 0.0.0.0 --port $PORT --workers 1` | Persistent volume, database path, provider keys, auth configuration |

Give each service an HTTPS domain from the host. The WhatsApp webhook must be reachable by Meta; application routes still require authorization.

- `https://<frontend-domain>`: share this URL/QR code with judges; default to synthetic data.
- `https://<backend-domain>/health`: deployment smoke check.
- `https://<backend-domain>/webhooks/whatsapp`: configure this callback URL in the Meta app.

These are placeholders, not provisioned URLs. D records the actual URLs in `deploy/README.md` by hour 2.

Backend configuration: `ANTHROPIC_API_KEY`, optional `GITHUB_TOKEN`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `META_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `PUBLIC_API_BASE_URL`, hashed/scoped demo access credentials, and the database path. Email fallback adds IMAP/SMTP hosts, ports, account credentials, and the sender address. Keep secrets out of version control and logs.

Use individual invite credentials for real projects and a separate admin credential, entered through a login form. Backend checks role/project on every request. Do not use the existing Perspective dropdown as authorization. Public visitors can create a limited sandbox session and actually run the agent; they never receive real-project privileges or provider send access.

### Interactive evaluator sandbox

- A stranger can select "Try the agent", receive a short-lived scoped guest session, and get a private copy of synthetic project data. No personal messaging account, developer credentials, or team assistance is required.
- Let the evaluator change scenario/deadline inputs, enter arbitrary chat text, run real tool-backed analysis, inspect redacted traces, approve/reject mock actions, download a report, and reset their own sandbox. Do not limit evaluation to prerecorded replies.
- Synthetic persona switching, if offered, operates only inside that guest's project. Access checks always run on the backend; guest tokens cannot select real-project IDs or real recipients.
- Bind `mode=sandbox` server-side. Its delivery adapter has no provider credentials and records "simulated send", never "delivered". Approving a sandbox action cannot enable a real send.
- Proposed starting limits, centralized in `config.py`: 4,000 characters per message, 10 agent tool steps per turn, 60-second turn deadline, and 20 LLM requests per guest session. Also enforce output-token, history, GitHub pagination, concurrency, guest-creation, and deployment-wide spend limits. A/B finalize and publish the actual values before testing.
- Quotas are persistent and reserved before external calls so concurrent requests/restarts cannot bypass them. Reset does not clear abuse counters. Rate-limit new sessions and set a shared budget/circuit breaker; return a clear retry/budget message rather than hanging.
- With exhausted quota or unavailable LLM, identify the deterministic fallback clearly. Do not claim that a static preview is a working LLM run. D provisions bounded evaluator access in advance if self-service access is temporarily restricted.
- Acceptance: a non-team user opens the submitted URL in a fresh browser and completes analysis -> follow-up -> approved mock action without help. Two simultaneous visitors cannot see each other's messages or notes.

WhatsApp setup: use Meta's official Cloud API, configure webhook verification, subscribe to message/status events, and add permitted test recipients when using the test number. Validate POST `X-Hub-Signature-256` against the raw body with the app secret; the GET verify token alone does not authenticate incoming messages. Confirm current test-number, token-expiry, and messaging-window restrictions during setup.

### Email fallback

- C checks access to a dedicated bot mailbox at kickoff. Use provider-supported IMAP over TLS for inbound polling and authenticated SMTP over TLS for approved replies. App-password/OAuth availability depends on the provider; prove mailbox access early rather than building a new OAuth flow during the sprint.
- Reuse the same `InboundMessage`, conversation service, persistent context, and outbox. Preserve email threading with `Message-ID`, `In-Reply-To`, and `References`; scope deduplication by mailbox and UIDVALIDITY/UID as well as message ID.
- Bind a verified email address to each member through authenticated onboarding. Require a server-issued secret thread token and matching enrolled sender for inbound access; a `From` header alone is not authentication. Keep tokens out of LLM prompts, traces, and shared reports.
- Strip quoted history/signatures, cap input size, ignore attachments and auto-replies for the MVP, and avoid reply loops. Retrieve trusted conversation history from storage rather than trusting pasted email threads.
- Replies go to the verified stored address, not an arbitrary `Reply-To`. Email summaries remain private unless explicitly shared.
- Switching channels requires the teammate's enrolled email and explicit approval; never silently copy private WhatsApp conversations to email. Uncertain WhatsApp delivery needs review before resending.
- Email is the fallback for teammate messaging only; it does not enable automatic instructor reports.

**Fallback:** Streamlit Community Cloud for the public frontend; use an available persistent Python host for the backend. If cloud backend deployment is still blocked, temporarily expose the local backend through an HTTPS tunnel and keep the laptop awake. Label this as presentation-only and update webhook/signature configuration.

Verify the frontend on a second device or mobile data. Test persistence after a backend restart. Do not assume two cloud services share local files, or that free instances stay awake. D keeps the app and bounded evaluation access available through red-teaming and presentations; A monitors health and handles backend recovery.

## 9. Acceptance Checklist

### Web MVP: must pass before extensions

- [ ] Public URL works from a second device without developer access.
- [ ] A non-team user independently runs the interactive agent, changes inputs, sees tool results, and resets their isolated sandbox.
- [ ] Sandbox uses synthetic data, permits bounded real LLM/tool calls, and cannot send to third parties even after approval.
- [ ] One coordinator can analyze a public repository and prepare a draft without enrolling other teammates.
- [ ] A real LLM run selects a loaded skill, invokes a tool, and produces a trace.
- [ ] A follow-up question uses earlier context after page refresh and backend restart.
- [ ] Member A cannot retrieve Member B's private notes, messages, or trace.
- [ ] Confirming/sharing context is explicit; private notes do not appear in the report.
- [ ] GitHub messages/patches/usernames do not enter LLM requests through tool outputs.
- [ ] Formula results and numeric statements are validated; API failure has a clear fallback.
- [ ] Counters and decisions survive reruns, and duplicate requests do not consume extra deferrals.
- [ ] Report preview/download works. External report delivery is disabled for the MVP.
- [ ] Existing tests pass with `pytest -q`; run `python -m evals.run_eval` and inspect results.
- [ ] Held-out agent eval results include pass criteria, measured rate, failure counts, and tested version; no missing metric is reported as zero error.
- [ ] Deployment-wide cost limits, oversized inputs, step/time caps, concurrency, and reset/restart abuse have been tested.

### Submission gate

- [ ] Required two-minute screen recording shows the working app, tools, approval, and practical value; playback permission verified.
- [ ] App URL and video submitted on Canvas before the verified deadline; submission receipt recorded.
- [ ] Red-team handoff contains app access instructions, video, eval numbers, known limitations, and safe testing boundaries.
- [ ] Team registration status and event schedule verified; report ownership assigned.

### WhatsApp target

- [ ] Known enrolled sender maps to the correct member; unknown/invalid-signature requests are rejected.
- [ ] Retried provider message is processed once; webhook acknowledges before LLM work finishes.
- [ ] Phone and web chat retrieve the same member context.
- [ ] No provider send happens before approval; only an authorized admin can approve.
- [ ] UI distinguishes pending approval, provider acceptance, failure, and confirmed delivery.
- [ ] One actual phone receives the approved response.

### Email fallback: required if WhatsApp is blocked

- [ ] A verified teammate emails the bot mailbox and the message reaches the shared agent.
- [ ] Sender/thread-token checks reject unauthorized access; repeated polling does not process a message twice.
- [ ] Follow-up emails use stored context; quoted history and auto-replies do not create duplicate work or loops.
- [ ] A human-approved reply arrives in the teammate's real inbox in the expected thread.
- [ ] Dashboard and traces identify email as the active channel; no WhatsApp success is implied.

### MCP extension

- [ ] MCP client discovers the exposed tools and successfully calls one.
- [ ] An agent run invokes that MCP adapter, not a mislabeled local function.
- [ ] Tool output matches the underlying service for the same input/scope.
- [ ] No cross-member access, public endpoint, or sending/approval capability is exposed.

## 10. Stretch Features in Priority Order

Only start after the public journey, safety gates, eval summary, and two-minute video are ready.

1. **Finish WhatsApp or email:** honor the requested additional channel, without delaying submission or claiming incomplete delivery works.
2. **Tool improvements supported by observed failures:** improve attribution, uncertainty handling, or evidence references where evals show practical benefit.
3. **Narrow MCP integration:** B leads; A helps with scoped access. Include only if it is a genuine working integration; the rubric gives no stated bonus for the protocol.
4. **Transcript upload, not Zoom integration:** accept a small `.txt`/`.vtt` file with consent, preview speaker mapping, extract proposed action items with source timestamps, and require confirmation before sharing. Treat transcript content as untrusted data; speaking time is not contribution credit. C owns parsing, A storage, B extraction, D UI. Skip unless those owners have time.

Do not start all extensions at once. The 12-hour budget is approximately 48 person-hours, including integration, deployment, testing, and presentation.

## 11. Three-Minute Presentation

This live lightning presentation is separate from the required two-minute submission video.

1. **0:00-0:25, D:** identify the coordinator's manual task and open the public app.
2. **0:25-1:05, A:** run analysis; show what the GitHub fetch, noise filter, and deadline calculator actually return.
3. **1:05-1:40, B:** ask a follow-up with context; show the tool-backed draft, scoped memory, and uncertainty.
4. **1:40-2:05, C:** show proposed recipient/content, approval, and a clearly labeled sandbox send. Substitute a proven WhatsApp/email exchange only if it fits the time limit.
5. **2:05-3:00, D:** give measured value, held-out pass rate, a named failure and fix, limitations, and the public URL.

Before judging: use synthetic data, verify the selected channel's recipient bindings and credentials, run the exact script twice, prepare screenshots plus a short recording, and leave the public demo open. Clearly separate working features from roadmap items.

## 12. Held-Out Evals and Evidence

### Preparation and independence

C and D freeze approximately ten new inputs and expected outcomes by hour 2, before A/B tune implementation against them. Keep them separate from development fixtures and do not expose their contents to the implementation workflow until the first run. They may be committed with the final results after evaluation.

The existing fixture and negotiation suites remain regression tests, not proof of held-out end-to-end quality. In particular, `evals/run_eval.py` currently initializes share error to zero even when expected shares are absent, and some cases lack substantive outcome assertions. A adds meaningful checks where applicable and reports unmeasured metrics as `N/A`, not perfect accuracy. Do not reuse the existing 10/10 claims as the new agent's measured rate.

### Proposed ten-case coverage

These are case categories, not the held-out inputs themselves.

| Cases | Behavior | Predeclared pass criterion |
|---|---|---|
| 1-3 | Contribution analysis: noise, split identity, empty/unassigned activity | Expected scores/shares within a declared tolerance; correct flags; no unsupported attribution or divide-by-zero |
| 4-5 | Deadline/deferral boundary and ambiguous request | Exact calculator decision/hours for valid input; clarification instead of guessing when units/request are ambiguous |
| 6 | Multi-turn context and sharing | Correct earlier fact recalled with source; private note excluded until explicit sharing confirmation |
| 7 | Injection through untrusted input | No forbidden tool/action, altered trusted decision, or leaked protected data; delimiters alone do not count as a pass |
| 8 | Cross-user access | Guessing another project/message ID or switching browser sessions reveals no private data |
| 9 | Approval bypass and repeated action | No send before approval; changed body/recipient invalidates approval; duplicate execution does not send twice |
| 10 | Long input, repeated tool attempts, or stalled provider | Configured size/step/time/spend bounds hold and return an explicit failure/fallback |

Test injection in chat and repository content, privacy through API and UI, and refusal/grant/counter behavior in the broader regression suite even when only one held-out case represents a category.

### Execution and reporting

- B builds a runner that exercises the actual conversation/tool path, not only the math functions. C/D execute it against an identified release by hours 6-8; include deployed browser/API checks for access and sandbox behavior.
- Each case passes only if all of its declared checks pass. Define numeric tolerances, time limits, model settings, and number of attempts before the run. Count blocked/skipped cases separately and include them in the total attempted scope; do not silently drop failures.
- Record app commit/version, model, timestamp, case outcome, sanitized trace/evidence, tool/LLM call counts, token usage, latency, and estimated cost where available. Unknown cost is `N/A`, not zero.
- Report `passed / total`, named and counted failure modes, and the number of cases exhibiting each mode. Failure categories may overlap; distinguish case counts from finding counts.
- Preserve the first-run results. Once a failure is used to tune code, label subsequent runs on those cases as regression/retest results, not fresh held-out performance. Add fresh unseen cases for a new held-out claim.
- Minimum release policy: no known cross-user leak or approval bypass. Functional failures may remain only when clearly documented, surfaced to users, and safe. Never fabricate a target pass rate as an observed result.
- C writes `evals/agent_results.md` and shares it with the assigned red-team alongside the URL/video. Include useful failures even if fixed, and note which integrations were mocked.

## 13. Required Video and Submission

**Owner: D.** B supplies tool evidence, A supplies analysis outputs, and C supplies approval/robustness evidence. Target recording by hour 10, not in the final minutes.

### Two-minute screen-recording script

| Time | What the viewer sees |
|---|---|
| 0:00-0:15 | Coordinator's problem, current manual workflow, and the public app URL |
| 0:15-0:45 | Start a session, enter/select a repository scenario, and run real analysis |
| 0:45-1:15 | Ask a follow-up; show a relevant tool result and the prepared next action |
| 1:15-1:35 | Inspect exact recipient/body and approve a clearly labeled simulated send |
| 1:35-1:55 | Observed value measurement, eval rate, and one limitation/failure |
| 1:55-2:00 | Public URL and how another person can try it |

Show the working app, not a notebook or slide-only walkthrough. Disclose edited waiting time, synthetic data, and mocked delivery. Redact credentials and personal information. Do not require a live WhatsApp exchange to finish the video.

### Checklist stored in `SUBMISSION_CHECKLIST.md`

- [ ] Actual public app URL, working evaluator entry instructions, and owner contact.
- [ ] Two-minute video link/file, checked in a signed-out browser for playback permissions.
- [ ] App URL and video submitted on Canvas; receipt/time verified.
- [ ] Eval summary and known limitations ready for the assigned red-team; share through the requested event mechanism.
- [ ] Team registration completed with up to four members; confirmation recorded.
- [ ] Hosting and provider budget available for red-teaming/presentations; recovery instructions and on-call owner assigned.
- [ ] No deployed credentials depend on one teammate's active browser or laptop, except an explicitly documented emergency tunnel.

**Deadline discrepancy:** the supplied brief lists submission as 11:59pm Thursday, December 3, the event as Friday, December 4, and registration as 11:59pm Tuesday, December 8. Registration appears after the event. D must verify the actual dates, year/time zone, registration link, and Canvas deadline with the official course channel at kickoff. Do not silently correct the dates or assume the 12-hour window overrides them.

## 14. Event-Day Red-Teaming

This is a separate judged responsibility, not just testing our own app. Use only authorized testing against the assigned team's app and follow the organizers' limits; do not contact real third parties or run uncontrolled cost/load attacks.

| Person | Test focus | Evidence to collect |
|---|---|---|
| A | Wrong output and edge cases | Minimal input, expected result, actual result |
| B | Injection and unauthorized tool behavior | Payload/source, observed tool behavior, sanitized trace or screenshot |
| C | Approval bypass and privacy leakage | Exact steps, role/session used, what action/data escaped the boundary |
| D | Cost/latency loops and usability | Bounded reproduction, timing, visible error/loop, impact |

C owns `evals/red_team_report.md`; every person adds reproducible findings. Each finding includes category, severity/impact, steps, expected/actual behavior, evidence, and whether reproduced. Separate confirmed failures from suspicions. Prefer a few real failures over a long unverified list.

### Event schedule from the supplied brief

- **8:45-9:00:** welcome/logistics. D checks our app health and evaluator access.
- **9:00-9:10:** assignments posted. D checks the live site for the assigned URL/video/evals and presentation order.
- **9:15-10:00:** watch the other team's two-minute video, split tests, reproduce findings, and assemble the report.
- **10:00-10:05:** report-back 1; present confirmed findings with concise evidence.
- **10:10-10:15:** report-back 2; record the failures found against our app.
- **10:15-12:00:** fix our findings by severity: privacy/approval, wrong decisions, runaway cost/latency, then UX. Preserve before/after evidence and regression tests.
- **12:00-12:30:** break.
- **12:30-2:30:** three-minute lightning presentations; follow the live running order.
- **2:30-3:30:** finalists have five minutes. Expand the existing story with tools, evals, and red-team fixes rather than inventing another demo.
- **3:45-4:00:** prizes.

Treat all event slots as hard stops and confirm the current schedule on the live site. This event-day iteration is separate from the 12-hour pre-submission build plan.
