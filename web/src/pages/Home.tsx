import clsx from "clsx";
import { ArrowUp, KeyRound, RefreshCw, Trophy, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useOutletContext } from "react-router-dom";
import type { Shell } from "../components/Layout";
import { api } from "../lib/api";
import type { Latest, NewsFeed, Story } from "../lib/types";

function ago(iso: string): string {
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 60) return `${mins || 1} min ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function dayLabel(date: string): string {
  const d = new Date(date + "T12:00:00Z");
  const today = new Date();
  const diff = Math.round((Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()) - Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}

function Outlets({ s }: { s: Story }) {
  return (
    <span className="text-xs text-muted">
      {s.source}{s.sources.length > 1 && <> · <span title={s.sources.join(", ")}>+{s.sources.length - 1} more outlet{s.sources.length > 2 ? "s" : ""}</span></>}{!s.approx && <> · {ago(s.published)}</>}
    </span>
  );
}

function StoryCard({ s }: { s: Story }) {
  return (
    <a href={s.url} target="_blank" rel="noreferrer"
      className="group flex gap-4 rounded-2xl border border-line bg-card/70 p-3.5 transition hover:border-line2 hover:bg-card">
      {s.image ? <img src={s.image} alt="" loading="lazy" className="h-20 w-32 shrink-0 rounded-xl object-cover sm:h-24 sm:w-40" />
        : <div className="h-20 w-32 shrink-0 rounded-xl bg-gradient-to-br from-[#2a0d10] to-card sm:h-24 sm:w-40" />}
      <div className="min-w-0">
        <h3 className="font-display text-[16px] font-semibold leading-snug text-ink group-hover:text-white">{s.title}</h3>
        {s.summary && <p className="mt-1 line-clamp-2 text-[13.5px] text-muted">{s.summary}</p>}
        <div className="mt-1.5"><Outlets s={s} /></div>
      </div>
    </a>
  );
}

export default function Home() {
  const shell = useOutletContext<Shell>();
  const nav = useNavigate();
  const [feed, setFeed] = useState<NewsFeed | null>(null);
  const [latest, setLatest] = useState<Latest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const load = () => { setError(null); api.news(7).then(setFeed).catch((e) => setError(e.message)); };
  useEffect(() => {
    load();
    api.latest().then(setLatest).catch(() => setLatest(null));
    const t = setInterval(load, 5 * 60 * 1000);           // keep the feed fresh while the page is open
    return () => clearInterval(t);
  }, []);
  const ask = (text: string) => { if (text.trim()) nav("/ask", { state: { ask: text.trim(), fresh: Date.now() } }); };
  const lead = feed?.breaking[0];

  return (
    <div className="mx-auto max-w-5xl px-4 pt-8 pb-16 sm:px-6">
      {/* ask */}
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }}
        className="flex items-center gap-2 rounded-2xl border border-line2 bg-card px-4 py-2.5 focus-within:border-accent/70">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask anything about F1: a race, a driver, a rule, a decision…"
          className="flex-1 bg-transparent py-1.5 text-[15px] outline-none placeholder:text-faint" aria-label="Ask Pitwall" />
        <button type="submit" disabled={!q.trim()} className="grid size-9 place-items-center rounded-xl bg-accent text-white disabled:opacity-30" aria-label="Ask">
          <ArrowUp className="size-4" />
        </button>
      </form>

      {/* breaking */}
      {lead && (
        <section className="relative mt-6 overflow-hidden rounded-2xl border border-accent/50 bg-gradient-to-br from-[#3a0b0f] via-[#1c0d10] to-card">
          <div className="absolute inset-x-0 top-0 h-[3px] bg-accent" />
          <div className="flex flex-col gap-4 p-5 sm:flex-row">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.2em] text-accent">
                <span className="relative flex size-2"><span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-75" /><span className="relative inline-flex size-2 rounded-full bg-accent" /></span>
                Breaking
              </div>
              <a href={lead.url} target="_blank" rel="noreferrer" className="mt-2 block font-display text-2xl font-bold leading-tight text-white hover:underline sm:text-3xl">{lead.title}</a>
              {lead.summary && <p className="mt-2 text-[15px] text-ink/80">{lead.summary}</p>}
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
                <span>Reported by {lead.sources.join(", ")} · {ago(lead.published)}</span>
                <button onClick={() => ask(lead.title)} className="inline-flex items-center gap-1 rounded-full border border-accent/50 px-2.5 py-1 text-ink hover:bg-accent/15">
                  <Zap className="size-3.5 text-accent" />Ask Pitwall about this
                </button>
              </div>
            </div>
            {lead.image && <img src={lead.image} alt="" className="h-44 w-full rounded-xl object-cover sm:w-72" />}
          </div>
          {feed && feed.breaking.length > 1 && (
            <div className="border-t border-accent/20 px-5 py-3">
              {feed.breaking.slice(1).map((s) => (
                <a key={s.url} href={s.url} target="_blank" rel="noreferrer" className="flex items-center gap-2 py-1 text-sm text-ink/90 hover:text-white">
                  <span className="size-1.5 rounded-full bg-accent" />{s.title}<span className="text-xs text-muted">· {s.source}</span>
                </a>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_18rem]">
        {/* news by day */}
        <div>
          <div className="mb-3 flex items-center justify-between">
            <h1 className="font-display text-xl font-bold text-white">Latest F1 news</h1>
            <button onClick={load} className="inline-flex items-center gap-1 text-xs text-muted hover:text-white"><RefreshCw className="size-3.5" />Refresh</button>
          </div>
          {error && <div className="rounded-xl border border-accent/40 bg-accent/10 px-4 py-3 text-sm">News is unavailable right now ({error}).</div>}
          {!feed && !error && <div className="flex flex-col gap-3">{[0, 1, 2, 3].map((i) => <div key={i} className="h-28 animate-pulse rounded-2xl border border-line bg-card/60" />)}</div>}
          {feed?.days.map((d) => (
            <section key={d.date} className="mb-7">
              <h2 className="sticky top-0 z-10 -mx-1 mb-2.5 bg-bg/90 px-1 py-1.5 text-[12px] font-semibold uppercase tracking-[0.16em] text-muted backdrop-blur">{dayLabel(d.date)}</h2>
              <div className="flex flex-col gap-2.5">{d.stories.map((s) => <StoryCard key={s.url} s={s} />)}</div>
            </section>
          ))}
          {!!feed?.undated.length && (
            <section className="mb-7">
              <h2 className="mb-2.5 px-1 py-1.5 text-[12px] font-semibold uppercase tracking-[0.16em] text-muted">More from {[...new Set(feed.undated.map((s) => s.source))].join(", ")} (no date given)</h2>
              <div className="flex flex-col gap-2.5">{feed.undated.map((s) => <StoryCard key={s.url} s={s} />)}</div>
            </section>
          )}
          {feed && <p className="text-xs text-faint">Headlines from {feed.sources.join(", ")}. Stories open on the publisher's site.</p>}
        </div>

        {/* side column */}
        <aside className="flex flex-col gap-4">
          {latest?.session && (
            <Link to={`/race?session=${latest.session.key}&year=${latest.session.year}`}
              className="block rounded-2xl border border-line bg-card/80 p-4 hover:border-line2">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.18em] text-muted"><Trophy className="size-3.5 text-accent" />Latest race</div>
              <div className="mt-1 font-display text-lg font-bold text-white">{latest.session.gp}</div>
              <ol className="mt-2 flex flex-col gap-1.5">
                {latest.podium.map((p) => (
                  <li key={p.code} className="flex items-center gap-2 text-sm">
                    <span className={clsx("grid size-6 place-items-center rounded-md text-xs font-bold", p.position === 1 ? "bg-[#f3d36a33] text-[#f3d36a]" : "bg-white/5 text-muted")}>{p.position}</span>
                    <span className="h-4 w-1 rounded" style={{ background: p.colour }} />
                    <span className="text-ink">{p.name}</span>
                  </li>
                ))}
              </ol>
              <div className="mt-2 text-xs text-accent">Full race analysis →</div>
            </Link>
          )}
          <div className="rounded-2xl border border-line bg-card/80 p-4">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">Try asking</div>
            {["Why was Norris penalised in Abu Dhabi?", "How did Antonelli win Monza from 19th?", "Who is Ferrari's team principal now?",
              "Compare Norris and Verstappen in Japan"].map((x) => (
              <button key={x} onClick={() => ask(x)} className="mt-2 block text-left text-sm text-ink/85 hover:text-white">{x}</button>
            ))}
          </div>
          <div className="px-1 text-[11px] leading-relaxed text-faint">
            Unofficial. Not associated with Formula 1. Timing data via OpenF1; rules and decisions from the FIA.
            <button onClick={shell.openAccess} className="mt-1 flex items-center gap-1 text-faint hover:text-white"><KeyRound className="size-3" />Team access</button>
          </div>
        </aside>
      </div>
    </div>
  );
}
