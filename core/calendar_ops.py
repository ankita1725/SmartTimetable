"""Turning weekly classes and one-off blocks into dated time intervals, and finding clashes between them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable

from core.models import WEEKDAYS, BlockedTime, ClassSession


def week_start_of(day: date) -> date:
    """The Monday of the week containing ``day``."""
    return day - timedelta(days=day.weekday())


@dataclass(frozen=True)
class Occupied:
    """One dated stretch of time that is taken by something other than study."""

    label: str
    kind: str  # a class kind, or "blocked"
    start: datetime
    end: datetime
    subject: str | None = None

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self.start < end and start < self.end


def occupied_intervals(classes: Iterable[ClassSession], blocked: Iterable[BlockedTime], week_start: date) -> list[Occupied]:
    """Everything that is not free during the week starting ``week_start`` (a Monday), in time order."""
    week_end = week_start + timedelta(days=7)
    found: list[Occupied] = []
    for c in classes:
        day = week_start + timedelta(days=c.weekday)
        if day in c.cancelled_on:
            continue
        found.append(Occupied(c.label(), c.kind, datetime.combine(day, c.start), datetime.combine(day, c.end), c.subject))
    for b in blocked:
        if week_start <= b.day < week_end:
            found.append(Occupied(b.label, "blocked", datetime.combine(b.day, b.start), datetime.combine(b.day, b.end)))
    return sorted(found, key=lambda o: (o.start, o.end, o.label))


@dataclass(frozen=True)
class Clash:
    first: Occupied
    second: Occupied
    start: datetime
    end: datetime

    def describe(self) -> str:
        day = WEEKDAYS[self.start.weekday()]
        return (f"{day} {self.start:%d %b}: {self.first.label} ({self.first.start:%H:%M}-{self.first.end:%H:%M}) "
                f"overlaps {self.second.label} ({self.second.start:%H:%M}-{self.second.end:%H:%M}) "
                f"for {int((self.end - self.start).total_seconds() // 60)} minutes.")


def find_clashes(occupied: Iterable[Occupied]) -> list[Clash]:
    """Every pair of occupied intervals that overlap. Intervals that only touch (10:00 end, 10:00 start) do not clash."""
    items = sorted(occupied, key=lambda o: (o.start, o.end, o.label))
    clashes: list[Clash] = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if b.start >= a.end:
                break  # sorted by start: nothing later can overlap a
            clashes.append(Clash(a, b, max(a.start, b.start), min(a.end, b.end)))
    return clashes
