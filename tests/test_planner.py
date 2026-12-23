from datetime import date, datetime, time, timedelta

import pytest

import config
from core.analytics import daily_minutes, task_progress, week_progress
from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task
from core.planner import build_request, generate_plan
from core.sample import load_sample
from core.scheduler import SchedulingError, schedule
from core.store import Store
from core.validate import validate_plan

WEEK = date(2026, 12, 21)
NOW = datetime(2026, 12, 21, 8, 0)


@pytest.fixture()
def store():
    s = Store()
    load_sample(s, WEEK)
    yield s
    s.close()


def test_generate_saves_a_valid_plan(store):
    result = generate_plan(store, WEEK, NOW)
    assert result.added == len(result.plan.sessions) > 0 and result.kept == 0 and result.removed == 0
    saved = store.sessions()
    assert [(s.task_id, s.start, s.end) for s in saved] == sorted((s.task_id, s.start, s.end) for s in result.plan.sessions) \
        or len(saved) == len(result.plan.sessions)
    assert all(s.status == "planned" for s in saved)
    request, _ = build_request(store, WEEK, NOW)
    assert validate_plan(request, result.plan.sessions) == []


def test_regenerating_without_changes_keeps_everything(store):
    generate_plan(store, WEEK, NOW)
    again = generate_plan(store, WEEK, NOW)
    assert again.added == 0 and again.removed == 0 and again.kept == len(again.plan.sessions)


def test_a_new_appointment_moves_only_the_affected_sessions(store):
    first = generate_plan(store, WEEK, NOW)
    victim = first.plan.sessions[len(first.plan.sessions) // 2]
    store.add_blocked(BlockedTime("Surprise meeting", victim.start.date(), victim.start.time(), victim.end.time()))
    second = generate_plan(store, WEEK, NOW)
    assert second.kept >= len(first.plan.sessions) - 3  # a handful of sessions move at most
    assert second.removed >= 1 and second.added >= 1  # a session can come back split in two, so counts may differ
    assert not any(s.start < victim.end and victim.start < s.end for s in second.plan.sessions)
    assert len(store.sessions()) == len(second.plan.sessions)


def test_completed_work_is_kept_and_reduces_what_is_left(store):
    first = generate_plan(store, WEEK, NOW)
    target = first.plan.sessions[0]
    row = next(s for s in store.sessions() if (s.task_id, s.start) == (target.task_id, target.start))
    store.set_session_status(row.id, config.STATUS_DONE)
    second = generate_plan(store, WEEK, NOW)
    alloc = next(a for a in second.plan.allocations if a.task_id == target.task_id)
    assert alloc.remaining_minutes == round(next(t for t in store.tasks() if t.id == target.task_id).hours * 60) - row.minutes
    assert any(s.id == row.id and s.status == "done" for s in store.sessions())  # untouched
    assert not any(s.task_id == target.task_id and s.start < target.end and target.start < s.end
                   for s in second.plan.sessions)  # nothing is planned on top of finished work


def test_sessions_whose_time_passed_unmarked_become_missed_and_are_rescheduled(store):
    first = generate_plan(store, WEEK, NOW)
    wednesday_noon = datetime(2026, 12, 23, 12, 0)
    past = [s for s in store.sessions() if s.end <= wednesday_noon]
    assert past
    result = generate_plan(store, WEEK, wednesday_noon)
    assert result.marked_missed == len(past)
    assert all(s.status == "missed" for s in store.sessions() if s.end <= wednesday_noon)
    assert all(s.start >= wednesday_noon for s in result.plan.sessions)
    total_task = {a.task_id: a for a in result.plan.allocations}
    assert any(a.remaining_minutes == round(t.hours * 60) for t in store.tasks() for a in [total_task[t.id]])  # missed work not counted done


def test_a_session_under_way_is_not_moved(store):
    first = generate_plan(store, WEEK, NOW)
    long_one = next(s for s in first.plan.sessions if s.minutes >= 60)
    mid = long_one.start + timedelta(minutes=35)
    generate_plan(store, WEEK, mid)
    same = [s for s in store.sessions() if (s.task_id, s.start, s.end) == (long_one.task_id, long_one.start, long_one.end)]
    assert len(same) == 1 and same[0].status == "planned"


def test_other_weeks_are_left_alone(store):
    generate_plan(store, WEEK, NOW)
    before = [s for s in store.sessions()]
    generate_plan(store, WEEK + timedelta(days=7), NOW)
    after_week1 = [s for s in store.sessions(datetime.combine(WEEK, time.min), datetime.combine(WEEK + timedelta(days=7), time.min))]
    assert [(s.id, s.start) for s in after_week1] == [(s.id, s.start) for s in before]
    assert any(s.start.date() >= WEEK + timedelta(days=7) for s in store.sessions())


def test_a_failed_run_saves_nothing(store, monkeypatch):
    generate_plan(store, WEEK, NOW)
    before = store.export_dict()
    import core.planner as planner

    def boom(_request):
        raise SchedulingError("no solution")

    monkeypatch.setattr(planner, "schedule", boom)
    with pytest.raises(SchedulingError):
        generate_plan(store, WEEK, NOW)
    assert store.export_dict() == before
    with pytest.raises(InputError):
        generate_plan(store, WEEK + timedelta(days=1), NOW)  # not a Monday


def test_a_plan_that_breaks_a_rule_is_discarded(store, monkeypatch):
    import core.planner as planner
    real = schedule

    def corrupted(request):
        plan = real(request)
        s = plan.sessions[0]
        from dataclasses import replace
        return replace(plan, sessions=(replace(s, end=s.end + timedelta(hours=8)),) + plan.sessions[1:])

    monkeypatch.setattr(planner, "schedule", corrupted)
    with pytest.raises(SchedulingError, match="safety check"):
        generate_plan(store, WEEK, NOW)
    assert store.sessions() == []


# ------------------------------------------------------------------ analytics
def test_progress_numbers(store):
    generate_plan(store, WEEK, NOW)
    sessions = store.sessions()
    tasks = {t.id: t for t in store.tasks()}
    thursday = datetime(2026, 12, 24, 0, 0)
    elapsed = [s for s in sessions if s.end <= thursday]
    done_some = elapsed[: len(elapsed) // 2]
    for s in done_some:
        store.set_session_status(s.id, config.STATUS_DONE)
    rows = {r.subject: r for r in week_progress(store, WEEK, thursday)}
    assert sum(r.planned_minutes for r in rows.values()) == sum(s.minutes for s in sessions)
    assert sum(r.done_minutes for r in rows.values()) == sum(s.minutes for s in done_some)
    assert sum(r.elapsed_minutes for r in rows.values()) == sum(s.minutes for s in elapsed)
    assert sum(r.missed_minutes for r in rows.values()) == sum(s.minutes for s in elapsed if s not in done_some)
    for r in rows.values():
        assert r.completion is None or 0 <= r.completion <= 1
    per_day = daily_minutes(store, WEEK)
    assert len(per_day) == 7 and sum(p for _, p, _ in per_day) == sum(s.minutes for s in sessions)
    assert sum(d for _, _, d in per_day) == sum(s.minutes for s in done_some)
    assert {r.subject for r in rows.values()} <= {t.subject for t in tasks.values()}


def test_task_status_labels(store):
    now = datetime(2026, 12, 23, 12)
    by_title = {t.title: t for t in task_progress(store, now)}
    assert by_title["Read Physics chapter 5"].status == "Due within 48 h"  # due Thursday 20:00
    assert by_title["History essay"].status == "Open"
    later = {t.title: t for t in task_progress(store, datetime(2026, 12, 26, 0, 0))}
    assert later["Read Physics chapter 5"].status == "Overdue"
    tid = next(t.id for t in store.tasks() if t.title == "Read Physics chapter 5")
    store.replace_sessions([], [(tid, datetime(2026, 12, 22, 16), datetime(2026, 12, 22, 18))])
    store.set_session_status(store.sessions()[0].id, config.STATUS_DONE)
    finished = {t.title: t for t in task_progress(store, datetime(2026, 12, 26, 0, 0))}["Read Physics chapter 5"]
    assert finished.status == "Done" and finished.remaining_minutes == 0
