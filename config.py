"""Every tunable constant in one place. Nothing here is a hidden magic number elsewhere in the code."""

from __future__ import annotations

import os

# --- Time grid -------------------------------------------------------------------------------
SLOT_MINUTES = 30  # the scheduler plans in blocks of this length; day windows and sessions are multiples of it

# --- Defaults for a new person's preferences ----------------------------------------------------
DEFAULT_DAY_START = (8, 0)
DEFAULT_DAY_END = (22, 0)
DEFAULT_PREFERRED_START = (16, 0)
DEFAULT_PREFERRED_END = (21, 0)
DEFAULT_MIN_SESSION_MINUTES = 60
DEFAULT_MAX_SESSION_MINUTES = 120  # longest study run before at least one free slot (a break)
DEFAULT_MAX_HOURS_PER_DAY = 6.0
DEFAULT_MAX_HOURS_PER_TASK_PER_DAY = 3.0
DEFAULT_TIMEZONE = "UTC"

# --- Input limits ------------------------------------------------------------------------------
MAX_TEXT_CHARS = 80
MAX_TASK_HOURS = 200.0
MAX_ITEMS = 500  # per table, a guard against runaway input from an import file or the assistant

# --- Solver ---------------------------------------------------------------------------------
SOLVER_SECONDS = float(os.environ.get("SMARTTIMETABLE_SOLVER_SECONDS", "6"))  # total, both phases
SOLVER_SEED = 0
SOLVER_WORKERS = 1  # one worker makes the result reproducible: same input, same timetable

# --- Objective ---------------------------------------------------------------------------------
# Coverage (priority-weighted study slots placed) always outranks the tie-breakers below: the
# coverage weight is derived in the scheduler so that no amount of tie-breaker gain can buy a
# lost slot of coverage.
PREFERRED_HOURS_BONUS = 200  # per slot inside the person's preferred study hours
EARLINESS_BONUS_MAX = 300  # per slot: 300 on the first day of the window, 0 on the deadline day (work early, not at the last minute)
STABILITY_BONUS = 600  # per slot already in the previous plan; larger than any gain from moving it (200 + 300)

# --- Statuses ----------------------------------------------------------------------------------
STATUS_PLANNED = "planned"
STATUS_DONE = "done"
STATUS_MISSED = "missed"
SESSION_STATUSES = (STATUS_PLANNED, STATUS_DONE, STATUS_MISSED)

CLASS_KINDS = ("lecture", "practical", "tutorial", "other")
TASK_KINDS = ("assignment", "exam", "project", "reading", "other")

# --- Assistant / hosting ---------------------------------------------------------------------
DEFAULT_MODEL = os.environ.get("SMARTTIMETABLE_MODEL", "claude-sonnet-5-5")
API_KEY_ENV = "ANTHROPIC_API_KEY"
ASSISTANT_MAX_TOKENS = 1200
ASSISTANT_MAX_INPUT_CHARS = 1000
ASSISTANT_MAX_ACTIONS = 10
REQUEST_TIMEOUT_S = 60.0
MAX_RETRIES = 2
DB_ENV = "SMARTTIMETABLE_DB_PATH"
DEFAULT_DB_PATH = "data/smarttimetable.db"
PUBLIC_HOST_SUFFIXES = (".streamlit.app",)
MAX_IMPORT_BYTES = 1_000_000
