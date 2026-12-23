"""The scheduler is checked three ways: the independent validator on realistic weeks, exact optimality against
brute force on small cases, and targeted behaviour tests (priorities, shortfalls, deadlines, stability)."""

from __future__ import annotations

import itertools
import random
from datetime import date, datetime, time, timedelta

import pytest

import config
from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task
from core.scheduler import (Grid, PlanRequest, StudySession, _coverage_unit, schedule, score_plan,
                            task_quota_slots)
from core.validate import validate_plan
from tests.conftest import NOW, WEEK, realistic_request, subjects


# ------------------------------------------------------------------ quota
def test_quota_is_everything_when_due_inside_the_week():
    start, end = datetime(2026, 12, 21, 8), datetime(2026, 12, 28)
    assert task_quota_slots(360, datetime(2026, 12, 25), start, end) == 12
    assert task_quota_slots(361, datetime(2026, 12, 25), start, end) == 13  # rounds up to a whole slot
    assert task_quota_slots(0, datetime(2026, 12, 25), start, end) == 0


def test_quota_is_a_proportional_share_for_far_deadlines():
    start, end = datetime(2026, 12, 21), datetime(2026, 12, 28)  # one week of a four-week runway
    assert task_quota_slots(2400, datetime(2027, 1, 18), start, end) == 20  # 80 slots * 1/4
    assert task_quota_slots(2401, datetime(2027, 1, 18), start, end) == 21  # exact integer arithmetic, rounded up
    assert task_quota_slots(60, datetime(2027, 1, 18), start, end) == 1  # never more than the whole task


def test_quota_for_a_deadline_that_has_passed_is_the_whole_task():
    assert task_quota_slots(120, datetime(2026, 12, 20), datetime(2026, 12, 21), datetime(2026, 12, 28)) == 4


# ------------------------------------------------------------------ hard rules on a realistic week
def test_realistic_week_is_valid_and_complete(request_):
    plan = schedule(request_)
    assert validate_plan(request_, plan.sessions) == []
    assert plan.status == "optimal" and plan.shortfalls == ()
    for a in plan.allocations:
        assert a.allocated_minutes == a.quota_minutes
    by_id = {a.task_id: a for a in plan.allocations}
    assert by_id[3].quota_minutes < by_id[3].remaining_minutes  # the far-deadline essay only gets this week's share
    assert by_id[1].quota_minutes == by_id[1].remaining_minutes == 360


def test_objective_equals_the_independent_score(request_):
    plan = schedule(request_)
    coverage, secondary = score_plan(request_, plan.sessions)
    assert plan.objective == coverage * _coverage_unit(Grid.of(request_)) + secondary


def test_same_input_gives_the_same_timetable(request_):
    assert schedule(request_).sessions == schedule(request_).sessions


def test_nothing_is_scheduled_in_the_past():
    req = realistic_request(now=datetime(2026, 12, 23, 15, 55))
    plan = schedule(req)
    assert plan.sessions and min(s.start for s in plan.sessions) >= datetime(2026, 12, 23, 16, 0)
    assert validate_plan(req, plan.sessions) == []


def test_cancelled_class_frees_its_time():
    # Due Monday 12:00, so only Monday morning counts. Max 60 minutes in a row, then a 30-minute break.
    one_task = (Task("Big", "Maths", datetime(2026, 12, 21, 12), 3, id=1),)
    prefs = Preferences(min_session_minutes=30, max_session_minutes=60)
    held = (ClassSession("Maths", 0, time(9), time(10)),)
    with_class = schedule(realistic_request(tasks=one_task, prefs=prefs, classes=held))
    # Free: 08:00-09:00 (2 slots) and 10:00-12:00 (4 slots). Best pattern there is XX | XX. X = 5 slots = 150 minutes.
    assert with_class.allocations[0].allocated_minutes == 150
    assert "break" in with_class.allocations[0].reason
    cancelled = (ClassSession("Maths", 0, time(9), time(10), cancelled_on=(WEEK,)),)
    freed = schedule(realistic_request(tasks=one_task, prefs=prefs, classes=cancelled))
    # 08:00-12:00 is 8 slots: XX.XX.XX fits all 6 needed slots.
    assert freed.allocations[0].allocated_minutes == 180 and freed.shortfalls == ()


def test_clashing_classes_are_reported_as_warnings_not_errors():
    classes = (ClassSession("Maths", 0, time(9), time(11)), ClassSession("Physics", 0, time(10), time(12)))
    plan = schedule(realistic_request(classes=classes))
    assert any(w.startswith("Clash:") and "Monday" in w for w in plan.warnings)


def test_a_week_that_has_ended_is_rejected():
    with pytest.raises(InputError, match="already ended"):
        schedule(realistic_request(now=datetime(2026, 12, 28, 0, 0)))


def test_request_validation():
    with pytest.raises(InputError, match="Monday"):
        realistic_request(week_start=date(2026, 12, 22))
    t = Task("X", "Maths", datetime(2026, 12, 25), 2)  # no id
    with pytest.raises(InputError, match="id"):
        realistic_request(tasks=(t,))
    with pytest.raises(InputError, match="unknown subject"):
        realistic_request(tasks=(Task("X", "Latin", datetime(2026, 12, 25), 2, id=1),))
    dup = (Task("X", "Maths", datetime(2026, 12, 25), 2, id=1), Task("Y", "Maths", datetime(2026, 12, 25), 2, id=1))
    with pytest.raises(InputError, match="unique"):
        realistic_request(tasks=dup)


# ------------------------------------------------------------------ behaviour
def mon(h: int, m: int = 0) -> datetime:
    return datetime(2026, 12, 21, h, m)


def test_not_enough_time_is_reported_not_hidden():
    # 10 hours due Monday 12:00 with a class 09:00-11:00: only 08:00-09:00 and 11:00-12:00 are free.
    tasks = (Task("Huge", "Maths", mon(12), 10, id=1),)
    req = realistic_request(tasks=tasks, classes=(ClassSession("Maths", 0, time(9), time(11)),),
                            prefs=Preferences(min_session_minutes=30))
    plan = schedule(req)
    (a,) = plan.allocations
    assert a.available_minutes == 120 and a.allocated_minutes == 120 and a.shortfall_minutes == 480
    assert "Only 2 h of free time" in a.reason and "10 h is needed" in a.reason
    assert validate_plan(req, plan.sessions) == []


def test_higher_priority_wins_when_time_is_short():
    prefs = Preferences(max_hours_per_day=2, study_days=(0,), min_session_minutes=30)  # 2 h on Monday in total
    tasks = (Task("Low", "History", mon(23), 2, priority=4, id=1), Task("High", "Maths", mon(23), 2, priority=5, id=2))
    plan = schedule(realistic_request(tasks=tasks, prefs=prefs, classes=()))
    got = {a.title: a.allocated_minutes for a in plan.allocations}
    assert got == {"Low": 0, "High": 120}
    assert "daily limits" in next(a for a in plan.allocations if a.title == "Low").reason


def test_deadline_already_passed_is_explained():
    tasks = (Task("Late", "Maths", datetime(2026, 12, 21, 7, 0), 1, id=1),)
    plan = schedule(realistic_request(tasks=tasks))
    assert plan.sessions == () and plan.allocations[0].reason == "The deadline has already passed."


def test_work_starts_early_and_in_preferred_hours_when_nothing_forces_otherwise():
    tasks = (Task("Essay", "History", datetime(2026, 12, 25, 18), 2, id=1),)
    plan = schedule(realistic_request(tasks=tasks, classes=()))
    # All of it on Monday (the earliest day) and inside the preferred 16:00-21:00 window.
    assert sum(s.minutes for s in plan.sessions) == 120
    assert all(s.start.date() == WEEK and s.start >= mon(16) and s.end <= mon(21) for s in plan.sessions)


def test_study_days_are_respected():
    prefs = Preferences(study_days=(5, 6))
    req = realistic_request(prefs=prefs)
    plan = schedule(req)
    assert plan.sessions and {s.start.weekday() for s in plan.sessions} <= {5, 6}
    assert validate_plan(req, plan.sessions) == []


def test_a_task_smaller_than_the_minimum_session_still_gets_placed():
    tasks = (Task("Quick", "Maths", datetime(2026, 12, 25, 18), 0.5, id=1),)
    plan = schedule(realistic_request(tasks=tasks, classes=()))
    assert [s.minutes for s in plan.sessions] == [30]


def test_remaining_minutes_override():
    req = realistic_request(remaining_minutes={1: 0, 2: 60})
    plan = schedule(req)
    got = {a.task_id: a.allocated_minutes for a in plan.allocations}
    assert got[1] == 0 and got[2] == 60
    assert validate_plan(req, plan.sessions) == []


def test_no_tasks_gives_an_empty_plan():
    plan = schedule(realistic_request(tasks=()))
    assert plan.sessions == () and plan.allocations == () and plan.status == "optimal"


def test_finished_sessions_count_toward_the_daily_limit_and_the_break_rule():
    tasks = (Task("Work", "Maths", datetime(2026, 12, 25, 18), 6, id=1),)
    prefs = Preferences(max_hours_per_day=6, max_hours_per_task_per_day=6)
    # Six hours already done on Monday 08:00-14:00: the daily limit is used up.
    done_all_day = ((mon(8), mon(14)),)
    plan = schedule(realistic_request(tasks=tasks, classes=(), prefs=prefs, fixed=done_all_day, now=mon(14)))
    assert plan.sessions and all(s.start.weekday() != 0 for s in plan.sessions)
    # Two hours done 08:00-10:00 is already the longest allowed run: new study cannot follow at 10:00.
    done_run = ((mon(8), mon(10)),)
    req = realistic_request(tasks=tasks, classes=(), prefs=Preferences(), fixed=done_run, now=mon(8))
    plan = schedule(req)
    assert min(s.start for s in plan.sessions) >= mon(10, 30)
    assert validate_plan(req, plan.sessions) == []


def test_rescheduling_changes_as_little_as_possible():
    req = realistic_request()
    first = schedule(req)
    previous = frozenset((s.task_id, t) for s in first.sessions
                         for t in (s.start + timedelta(minutes=30 * k) for k in range(s.minutes // 30)))
    victim = next(s for s in first.sessions if s.start.weekday() == 2)
    block = BlockedTime("New appointment", victim.start.date(), victim.start.time(), victim.end.time())
    req2 = realistic_request(blocked=(block,), previous=previous)
    second = schedule(req2)
    assert validate_plan(req2, second.sessions) == []
    new_slots = {(s.task_id, s.start + timedelta(minutes=30 * k)) for s in second.sessions for k in range(s.minutes // 30)}
    lost_to_block = {p for p in previous if victim.start <= p[1] < victim.end}
    untouched = previous - lost_to_block
    assert untouched <= new_slots, "a session that was not affected by the new appointment was moved"
    assert second.allocations == tuple(a for a in second.allocations) and not second.shortfalls


def test_without_the_stability_bonus_the_same_change_may_move_more():
    # The bonus is what keeps unaffected sessions in place; verify it is genuinely doing something by
    # checking the objective counts it.
    req = realistic_request()
    first = schedule(req)
    previous = frozenset((s.task_id, s.start) for s in first.sessions)
    with_prev = realistic_request(previous=previous)
    assert score_plan(with_prev, first.sessions)[1] == score_plan(req, first.sessions)[1] + \
        config.STABILITY_BONUS * len(previous)


# ------------------------------------------------------------------ exact optimality against brute force
def _sessions_from_slots(request: PlanRequest, assignment: dict[datetime, int]) -> list[StudySession]:
    tasks = {t.id: t for t in request.tasks}
    sessions: list[StudySession] = []
    for start in sorted(assignment):
        tid = assignment[start]
        end = start + timedelta(minutes=config.SLOT_MINUTES)
        if sessions and sessions[-1].task_id == tid and sessions[-1].end == start:
            sessions[-1] = StudySession(tid, tasks[tid].title, tasks[tid].subject, sessions[-1].start, end)
        else:
            sessions.append(StudySession(tid, tasks[tid].title, tasks[tid].subject, start, end))
    return sessions


def _tiny_request(rng: random.Random) -> PlanRequest:
    prefs = Preferences(day_start=time(8), day_end=time(11), preferred_start=time(rng.choice([8, 9, 10])),
                        preferred_end=time(11), study_days=(0,),
                        min_session_minutes=30 * rng.choice([1, 2]), max_session_minutes=30 * rng.choice([2, 3, 6]),
                        max_hours_per_day=rng.choice([1, 1.5, 2, 3]), max_hours_per_task_per_day=rng.choice([1, 1.5, 3]))
    if prefs.min_session_minutes > prefs.max_session_minutes:
        prefs = Preferences(**{**prefs.__dict__, "min_session_minutes": prefs.max_session_minutes})
    names = [s.name for s in subjects()]
    tasks = []
    for k in range(rng.choice([2, 3])):
        due = rng.choice([datetime(2026, 12, 21, 9, 30), datetime(2026, 12, 21, 10, 30), datetime(2026, 12, 21, 11),
                          datetime(2026, 12, 21, 23), datetime(2027, 1, 4, 9)])  # last one: beyond the week, so a share
        tasks.append(Task(f"T{k}", rng.choice(names), due, rng.choice([0.5, 1, 1.5, 2, 3]),
                          priority=rng.choice([None, 1, 3, 5]), id=k + 1))
    classes = ()
    if rng.random() < 0.5:
        h = rng.choice([8, 9, 10])
        classes = (ClassSession("Maths", 0, time(h), time(h + 1)),)
    fixed = ()
    if rng.random() < 0.3:
        fixed = ((datetime(2026, 12, 21, 10), datetime(2026, 12, 21, 10, 30)),)
    now = rng.choice([datetime(2026, 12, 21, 7), datetime(2026, 12, 21, 8, 30)])
    prev = frozenset()
    if rng.random() < 0.5:
        prev = frozenset((rng.randint(1, len(tasks)), datetime(2026, 12, 21, 8) + timedelta(minutes=30 * rng.randint(0, 5)))
                         for _ in range(3))
    return PlanRequest(week_start=WEEK, tasks=tuple(tasks), subjects=subjects(), prefs=prefs, now=now,
                       classes=classes, fixed=fixed, previous=prev)


def _brute_force_best(request: PlanRequest) -> tuple[int, int]:
    slot_starts = [datetime(2026, 12, 21, 8) + timedelta(minutes=30 * k) for k in range(6)]
    ids = [None] + [t.id for t in request.tasks]
    best = (0, 0)
    for combo in itertools.product(ids, repeat=len(slot_starts)):
        assignment = {s: tid for s, tid in zip(slot_starts, combo) if tid is not None}
        sessions = _sessions_from_slots(request, assignment)
        if validate_plan(request, sessions):
            continue
        best = max(best, score_plan(request, sessions))
    return best


@pytest.mark.parametrize("seed", range(60))
def test_solver_is_exactly_optimal_on_small_cases(seed):
    request = _tiny_request(random.Random(seed))
    plan = schedule(request)
    assert plan.status == "optimal"
    assert validate_plan(request, plan.sessions) == []
    assert score_plan(request, plan.sessions) == _brute_force_best(request), f"seed {seed} is not optimal"


# ------------------------------------------------------------------ larger random weeks are always valid
def _random_week(rng: random.Random) -> PlanRequest:
    names = [s.name for s in subjects()]
    prefs = Preferences(min_session_minutes=30 * rng.choice([1, 2, 3]), max_session_minutes=30 * rng.choice([4, 5, 6]),
                        max_hours_per_day=rng.choice([3, 5, 8]), max_hours_per_task_per_day=rng.choice([1, 2, 4]),
                        study_days=tuple(sorted(rng.sample(range(7), rng.randint(3, 7)))))
    classes = tuple(ClassSession(rng.choice(names), rng.randint(0, 6), time(h), time(h + rng.choice([1, 2])))
                    for h in (rng.randint(8, 18) for _ in range(rng.randint(0, 9))))
    tasks = tuple(Task(f"Task {k}", rng.choice(names), datetime(2026, 12, 21) + timedelta(hours=rng.randint(10, 24 * 20)),
                       rng.choice([0.5, 1, 2, 4, 8]), priority=rng.choice([None, 1, 2, 4, 5]), id=k + 1)
                  for k in range(rng.randint(1, 9)))
    now = datetime(2026, 12, 21) + timedelta(hours=rng.choice([0, 8, 30, 50]), minutes=rng.choice([0, 17, 45]))
    return PlanRequest(week_start=WEEK, tasks=tasks, subjects=subjects(), prefs=prefs, now=now, classes=classes)


@pytest.mark.parametrize("seed", range(40))
def test_random_weeks_always_produce_valid_timetables(seed, monkeypatch):
    monkeypatch.setattr(config, "SOLVER_SECONDS", 5.0)
    request = _random_week(random.Random(1000 + seed))
    plan = schedule(request)
    assert validate_plan(request, plan.sessions) == []
    for a in plan.allocations:
        assert 0 <= a.allocated_minutes <= a.quota_minutes
        assert (a.reason == "") == (a.shortfall_minutes == 0)


def test_the_validator_catches_each_kind_of_broken_plan():
    req = realistic_request()
    good = list(schedule(req).sessions)
    s = good[0]
    def swap(new: StudySession) -> list[str]:
        return validate_plan(req, [new] + good[1:])
    clone = lambda **kw: StudySession(**{**s.__dict__, **kw})  # noqa: E731
    assert swap(clone(start=datetime(2026, 12, 21, 9), end=datetime(2026, 12, 21, 10)))  # over Maths class
    assert swap(clone(start=datetime(2026, 12, 21, 6), end=datetime(2026, 12, 21, 8)))  # before the study day and "now"
    assert swap(clone(task_id=99))  # unknown task
    assert swap(clone(start=s.start + timedelta(minutes=10), end=s.end + timedelta(minutes=10)))  # off the grid
    assert swap(clone(end=s.start + timedelta(minutes=300)))  # no break
    assert validate_plan(req, good + [good[0]])  # duplicate overlaps itself and exceeds the quota
    late = StudySession(6, "Read ch5", "Physics", datetime(2026, 12, 25, 10), datetime(2026, 12, 25, 11))  # after its deadline
    assert validate_plan(req, [late])
