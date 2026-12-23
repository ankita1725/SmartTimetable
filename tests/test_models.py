from datetime import date, datetime, time

import pytest

from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task


def test_subject_trims_and_validates():
    assert Subject("  Data   Structures ", 4).name == "Data Structures"
    for bad in ("", "   ", "x" * 81):
        with pytest.raises(InputError):
            Subject(bad)
    for bad in (0, 6, True, 2.5):
        with pytest.raises(InputError):
            Subject("A", bad)  # type: ignore[arg-type]


def test_class_validation():
    c = ClassSession("Maths", 0, time(9), time(10), cancelled_on=(date(2026, 12, 28), date(2026, 12, 21), date(2026, 12, 28)))
    assert c.cancelled_on == (date(2026, 12, 21), date(2026, 12, 28))  # sorted, de-duplicated
    with pytest.raises(InputError):
        ClassSession("Maths", 7, time(9), time(10))
    with pytest.raises(InputError):
        ClassSession("Maths", 0, time(10), time(10))
    with pytest.raises(InputError):
        ClassSession("Maths", 0, time(9), time(10), kind="party")
    with pytest.raises(InputError):
        ClassSession("Maths", 0, time(9), time(10), cancelled_on=(datetime(2026, 12, 21, 9),))  # type: ignore[arg-type]


def test_blocked_time_validation():
    assert BlockedTime("Dentist", date(2026, 12, 22), time(10), time(11)).label == "Dentist"
    with pytest.raises(InputError):
        BlockedTime("Dentist", date(2026, 12, 22), time(11), time(10))
    with pytest.raises(InputError):
        BlockedTime("Dentist", datetime(2026, 12, 22, 9), time(10), time(11))  # type: ignore[arg-type]


def test_task_validation():
    t = Task("Essay", "History", datetime(2026, 12, 30, 12, 0, 45), 2)
    assert t.due.second == 0 and t.hours == 2.0 and t.priority is None
    for hours in (0, -1, 201, True):
        with pytest.raises(InputError):
            Task("Essay", "History", datetime(2026, 12, 30), hours)  # type: ignore[arg-type]
    with pytest.raises(InputError):
        Task("Essay", "History", date(2026, 12, 30), 2)  # type: ignore[arg-type]
    with pytest.raises(InputError):
        Task("Essay", "History", datetime(2026, 12, 30), 2, priority=9)
    with pytest.raises(InputError):
        Task("Essay", "History", datetime(2026, 12, 30), 2, kind="nap")


def test_preferences_validation_and_derived_values():
    p = Preferences()
    assert p.slots_per_day == 28 and p.min_slots == 2 and p.max_slots == 4
    assert p.max_day_slots == 12 and p.max_task_day_slots == 6
    bad = [dict(day_start=time(8, 15)), dict(day_start=time(22), day_end=time(8)),
           dict(min_session_minutes=45), dict(min_session_minutes=180, max_session_minutes=120),
           dict(max_hours_per_day=0), dict(max_hours_per_day=25), dict(study_days=()), dict(study_days=(7,)),
           dict(timezone="Mars/Phobos"), dict(preferred_start=time(20), preferred_end=time(10))]
    for kwargs in bad:
        with pytest.raises(InputError):
            Preferences(**kwargs)
    assert Preferences(study_days=(4, 0, 0)).study_days == (0, 4)
    assert Preferences(timezone="Asia/Kolkata").now().tzinfo is None
