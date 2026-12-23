"""A small invented student week, so the app can be tried without typing anything in. All dates are
relative to the day it is loaded, so the sample is never stale."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from core.models import BlockedTime, ClassSession, Preferences, Subject, Task
from core.store import Store

SAMPLE_NOTE = "Invented example data: a student with four subjects, weekly classes and six deadlines."


def load_sample(store: Store, today: date, timezone: str | None = None) -> None:
    """Fill an empty store with the example. Does not replace existing data."""
    if store.subjects() or store.tasks() or store.classes():
        raise ValueError("The sample can only be loaded into an empty timetable.")
    if timezone:
        store.set_preferences(Preferences(timezone=timezone))
    for name, priority in (("Mathematics", 5), ("Physics", 4), ("Computer Science", 3), ("History", 2)):
        store.add_subject(Subject(name, priority))
    for subject, weekday, start, end, kind in (
            ("Mathematics", 0, time(9), time(10), "lecture"), ("Mathematics", 2, time(9), time(10), "lecture"),
            ("Physics", 0, time(11), time(12), "lecture"), ("Physics", 3, time(14), time(17), "practical"),
            ("History", 1, time(10), time(11), "lecture"), ("Computer Science", 1, time(14), time(15), "lecture"),
            ("Computer Science", 4, time(15), time(17), "practical")):
        store.add_class(ClassSession(subject, weekday, start, end, kind))
    store.add_blocked(BlockedTime("Dentist", today + timedelta(days=1), time(12), time(13)))

    def due(days: int, hour: int) -> datetime:
        return datetime.combine(today + timedelta(days=days), time(hour))

    # Deadlines are counted from today, so the example is a sensible week whichever day it is loaded on.
    for title, subject, when, hours, kind in (
            ("Read Physics chapter 5", "Physics", due(2, 20), 2, "reading"),
            ("Problem set 5", "Mathematics", due(4, 23), 5, "assignment"),
            ("Physics lab report", "Physics", due(5, 18), 4, "assignment"),
            ("Algorithms mini-project", "Computer Science", due(6, 20), 6, "project"),
            ("Mathematics mid-term", "Mathematics", due(11, 9), 10, "exam"),
            ("History essay", "History", due(13, 12), 8, "assignment")):
        store.add_task(Task(title, subject, when, hours, kind))
