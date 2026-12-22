"""Rules, stewards and people/business questions answered without a language model.

The same searches the AI agent uses (agent/rulings.py, agent/passages.py) quote the most relevant official text;
this module picks the search and joins the results under one numbered list of sources.
"""
from __future__ import annotations

import re

from .. import blocks as B
from ..agent.base import ToolResult
from ..agent.passages import knowledge_tool
from ..agent.rulings import incidents_tool, regulations_tool, stewards_tool
from ..data import catalog
from ..knowledge import index as kb
from .nlu import Query, roster


def _joined(results: list[ToolResult]) -> list[dict]:
    """Blocks of several searches, with their citations renumbered to one list of sources."""
    out, sources = [], []
    for r in results:
        off = len(sources)
        sources += r.sources
        for b in r.blocks:
            if b["type"] == "text" and off:
                b = {**b, "markdown": re.sub(r"\[(\d+)\]", lambda m, o=off: f"[{int(m.group(1)) + o}]", b["markdown"])}
            out.append(b)
    if sources:
        out.append({"type": "sources", "items": [{**s, "n": i, "cited": True} for i, s in enumerate(sources, 1)]})
    return out


def _stewards(q: Query, text: str) -> list[ToolResult]:
    gp = None
    if q.round:
        s = catalog.season(q.year)
        hit = s.loc[s["round"] == q.round, "gp"] if len(s) else []
        gp = str(hit.iat[0]) if len(hit) else None
    if gp and q.drivers:                                   # one driver's incident: decision, rule, cost and precedent
        try:
            return [incidents_tool(q.year, gp, q.session or "Race", q.drivers[0])]
        except LookupError:
            pass
    surname = None
    if q.drivers:
        r = roster(q.year)
        hit = r.loc[r["code"] == q.drivers[0], "last_name"]
        surname = str(hit.iat[0]) if len(hit) else None
    found = stewards_tool(text, year=q.year if (gp or "year" in q.explicit) else None, driver=surname, grand_prix=gp)
    return [found, regulations_tool(text)] if found.sources else [found]


def answer(q: Query, text: str) -> list[dict]:
    if kb.index().n == 0:
        return [B.notice("The rules and stewards' knowledge base has not been built on this server yet "
                         "(`python -m pitwall.knowledge.ingest`).", "warning")]
    results = [regulations_tool(text)] if q.intent == "rules" else _stewards(q, text) if q.intent == "stewards" \
        else [knowledge_tool(text, question=text)]
    blocks = _joined(results)
    return blocks or [B.notice(results[0].summary, "info")]
