"""Setup: preferences, subjects, weekly classes and one-off blocked time."""

from __future__ import annotations

from datetime import date, time, timedelta
from zoneinfo import available_timezones

import streamlit as st

import config
from app_pages import common
from core.calendar_ops import find_clashes
from core.models import WEEKDAYS, BlockedTime, ClassSession, InputError, Preferences, Subject


def _preferences(store) -> None:
    p = store.get_preferences()
    st.markdown("### When and how you study")
    with st.form("prefs_form"):
        zones = sorted(available_timezones())
        tz = st.selectbox("Time zone", zones, index=zones.index(p.timezone) if p.timezone in zones else 0, key="pref_tz",
                          help="Decides what 'now' is. Use the zone you live in, or sessions may be planned in your past.")
        c1, c2 = st.columns(2)
        day_start = c1.time_input("Study day starts", p.day_start, step=1800, key="pref_day_start")
        day_end = c2.time_input("Study day ends", p.day_end, step=1800, key="pref_day_end")
        c3, c4 = st.columns(2)
        pref_start = c3.time_input("Preferred study hours from", p.preferred_start, step=1800, key="pref_pref_start")
        pref_end = c4.time_input("to", p.preferred_end, step=1800, key="pref_pref_end")
        c5, c6 = st.columns(2)
        min_s = c5.number_input("Shortest session (minutes)", 30, 480, p.min_session_minutes, 30, key="pref_min")
        max_s = c6.number_input("Longest session before a break (minutes)", 30, 480, p.max_session_minutes, 30, key="pref_max")
        c7, c8 = st.columns(2)
        per_day = c7.number_input("Most study hours in a day", 0.5, 24.0, p.max_hours_per_day, 0.5, key="pref_day")
        per_task = c8.number_input("Most hours on one task in a day", 0.5, 24.0, p.max_hours_per_task_per_day, 0.5, key="pref_task")
        days = st.multiselect("Days you can study", list(range(7)), default=list(p.study_days),
                              format_func=lambda d: WEEKDAYS[d], key="pref_days")
        if st.form_submit_button("Save preferences", type="primary"):
            try:
                store.set_preferences(Preferences(day_start, day_end, pref_start, pref_end, int(min_s), int(max_s),
                                                  float(per_day), float(per_task), tuple(days), tz))
                st.success("Saved. Generate the timetable again to apply the new rules.")
            except InputError as exc:
                st.error(str(exc))


def _subjects(store) -> None:
    st.markdown("### Subjects")
    st.caption("Priority (1 low, 5 high) is a weight: when time is short, higher-priority work is placed first.")
    subjects = store.subjects()
    if subjects:
        st.dataframe([{"Subject": s.name, "Priority": s.priority} for s in subjects], hide_index=True, width="stretch")
    with st.form("subject_form", clear_on_submit=True):
        c1, c2 = st.columns([3, 1])
        name = c1.text_input("New subject", key="subject_name")
        priority = c2.selectbox("Priority", [1, 2, 3, 4, 5], index=2, key="subject_priority")
        if st.form_submit_button("Add subject"):
            try:
                store.add_subject(Subject(name, priority))
                st.success(f"Added {name.strip()}.")
            except InputError as exc:
                st.error(str(exc))
    if subjects:
        c1, c2, c3 = st.columns([3, 1, 1])
        chosen = c1.selectbox("Change or remove", [s.name for s in subjects], key="subject_pick")
        new_p = c2.selectbox("New priority", [1, 2, 3, 4, 5], key="subject_new_priority")
        if c2.button("Set priority", key="subject_set"):
            store.update_subject_priority(chosen, new_p)
            st.rerun()
        if c3.button("Delete subject", key="subject_delete"):
            try:
                store.delete_subject(chosen)
                st.rerun()
            except InputError as exc:
                st.error(str(exc))


def _classes(store) -> None:
    st.markdown("### Weekly classes")
    subjects = [s.name for s in store.subjects()]
    if not subjects:
        st.info("Add a subject first.")
        return
    with st.form("class_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        subject = c1.selectbox("Subject", subjects, key="class_subject")
        weekday = c2.selectbox("Day", list(range(7)), format_func=lambda d: WEEKDAYS[d], key="class_day")
        c3, c4, c5 = st.columns(3)
        start = c3.time_input("Starts", time(9), step=900, key="class_start")
        end = c4.time_input("Ends", time(10), step=900, key="class_end")
        kind = c5.selectbox("Type", config.CLASS_KINDS, key="class_kind")
        if st.form_submit_button("Add class"):
            try:
                store.add_class(ClassSession(subject, weekday, start, end, kind))
                st.success("Class added.")
            except InputError as exc:
                st.error(str(exc))
    for c in store.classes():
        row = st.columns([5, 3, 1])
        extra = f" (cancelled on {', '.join(f'{d:%d %b}' for d in c.cancelled_on)})" if c.cancelled_on else ""
        row[0].write(f"**{c.subject}** ({c.kind}): {WEEKDAYS[c.weekday]} {c.start:%H:%M}-{c.end:%H:%M}{extra}")
        if row[2].button("Remove", key=f"class_del_{c.id}"):
            store.delete_class(c.id)
            st.rerun()
    classes = store.classes()
    if classes:
        with st.expander("Cancel one class on a date"):
            labels = {c.id: f"{c.subject} ({c.kind}), {WEEKDAYS[c.weekday]} {c.start:%H:%M}" for c in classes}
            cid = st.selectbox("Class", list(labels), format_func=labels.get, key="cancel_class_id")
            picked = next(c for c in classes if c.id == cid)
            today = common.now().date()
            first = today + timedelta(days=(picked.weekday - today.weekday()) % 7)
            day = st.date_input("Date", first, key="cancel_class_date")
            if st.button("Cancel on this date", key="cancel_class_go"):
                try:
                    store.cancel_class_on(cid, day)
                    st.success("Cancelled. Reschedule on the Timetable page.")
                except InputError as exc:
                    st.error(str(exc))


def _blocked(store) -> None:
    st.markdown("### One-off blocked time")
    st.caption("An appointment, travel, or a class that moved. Study is never planned here.")
    with st.form("blocked_form", clear_on_submit=False):
        label = st.text_input("What is it?", key="blocked_label")
        c1, c2, c3 = st.columns(3)
        day = c1.date_input("Date", common.now().date(), key="blocked_day")
        start = c2.time_input("From", time(12), step=900, key="blocked_start")
        end = c3.time_input("To", time(13), step=900, key="blocked_end")
        if st.form_submit_button("Block this time"):
            try:
                store.add_blocked(BlockedTime(label, day, start, end))
                st.success("Blocked.")
            except InputError as exc:
                st.error(str(exc))
    for b in store.blocked():
        row = st.columns([6, 1])
        row[0].write(f"**{b.label}**: {b.day:%a %d %b} {b.start:%H:%M}-{b.end:%H:%M}")
        if row[1].button("Remove", key=f"blocked_del_{b.id}"):
            store.delete_blocked(b.id)
            st.rerun()


def _clashes(store) -> None:
    today = common.now().date()
    found = []
    for k in range(0, 3):
        week = today - timedelta(days=today.weekday()) + timedelta(days=7 * k)
        found += find_clashes(common.week_occupied(store, week))
    if found:
        st.warning("**Clashes found** (two things at the same time):\n\n" + "\n".join(f"- {c.describe()}" for c in found))


def render() -> None:
    store = common.get_store()
    st.title("Setup")
    _clashes(store)
    _preferences(store)
    st.divider()
    _subjects(store)
    st.divider()
    _classes(store)
    st.divider()
    _blocked(store)
