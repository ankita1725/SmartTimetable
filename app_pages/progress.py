"""Progress: planned versus completed study time, and where each task stands."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from app_pages import common
from core.analytics import daily_minutes, task_progress, week_progress
from core.models import WEEKDAYS


def render() -> None:
    store = common.get_store()
    now = common.now()
    st.title("Progress")
    if not store.tasks():
        st.info("Nothing to track yet. Add tasks and generate a timetable first.")
        return
    choices = common.week_choices(now.date())
    week = choices[st.selectbox("Week", list(choices), index=1, key="progress_week")]

    rows = week_progress(store, week, now)
    planned = sum(r.planned_minutes for r in rows)
    elapsed = sum(r.elapsed_minutes for r in rows)
    done = sum(r.done_minutes for r in rows)
    c1, c2, c3 = st.columns(3)
    c1.metric("Planned this week", common.hours(planned), border=True)
    c2.metric("Completed", common.hours(done), border=True)
    c3.metric("Done of what is due by now", f"{done / elapsed:.0%}" if elapsed else "n/a", border=True,
              help="Completed study as a share of the sessions whose time has already passed (or that you finished early).")
    if not rows:
        st.info("No study sessions this week yet. Generate a timetable first.")
    else:
        st.markdown("### By subject")
        st.dataframe([{"Subject": r.subject, "Planned": common.hours(r.planned_minutes), "Due by now": common.hours(r.elapsed_minutes),
                       "Done": common.hours(r.done_minutes), "Missed": common.hours(r.missed_minutes),
                       "Done of due": f"{r.completion:.0%}" if r.completion is not None else "n/a"} for r in rows],
                     hide_index=True, width="stretch")
        days = daily_minutes(store, week)
        fig = go.Figure()
        labels = [f"{WEEKDAYS[d.weekday()][:3]} {d:%d %b}" for d, _, _ in days]
        fig.add_bar(x=labels, y=[p / 60 for _, p, _ in days], name="Planned", marker_color="#9bb7d4")
        fig.add_bar(x=labels, y=[c / 60 for _, _, c in days], name="Done", marker_color="#1f6feb")
        fig.update_layout(barmode="group", height=320, margin=dict(l=40, r=10, t=30, b=30), plot_bgcolor="white",
                          yaxis=dict(title="Hours", gridcolor="#e6e9ee"), legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fig, theme=None, width="stretch", config={"displayModeBar": False})

    st.markdown("### Tasks")
    tasks = task_progress(store, now)
    st.dataframe([{"Task": t.title, "Subject": t.subject, "Due": f"{t.due:%a %d %b %H:%M}", "Done": common.hours(t.done_minutes),
                   "Remaining": common.hours(t.remaining_minutes), "Status": t.status} for t in tasks],
                 hide_index=True, width="stretch")
    st.caption("Progress counts only sessions you ticked as done.")
