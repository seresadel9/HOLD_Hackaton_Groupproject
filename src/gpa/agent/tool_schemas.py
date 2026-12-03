ANALYSIS_TOOLS = [
    {
        "name": "fetch_repo_activity",
        "description": "Fetch commit and review activity from a GitHub repo or demo fixture.",
        "input_schema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "owner/name format"},
                "demo_fixture": {"type": "string", "description": "Name of a demo fixture (e.g. freerider)"},
            },
        },
    },
    {
        "name": "merge_identities",
        "description": "Map git authors (email, login) to team members.",
        "input_schema": {
            "type": "object",
            "properties": {
                "use_session_activity": {"type": "boolean", "description": "Use the activity already fetched in this session"},
            },
        },
    },
    {
        "name": "score_commits",
        "description": "Score commits with noise filtering.",
        "input_schema": {
            "type": "object",
            "properties": {
                "use_session_data": {"type": "boolean", "description": "Use session activity and mapping"},
            },
        },
    },
    {
        "name": "compute_shares",
        "description": "Compute each member's contribution share vs fair share.",
        "input_schema": {
            "type": "object",
            "properties": {
                "use_session_data": {"type": "boolean", "description": "Use session scores and activity"},
            },
        },
    },
    {
        "name": "check_deadline",
        "description": "Compute deadline proximity and per-member remaining work.",
        "input_schema": {
            "type": "object",
            "properties": {
                "use_session_data": {"type": "boolean", "description": "Use session stats"},
            },
        },
    },
    {
        "name": "nudge_decision",
        "description": "Decide whether to nudge each flagged member and at what tone.",
        "input_schema": {
            "type": "object",
            "properties": {
                "use_session_data": {"type": "boolean", "description": "Use session stats and deadline info"},
            },
        },
    },
]

NEGOTIATION_TOOLS = [
    {
        "name": "get_my_status",
        "description": "Get the current member's contribution ratio, hours left, remaining work, deferrals left, and personal due time.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "negotiate_deferral",
        "description": "Request a deadline deferral for the current member.",
        "input_schema": {
            "type": "object",
            "properties": {
                "requested_hours": {"type": "number", "description": "Hours of additional time requested"},
                "reason_category": {
                    "type": "string",
                    "enum": ["exam", "illness", "other_course", "family", "none"],
                    "description": "Category of reason for the request",
                },
            },
            "required": ["requested_hours", "reason_category"],
        },
    },
]
