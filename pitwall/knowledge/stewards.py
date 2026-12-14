"""Turn FIA stewards' decision PDFs into structured incident records.

A standard decision has labelled fields: No / Driver, Competitor, Time, Session, Fact, Infringement,
Decision, Reason. Right-of-review and other rulings are free text and are kept whole. From the decision
text the penalty is classified (time penalty, grid drop, reprimand, fine, disqualification, no further
action...) and the regulation articles cited are extracted, so incidents can be compared with precedent.
"""
from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

LABELS = ["No / Driver", "Competitor", "Time", "Session", "Fact", "Infringement", "Offence", "Decision", "Reason"]
_LABEL_RE = re.compile(r"^(No\s*/\s*Driver|Competitor|Time|Session|Fact|Infringement|Offence|Decision|Reason)\b\s*:?\s*(.*)$")
# The standard footer (right of appeal, independence of the stewards) wraps across lines.
BOILERPLATE = re.compile(r"(Competitors\s+are\s+reminded\s+that\s+they\s+have\s+the\s+right\s+to\s+appeal.*|"
                         r"Decisions\s+of\s+the\s+Stewards\s+are\s+taken\s+independently.*)$", re.S)


def text_of(path: str | Path) -> str:
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def _title_from_file(name: str) -> str:
    t = re.sub(r"^doc_\d+_-_", "", name.rsplit(".", 1)[0])
    t = re.sub(r"_\d$", "", t)
    t = re.sub(r"^\d{4}_[a-z_]+?_grand_prix_-_", "", t)
    return t.replace("_-_", " – ").replace("_", " ").strip().capitalize()


def classify_penalty(decision: str) -> list[str]:
    d = decision.lower()
    out = []
    if re.search(r"no further action|no action", d):
        out.append("no further action")
    m = re.search(r"(\d+)\s*(?:-|\s)?second(?:s)?\s+(?:time\s+)?penalty", d)
    if m:
        out.append(f"{m.group(1)}s time penalty")
    if "drive through" in d or "drive-through" in d:
        out.append("drive-through")
    if "stop and go" in d or "stop/go" in d or "stop-go" in d:
        out.append("stop-and-go")
    m = re.search(r"(\d+)\s*(?:-|\s)?(?:place|position)s?\s+grid", d) or re.search(r"drop of (\d+) grid", d)
    if m:
        out.append(f"{m.group(1)}-place grid drop")
    elif "back of the grid" in d or "pit lane start" in d or "start from the pit lane" in d:
        out.append("back of grid / pit lane start")
    if "reprimand" in d:
        out.append("reprimand")
    if "warning" in d:
        out.append("warning")
    m = re.search(r"(?:€|eur|euros?)\s*([\d,.]+)|([\d,.]+)\s*(?:€|euros?)", d)
    if m and "fine" in d:
        out.append(f"fine €{(m.group(1) or m.group(2)).rstrip('.,')}")
    elif "fine" in d:
        out.append("fine")
    if "disqualif" in d:
        out.append("disqualification")
    m = re.search(r"(\d+)\s+penalty points?", d)
    if m:
        out.append(f"{m.group(1)} penalty point{'s' if m.group(1) != '1' else ''}")
    if "lap time" in d and "delet" in d:
        out.append("lap time deleted")
    if re.search(r"petition.{0,200}(dismiss|reject|refus|fails? to reach|not (?:be )?accepted)|no significant and relevant new element|"
                 r"high threshold", d, re.S):
        out.append("review rejected")
    elif re.search(r"significant and relevant new element (?:does|did) exist|petition .{0,80}(?:is|was) (?:accepted|granted)", d, re.S):
        out.append("review granted")
    return out or ["other"]


def articles_cited(text: str) -> list[str]:
    refs = re.findall(r"\b([A-F]\d{1,2}(?:\.\d{1,2}){1,3})\b", text)
    refs += [f"ISC {r}" for r in re.findall(r"Article\s+(\d{1,2}(?:\.\d{1,2}){0,3}(?:\.[a-z])?)\s+of the (?:FIA )?International Sporting Code", text)]
    refs += [f"App. L {r}" for r in re.findall(r"Article\s+(\d+(?:\.\d+)*[a-z]?)\s+of (?:Chapter \w+ of )?Appendix L", text)]
    return list(dict.fromkeys(refs))


def parse(path: str | Path, meta: dict) -> dict:
    return parse_text(text_of(path), meta)


def parse_text(raw: str, meta: dict) -> dict:
    text = BOILERPLATE.sub("", raw).strip()
    lines = [ln.strip() for ln in text.split("\n")]
    fields: dict[str, str] = {}
    cur = None
    for ln in lines:
        m = _LABEL_RE.match(ln)
        if m and (m.group(1) != "Time" or cur is None or cur in ("No / Driver", "Competitor")):
            cur = re.sub(r"\s+", " ", m.group(1)).replace("No / Driver", "No / Driver")
            cur = "No / Driver" if cur.startswith("No") else cur
            fields[cur] = m.group(2).strip()
        elif cur:
            if re.match(r"^[A-Z][a-z]+ [A-Z][a-z]+( [A-Z][a-z]+)?( [A-Z][a-z]+ [A-Z][a-z]+)+$", ln) and cur == "Reason":
                break                                       # the stewards' signatures
            fields[cur] += " " + ln
    fields = {k: re.sub(r"\s+", " ", v).strip() for k, v in fields.items()}
    doc_no = re.search(r"Document\s+(\d+)", text)
    date = re.search(r"Date\s+(\d{1,2} \w+ 20\d\d)", text)
    car, driver = None, None
    m = re.match(r"(\d+)\s*[-–]\s*(.+)", fields.get("No / Driver", ""))
    if m:
        car, driver = int(m.group(1)), m.group(2).strip()
    elif re.search(r"car[_ ](\d+)", meta["file"]):
        car = int(re.search(r"car[_ ](\d+)", meta["file"]).group(1))
    decision = fields.get("Decision", "")
    is_review = bool(re.search(r"right_of_review|right-of-review|review", meta["file"], re.I))
    structured = bool(decision and fields.get("Fact")) and not is_review
    body = text if not structured else ""
    return {
        "year": meta["year"], "event": meta["event"], "url": meta["url"], "file": meta["file"],
        "title": _title_from_file(meta["file"]), "document": int(doc_no.group(1)) if doc_no else None,
        "date": date.group(1) if date else None, "car": car, "driver": driver,
        "competitor": fields.get("Competitor"), "session": fields.get("Session"), "fact": fields.get("Fact"),
        "infringement": fields.get("Infringement") or fields.get("Offence"), "decision": decision,
        "reason": fields.get("Reason"), "penalties": classify_penalty(decision if structured else text[-4000:]),
        "articles": articles_cited(" ".join([fields.get("Infringement", ""), fields.get("Reason", ""), decision, body])),
        "kind": "decision" if structured else ("review" if is_review else "ruling"),
        "body": body[:20000],
    }


def to_chunks(rec: dict, max_chars: int = 1800) -> list[dict]:
    head = (f"{rec['year']} {rec['event']} – stewards: {rec['title']}"
            + (f" (Car {rec['car']}{', ' + rec['driver'] if rec['driver'] else ''}{', ' + rec['competitor'] if rec['competitor'] else ''})" if rec["car"] else ""))
    if rec["kind"] == "decision":
        text = " ".join(f"{k}: {rec[f]}." for k, f in (("Session", "session"), ("Fact", "fact"), ("Infringement", "infringement"),
                                                       ("Decision", "decision"), ("Reason", "reason")) if rec.get(f))
        parts = [text]
    else:
        body = re.sub(r"\s+", " ", rec["body"])
        parts = [body[i:i + max_chars] for i in range(0, len(body), max_chars - 200)] or [""]
    out = []
    for i, p in enumerate(parts):
        out.append({"id": f"stw:{rec['year']}:{rec['url'].rsplit('/', 1)[-1]}:{i}", "kind": "stewards", "category": rec["kind"],
                    "year": rec["year"], "source": f"FIA stewards' decisions, {rec['year']} {rec['event']}",
                    "ref": f"Doc {rec['document']}" if rec["document"] else "", "heading": rec["title"], "article": "",
                    "title": head, "text": p, "url": rec["url"], "page": 1,
                    "meta": {"car": rec["car"], "driver": rec["driver"], "competitor": rec["competitor"], "event": rec["event"],
                             "penalties": rec["penalties"], "articles": rec["articles"], "session": rec["session"]}})
    return out
