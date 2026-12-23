"""SQLite storage for one person's subjects, classes, tasks, preferences and timetable sessions, plus
JSON export and import (the way to keep data on a host whose disk is wiped on restart)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

import config
from core.models import BlockedTime, ClassSession, InputError, Preferences, Subject, Task

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (name TEXT PRIMARY KEY, priority INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL REFERENCES subjects(name),
    weekday INTEGER NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, kind TEXT NOT NULL, cancelled_on TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blocked (
    id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, day TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, subject TEXT NOT NULL REFERENCES subjects(name),
    due TEXT NOT NULL, hours REAL NOT NULL, kind TEXT NOT NULL, priority INTEGER);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    start TEXT NOT NULL, end TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

EXPORT_VERSION = 1


@dataclass(frozen=True)
class SessionRow:
    id: int
    task_id: int
    start: datetime
    end: datetime
    status: str

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


def _t(value: time) -> str:
    return value.strftime("%H:%M")


def _dt(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M")


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __del__(self) -> None:  # avoid a ResourceWarning when a test or session forgets to close
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    # ------------------------------------------------------------------ preferences
    def has_preferences(self) -> bool:
        return self._conn.execute("SELECT 1 FROM settings WHERE key='preferences'").fetchone() is not None

    def get_preferences(self) -> Preferences:
        row = self._conn.execute("SELECT value FROM settings WHERE key='preferences'").fetchone()
        return _prefs_from_dict(json.loads(row["value"])) if row else Preferences()

    def set_preferences(self, prefs: Preferences) -> None:
        self._conn.execute("INSERT INTO settings(key, value) VALUES('preferences', ?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(_prefs_to_dict(prefs)),))
        self._conn.commit()

    # ------------------------------------------------------------------ subjects
    def _count(self, table: str) -> int:
        return self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed table names

    def _room(self, table: str) -> None:
        if self._count(table) >= config.MAX_ITEMS:
            raise InputError(f"You can store at most {config.MAX_ITEMS} {table}.")

    def add_subject(self, subject: Subject) -> None:
        if self._conn.execute("SELECT 1 FROM subjects WHERE name=?", (subject.name,)).fetchone():
            raise InputError(f"The subject '{subject.name}' already exists.")
        self._room("subjects")
        self._conn.execute("INSERT INTO subjects(name, priority) VALUES(?, ?)", (subject.name, subject.priority))
        self._conn.commit()

    def update_subject_priority(self, name: str, priority: int) -> None:
        updated = Subject(name, priority)  # validates
        cur = self._conn.execute("UPDATE subjects SET priority=? WHERE name=?", (updated.priority, updated.name))
        if cur.rowcount == 0:
            raise InputError(f"There is no subject called '{name}'.")
        self._conn.commit()

    def subjects(self) -> list[Subject]:
        return [Subject(r["name"], r["priority"]) for r in self._conn.execute("SELECT * FROM subjects ORDER BY name")]

    def delete_subject(self, name: str) -> None:
        for table in ("classes", "tasks"):
            if self._conn.execute(f"SELECT 1 FROM {table} WHERE subject=?", (name,)).fetchone():  # noqa: S608
                raise InputError(f"'{name}' still has {table}. Remove them first.")
        self._conn.execute("DELETE FROM subjects WHERE name=?", (name,))
        self._conn.commit()

    def _need_subject(self, name: str) -> None:
        if not self._conn.execute("SELECT 1 FROM subjects WHERE name=?", (name,)).fetchone():
            raise InputError(f"There is no subject called '{name}'. Add it first.")

    def resolve_subject(self, name: str) -> str | None:
        """The stored subject whose name matches ``name`` ignoring case and extra spaces, or None."""
        wanted = " ".join(name.split()).casefold()
        return next((s.name for s in self.subjects() if s.name.casefold() == wanted), None)

    # ------------------------------------------------------------------ classes
    def add_class(self, c: ClassSession) -> int:
        self._need_subject(c.subject)
        self._room("classes")
        cur = self._conn.execute(
            "INSERT INTO classes(subject, weekday, start, end, kind, cancelled_on) VALUES(?,?,?,?,?,?)",
            (c.subject, c.weekday, _t(c.start), _t(c.end), c.kind, json.dumps([d.isoformat() for d in c.cancelled_on])))
        self._conn.commit()
        return int(cur.lastrowid)

    def classes(self) -> list[ClassSession]:
        return [ClassSession(r["subject"], r["weekday"], time.fromisoformat(r["start"]), time.fromisoformat(r["end"]),
                             r["kind"], tuple(date.fromisoformat(d) for d in json.loads(r["cancelled_on"])), r["id"])
                for r in self._conn.execute("SELECT * FROM classes ORDER BY weekday, start, id")]

    def cancel_class_on(self, class_id: int, day: date) -> None:
        row = self._conn.execute("SELECT * FROM classes WHERE id=?", (class_id,)).fetchone()
        if row is None:
            raise InputError("That class does not exist.")
        if day.weekday() != row["weekday"]:
            raise InputError("That class does not meet on that day of the week.")
        days = sorted(set(json.loads(row["cancelled_on"])) | {day.isoformat()})
        self._conn.execute("UPDATE classes SET cancelled_on=? WHERE id=?", (json.dumps(days), class_id))
        self._conn.commit()

    def restore_class_on(self, class_id: int, day: date) -> None:
        row = self._conn.execute("SELECT cancelled_on FROM classes WHERE id=?", (class_id,)).fetchone()
        if row is None:
            raise InputError("That class does not exist.")
        days = [d for d in json.loads(row["cancelled_on"]) if d != day.isoformat()]
        self._conn.execute("UPDATE classes SET cancelled_on=? WHERE id=?", (json.dumps(days), class_id))
        self._conn.commit()

    def delete_class(self, class_id: int) -> None:
        self._conn.execute("DELETE FROM classes WHERE id=?", (class_id,))
        self._conn.commit()

    # ------------------------------------------------------------------ blocked time
    def add_blocked(self, b: BlockedTime) -> int:
        self._room("blocked")
        cur = self._conn.execute("INSERT INTO blocked(label, day, start, end) VALUES(?,?,?,?)",
                                 (b.label, b.day.isoformat(), _t(b.start), _t(b.end)))
        self._conn.commit()
        return int(cur.lastrowid)

    def blocked(self) -> list[BlockedTime]:
        return [BlockedTime(r["label"], date.fromisoformat(r["day"]), time.fromisoformat(r["start"]),
                            time.fromisoformat(r["end"]), r["id"])
                for r in self._conn.execute("SELECT * FROM blocked ORDER BY day, start, id")]

    def delete_blocked(self, blocked_id: int) -> None:
        self._conn.execute("DELETE FROM blocked WHERE id=?", (blocked_id,))
        self._conn.commit()

    # ------------------------------------------------------------------ tasks
    def add_task(self, t: Task) -> int:
        self._need_subject(t.subject)
        self._room("tasks")
        cur = self._conn.execute("INSERT INTO tasks(title, subject, due, hours, kind, priority) VALUES(?,?,?,?,?,?)",
                                 (t.title, t.subject, _dt(t.due), t.hours, t.kind, t.priority))
        self._conn.commit()
        return int(cur.lastrowid)

    def tasks(self) -> list[Task]:
        return [Task(r["title"], r["subject"], datetime.fromisoformat(r["due"]), r["hours"], r["kind"], r["priority"], r["id"])
                for r in self._conn.execute("SELECT * FROM tasks ORDER BY due, id")]

    def delete_task(self, task_id: int) -> None:
        self._conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))  # sessions go with it (ON DELETE CASCADE)
        self._conn.commit()

    # ------------------------------------------------------------------ sessions
    def sessions(self, start: datetime | None = None, end: datetime | None = None) -> list[SessionRow]:
        """Sessions that start in [start, end), in time order. No bounds returns every session."""
        sql, args = "SELECT * FROM sessions", []
        clauses = []
        if start is not None:
            clauses.append("start >= ?")
            args.append(_dt(start))
        if end is not None:
            clauses.append("start < ?")
            args.append(_dt(end))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        rows = self._conn.execute(sql + " ORDER BY start, id", args)
        return [SessionRow(r["id"], r["task_id"], datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"]),
                           r["status"]) for r in rows]

    def replace_sessions(self, delete_ids: list[int], new: list[tuple[int, datetime, datetime]]) -> None:
        """Delete ``delete_ids`` and insert ``new`` sessions in one transaction: all or nothing."""
        with self._conn:
            self._conn.executemany("DELETE FROM sessions WHERE id=?", [(i,) for i in delete_ids])
            self._conn.executemany("INSERT INTO sessions(task_id, start, end, status) VALUES(?,?,?,?)",
                                   [(tid, _dt(s), _dt(e), config.STATUS_PLANNED) for tid, s, e in new])

    def set_session_status(self, session_id: int, status: str) -> None:
        if status not in config.SESSION_STATUSES:
            raise InputError(f"Status must be one of: {', '.join(config.SESSION_STATUSES)}.")
        cur = self._conn.execute("UPDATE sessions SET status=? WHERE id=?", (status, session_id))
        if cur.rowcount == 0:
            raise InputError("That session does not exist.")
        self._conn.commit()

    def done_minutes_by_task(self) -> dict[int, int]:
        rows = self._conn.execute("SELECT task_id, start, end FROM sessions WHERE status=?", (config.STATUS_DONE,))
        out: dict[int, int] = {}
        for r in rows:
            minutes = int((datetime.fromisoformat(r["end"]) - datetime.fromisoformat(r["start"])).total_seconds() // 60)
            out[r["task_id"]] = out.get(r["task_id"], 0) + minutes
        return out

    # ------------------------------------------------------------------ export / import
    def export_dict(self) -> dict:
        return {
            "app": "SmartTimetable", "version": EXPORT_VERSION,
            "preferences": _prefs_to_dict(self.get_preferences()),
            "subjects": [{"name": s.name, "priority": s.priority} for s in self.subjects()],
            "classes": [{"subject": c.subject, "weekday": c.weekday, "start": _t(c.start), "end": _t(c.end),
                         "kind": c.kind, "cancelled_on": [d.isoformat() for d in c.cancelled_on]} for c in self.classes()],
            "blocked": [{"label": b.label, "day": b.day.isoformat(), "start": _t(b.start), "end": _t(b.end)}
                        for b in self.blocked()],
            "tasks": [{"key": t.id, "title": t.title, "subject": t.subject, "due": _dt(t.due), "hours": t.hours,
                       "kind": t.kind, "priority": t.priority} for t in self.tasks()],
            "sessions": [{"task": s.task_id, "start": _dt(s.start), "end": _dt(s.end), "status": s.status}
                         for s in self.sessions()],
        }

    def export_json(self) -> str:
        return json.dumps(self.export_dict(), indent=2)

    def import_json(self, text: str) -> None:
        """Replace everything with the contents of an export. All or nothing: a bad file changes nothing."""
        if len(text.encode("utf-8")) > config.MAX_IMPORT_BYTES:
            raise InputError("That file is too large to be a SmartTimetable export.")
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or data.get("app") != "SmartTimetable":
                raise InputError("That file is not a SmartTimetable export.")
            if data.get("version") != EXPORT_VERSION:
                raise InputError(f"Unsupported export version {data.get('version')!r}.")
            staged = Store(":memory:")  # parse and validate everything in a scratch store first
            staged._load(data)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as exc:
            if isinstance(exc, InputError):
                raise
            raise InputError(f"That file could not be read: {exc}") from exc
        data_for_real = staged.export_dict()
        staged.close()
        with self._conn:
            for table in ("sessions", "tasks", "blocked", "classes", "subjects", "settings"):
                self._conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
        self._load(data_for_real)

    def _load(self, data: dict) -> None:
        self.set_preferences(_prefs_from_dict(data.get("preferences") or {}))
        for s in data.get("subjects", []):
            self.add_subject(Subject(s["name"], s["priority"]))
        for c in data.get("classes", []):
            self.add_class(ClassSession(c["subject"], c["weekday"], time.fromisoformat(c["start"]),
                                        time.fromisoformat(c["end"]), c["kind"],
                                        tuple(date.fromisoformat(d) for d in c.get("cancelled_on", []))))
        for b in data.get("blocked", []):
            self.add_blocked(BlockedTime(b["label"], date.fromisoformat(b["day"]), time.fromisoformat(b["start"]),
                                         time.fromisoformat(b["end"])))
        new_ids: dict[object, int] = {}
        for t in data.get("tasks", []):
            new_ids[t.get("key")] = self.add_task(Task(t["title"], t["subject"], datetime.fromisoformat(t["due"]),
                                                       t["hours"], t["kind"], t.get("priority")))
        for s in data.get("sessions", []):
            if s["task"] not in new_ids:
                raise InputError("A session refers to a task that is not in the file.")
            start, end = datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])
            if end <= start or s["status"] not in config.SESSION_STATUSES:
                raise InputError("A session in the file is not valid.")
            self.replace_sessions([], [(new_ids[s["task"]], start, end)])
            self._conn.execute("UPDATE sessions SET status=? WHERE id=(SELECT MAX(id) FROM sessions)", (s["status"],))
        self._conn.commit()


def _prefs_to_dict(p: Preferences) -> dict:
    return {"day_start": _t(p.day_start), "day_end": _t(p.day_end), "preferred_start": _t(p.preferred_start),
            "preferred_end": _t(p.preferred_end), "min_session_minutes": p.min_session_minutes,
            "max_session_minutes": p.max_session_minutes, "max_hours_per_day": p.max_hours_per_day,
            "max_hours_per_task_per_day": p.max_hours_per_task_per_day, "study_days": list(p.study_days),
            "timezone": p.timezone}


def _prefs_from_dict(d: dict) -> Preferences:
    base = Preferences()
    return Preferences(
        day_start=time.fromisoformat(d.get("day_start", _t(base.day_start))),
        day_end=time.fromisoformat(d.get("day_end", _t(base.day_end))),
        preferred_start=time.fromisoformat(d.get("preferred_start", _t(base.preferred_start))),
        preferred_end=time.fromisoformat(d.get("preferred_end", _t(base.preferred_end))),
        min_session_minutes=d.get("min_session_minutes", base.min_session_minutes),
        max_session_minutes=d.get("max_session_minutes", base.max_session_minutes),
        max_hours_per_day=d.get("max_hours_per_day", base.max_hours_per_day),
        max_hours_per_task_per_day=d.get("max_hours_per_task_per_day", base.max_hours_per_task_per_day),
        study_days=tuple(d.get("study_days", base.study_days)), timezone=d.get("timezone", base.timezone))
