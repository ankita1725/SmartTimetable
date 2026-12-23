# SmartTimetable

An academic scheduler that **builds** a student's study week instead of just displaying one. You enter your
classes, tasks with deadlines and hour estimates, and your study preferences. A constraint solver
(Google OR-Tools CP-SAT) places study sessions in the free time that is left, and re-plans with minimal
disruption when something changes.

Python, Streamlit, SQLite, OR-Tools. The optional assistant uses the Claude API.

## What it does

| Feature | How it works |
| --- | --- |
| Timetable generator | CP-SAT model over 30-minute slots, solved to proven optimality on the cases tested |
| Smart rescheduling | Re-solves with a bonus for keeping each existing session where it is; finished work is kept |
| Clash detection | Overlapping classes and appointments are listed per week |
| Assignment and exam tracking | Priority-weighted placement; tasks due after the week get a proportional share per week |
| Shortfall report | If everything cannot fit, it says how much of which task is missing and why |
| Progress analytics | Planned vs completed hours per subject and per day; task status |
| Assistant (optional) | Claude turns a plain-English request into *proposed* changes; you confirm each batch |
| Calendar export | Study sessions as `.ics` for Google, Apple or Outlook calendar |

## How the schedule is decided

Hard rules (never broken): one task per slot; nothing over a class, appointment or finished session; only on your
study days and inside your study day; never before "now"; never after a task's deadline; each study block at least
the minimum session length; no more than the maximum session length in a row (a free slot is forced as a break); daily
study limit; per-task daily limit; a task never gets more than its quota.

Goal, in strict order: (1) place as much **priority-weighted** study as possible, (2) prefer your preferred hours and
earlier days over last-minute work, (3) when rescheduling, keep existing sessions. Tie-breakers can never cost a
study slot. The solve runs in two steps for that reason: coverage first, then the arrangement.

A task due after the planned week is asked for a proportional share of its hours each week
(`task_quota_slots` in `core/scheduler.py`), so work is spread out rather than left to the end.

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py
```

Local data is saved in `data/smarttimetable.db` (override with `SMARTTIMETABLE_DB_PATH`). On a `*.streamlit.app`
host each visitor gets a private in-memory timetable that disappears with the session; the **Data** page downloads
and restores everything as JSON.

The assistant needs an Anthropic **API key** (platform.claude.com, starts with `sk-ant-`; a Claude chat subscription
does not include one). On a public host the key is typed per session and never stored, and the server's own key is
never used. Model: `SMARTTIMETABLE_MODEL`.

## Project layout

```
app.py, app_pages/      Streamlit pages: Introduction, Setup, Tasks, Timetable, Assistant, Progress, Data
core/scheduler.py       the CP-SAT model
core/validate.py        independent checker that re-derives every rule from plain datetimes
core/planner.py         store -> scheduler -> checked -> saved; reports what changed
core/store.py           SQLite store, JSON export/import (all-or-nothing import)
core/assistant.py       request -> validated proposals (add task/class, cancel one class, block time)
core/analytics.py, core/calendar_ops.py, core/ics.py, visualization/calendar.py
tests/                  208 tests
```

## How it was checked

`python -m pytest -W error` runs 208 tests (about a minute). The scheduler in particular is checked three ways:

- **Exact optimality**: on 60 small random cases, the solver's timetable equals the best of *every* possible
  assignment found by brute force (filtered by the independent validator).
- **Validity**: 40 larger random weeks, plus the realistic sample, all pass the independent validator. The app also runs
  that validator on every plan it generates and discards a plan that breaks a rule.
- **Mutation checks**: removing each of the break rule, quota, minimum session, daily cap, deadline and
  finished-work rules in turn makes the tests fail.

The UI is tested headlessly with Streamlit's AppTest (every page, generate, tick off, reschedule, import/export, the
assistant with a fake model) and was run in a real browser.

## Limitations (read these)

- **Not tested against the real Claude API.** The assistant is tested with a fake model; its parsing and validation
  are tested, but how well Claude interprets real requests has not been measured.
- It trusts your hour estimates. It cannot know how long work really takes.
- It plans in 30-minute steps; a class at 09:15 blocks every slot it touches. The break rule guarantees at least one
  30-minute free slot after a long run, not a longer break.
- A first plan on a heavily loaded week can be infeasible; it then reports the shortfall instead of failing.
- Priority is a weight: when time is short, one slot of a priority-5 task outweighs four slots of a priority-1 task.
- "Optimal" means optimal under the rules and objective above, not optimal for you. A solve that hits its time limit
  (`SMARTTIMETABLE_SOLVER_SECONDS`, default 8) is labelled "Feasible" with a warning.
- Time is local clock time in the time zone chosen on the Setup page (the browser's zone by default). Daylight-saving
  changes are not modelled.
- There are no user accounts. On a public host each visit is separate and nothing persists unless you download it.
