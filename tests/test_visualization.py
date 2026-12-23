from datetime import date, datetime, time

import pytest

from core.calendar_ops import occupied_intervals
from core.ics import _fold, sessions_to_ics
from core.models import BlockedTime, ClassSession, Preferences
from visualization.calendar import PALETTE, CalendarSession, build_week_figure, subject_colours

WEEK = date(2026, 12, 21)


def figure(sessions, now=None, prefs=None):
    classes = [ClassSession("Maths", 0, time(9), time(10)), ClassSession("Physics", 2, time(7), time(9))]  # 2nd starts before 08:00
    blocked = [BlockedTime("Dentist", date(2026, 12, 22), time(12), time(13)), BlockedTime("Night", date(2026, 12, 22), time(23), time(23, 30))]
    occ = occupied_intervals(classes, blocked, WEEK)
    colours = subject_colours(["Maths", "Physics"])
    return build_week_figure(WEEK, prefs or Preferences(), occ, sessions, colours, now)


def rects(fig):
    return [s for s in fig.layout.shapes if s.type == "rect"]


def test_colours_are_stable_and_cycle():
    assert subject_colours(["b", "a"]) == {"a": PALETTE[0], "b": PALETTE[1]}
    many = subject_colours([f"s{i}" for i in range(10)])
    assert many["s0"] == many["s8"] and len(set(many.values())) == len(PALETTE)  # eight colours, then they repeat


def test_each_event_is_one_rectangle_at_the_right_place_and_clipped_to_the_day():
    s = CalendarSession("Problem set", "Maths", datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 18))
    fig = figure([s])
    boxes = rects(fig)
    # Maths class Mon, Physics class Wed 07:00-09:00 (clipped to 08:00-09:00), Dentist Tue, "Night" (23:00 > 22:00) dropped, + 1 study
    assert len(boxes) == 4
    study = boxes[-1]
    assert (study.x0, study.x1) == (2.04, 2.96) and (study.y0, study.y1) == (16.0, 18.0) and study.opacity == 0.9
    clipped = next(b for b in boxes if b.x0 == 2.04 and b.y1 == 9.0)
    assert clipped.y0 == 8.0
    assert fig.layout.yaxis.range == (22.0, 8.0)  # reversed: morning at the top
    assert fig.layout.xaxis.ticktext[0] == "Mon 21 Dec" and fig.layout.xaxis.ticktext[6] == "Sun 27 Dec"


def test_status_changes_the_look_and_hover_text():
    base = dict(title="T", subject="Maths", start=datetime(2026, 12, 24, 10), end=datetime(2026, 12, 24, 11))
    done = figure([CalendarSession(**base, status="done")])
    missed = figure([CalendarSession(**base, status="missed")])
    assert "✓ T" in [a.text for a in done.layout.annotations]
    assert rects(missed)[-1].opacity == 0.35 and "✗ T" in [a.text for a in missed.layout.annotations]
    assert any("(done)" in (t.hovertext or "") for t in done.data if t.hovertext)


def now_lines(fig):
    return [sh for sh in fig.layout.shapes if sh.type == "line" and sh.line.color == "#d62728"]


def test_now_line_only_when_inside_the_week_and_the_study_day():
    (line,) = now_lines(figure([], now=datetime(2026, 12, 23, 15, 30)))
    assert (line.x0, line.x1, line.y0) == (2, 3, 15.5)  # Wednesday, 15:30
    assert not now_lines(figure([], now=datetime(2027, 1, 5, 15, 30)))  # another week
    assert not now_lines(figure([], now=datetime(2026, 12, 23, 6, 0)))  # before the 08:00 start of the day
    assert not now_lines(figure([]))


def test_legend_has_one_entry_per_subject_used():
    fig = figure([])
    assert sorted(t.name for t in fig.data if t.name) == ["Maths", "Physics"]


# ------------------------------------------------------------------ iCalendar export
def test_ics_structure_and_escaping():
    s = [CalendarSession("Read, think; write\nagain", "Maths", datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 17, 30))]
    text = sessions_to_ics(s, datetime(2026, 12, 23, 12, 0))
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20261223T160000\r\n" in text and "DTEND:20261223T173000\r\n" in text
    assert "SUMMARY:Study: Read\\, think\\; write\\nagain\r\n" in text and "DTSTAMP:20261223T120000Z" in text
    assert text.count("BEGIN:VEVENT") == text.count("END:VEVENT") == 1
    assert sessions_to_ics(s, datetime(2026, 12, 23, 12, 0)) == text  # deterministic: same uid every time
    assert sessions_to_ics([], datetime(2026, 12, 23)).count("VEVENT") == 0


def test_ics_lines_are_folded_to_75_bytes_without_splitting_characters():
    title = "é" * 80
    text = sessions_to_ics([CalendarSession(title, "Maths", datetime(2026, 12, 23, 16), datetime(2026, 12, 23, 17))],
                           datetime(2026, 12, 23))
    lines = text.split("\r\n")[:-1]
    assert all(len(line.encode()) <= 75 for line in lines)
    unfolded = "".join(line[1:] if line.startswith(" ") else "\n" + line for line in lines).lstrip("\n")
    assert f"SUMMARY:Study: {title}" in unfolded
    assert _fold("short") == ["short"]
