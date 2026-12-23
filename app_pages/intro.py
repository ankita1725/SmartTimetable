"""First page: what the app does, how it decides, and what it cannot do."""

from __future__ import annotations

import streamlit as st

from app_pages import common
from core.sample import SAMPLE_NOTE, load_sample


def _load_example() -> None:
    """A callback, so it can also move the sidebar to the Timetable page (a widget's value can only change here)."""
    store = common.get_store()
    load_sample(store, common.now().date(), store.get_preferences().timezone)
    st.session_state["section"] = "Timetable"


def render() -> None:
    store = common.get_store()
    st.title("SmartTimetable")
    st.subheader("Plan your study week around your classes and deadlines")
    st.write(
        "Most timetable apps only *display* a schedule. SmartTimetable *builds* one: you enter your classes, "
        "your tasks with deadlines and how long each will take, and it places study sessions in the free time that "
        "is left, then re-plans when something changes.")

    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        st.markdown("**1. Tell it your week**")
        st.write("Subjects and their priority, weekly classes, one-off appointments, and when you like to study.")
    with c2.container(border=True):
        st.markdown("**2. Add what is due**")
        st.write("Assignments, exams, projects: a deadline and your estimate of the hours needed.")
    with c3.container(border=True):
        st.markdown("**3. Generate and adjust**")
        st.write("Get a week of study sessions, tick them off, and reschedule when plans change.")

    st.markdown("#### What it does")
    st.markdown(
        "- **Generates a weekly study plan** with a constraint solver (Google OR-Tools CP-SAT), not random placement.\n"
        "- **Respects your rules**: never over a class or appointment, never after a deadline, minimum and maximum "
        "session length, a break after long runs, and daily limits.\n"
        "- **Says so when it cannot fit everything**: it lists exactly how much of which task did not fit, and why.\n"
        "- **Reschedules with minimal disruption**: change something and only the affected sessions move.\n"
        "- **Detects clashes** between classes and appointments.\n"
        "- **Tracks progress**: planned versus completed study hours, and where each task stands.\n"
        "- **AI assistant** (optional, needs your own Anthropic API key): type a request in plain English, review the "
        "proposed changes, and confirm them.\n"
        "- **Exports** your study sessions to Google, Apple or Outlook calendar (.ics).")

    with st.expander("How the plan is decided"):
        st.markdown(
            "The week is cut into 30-minute slots. For each task the solver decides which free slots to use, under "
            "hard rules it can never break (listed above). Among valid plans it first places as much "
            "**priority-weighted** study as possible, then prefers your preferred hours, then earlier days over "
            "last-minute work, and when rescheduling it keeps existing sessions where they are. A task due after "
            "this week gets a proportional share of its hours each week, so work is spread out rather than left to "
            "the end. Priority is a weight: when time is short, higher-priority tasks are placed first.")
    with st.expander("What it cannot do"):
        st.markdown(
            "- It trusts your hour estimates. It cannot tell how long an assignment will really take.\n"
            "- It plans in 30-minute steps; a class at 09:15 blocks the slots it touches.\n"
            "- Times are local clock times in the time zone you choose on the Setup page.\n"
            "- The assistant can misread a request. That is why it only *proposes* changes and you confirm each one.")

    st.divider()
    if store.subjects() or store.tasks() or store.classes():
        st.success("You already have data. Open **Timetable** in the sidebar to generate or update your plan.")
    else:
        st.write(f"No data yet. Start with **Setup** in the sidebar, or try the app with an example. {SAMPLE_NOTE}")
        st.button("Try it with example data", type="primary", key="load_sample", on_click=_load_example)
    st.caption(f"Your data is stored in: {common.storage_description()}.")
