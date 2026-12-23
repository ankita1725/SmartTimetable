"""Assistant: plain-English requests become proposed changes that the person confirms."""

from __future__ import annotations

import streamlit as st

from app_pages import common
from core.calendar_ops import week_start_of
from core.assistant import apply_actions, describe, interpret
from core.llm import LLMError, check_key, looks_like_anthropic_key
from core.models import InputError
from core.planner import generate_plan
from core.scheduler import SchedulingError

EXAMPLES = ("I have a chemistry quiz next Friday at 10am, I need about 3 hours to prepare.",
            "Cancel my Monday maths lecture on 28 December.",
            "I'm travelling on Thursday from 6am to 11:30am, block it.")


def render() -> None:
    store = common.get_store()
    st.title("Assistant")
    st.write("Describe a change in plain English. The assistant proposes changes, you check them, and only then are "
             "they applied. It can add tasks and classes, cancel one class on one date, and block time. It never deletes anything.")
    if not store.subjects():
        st.info("Add your subjects on the Setup page first: the assistant only uses subjects you already have.")
        return

    llm = common.get_llm()
    if llm is None:
        st.info("The assistant needs an Anthropic API key. It is used for this browser session only and is not stored. "
                "Get one at platform.claude.com (a Claude chat subscription does not include one).")
        key = st.text_input("Anthropic API key", type="password", key="api_key_input", placeholder="sk-ant-...")
        if st.button("Use this key", key="api_key_use"):
            if not looks_like_anthropic_key(key):
                st.error("That does not look like an Anthropic API key. They start with sk-ant-.")
            else:
                st.session_state["api_key"] = key.strip()
                st.rerun()
        return
    if st.session_state.get("api_key") and st.button("Remove the key from this session", key="api_key_remove"):
        st.session_state.pop("api_key", None)
        st.rerun()
    if st.button("Check that the key works", key="api_key_check"):
        try:
            check_key(llm)
            st.success("The key works.")
        except LLMError as exc:
            st.error(str(exc))

    text = st.text_area("Your request", key="assistant_text", max_chars=1000, height=110,
                        placeholder=EXAMPLES[0])
    st.caption("Examples: " + "  |  ".join(f'"{e}"' for e in EXAMPLES))
    if st.button("Interpret", type="primary", key="assistant_go"):
        st.session_state.pop("assistant_done", None)
        try:
            with st.spinner("Reading your request..."):
                st.session_state["proposal"] = interpret(text, store, llm, common.now().date())
        except (InputError, LLMError) as exc:
            st.session_state.pop("proposal", None)
            st.error(str(exc))

    proposal = st.session_state.get("proposal")
    if proposal is not None:
        st.markdown("### Proposed changes")
        if proposal.actions:
            for a in proposal.actions:
                st.markdown(f"- {describe(a)}")
        else:
            st.write("No changes proposed.")
        for r in proposal.rejected:
            st.warning(r)
        if proposal.question:
            st.info(f"The assistant needs more detail: {proposal.question}")
        if proposal.actions:
            c1, c2 = st.columns(2)
            if c1.button("Apply these changes", type="primary", key="assistant_apply"):
                st.session_state["assistant_done"] = apply_actions(store, proposal.actions)
                st.session_state.pop("proposal", None)
                st.rerun()
            if c2.button("Discard", key="assistant_discard"):
                st.session_state.pop("proposal", None)
                st.rerun()

    done = st.session_state.get("assistant_done")
    if done:
        for line in done:
            (st.success if line.startswith("Done") else st.error)(line)
        if st.button("Reschedule this week now", key="assistant_replan"):
            try:
                result = generate_plan(store, week_start_of(common.now().date()), common.now())
                st.session_state["last_result"] = result
                st.success(f"Rescheduled: {result.kept} sessions kept, {result.added + result.removed} changed. See the Timetable page.")
            except (InputError, SchedulingError) as exc:
                st.error(str(exc))
