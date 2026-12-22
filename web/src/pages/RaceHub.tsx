import clsx from "clsx";
import { Download, MapPin } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { Blocks } from "../components/Blocks";
import type { Shell } from "../components/Layout";
import { api, downloadReport } from "../lib/api";
import type { Block, Driver, GrandPrix, SessionInfo } from "../lib/types";

type Tab = { id: string; label: string; drivers?: number };
const RACE_TABS: Tab[] = [
  { id: "overview", label: "Overview" }, { id: "strategy", label: "Strategy", drivers: 20 }, { id: "pace", label: "Pace", drivers: 20 },
  { id: "positions", label: "Positions", drivers: 20 }, { id: "gaps", label: "Gaps", drivers: 8 },
  { id: "degradation", label: "Tyre wear", drivers: 3 }, { id: "strategy_cost", label: "Strategy cost", drivers: 2 },
  { id: "pit_losses", label: "Pit stops" }, { id: "telemetry", label: "Telemetry", drivers: 2 },
  { id: "fastest", label: "Fastest laps", drivers: 20 }, { id: "overtakes", label: "Overtakes" }, { id: "race_control", label: "Race control" },
  { id: "confounders", label: "Fuel & traffic" }, { id: "scorecard", label: "Scorecard" },
];
const SPRINT_TABS = RACE_TABS.filter((t) => !["degradation", "strategy_cost", "pit_losses", "confounders", "scorecard"].includes(t.id));
const QUALI_TABS: Tab[] = [{ id: "overview", label: "Results" }, { id: "telemetry", label: "Telemetry", drivers: 2 }, { id: "fastest", label: "Sectors & speed", drivers: 20 }, { id: "race_control", label: "Race control" }];
const PRACTICE_TABS: Tab[] = [{ id: "overview", label: "Long runs" }, { id: "telemetry", label: "Telemetry", drivers: 2 }, { id: "fastest", label: "Sectors & speed", drivers: 20 }, { id: "race_control", label: "Race control" }];
const SHORT: Record<string, string> = { "Practice 1": "FP1", "Practice 2": "FP2", "Practice 3": "FP3", "Sprint Qualifying": "Sprint quali", Qualifying: "Qualifying", Sprint: "Sprint", Race: "Race" };

function tabsFor(s: SessionInfo | null): Tab[] {
  if (!s) return RACE_TABS;
  if (s.name === "Race") return RACE_TABS;
  if (s.name === "Sprint") return SPRINT_TABS;
  if (s.name.includes("Qualifying")) return QUALI_TABS;
  return PRACTICE_TABS;
}

function LapPicker({ sessionKey, code, value, onChange }: { sessionKey: number; code: string; value: number | null; onChange: (v: number | null) => void }) {
  const [laps, setLaps] = useState<{ lap: number; time: string; compound: string; best: boolean; pit: boolean }[]>([]);
  useEffect(() => {
    let live = true;
    api.laps(sessionKey, code).then((r) => live && setLaps(r.laps)).catch(() => live && setLaps([]));
    return () => { live = false; };
  }, [sessionKey, code]);
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
      className="rounded-lg border border-line2 bg-card px-2 py-1.5 text-sm outline-none focus:border-accent" aria-label={`Lap for ${code}`}>
      <option value="">{code}: fastest lap</option>
      {laps.filter((l) => !l.pit).map((l) => <option key={l.lap} value={l.lap}>{code} lap {l.lap} · {l.time} · {l.compound.toLowerCase()}{l.best ? " ★" : ""}</option>)}
    </select>
  );
}

export default function RaceHub() {
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const { seasons } = useOutletContext<Shell>();
  const year = Number(params.get("year") || seasons[0]);
  const [gps, setGps] = useState<GrandPrix[]>([]);
  const [info, setInfo] = useState<{ session: SessionInfo; drivers: Driver[] } | null>(null);
  const [blocks, setBlocks] = useState<Block[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [laps, setLaps] = useState<(number | null)[]>([null, null]);
  const [exporting, setExporting] = useState(false);

  const sessionKey = Number(params.get("session") || 0) || null;
  const tab = params.get("tab") || "overview";
  const picked = params.get("drivers") || "";
  const drivers = useMemo(() => picked.split(",").filter(Boolean), [picked]);
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };

  // Every request belongs to the selection that started it: a slow answer for the previous season, session or
  // tab must not replace what is on screen now.
  useEffect(() => {
    let live = true;
    api.season(year).then((r) => {
      if (!live) return;
      setGps(r.grands_prix);
      if (!sessionKey && r.grands_prix.length) {
        const last = r.grands_prix[r.grands_prix.length - 1];
        const race = last.sessions.find((s) => s.name === "Race") ?? last.sessions[last.sessions.length - 1];
        set({ session: String(race.key) });
      }
    }).catch((e) => live && setError(e.message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [year]);

  useEffect(() => {
    if (!sessionKey) return;
    let live = true;
    setInfo(null);
    setError(null);
    api.session(sessionKey).then((r) => live && setInfo(r)).catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [sessionKey]);

  const lapKey = laps.join(",");
  const tabs = tabsFor(info?.session ?? null);
  const active = tabs.find((t) => t.id === tab) ?? tabs[0];
  useEffect(() => { setLaps([null, null]); }, [sessionKey, picked]);

  useEffect(() => {
    if (!sessionKey || !info || info.session.key !== sessionKey) return;
    let live = true;
    setBlocks(null);
    setError(null);
    const d = active.drivers ? drivers.slice(0, active.drivers) : [];
    const l = active.id === "telemetry" ? laps.filter((x): x is number => x !== null) : [];
    const lapArg = active.id === "telemetry" && laps[0] === null && laps[1] !== null ? [] : l;
    api.view(sessionKey, active.id, d, lapArg).then((r) => live && setBlocks(r.blocks)).catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [sessionKey, info, active.id, picked, lapKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const gp = gps.find((g) => g.sessions.some((s) => s.key === sessionKey));
  const toggleDriver = (code: string) => {
    const max = active.drivers ?? 0;
    let next = drivers.includes(code) ? drivers.filter((d) => d !== code) : [...drivers, code];
    if (max && next.length > max) next = next.slice(next.length - max);
    set({ drivers: next.length ? next.join(",") : null });
  };
  const exportView = async () => {
    if (!blocks || !info) return;
    setExporting(true);
    try { await downloadReport(`${info.session.label} – ${active.label}`, blocks); } finally { setExporting(false); }
  };

  return (
    <div className="mx-auto max-w-6xl px-4 pt-6 pb-16 sm:px-6">
      {/* selectors */}
      <div className="flex flex-wrap items-center gap-2">
        <select value={year} onChange={(e) => setParams({ year: e.target.value })} aria-label="Season"
          className="rounded-lg border border-line2 bg-card px-2.5 py-1.5 text-sm outline-none focus:border-accent">
          {seasons.map((y) => <option key={y}>{y}</option>)}
        </select>
        <select value={gp?.round ?? ""} aria-label="Grand Prix"
          onChange={(e) => { const g = gps.find((x) => x.round === Number(e.target.value)); const s = g?.sessions.find((x) => x.name === "Race") ?? g?.sessions.at(-1); if (s) set({ session: String(s.key), tab: null, drivers: null }); }}
          className="min-w-56 rounded-lg border border-line2 bg-card px-2.5 py-1.5 text-sm outline-none focus:border-accent">
          {gps.map((g) => <option key={g.round} value={g.round}>R{String(g.round).padStart(2, "0")} · {g.gp}</option>)}
        </select>
        <div className="flex flex-wrap gap-1">
          {gp?.sessions.map((s) => (
            <button key={s.key} onClick={() => set({ session: String(s.key), tab: null })}
              className={clsx("rounded-full border px-3 py-1 text-xs transition", s.key === sessionKey ? "border-accent bg-accent/15 text-white" : "border-line2 text-muted hover:text-white")}>
              {SHORT[s.name] ?? s.name}
            </button>
          ))}
        </div>
      </div>

      {/* banner */}
      <div className="relative mt-5 overflow-hidden rounded-2xl border border-line bg-gradient-to-br from-[#2a0d10] via-card to-card p-6">
        <div className="absolute inset-x-0 top-0 h-[3px] bg-accent" />
        <div className="eyebrow">Formula 1 · Round {gp?.round ?? "–"} of {year}{info ? ` · ${info.session.name}` : ""}</div>
        <h1 className="mt-2 font-display text-3xl sm:text-4xl font-bold text-white">{gp?.gp ?? "Loading…"}</h1>
        {gp && <div className="mt-2 flex items-center gap-2 text-sm text-muted">
          <span className="inline-flex items-center gap-1 rounded-md border border-accent/40 bg-accent/10 px-2 py-0.5 text-ink"><MapPin className="size-3.5" />{gp.location}</span>
          <span>{new Date(gp.date).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}</span>
          <button onClick={() => nav("/ask", { state: { fresh: Date.now() } })} className="ml-auto hidden text-xs text-muted hover:text-white sm:block">Ask a question instead →</button>
        </div>}
      </div>

      {/* tabs */}
      <div className="sticky top-0 z-10 -mx-4 mt-4 overflow-x-auto scroll-thin border-b border-line bg-bg/90 px-4 backdrop-blur sm:-mx-6 sm:px-6">
        <div className="flex gap-1">
          {tabs.map((t) => (
            <button key={t.id} onClick={() => set({ tab: t.id })}
              className={clsx("whitespace-nowrap border-b-2 px-3 py-2.5 text-sm transition", t.id === active.id ? "border-accent text-white" : "border-transparent text-muted hover:text-ink")}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* driver chips */}
      {!!active.drivers && info && (
        <div className="mt-4 flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs text-muted">{active.drivers === 2 ? "Pick two drivers:" : active.drivers <= 3 ? "Focus drivers:" : "Filter drivers:"}</span>
          {info.drivers.map((d) => {
            const on = drivers.includes(d.code);
            return (
              <button key={d.code} onClick={() => toggleDriver(d.code)} title={`${d.name} · ${d.team}`}
                className={clsx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition",
                  on ? "border-white/40 bg-white/10 text-white" : "border-line2 text-muted hover:text-white")}>
                <span className="size-2 rounded-full" style={{ background: d.colour }} />{d.code}
              </button>
            );
          })}
          {!!drivers.length && <button onClick={() => set({ drivers: null })} className="ml-1 text-xs text-faint hover:text-white">clear</button>}
        </div>
      )}
      {active.id === "telemetry" && info && drivers.length === 2 && (
        <div className="mt-3 flex flex-wrap gap-2">
          <LapPicker sessionKey={info.session.key} code={drivers[0]} value={laps[0]} onChange={(v) => setLaps([v, laps[1]])} />
          <LapPicker sessionKey={info.session.key} code={drivers[1]} value={laps[1]} onChange={(v) => setLaps([laps[0], v])} />
        </div>
      )}

      <div className="mt-5">
        {error && <div className="rounded-xl border border-accent/40 bg-accent/10 px-4 py-3 text-sm">{error}</div>}
        {!blocks && !error && <div className="flex flex-col gap-3">{[0, 1, 2].map((i) => <div key={i} className="h-40 animate-pulse rounded-2xl border border-line bg-card/60" />)}</div>}
        {blocks && <Blocks blocks={blocks} onAsk={(q) => nav("/ask", { state: { ask: q, fresh: Date.now() } })} />}
        {blocks && !!blocks.length && (
          <button onClick={exportView} disabled={exporting} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs text-muted hover:text-white disabled:opacity-50">
            <Download className="size-3.5" />{exporting ? "Building report…" : "Export this view as a report"}
          </button>
        )}
      </div>
    </div>
  );
}
