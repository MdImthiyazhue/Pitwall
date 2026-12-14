"""Shared Plotly look: dark pit-wall surface, team colours, one y-axis per panel, legend below.

Identity is never colour alone: teammates share a team colour, so the second driver of a team is
drawn dashed (lines) or with an open marker, and every multi-series chart has a legend.
"""
from __future__ import annotations

import plotly.graph_objects as go

from .data.session import COMPOUND_COLOURS

SURFACE = "#15151c"
GRID = "#262631"
AXIS = "#3a3a48"
TEXT = "#e9e9f0"
MUTED = "#9a9aab"
ACCENT = "#ff2a2a"
FONT = "Titillium Web, Inter, system-ui, -apple-system, Segoe UI, sans-serif"
COMPOUND_SYMBOL = {"SOFT": "circle", "MEDIUM": "diamond", "HARD": "square", "INTERMEDIATE": "triangle-up",
                   "WET": "triangle-down", "UNKNOWN": "x"}
_ = COMPOUND_COLOURS


def style(fig: go.Figure, height: int = 420, legend: bool = True, x_title: str | None = None,
          y_title: str | None = None, margin: dict | None = None) -> go.Figure:
    fig.update_layout(
        height=height, template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT, size=12), margin=margin or dict(l=56, r=20, t=16, b=56),
        hoverlabel=dict(bgcolor="#1d1d27", bordercolor=AXIS, font=dict(family=FONT, color=TEXT)),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="top", y=-0.16, xanchor="left", x=0, font=dict(color=MUTED, size=11),
                    bgcolor="rgba(0,0,0,0)"),
        hovermode="closest",
    )
    fig.update_xaxes(gridcolor=GRID, zerolinecolor=AXIS, linecolor=AXIS, tickfont=dict(color=MUTED), title_font=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=AXIS, linecolor=AXIS, tickfont=dict(color=MUTED), title_font=dict(color=MUTED))
    if x_title:
        fig.update_xaxes(title_text=x_title)
    if y_title:
        fig.update_yaxes(title_text=y_title)
    return fig


def driver_line(colour: str, second: bool, width: float = 2.0) -> dict:
    return dict(color=colour, width=width, dash="dash" if second else "solid")


def driver_marker(colour: str, second: bool, size: int = 8, symbol: str = "circle") -> dict:
    if second:
        return dict(color="rgba(0,0,0,0)", size=size, symbol=symbol, line=dict(color=colour, width=2))
    return dict(color=colour, size=size, symbol=symbol, line=dict(color=SURFACE, width=1))


def lap_tick(seconds: float) -> str:
    m, s = divmod(seconds, 60)
    return f"{int(m)}:{s:06.3f}"
