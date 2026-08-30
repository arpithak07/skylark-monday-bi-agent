"""Streamlit chat UI for the monday.com BI agent.

Run locally:   streamlit run app.py
Deploy:        push to GitHub, deploy on share.streamlit.io, set Secrets.
"""
import os

import streamlit as st

# --- bridge config sources into os.environ BEFORE importing our modules ---
# Local dev: .env file. Cloud: Streamlit Secrets. Both end up in os.environ so
# config.py stays deployment-agnostic.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# `st.secrets` raises when no secrets.toml exists, which is normal for a local
# run that uses only `.env`.
try:
    for key in ("OPENROUTER_API_KEY", "LLM_MODEL", "MONDAY_API_TOKEN",
                "MONDAY_API_VERSION", "MONDAY_DEALS_BOARD_ID",
                "MONDAY_WORK_ORDERS_BOARD_ID"):
        if key in st.secrets:  # type: ignore[operator]
            os.environ[key] = str(st.secrets[key])
except st.errors.StreamlitSecretNotFoundError:
    pass

import config  # noqa: E402
from datastore import DataStore  # noqa: E402
from monday_client import test_connection, MondayAPIError  # noqa: E402
from agent import run_agent  # noqa: E402

st.set_page_config(page_title="monday.com BI Agent", page_icon="📊", layout="wide")

# ---------------- session state ----------------
if "display" not in st.session_state:
    st.session_state.display = []      # [{role, text}] for rendering
if "history" not in st.session_state:
    st.session_state.history = []      # OpenAI-compatible message history
if "store" not in st.session_state:
    st.session_state.store = None

# ---------------- sidebar: config + data ----------------
with st.sidebar:
    st.header("⚙️ Setup")

    deals_id = st.text_input("Deals board ID or URL",
                             value=config.DEALS_BOARD_ID or "")
    wo_id = st.text_input("Work Orders board ID or URL",
                          value=config.WORK_ORDERS_BOARD_ID or "")

    if not config.OPENROUTER_API_KEY:
        st.warning("OPENROUTER_API_KEY not set (add it to .env or Secrets).")
    if not config.MONDAY_API_TOKEN:
        st.warning("MONDAY_API_TOKEN not set (add it to .env or Secrets).")

    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("🔌 Test connection", use_container_width=True):
            try:
                who = test_connection()
                st.success(f"Connected as {who}")
            except MondayAPIError as exc:
                st.error(str(exc))
    with col_b:
        if st.button("🔄 Load / Refresh", use_container_width=True,
                     type="primary"):
            with st.spinner("Fetching + cleaning boards from monday.com..."):
                store = DataStore().load(deals_id, wo_id)
                st.session_state.store = store
            if store.errors:
                for e in store.errors:
                    st.error(e)
            if store.boards:
                st.success(f"Loaded: {', '.join(store.available())}")

    if st.session_state.store and st.session_state.store.boards:
        with st.expander("🧹 Data quality report", expanded=False):
            st.text(st.session_state.store.quality_text())

    st.divider()
    st.caption("Example questions")
    st.caption("• How's our pipeline for the energy sector this quarter?")
    st.caption("• What's our total won revenue by sector?")
    st.caption("• Which work orders are overdue or at risk?")
    st.caption("• Draft a leadership update on pipeline health.")

# ---------------- main: chat ----------------
st.title("📊 monday.com Business Intelligence Agent")
st.caption("Ask founder-level questions across your Deals and Work Orders boards.")

for msg in st.session_state.display:
    with st.chat_message(msg["role"]):
        st.markdown(msg["text"])

prompt = st.chat_input("Ask a business question...")

if prompt:
    if not config.is_configured():
        st.error("Add your API keys in the sidebar/Secrets first.")
        st.stop()
    if not st.session_state.store or not st.session_state.store.boards:
        st.error("Load your boards first using **Load / Refresh** in the sidebar.")
        st.stop()

    st.session_state.display.append({"role": "user", "text": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        traces = []

        def _trace(name, inp):
            traces.append(f"🔧 `{name}` {inp}")

        with st.spinner("Thinking..."):
            try:
                answer, new_history = run_agent(
                    st.session_state.store,
                    st.session_state.history,
                    prompt,
                    on_tool=_trace,
                )
                st.session_state.history = new_history
            except Exception as exc:  # noqa: BLE001
                answer = f"Something went wrong: {exc}"

        if traces:
            with st.expander("🔍 Tool calls", expanded=False):
                for t in traces:
                    st.markdown(t)
        st.markdown(answer)

    st.session_state.display.append({"role": "assistant", "text": answer})
