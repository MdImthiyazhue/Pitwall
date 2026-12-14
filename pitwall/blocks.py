"""An answer is a list of blocks the UI knows how to draw: text, KPIs, charts, tables, a podium...

Blocks are plain JSON so the same answer can be streamed to the chat, rendered on a dashboard
or written into an HTML report.
"""
from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio


def _clean(v: Any) -> Any:
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if not math.isfinite(float(v)) else round(float(v), 4)
    if isinstance(v, (pd.Timestamp,)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if v is pd.NA or v is pd.NaT:
        return None
    return v


def text(markdown: str) -> dict:
    return {"type": "text", "markdown": markdown.strip()}


def notice(markdown: str, level: str = "info") -> dict:
    return {"type": "notice", "level": level, "markdown": markdown.strip()}


def kpis(items: list[tuple[str, str] | tuple[str, str, str]]) -> dict:
    out = []
    for it in items:
        label, value = it[0], it[1]
        out.append({"label": label, "value": value, "hint": it[2] if len(it) > 2 else None})
    return {"type": "kpis", "items": out}


def chart(fig: go.Figure, title: str | None = None, caption: str | None = None, height: int | None = None) -> dict:
    spec = json.loads(pio.to_json(fig, validate=False, engine="json"))
    if height:
        spec.setdefault("layout", {})["height"] = height
    return {"type": "chart", "title": title, "caption": caption, "figure": spec}


def table(df: pd.DataFrame, title: str | None = None, caption: str | None = None,
          formats: dict[str, str] | None = None, max_rows: int = 40) -> dict:
    df = df.head(max_rows)
    formats = formats or {}
    rows = []
    for _, r in df.iterrows():
        row = []
        for c in df.columns:
            v = r[c]
            if c in formats and v is not None and not (isinstance(v, float) and not math.isfinite(v)):
                try:
                    v = formats[c].format(v)
                except (ValueError, TypeError):
                    pass
            row.append(_clean(v))
        rows.append(row)
    return {"type": "table", "title": title, "caption": caption, "columns": [str(c) for c in df.columns], "rows": rows}


def podium(entries: list[dict]) -> dict:
    return {"type": "podium", "entries": [{k: _clean(v) for k, v in e.items()} for e in entries]}


def suggestions(items: list[str]) -> dict:
    return {"type": "suggestions", "items": items[:6]}


def fmt_lap(seconds: float | None) -> str:
    if seconds is None or not np.isfinite(seconds):
        return "–"
    m, s = divmod(float(seconds), 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def fmt_gap(seconds: float | None, plus: bool = True) -> str:
    if seconds is None or not np.isfinite(seconds):
        return "–"
    return f"{'+' if plus and seconds >= 0 else ''}{seconds:.3f}s"
