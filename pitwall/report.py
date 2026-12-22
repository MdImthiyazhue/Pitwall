"""Write answer blocks as one self-contained HTML report (works offline, can be emailed or printed)."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone

_CSS = """
:root{--bg:#0e0e13;--card:#15151c;--line:#262631;--text:#e9e9f0;--muted:#9a9aab;--accent:#ff2a2a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 'Titillium Web',Inter,system-ui,Segoe UI,sans-serif}
main{max-width:1080px;margin:0 auto;padding:40px 24px 80px}
header{border-left:4px solid var(--accent);padding:4px 0 4px 16px;margin-bottom:28px}
header .eyebrow{letter-spacing:.18em;text-transform:uppercase;font-size:12px;color:var(--muted)}
h1{font-size:30px;margin:4px 0}h2{font-size:21px;margin:36px 0 10px;border-bottom:1px solid var(--line);padding-bottom:6px}
h3{font-size:16px;margin:20px 0 6px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:14px 0}
.card .t{font-weight:700;margin-bottom:2px}.card .c{color:var(--muted);font-size:13px;margin-bottom:6px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.kpi .v{font-size:22px;font-weight:700}.kpi .l{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.kpi .h{color:var(--muted);font-size:12px}
.podium{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0;align-items:end}
.pod{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--c);border-radius:12px;padding:14px;text-align:center}
.pod .p{color:var(--muted);font-size:12px;letter-spacing:.14em}.pod .n{font-size:18px;font-weight:700}.pod .tm{color:var(--muted);font-size:13px}
.pod.first{padding-top:26px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--muted);font-weight:600;text-transform:uppercase;font-size:11px;letter-spacing:.06em}
.notice{border-left:3px solid #4aa3ff;padding:8px 12px;background:#121826;border-radius:6px;margin:12px 0}
.notice.warning{border-color:#ffb020;background:#1d1810}.notice.error{border-color:var(--accent);background:#1f1012}
.src{color:var(--muted);font-size:13px}a{color:#7db8ff}
footer{color:var(--muted);font-size:12px;margin-top:40px;border-top:1px solid var(--line);padding-top:12px}
@media print{body{background:#fff;color:#111}.card,.kpi,.pod{background:#fff;border-color:#ddd}}
"""


def md_to_html(md: str) -> str:
    """Enough Markdown for our own text blocks: headings, lists, bold, italics, code, paragraphs."""
    out, items = [], []

    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*", r"<i>\1</i>", s)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", s)

    def flush():
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for para in re.split(r"\n\s*\n", md.strip()):
        for line in para.split("\n"):
            m = re.match(r"^(#{1,3})\s+(.*)", line)
            if m:
                flush()
                lvl = len(m.group(1))
                out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
            elif re.match(r"^\s*[-*]\s+", line):
                items.append(re.sub(r"^\s*[-*]\s+", "", line))
            elif line.strip():
                flush()
                out.append(f"<p>{inline(line)}</p>")
        flush()
    return "\n".join(out)


def _block(b: dict, i: int) -> str:
    t = b.get("type")
    head = (f"<div class='t'>{html.escape(b['title'])}</div>" if b.get("title") else "") + \
           (f"<div class='c'>{html.escape(b['caption'])}</div>" if b.get("caption") else "")
    if t == "text":
        return md_to_html(b["markdown"])
    if t == "notice":
        return f"<div class='notice {html.escape(b.get('level', 'info'))}'>{md_to_html(b['markdown'])}</div>"
    if t == "kpis":
        return "<div class='kpis'>" + "".join(
            f"<div class='kpi'><div class='l'>{html.escape(str(k['label']))}</div><div class='v'>{html.escape(str(k['value']))}</div>"
            + (f"<div class='h'>{html.escape(str(k['hint']))}</div>" if k.get("hint") else "") + "</div>" for k in b["items"]) + "</div>"
    if t == "podium":
        e = sorted(b["entries"], key=lambda x: x["position"])
        order = [x for x in (e[1:2] + e[:1] + e[2:3])]
        return "<div class='podium'>" + "".join(
            f"<div class='pod{' first' if x['position'] == 1 else ''}' style='--c:{html.escape(x.get('colour') or '#888')}'>"
            f"<div class='p'>P{x['position']}</div><div class='n'>{html.escape(x['name'])}</div>"
            f"<div class='tm'>{html.escape(x['team'])} · {html.escape(str(x.get('time', '')))}</div></div>" for x in order) + "</div>"
    if t == "table":
        th = "".join(f"<th>{html.escape(c)}</th>" for c in b["columns"])
        rows = "".join("<tr>" + "".join(f"<td>{html.escape('' if v is None else str(v))}</td>" for v in r) + "</tr>" for r in b["rows"])
        return f"<div class='card'>{head}<table><thead><tr>{th}</tr></thead><tbody>{rows}</tbody></table></div>"
    if t == "chart":
        fig = json.dumps(b["figure"]).replace("</", "<\\/")          # text in a chart must not close the script tag
        return (f"<div class='card'>{head}<div id='c{i}'></div></div>"
                f"<script>(function(){{var f={fig};Plotly.newPlot('c{i}',f.data,f.layout,{{displaylogo:false,responsive:true}});}})();</script>")
    if t == "sources":
        items = "".join(
            f"<li value='{int(s['n'])}'>" + (f"<a href='{html.escape(s['url'], quote=True)}'>{html.escape(s['title'])}</a>"
                                             if str(s.get("url") or "").startswith("http") else html.escape(s["title"])) + "</li>"
            for s in b["items"])
        return f"<h3>Sources</h3><ol class='src'>{items}</ol>"
    return ""                                                  # suggestions belong to the app, not to a report


def build(title: str, blocks: list[dict], subtitle: str | None = None) -> str:
    from plotly.offline import get_plotlyjs
    body = "\n".join(_block(b, i) for i, b in enumerate(blocks))
    when = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{_CSS}</style><script>{get_plotlyjs()}</script></head><body><main>"
            f"<header><div class='eyebrow'>Pitwall · post-race analysis</div><h1>{html.escape(title)}</h1>"
            + (f"<div style='color:var(--muted)'>{html.escape(subtitle)}</div>" if subtitle else "") + "</header>"
            f"{body}<footer>Generated {when} by Pitwall from official F1 timing data (OpenF1). Not affiliated with Formula 1.</footer>"
            "</main></body></html>")
