"""Headless tests of the Streamlit app (Streamlit's AppTest): every page and the key interactions.

'Now' is pinned to Monday 21 Dec 2026 08:00 so the tests do not depend on the date they run on. Numbers and
states shown on the pages are compared with what is in the store, so a page wired to the wrong input fails.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

import config
from app_pages import common
from core.models import Subject
from core.store import Store

APP = str(Path(__file__).resolve().parents[1] / "app.py")
NOW = datetime(2026, 12, 21, 8, 0)
PAGES = ["Introduction", "Setup", "Tasks", "Timetable", "Assistant", "Progress", "Data"]


@pytest.fixture()
def db_path(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "app.db"
    monkeypatch.setenv(config.DB_ENV, str(path))
    monkeypatch.delenv(config.API_KEY_ENV, raising=False)
    monkeypatch.setattr(common, "now", lambda: NOW)
    return path


@pytest.fixture()
def at(db_path) -> AppTest:
    return AppTest.from_file(APP, default_timeout=90).run()


def ok(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


def go(at: AppTest, page: str) -> AppTest:
    at.sidebar.radio(key="section").set_value(page).run()
    ok(at)
    return at


def stored(db_path: Path) -> Store:
    return Store(db_path)


def load_example(at: AppTest) -> AppTest:
    at.button(key="load_sample").click().run()
    ok(at)
    return at


def test_every_page_renders_on_an_empty_timetable(at):
    ok(at)
    assert at.title[0].value == "SmartTimetable"
    for page in PAGES[1:]:
        go(at, page)


def test_example_data_loads_and_opens_the_timetable(at, db_path):
    load_example(at)
    assert at.sidebar.radio(key="section").value == "Timetable"
    s = stored(db_path)
    assert len(s.subjects()) == 4 and len(s.tasks()) == 6 and len(s.classes()) == 7
    s.close()
    go(at, "Introduction")
    assert any("already have data" in x.value for x in at.success)


def test_generating_a_timetable_saves_sessions_and_shows_what_happened(at, db_path):
    load_example(at)
    at.button(key="tt_generate").click().run()
    ok(at)
    s = stored(db_path)
    sessions = s.sessions()
    assert sessions and all(x.status == "planned" for x in sessions)
    placed = sum(x.minutes for x in sessions)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Study placed"] == common.hours(placed)
    assert metrics["Sessions kept as they were"] == "n/a" and metrics["Solver"] == "Optimal"  # a first plan has nothing to compare with
    assert len(at.checkbox) == len(sessions)  # one tick box per session
    assert at.get("plotly_chart")
    s.close()


def test_ticking_a_session_marks_it_done_and_progress_counts_it(at, db_path):
    load_example(at)
    at.button(key="tt_generate").click().run()
    first = at.checkbox[0]
    first.check().run()
    ok(at)
    s = stored(db_path)
    done = [x for x in s.sessions() if x.status == "done"]
    assert len(done) == 1
    done_minutes = done[0].minutes
    s.close()
    go(at, "Progress")
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Completed"] == common.hours(done_minutes)
    go(at, "Timetable")
    at.checkbox[0].uncheck().run()
    s = stored(db_path)
    assert all(x.status == "planned" for x in s.sessions())  # unticking a future session returns it to planned
    s.close()


def test_rescheduling_after_a_change_keeps_most_sessions(at, db_path):
    load_example(at)
    at.button(key="tt_generate").click().run()
    s = stored(db_path)
    victim = s.sessions()[3]
    s.close()
    go(at, "Setup")
    at.text_input(key="blocked_label").set_value("Surprise meeting")
    at.date_input(key="blocked_day").set_value(victim.start.date())
    at.time_input(key="blocked_start").set_value(victim.start.time())
    at.time_input(key="blocked_end").set_value(victim.end.time())
    [b for b in at.button if b.label == "Block this time"][0].click().run()
    ok(at)
    go(at, "Timetable")
    at.button(key="tt_generate").click().run()
    ok(at)
    metrics = {m.label: m.value for m in at.metric}
    s = stored(db_path)
    total = len(s.sessions())
    s.close()
    assert metrics["Sessions kept as they were"] != "n/a"  # there was a previous plan this time
    assert int(metrics["Sessions kept as they were"]) >= total - 4 and int(metrics["Sessions changed"]) >= 1


def test_a_week_that_does_not_fit_says_exactly_what_is_missing(at, db_path):
    s = stored(db_path)
    s.add_subject(Subject("Maths", 3))
    from core.models import Task
    s.add_task(Task("Impossible", "Maths", datetime(2026, 12, 21, 12), 10))  # 10 h due Monday noon
    s.close()
    go(at, "Timetable")
    at.button(key="tt_generate").click().run()
    ok(at)
    assert any("Not everything fits" in e.value for e in at.error)
    table = at.dataframe[0].value
    # 10 h asked; 08:00-12:00 is 4 h of free time, and at most 3 h on one task per day can be placed.
    assert table.iloc[0]["Task"] == "Impossible" and table.iloc[0]["Placed"] == "3 h" and table.iloc[0]["Missing"] == "7 h"
    assert any("Only 4 h of free time" in m.value for m in at.markdown)


def test_the_past_cannot_be_replanned(at, db_path):
    load_example(at)
    at.selectbox(key="tt_week").select_index(0).run()  # last week
    assert at.button(key="tt_generate").disabled
    assert any("over" in c.value for c in at.caption)


# ------------------------------------------------------------------ setup and tasks
def test_saving_preferences_and_rejecting_bad_ones(at, db_path):
    go(at, "Setup")
    at.selectbox(key="pref_tz").select("Asia/Kolkata")
    at.number_input(key="pref_max").set_value(90)
    [b for b in at.button if b.label == "Save preferences"][0].click().run()
    ok(at)
    s = stored(db_path)
    p = s.get_preferences()
    assert p.timezone == "Asia/Kolkata" and p.max_session_minutes == 90
    s.close()
    at.number_input(key="pref_min").set_value(120)  # longer than the maximum of 90
    [b for b in at.button if b.label == "Save preferences"][0].click().run()
    assert any("cannot be longer" in e.value for e in at.error)
    s = stored(db_path)
    assert s.get_preferences().min_session_minutes == 60  # unchanged
    s.close()


def test_subjects_classes_and_tasks_can_be_added_and_bad_input_is_explained(at, db_path):
    go(at, "Setup")
    at.text_input(key="subject_name").set_value("Chemistry")
    at.selectbox(key="subject_priority").select(4)
    [b for b in at.button if b.label == "Add subject"][0].click().run()
    ok(at)
    at.selectbox(key="class_subject").select("Chemistry")
    at.time_input(key="class_start").set_value(time(11))
    at.time_input(key="class_end").set_value(time(10))  # ends before it starts
    [b for b in at.button if b.label == "Add class"][0].click().run()
    assert any("must end after it starts" in e.value for e in at.error)
    at.time_input(key="class_end").set_value(time(12))
    [b for b in at.button if b.label == "Add class"][0].click().run()
    go(at, "Tasks")
    at.text_input(key="task_title").set_value("Lab write-up")
    at.number_input(key="task_hours").set_value(2.5)
    at.date_input(key="task_due_day").set_value(date(2026, 12, 24))
    at.selectbox(key="task_priority").select(5)
    [b for b in at.button if b.label == "Add task"][0].click().run()
    ok(at)
    s = stored(db_path)
    assert [(x.name, x.priority) for x in s.subjects()] == [("Chemistry", 4)]
    assert [(c.subject, c.start, c.end) for c in s.classes()] == [("Chemistry", time(11), time(12))]
    (t,) = s.tasks()
    assert (t.title, t.hours, t.due, t.priority) == ("Lab write-up", 2.5, datetime(2026, 12, 24, 23, 59), 5)
    s.close()
    at.text_input(key="task_title").set_value("   ")
    [b for b in at.button if b.label == "Add task"][0].click().run()
    assert any("must not be empty" in e.value for e in at.error)
    [b for b in at.button if b.key.startswith("task_del_")][0].click().run()
    s = stored(db_path)
    assert s.tasks() == []
    s.close()


def test_clashes_are_shown_on_the_setup_page(at, db_path):
    s = stored(db_path)
    from core.models import ClassSession
    s.add_subject(Subject("A"))
    s.add_class(ClassSession("A", 0, time(9), time(11)))
    s.add_class(ClassSession("A", 0, time(10), time(12)))
    s.close()
    go(at, "Setup")
    assert any("Clashes found" in w.value for w in at.warning)


# ------------------------------------------------------------------ assistant
class FakeLLM:
    def __init__(self, reply): self.reply, self.calls = reply, 0

    def complete(self, system, user, max_tokens):
        self.calls += 1
        return self.reply


def test_assistant_asks_for_a_key_and_rejects_a_malformed_one(at):
    go(at, "Assistant")
    assert any("Add your subjects" in i.value for i in at.info)
    go(at, "Introduction")
    load_example(at)
    go(at, "Assistant")
    at.text_input(key="api_key_input").set_value("not-a-key")
    at.button(key="api_key_use").click().run()
    assert any("start with sk-ant-" in e.value for e in at.error)
    assert "api_key" not in at.session_state


def test_the_server_key_is_never_used_on_a_public_host(at, monkeypatch):
    monkeypatch.setenv(config.API_KEY_ENV, "sk-ant-owner")
    assert common.owner_key_allowed()
    monkeypatch.setattr(common, "is_hosted", lambda: True)
    assert not common.owner_key_allowed() and common.get_llm() is None


def test_assistant_proposes_then_applies_only_after_confirmation(at, db_path, monkeypatch):
    load_example(at)
    reply = json.dumps({"actions": [
        {"type": "add_task", "title": "Chemistry quiz", "subject": "physics", "due": "2026-12-30T10:00", "hours": 3, "kind": "exam"},
        {"type": "add_task", "title": "Latin", "subject": "Latin", "due": "2026-12-30T10:00", "hours": 3}], "question": None})
    llm = FakeLLM(reply)
    monkeypatch.setattr(common, "get_llm", lambda: llm)
    go(at, "Assistant")
    at.text_area(key="assistant_text").set_value("Chemistry quiz next Wednesday, 3 hours")
    at.button(key="assistant_go").click().run()
    ok(at)
    assert llm.calls == 1
    assert any("Chemistry quiz" in m.value for m in at.markdown) and any("not one of your subjects" in w.value for w in at.warning)
    s = stored(db_path)
    assert not any(t.title == "Chemistry quiz" for t in s.tasks())  # proposed, not applied
    s.close()
    at.button(key="assistant_apply").click().run()
    ok(at)
    s = stored(db_path)
    assert any(t.title == "Chemistry quiz" and t.subject == "Physics" for t in s.tasks()) and not any(t.title == "Latin" for t in s.tasks())
    s.close()
    assert any(x.value.startswith("Done:") for x in at.success)
    at.button(key="assistant_replan").click().run()
    ok(at)
    s = stored(db_path)
    assert s.sessions()
    s.close()


def test_assistant_discard_and_errors(at, db_path, monkeypatch):
    load_example(at)
    llm = FakeLLM("sorry, no json")
    monkeypatch.setattr(common, "get_llm", lambda: llm)
    go(at, "Assistant")
    at.text_area(key="assistant_text").set_value("do something")
    at.button(key="assistant_go").click().run()
    assert any("usable answer" in e.value for e in at.error)
    at.text_area(key="assistant_text").set_value("   ")
    at.button(key="assistant_go").click().run()
    assert any("Type a request" in e.value for e in at.error)


# ------------------------------------------------------------------ data
def test_export_import_and_reset(at, db_path):
    load_example(at)
    at.button(key="tt_generate").click().run()
    s = stored(db_path)
    exported = s.export_json()
    before = len(s.sessions())
    s.close()
    go(at, "Data")
    assert at.download_button
    at.checkbox(key="data_reset_confirm").check().run()
    at.button(key="data_reset").click().run()
    ok(at)
    s = stored(db_path)
    assert s.subjects() == [] and s.sessions() == []
    s.close()
    at.file_uploader(key="data_upload").upload("backup.json", exported.encode(), "application/json").run()
    at.button(key="data_import").click().run()
    ok(at)
    s = stored(db_path)
    assert len(s.sessions()) == before and len(s.tasks()) == 6
    s.close()
    at.file_uploader(key="data_upload").upload("bad.json", b"{not json", "application/json").run()
    at.button(key="data_import").click().run()
    assert any("could not be read" in e.value for e in at.error)
    s = stored(db_path)
    assert len(s.tasks()) == 6  # a bad file changed nothing
    s.close()


def test_public_host_keeps_each_visitor_in_memory(tmp_path, monkeypatch):
    monkeypatch.delenv(config.DB_ENV, raising=False)
    monkeypatch.setattr(common, "_request_host", lambda: "smarttimetable.streamlit.app")
    monkeypatch.setattr(common, "now", lambda: NOW)
    monkeypatch.chdir(tmp_path)
    one = AppTest.from_file(APP, default_timeout=90).run()
    one.button(key="load_sample").click().run()
    ok(one)
    assert not Path(config.DEFAULT_DB_PATH).exists()  # nothing written to the shared disk
    two = AppTest.from_file(APP, default_timeout=90).run()
    assert two.button(key="load_sample")  # a different visitor starts empty
    assert any("this session only" in c.value for c in two.sidebar.caption)


def test_a_new_visitor_starts_in_their_browsers_time_zone(db_path, monkeypatch):
    monkeypatch.setattr(common, "browser_timezone", lambda: "Asia/Kolkata")
    at = AppTest.from_file(APP, default_timeout=90).run()
    ok(at)
    s = stored(db_path)
    assert s.get_preferences().timezone == "Asia/Kolkata"
    s.set_preferences(s.get_preferences().__class__(timezone="Europe/Paris"))  # a saved choice is never overridden
    s.close()
    monkeypatch.setattr(common, "browser_timezone", lambda: "Asia/Tokyo")
    AppTest.from_file(APP, default_timeout=90).run()
    s = stored(db_path)
    assert s.get_preferences().timezone == "Europe/Paris"
    s.close()


def test_browser_timezone_falls_back_to_utc_when_unknown(monkeypatch):
    assert common.browser_timezone() == "UTC"  # no request context in a plain test
