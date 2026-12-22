"""What every tool is built from: the result type, session lookup, and the text summary the model reads."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..config import SETTINGS
from ..data import catalog
from ..data.catalog import SessionRef

SESSIONS = ["Race", "Qualifying", "Sprint", "Sprint Qualifying", "Practice 1", "Practice 2", "Practice 3"]


@dataclass
class ToolResult:
    summary: str
    blocks: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    session: SessionRef | None = None


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, dict]
    required: list[str]
    fn: Callable[..., ToolResult]
    label: Callable[[dict], str]

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description,
                "parameters": {"type": "OBJECT", "properties": self.params, "required": self.required}}


def resolve_session(year: int | None, grand_prix: str | None, session: str | None) -> SessionRef:
    year = int(year or SETTINGS.default_year)
    name = session if session in SESSIONS else "Race"
    gp = (grand_prix or "").strip()
    if not gp or gp.lower() in ("latest", "last", "most recent", "previous"):
        rnd = None
    else:
        rnd = catalog.match_gp(gp, year)
        if rnd is None:
            raise LookupError(f"No {year} Grand Prix matches '{gp}'. Use the calendar tool to see the races.")
    try:
        return catalog.find(year, rnd, name)
    except LookupError:
        if name.startswith("Practice"):
            for alt in ("Practice 2", "Practice 1", "Practice 3"):
                try:
                    return catalog.find(year, rnd, alt)
                except LookupError:
                    continue
        raise


def summarise(blocks: list[dict], limit: int = 5000) -> str:
    out = []
    for b in blocks:
        if b["type"] in ("text", "notice"):
            out.append(b["markdown"])
        elif b["type"] == "kpis":
            out.append("; ".join(f"{k['label']}: {k['value']}" + (f" ({k['hint']})" if k.get("hint") else "") for k in b["items"]))
        elif b["type"] == "table":
            rows = [" | ".join("" if v is None else str(v) for v in r) for r in b["rows"][:12]]
            out.append(f"Table '{b.get('title') or ''}': " + " | ".join(b["columns"]) + "\n" + "\n".join(rows))
        elif b["type"] == "podium":
            out.append("Podium: " + ", ".join(f"P{e['position']} {e['name']} ({e['team']}) {e.get('time', '')}" for e in b["entries"]))
        elif b["type"] == "chart" and b.get("title"):
            out.append(f"[Chart shown to the user: {b['title']}]")
    return "\n".join(out)[:limit]


def analysis_result(blocks: list[dict], ref: SessionRef | None, what: str) -> ToolResult:
    label = ref.label if ref else what
    return ToolResult(summarise(blocks), [b for b in blocks if b["type"] != "suggestions"],
                      [{"title": f"Pitwall analysis: {what} – {label}", "url": None, "kind": "analysis",
                        "snippet": "Computed from official F1 timing data (OpenF1)."}], ref)


def driver_codes(v) -> list[str]:
    return [str(d).upper()[:3] for d in (v or []) if str(d).strip()]
