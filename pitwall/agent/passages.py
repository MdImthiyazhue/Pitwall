"""Background knowledge: articles, fact boxes and news, and picking the sentence that answers a question."""
from __future__ import annotations

import re
from datetime import datetime

from .. import blocks as B
from ..knowledge import index as kb
from .base import ToolResult


def best_sentences(text: str, query: str, n: int = 3, limit: int = 600) -> str:
    """The sentences of a passage that best match the question, in their original order (extractive, no rewriting)."""
    sents = [x.strip() for x in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“])", text) if len(x.strip()) > 20]
    if not sents:
        return text[:limit]
    q = set(kb.tokens(kb.expand(query)))
    scored = sorted(range(len(sents)), key=lambda i: -len(q & set(kb.tokens(sents[i]))))[:n]
    out = " ".join(sents[i] for i in sorted(scored))
    return out[:limit] + ("…" if len(out) > limit else "")


def _opening_passage(c: dict) -> dict | None:
    """The first passage of the article a passage belongs to (ids end in ':Introduction:0')."""
    if c.get("id", "").endswith(":0"):
        return c
    want = c.get("id", "").rsplit(":", 1)[0] + ":0"
    return next((x for x in kb.index().chunks if x.get("id") == want), None)


def best_sentence(hits: list[tuple[float, dict]], query: str) -> tuple[int, str]:
    """The single sentence across the top passages that best matches the question (quoted, not rewritten)."""
    q = set(kb.tokens(kb.expand(query)))
    who = bool(re.match(r"\s*(who|what) (is|was|are)\b", query, re.I))
    idf = kb.index().idf
    top = max((idf.get(t, 0.0) for t in q), default=1.0) or 1.0
    weight = {t: max(idf.get(t, top), 0.5) / top for t in q}   # rare, telling words ("engineer") count most
    # Words naming the subject (an article title: "Max Verstappen") say who; the rest say what is asked
    # ("race engineer", "2027"): a sentence must answer the what.
    names = set().union(*(set(kb.tokens(c["title"].split(" – ")[0])) for _, c in hits)) if hits else set()
    asked = q - names
    for t in asked:
        weight[t] *= 3.5 if t.isdigit() else 2.5    # a year in the question ("2027") pins the answer down
    if not asked:
        # "Who is Fred Vasseur?": every word names the subject, so the answer is how their article opens.
        for i, (_, c) in enumerate(hits, 1):
            subject = c["title"].split(" – ")[0]
            if q <= set(kb.tokens(subject)):
                # the article's opening passage, even when only a later section matched
                opening = next((x for x in kb.index().chunks if x.get("id") == f"wiki:{subject}:Introduction:0"), None) \
                    or (_opening_passage(c) if c.get("heading") == "Introduction" else None)
                if opening is None:
                    continue
                first = re.split(r"(?<=[.!?])\s+(?=[A-Z(\"“])", opening["text"].strip())[0]
                return i, first[:400]
    best = (-1.0, 1, "")
    for i, (score, c) in enumerate(hits, 1):
        # A passage *about* the subject (its title names it) beats one that merely mentions it.
        title_words = set(kb.tokens(c["title"].split(" – ")[0]))
        about = len(q & title_words)
        for sent in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“])", c["text"]):
            if len(sent) < 30 or not sent[0].isupper():
                continue
            toks = kb.tokens(sent)
            density = sum(weight[t] for t in q & set(toks)) / (1 + 0.05 * len(toks))
            # being in the subject's own article only matters when the question is about the subject itself
            val = density + (0.6 * min(about, 2) if not asked else 0) + (0.8 if who and c.get("heading") == "Introduction" else 0) + 0.01 * score
            if val > best[0]:
                best = (val, i, sent.strip())
    return best[1], best[2][:400]


def fact_answer(question: str, offset: int) -> tuple[list[str], list[dict]]:
    """Answer from the subject's Wikipedia infobox when the question asks for a field it holds."""
    from ..knowledge import facts
    found = facts.lookup(question)
    if not found:
        return [], []
    f, hits = found
    src = [{"title": f"{f['title']} (Wikipedia infobox, fetched {f.get('fetched') or 'at build time'})", "url": f["url"],
            "kind": "article", "snippet": "; ".join(f"{k}: {v['value']}" for k, v in list(f["fields"].items())[:4])[:220]}]
    n = offset + 1
    if not hits:
        return [], []
    lines = []
    for key, v in hits[:4]:
        cite = f"[{n}]"
        for r in v.get("refs") or []:
            if r.get("url"):
                src.append({"title": f"{r.get('publisher') or 'Source'}: {r.get('title') or r['url']}" + (f" ({r['date']})" if r.get("date") else ""),
                            "url": r["url"], "kind": "article", "snippet": f"Reference for {f['title']} – {key}"})
                cite += f"[{offset + len(src)}]"
        lines.append(f"**{key.capitalize()} – {f['title']}:** {v['value']} {cite}")
    return [f"From the {f['title']} article's infobox, as of {f.get('fetched') or 'the last build'}:"] + [f"- {x}" for x in lines], src


def _fetched(c: dict) -> str:
    if c.get("fetched"):
        return c["fetched"]
    try:
        p = kb.kb_dir() / "wiki_chunks.jsonl"
        return datetime.fromtimestamp(p.stat().st_mtime).strftime("%d %b %Y")
    except OSError:
        return "build date unknown"


TOPICS = {"people": ["people"], "teams": ["teams"], "business": ["business"], "controversies": ["controversies"],
          "seasons_and_races": ["seasons", "races"]}


_KNOWN_TITLES: dict[int, set[str]] = {}


def _known_titles() -> set[str]:
    idx = kb.index()
    if id(idx) not in _KNOWN_TITLES:
        _KNOWN_TITLES.clear()
        _KNOWN_TITLES[id(idx)] = {c["title"].split(" – ")[0] for c in idx.chunks if c.get("kind") == "wiki"}
    return _KNOWN_TITLES[id(idx)]


def covers(hit: dict | None, query: str) -> bool:
    """Does a saved passage answer the question: from an article about its subject (the article's title shares a
    word with the question, e.g. "Gianpiero Lambiase"), containing all the question's informative words?"""
    if hit is None:
        return False
    q = set(kb.tokens(query)) - {"formula", "one", "f1", "season", "current", "who", "will"}
    about = q & set(kb.tokens(hit["title"].split(" – ")[0]))
    return bool(about) and q <= set(kb.tokens(hit["text"] + " " + hit["title"]))


def knowledge_tool(query: str, topic: str | None = None, k: int = 6, question: str = "") -> ToolResult:
    from ..knowledge import live
    hits = kb.index().search(query, k=8, kinds=["wiki"], categories=TOPICS.get(topic or "", None))
    if not hits and topic:
        hits = kb.index().search(query, k=8, kinds=["wiki"])
    # People, roles and recent changes often live in articles the saved knowledge base does not hold:
    # look them up on Wikipedia now unless a saved passage already covers the question.
    # Facts are looked up from the user's own words first, then the planner's search terms.
    fact_lines, fact_src = fact_answer(question, 0) if question else ([], [])
    if not fact_lines:
        fact_lines, fact_src = fact_answer(query, 0)
    # A fact box can answer one field ("principal") while the question is about someone else entirely, so the
    # live lookup runs whenever no saved passage about the subject covers the question.
    if not any(covers(c, query) for _, c in hits[:3]):
        fresh = live.lookup(query, question, _known_titles())
        hits = live.rank(f"{query} {question}", hits, fresh, k)
    hits = hits[:k]
    if not hits:
        return ToolResult("Nothing found in the knowledge base for that.")
    lines, src = [], []
    for i, (_, c) in enumerate(hits, 1):
        lines.append(f"[{i}] {c['title']}: {c['text'][:1200]}")
        src.append({"title": f"{c['title']} (Wikipedia, {'looked up live' if c.get('live') else 'fetched'} {_fetched(c)})",
                    "url": c["url"], "kind": "article", "snippet": c["text"][:220]})
    lead_i, lead = best_sentence(hits[:4], f"{question} {query}" if question else query)
    md = []
    if fact_lines:                                   # renumber the facts' citations after the passages
        fact_lines, fact_src = fact_answer(question, len(src)) if question else ([], [])
        if not fact_lines:
            fact_lines, fact_src = fact_answer(query, len(src))
    if fact_lines:
        src += fact_src
        md += fact_lines + [""]
    md += [f"**Most relevant passage:** “{lead}” [{lead_i}]", "",
          f"Related passages (Wikipedia, fetched {_fetched(hits[0][1])}; very recent edits may not yet be verified):"]
    md += [f"- **{c['title']}**: {best_sentences(c['text'], query, 3, 520)} [{i}]" for i, (_, c) in enumerate(hits[:4], 1)]
    facts_text = ("Current facts (Wikipedia infobox): " + " ".join(re.sub(r"\[\d+\]", "", x) for x in fact_lines) + "\n\n") if fact_lines else ""
    return ToolResult(facts_text + "\n\n".join(lines), [B.text("\n".join(md))], src)


def news_tool(query: str, days: int | None = None) -> ToolResult:
    """Headlines and summaries from F1 outlets that Pitwall has collected (never the articles themselves)."""
    from .. import news
    found = news.search(query, k=6, days=int(days) if days else None)
    if not found:
        return ToolResult("No collected news matches that.")
    lines, md, src = [], [], []
    for i, x in enumerate(found, 1):
        day = datetime.fromisoformat(x["published"]).strftime("%d %B %Y").lstrip("0")
        if x.get("approx"):
            day = f"date not given, on or before {day}"
        outlets = x["source"] + (f" (also {', '.join(x['also'])})" if x["also"] else "")
        lines.append(f"[{i}] {day}, {outlets}: {x['title']}. {x.get('summary') or ''}")
        md.append(f"- **{x['title']}** ({x['source']}, {day}) [{i}]")
        src.append({"title": f"{x['title']} ({x['source']}, {day})", "url": x["url"], "kind": "news",
                    "snippet": (x.get("summary") or "")[:220]})
    note = "News reports collected by Pitwall (headline and summary as published):\n"
    return ToolResult(note + "\n".join(lines), [B.text("**In the news:**\n" + "\n".join(md))], src)
