"""Progress numbers: planned vs completed study time, and where each task stands. Pure reads of the store."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import config
from core.store import Store


@dataclass(frozen=True)
class SubjectProgress:
    subject: str
    planned_minutes: int  # every session that week, whatever its state
    elapsed_minutes: int  # sessions whose time has passed, or that were done early
    done_minutes: int
    missed_minutes: int

    @property
    def completion(self) -> float | None:
        """Done as a share of what should be finished by now; None before anything was due."""
        return self.done_minutes / self.elapsed_minutes if self.elapsed_minutes else None


@dataclass(frozen=True)
class TaskProgress:
    task_id: int
    title: str
    subject: str
    due: datetime
    total_minutes: int
    done_minutes: int
    status: str  # "Done", "Overdue", "Due within 48 h", "Open"

    @property
    def remaining_minutes(self) -> int:
        return max(0, self.total_minutes - self.done_minutes)


def _week_bounds(week_start: date) -> tuple[datetime, datetime]:
    return (datetime.combine(week_start, datetime.min.time()),
            datetime.combine(week_start + timedelta(days=7), datetime.min.time()))


def week_progress(store: Store, week_start: date, now: datetime) -> list[SubjectProgress]:
    tasks = {t.id: t for t in store.tasks()}
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    lo, hi = _week_bounds(week_start)
    for s in store.sessions(lo, hi):
        subject = tasks[s.task_id].subject
        row = totals[subject]
        row[0] += s.minutes
        if s.status == config.STATUS_DONE:
            row[1] += s.minutes
            row[2] += s.minutes
        elif s.end <= now:
            row[1] += s.minutes
            row[3] += s.minutes  # time passed and it was not marked done
    return [SubjectProgress(name, *vals) for name, vals in sorted(totals.items())]


def daily_minutes(store: Store, week_start: date) -> list[tuple[date, int, int]]:
    """(day, planned minutes, done minutes) for each of the seven days."""
    lo, hi = _week_bounds(week_start)
    planned: dict[date, int] = defaultdict(int)
    done: dict[date, int] = defaultdict(int)
    for s in store.sessions(lo, hi):
        planned[s.start.date()] += s.minutes
        if s.status == config.STATUS_DONE:
            done[s.start.date()] += s.minutes
    days = [week_start + timedelta(days=i) for i in range(7)]
    return [(d, planned[d], done[d]) for d in days]


def task_progress(store: Store, now: datetime) -> list[TaskProgress]:
    done = store.done_minutes_by_task()
    out = []
    for t in store.tasks():
        total, got = round(t.hours * 60), done.get(t.id, 0)
        if got >= total:
            status = "Done"
        elif t.due <= now:
            status = "Overdue"
        elif t.due - now <= timedelta(hours=48):
            status = "Due within 48 h"
        else:
            status = "Open"
        out.append(TaskProgress(t.id, t.title, t.subject, t.due, total, got, status))
    return out
