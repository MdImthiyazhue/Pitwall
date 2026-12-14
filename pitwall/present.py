"""Decide what an answer shows, by the kind of question asked.

Analyses produce more than any one question needs (several charts, tables, KPIs). The answer shows what
the question asks for and offers the rest as one-click options:

  short_fact   "Who won?" "Who is...?" "How many...?"  -> the written answer and key figures; charts offered
  explanation  "Why...?" "How did...?"                  -> answer, figures and the single most telling chart
  comparison   "X vs Y", "compare"                       -> answer, figures and the head-to-head chart
  visual       "show / plot / chart / map / trace"       -> every chart
  full_report  "report", "everything", "deep dive"       -> everything
"""
from __future__ import annotations

import re

FORMATS = ["short_fact", "explanation", "comparison", "visual", "full_report"]
_VISUAL = re.compile(r"\b(show|plot|chart|graph|visuali[sz]e|map|trace|draw|picture|display)\b", re.I)
_REPORT = re.compile(r"\b(report|everything|deep dive|full analysis|full breakdown|debrief)\b", re.I)
_COMPARE = re.compile(r"\b(vs\.?|versus|compare|compared|comparison|against|head[- ]to[- ]head|better than|ahead of|beat)\b", re.I)
_SHORT = re.compile(r"^\s*(who|what|when|where|which|how many|how much|is|was|did|does|can)\b", re.I)
_WHY = re.compile(r"\b(why|how did|how come|explain|reason|what made|was it fair)\b", re.I)


def guess_format(question: str) -> str:
    q = question or ""
    if _REPORT.search(q):
        return "full_report"
    if _VISUAL.search(q):
        return "visual"
    if _COMPARE.search(q):
        return "comparison"
    if _WHY.search(q):
        return "explanation"
    if _SHORT.search(q):
        return "short_fact"
    return "explanation"


ALWAYS = {"text", "notice", "kpis", "podium", "sources", "suggestions"}


def arrange(blocks: list[dict], fmt: str | None = None, question: str = "") -> list[dict]:
    """Mark blocks the question does not need as optional (shown on request), keeping their order."""
    fmt = fmt if fmt in FORMATS else guess_format(question)
    if fmt in ("visual", "full_report"):
        return [{**b, "optional": False} for b in blocks]
    keep_charts = 0 if fmt == "short_fact" else 1
    out, shown_charts = [], 0
    for b in blocks:
        t = b.get("type")
        if t in ALWAYS:
            out.append({**b, "optional": False})
        elif t == "chart" and shown_charts < keep_charts:
            shown_charts += 1
            out.append({**b, "optional": False})
        else:
            out.append({**b, "optional": True})
    return out
