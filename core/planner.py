"""Glue between the store and the scheduler: build a request from stored data, solve, check, save, and
report what changed. Generating a first timetable and rescheduling after a change are the same operation;
the difference is only that rescheduling has a previous plan to stay close to."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import config
from core.calendar_ops import week_start_of
from core.models import InputError
from core.scheduler import Plan, PlanRequest, SchedulingError, schedule
from core.store import Store
from core.validate import validate_plan


@dataclass(frozen=True)
class PlanResult:
    plan: Plan
    week_start: date
    kept: int  # sessions that are exactly where they were before
    added: int
    removed: int
    marked_missed: int  # earlier sessions whose time passed without being marked done


def build_request(store: Store, week_start: date, now: datetime) -> tuple[PlanRequest, list[int]]:
    """The scheduler's input for the given week, and the ids of the stored sessions this plan will replace."""
    if week_start != week_start_of(week_start):
        raise InputError("A plan week must start on a Monday.")
    week_end = datetime.combine(week_start + timedelta(days=7), datetime.min.time())
    week_sessions = store.sessions(datetime.combine(week_start, datetime.min.time()), week_end)
    done = store.done_minutes_by_task()
    tasks = tuple(store.tasks())
    remaining = {t.id: max(0, round(t.hours * 60) - done.get(t.id, 0)) for t in tasks}
    fixed = tuple((s.start, s.end) for s in week_sessions  # finished, or under way right now: keep that time as it is
                  if s.status == config.STATUS_DONE or (s.status == config.STATUS_PLANNED and s.start < now < s.end))
    replaceable = [s for s in week_sessions if s.status == config.STATUS_PLANNED and s.start >= now]
    previous: set[tuple[int, datetime]] = set()
    for s in replaceable:
        t = s.start
        while t < s.end:
            previous.add((s.task_id, t))
            t += timedelta(minutes=config.SLOT_MINUTES)
    request = PlanRequest(week_start=week_start, tasks=tasks, subjects=tuple(store.subjects()), prefs=store.get_preferences(),
                          now=now, classes=tuple(store.classes()), blocked=tuple(store.blocked()),
                          remaining_minutes=remaining, fixed=fixed, previous=frozenset(previous))
    return request, [s.id for s in replaceable]


def generate_plan(store: Store, week_start: date, now: datetime | None = None) -> PlanResult:
    """(Re)build the timetable for one week and save it. Nothing is saved if anything fails."""
    prefs = store.get_preferences()
    now = now or prefs.now()
    request, replace_ids = build_request(store, week_start, now)
    plan = schedule(request)
    problems = validate_plan(request, plan.sessions)
    if problems:  # would mean a bug in the scheduler: never show or save a timetable that breaks a rule
        raise SchedulingError("The timetable failed its own safety check and was discarded: " + "; ".join(problems[:3]))

    old = {(s.task_id, s.start, s.end) for s in store.sessions() if s.id in set(replace_ids)}
    new = {(s.task_id, s.start, s.end) for s in plan.sessions}
    store.replace_sessions(replace_ids, sorted(new, key=lambda r: (r[1], r[0])))

    week_start_dt = datetime.combine(week_start, datetime.min.time())
    missed = 0
    for s in store.sessions(week_start_dt, request.horizon_end):
        if s.status == config.STATUS_PLANNED and s.end <= now:
            store.set_session_status(s.id, config.STATUS_MISSED)
            missed += 1
    return PlanResult(plan, week_start, kept=len(old & new), added=len(new - old), removed=len(old - new), marked_missed=missed)
