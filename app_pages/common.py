"""Helpers shared by every page: where the data lives, what 'now' is, and small display functions."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

import streamlit as st

import config
from core.calendar_ops import occupied_intervals, week_start_of
from core.hosting import host_is_public
from core.llm import LLM, LLMError, ClaudeLLM
from core.models import Preferences
from core.store import Store

DISCLAIMER = ("SmartTimetable builds a plan from the times, deadlines and limits you enter. It cannot know how long "
              "work really takes: if estimates are low, the plan will be too optimistic.")


def _request_host() -> str:
    try:
        return str(st.context.headers.get("Host", "") or "")
    except Exception:  # no request context (bare mode, tests)
        return ""


def is_hosted() -> bool:
    """True on a shared public host, unless a database path was set explicitly."""
    return not os.environ.get(config.DB_ENV) and host_is_public(_request_host())


def storage_description() -> str:
    if is_hosted():
        return ("this browser session only. This is a public demo, so nobody else can see your timetable, and it is "
                "gone when you close the tab or the app restarts. Download your data on the Data page to keep it")
    return os.environ.get(config.DB_ENV) or config.DEFAULT_DB_PATH


def browser_timezone() -> str:
    """The visitor's own time zone as reported by their browser, or UTC when it is not known or not valid."""
    try:
        zone = str(st.context.timezone or "")
        Preferences(timezone=zone)  # validates the name
        return zone
    except Exception:  # no request context (tests), an old browser, or an unknown zone name
        return config.DEFAULT_TIMEZONE


def get_store() -> Store:
    """This visitor's store: private and in memory on a public host, a file on disk otherwise."""
    if "_store" not in st.session_state:
        path = ":memory:" if is_hosted() else Path(os.environ.get(config.DB_ENV) or config.DEFAULT_DB_PATH)
        store = Store(path)
        if not store.has_preferences():  # a new person: start from the time zone their browser reports
            store.set_preferences(Preferences(timezone=browser_timezone()))
        st.session_state["_store"] = store
    return st.session_state["_store"]


def now() -> datetime:
    return get_store().get_preferences().now()


def week_choices(today: date) -> dict[str, date]:
    this = week_start_of(today)
    labels = {-1: "Last week", 0: "This week", 1: "Next week"}
    return {f"{labels.get(k, f'In {k} weeks')} ({this + timedelta(days=7 * k):%d %b})": this + timedelta(days=7 * k)
            for k in range(-1, 5)}


def hours(minutes: int | float) -> str:
    return f"{minutes / 60:.1f} h".replace(".0 h", " h")


def week_occupied(store: Store, week_start: date):
    return occupied_intervals(store.classes(), store.blocked(), week_start)


# ------------------------------------------------------------------ the assistant's model client
def owner_key_allowed() -> bool:
    """The server's own key is only used on a private machine, never on a shared public host."""
    return not is_hosted() and bool(os.environ.get(config.API_KEY_ENV))


def get_llm() -> LLM | None:
    """A model client from the key typed in this session, or the machine's own key when that is allowed."""
    typed = (st.session_state.get("api_key") or "").strip()
    try:
        if typed:
            return ClaudeLLM(typed)
        if owner_key_allowed():
            return ClaudeLLM(os.environ[config.API_KEY_ENV])
    except LLMError:
        return None
    return None
