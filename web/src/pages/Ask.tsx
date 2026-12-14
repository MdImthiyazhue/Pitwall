import clsx from "clsx";
import { ArrowUp, Bot, Briefcase, Check, Cpu, Download, ExternalLink, FileText, Flag, Gauge, Gavel, Loader2, Square, Trophy, Wrench, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useOutletContext, useParams } from "react-router-dom";
import { Blocks, Suggestions, Text } from "../components/Blocks";
import type { Shell } from "../components/Layout";
import { downloadReport, streamChat } from "../lib/api";
import { newId } from "../lib/conversations";
import type { Block, ChatMessage, Conversation, QueryContext, Source, Step } from "../lib/types";

const GROUPS = [
  { icon: Flag, title: "Race story", items: ["Who won the last race?", "Show the gaps to the leader in Monaco", "Penalties and safety cars in Baku"] },
  { icon: Wrench, title: "Strategy & tyres", items: ["Why did Russell lose to Antonelli at Monza?", "How fast did the tyres degrade in Bahrain?", "Strategy scorecard for Silverstone"] },
  { icon: Gauge, title: "Telemetry", items: ["Compare Norris and Verstappen in Suzuka qualifying", "Hamilton vs Leclerc braking in Monaco qualifying", "Long-run pace in FP2 at Singapore"] },
  { icon: Trophy, title: "Season", items: ["Championship standings", "Leclerc vs Hamilton head to head", "Which circuits were hardest on tyres this season?"] },
  { icon: Gavel, title: "Rules & stewards", items: ["Why was Norris penalised in Abu Dhabi?", "What does the rulebook say about leaving the track?", "How many power units can a driver use?"] },
  { icon: Briefcase, title: "People & business", items: ["Who owns Formula One?", "How does the cost cap work?", "Who is Ayao Komatsu?"] },
];

function Welcome({ onAsk }: { onAsk: (q: string) => void }) {
  return (
    <div className="mx-auto max-w-4xl px-5 pt-14 pb-8 sm:pt-20">
      <div className="text-center">
        <div className="eyebrow">Post-race analysis · official timing data</div>
        <h1 className="mt-3 font-display text-4xl sm:text-5xl font-bold text-white">Ask the pit wall</h1>
        <p className="mx-auto mt-3 max-w-xl text-muted">Results, tyre strategy, degradation, telemetry, pit stops and the championship, answered with charts from every session of the season.</p>
      </div>
      <div className="mt-10 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {GROUPS.map(({ icon: Icon, title, items }) => (
          <div key={title} className="rounded-2xl border border-line bg-card/80 p-4">
            <div className="mb-2 flex items-center gap-2 font-display text-sm font-semibold tracking-wide text-ink"><Icon className="size-4 text-accent" />{title}</div>
            <div className="flex flex-col gap-1">
              {items.map((q) => (
                <button key={q} onClick={() => onAsk(q)} className="rounded-lg px-2 py-1.5 text-left text-[14px] text-muted transition hover:bg-white/[0.04] hover:text-white">{q}</button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Steps({ steps, open }: { steps: Step[]; open: boolean }) {
  if (!steps.length) return null;
  return (
    <details open={open} className="group rounded-xl border border-line bg-card/50 px-3 py-2 text-[13px]">
      <summary className="cursor-pointer select-none text-muted marker:text-faint">
        {open ? "Working…" : `How I got this: ${steps.length} step${steps.length > 1 ? "s" : ""} on Pitwall's own data`}
      </summary>
      <ol className="mt-2 flex flex-col gap-1">
        {steps.map((s) => (
          <li key={s.id} className="flex items-center gap-2 text-ink/80">
            {s.state === "running" ? <Loader2 className="size-3.5 animate-spin text-accent" /> : s.state === "done"
              ? <Check className="size-3.5 text-ok" /> : <X className="size-3.5 text-warn" />}
            {s.label}
          </li>
        ))}
      </ol>
    </details>
  );
}

function Status({ text }: { text: string }) {
  return (
    <div className="flex items-center gap-3 text-sm text-muted">
      <span className="flex gap-1" aria-hidden>{[0, 1, 2].map((i) => <span key={i} className="pulse-bar h-3.5 w-1 rounded-full bg-accent" style={{ animationDelay: `${i * 0.15}s` }} />)}</span>
      {text}
    </div>
  );
}

function sourcesOf(blocks: Block[]): Source[] | undefined {
  return (blocks.find((b) => b.type === "sources") as Extract<Block, { type: "sources" }> | undefined)?.items;
}

const HUB_TAB: Record<string, string> = {
  overview: "overview", positions: "positions", gaps: "gaps", pace: "pace", strategy: "strategy", fastest: "fastest",
  race_control: "race_control", weather: "race_control", overtakes: "overtakes", quali: "overview", practice: "overview",
  telemetry: "telemetry", degradation: "degradation", strategy_cost: "strategy_cost", pit_losses: "pit_losses",
  confounders: "confounders", scorecard: "scorecard", report: "overview",
};

function Answer({ m, onAsk }: { m: Extract<ChatMessage, { role: "assistant" }>; onAsk: (q: string) => void }) {
  const [busy, setBusy] = useState(false);
  const ctx = m.context;
  const exportIt = async () => {
    setBusy(true);
    const all: Block[] = m.answer ? [{ type: "text", markdown: m.answer }, ...m.blocks] : m.blocks;
    try { await downloadReport(ctx ? `${ctx.label} – ${ctx.title}` : "Pitwall answer", all, m.question); } finally { setBusy(false); }
  };
  const hubLink = ctx?.session ? `/race?session=${ctx.session.key}&year=${ctx.session.year}&tab=${HUB_TAB[ctx.intent] || "overview"}${ctx.drivers.length ? `&drivers=${ctx.drivers.join(",")}` : ""}` : null;
  return (
    <div className="rounded-2xl border border-line bg-panel/80 p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="grid size-7 place-items-center rounded-lg bg-accent/15"><Bot className="size-4 text-accent" /></span>
        {ctx && <span className="rounded-full border border-line2 bg-card px-2.5 py-0.5 text-xs text-ink/90">{ctx.label}</span>}
        {ctx && <span className="text-xs text-muted">{ctx.title}{ctx.drivers.length ? ` · ${ctx.drivers.join(" vs ")}` : ""}</span>}
        <span className={clsx("ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px]",
          m.source === "ai" ? "bg-ai/15 text-ai" : "bg-white/5 text-muted")}>
          {m.source === "ai" ? <><Bot className="size-3" />AI + Pitwall analysis</> : <><Cpu className="size-3" />Built-in engine</>}
        </span>
      </div>
      {m.status && !m.done && <div className="mb-3"><Status text={m.status} /></div>}
      {!!m.steps?.length && <div className="mb-3"><Steps steps={m.steps} open={!m.done} /></div>}
      {m.answer && <div className="mb-4"><Text md={m.answer} sources={sourcesOf(m.blocks)} /></div>}
      <Blocks blocks={m.blocks} onAsk={onAsk} />
      {m.done && (
        <div className="mt-4 flex flex-col gap-3 border-t border-line pt-3">
          {!!m.suggestions?.length && <Suggestions items={m.suggestions} onPick={onAsk} />}
          {m.blocks.length > 0 && (
            <div className="flex flex-wrap gap-2 text-xs">
              <button onClick={exportIt} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-muted hover:text-white disabled:opacity-50">
                <Download className="size-3.5" />{busy ? "Building report…" : "Export as report"}
              </button>
              {hubLink && <Link to={hubLink} className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-muted hover:text-white"><ExternalLink className="size-3.5" />Open in race hub</Link>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function Ask() {
  const shell = useOutletContext<Shell>();
  const { id } = useParams();
  const nav = useNavigate();
  const loc = useLocation();
  const [conv, setConv] = useState<Conversation | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);

  // Load a saved conversation, or start fresh. Navigating to the conversation that is already on
  // screen (the URL update after the first question) must not interrupt its answer.
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (id && id === shown.current) return;
    abort.current?.abort();
    const next = id ? shell.list.find((c) => c.id === id) ?? null : null;
    shown.current = next?.id ?? null;
    setConv(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, loc.state]);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [conv?.messages.length]);

  const handed = useRef<number | null>(null);
  const send = useCallback(async (text: string) => {
    const q = text.trim();
    if (!q || streaming) return;
    setInput("");
    const base: Conversation = conv ?? { id: newId(), title: q.slice(0, 70), updated: Date.now(), messages: [], context: null };
    const aid = newId();
    const history = base.messages.slice(-6).map((m) => m.role === "user" ? { role: "user", content: m.text }
      : { role: "assistant", content: (m.answer ?? m.blocks.filter((b) => b.type === "text").map((b) => (b as { markdown: string }).markdown).join("\n")).slice(0, 1500) });
    let current: Conversation = {
      ...base, updated: Date.now(),
      messages: [...base.messages, { id: newId(), role: "user", text: q },
        { id: aid, role: "assistant", blocks: [], status: "Reading the question…", done: false, question: q, source: "engine" }],
    };
    setConv(current);
    shown.current = current.id;
    if (!id) nav(`/c/${current.id}`, { replace: true });
    const patch = (fn: (m: Extract<ChatMessage, { role: "assistant" }>) => Extract<ChatMessage, { role: "assistant" }>) => {
      current = { ...current, messages: current.messages.map((m) => (m.id === aid && m.role === "assistant" ? fn(m) : m)) };
      setConv(current);
    };
    let ctx: QueryContext = base.context;
    setStreaming(true);
    abort.current = new AbortController();
    try {
      await streamChat({ message: q, context: base.context, history }, (e) => {
        if (e.event === "source") patch((m) => ({ ...m, source: e.source }));
        else if (e.event === "status") patch((m) => ({ ...m, status: e.text }));
        else if (e.event === "context") patch((m) => ({ ...m, context: { label: e.label, title: e.title, intent: e.intent, session: e.session, drivers: e.drivers, year: e.year } }));
        else if (e.event === "block") patch((m) => ({ ...m, blocks: [...m.blocks, e.block as Block] }));
        else if (e.event === "suggestions") patch((m) => ({ ...m, suggestions: e.items }));
        else if (e.event === "answer") patch((m) => ({ ...m, answer: e.markdown, status: null }));
        else if (e.event === "answer_delta") patch((m) => ({ ...m, answer: (m.answer ?? "") + e.text, status: null }));
        else if (e.event === "answer_reset") patch((m) => ({ ...m, answer: undefined }));
        else if (e.event === "tool") patch((m) => {
          const steps = [...(m.steps ?? [])];
          const i = steps.findIndex((x) => x.id === e.id);
          const step = { id: e.id, label: e.label, state: e.state };
          if (i >= 0) steps[i] = step; else steps.push(step);
          return { ...m, steps, status: e.state === "running" ? e.label + "…" : m.status };
        });
        else if (e.event === "done") ctx = e.query ?? ctx;
      }, abort.current.signal);
    } catch (err) {
      if ((err as Error).name !== "AbortError")
        patch((m) => ({ ...m, blocks: [...m.blocks, { type: "notice", level: "error", markdown: (err as Error).message }] }));
    } finally {
      patch((m) => ({ ...m, done: true, status: null }));
      current = { ...current, context: ctx, updated: Date.now() };
      setConv(current);
      shell.save(current);
      shell.refreshMeta();
      setStreaming(false);
      textarea.current?.focus();
    }
  }, [conv, streaming, id, nav, shell]);

  // A question handed over from the race hub (e.g. a follow-up chip) is asked straight away.
  useEffect(() => {
    const st = loc.state as { ask?: string; fresh?: number } | null;
    if (!id && st?.ask && st.fresh && handed.current !== st.fresh) {
      handed.current = st.fresh;
      send(st.ask);
    }
  }, [loc.state, id, send]);

  const exportAll = async () => {
    if (!conv) return;
    const blocks: Block[] = [];
    for (const m of conv.messages) {
      if (m.role === "user") blocks.push({ type: "text", markdown: `## ${m.text}` });
      else { if (m.answer) blocks.push({ type: "text", markdown: m.answer }); blocks.push(...m.blocks); }
    }
    await downloadReport(conv.title, blocks, "Pitwall conversation");
  };

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex-1">
        {!conv?.messages.length ? <Welcome onAsk={send} /> : (
          <div className="mx-auto flex max-w-5xl flex-col gap-5 px-4 pt-6 pb-6 sm:px-6">
            <div className="flex items-center justify-between">
              <h1 className="truncate font-display text-lg font-semibold text-ink/90">{conv.title}</h1>
              <button onClick={exportAll} className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-xs text-muted hover:text-white">
                <FileText className="size-3.5" />Export conversation
              </button>
            </div>
            {conv.messages.map((m) => m.role === "user" ? (
              <div key={m.id} className="ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-accent/90 px-4 py-2.5 text-[15px] text-white shadow">{m.text}</div>
            ) : <Answer key={m.id} m={m} onAsk={send} />)}
            <div ref={bottom} />
          </div>
        )}
      </div>
      <div className="sticky bottom-0 border-t border-line bg-bg/90 px-4 pb-4 pt-3 backdrop-blur sm:px-6">
        <form className="mx-auto flex max-w-4xl items-end gap-2 rounded-2xl border border-line2 bg-card px-3 py-2 focus-within:border-accent/70"
          onSubmit={(e) => { e.preventDefault(); send(input); }}>
          <textarea ref={textarea} value={input} rows={1} autoFocus
            onChange={(e) => { setInput(e.target.value); e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px"; }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
            placeholder={conv?.messages.length ? "Ask a follow-up… (e.g. “and his tyre strategy?”)" : "Ask anything about a race, a driver or the season…"}
            className="max-h-40 flex-1 resize-none bg-transparent py-2 text-[15px] outline-none focus-visible:outline-none placeholder:text-faint" aria-label="Your question" />
          {streaming ? (
            <button type="button" onClick={() => abort.current?.abort()} className="grid size-9 place-items-center rounded-xl bg-white/10 text-white" aria-label="Stop">
              <Square className="size-4" />
            </button>
          ) : (
            <button type="submit" disabled={!input.trim()} className="grid size-9 place-items-center rounded-xl bg-accent text-white transition disabled:opacity-30" aria-label="Send">
              <ArrowUp className="size-4" />
            </button>
          )}
        </form>
        <p className="mx-auto mt-1.5 max-w-4xl text-center text-[11px] text-faint">
          <kbd className="rounded bg-white/5 px-1">Enter</kbd> to send · <kbd className="rounded bg-white/5 px-1">Shift+Enter</kbd> for a new line · answers are computed from official timing data
        </p>
      </div>
    </div>
  );
}
