"""Group Project Auditor — Streamlit entry point."""
from __future__ import annotations
import os
import re
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="Group Project Auditor",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

import sys
sys.path.insert(0, str(Path(__file__).parent))

from src.gpa import config, clock
from src.gpa.models import Member, Project, RepoActivity, CommitScore, MemberStats
from src.gpa.tools import outbox as outbox_mod
from src.gpa.tools.identities import merge_identities
from src.gpa.tools.scoring import score_commits
from src.gpa.tools.shares import compute_shares
from src.gpa.tools.deadline import check_deadline
from src.gpa.tools.nudges import nudge_decision
from src.gpa.tools.negotiation import negotiate_deferral, record_deferral
from src.gpa.tools.report import generate_report
from src.gpa.agent import loop as agent_loop
from src.gpa.agent.llm import LLMClient, BudgetExceeded, get_session_calls
from src.gpa.agent import tool_schemas, prompts, validators

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "repos"

# ── custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
/* ── Global ── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
}

/* ── Sidebar ── */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0f172a 0%, #1e293b 100%);
    border-right: 1px solid #334155;
}
[data-testid="stSidebar"] * {
    color: #e2e8f0 !important;
}
[data-testid="stSidebar"] .stSelectbox label,
[data-testid="stSidebar"] .stSlider label,
[data-testid="stSidebar"] .stCheckbox label {
    color: #94a3b8 !important;
    font-size: 0.8rem !important;
    letter-spacing: 0.05em !important;
    text-transform: uppercase !important;
}
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2 {
    color: #f8fafc !important;
    font-weight: 700;
}
[data-testid="stSidebar"] .stCaption {
    color: #64748b !important;
    font-size: 0.75rem !important;
}

/* ── Main content ── */
.main .block-container {
    padding-top: 2rem;
    padding-bottom: 3rem;
    max-width: 1200px;
}

/* ── Tabs ── */
.stTabs [data-baseweb="tab-list"] {
    gap: 0;
    background: #f8fafc;
    border-radius: 12px;
    padding: 4px;
    border: 1px solid #e2e8f0;
}
.stTabs [data-baseweb="tab"] {
    border-radius: 8px;
    color: #64748b;
    font-weight: 500;
    font-size: 0.875rem;
    padding: 8px 20px;
    transition: all 0.2s;
}
.stTabs [aria-selected="true"] {
    background: white !important;
    color: #0f172a !important;
    box-shadow: 0 1px 3px rgba(0,0,0,0.1);
}

/* ── Headers ── */
h1 { font-weight: 700; color: #0f172a; letter-spacing: -0.02em; }
h2 { font-weight: 600; color: #1e293b; }
h3 { font-weight: 600; color: #334155; }

/* ── Metric cards ── */
[data-testid="stMetric"] {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    padding: 1rem 1.25rem;
}
[data-testid="stMetricValue"] {
    font-weight: 700;
    font-size: 1.75rem;
    color: #0f172a;
}
[data-testid="stMetricLabel"] {
    font-size: 0.75rem;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 500;
}

/* ── Primary button ── */
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
    color: white;
    border: none;
    border-radius: 10px;
    font-weight: 600;
    padding: 0.6rem 1.5rem;
    font-size: 0.9rem;
    transition: all 0.2s;
    box-shadow: 0 2px 8px rgba(99,102,241,0.3);
}
.stButton > button[kind="primary"]:hover {
    transform: translateY(-1px);
    box-shadow: 0 4px 16px rgba(99,102,241,0.4);
}
.stButton > button[kind="primary"]:disabled {
    background: #cbd5e1;
    box-shadow: none;
    transform: none;
}

/* ── Secondary button ── */
.stButton > button[kind="secondary"] {
    background: white;
    border: 1.5px solid #e2e8f0;
    border-radius: 10px;
    font-weight: 500;
    color: #374151;
    transition: all 0.2s;
}
.stButton > button[kind="secondary"]:hover {
    border-color: #6366f1;
    color: #6366f1;
}

/* ── Expanders ── */
details[data-testid="stExpander"] {
    border: 1px solid #e2e8f0 !important;
    border-radius: 10px !important;
    background: #fafafa !important;
}
details[data-testid="stExpander"] summary {
    font-weight: 500;
    color: #374151;
}

/* ── Info/warning/success boxes ── */
.stAlert {
    border-radius: 10px;
    border-left-width: 4px;
}

/* ── Chat ── */
[data-testid="stChatMessage"] {
    border-radius: 12px;
    margin-bottom: 0.5rem;
}

/* ── Dataframe ── */
[data-testid="stDataFrame"] {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    overflow: hidden;
}

/* ── Divider ── */
hr {
    border: none;
    border-top: 1px solid #f1f5f9;
    margin: 1.5rem 0;
}

/* ── Badge-style pills ── */
.badge {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.03em;
}
.badge-green { background:#dcfce7; color:#15803d; }
.badge-yellow { background:#fef9c3; color:#a16207; }
.badge-red { background:#fee2e2; color:#b91c1c; }
.badge-gray { background:#f1f5f9; color:#64748b; }

/* ── Section sub-labels ── */
.section-label {
    font-size: 0.7rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #94a3b8;
    margin-bottom: 0.5rem;
}

/* ── Sidebar title ── */
[data-testid="stSidebar"] h1 {
    font-size: 1.1rem !important;
    padding-bottom: 0.25rem;
    border-bottom: 1px solid #334155;
    margin-bottom: 0.5rem;
}
</style>
""", unsafe_allow_html=True)

# ── session state defaults ────────────────────────────────────────────────────
def _init():
    defaults = {
        "project": None,
        "activity": None,
        "mapping": None,
        "scores": None,
        "stats": None,
        "deadline_info": None,
        "nudge_decisions": {},
        "nudge_history": {},
        "chat_messages": {},
        "last_deferral": {},
        "analyses_done": 0,
        "last_trace": [],
        "report_text": None,
        "rebuttals": {},
        "demo_mode": True,
        "acting_as": None,
        "auto_approve_same_tone": False,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

_init()

# ── API key helper ────────────────────────────────────────────────────────────
def _get_secret(key: str) -> str:
    env_val = os.environ.get(key, "")
    if env_val:
        return env_val
    try:
        return st.secrets.get(key, "")
    except Exception:
        return ""

has_key = bool(_get_secret("ANTHROPIC_API_KEY"))
has_token = bool(_get_secret("GITHUB_TOKEN"))

# ── sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🔍 Group Project Auditor")
    st.caption("MIT 15.773 HODLHack · Evidence-based accountability")

    st.divider()
    st.markdown('<p class="section-label">Demo Fixture</p>', unsafe_allow_html=True)
    fixture_names = sorted([f.stem for f in FIXTURES_DIR.glob("*.json")]) if FIXTURES_DIR.exists() else []
    fixture_options = ["(live GitHub repo)"] + fixture_names
    selected_fixture = st.selectbox("", fixture_options, label_visibility="collapsed")
    st.session_state["demo_mode"] = selected_fixture != "(live GitHub repo)"
    st.session_state["selected_fixture"] = selected_fixture if st.session_state["demo_mode"] else None

    st.divider()
    st.markdown('<p class="section-label">Simulated Clock</p>', unsafe_allow_html=True)
    hours_before_deadline = st.slider("Hours before deadline", 0, 336, 72, label_visibility="collapsed")
    if st.session_state.get("project"):
        proj: Project = st.session_state["project"]
        simulated_now = proj.deadline - timedelta(hours=hours_before_deadline)
        clock.set_now(simulated_now)
        st.caption(f"⏱ {simulated_now.strftime('%b %d, %H:%M UTC')}")
    else:
        clock.set_now(None)

    st.divider()
    st.markdown('<p class="section-label">Credentials</p>', unsafe_allow_html=True)
    st.caption(f"{'✅' if has_key else '⚠️'} Anthropic API key {'set' if has_key else 'not set — demo mode'}")
    st.caption(f"{'✅' if has_token else '⚠️'} GitHub token {'set' if has_token else 'not set (rate limited)'}")

    st.divider()
    st.markdown('<p class="section-label">Session Budget</p>', unsafe_allow_html=True)
    calls = get_session_calls()
    st.progress(calls / config.MAX_LLM_CALLS_PER_SESSION, text=f"LLM calls: {calls}/{config.MAX_LLM_CALLS_PER_SESSION}")
    analyses = st.session_state["analyses_done"]
    st.progress(analyses / config.MAX_ANALYSES_PER_SESSION, text=f"Analyses: {analyses}/{config.MAX_ANALYSES_PER_SESSION}")

    st.divider()
    st.session_state["auto_approve_same_tone"] = st.checkbox(
        "Auto-approve nudges (same/lower tone)", value=st.session_state["auto_approve_same_tone"]
    )
    st.caption(f"Model: `{config.ANTHROPIC_MODEL}`")
    st.caption("🔒 LLM receives only aggregate numbers & your own chat text. Never commit messages or diffs.")

# ── tabs ──────────────────────────────────────────────────────────────────────
tab_setup, tab_dash, tab_nudge, tab_report, tab_trace = st.tabs(
    ["⚙️ Setup", "📊 Dashboard", "💬 Nudge Center", "📄 Report", "🔬 Agent Trace"]
)

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def _run_analysis_direct(project, members, fixture, repo):
    from src.gpa.tools.github import fetch_repo_activity
    result = fetch_repo_activity(repo=repo or "", demo_fixture=fixture)
    if "error" in result:
        st.error(f"Error: {result['error']}")
        return False
    activity = RepoActivity.model_validate(result)
    authors = [(c.author_email, c.author_login) for c in activity.commits]
    mapping = merge_identities(authors, members)
    scores = score_commits(activity, mapping)
    now = clock.now()
    stats = compute_shares(scores, activity, members, now)
    deadline_info = check_deadline(project, stats, now)
    nd = {}
    for s in stats:
        m = next((x for x in members if x.id == s.member_id), None)
        if m:
            history = st.session_state["nudge_history"].get(s.member_id, [])
            nd[s.member_id] = nudge_decision(m, s, deadline_info, history, now)
    st.session_state.update({
        "activity": activity, "mapping": mapping, "scores": scores,
        "stats": stats, "deadline_info": deadline_info, "nudge_decisions": nd,
        "last_trace": [{"tool": "direct_pipeline", "input": {"fixture": fixture}, "output": "Analysis complete (no LLM)"}],
        "analyses_done": st.session_state["analyses_done"] + 1,
    })
    return True


def _run_analysis_agent(project, members, fixture, repo):
    from src.gpa.tools.github import fetch_repo_activity

    _refs: dict = {"activity": None, "mapping": None, "scores": None, "stats": None, "deadline_info": None}

    def _fetch(repo: str = "", demo_fixture: str = None, **_):
        r = fetch_repo_activity(repo=repo, demo_fixture=demo_fixture or fixture)
        if "error" not in r:
            _refs["activity"] = RepoActivity.model_validate(r)
        return r

    def _merge_ids(**_):
        act = _refs["activity"]
        if not act:
            return {"error": "No activity loaded"}
        authors = [(c.author_email, c.author_login) for c in act.commits]
        result = merge_identities(authors, members)
        _refs["mapping"] = result
        return {"assigned": len(result["mapping"]), "unassigned_count": len(result["unassigned"]),
                "unassigned": result["unassigned"][:5]}

    def _score(**_):
        act, mp = _refs["activity"], _refs["mapping"]
        if not act or not mp:
            return {"error": "Missing activity or mapping"}
        sc = score_commits(act, mp)
        _refs["scores"] = sc
        fc: dict[str, int] = {}
        for s in sc:
            for f in s.flags:
                fc[f] = fc.get(f, 0) + 1
        return {"total": len(sc), "flags": fc}

    def _shares(**_):
        act, sc = _refs["activity"], _refs["scores"]
        if not act or not sc:
            return {"error": "Missing data"}
        s = compute_shares(sc, act, members, clock.now())
        _refs["stats"] = s
        return [{"id": x.member_id, "ratio": round(x.ratio, 3), "flagged_low": x.flagged_low, "flags": x.flags} for x in s]

    def _deadline(**_):
        s = _refs["stats"]
        if not s:
            return {"error": "No stats"}
        info = check_deadline(project, s, clock.now())
        _refs["deadline_info"] = info
        return info

    def _nudge(**_):
        s, di = _refs["stats"], _refs["deadline_info"]
        if not s or not di:
            return {"error": "Missing data"}
        results = {}
        for stat in s:
            m = next((x for x in members if x.id == stat.member_id), None)
            if m:
                history = st.session_state["nudge_history"].get(stat.member_id, [])
                results[stat.member_id] = nudge_decision(m, stat, di, history, clock.now())
        return results

    tool_impls = {
        "fetch_repo_activity": _fetch, "merge_identities": _merge_ids,
        "score_commits": _score, "compute_shares": _shares,
        "check_deadline": _deadline, "nudge_decision": _nudge,
    }
    llm = LLMClient()
    user_msg = f"Analyse the {'demo fixture: ' + fixture if fixture else 'repo: ' + repo}. Members: {[m.name for m in members]}."
    result = agent_loop.run_agent(
        system=prompts.ANALYSIS_SYSTEM,
        user_content=user_msg,
        tools=tool_schemas.ANALYSIS_TOOLS,
        tool_impls=tool_impls,
        llm=llm,
    )
    for key in ("activity", "mapping", "scores", "stats", "deadline_info"):
        if _refs[key] is not None:
            st.session_state[key] = _refs[key]
    if _refs["stats"] and _refs["deadline_info"]:
        nd = {}
        for stat in _refs["stats"]:
            m = next((x for x in members if x.id == stat.member_id), None)
            if m:
                history = st.session_state["nudge_history"].get(stat.member_id, [])
                nd[stat.member_id] = nudge_decision(m, stat, _refs["deadline_info"], history, clock.now())
        st.session_state["nudge_decisions"] = nd
    st.session_state["last_trace"] = result.trace
    st.session_state["analyses_done"] += 1
    return result.text

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1: SETUP
# ═══════════════════════════════════════════════════════════════════════════════
with tab_setup:
    st.markdown("## Project Setup")

    col1, col2 = st.columns([2, 1])
    with col1:
        project_name = st.text_input("Project name", value="MIT 15.773 Final Project")
        if not st.session_state["demo_mode"]:
            repo_input = st.text_input("GitHub repo (owner/name)", placeholder="e.g. octocat/Hello-World")
        else:
            repo_input = ""
            st.info(f"📦 Demo fixture: **{st.session_state['selected_fixture']}**")
    with col2:
        start_date = st.date_input("Start date", value=datetime(2024, 11, 17).date())
        deadline_date = st.date_input("Deadline date", value=datetime(2024, 12, 5).date())
        deadline_time = st.time_input("Deadline time (UTC)", value=datetime(2024, 12, 5, 23, 59).time())

    st.markdown("### Team Members")
    n_members = st.number_input("Team size", min_value=2, max_value=8, value=4)
    default_members = [
        {"name": "Alice Chen", "emails": "alice@mit.edu", "github_login": "alice", "opted_in": True},
        {"name": "Bob Kim", "emails": "bob@mit.edu", "github_login": "bob", "opted_in": True},
        {"name": "Carol Davis", "emails": "carol@mit.edu", "github_login": "carol", "opted_in": True},
        {"name": "Dave Park", "emails": "dave@mit.edu", "github_login": "dave", "opted_in": False},
    ]
    member_rows = [
        {
            "Name": default_members[i]["name"] if i < len(default_members) else f"Member {i+1}",
            "Git emails (comma-sep)": default_members[i]["emails"] if i < len(default_members) else "",
            "GitHub login": default_members[i]["github_login"] if i < len(default_members) else "",
            "Opted in to nudges": default_members[i]["opted_in"] if i < len(default_members) else False,
        }
        for i in range(int(n_members))
    ]
    member_data = st.data_editor(member_rows, num_rows="fixed", key="member_editor", use_container_width=True)

    members = [
        Member(
            id=f"m{i+1}",
            name=row["Name"] or f"Member {i+1}",
            emails=[e.strip() for e in (row["Git emails (comma-sep)"] or "").split(",") if e.strip()],
            github_login=row["GitHub login"] or None,
            opted_in=bool(row["Opted in to nudges"]),
        )
        for i, row in enumerate(member_data)
    ]

    deadline_dt = datetime.combine(deadline_date, deadline_time).replace(tzinfo=timezone.utc)
    start_dt = datetime.combine(start_date, datetime.min.time()).replace(tzinfo=timezone.utc)
    project = Project(name=project_name, start=start_dt, deadline=deadline_dt, members=members)
    st.session_state["project"] = project

    # Unassigned authors panel
    if st.session_state.get("mapping") and st.session_state["mapping"].get("unassigned"):
        st.warning("⚠️ Some git authors could not be matched. Please assign them:")
        unassigned = st.session_state["mapping"]["unassigned"]
        member_options = ["(skip)"] + [m.name for m in members]
        for email, login, count in unassigned:
            c1, c2 = st.columns([3, 1])
            c1.code(f"{email}  ({login or 'no login'})  —  {count} commits")
            choice = c2.selectbox(f"→", member_options, key=f"assign_{email}", label_visibility="collapsed")
            if choice != "(skip)":
                mid = next(m.id for m in members if m.name == choice)
                st.session_state["mapping"]["mapping"][email] = mid

    st.divider()
    can_analyse = st.session_state["analyses_done"] < config.MAX_ANALYSES_PER_SESSION

    if not can_analyse:
        st.error(f"Analysis limit ({config.MAX_ANALYSES_PER_SESSION}) reached for this session.")
    else:
        if st.button("🔍 Run Analysis", type="primary", use_container_width=True):
            with st.spinner("Analysing…"):
                if has_key:
                    msg = _run_analysis_agent(project, members, st.session_state["selected_fixture"], repo_input)
                    st.success(f"Agent finished: {msg}")
                else:
                    ok = _run_analysis_direct(project, members, st.session_state["selected_fixture"], repo_input)
                    if ok:
                        st.success("Analysis complete (direct mode — no LLM key).")
            st.rerun()

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2: DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════
with tab_dash:
    st.markdown("## Dashboard")

    if not st.session_state.get("stats"):
        st.info("Run the analysis in the Setup tab first.")
    else:
        import pandas as pd

        project: Project = st.session_state["project"]
        stats: list[MemberStats] = st.session_state["stats"]
        scores: list[CommitScore] = st.session_state["scores"]
        deadline_info: dict = st.session_state["deadline_info"]
        id_to_name = {m.id: m.name for m in project.members}

        # top metrics
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("⏱ Hours left", f"{deadline_info.get('hours_left', 0):.0f}h")
        c2.metric("👥 Members", len(project.members))
        c3.metric("📝 Commits", len(scores))
        flagged = sum(1 for s in stats if s.flagged_low)
        c4.metric("⚠️ Below threshold", flagged)

        st.divider()

        # chart
        st.markdown("### Contribution vs Fair Share")
        fair_pct = 100.0 / len(stats) if stats else 0
        chart_df = pd.DataFrame({
            "Member": [id_to_name.get(s.member_id, s.member_id) for s in stats],
            "Share %": [round(s.share * 100, 1) for s in stats],
            "Fair %": [round(fair_pct, 1)] * len(stats),
        }).set_index("Member")
        st.bar_chart(chart_df[["Share %", "Fair %"]], color=["#6366f1", "#e2e8f0"])
        st.caption(f"Purple = actual share  |  Gray = fair share ({fair_pct:.1f}% each)")

        st.divider()

        # member stats table
        st.markdown("### Member Stats")
        rows = []
        for s in stats:
            name = id_to_name.get(s.member_id, s.member_id)
            pm = deadline_info.get("per_member", {}).get(s.member_id, {})
            rows.append({
                "Member": name,
                "Score": round(s.score, 1),
                "Share %": round(s.share * 100, 1),
                "Fair %": round(fair_pct, 1),
                "Ratio": round(s.ratio, 2),
                "Remaining hrs": round(pm.get("remaining_hours", 0), 1),
                "⚠️ Low": "Yes" if s.flagged_low else "No",
                "Flags": ", ".join(s.flags) or "—",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        # noise summary
        st.divider()
        st.markdown("### Filtered Noise")
        flag_counts: dict[str, int] = {}
        for cs in scores:
            for f in cs.flags:
                flag_counts[f] = flag_counts.get(f, 0) + 1
        if flag_counts:
            noise_cols = st.columns(min(len(flag_counts), 5))
            for i, (flag, cnt) in enumerate(sorted(flag_counts.items())):
                noise_cols[i % 5].metric(flag.replace("_", " "), cnt)
        else:
            st.caption("No noise filtered.")

        # per-commit detail
        with st.expander("Per-Commit Scores (first 100)"):
            commit_rows = []
            for cs in scores[:100]:
                commit_rows.append({
                    "SHA": cs.sha[:8],
                    "Member": id_to_name.get(cs.member_id, "(unassigned)") if cs.member_id else "(unassigned)",
                    "Weighted Lines": round(cs.weighted_lines, 1),
                    "Flags": ", ".join(cs.flags) or "—",
                })
            st.dataframe(pd.DataFrame(commit_rows), use_container_width=True, hide_index=True)
            if len(scores) > 100:
                st.caption(f"Showing 100 of {len(scores)} commits.")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3: NUDGE CENTER
# ═══════════════════════════════════════════════════════════════════════════════
with tab_nudge:
    st.markdown("## Nudge Center")

    if not st.session_state.get("stats"):
        st.info("Run the analysis first.")
    else:
        project: Project = st.session_state["project"]
        stats: list[MemberStats] = st.session_state["stats"]
        nudge_decisions: dict = st.session_state["nudge_decisions"]
        deadline_info: dict = st.session_state["deadline_info"]
        id_to_name = {m.id: m.name for m in project.members}
        id_to_member = {m.id: m for m in project.members}

        member_name_list = [id_to_name[s.member_id] for s in stats]
        acting_as_name = st.selectbox(
            "🎭 Perspective",
            ["(supervisor view)"] + member_name_list,
            help="Switch between supervisor (approve nudges) and member (chat with coach) views",
        )
        acting_as_id = None
        if acting_as_name != "(supervisor view)":
            acting_as_id = next(s.member_id for s in stats if id_to_name[s.member_id] == acting_as_name)

        st.divider()

        # ── Supervisor view ──
        if acting_as_id is None:
            st.markdown("### Pending Nudges")

            any_nudge = False
            for s in stats:
                nd = nudge_decisions.get(s.member_id, {})
                name = id_to_name[s.member_id]
                member = id_to_member[s.member_id]

                if nd.get("should_nudge"):
                    any_nudge = True
                    tone = nd["tone"]
                    tone_color = {"gentle": "🟡", "firm": "🟠", "strict": "🔴"}.get(tone, "⚪")

                    with st.expander(f"{tone_color} Nudge for **{name}** — tone: `{tone}`", expanded=True):
                        pm = deadline_info.get("per_member", {}).get(s.member_id, {})
                        facts = {
                            "name": name.split()[0],
                            "ratio_pct": round(s.ratio * 100, 1),
                            "share_pct": round(s.share * 100, 1),
                            "fair_pct": round(s.fair_share * 100, 1),
                            "hours_left": deadline_info.get("hours_left", 0),
                            "remaining_hours": pm.get("remaining_hours", 0),
                            "tone": tone,
                        }

                        action_key = f"nudge_action_{s.member_id}"
                        if st.session_state.get(action_key) is None:
                            if has_key:
                                try:
                                    llm = LLMClient()
                                    r = llm.create(
                                        system=prompts.NUDGE_GENERATION_SYSTEM.format(tone=tone),
                                        messages=[{"role": "user", "content": f"Facts: {json.dumps(facts)}"}],
                                    )
                                    msg_text = r.content[0].text if r.content else ""
                                    allowed = {str(v) for v in facts.values() if isinstance(v, (int, float))}
                                    if not validators.validate_message(msg_text, allowed):
                                        msg_text = prompts.NUDGE_TEMPLATES[tone].format(**facts)
                                except Exception:
                                    msg_text = prompts.NUDGE_TEMPLATES[tone].format(**facts)
                            else:
                                msg_text = prompts.NUDGE_TEMPLATES[tone].format(**facts)
                            action = outbox_mod.propose("nudge", name, msg_text)
                            st.session_state[action_key] = action.id

                        action_id = st.session_state.get(action_key)
                        if action_id:
                            current = outbox_mod.get_action(action_id)
                            if current:
                                st.markdown(f"> {current.body}")
                                st.caption(f"Status: **{current.status}**")

                                if current.status == "pending":
                                    bc1, bc2 = st.columns(2)
                                    if bc1.button("✅ Approve & Send", key=f"approve_{s.member_id}", type="primary"):
                                        outbox_mod.approve(action_id, "supervisor")
                                        outbox_mod.deliver(action_id)
                                        history = st.session_state["nudge_history"].setdefault(s.member_id, [])
                                        history.append({"sent_at": clock.now()})
                                        st.session_state[action_key] = None
                                        st.rerun()
                                    if bc2.button("❌ Reject", key=f"reject_{s.member_id}"):
                                        outbox_mod.reject(action_id)
                                        st.session_state[action_key] = None
                                        st.rerun()
                                elif current.status == "delivered":
                                    st.success("✓ Nudge delivered")
                else:
                    reason = nd.get("reason", "not checked")
                    st.caption(f"**{name}:** no nudge — `{reason}`")

            if not any_nudge:
                st.success("No nudges needed right now — everyone is on track (or not opted in).")

        # ── Member view ──
        else:
            member = id_to_member[acting_as_id]
            my_stats = next((s for s in stats if s.member_id == acting_as_id), None)
            my_pm = deadline_info.get("per_member", {}).get(acting_as_id, {})
            deferrals_left = config.MAX_DEFERRALS - member.deferrals_used

            st.markdown(f"### Your Status — {id_to_name[acting_as_id]}")
            if my_stats:
                mc1, mc2, mc3, mc4 = st.columns(4)
                mc1.metric("Your share", f"{my_stats.share*100:.1f}%")
                mc2.metric("Fair share", f"{my_stats.fair_share*100:.1f}%")
                mc3.metric("Hours left", f"{deadline_info.get('hours_left', 0):.0f}h")
                mc4.metric("Deferrals left", deferrals_left)

            # nudge inbox
            delivered_nudges = [a for a in outbox_mod.list_actions()
                                 if a.kind == "nudge" and a.recipient == id_to_name[acting_as_id] and a.status == "delivered"]
            if delivered_nudges:
                st.markdown("#### 📬 Messages from your team")
                for a in delivered_nudges[-3:]:
                    st.info(a.body)

            st.divider()
            st.markdown("#### 💬 Chat with Accountability Coach")
            st.caption("Ask for a deferral, explain your situation, or just check in.")

            chat_key = f"chat_{acting_as_id}"
            if chat_key not in st.session_state:
                st.session_state[chat_key] = []

            for msg in st.session_state[chat_key]:
                with st.chat_message(msg["role"]):
                    st.write(msg["content"])
                    if "decision" in msg:
                        d = msg["decision"]
                        badge_map = {
                            "grant":   ("🟢 GRANTED", "green"),
                            "counter": ("🟡 COUNTER-OFFER", "yellow"),
                            "refuse":  ("🔴 REFUSED", "red"),
                            "invalid": ("⚪ INVALID", "gray"),
                        }
                        label, color = badge_map.get(d.get("decision", ""), ("", "gray"))
                        if label:
                            st.markdown(
                                f'<span class="badge badge-{color}">{label}</span>',
                                unsafe_allow_html=True
                            )
                            nums = {str(v) for k, v in d.items() if isinstance(v, (int, float)) and k != "decision"}
                            st.caption(f"Decision numbers: {' · '.join(sorted(nums))}")

            chat_turns = len([m for m in st.session_state.get(chat_key, []) if m["role"] == "user"])
            if chat_turns >= config.MAX_CHAT_TURNS_PER_SESSION:
                st.warning("Chat turn limit reached for this session.")
            elif user_input := st.chat_input("Message the coach…"):
                st.session_state[chat_key].append({"role": "user", "content": user_input})

                nd_decision = nudge_decisions.get(acting_as_id, {})
                tone = nd_decision.get("tone", "gentle")

                _last_deferral: list[dict] = []

                def _get_my_status(**_):
                    return {
                        "member_id": acting_as_id,
                        "name": id_to_name[acting_as_id],
                        "ratio": round(my_stats.ratio, 3) if my_stats else 0,
                        "hours_left": deadline_info.get("hours_left", 0),
                        "remaining_hours": my_pm.get("remaining_hours", 0),
                        "deferrals_left": deferrals_left,
                    }

                def _negotiate(requested_hours: float, reason_category: str = "none", **_):
                    result = negotiate_deferral(member, float(requested_hours), reason_category, deadline_info)
                    record_deferral(member, result)
                    _last_deferral.clear()
                    _last_deferral.append(result)
                    return result

                neg_impls = {"get_my_status": _get_my_status, "negotiate_deferral": _negotiate}

                if has_key:
                    llm = LLMClient()
                    agent_result = agent_loop.run_agent(
                        system=prompts.NEGOTIATION_SYSTEM_TEMPLATE.format(tone=tone),
                        user_content=f"<teammate_message>{user_input}</teammate_message>",
                        tools=tool_schemas.NEGOTIATION_TOOLS,
                        tool_impls=neg_impls,
                        llm=llm,
                    )
                    reply_text = agent_result.text
                    deferral_result = _last_deferral[0] if _last_deferral else None
                    if deferral_result:
                        d_dec = deferral_result.get("decision", "")
                        d_granted = deferral_result.get("granted_hours")
                        if not validators.validate_decision_text(reply_text, d_dec, d_granted):
                            if d_dec == "refuse":
                                reply_text = f"I'm sorry — your request cannot be granted. ({deferral_result.get('why', 'not_enough_time')})"
                            elif d_granted:
                                reply_text = f"{'Granted' if d_dec == 'grant' else 'Counter-offer'}: {d_granted} hours."
                else:
                    deferral_result = None
                    if any(w in user_input.lower() for w in ["hour", "time", "delay", "extend", "later", "postpone", "defer", "day"]):
                        nums = re.findall(r'\b(\d+)\b', user_input)
                        req_hours = int(nums[0]) if nums else 12
                        req_hours = min(max(req_hours, 1), 168)
                        deferral_result = negotiate_deferral(member, req_hours, "none", deadline_info)
                        record_deferral(member, deferral_result)
                        d, granted = deferral_result["decision"], deferral_result.get("granted_hours", 0)
                        if d == "grant":
                            reply_text = f"Your request for {granted} hours has been granted. Please use this time wisely!"
                        elif d == "counter":
                            reply_text = f"I can offer you {granted} hours — that's the most the schedule allows."
                        elif deferral_result.get("why") == "deferral_limit":
                            reply_text = f"You've already used all {config.MAX_DEFERRALS} deferrals. No more can be granted."
                        else:
                            reply_text = "There isn't enough runway to grant more time before the deadline."
                    else:
                        pm_hrs = my_pm.get("remaining_hours", 0)
                        if my_stats:
                            reply_text = (
                                f"You're at {my_stats.share*100:.0f}% of contributions "
                                f"(fair share: {my_stats.fair_share*100:.0f}%). "
                                f"~{pm_hrs:.1f} hours of work remaining, "
                                f"{deadline_info.get('hours_left', 0):.0f}h until the deadline."
                            )
                        else:
                            reply_text = "Analysis not complete yet — run it in Setup."

                msg_entry: dict = {"role": "assistant", "content": reply_text}
                if deferral_result:
                    msg_entry["decision"] = deferral_result
                st.session_state[chat_key].append(msg_entry)
                st.rerun()

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4: REPORT
# ═══════════════════════════════════════════════════════════════════════════════
with tab_report:
    st.markdown("## Evidence Report")

    if not st.session_state.get("stats"):
        st.info("Run the analysis first.")
    else:
        project: Project = st.session_state["project"]
        stats: list[MemberStats] = st.session_state["stats"]
        scores: list[CommitScore] = st.session_state["scores"]
        deadline_info: dict = st.session_state["deadline_info"]
        id_to_name = {m.id: m.name for m in project.members}

        st.markdown("### Member Rebuttals")
        st.caption("Each member can optionally add context before the report is finalized.")
        rebuttals = {}
        for m in project.members:
            text = st.text_area(f"**{m.name}**", key=f"rebuttal_{m.id}", height=70, placeholder="Optional: add context about off-git work, blockers, etc.")
            if text.strip():
                rebuttals[m.id] = text.strip()
        st.session_state["rebuttals"] = rebuttals

        report_text = generate_report(
            project=project, stats=stats, scores=scores,
            deadline_info=deadline_info, rebuttals=rebuttals, analysed_at=clock.now(),
        )
        st.session_state["report_text"] = report_text

        st.divider()
        st.markdown("### Report Preview")
        with st.expander("View full report", expanded=True):
            st.markdown(report_text)

        st.divider()
        st.markdown("### Acknowledgement")
        st.warning("All team members must acknowledge before the report can be sent.")

        all_acked = True
        ack_cols = st.columns(len(project.members))
        for i, m in enumerate(project.members):
            with ack_cols[i]:
                checked = st.checkbox(f"✓ {m.name.split()[0]}", key=f"ack_{m.id}")
                m.acknowledged_report = checked
                if not checked:
                    all_acked = False

        st.divider()
        bc1, bc2 = st.columns(2)
        with bc1:
            st.download_button(
                "⬇️ Download Report",
                data=report_text,
                file_name=f"gpa_report_{project.name.replace(' ', '_')}.md",
                mime="text/markdown",
                use_container_width=True,
            )
        with bc2:
            if st.button("📤 Approve & Send to Instructor", disabled=not all_acked, type="primary", use_container_width=True):
                action = outbox_mod.propose("report", "instructor", report_text)
                try:
                    outbox_mod.approve(action.id, "team")
                    outbox_mod.deliver(action.id, members=project.members)
                    st.success("🎉 Report sent! (Logged in outbox.)")
                except PermissionError as e:
                    st.error(str(e))

        if not all_acked:
            unacked = [m.name for m in project.members if not m.acknowledged_report]
            st.caption(f"Waiting for: {', '.join(unacked)}")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5: AGENT TRACE
# ═══════════════════════════════════════════════════════════════════════════════
with tab_trace:
    st.markdown("## Agent Trace")

    trace = st.session_state.get("last_trace", [])
    if not trace:
        st.info("No agent run yet.")
    else:
        st.caption(f"{len(trace)} tool call(s) in last run  ·  {get_session_calls()} total LLM calls this session")
        for i, step in enumerate(trace):
            tool_name = step.get("tool", "?")
            with st.expander(f"Step {i+1}: `{tool_name}`", expanded=(i == 0)):
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown("**Input**")
                    st.json(step.get("input", {}))
                with c2:
                    st.markdown("**Output**")
                    out = step.get("output", "")
                    try:
                        st.json(json.loads(out))
                    except Exception:
                        st.text(out[:2000])

    st.divider()
    st.markdown("### Outbox Log")
    actions = outbox_mod.list_actions()
    if not actions:
        st.caption("No actions yet.")
    else:
        import pandas as pd
        rows = [{
            "ID": a.id[:8],
            "Kind": a.kind,
            "Recipient": a.recipient,
            "Status": a.status,
            "Body preview": (a.body[:80] + "…") if len(a.body) > 80 else a.body,
        } for a in actions]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
