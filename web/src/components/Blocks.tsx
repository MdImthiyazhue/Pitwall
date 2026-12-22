import clsx from "clsx";
import { AlertTriangle, BarChart3, BookOpen, ExternalLink, FileText, Gavel, Info, LineChart, Newspaper, OctagonAlert, Plus, Sparkles, Table2 } from "lucide-react";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Block, Source } from "../lib/types";
import { PlotChart } from "./PlotChart";

export function Card({ title, caption, children, className }: { title?: string | null; caption?: string | null; children: React.ReactNode; className?: string }) {
  return (
    <section className={clsx("rounded-2xl border border-line bg-card/90 p-4 sm:p-5 shadow-[0_1px_0_rgba(255,255,255,0.03)_inset]", className)}>
      {(title || caption) && (
        <header className="mb-2">
          {title && <h3 className="font-display text-[15px] font-semibold tracking-wide text-ink">{title}</h3>}
          {caption && <p className="text-xs text-muted mt-0.5">{caption}</p>}
        </header>
      )}
      {children}
    </section>
  );
}

/** Markdown with [n] citations turned into small links to the numbered sources. */
export function Text({ md, sources }: { md: string; sources?: Source[] }) {
  const byN = new Map((sources ?? []).map((s) => [s.n, s]));
  // [3] and [1, 2] both become links to the numbered sources
  const linked = sources?.length
    ? md.replace(/\[(\d+(?:\s*,\s*\d+)*)\](?!\()/g, (m, list: string) =>
        list.split(/\s*,\s*/).every((n) => byN.has(Number(n))) ? list.split(/\s*,\s*/).map((n) => `[${n}](#cite-${n})`).join("") : m)
    : md;
  return (
    <div className="prose-pw text-[15px] text-ink/90">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
        a: ({ href, children }) => {
          if (href?.startsWith("#cite-")) {
            const s = byN.get(Number(href.slice(6)));
            return (
              <a href={s?.url ?? "#sources"} target={s?.url ? "_blank" : undefined} rel="noreferrer" title={s?.title}
                className="mx-0.5 inline-flex -translate-y-1 items-center rounded bg-white/10 px-1 text-[10px] font-semibold leading-4 text-ink no-underline hover:bg-accent/40">
                {children}
              </a>
            );
          }
          return <a href={href} target="_blank" rel="noreferrer" className="text-info underline decoration-info/40 underline-offset-2">{children}</a>;
        },
      }}>{linked}</ReactMarkdown>
    </div>
  );
}

const KIND_ICON: Record<string, typeof FileText> = { regulation: BookOpen, stewards: Gavel, article: FileText, analysis: LineChart, news: Newspaper };
const KIND_LABEL: Record<string, string> = { regulation: "FIA regulation", stewards: "Stewards' decision", article: "Article", analysis: "Pitwall analysis", news: "News report" };

export function Sources({ items }: { items: Source[] }) {
  const shown = items.some((s) => s.cited) ? [...items].sort((a, b) => Number(!!b.cited) - Number(!!a.cited)) : items;
  return (
    <details id="sources" className="rounded-xl border border-line bg-card/40 px-3 py-2">
      <summary className="cursor-pointer select-none text-xs text-muted">Sources ({items.length})</summary>
      <ol className="mt-2 flex flex-col gap-1.5">
        {shown.map((s) => {
          const Icon = KIND_ICON[s.kind] ?? FileText;
          const inner = (
            <>
              <span className="mt-0.5 w-6 shrink-0 text-right font-mono text-[11px] text-muted">[{s.n}]</span>
              <Icon className="mt-0.5 size-3.5 shrink-0 text-accent/80" />
              <span className="min-w-0">
                <span className="text-[13px] text-ink/90">{s.title}</span>
                <span className="ml-2 text-[11px] text-faint">{KIND_LABEL[s.kind] ?? s.kind}</span>
                {s.snippet && <span className="block truncate text-xs text-muted">{s.snippet}</span>}
              </span>
              {s.url && <ExternalLink className="ml-auto mt-0.5 size-3.5 shrink-0 text-faint" />}
            </>
          );
          return (
            <li key={s.n} className={clsx(!s.cited && items.some((x) => x.cited) && "opacity-60")}>
              {s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="flex gap-2 rounded-lg px-1 py-0.5 hover:bg-white/[0.04]">{inner}</a>
                : <div className="flex gap-2 px-1 py-0.5">{inner}</div>}
            </li>
          );
        })}
      </ol>
    </details>
  );
}

function Notice({ level, md }: { level: string; md: string }) {
  const Icon = level === "error" ? OctagonAlert : level === "warning" ? AlertTriangle : Info;
  return (
    <div className={clsx("flex gap-3 rounded-xl border px-4 py-3 text-sm",
      level === "error" ? "border-accent/40 bg-accent/10" : level === "warning" ? "border-warn/40 bg-warn/10" : "border-info/30 bg-info/10")}>
      <Icon className={clsx("mt-0.5 size-4 shrink-0", level === "error" ? "text-accent" : level === "warning" ? "text-warn" : "text-info")} />
      <div className="prose-pw"><ReactMarkdown>{md}</ReactMarkdown></div>
    </div>
  );
}

function Kpis({ items }: { items: { label: string; value: string; hint?: string | null }[] }) {
  return (
    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
      {items.map((k) => (
        <div key={k.label} className="rounded-xl border border-line bg-card px-3.5 py-3">
          <div className="eyebrow !text-[10px] !tracking-[0.16em]">{k.label}</div>
          <div className="mt-1 font-display text-xl font-bold leading-tight text-white">{k.value}</div>
          {k.hint && <div className="text-xs text-muted truncate">{k.hint}</div>}
        </div>
      ))}
    </div>
  );
}

const MEDAL = ["", "linear-gradient(180deg,#f3d36a33,#16161d 70%)", "linear-gradient(180deg,#c9cdd633,#16161d 70%)", "linear-gradient(180deg,#c98a5033,#16161d 70%)"];

function Podium({ entries }: { entries: { position: number; code: string; name: string; team: string; colour: string; time?: string }[] }) {
  const byPos = [...entries].sort((a, b) => a.position - b.position);
  const order = [byPos[1], byPos[0], byPos[2]].filter(Boolean);
  return (
    <div className="grid grid-cols-3 items-end gap-2.5">
      {order.map((e) => (
        <div key={e.code} className={clsx("rounded-2xl border border-line text-center px-2 sm:px-4", e.position === 1 ? "pt-7 pb-5" : "pt-5 pb-4")}
          style={{ background: MEDAL[e.position], borderTop: `3px solid ${e.colour}` }}>
          <div className="eyebrow">{e.position === 1 ? "Winner" : e.position === 2 ? "Second" : "Third"}</div>
          <div className="mt-1 font-display text-lg sm:text-xl font-bold text-white leading-tight">{e.name}</div>
          <div className="text-xs text-muted uppercase tracking-wider mt-0.5">{e.team}</div>
          {e.time && <div className="mt-2 inline-block rounded-md bg-black/30 px-2 py-0.5 font-mono text-xs text-ink/90">{e.time}</div>}
        </div>
      ))}
    </div>
  );
}

function Table({ b }: { b: Extract<Block, { type: "table" }> }) {
  return (
    <Card title={b.title} caption={b.caption}>
      <div className="overflow-x-auto scroll-thin -mx-1">
        <table className="w-full text-[13px]">
          <thead>
            <tr>{b.columns.map((c) => <th key={c} className="whitespace-nowrap border-b border-line px-2 py-2 text-left text-[10.5px] font-semibold uppercase tracking-wider text-muted">{c}</th>)}</tr>
          </thead>
          <tbody>
            {b.rows.map((r, i) => (
              <tr key={i} className="hover:bg-white/[0.025]">
                {r.map((v, j) => <td key={j} className={clsx("whitespace-nowrap border-b border-line/60 px-2 py-1.5", j === 0 && "text-muted tabular-nums")}>{v === null ? "–" : String(v)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function Suggestions({ items, onPick }: { items: string[]; onPick?: (q: string) => void }) {
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {items.map((s) => (
        <button key={s} type="button" onClick={() => onPick?.(s)}
          className="group inline-flex items-center gap-1.5 rounded-full border border-line2 bg-card2 px-3 py-1.5 text-[13px] text-ink/85 transition hover:border-accent/60 hover:text-white">
          <Sparkles className="size-3.5 text-accent/80 group-hover:text-accent" />{s}
        </button>
      ))}
    </div>
  );
}

export function BlockView({ block, onAsk, sources }: { block: Block; onAsk?: (q: string) => void; sources?: Source[] }) {
  switch (block.type) {
    case "text": return <Card><Text md={block.markdown} sources={sources} /></Card>;
    case "notice": return <Notice level={block.level} md={block.markdown} />;
    case "kpis": return <Kpis items={block.items} />;
    case "podium": return <Podium entries={block.entries} />;
    case "chart": return <Card title={block.title} caption={block.caption}><PlotChart figure={block.figure} /></Card>;
    case "table": return <Table b={block} />;
    case "suggestions": return <Suggestions items={block.items} onPick={onAsk} />;
    case "sources": return <Sources items={block.items} />;
    default: return null;
  }
}

function label(b: Block): string {
  if (b.type === "chart" || b.type === "table") return b.title || (b.type === "chart" ? "Chart" : "Table");
  if (b.type === "text") return (b.markdown.match(/\*\*([^*]{3,60})\*\*/)?.[1] ?? "More detail").replace(/:$/, "");
  if (b.type === "kpis") return "Key figures";
  return b.type;
}

/** Shown blocks in order; optional ones (not needed for this question) as one-click options. */
export function Blocks({ blocks, onAsk }: { blocks: Block[]; onAsk?: (q: string) => void }) {
  const sources = (blocks.find((b) => b.type === "sources") as Extract<Block, { type: "sources" }> | undefined)?.items;
  const [opened, setOpened] = useState<number[]>([]);
  const shown = blocks.map((b, i) => [b, i] as const).filter(([b, i]) => !b.optional || opened.includes(i));
  const offers = blocks.map((b, i) => [b, i] as const).filter(([b, i]) => b.optional && !opened.includes(i));
  const body = shown.filter(([b]) => b.type !== "sources");
  const src = shown.filter(([b]) => b.type === "sources");
  return (
    <div className="flex flex-col gap-3.5">
      {body.map(([b, i]) => <BlockView key={i} block={b} onAsk={onAsk} sources={sources} />)}
      {offers.length > 0 && (
        <div className="rounded-xl border border-dashed border-line2 px-3 py-2.5">
          <div className="mb-1.5 text-xs text-muted">Explore more</div>
          <div className="flex flex-wrap gap-1.5">
            {offers.map(([b, i]) => {
              const Icon = b.type === "chart" ? BarChart3 : b.type === "table" ? Table2 : Plus;
              return (
                <button key={i} type="button" onClick={() => setOpened((o) => [...o, i])}
                  className="inline-flex items-center gap-1.5 rounded-full border border-line2 bg-card px-2.5 py-1 text-[12.5px] text-ink/85 hover:border-accent/60 hover:text-white">
                  <Icon className="size-3.5 text-accent/80" />{label(b)}
                </button>
              );
            })}
          </div>
        </div>
      )}
      {src.map(([b, i]) => <BlockView key={i} block={b} onAsk={onAsk} />)}
    </div>
  );
}
