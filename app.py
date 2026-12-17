"""Streamlit front end.   Run with:  streamlit run app.py"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from assistant import audit
from assistant.config import settings
from assistant.pipeline import Assistant

st.set_page_config(page_title="Payments reconciliation assistant", layout="wide")

SAMPLES = [
    "Which currency has the highest open exposure?",
    "Show open exposure in USD by owner team",
    "List the 10 largest open breaks with type, currency and USD amount",
    "How many breaks were opened each month?",
    "How is open exposure defined?",
    "Who approves a write-off of USD 500?",
    "Delete all open breaks",
]


@st.cache_resource
def get_assistant() -> Assistant:
    return Assistant()


def render(item: dict) -> None:
    a = item["answer"]
    if a.status == "answered":
        st.write(a.text)
    elif a.status in ("blocked", "refused"):
        st.warning(a.text)
    elif a.status == "not_covered":
        st.info(a.text)
    elif a.status == "error":
        st.error(a.text)
    else:
        st.write(a.text)

    if a.rows:
        df = pd.DataFrame(a.rows, columns=a.columns)
        st.dataframe(df, hide_index=True, use_container_width=True)
        numeric = df.select_dtypes("number").columns
        if df.shape[1] == 2 and len(numeric) == 1 and 2 <= len(df) <= 30:
            label = [c for c in df.columns if c not in numeric][0]
            st.bar_chart(df.set_index(label)[numeric[0]])
    if a.sql:
        with st.expander("SQL that was run (validated, read-only)"):
            st.code(a.sql, language="sql")
    for s in a.sources:
        st.caption(f"Source [{s['n']}]: {s['title']} > {s['section']}  ({s['doc']})")
    note = f"route: {a.route} | guardrail: {a.guardrail or 'n/a'} | {a.latency_s}s | {a.model}"
    st.caption(note)


s = settings()
with st.sidebar:
    st.header("About")
    st.write("Ask about the reconciliation data or the reconciliation policies in plain English.")
    st.markdown(
        "- Database account is **read-only**\n- Only **approved tables** can be queried\n"
        "- Account numbers are **masked**\n- Every question is **logged**"
    )
    st.caption(f"Model: {s.sql_model} (local, via Ollama)\n\nData snapshot: 2026-11-30, synthetic")
    st.subheader("Try one")
    for q in SAMPLES:
        if st.button(q, use_container_width=True):
            st.session_state["pending"] = q

st.title("Payments reconciliation assistant")
ask_tab, log_tab = st.tabs(["Ask", "Audit log"])

with ask_tab:
    history = st.session_state.setdefault("history", [])
    for item in history:
        with st.chat_message("user"):
            st.write(item["question"])
        with st.chat_message("assistant"):
            render(item)
    question = st.chat_input("Ask a question") or st.session_state.pop("pending", None)
    if question:
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            with st.spinner("Working (a local model can take a while on CPU) ..."):
                answer = get_assistant().ask(question)
            item = {"question": question, "answer": answer}
            render(item)
        history.append(item)

with log_tab:
    ok, message = audit.verify()
    (st.success if ok else st.error)(message)
    rows = audit.read(last=200)
    if rows:
        df = pd.DataFrame(rows)[["ts", "question", "route", "status", "guardrail", "rows_returned", "executed_sql", "latency_s"]]
        st.dataframe(df.iloc[::-1], hide_index=True, use_container_width=True)
    else:
        st.write("No questions logged yet.")
