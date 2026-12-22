"""Rules and rulings: the FIA rulebook, stewards' decisions, and one driver's incident explained with its rule,
what the penalty cost and how comparable cases were judged."""
from __future__ import annotations

import re
from collections import Counter

import pandas as pd

from .. import blocks as B
from ..analysis import race
from ..data import catalog
from ..data.session import load_ref
from ..knowledge import index as kb
from .base import ToolResult, resolve_session
from .passages import best_sentences


# --------------------------------------------------------------------------- incidents
def incidents_tool(year=None, grand_prix=None, session=None, driver=None, question: str | None = None) -> ToolResult:
    """Race-control messages and stewards' decisions for one session, optionally one driver."""
    ref = resolve_session(year, grand_prix, session)
    ses = load_ref(ref)
    if not driver and question:                         # "the same thing as Norris" names the driver in the question
        from ..engine import nlu
        named = nlu.parse(question, default_year=ref.year).drivers
        driver = named[0] if len(named) == 1 else None
    rc = ses.race_control
    lines, num = [], None
    if driver:
        num = int(ses.driver(driver.upper()[:3])["driver_number"])
    if len(rc):
        msg = rc["message"].fillna("")
        keep = msg.str.contains(r"INCIDENT|INVESTIGAT|PENALTY|REPRIMAND|DECISION|STEWARDS|NOTED|COLLISION|UNSAFE|DISQUALIF|BLACK AND WHITE", case=False)
        if num is not None:
            keep &= msg.str.contains(rf"\bCAR {num}\b|\({driver.upper()[:3]}\)", case=False)
        for r in rc[keep].itertuples():
            lines.append(f"Lap {int(r.lap) if pd.notna(r.lap) else '?'}: {r.message}")
    decs = [d for d in kb.decisions() if d["year"] == ref.year and _same_event(d["event"], ref.gp)
            and (num is None or d.get("car") == num)]
    decs += _related_rulings(decs, {d["url"] for d in decs})
    src = [_decision_source(d) for d in decs[:12]]
    text = (f"Race control messages ({ref.label}{', car ' + str(num) if num else ''}):\n" + ("\n".join(lines[:40]) or "none")
            + "\n\nStewards' decisions for this event" + (f" involving car {num}" if num else "") + ":\n"
            + ("\n".join(_decision_line(d, i + 1) for i, d in enumerate(decs[:12])) or "none in the knowledge base"))
    who = f"{driver.upper()[:3]} (car {num})" if num else "the field"
    md = [f"**What happened** ({ref.label}): race control logged {len(lines)} incident message(s) for {who}"
          + (f"; the last one: “{lines[-1].split(': ', 1)[-1]}”." if lines else ".")]
    if decs:
        md.append("\n**The stewards' decisions:**\n" + "\n".join(_decision_bullet(d, i) for i, d in enumerate(decs[:6], 1)))
    else:
        md.append("\nNo stewards' decision for this session is in the knowledge base yet.")
    # For a driver's penalties, add the rule they broke and how comparable cases were judged.
    cf_done = False
    if num is not None:
        for d in [x for x in decs if x["kind"] == "decision" and "no further action" not in (x.get("penalties") or [])][:2]:
            rule = (d.get("articles") or [None])[0]
            clause = _rule_text(rule) if rule and not rule.startswith(("ISC", "App")) else None
            if clause:
                src.append({"title": clause["title"], "url": clause["url"], "kind": "regulation", "snippet": clause["text"][:220]})
                text += f"\n\nThe rule cited ({rule}) [{len(src)}]: {clause['text'][:900]}"
                md.append(f"\n**The rule ({rule}):** “{best_sentences(clause['text'], (d.get('infringement') or '') + ' ' + (d.get('fact') or ''), 3, 520)}” [{len(src)}]")
            secs = next((int(re.match(r"(\d+)s", x).group(1)) for x in d.get("penalties") or [] if re.match(r"\d+s time", x)), None)
            if secs and ref.is_race and not cf_done:
                cf = race.without_penalty(ses, driver.upper()[:3], secs)
                if cf:
                    cf_done = True
                    if cf["without"] < cf["actual"]:
                        what = (f"Without the {secs}-second penalty, {cf['code']} would have been classified **P{cf['without']}** "
                                f"instead of P{cf['actual']}, ahead of {', '.join(cf['beaten'])}"
                                + (f" by {cf['margin_behind']:.1f} s" if cf["behind"] in cf["beaten"] and cf["margin_behind"] is not None else "")
                                + ". That assumes the race ran the same way.")
                    else:
                        what = (f"Without the {secs}-second penalty, {cf['code']} would still have been P{cf['actual']}"
                                + (f": {cf['ahead']} was {cf['margin_ahead']:.1f} s further up the road" if cf["ahead"] else "")
                                + ", so the penalty cost no positions.")
                    text += "\n\n" + what
                    md.append(f"\n**What the penalty cost:** {what}")
            head, cases = precedent(d)
            if head:
                text += "\n\n" + head + " Recent examples:"
                bullets = []
                for c in cases:
                    src.append(_decision_source(c))
                    text += "\n" + _decision_line(c, len(src))
                    bullets.append(_decision_bullet(c, len(src)))
                verdict = _consistency(d, cases)
                md.append(f"\n**{head.split(':', 1)[0]}:**{head.split(':', 1)[1]}" + (f" {verdict}" if verdict else "") + "\n" + "\n".join(bullets))
    table = B.table(pd.DataFrame({"Lap": [ln.split(":")[0].replace("Lap ", "") for ln in lines[:40]],
                                  "Message": [ln.split(": ", 1)[-1] for ln in lines[:40]]}), "Race control messages") if lines else None
    # The write-up (decisions, rule, what the penalty cost, precedent) leads; the raw messages follow.
    return ToolResult("\n".join(md) + "\n\nFull record:\n" + text, [B.text("\n".join(md))] + ([table] if table else []), src, ref)


def _same_event(a: str, b: str) -> bool:
    fa, fb = catalog.fold(a).replace(" grand prix", ""), catalog.fold(b).replace(" grand prix", "")
    return fa in fb or fb in fa or fa.split()[0] == fb.split()[0]


def _decision_line(d: dict, n: int | None = None) -> str:
    who = f"Car {d['car']} {d.get('driver') or ''} ({d.get('competitor') or ''})" if d.get("car") else (d.get("competitor") or "")
    tag = f"[{n}] " if n else ""
    if d["kind"] == "decision":
        return (f"{tag}{d['year']} {d['event']}, {d.get('session') or ''}: {who}. Fact: {d.get('fact')}. Infringement: {d.get('infringement')}. "
                f"Decision: {d.get('decision')}. Reason: {(d.get('reason') or '')[:700]}")
    return f"{tag}{d['year']} {d['event']}: {d['title']}. Outcome: {', '.join(d.get('penalties') or [])}. {(d.get('body') or '')[:1200]}"


_EVIDENCE = re.compile(r"^(The Stewards (heard|reviewed|received|examined|considered|summoned)|Competitors are reminded|"
                       r"Decisions of the Stewards)", re.I)


def _reasoning(reason: str, limit: int = 460) -> str:
    """The stewards' actual reasoning: skip the standard 'we heard / reviewed the evidence' sentences."""
    sents = [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[A-Z(])", reason) if x.strip()]
    keep = [x for x in sents if not _EVIDENCE.match(x)] or sents
    out = " ".join(keep[:3])
    return out[:limit] + ("…" if len(out) > limit else "")


def _decision_bullet(d: dict, n: int) -> str:
    who = f"Car {d['car']} {d.get('driver') or ''}".strip() if d.get("car") else (d.get("competitor") or "")
    if d["kind"] == "decision":
        why = _reasoning(d.get("reason") or "")
        return (f"- **{d['year']} {d['event']}**, {d.get('session') or ''}: {who}, {d.get('infringement') or d['title']} → "
                f"**{', '.join(d.get('penalties') or [])}**. {why} [{n}]")
    return f"- **{d['year']} {d['event']}**: {d['title']} → **{', '.join(d.get('penalties') or [])}**. [{n}]"


def _decision_source(d: dict) -> dict:
    return {"title": f"Stewards: {d['year']} {d['event']} – {d['title']}" + (f" (Doc {d['document']})" if d.get("document") else ""),
            "url": d["url"], "kind": "stewards", "snippet": (d.get("decision") or ", ".join(d.get("penalties") or []))[:200]}


# --------------------------------------------------------------------------- rulebook
REG_SECTIONS = {"A": "General", "B": "Sporting", "C": "Technical", "D": "Financial (teams)", "E": "Financial (PU makers)",
                "F": "Operational", "ISC": "International Sporting Code", "B2027": "2027 Sporting"}


def regulations_tool(query: str, section: str | None = None, k: int = 6) -> ToolResult:
    cats = [section] if section in REG_SECTIONS else None
    hits = kb.index().search(query, k=k, kinds=["regulation"], categories=cats)
    if not hits:
        return ToolResult("No matching regulation found in the knowledge base.")
    # A long clause is stored in parts: return every part of each clause found, in order.
    parts_of: dict[tuple, list[dict]] = {}
    for c in kb.index().chunks:
        if c["kind"] == "regulation":
            parts_of.setdefault((c["category"], c["ref"], c["page"]), []).append(c)
    lines, src, shown = [], [], []                     # shown[i] is the clause behind src[i]
    for _, c in hits:
        key = (c["category"], c["ref"], c["page"])
        if key in shown:
            continue
        shown.append(key)
        text = " ".join(x["text"] for x in parts_of.get(key, [c]))
        src.append({"title": c["title"], "url": c["url"], "kind": "regulation", "snippet": text[:220]})
        lines.append(f"[{len(src)}] {c['title']} (page {c['page']}): {text[:3500]}")
    md = ["What the FIA rulebook says:"]
    for i, key in enumerate(shown[:3], 1):
        text = " ".join(x["text"] for x in parts_of.get(key, []))
        title = src[i - 1]["title"]
        md.append(f"- **{title}**: “{best_sentences(text, query, 4, 700)}” [{i}]")
    return ToolResult("\n\n".join(lines), [B.text("\n".join(md))], src)


# --------------------------------------------------------------------------- decisions and precedent
def stewards_tool(query: str = "", year: int | None = None, driver: str | None = None, grand_prix: str | None = None,
                  penalty: str | None = None, k: int = 8) -> ToolResult:
    query = query or " ".join(x for x in (driver, grand_prix, penalty, "stewards decision") if x)
    hits = kb.index().search(f"{query} {penalty or ''}", k=k * 3, kinds=["stewards"], year=int(year) if year else None,
                             driver=driver, event=grand_prix)
    seen, decs = set(), []
    by_url = {d["url"]: d for d in kb.decisions()}
    for _, c in hits:
        d = by_url.get(c["url"])
        if d and d["url"] not in seen:
            if penalty and not any(penalty.lower() in p.lower() for p in d.get("penalties") or []):
                continue
            seen.add(d["url"])
            decs.append(d)
        if len(decs) >= k:
            break
    decs += _related_rulings(decs, seen)
    if not decs:
        return ToolResult("No matching stewards' decision found in the knowledge base"
                          f" ({len(kb.decisions())} documents indexed, seasons {sorted({d['year'] for d in kb.decisions()})}).")
    rows = pd.DataFrame([{"Season": d["year"], "Event": d["event"].replace(" Grand Prix", " GP"), "Session": d.get("session") or "",
                          "Car / driver": (f"{d['car']} {d.get('driver') or ''}" if d.get("car") else (d.get("competitor") or "")),
                          "Offence": (d.get("infringement") or d["title"])[:80], "Outcome": ", ".join(d.get("penalties") or [])} for d in decs])
    md = ["Stewards' decisions found (official FIA documents):"] + [_decision_bullet(d, i) for i, d in enumerate(decs[:6], 1)]
    return ToolResult("\n\n".join(_decision_line(d, i + 1) for i, d in enumerate(decs)),
                      [B.text("\n".join(md)),
                       B.table(rows, "Stewards' decisions found", caption="Official FIA documents; open the sources for the full text.")],
                      [_decision_source(d) for d in decs])


_OFFENCE_WORDS = re.compile(r"leaving the track|lasting advantage|collision|unsafe release|impeding|speeding|track limits|"
                            r"false start|safety car|red flag|forcing .* off|overtaking .* yellow|yellow flag|tyre|parc ferm|"
                            r"pit entry|pit exit|blue flag|technical|weight|plank|fuel", re.I)


def precedent(d: dict, limit: int = 5) -> tuple[str, list[dict]]:
    """How comparable cases were judged: same rule cited and the same kind of offence, other events."""
    rule = (d.get("articles") or [None])[0]
    words = {w.lower() for w in _OFFENCE_WORDS.findall(f"{d.get('infringement') or ''} {d.get('fact') or ''} {d['title']}")}
    if not rule and not words:
        return "", []
    scored = []
    for r in kb.decisions():
        if r["url"] == d["url"] or r["kind"] != "decision" or not (rule and rule in (r.get("articles") or [])):
            continue
        text = f"{r.get('infringement') or ''} {r.get('fact') or ''} {r['title']}".lower()
        scored.append((sum(w in text for w in words), r))
    if not scored:
        return "", []
    best = max(n for n, _ in scored)
    same = [r for n, r in scored if n == best]          # cases sharing the most features of this offence
    outcomes = Counter(p for r in same for p in (r.get("penalties") or ["other"]))
    seasons = sorted({r["year"] for r in same})
    head = (f"Precedent: {len(same)} other decisions under {rule}" + (f" for {'/'.join(sorted(words))}" if words else "")
            + (f" in {seasons[0]}: " if seasons[0] == seasons[-1] else f" in {seasons[0]}-{seasons[-1]}: ") + ", ".join(f"{n} × {k}" for k, n in outcomes.most_common(6)) + ".")
    recent = sorted(same, key=lambda r: (r["year"], r.get("document") or 0), reverse=True)[:limit]
    return head, recent


def _consistency(d: dict, cases: list[dict]) -> str:
    """Is this outcome in line with comparable cases? Computed, not judged by a model."""
    mine = set(d.get("penalties") or [])
    if not cases or not mine:
        return ""
    same = [c for c in cases if set(c.get("penalties") or []) & mine]
    other = [c for c in cases if c not in same]
    if not other:
        return f"This outcome ({', '.join(sorted(mine))}) matches every comparable case shown."
    diff = "; ".join(f"{c['event'].replace(' Grand Prix', '')} {c['year']}: {', '.join(c.get('penalties') or [])}" for c in other[:3])
    return (f"{len(same)} of {len(cases)} comparable cases shown ended the same way; the others differ ({diff}). "
            "Their reasons show which circumstances changed the outcome.")


def _rule_text(ref: str) -> dict | None:
    for _, c in kb.index().search(ref, k=5, kinds=["regulation"]):
        if str(c.get("ref", "")).startswith(ref.split(".")[0]) and ref in f"{c.get('ref')} {c['text']}":
            return c
    return None


def _related_rulings(decs: list[dict], seen: set) -> list[dict]:
    """Right-of-review and other rulings that refer to one of these decisions by its document number."""
    out = []
    for d in decs:
        if not d.get("document"):
            continue
        pat = re.compile(rf"document[\s_]*(?:no\.?\s*)?{d['document']}\b", re.I)
        for r in kb.decisions():
            if r["url"] in seen or r["kind"] == "decision" or r["year"] != d["year"] or r["event"] != d["event"]:
                continue
            if pat.search(f"{r['title']} {r['file']} {r.get('body') or ''}"):
                seen.add(r["url"])
                out.append(r)
    return out
