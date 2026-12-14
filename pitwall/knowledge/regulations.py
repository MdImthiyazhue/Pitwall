"""Split FIA regulation PDFs into citable clauses (e.g. "B1.8.2"), keeping article titles and page numbers."""
from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

HEADER = [re.compile(p) for p in (
    r"^SECTION [A-F]:", r"^\d{1,3}\s*$", r"^[A-F]\s*$", r"^[A-F]\d{1,3}\s*$", r"Formula 1 Regulations - Section",
    r"^©\s*20\d\d", r"^\d{1,2} \w+ 20\d\d\s*$", r"^Issue \d+\s*$", r"^\s*$")]
CONTENTS_LINE = re.compile(r"^(ARTICLE\s+)?[A-F]\d+(\.\d+)*\s.+\s\d{1,3}\s*$")


def _clean_page(text: str) -> list[str]:
    lines = [ln.rstrip() for ln in text.split("\n")]
    head_done, out = False, []
    for ln in lines:
        if not head_done and any(p.search(ln) for p in HEADER):
            continue
        head_done = True
        out.append(ln)
    return out


def _is_contents(lines: list[str]) -> bool:
    lines = [ln for ln in lines if ln.strip()]
    return bool(lines) and sum(bool(CONTENTS_LINE.match(ln.strip())) for ln in lines) / len(lines) > 0.4


def chunks(pdf_path: Path, doc: dict, max_chars: int = 1800, min_chars: int = 350) -> list[dict]:
    # Only this section's own numbering counts as a clause: "F1 cars are sealed..." in Section B is text.
    letter = doc["id"][0]
    clause_re = re.compile(rf"^(?:ARTICLE\s+)?({letter}\d{{1,2}}(?:\.\d{{1,2}}){{0,3}})(?=[\s:.]|$)\s*[:.]?\s*(.*)$")
    reader = PdfReader(str(pdf_path))
    clauses: list[dict] = []
    article, heading = "", ""
    cur = None
    for pno, page in enumerate(reader.pages, start=1):
        lines = _clean_page(page.extract_text() or "")
        if _is_contents(lines):
            continue
        for ln in lines:
            s = ln.strip()
            if not s:
                continue
            m = clause_re.match(s)
            if m and m.group(1).count(".") == 0 and not s.upper().startswith("ARTICLE"):
                m = None                    # "B2 or approved by..." is a wrapped sentence, not an article title
            if m and not CONTENTS_LINE.match(s):
                ref, rest = m.group(1), m.group(2).strip()
                depth = ref.count(".")
                if s.upper().startswith("ARTICLE") or depth == 0:
                    article = f"Article {ref}: {rest.title()}" if rest else f"Article {ref}"
                    continue
                if depth == 1 and rest and len(rest) < 90 and not rest.endswith("."):
                    heading = f"{ref} {rest}"
                    cur = {"ref": ref, "heading": heading, "article": article, "page": pno, "lines": []}
                    clauses.append(cur)
                    continue
                cur = {"ref": ref, "heading": heading, "article": article, "page": pno, "lines": [rest] if rest else []}
                clauses.append(cur)
            elif cur is not None:
                cur["lines"].append(s)
    # merge very short clauses into the next one of the same sub-article; split very long ones
    out, pending = [], None
    for c in clauses:
        text = re.sub(r"\s+", " ", " ".join(c["lines"])).strip()
        if not text:
            continue
        if pending and pending["heading"] == c["heading"] and len(pending["text"]) < min_chars:
            pending["text"] += f" {c['ref']} {text}"
            pending["refs"].append(c["ref"])
            continue
        if pending:
            out.append(pending)
        pending = {**c, "text": f"{text}", "refs": [c["ref"]]}
    if pending:
        out.append(pending)
    result = []
    for c in out:
        parts = _split(c["text"], max_chars)
        for i, part in enumerate(parts):
            ref = c["refs"][0] if len(c["refs"]) == 1 else f"{c['refs'][0]}–{c['refs'][-1]}"
            result.append({
                "id": f"reg:{doc['id']}:{ref}:{i}", "kind": "regulation", "category": doc["id"], "year": doc["year"],
                "source": doc["title"], "ref": ref, "heading": c["heading"], "article": c["article"],
                "title": f"{doc['title'].split(',')[0]} – Art. {ref}" + (f" ({c['heading']})" if c["heading"] else ""),
                "text": part, "url": f"{doc['url']}#page={c['page']}", "page": c["page"],
            })
    return result


def isc_chunks(pdf_path: Path, doc: dict, max_chars: int = 1400) -> list[dict]:
    """The International Sporting Code is printed French | English in two columns: keep the right-hand column."""
    reader = PdfReader(str(pdf_path))
    out, article = [], ""
    for pno, page in enumerate(reader.pages, start=1):
        width = float(page.mediabox.width)
        parts: list[str] = []

        def visit(text, cm, tm, _fd, _fs, parts=parts, width=width):
            x = (cm[4] if cm else 0) + (tm[4] if tm else 0)
            if x >= width / 2 - 5:
                parts.append(text)

        page.extract_text(visitor_text=visit)
        text = re.sub(r"\s+", " ", "".join(parts))
        text = re.sub(r"^Application from .*?FIA International Sporting Code\s*", "", text)
        if len(text) < 80:
            continue
        heads = list(re.finditer(r"ARTICLE\s+(\d+(?:\.\d+)?)\s*[–-]?\s*([A-Z][A-Z ,'&/()-]{3,80}?)(?=\s+\d|\s+[A-Z][a-z]|$)", text))
        if heads:
            m = heads[0]
            article = f"Article {m.group(1)}: {m.group(2).title().strip()}"
        for i, part in enumerate(_split(text, max_chars)):
            ref = re.search(r"\b(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\b", part)
            r = ref.group(1) if ref else f"p{pno}"
            out.append({"id": f"reg:ISC:{pno}:{i}", "kind": "regulation", "category": "ISC", "year": doc["year"],
                        "source": doc["title"], "ref": r, "heading": "", "article": article,
                        "title": f"International Sporting Code – {article or 'p. ' + str(pno)} (art. {r})",
                        "text": part, "url": f"{doc['url']}#page={pno}", "page": pno})
    return out


def _split(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;])\s+(?=[A-Z(a-z]\.?\s|[A-Z])", text):
        if len(cur) + len(sent) > max_chars and cur:
            parts.append(cur.strip())
            cur = ""
        cur += sent + " "
    if cur.strip():
        parts.append(cur.strip())
    return parts
