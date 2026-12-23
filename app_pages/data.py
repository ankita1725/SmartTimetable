"""Data: download, restore and reset. The only way to keep a timetable on a public host."""

from __future__ import annotations

import streamlit as st

from app_pages import common
from core.models import InputError


def render() -> None:
    store = common.get_store()
    st.title("Your data")
    st.write(f"Your timetable is stored in: {common.storage_description()}.")

    st.markdown("### Download")
    st.download_button("Download everything (.json)", store.export_json(), file_name="smarttimetable-data.json",
                       mime="application/json", key="data_export")
    st.caption("Subjects, classes, tasks, preferences and study sessions. Keep this file to restore your timetable later.")

    st.markdown("### Restore from a file")
    upload = st.file_uploader("A SmartTimetable .json file", type=["json"], key="data_upload")
    if upload is not None:
        st.warning("Restoring replaces everything you have now.")
        if st.button("Replace my data with this file", key="data_import"):
            try:
                store.import_json(upload.getvalue().decode("utf-8"))
                st.success("Restored.")
            except UnicodeDecodeError:
                st.error("That file is not text.")
            except InputError as exc:
                st.error(str(exc))

    st.markdown("### Start over")
    confirm = st.checkbox("I understand this deletes everything", key="data_reset_confirm")
    if st.button("Delete all my data", disabled=not confirm, key="data_reset"):
        store.import_json(_EMPTY)
        st.session_state.pop("last_result", None)
        st.success("Everything was deleted.")


_EMPTY = '{"app": "SmartTimetable", "version": 1}'
