"""Export study sessions as an iCalendar (.ics) file that Google Calendar, Apple Calendar and Outlook can import.
Times are "floating" local times, so they appear at the same clock time wherever the calendar is opened."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Iterable

from visualization.calendar import CalendarSession

_NAMESPACE = uuid.UUID("5d0a4f4e-6c58-4c7e-8f0a-5a1e0c3c9b11")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """Lines longer than 75 bytes continue on the next line after one space (RFC 5545), never splitting a character."""
    raw, parts = line.encode("utf-8"), []
    while len(raw) > 75:
        cut = 75 if not parts else 74  # continuation lines start with a space that counts toward the limit
        while (raw[cut] & 0xC0) == 0x80:  # do not cut inside a multi-byte character
            cut -= 1
        parts.append(raw[:cut].decode("utf-8"))
        raw = raw[cut:]
    parts.append(raw.decode("utf-8"))
    return [parts[0]] + [" " + p for p in parts[1:]]


def sessions_to_ics(sessions: Iterable[CalendarSession], stamp: datetime) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SmartTimetable//Study plan//EN", "CALSCALE:GREGORIAN"]
    for s in sorted(sessions, key=lambda x: (x.start, x.title)):
        uid = uuid.uuid5(_NAMESPACE, f"{s.title}|{s.subject}|{s.start.isoformat()}|{s.end.isoformat()}")
        lines += ["BEGIN:VEVENT", f"UID:{uid}@smarttimetable", f"DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}",
                  f"DTSTART:{s.start:%Y%m%dT%H%M%S}", f"DTEND:{s.end:%Y%m%dT%H%M%S}",
                  f"SUMMARY:{_escape('Study: ' + s.title)}", f"DESCRIPTION:{_escape(s.subject)}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "".join(folded + "\r\n" for line in lines for folded in _fold(line))
