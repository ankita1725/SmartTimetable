import json
from datetime import date, datetime, time

import pytest

import config
from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task
from core.sample import load_sample
from core.store import Store


@pytest.fixture()
def store():
    s = Store()
    yield s
    s.close()


def filled(store: Store) -> Store:
    store.add_subject(Subject("Maths", 5))
    store.add_subject(Subject("History", 2))
    store.add_class(ClassSession("Maths", 0, time(9), time(10)))
    store.add_blocked(BlockedTime("Dentist", date(2026, 12, 23), time(12), time(13)))
    store.add_task(Task("Essay", "History", datetime(2026, 12, 30, 12), 4.5, "assignment", 4))
    return store


def test_round_trip_of_every_kind_of_record(store):
    filled(store)
    assert [(s.name, s.priority) for s in store.subjects()] == [("History", 2), ("Maths", 5)]
    (c,) = store.classes()
    assert (c.subject, c.weekday, c.start, c.end, c.kind, c.id) == ("Maths", 0, time(9), time(10), "lecture", 1)
    (b,) = store.blocked()
    assert (b.label, b.day, b.start) == ("Dentist", date(2026, 12, 23), time(12))
    (t,) = store.tasks()
    assert (t.title, t.subject, t.due, t.hours, t.priority) == ("Essay", "History", datetime(2026, 12, 30, 12), 4.5, 4)


def test_subjects_must_exist_and_cannot_be_duplicated_or_orphaned(store):
    store.add_subject(Subject("Maths"))
    with pytest.raises(InputError, match="already exists"):
        store.add_subject(Subject("Maths"))
    with pytest.raises(InputError, match="no subject"):
        store.add_task(Task("X", "Latin", datetime(2026, 12, 30), 1))
    with pytest.raises(InputError, match="no subject"):
        store.add_class(ClassSession("Latin", 0, time(9), time(10)))
    store.add_task(Task("X", "Maths", datetime(2026, 12, 30), 1))
    with pytest.raises(InputError, match="still has tasks"):
        store.delete_subject("Maths")
    store.update_subject_priority("Maths", 1)
    assert store.subjects()[0].priority == 1
    with pytest.raises(InputError):
        store.update_subject_priority("Latin", 2)
    with pytest.raises(InputError):
        store.update_subject_priority("Maths", 9)


def test_resolve_subject_ignores_case_and_spacing(store):
    store.add_subject(Subject("Computer Science"))
    assert store.resolve_subject("  computer   SCIENCE ") == "Computer Science"
    assert store.resolve_subject("Latin") is None


def test_cancel_and_restore_a_class(store):
    filled(store)
    cid = store.classes()[0].id
    store.cancel_class_on(cid, date(2026, 12, 28))  # a Monday
    store.cancel_class_on(cid, date(2026, 12, 28))  # twice is harmless
    assert store.classes()[0].cancelled_on == (date(2026, 12, 28),)
    with pytest.raises(InputError, match="does not meet"):
        store.cancel_class_on(cid, date(2026, 12, 29))
    store.restore_class_on(cid, date(2026, 12, 28))
    assert store.classes()[0].cancelled_on == ()
    with pytest.raises(InputError):
        store.cancel_class_on(999, date(2026, 12, 28))


def test_deleting_a_task_removes_its_sessions(store):
    filled(store)
    tid = store.tasks()[0].id
    store.replace_sessions([], [(tid, datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 17))])
    assert len(store.sessions()) == 1
    store.delete_task(tid)
    assert store.sessions() == []


def test_session_status_and_done_minutes(store):
    filled(store)
    tid = store.tasks()[0].id
    store.replace_sessions([], [(tid, datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 17, 30)),
                                (tid, datetime(2026, 12, 24, 16), datetime(2026, 12, 24, 17))])
    first, second = store.sessions()
    assert (first.status, first.minutes) == ("planned", 90)
    store.set_session_status(first.id, config.STATUS_DONE)
    assert store.done_minutes_by_task() == {tid: 90}
    with pytest.raises(InputError):
        store.set_session_status(first.id, "sleeping")
    with pytest.raises(InputError):
        store.set_session_status(999, config.STATUS_DONE)
    store.replace_sessions([second.id], [])
    assert [s.id for s in store.sessions()] == [first.id]
    in_range = store.sessions(datetime(2026, 12, 23), datetime(2026, 12, 24))
    assert [s.id for s in in_range] == [first.id]


def test_preferences_round_trip_and_default(store):
    assert store.get_preferences() == Preferences()
    p = Preferences(day_start=time(7), day_end=time(23), min_session_minutes=30, study_days=(0, 2, 4),
                    timezone="Asia/Kolkata", max_hours_per_day=4.5)
    store.set_preferences(p)
    assert store.get_preferences() == p


def test_item_limit(store, monkeypatch):
    monkeypatch.setattr(config, "MAX_ITEMS", 2)
    store.add_subject(Subject("A"))
    store.add_subject(Subject("B"))
    with pytest.raises(InputError, match="at most 2"):
        store.add_subject(Subject("C"))


def test_export_import_round_trip_preserves_everything(store):
    filled(store)
    store.set_preferences(Preferences(timezone="Asia/Kolkata", study_days=(0, 1, 2)))
    tid = store.tasks()[0].id
    store.replace_sessions([], [(tid, datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 17))])
    store.set_session_status(store.sessions()[0].id, config.STATUS_DONE)
    store.cancel_class_on(store.classes()[0].id, date(2026, 12, 28))
    text = store.export_json()
    other = Store()
    other.add_subject(Subject("Will be replaced"))
    other.import_json(text)
    a, b = store.export_dict(), other.export_dict()
    assert a == b
    assert other.sessions()[0].status == "done"
    other.close()


def test_import_rejects_bad_files_and_changes_nothing(store):
    filled(store)
    before = store.export_dict()
    good = json.loads(store.export_json())
    bad_files = [
        "not json", "[]", json.dumps({"app": "Other"}), json.dumps({**good, "version": 99}),
        json.dumps({**good, "tasks": [{**good["tasks"][0], "hours": -5}]}),
        json.dumps({**good, "tasks": [{**good["tasks"][0], "subject": "Latin"}]}),
        json.dumps({**good, "sessions": [{"task": 12345, "start": "2026-12-23T16:00", "end": "2026-12-23T17:00", "status": "planned"}]}),
        json.dumps({**good, "sessions": [{"task": good["tasks"][0]["key"], "start": "2026-12-23T16:00", "end": "2026-12-23T15:00", "status": "planned"}]}),
        json.dumps({**good, "preferences": {"timezone": "Mars/Base"}}),
        "x" * (config.MAX_IMPORT_BYTES + 1),
    ]
    for text in bad_files:
        with pytest.raises(InputError):
            store.import_json(text)
        assert store.export_dict() == before


def test_sample_loads_once_and_is_relative_to_today(store):
    load_sample(store, date(2026, 12, 23))
    assert len(store.subjects()) == 4 and len(store.classes()) == 7 and len(store.tasks()) == 6
    first_due = min(t.due for t in store.tasks())
    assert first_due == datetime(2026, 12, 25, 20)  # two days after "today", whichever day that is
    with pytest.raises(ValueError):
        load_sample(store, date(2026, 12, 23))
    other = Store()
    load_sample(other, date(2027, 3, 3), timezone="Asia/Kolkata")
    assert min(t.due for t in other.tasks()).date() == date(2027, 3, 5)
    assert other.get_preferences().timezone == "Asia/Kolkata"
    other.close()
