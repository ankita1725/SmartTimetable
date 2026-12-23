"""The weekly calendar grid, drawn with Plotly shapes: classes and blocked time are pale, study sessions solid."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

import plotly.graph_objects as go

from core.calendar_ops import Occupied
from core.models import WEEKDAYS, Preferences, minutes_of

PALETTE = ("#4c78a8", "#f58518", "#54a24b", "#b279a2", "#e45756", "#72b7b2", "#c9a227", "#9d755d")
BLOCKED_COLOUR = "#8a94a3"


@dataclass(frozen=True)
class CalendarSession:
    title: str
    subject: str
    start: datetime
    end: datetime
    status: str = "planned"


def subject_colours(subjects: list[str]) -> dict[str, str]:
    """A stable colour per subject (alphabetical order), so a subject keeps its colour as others are added."""
    return {name: PALETTE[i % len(PALETTE)] for i, name in enumerate(sorted(set(subjects)))}


def _short(text: str, limit: int = 20) -> str:
    """Labels must fit inside a day column; the full text is in the hover."""
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _hour(dt: datetime) -> float:
    return dt.hour + dt.minute / 60


def build_week_figure(week_start: date, prefs: Preferences, occupied: list[Occupied], sessions: list[CalendarSession],
                      colours: dict[str, str], now: datetime | None = None) -> go.Figure:
    top, bottom = minutes_of(prefs.day_start) / 60, minutes_of(prefs.day_end) / 60
    fig = go.Figure()

    def box(start: datetime, end: datetime, fill: str, opacity: float, line: str, dash: str, text: str, hover: str,
            ink: str = "#1f2933") -> None:
        day = (start.date() - week_start).days
        if not 0 <= day <= 6:
            return
        y0, y1 = max(_hour(start), top), min(_hour(end), bottom)
        if y1 <= y0:  # entirely outside the study-day window
            return
        fig.add_shape(type="rect", x0=day + 0.04, x1=day + 0.96, y0=y0, y1=y1, fillcolor=fill, opacity=opacity,
                      line=dict(color=line, width=1.5, dash=dash), layer="between")
        if text and (y1 - y0) >= 0.5:
            fig.add_annotation(x=day + 0.5, y=(y0 + y1) / 2, text=_short(text), showarrow=False,
                               font=dict(size=10, color=ink), align="center")
        fig.add_trace(go.Scatter(x=[day + 0.5], y=[(y0 + y1) / 2], mode="markers", marker=dict(opacity=0, size=18),
                                 hoverinfo="text", hovertext=hover, showlegend=False))

    for o in occupied:
        colour = colours.get(o.subject or "", BLOCKED_COLOUR)
        box(o.start, o.end, colour if o.subject else BLOCKED_COLOUR, 0.25, colour if o.subject else BLOCKED_COLOUR, "dot",
            o.label, f"{o.label}<br>{o.start:%H:%M}-{o.end:%H:%M}")
    for s in sessions:
        colour = colours.get(s.subject, PALETTE[0])
        mark = {"done": "✓ ", "missed": "✗ "}.get(s.status, "")
        box(s.start, s.end, colour, 0.35 if s.status == "missed" else 1.0, colour, "solid", f"{mark}{s.title}",
            f"{mark}{s.title}<br>{s.subject}<br>{s.start:%H:%M}-{s.end:%H:%M} ({s.status})",
            ink="#1f2933" if s.status == "missed" else "white")
    for name in sorted({o.subject for o in occupied if o.subject} | {s.subject for s in sessions}):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=name,
                                 marker=dict(size=10, color=colours.get(name, PALETTE[0]), symbol="square")))
    if now is not None and 0 <= (now.date() - week_start).days <= 6 and top <= _hour(now) <= bottom:
        day = (now.date() - week_start).days
        fig.add_shape(type="line", x0=day, x1=day + 1, y0=_hour(now), y1=_hour(now), line=dict(color="#d62728", width=2))

    hours = list(range(int(top), int(bottom) + 1))
    fig.update_layout(
        height=max(520, int(34 * (bottom - top)) + 120), margin=dict(l=50, r=10, t=60, b=20), plot_bgcolor="white",
        xaxis=dict(range=[0, 7], tickmode="array", tickvals=[d + 0.5 for d in range(7)],
                   ticktext=[f"{WEEKDAYS[d][:3]} {week_start.fromordinal(week_start.toordinal() + d):%d %b}" for d in range(7)],
                   side="top", showgrid=False, fixedrange=True),
        yaxis=dict(range=[bottom, top], tickmode="array", tickvals=hours, ticktext=[f"{h:02d}:00" for h in hours],
                   gridcolor="#e6e9ee", fixedrange=True),
        legend=dict(orientation="h", y=-0.02), hovermode="closest")
    for d in range(1, 7):
        fig.add_shape(type="line", x0=d, x1=d, y0=top, y1=bottom, line=dict(color="#e6e9ee", width=1), layer="below")
    return fig
