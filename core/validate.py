"""An independent checker for finished timetables.

It re-derives every rule from the plain datetimes of the sessions and never looks at the solver's
slot variables. If the model had a bug (a missing or wrong constraint), this check is what catches it.
It is used by the tests and the app runs it on every plan it generates before showing it.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

import config
from core.calendar_ops import occupied_intervals
from core.models import WEEKDAYS
from core.scheduler import SLOT, PlanRequest, StudySession, task_quota_slots


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Join intervals that overlap or touch."""
    merged: list[tuple[datetime, datetime]] = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def validate_plan(request: PlanRequest, sessions: tuple[StudySession, ...] | list[StudySession]) -> list[str]:
    """Return every rule the sessions break (an empty list means the timetable is valid)."""
    problems: list[str] = []
    prefs = request.prefs
    tasks = {t.id: t for t in request.tasks}
    week_end = request.horizon_end
    taken = [(o.start, o.end) for o in occupied_intervals(request.classes, request.blocked, request.week_start)]
    taken += list(request.fixed)

    def where(s: StudySession) -> str:
        return f"'{s.task_title}' {s.start:%a %d %b %H:%M}-{s.end:%H:%M}"

    ordered = sorted(sessions, key=lambda s: (s.start, s.end))
    for s in ordered:
        task = tasks.get(s.task_id)
        if task is None:
            problems.append(f"{where(s)}: unknown task.")
            continue
        day_open = datetime.combine(s.start.date(), prefs.day_start)
        day_close = datetime.combine(s.start.date(), prefs.day_end)
        if s.end <= s.start or (s.end - s.start) % SLOT:
            problems.append(f"{where(s)}: length is not a whole number of {config.SLOT_MINUTES}-minute slots.")
        if (s.start - day_open) % SLOT:
            problems.append(f"{where(s)}: does not start on the slot grid.")
        if s.start < day_open or s.end > day_close:
            problems.append(f"{where(s)}: outside the study day.")
        if not request.week_start <= s.start.date() < week_end.date():
            problems.append(f"{where(s)}: outside the planned week.")
        if s.start.weekday() not in prefs.study_days:
            problems.append(f"{where(s)}: on a {WEEKDAYS[s.start.weekday()]}, which is not a study day.")
        if s.start < request.now:
            problems.append(f"{where(s)}: starts in the past.")
        if s.end > task.due:
            problems.append(f"{where(s)}: ends after the deadline ({task.due:%a %d %b %H:%M}).")
        if any(a < s.end and s.start < b for a, b in taken):
            problems.append(f"{where(s)}: overlaps a class, blocked time or finished session.")
    for first, second in zip(ordered, ordered[1:]):
        if second.start < first.end:
            problems.append(f"{where(first)} overlaps {where(second)}.")

    per_task: dict[int, list[StudySession]] = defaultdict(list)
    for s in ordered:
        per_task[s.task_id].append(s)
    for tid, mine in per_task.items():
        task = tasks.get(tid)
        if task is None:
            continue
        quota = task_quota_slots(request.remaining_of(task), task.due, request.plan_start, request.horizon_end)
        slots = sum(int((s.end - s.start) / SLOT) for s in mine)
        if slots > quota:
            problems.append(f"'{task.title}': {slots} slots placed but its quota is {quota}.")
        by_day: dict = defaultdict(int)
        for s in mine:
            by_day[s.start.date()] += int((s.end - s.start) / SLOT)
        for day, n in by_day.items():
            if n > prefs.max_task_day_slots:
                problems.append(f"'{task.title}': {n * config.SLOT_MINUTES / 60:g} h on {day:%a %d %b}, over the per-task daily limit.")
        min_len = min(prefs.min_slots, quota)
        for a, b in _merge([(s.start, s.end) for s in mine]):
            if (b - a) < min_len * SLOT:
                problems.append(f"'{task.title}': a {int((b - a).total_seconds() // 60)}-minute block on {a:%a %d %b %H:%M} "
                                f"is shorter than the minimum session.")

    day_slots: dict = defaultdict(int)
    for s in ordered:
        day_slots[s.start.date()] += int((s.end - s.start) / SLOT)
    for a, b in request.fixed:
        day_slots[a.date()] += int((b - a) / SLOT)
    for day, n in day_slots.items():
        if n > prefs.max_day_slots:
            problems.append(f"{n * config.SLOT_MINUTES / 60:g} h of study on {day:%a %d %b}, over the daily limit.")

    new_spans = [(s.start, s.end) for s in ordered]
    for a, b in _merge(new_spans + list(request.fixed)):
        if (b - a) > prefs.max_slots * SLOT and any(a <= s < b for s, _ in new_spans):
            problems.append(f"{int((b - a).total_seconds() // 60)} minutes of study in a row from {a:%a %d %b %H:%M}, "
                            f"with no break (limit {prefs.max_session_minutes}).")
    return problems
