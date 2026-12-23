"""Tasks: things with a deadline and an hours estimate."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import streamlit as st

import config
from app_pages import common
from core.analytics import task_progress
from core.models import InputError, Task


def render() -> None:
    store = common.get_store()
    st.title("Tasks")
    subjects = store.subjects()
    if not subjects:
        st.info("Add at least one subject on the Setup page first.")
        return
    today = common.now()
    with st.form("task_form", clear_on_submit=False):
        title = st.text_input("What needs doing?", key="task_title")
        c1, c2, c3 = st.columns(3)
        subject = c1.selectbox("Subject", [s.name for s in subjects], key="task_subject")
        kind = c2.selectbox("Type", config.TASK_KINDS, key="task_kind")
        hours = c3.number_input("Hours needed", 0.5, config.MAX_TASK_HOURS, 2.0, 0.5, key="task_hours")
        c4, c5, c6 = st.columns(3)
        due_day = c4.date_input("Due date", today.date() + timedelta(days=3), key="task_due_day")
        due_time = c5.time_input("Due time", time(23, 59), step=900, key="task_due_time")
        priority = c6.selectbox("Priority", ["Use the subject's", 1, 2, 3, 4, 5], key="task_priority")
        if st.form_submit_button("Add task", type="primary"):
            try:
                store.add_task(Task(title, subject, datetime.combine(due_day, due_time), hours, kind,
                                    None if priority == "Use the subject's" else int(priority)))
                st.success("Task added. Generate the timetable to place it.")
            except InputError as exc:
                st.error(str(exc))

    rows = task_progress(store, today)
    if not rows:
        st.info("No tasks yet.")
        return
    st.markdown(f"### Your tasks ({len(rows)})")
    for t in rows:
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 3, 1])
            c1.markdown(f"**{t.title}**  \n{t.subject}, due {t.due:%a %d %b %H:%M}")
            c2.write(f"{common.hours(t.done_minutes)} of {common.hours(t.total_minutes)} done  \n**{t.status}**")
            if c3.button("Delete", key=f"task_del_{t.task_id}"):
                store.delete_task(t.task_id)
                st.rerun()
            st.progress(min(1.0, t.done_minutes / t.total_minutes))
