"""Rules, stewards and people/business questions answered without a language model.

The engine finds the most relevant official text (regulation clauses, stewards' decisions, article passages)
and presents it with citations. With the AI assistant enabled the same sources are combined into prose.
"""
from __future__ import annotations

import re

from .. import blocks as B
from ..agent import tools as T
from ..knowledge import index as kb
from .nlu import Query


def _first_sentences(text: str, n: int = 2, limit: int = 420) -> str:
    parts = re.split(r"(?<=[.;])\s+", text.strip())
    out = " ".join(parts[:n])
    return out[:limit] + ("…" if len(out) > limit else "")


def _sources(items: list[dict]) -> dict:
    return {"type": "sources", "items": [{**s, "n": i + 1, "cited": True} for i, s in enumerate(items)]}


def _rules(text: str) -> tuple[list[str], list[dict]]:
    hits = kb.index().search(text, k=4, kinds=["regulation"])
    lines, src = [], []
    for _, c in hits:
        src.append({"title": c["title"], "url": c["url"], "kind": "regulation", "snippet": c["text"][:220]})
        lines.append(f"- **{c['title']}** – {_first_sentences(c['text'])} [{len(src)}]")
    return lines, src


def answer(q: Query, text: str) -> list[dict]:
    if kb.index().n == 0:
        return [B.notice("The rules and stewards' knowledge base has not been built on this server yet "
                         "(`python -m pitwall.knowledge.ingest`).", "warning")]
    out: list[dict] = []
    if q.intent == "rules":
        lines, src = _rules(text)
        if not lines:
            return [B.notice("I couldn't find a regulation matching that question.", "warning")]
        out.append(B.text("The most relevant clauses of the FIA rulebook (2026 F1 Regulations and International Sporting Code):\n\n"
                          + "\n".join(lines)))
        out.append(_sources(src))
    elif q.intent == "stewards":
        driver = None
        if q.drivers:
            try:
                from ..engine.nlu import roster
                r = roster(q.year)
                ln = r.loc[r["code"] == q.drivers[0], "last_name"]
                driver = str(ln.iat[0]) if len(ln) else None
            except Exception:  # noqa: BLE001
                driver = None
        gp = None
        if q.round:
            try:
                from ..data import catalog
                s = catalog.season(q.year)
                gp = s.loc[s["round"] == q.round, "gp"].iat[0]
            except Exception:  # noqa: BLE001
                gp = None
        res = T.stewards_tool(text, year=q.year if (q.round or "year" in q.explicit) else None, driver=driver, grand_prix=gp)
        src = list(res.sources)
        if not src:
            out.append(B.notice(res.summary, "info"))
        else:
            decs = {d["url"]: d for d in kb.decisions()}
            lines = []
            for i, s in enumerate(src[:6], 1):
                d = decs.get(s["url"], {})
                who = f"Car {d.get('car')} {d.get('driver') or ''}".strip() if d.get("car") else (d.get("competitor") or "")
                outcome = ", ".join(d.get("penalties") or [])
                why = _first_sentences(d.get("reason") or d.get("body") or "", 2, 300)
                lines.append(f"- **{d.get('year')} {d.get('event')}** – {who}: {d.get('infringement') or d.get('title')} → "
                             f"**{outcome}**. {why} [{i}]")
            out.append(B.text("Stewards' decisions that match (official FIA documents):\n\n" + "\n".join(lines)))
            out += res.blocks
        rule_lines, rule_src = _rules(text)
        if rule_lines:
            off = len(src)
            out.append(B.text("The rules that apply:\n\n" + "\n".join(
                re.sub(r"\[(\d+)\]$", lambda m: f"[{int(m.group(1)) + off}]", ln) for ln in rule_lines[:2])))
            src += rule_src[:2]
        if q.round and q.drivers:
            try:
                inc = T.incidents_tool(q.year, gp, q.session or "Race", q.drivers[0])
                out += inc.blocks
            except Exception:  # noqa: BLE001
                pass
        out.append(B.notice("Stewards judge each incident on its own circumstances, so similar-looking cases can end "
                            "differently. Open the documents for their full reasoning."))
        out.append(_sources(src))
    else:
        res = T.knowledge_tool(text)
        if not res.sources:
            return [B.notice(res.summary, "info")]
        hits = kb.index().search(text, k=4, kinds=["wiki"])
        lines = [f"- **{c['title']}** – {_first_sentences(c['text'], 3, 520)} [{i}]" for i, (_, c) in enumerate(hits, 1)]
        out.append(B.text("From the knowledge base (Wikipedia articles, snapshot at build time):\n\n" + "\n".join(lines)))
        out.append(_sources(res.sources[:len(lines)]))
    out.append(B.notice("Answered by the built-in engine by retrieving the most relevant official text. With the AI "
                        "assistant enabled, Pitwall writes these sources up as one answer."))
    return out
