"""Timetable: generate or reschedule a week, see it as a calendar, and tick sessions off."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import streamlit as st

import config
from app_pages import common
from core.calendar_ops import find_clashes
from core.ics import sessions_to_ics
from core.models import WEEKDAYS, InputError
from core.planner import generate_plan
from core.scheduler import SchedulingError
from visualization.calendar import CalendarSession, build_week_figure, subject_colours


def _toggle(store, session_id: int, key: str, ended: bool) -> None:
    if st.session_state[key]:
        store.set_session_status(session_id, config.STATUS_DONE)
    else:
        store.set_session_status(session_id, config.STATUS_MISSED if ended else config.STATUS_PLANNED)


def _result_panel(result) -> None:
    plan = result.plan
    placed = sum(s.minutes for s in plan.sessions)
    first = result.kept + result.removed == 0  # there was no earlier plan to compare with
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Study placed", common.hours(placed), border=True)
    c2.metric("Sessions kept as they were", "n/a" if first else result.kept, border=True,
              help="Compared with the previous plan. Not applicable to a first plan.")
    c3.metric("Sessions changed", "n/a" if first else result.added + result.removed, border=True,
              help="Sessions newly added plus sessions removed, compared with the previous plan.")
    c4.metric("Solver", plan.status.capitalize(), border=True,
              help="Optimal: no better timetable exists under your rules. Feasible: best found within the time limit.")
    for w in plan.warnings:
        st.warning(w)
    if result.marked_missed:
        st.info(f"{result.marked_missed} earlier session(s) passed without being ticked off, so they are marked missed "
                "and their hours were put back into the plan.")
    short = plan.shortfalls
    if short:
        st.error("**Not everything fits.** This is how much could not be placed, and why:")
        st.dataframe([{"Task": a.title, "Due": f"{a.due:%a %d %b %H:%M}", "Needed this week": common.hours(a.quota_minutes),
                       "Placed": common.hours(a.allocated_minutes), "Missing": common.hours(a.shortfall_minutes)}
                      for a in short], hide_index=True, width="stretch")
        for a in short:
            st.markdown(f"- **{a.title}**: {a.reason}")
        st.caption("To make room: lower a priority, shorten an estimate, allow more study days or longer days on the "
                   "Setup page, or move a deadline.")
    else:
        st.success("Everything asked of this week was placed.")
    with st.expander("Where each task stands this week"):
        st.dataframe([{"Task": a.title, "Due": f"{a.due:%a %d %b %H:%M}", "Still to do": common.hours(a.remaining_minutes),
                       "Planned this week": common.hours(a.quota_minutes), "Placed": common.hours(a.allocated_minutes)}
                      for a in plan.allocations], hide_index=True, width="stretch")
        st.caption("A task due after this week is asked for a proportional share each week, so work is spread out.")


def render() -> None:
    store = common.get_store()
    prefs = store.get_preferences()
    now = common.now()
    st.title("Timetable")
    if not store.subjects() or not store.tasks():
        st.info("Add subjects (Setup) and tasks (Tasks) first, or load the example data from the Introduction page.")
        return

    choices = common.week_choices(now.date())
    label = st.selectbox("Week", list(choices), index=1, key="tt_week")
    week = choices[label]
    week_end = datetime.combine(week + timedelta(days=7), datetime.min.time())
    past = week_end <= now
    st.caption(f"Now: {now:%a %d %b %H:%M} ({prefs.timezone}). Change the time zone on the Setup page if this is wrong.")

    tasks = {t.id: t for t in store.tasks()}
    week_sessions = store.sessions(datetime.combine(week, datetime.min.time()), week_end)
    if st.button("Generate / reschedule", type="primary", disabled=past, key="tt_generate",
                 help="Builds the best timetable under your rules. Done sessions are kept; the rest may move as little as needed."):
        try:
            with st.spinner("Solving..."):
                st.session_state["last_result"] = generate_plan(store, week, now)
            week_sessions = store.sessions(datetime.combine(week, datetime.min.time()), week_end)
        except (InputError, SchedulingError) as exc:
            st.error(str(exc))
    if past:
        st.caption("This week is over, so it can be viewed but not replanned.")

    last = st.session_state.get("last_result")
    if last is not None and last.week_start == week:
        _result_panel(last)

    occupied = common.week_occupied(store, week)
    clashes = find_clashes(occupied)
    if clashes:
        st.warning("**Clashes this week:**\n\n" + "\n".join(f"- {c.describe()}" for c in clashes))

    calendar_sessions = [CalendarSession(tasks[s.task_id].title, tasks[s.task_id].subject, s.start, s.end, s.status)
                         for s in week_sessions if s.task_id in tasks]
    colours = subject_colours([s.name for s in store.subjects()])
    if not week_sessions:
        st.info("No study sessions yet for this week. Press the button above to generate them.")
    st.plotly_chart(build_week_figure(week, prefs, occupied, calendar_sessions, colours, now), theme=None,
                    width="stretch", config={"displayModeBar": False})
    st.caption("Pale boxes are classes and blocked time. Solid boxes are study sessions. ✓ done, ✗ missed.")

    if week_sessions:
        st.markdown("### Study sessions")
        st.caption("Tick a session when you have done it. Anything not ticked after its time is treated as missed when you reschedule.")
        by_day: dict = {}
        for s in week_sessions:
            by_day.setdefault(s.start.date(), []).append(s)
        for day, items in by_day.items():
            st.markdown(f"**{WEEKDAYS[day.weekday()]} {day:%d %b}**")
            for s in items:
                task = tasks.get(s.task_id)
                key = f"done_{s.id}"
                st.session_state.setdefault(key, s.status == config.STATUS_DONE)
                suffix = "  (missed)" if s.status == config.STATUS_MISSED else ""
                st.checkbox(f"{s.start:%H:%M}-{s.end:%H:%M}  {task.title if task else '?'} ({task.subject if task else ''}){suffix}",
                            key=key, on_change=_toggle, args=(store, s.id, key, s.end <= now))
        st.download_button("Download study sessions (.ics)", sessions_to_ics(calendar_sessions, datetime.now(timezone.utc).replace(tzinfo=None)),
                           file_name=f"study-plan-{week:%Y-%m-%d}.ics", mime="text/calendar", key="tt_ics")
