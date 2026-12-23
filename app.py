"""SmartTimetable Streamlit application. Run with ``streamlit run app.py``.

This file only draws the sidebar and routes to the pages in ``app_pages``; the scheduling lives in ``core``.
"""

from __future__ import annotations

import streamlit as st

from app_pages import assistant, common, data, intro, progress, setup, tasks, timetable

st.set_page_config(page_title="SmartTimetable: intelligent academic scheduler", layout="wide")

PAGES = {
    "Introduction": intro.render,
    "Setup": setup.render,
    "Tasks": tasks.render,
    "Timetable": timetable.render,
    "Assistant": assistant.render,
    "Progress": progress.render,
    "Data": data.render,
}


def main() -> None:
    st.sidebar.title("SmartTimetable")
    st.sidebar.caption("Intelligent academic scheduler")
    page = st.sidebar.radio("Section", list(PAGES), key="section")
    st.sidebar.divider()
    st.sidebar.caption(f"Data: {'this session only (public demo)' if common.is_hosted() else 'saved on this machine'}")
    try:
        PAGES[page]()
    except ValueError as exc:  # input validation that slipped past a form: show it, keep the app usable
        st.error(f"That could not be done: {exc}")
    st.divider()
    st.caption(common.DISCLAIMER)


main()
