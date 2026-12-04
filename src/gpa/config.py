import os

NUDGE_THRESHOLD = 0.60
WORKING_HOURS_PER_DAY = 4
PACE_LINES_PER_HOUR = 25
DEFER_BUFFER = 0.20
MIN_HOURS_BEFORE_DEADLINE = 2
MAX_DEFERRALS = 2
NUDGES_PER_DAY = 2
MIN_HOURS_BETWEEN_NUDGES = 4
QUIET_START = 22
QUIET_END = 8
TIMEZONE = "America/New_York"
PER_COMMIT_CAP = 300   # legacy name; the cap is now applied per file (PER_FILE_CAP)
PER_FILE_CAP = PER_COMMIT_CAP
PER_COMMIT_MAX = 10 * PER_FILE_CAP   # whole-commit ceiling (e.g. a squash-merged PR)
COMMENT_LINE_WEIGHT = 0.3
IPYNB_WEIGHT = 0.2
REVIEW_WEIGHT = 15
MAX_COMMITS = 300
MAX_AGENT_STEPS = 10
MAX_LLM_CALLS_PER_SESSION = 30
MAX_ANALYSES_PER_SESSION = 3
MAX_CHAT_TURNS_PER_SESSION = 40
TOOL_RESULT_MAX_CHARS = 8000
LATE_SURGE_FRACTION = 0.70
LATE_SURGE_MIN_COMMITS = 2   # one commit is never a surge
LATE_SURGE_MARGIN = 0.30      # must be this much later than the rest of the team
LATE_SURGE_RATE = 3.0        # last-48h pace at least 3x the member's own earlier pace
BURST_COMMITS = 6
BURST_MINUTES = 60
PEER_MIN_RESPONSES = 2
PEER_TIMEOUT_HOURS = 12
PEER_CREDIT_CAP = 0.25
PEER_OPEN_CHECKS = 20

# Code survival (git blame on HEAD): bounded so one analysis cannot hang the server.
SURVIVAL_MAX_REPO_KB = 50_000
SURVIVAL_CLONE_SECONDS = 15
SURVIVAL_BLAME_SECONDS = 10

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
DAILY_LLM_CALL_CAP = int(os.environ.get("DAILY_LLM_CALL_CAP", "500"))

# Public-service limits. Database counters, not browser state, enforce quotas.
MESSAGE_MAX_CHARS = 4000
REQUEST_MAX_BYTES = 32768
SESSION_HOURS = 24
SESSION_LLM_CALLS = 45   # ~30 AI-answered turns per visitor at ~1.5 calls a turn (SESSION_MESSAGES caps at 40)
SESSION_MESSAGES = 40
SESSION_ANALYSES = 8
# Failed fetches (unknown repo, GitHub down) are refunded, but only this many per session,
# so a loop of bad repo names cannot spend the server's GitHub quota for free.
SESSION_FAILED_ANALYSES = 5
SESSIONS_PER_IP_DAY = 40   # per public IP; campus Wi-Fi puts many people behind one IP (5 locked out
                           # a whole room). Still stops F7's 37-sessions-in-a-second burst.
SESSIONS_PER_DAY = 400     # DAILY_LLM_CALL_CAP still bounds AI cost
# Railway's edge overwrites X-Real-IP with the real client address; elsewhere a visitor could
# set it, so it is trusted only on Railway (which always sets RAILWAY_PROJECT_ID) or on request.
TRUST_X_REAL_IP = os.environ.get("TRUST_X_REAL_IP", "true" if os.environ.get("RAILWAY_PROJECT_ID") else "false") == "true"
DAILY_RESERVED_TOKENS = int(os.environ.get("DAILY_RESERVED_TOKENS", "5000000"))
HISTORY_MESSAGES = 12
CONTEXT_NOTES = 20
NOTE_MAX_CHARS = 1200
TURN_TIMEOUT_SECONDS = 60
PROVIDER_TIMEOUT_SECONDS = 12
LLM_OUTPUT_TOKENS = 700
WORKER_POLL_SECONDS = 0.25
LIVE_COMMIT_LIMIT = 50          # without GITHUB_TOKEN (60 GitHub requests/hour)
LIVE_BRANCH_LIMIT = 8           # branches scanned for live analysis
GITHUB_FETCH_WORKERS = 8        # parallel commit-detail requests; with a token up to MAX_COMMITS are read
LIVE_REVIEW_PR_LIMIT = 5
GITHUB_BODY_LIMIT = 2_000_000
GITHUB_CACHE_SECONDS = 600
GITHUB_CACHE_ENTRIES = 32
PROJECT_MEMBER_LIMIT = 20
SANDBOX_FIXTURE_DEFAULT = "freerider"
