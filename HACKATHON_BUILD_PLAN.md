# FairShare: Four-Person, 12-Hour Build Plan

Status: proposed implementation plan; no features in this document are implemented by writing it.

This is the execution plan for the next 12 hours. It supersedes the implementation assumptions in `PRESENTATION_PLAN.md` and the original work split in `CONTRIBUTING.md` for this sprint.

## 1. Product and Scope

**Pitch:** FairShare combines GitHub activity with private teammate check-ins to help a team notice blockers, discuss contributions, and negotiate feasible work plans before its deadline.

**Presentation:** a public Streamlit website plus a teammate sending WhatsApp messages from a phone. The website shows contribution evidence, consented context, approval controls, and actual agent tool calls.

**Messaging priority:** WhatsApp first, using Meta's official WhatsApp Cloud API directly. If WhatsApp is blocked, switch to two-way email. Twilio is not a dependency. Both channels use the same agent, member context, and approval gate.

Do not describe GitHub activity as total effort. A teammate's design or research work can appear as attributed context without silently changing the code-contribution score.

### Delivery tiers

| Tier | Deadline | Required outcome |
|---|---|---|
| Public preview | Hour 2 | A real HTTPS frontend URL opens a synthetic demo dashboard. |
| Web MVP | Hour 6 | Public demo, protected member chat, persistent context, real LLM tool use, explicit skill selection, deterministic decisions, and report preview/download work together. |
| Target demo | Hour 8 | A teammate sends a WhatsApp message (or email if WhatsApp is blocked), uses the same member context, and receives a human-approved reply. |
| Extensions | Hours 8-10 | Prioritize one real MCP client/server round trip; add transcript upload only if the core path is stable. |
| Frozen release | Hours 10-12 | No new features. Test, fix blockers, rehearse, and record a fallback demo. |

MCP is strongly recommended, but it must not block the usable product. If the organizers require MCP, move the narrow MCP integration into the hour-6 gate and defer live GitHub/UI polish. The official rubric has not been verified.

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
  test_conversation.py, test_skills.py # B
  test_whatsapp.py, test_delivery.py # C
  test_email.py                     # C: if email fallback is activated
  test_demo_smoke.py                # D
  ...existing tests...
deploy/
  README.md                         # D: service commands, URLs, recovery steps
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

The web chat uses the same conversation service. Direct responses inside a member's authenticated web chat are not proactive external sends. WhatsApp/email replies and nudges remain approval-gated for this demo; the presenter visibly approves them.

The frontend never opens the database directly. The backend owns data, credentials, identity checks, decisions, and action state.

## 4. State and Interfaces: Agree in the First 30 Minutes

### Shared contracts

Use Pydantic request/response models in `contracts.py`. All timestamps are UTC; all records are project-scoped; opaque IDs are not credentials.

| Contract | Minimum fields |
|---|---|
| `RequestContext` | `project_id`, authenticated `member_id` or admin role, `request_id` |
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
| `GET /demo` | Public, fixed synthetic dashboard/report; no paid LLM call. |
| `GET /projects/{id}` | Scoped member/admin project snapshot. |
| `POST /projects/{id}/analysis` | Admin; refresh fixture or configured repository analysis. |
| `POST /projects/{id}/messages` | Authenticated member; enqueue once, return message/job ID. |
| `GET /projects/{id}/messages/{message_id}` | Same member/admin policy; return processing state and reply. |
| `POST /projects/{id}/context/{note_id}/confirm` | Note owner; confirm/correct summary and explicitly choose sharing. |
| `GET /webhooks/whatsapp` | Meta webhook subscription challenge; validate the configured verify token. |
| `POST /webhooks/whatsapp` | Validate Meta's signature over the raw body, then enrolled sender; durable insert then quick acknowledgement. |
| `GET /projects/{id}/outbox` | Admin; pending drafts and send state. |
| `POST /projects/{id}/outbox/{action_id}/approve` | Admin; approve exact content, then queue delivery. |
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
- **Skills:** actual workflow instructions loaded by the app, with triggers, allowed tools, steps, and fallback behavior. Documentation files alone do not make a working skill layer.
- **MCP:** optional protocol adapter over the same tool implementation. Start with read-only `get_my_status` and `get_my_context`, scoped to one server-bound member session.

For the MCP extension, use a private stdio server launched by the backend and an actual MCP client adapter. Bind an allowlisted scope at startup; the model cannot choose another member. Return only authorized, sanitized results. Avoid moving every existing tool across MCP in 12 hours.

Only label a trace `transport=mcp` when it actually traversed MCP. Local function calls remain `transport=local`. The frontend calls the backend, not MCP directly.

## 6. Parallel Ownership

| Person | Primary responsibility | Deliverable at hour 6 | Deliverable at hour 8 |
|---|---|---|---|
| A: Backend/data lead | Contracts, persistence, auth, analysis/report services, deterministic rules | Shared backend with authenticated state, durable jobs, fixture analysis and scoped context | Stable state across web and WhatsApp; integration fixes |
| B: Agent lead | Conversation orchestration, LLM/tools, skills, memory, validators | Real multi-turn web chat with tool trace and deterministic negotiation | WhatsApp messages use the same flow; MCP prep if stable |
| C: Messaging lead | WhatsApp enrollment/webhook/send; email fallback if blocked; persistent outbox | Active channel ingestion, duplicate protection, approval and delivery adapter tested with mocks | Live WhatsApp or email completes approved reply round trip |
| D: Frontend/release lead | Streamlit API integration, public deployment, demo UX | Public synthetic demo plus protected member/admin views | Website visibly reflects phone messages, approval, and send status |

Do not reassign one person just to the already-written scoring engine. Most new effort is orchestration, persistence, messaging, and presentation.

### Dependency handoffs

- A publishes contract models and sample payloads by hour 0.5. B/C/D use those fixtures immediately.
- A provides repository and job interfaces by hour 2. Until then, B and C use injected in-memory test doubles.
- B provides `handle_message(context, inbound_message) -> AgentReply`; no Streamlit or messaging-provider imports in this service.
- C provides `deliver_approved_action(context, action_id)`; only trusted server code can call it.
- D uses `ui/api_client.py` as the only UI/backend boundary; mock responses switch to the deployed API by hour 4.
- Each person writes tests beside their module. D coordinates release merges; owners resolve their own conflicts.

## 7. Twelve-Hour Schedule

All times are elapsed from kickoff. Each row is parallel work, not four sequential assignments.

| Time | A: Backend/data | B: Agent | C: Messaging/outbox | D: UI/release | Exit gate |
|---|---|---|---|---|---|
| 0-0.5h | Freeze contracts, auth scope, DB tables | Agree skill/tool boundaries | Check Meta app/API access, test recipients, and fallback mailbox credentials | Confirm hosting access and deployment budget | Named owners, payload samples, deployment access |
| 0.5-2h | API health/demo snapshot, DB/repository skeleton | Skill loader, conversation service with mock storage | Prove WhatsApp access, webhook signature checks; decide fallback by hour 2 | Deploy existing Streamlit synthetic demo and backend skeleton | Public HTTPS URLs; WhatsApp or email path selected |
| 2-4h | Persistent analysis/context/jobs, scoped auth | Pass real history to LLM; tools, notes and validators | Persistent outbox, dedupe; WhatsApp webhook or fallback IMAP poller | Replace session-owned business state with API client; member/admin views | First integrated web message, tool result, saved reply |
| 4-6h | Restart/isolation tests; counters; sanitized tool boundary | Check-in and negotiation end-to-end; trace and failure states | Approval/send tests; first live inbound on selected channel | Report download, context confirmation, trace view, public-demo protection | Web MVP accepted; tag/release checkpoint |
| 6-8h | Fix shared-state/permission issues | Verify selected channel and web share context | Complete live approved outbound through WhatsApp or SMTP | Channel-driven dashboard refresh; run demo on another device | WhatsApp or email round trip accepted |
| 8-10h | Stabilize backend; transcript persistence only if selected | Narrow MCP server/client round trip, tests | Messaging reliability, assist integration; transcript parser only if selected | Polish approved flow; deployment runbook; transcript UI only if selected | Extensions accepted individually; feature freeze at hour 10 |
| 10-11h | Run regression/eval checks | Injection/context/privacy tests | Retry/failure and live-channel smoke tests | Full rehearsal on public URL; capture backup recording | Release candidate, no critical failures |
| 11-12h | Fix only demo blockers | Prepare agent/tool explanation | Prepare phone or email client; verify enrolled identities | Final deploy, second rehearsal, slides and URLs | Ready to present |

### Stop rules

- Hosting blocked at hour 1: D starts the fallback deployment immediately.
- WhatsApp API/account setup blocked at hour 2: C stops WhatsApp work and implements email using the prechecked mailbox. Do not spend the day on account setup.
- WhatsApp still has no live inbound by hour 4: switch to email immediately, before the hour-8 integration deadline.
- Integration incomplete at hour 4: everyone prioritizes web chat -> backend -> agent -> stored reply. Pause optional UI work.
- Web MVP fails its hour-6 gate: no MCP or transcript work until it passes.
- By hour 8, demonstrate WhatsApp or the email fallback. If neither works, report the messaging requirement as incomplete; web chat is only an emergency demonstration, not a substitute for the requested fallback.
- Hour 10: freeze features regardless of progress.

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

Use individual member invite credentials for the four enrolled teammates and a separate admin credential, entered through a login form. Backend checks role/project on every request. Do not use the existing Perspective dropdown as authorization. Public visitors see read-only fixtures; no unauthenticated paid LLM or sending endpoints.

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

Verify the frontend on a second device or mobile data. Test persistence after a backend restart. Do not assume two cloud services share local files, or that free instances stay awake.

## 9. Acceptance Checklist

### Web MVP: must pass before extensions

- [ ] Public URL works from a second device without developer access.
- [ ] Public demo shows synthetic data only and cannot trigger paid calls or sends.
- [ ] A real LLM run selects a loaded skill, invokes a tool, and produces a trace.
- [ ] A follow-up question uses earlier context after page refresh and backend restart.
- [ ] Member A cannot retrieve Member B's private notes, messages, or trace.
- [ ] Confirming/sharing context is explicit; private notes do not appear in the report.
- [ ] GitHub messages/patches/usernames do not enter LLM requests through tool outputs.
- [ ] Formula results and numeric statements are validated; API failure has a clear fallback.
- [ ] Counters and decisions survive reruns, and duplicate requests do not consume extra deferrals.
- [ ] Report preview/download works. External report delivery is disabled for the MVP.
- [ ] Existing tests pass with `pytest -q`; run `python -m evals.run_eval` and inspect results.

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

1. **Narrow MCP integration:** B leads; A helps with authorized context access. Prefer this over adding another data source.
2. **Transcript upload, not Zoom integration:** accept a small `.txt`/`.vtt` file with consent, preview speaker mapping, extract proposed action items with source timestamps, and require confirmation before sharing. Treat transcript content as untrusted data; speaking time is not contribution credit. C owns parsing, A storage, B extraction, D UI. Skip unless those owners have time.
3. **Polish:** clearer onboarding, live refresh, diagrams, and a second fixture scenario.

Do not start all extensions at once. The 12-hour budget is approximately 48 person-hours, including integration, deployment, testing, and presentation.

## 11. Three-Minute Presentation

1. **0:00-0:30, D:** open the public URL. Explain "GitHub evidence misses some work" and show the fixture dashboard.
2. **0:30-1:00, A:** show the deterministic score, noise filtering, and separate context section.
3. **1:00-1:45, C:** send a WhatsApp check-in from an enrolled phone, or email the agent if WhatsApp was blocked. Show the pending reply; presenter approves; the phone/inbox receives it. Allow for email polling latency in rehearsal.
4. **1:45-2:20, B:** ask a follow-up referencing the first message. Show the skill, retrieved context, and actual tool trace. Show MCP transport only if implemented.
5. **2:20-3:00, D:** show permission to share a summary, report preview, and privacy controls. Close with limitations and the public URL.

Before judging: use synthetic data, verify the selected channel's recipient bindings and credentials, run the exact script twice, prepare screenshots plus a short recording, and leave the public demo open. Clearly separate working features from roadmap items.
