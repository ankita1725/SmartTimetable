"""The scheduling engine: a constraint-optimisation model solved with Google OR-Tools CP-SAT.

The week is cut into slots of ``config.SLOT_MINUTES``. For every task and every slot where that task
could be studied there is a yes/no variable. Hard rules (the solver may never break them):

* at most one task per slot; no study over a class, a blocked time or an already-done session;
* study only inside the person's day window, on their study days, and not before "now";
* a task is only studied before its deadline;
* a study block of one task is at least the minimum session length (or the task's whole quota if smaller);
* no more than the maximum session length of study in a row: a free slot is forced as a break;
* daily limits: total study per day and study per task per day;
* a task never gets more than its quota of slots.

The goal is lexicographic, in this order: (1) place as much priority-weighted study as possible,
then (2) prefer the person's preferred hours, work earlier rather than at the deadline, and
(3) when re-planning, keep sessions where they already were. Because (1) strictly outranks (2) and
(3), tie-breakers can never cost a study slot.

If there is not enough free time, nothing fails: the result lists exactly how much of each task could
not be placed and why.
"""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

from ortools.sat.python import cp_model

import config
from core.calendar_ops import Occupied, find_clashes, occupied_intervals
from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task, minutes_of

Interval = tuple[datetime, datetime]
SLOT = timedelta(minutes=config.SLOT_MINUTES)


class SchedulingError(RuntimeError):
    """The solver could not produce any timetable (for example it ran out of time without a solution)."""


# ------------------------------------------------------------------------------------------------
# Request and result types
# ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PlanRequest:
    week_start: date
    tasks: tuple[Task, ...]
    subjects: tuple[Subject, ...]
    prefs: Preferences
    now: datetime
    classes: tuple[ClassSession, ...] = ()
    blocked: tuple[BlockedTime, ...] = ()
    remaining_minutes: dict[int, int] = field(default_factory=dict)  # task id -> minutes still to schedule (default: all)
    fixed: tuple[Interval, ...] = ()  # study already done or under way: occupies time and counts toward daily limits
    previous: frozenset[tuple[int, datetime]] = frozenset()  # (task id, slot start) of the plan being replaced

    def __post_init__(self) -> None:
        if self.week_start.weekday() != 0:
            raise InputError("A plan week must start on a Monday.")
        ids = [t.id for t in self.tasks]
        if any(i is None for i in ids):
            raise InputError("Every task needs an id before it can be scheduled.")
        if len(set(ids)) != len(ids):
            raise InputError("Task ids must be unique.")
        names = {s.name for s in self.subjects}
        for t in self.tasks:
            if t.subject not in names:
                raise InputError(f"Task '{t.title}' belongs to the unknown subject '{t.subject}'.")
        for tid, minutes in self.remaining_minutes.items():
            if tid not in set(ids) or minutes < 0:
                raise InputError("remaining_minutes must refer to known tasks and be zero or more.")

    @property
    def horizon_end(self) -> datetime:
        return datetime.combine(self.week_start + timedelta(days=7), datetime.min.time())

    @property
    def plan_start(self) -> datetime:
        return max(self.now, datetime.combine(self.week_start, datetime.min.time()))

    def priority_of(self, task: Task) -> int:
        if task.priority is not None:
            return task.priority
        return next(s.priority for s in self.subjects if s.name == task.subject)

    def remaining_of(self, task: Task) -> int:
        return self.remaining_minutes.get(task.id, round(task.hours * 60))  # type: ignore[arg-type]


@dataclass(frozen=True)
class StudySession:
    task_id: int
    task_title: str
    subject: str
    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass(frozen=True)
class TaskAllocation:
    task_id: int
    title: str
    subject: str
    due: datetime
    remaining_minutes: int  # still to do before this plan
    quota_minutes: int  # what this week's plan is asked to place (less than remaining for far deadlines)
    allocated_minutes: int
    available_minutes: int  # free time that exists before the deadline, ignoring other tasks and limits
    reason: str  # empty when fully placed

    @property
    def shortfall_minutes(self) -> int:
        return self.quota_minutes - self.allocated_minutes


@dataclass(frozen=True)
class Plan:
    sessions: tuple[StudySession, ...]
    allocations: tuple[TaskAllocation, ...]
    status: str  # "optimal" or "feasible" (best found when the time limit was reached)
    objective: int
    solve_seconds: float
    warnings: tuple[str, ...] = ()

    @property
    def shortfalls(self) -> tuple[TaskAllocation, ...]:
        return tuple(a for a in self.allocations if a.shortfall_minutes > 0)


# ------------------------------------------------------------------------------------------------
# Shared helpers (the independent validator uses these same definitions on purpose: they are the spec)
# ------------------------------------------------------------------------------------------------
def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def task_quota_slots(remaining_minutes: int, due: datetime, plan_start: datetime, horizon_end: datetime) -> int:
    """How many slots of a task this week's plan must place.

    A task due inside the week must be fully placed. A task due later is spread evenly over the time
    until its deadline, so this week carries a proportional share (rounded up) instead of all of it.
    """
    if remaining_minutes <= 0:
        return 0
    need = ceil_div(remaining_minutes, config.SLOT_MINUTES)
    if due <= horizon_end:
        return need
    week_seconds = int((horizon_end - plan_start).total_seconds())
    total_seconds = int((due - plan_start).total_seconds())
    return min(need, ceil_div(need * week_seconds, total_seconds))


@dataclass(frozen=True)
class Grid:
    week_start: date
    day_start_minutes: int
    slots_per_day: int

    @classmethod
    def of(cls, request: PlanRequest) -> "Grid":
        return cls(request.week_start, minutes_of(request.prefs.day_start), request.prefs.slots_per_day)

    @property
    def size(self) -> int:
        return 7 * self.slots_per_day

    def start(self, i: int) -> datetime:
        day, k = divmod(i, self.slots_per_day)
        base = datetime.combine(self.week_start + timedelta(days=day), datetime.min.time())
        return base + timedelta(minutes=self.day_start_minutes + k * config.SLOT_MINUTES)

    def end(self, i: int) -> datetime:
        return self.start(i) + SLOT

    def day(self, i: int) -> int:
        return i // self.slots_per_day


def _in_preferred(start: datetime, prefs: Preferences) -> bool:
    first = start.hour * 60 + start.minute  # a slot never crosses midnight: the day window ends by 23:30
    return minutes_of(prefs.preferred_start) <= first and first + config.SLOT_MINUTES <= minutes_of(prefs.preferred_end)


def _earliness(start: datetime, due: datetime, request: PlanRequest) -> int:
    """EARLINESS_BONUS_MAX on the first day of the window, falling in equal steps to just above 0 on the last day
    (the deadline's day, or the end of the week). It is per day on purpose: a finer, per-slot version looks tidier
    but makes the optimality proof many times slower for no benefit to the student."""
    window_end = min(due, request.horizon_end)
    first = request.plan_start.date()
    days = (window_end - timedelta(seconds=1)).date() - first
    n = max(days.days + 1, 1)
    offset = min(max((start.date() - first).days, 0), n - 1)
    return config.EARLINESS_BONUS_MAX * (n - offset) // n


def _secondary(task: Task, start: datetime, request: PlanRequest) -> int:
    value = _earliness(start, task.due, request)
    if _in_preferred(start, request.prefs):
        value += config.PREFERRED_HOURS_BONUS
    if (task.id, start) in request.previous:
        value += config.STABILITY_BONUS
    return value


def _max_secondary() -> int:
    return config.PREFERRED_HOURS_BONUS + config.EARLINESS_BONUS_MAX + config.STABILITY_BONUS


def _coverage_unit(grid: Grid) -> int:
    """Value of one priority point of coverage: larger than the most that all tie-breakers together could ever add."""
    return grid.size * _max_secondary() + 1


def score_plan(request: PlanRequest, sessions: Iterable[StudySession]) -> tuple[int, int]:
    """(priority-weighted slots placed, tie-breaker total) for a set of sessions. Compared lexicographically."""
    tasks = {t.id: t for t in request.tasks}
    coverage = secondary = 0
    for s in sessions:
        task = tasks[s.task_id]
        t = s.start
        while t < s.end:
            coverage += request.priority_of(task)
            secondary += _secondary(task, t, request)
            t += SLOT
    return coverage, secondary


# ------------------------------------------------------------------------------------------------
# The solver
# ------------------------------------------------------------------------------------------------
def _free_slots(request: PlanRequest, grid: Grid, occupied: list[Occupied]) -> list[bool]:
    prefs = request.prefs
    blocked_spans: list[Interval] = [(o.start, o.end) for o in occupied] + list(request.fixed)
    free = []
    for i in range(grid.size):
        s, e = grid.start(i), grid.end(i)
        ok = grid.day(i) in prefs.study_days and s >= request.now and not any(a < e and s < b for a, b in blocked_spans)
        free.append(ok)
    return free


def schedule(request: PlanRequest) -> Plan:
    """Build the best timetable for the week. Raises :class:`InputError` for unusable input."""
    began = _time.perf_counter()
    prefs, grid = request.prefs, Grid.of(request)
    if request.now >= request.horizon_end:
        raise InputError("That week has already ended. Choose the current week or a later one.")

    occupied = occupied_intervals(request.classes, request.blocked, request.week_start)
    warnings = [f"Clash: {c.describe()}" for c in find_clashes(occupied)]
    free = _free_slots(request, grid, occupied)
    fixed_slot = [any(a < grid.end(i) and grid.start(i) < b for a, b in request.fixed) for i in range(grid.size)]

    quotas: dict[int, int] = {}
    allowed: dict[int, list[int]] = {}
    for t in request.tasks:
        remaining = request.remaining_of(t)
        quotas[t.id] = task_quota_slots(remaining, t.due, request.plan_start, request.horizon_end)  # type: ignore[index]
        allowed[t.id] = [i for i in range(grid.size) if free[i] and grid.end(i) <= t.due]  # type: ignore[index]

    model = cp_model.CpModel()
    x: dict[tuple[int, int], cp_model.IntVar] = {}
    for t in request.tasks:
        if quotas[t.id] == 0:  # type: ignore[index]
            continue
        for i in allowed[t.id]:  # type: ignore[index]
            x[(t.id, i)] = model.NewBoolVar(f"x_{t.id}_{i}")  # type: ignore[arg-type]
    active = [t for t in request.tasks if quotas[t.id] > 0]  # type: ignore[index]

    # at most one task per slot
    for i in range(grid.size):
        here = [x[(t.id, i)] for t in active if (t.id, i) in x]  # type: ignore[arg-type]
        if len(here) > 1:
            model.AddAtMostOne(here)

    spd = grid.slots_per_day
    for t in active:
        tid = t.id
        mine = {i: x[(tid, i)] for i in allowed[tid] if (tid, i) in x}  # type: ignore[index]
        model.Add(sum(mine.values()) <= quotas[tid])  # type: ignore[index]
        for day in range(7):  # per task per day
            todays = [v for i, v in mine.items() if grid.day(i) == day]
            if len(todays) > prefs.max_task_day_slots:
                model.Add(sum(todays) <= prefs.max_task_day_slots)
        # minimum block length
        min_len = min(prefs.min_slots, quotas[tid])  # type: ignore[index]
        if min_len > 1:
            for i, var in mine.items():
                prev = mine.get(i - 1) if i % spd != 0 else None
                started = var - prev if prev is not None else var  # 1 exactly when a block starts here
                for k in range(1, min_len):
                    j = i + k
                    if j // spd != i // spd or j not in mine:
                        model.Add(var <= prev) if prev is not None else model.Add(var == 0)
                        break
                    model.Add(mine[j] >= started)

    for day in range(7):  # total study per day, counting study already done that day
        todays = [v for (tid, i), v in x.items() if grid.day(i) == day]
        already = sum(fixed_slot[day * spd:(day + 1) * spd])
        cap = max(0, prefs.max_day_slots - already)
        if len(todays) > cap:
            model.Add(sum(todays) <= cap)

    window = prefs.max_slots + 1  # no `window` consecutive study slots: forces a break
    if window <= spd:
        for day in range(7):
            for a in range(day * spd, (day + 1) * spd - window + 1):
                span = range(a, a + window)
                variables = [x[(t.id, i)] for i in span for t in active if (t.id, i) in x]  # type: ignore[arg-type]
                if variables:
                    done = sum(1 for i in span if fixed_slot[i])
                    model.Add(sum(variables) <= max(0, prefs.max_slots - done))

    by_id = {t.id: t for t in active}
    coverage = sum(var * request.priority_of(by_id[tid]) for (tid, i), var in x.items())
    tie_breakers = sum(var * _secondary(by_id[tid], grid.start(i), request) for (tid, i), var in x.items())

    # Two solves, in order of importance. Solving the combined objective in one go is correct but far slower to
    # *prove* optimal, because the tie-breakers add thousands of near-equal alternatives.
    #   1. place as much priority-weighted study as possible;
    #   2. keep that amount of study and choose the best arrangement (preferred hours, early, stable).
    solver = cp_model.CpSolver()
    solver.parameters.random_seed = config.SOLVER_SEED
    solver.parameters.num_workers = config.SOLVER_WORKERS
    deadline = _time.perf_counter() + config.SOLVER_SECONDS
    solver.parameters.max_time_in_seconds = config.SOLVER_SECONDS / 2
    model.Maximize(coverage)
    status1 = solver.Solve(model)
    if status1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise SchedulingError("The solver did not find a timetable in the time allowed. Try fewer tasks or a longer time limit.")
    model.Add(coverage >= int(round(solver.ObjectiveValue())))
    for var in x.values():
        model.AddHint(var, solver.Value(var))
    model.Maximize(tie_breakers)
    solver.parameters.max_time_in_seconds = max(0.5, deadline - _time.perf_counter())
    status2 = solver.Solve(model)
    if status2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise SchedulingError("The solver did not find a timetable in the time allowed. Try fewer tasks or a longer time limit.")
    proven = status1 == cp_model.OPTIMAL and status2 == cp_model.OPTIMAL

    chosen: dict[int, list[int]] = {t.id: [] for t in request.tasks}  # type: ignore[misc]
    for (tid, i), var in x.items():
        if solver.Value(var):
            chosen[tid].append(i)
    sessions = _to_sessions(request, grid, chosen)
    allocations = _allocations(request, grid, quotas, allowed, chosen)
    if not proven:
        if status1 == cp_model.OPTIMAL:
            warnings.append("All the study that can be placed was placed (proven). The solver stopped at its time limit "
                            "while fine-tuning preferred hours and order, so those may not be perfect.")
        else:
            warnings.append("The solver stopped at its time limit; this timetable is good but not proven the best possible.")
    c, t = score_plan(request, sessions)
    return Plan(sessions=sessions, allocations=allocations, status="optimal" if proven else "feasible",
                objective=c * _coverage_unit(grid) + t, solve_seconds=_time.perf_counter() - began,
                warnings=tuple(warnings))


def _to_sessions(request: PlanRequest, grid: Grid, chosen: dict[int, list[int]]) -> tuple[StudySession, ...]:
    tasks = {t.id: t for t in request.tasks}
    sessions: list[StudySession] = []
    for tid, slots in chosen.items():
        slots.sort()
        run_start = prev = None
        for i in slots + [None]:  # type: ignore[list-item]
            if run_start is not None and (i is None or i != prev + 1 or grid.day(i) != grid.day(prev)):
                task = tasks[tid]
                sessions.append(StudySession(tid, task.title, task.subject, grid.start(run_start), grid.end(prev)))
                run_start = None
            if i is not None and run_start is None:
                run_start = i
            prev = i
    return tuple(sorted(sessions, key=lambda s: (s.start, s.task_id)))


def _allocations(request: PlanRequest, grid: Grid, quotas: dict[int, int], allowed: dict[int, list[int]],
                 chosen: dict[int, list[int]]) -> tuple[TaskAllocation, ...]:
    out = []
    for t in request.tasks:
        quota, got = quotas[t.id], len(chosen[t.id])  # type: ignore[index]
        available = len(allowed[t.id])  # type: ignore[index]
        reason = ""
        if got < quota:
            if t.due <= request.plan_start:
                reason = "The deadline has already passed."
            elif available == 0:
                reason = "There is no free time before the deadline."
            elif available < quota:
                reason = (f"Only {available * config.SLOT_MINUTES / 60:g} h of free time exists before the deadline, "
                          f"but {quota * config.SLOT_MINUTES / 60:g} h is needed.")
            else:
                reason = ("Free time exists, but other tasks, the daily limits or the break and minimum-session "
                          "rules used it.")
        out.append(TaskAllocation(t.id, t.title, t.subject, t.due, request.remaining_of(t),  # type: ignore[arg-type]
                                  quota * config.SLOT_MINUTES, got * config.SLOT_MINUTES,
                                  available * config.SLOT_MINUTES, reason))
    return tuple(out)
