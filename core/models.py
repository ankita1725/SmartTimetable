"""Plain data types shared by the scheduler, the store and the app. Each one checks itself on creation,
so an invalid object cannot exist and the scheduler never has to guess.

All datetimes are naive (no time zone) and mean the person's own local time. The only place a time
zone is used is to decide what "now" is (see ``Preferences.timezone``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import config

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class InputError(ValueError):
    """The input is not valid. The message is written for the person using the app."""


def minutes_of(t: time) -> int:
    return t.hour * 60 + t.minute


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{name} must not be empty.")
    value = " ".join(value.split())
    if len(value) > config.MAX_TEXT_CHARS:
        raise InputError(f"{name} must be at most {config.MAX_TEXT_CHARS} characters.")
    return value


def _clean_time(value: object, name: str) -> time:
    if not isinstance(value, time) or value.tzinfo is not None:
        raise InputError(f"{name} must be a time of day.")
    if value.second or value.microsecond:
        return value.replace(second=0, microsecond=0)
    return value


def _check_priority(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
        raise InputError(f"{name} must be a whole number from 1 (low) to 5 (high).")
    return value


def _set(obj: object, **fields: object) -> None:
    for key, value in fields.items():
        object.__setattr__(obj, key, value)


@dataclass(frozen=True)
class Subject:
    name: str
    priority: int = 3

    def __post_init__(self) -> None:
        _set(self, name=_text(self.name, "Subject name"), priority=_check_priority(self.priority, "Subject priority"))


@dataclass(frozen=True)
class ClassSession:
    """A class that repeats every week on one weekday. ``cancelled_on`` lists dates it does not happen."""

    subject: str
    weekday: int
    start: time
    end: time
    kind: str = "lecture"
    cancelled_on: tuple[date, ...] = ()
    id: int | None = None

    def __post_init__(self) -> None:
        if isinstance(self.weekday, bool) or not isinstance(self.weekday, int) or not 0 <= self.weekday <= 6:
            raise InputError("Weekday must be 0 (Monday) to 6 (Sunday).")
        start, end = _clean_time(self.start, "Class start"), _clean_time(self.end, "Class end")
        if start >= end:
            raise InputError("A class must end after it starts.")
        if self.kind not in config.CLASS_KINDS:
            raise InputError(f"Class kind must be one of: {', '.join(config.CLASS_KINDS)}.")
        if not all(isinstance(d, date) and not isinstance(d, datetime) for d in self.cancelled_on):
            raise InputError("Cancelled dates must be dates.")
        _set(self, subject=_text(self.subject, "Class subject"), start=start, end=end,
             cancelled_on=tuple(sorted(set(self.cancelled_on))))

    def label(self) -> str:
        return f"{self.subject} ({self.kind})"


@dataclass(frozen=True)
class BlockedTime:
    """A one-off block of time that is not available for study (an appointment, a moved class, travel)."""

    label: str
    day: date
    start: time
    end: time
    id: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.day, date) or isinstance(self.day, datetime):
            raise InputError("Blocked time needs a date.")
        start, end = _clean_time(self.start, "Start"), _clean_time(self.end, "End")
        if start >= end:
            raise InputError("Blocked time must end after it starts.")
        _set(self, label=_text(self.label, "Label"), start=start, end=end)


@dataclass(frozen=True)
class Task:
    """Work with a deadline: an assignment, an exam to prepare for, a project, a reading."""

    title: str
    subject: str
    due: datetime
    hours: float
    kind: str = "assignment"
    priority: int | None = None  # None means: use the subject's priority
    id: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.due, datetime) or self.due.tzinfo is not None:
            raise InputError("Task deadline must be a date and time.")
        if isinstance(self.hours, bool) or not isinstance(self.hours, (int, float)):
            raise InputError("Task hours must be a number.")
        if not 0 < self.hours <= config.MAX_TASK_HOURS:
            raise InputError(f"Task hours must be more than 0 and at most {config.MAX_TASK_HOURS:g}.")
        if self.kind not in config.TASK_KINDS:
            raise InputError(f"Task kind must be one of: {', '.join(config.TASK_KINDS)}.")
        priority = None if self.priority is None else _check_priority(self.priority, "Task priority")
        _set(self, title=_text(self.title, "Task title"), subject=_text(self.subject, "Task subject"),
             due=self.due.replace(second=0, microsecond=0), hours=float(self.hours), priority=priority)


@dataclass(frozen=True)
class Preferences:
    day_start: time = time(*config.DEFAULT_DAY_START)
    day_end: time = time(*config.DEFAULT_DAY_END)
    preferred_start: time = time(*config.DEFAULT_PREFERRED_START)
    preferred_end: time = time(*config.DEFAULT_PREFERRED_END)
    min_session_minutes: int = config.DEFAULT_MIN_SESSION_MINUTES
    max_session_minutes: int = config.DEFAULT_MAX_SESSION_MINUTES
    max_hours_per_day: float = config.DEFAULT_MAX_HOURS_PER_DAY
    max_hours_per_task_per_day: float = config.DEFAULT_MAX_HOURS_PER_TASK_PER_DAY
    study_days: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)
    timezone: str = config.DEFAULT_TIMEZONE

    def __post_init__(self) -> None:
        slot = config.SLOT_MINUTES
        start, end = _clean_time(self.day_start, "Day start"), _clean_time(self.day_end, "Day end")
        pstart = _clean_time(self.preferred_start, "Preferred start")
        pend = _clean_time(self.preferred_end, "Preferred end")
        if start >= end:
            raise InputError("The study day must end after it starts.")
        if minutes_of(start) % slot or minutes_of(end) % slot:
            raise InputError(f"The study day must start and end on a multiple of {slot} minutes.")
        if pstart >= pend:
            raise InputError("Preferred study hours must end after they start.")
        for name, value in (("Minimum session", self.min_session_minutes), ("Maximum session", self.max_session_minutes)):
            if isinstance(value, bool) or not isinstance(value, int) or value < slot or value % slot:
                raise InputError(f"{name} must be a multiple of {slot} minutes (at least {slot}).")
        if self.min_session_minutes > self.max_session_minutes:
            raise InputError("The minimum session cannot be longer than the maximum session.")
        for name, value in (("Hours per day", self.max_hours_per_day),
                            ("Hours per task per day", self.max_hours_per_task_per_day)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not slot / 60 <= value <= 24:
                raise InputError(f"{name} must be between {slot} minutes and 24 hours.")
        days = tuple(sorted(set(self.study_days)))
        if not days or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days):
            raise InputError("Choose at least one study day.")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError, TypeError, OSError) as exc:
            raise InputError(f"'{self.timezone}' is not a known time zone.") from exc
        _set(self, day_start=start, day_end=end, preferred_start=pstart, preferred_end=pend, study_days=days,
             max_hours_per_day=float(self.max_hours_per_day),
             max_hours_per_task_per_day=float(self.max_hours_per_task_per_day))

    @property
    def slots_per_day(self) -> int:
        return (minutes_of(self.day_end) - minutes_of(self.day_start)) // config.SLOT_MINUTES

    @property
    def min_slots(self) -> int:
        return self.min_session_minutes // config.SLOT_MINUTES

    @property
    def max_slots(self) -> int:
        return self.max_session_minutes // config.SLOT_MINUTES

    @property
    def max_day_slots(self) -> int:
        return int(self.max_hours_per_day * 60 // config.SLOT_MINUTES)

    @property
    def max_task_day_slots(self) -> int:
        return int(self.max_hours_per_task_per_day * 60 // config.SLOT_MINUTES)

    def now(self) -> datetime:
        """The current local time in the person's time zone, as a naive datetime."""
        return datetime.now(ZoneInfo(self.timezone)).replace(tzinfo=None, second=0, microsecond=0)
