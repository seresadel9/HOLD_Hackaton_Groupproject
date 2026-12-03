"""FairShare public frontend (Streamlit).  Owner: D.

Run:   API_BASE_URL=http://localhost:8000 streamlit run app.py
Talks to the backend ONLY through src/gpa/ui/api_client.py.

This is a working skeleton of the hour-6 "minimum independent journey":
  start sandbox -> run analysis -> chat -> inspect trace -> approve mock send -> download report
Each section is marked TODO(D) where polish / extra views go. Port visuals from
legacy/streamlit_app.py as needed, but keep all data access via api_client.
"""
import streamlit as st

from src.gpa.ui.api_client import APIError, FairShareClient

st.set_page_config(page_title="FairShare", layout="wide")


def client() -> FairShareClient:
    if "client" not in st.session_state:
        st.session_state.client = FairShareClient()
    return st.session_state.client


def pid() -> str | None:
    return st.session_state.get("project_id")


# ---- Sidebar: session ------------------------------------------------------
with st.sidebar:
    st.title("FairShare")
    if not pid():
        if st.button("Try the agent (sandbox)", type="primary"):
            try:
                s = client().start_sandbox()
                st.session_state.project_id = s["project_id"]
                st.rerun()
            except APIError as e:
                st.error(e.detail)
        st.caption("Synthetic data only. Sends are simulated.")
        st.stop()
    st.success(f"Sandbox project {pid()[:8]}…")
    if st.button("Reset my sandbox"):
        client().reset_sandbox()
        st.rerun()
    # TODO(D): show usage/quota from client().session()["usage"]

tab_analysis, tab_chat, tab_outbox, tab_trace, tab_report = st.tabs(
    ["Analysis", "Chat", "Approvals", "Agent trace", "Report"])

# ---- Analysis --------------------------------------------------------------
with tab_analysis:
    info = client().demo_info()
    c1, c2, c3 = st.columns(3)
    fixture = c1.selectbox("Scenario", info["fixtures"])
    repo = c2.text_input("…or public GitHub repo (owner/repo)", "")
    hours_left = c3.number_input("Hours to deadline", 0, 336, 72)
    if st.button("Run analysis"):
        try:
            client().analyze(pid(), fixture=fixture, repo=repo.strip(), hours_left=int(hours_left))
        except APIError as e:
            st.error(e.detail)
    proj = client().project(pid())
    snap = proj.get("snapshot") or {}
    if snap.get("stats"):
        st.dataframe(snap["stats"], use_container_width=True)  # TODO(D): nicer table + flags + chart
    else:
        st.info("Run analysis to load contribution evidence.")

# ---- Chat ------------------------------------------------------------------
with tab_chat:
    for m in client().history(pid()):
        st.chat_message("user").write(m["text"])
        if m.get("reply"):
            r = m["reply"]
            with st.chat_message("assistant"):
                st.write(r["text"])
                st.caption(f"skill={r['skill']} · mode={r['mode']}" + (f" · ⚠ {r['warning']}" if r.get("warning") else ""))
                # TODO(D): decision badge from r["decision"] (GRANTED/COUNTER/REFUSED) — never parse LLM text
    if text := st.chat_input("Ask about your status, blockers, or a deferral…"):
        try:
            msg = client().send_message(pid(), text)
            with st.spinner("Agent working…"):
                client().wait_for_reply(pid(), msg["id"])
        except APIError as e:
            st.error(e.detail)
        st.rerun()
    # TODO(D): Context notes panel -> client().confirm_note(...) with explicit "share" checkbox

# ---- Approvals -------------------------------------------------------------
with tab_outbox:
    members = client().project(pid())["members"]
    target = st.selectbox("Prepare check-in for", [m["id"] for m in members],
                          format_func=lambda i: next(m["name"] for m in members if m["id"] == i))
    if st.button("Draft check-in"):
        try:
            client().propose_checkin(pid(), target)
        except APIError as e:
            st.error(e.detail)
    for a in client().outbox(pid()):
        with st.container(border=True):
            st.write(f"**To:** {a['recipient']} · **channel:** {a['channel']} · **status:** {a['status']}")
            st.code(a["body"], language=None)
            if a["status"] == "pending":
                b1, b2 = st.columns(2)
                if b1.button("Approve (simulated send)", key=f"ap-{a['id']}"):
                    client().approve_action(pid(), a["id"], a["fingerprint"])
                    st.rerun()
                if b2.button("Reject", key=f"rj-{a['id']}"):
                    client().reject_action(pid(), a["id"])
                    st.rerun()
            # TODO(D): edit body -> client().edit_action(...)

# ---- Trace -----------------------------------------------------------------
with tab_trace:
    for t in client().traces(pid()):
        with st.expander(f"{t.get('skill', '?')} · {t.get('mode', '?')}"):
            st.json(t)  # TODO(D): readable step-by-step tool view

# ---- Report ----------------------------------------------------------------
with tab_report:
    md = client().report_markdown(pid())
    st.markdown(md)
    st.download_button("Download report (.md)", md, file_name="fairshare-report.md")
