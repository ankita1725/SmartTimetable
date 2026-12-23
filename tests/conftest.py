"""Shared builders for the tests."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from core.models import BlockedTime, ClassSession, Preferences, Subject, Task
from core.scheduler import PlanRequest

WEEK = date(2026, 12, 21)  # a Monday
NOW = datetime(2026, 12, 21, 8, 0)  # Monday 08:00


def subjects() -> tuple[Subject, ...]:
    return Subject("Maths", 5), Subject("Physics", 4), Subject("History", 2), Subject("Coding", 3)


def realistic_request(**overrides) -> PlanRequest:
    classes = tuple(ClassSession(sub, wd, time(h), time(h + 1)) for sub, wd, h in
                    [("Maths", 0, 9), ("Maths", 2, 9), ("Physics", 0, 11), ("Physics", 3, 14),
                     ("History", 1, 10), ("Coding", 4, 15), ("Coding", 1, 14)])
    tasks = (
        Task("Maths set 4", "Maths", datetime(2026, 12, 25, 23, 59), 6, id=1),
        Task("Physics lab report", "Physics", datetime(2026, 12, 26, 18, 0), 5, id=2),
        Task("History essay", "History", datetime(2027, 1, 8, 12, 0), 10, id=3),
        Task("Coding project", "Coding", datetime(2026, 12, 27, 20, 0), 8, id=4),
        Task("Maths exam", "Maths", datetime(2027, 1, 5, 9, 0), 12, kind="exam", id=5),
        Task("Read ch5", "Physics", datetime(2026, 12, 24, 20, 0), 2, kind="reading", id=6),
    )
    fields = dict(week_start=WEEK, tasks=tasks, subjects=subjects(), prefs=Preferences(), now=NOW, classes=classes)
    fields.update(overrides)
    return PlanRequest(**fields)


@pytest.fixture()
def request_() -> PlanRequest:
    return realistic_request()
