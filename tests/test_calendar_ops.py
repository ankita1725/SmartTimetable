from datetime import date, datetime, time

from core.calendar_ops import find_clashes, occupied_intervals, week_start_of
from core.models import BlockedTime, ClassSession

WEEK = date(2026, 12, 21)


def test_week_start_of():
    assert week_start_of(date(2026, 12, 23)) == WEEK
    assert week_start_of(WEEK) == WEEK
    assert week_start_of(date(2026, 12, 27)) == WEEK
    assert week_start_of(date(2026, 12, 28)) == date(2026, 12, 28)


def test_occurrences_skip_cancelled_and_other_weeks():
    classes = [ClassSession("Maths", 0, time(9), time(10), cancelled_on=(date(2026, 12, 28),)),
               ClassSession("Physics", 2, time(14), time(16))]
    blocked = [BlockedTime("Dentist", date(2026, 12, 22), time(10), time(11)),
               BlockedTime("Next week", date(2026, 12, 28), time(10), time(11))]
    this_week = occupied_intervals(classes, blocked, WEEK)
    assert [(o.label, o.start) for o in this_week] == [
        ("Maths (lecture)", datetime(2026, 12, 21, 9)), ("Dentist", datetime(2026, 12, 22, 10)),
        ("Physics (lecture)", datetime(2026, 12, 23, 14))]
    next_week = occupied_intervals(classes, blocked, date(2026, 12, 28))
    assert [o.label for o in next_week] == ["Next week", "Physics (lecture)"]  # Maths is cancelled on 28 Dec


def test_clashes_overlap_but_touching_does_not_count():
    classes = [ClassSession("A", 0, time(9), time(10)), ClassSession("B", 0, time(10), time(11)),
               ClassSession("C", 0, time(10, 30), time(11, 30)), ClassSession("D", 1, time(9), time(10))]
    clashes = find_clashes(occupied_intervals(classes, [], WEEK))
    assert len(clashes) == 1
    c = clashes[0]
    assert (c.first.subject, c.second.subject) == ("B", "C")
    assert (c.start, c.end) == (datetime(2026, 12, 21, 10, 30), datetime(2026, 12, 21, 11))
    assert "30 minutes" in c.describe() and "Monday" in c.describe()


def test_clash_between_class_and_blocked_time_and_nested():
    classes = [ClassSession("A", 0, time(9), time(12))]
    blocked = [BlockedTime("Visit", WEEK, time(10), time(11))]
    (c,) = find_clashes(occupied_intervals(classes, blocked, WEEK))
    assert c.end - c.start == datetime(2026, 12, 21, 11) - datetime(2026, 12, 21, 10)


def test_no_clashes_when_nothing_overlaps():
    assert find_clashes([]) == []
