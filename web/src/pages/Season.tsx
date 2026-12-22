import clsx from "clsx";
import { useEffect, useState } from "react";
import { useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { Blocks } from "../components/Blocks";
import type { Shell } from "../components/Layout";
import { api } from "../lib/api";
import type { Block, Driver } from "../lib/types";

const TABS = [
  { id: "drivers", label: "Drivers' championship" }, { id: "constructors", label: "Constructors" },
  { id: "teammates", label: "Teammate head-to-heads" }, { id: "driver", label: "Driver season" }, { id: "tyres", label: "Tyre wear by circuit" },
];

export default function Season() {
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const { seasons } = useOutletContext<Shell>();
  const year = Number(params.get("year") || seasons[0]);
  const tab = params.get("tab") || "drivers";
  const driver = params.get("driver") || "";
  const [blocks, setBlocks] = useState<Block[] | null>(null);
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [error, setError] = useState<string | null>(null);
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); n.set(k, v); setParams(n, { replace: true }); };

  useEffect(() => {
    let live = true;
    api.season(year).then(async (r) => {
      const last = r.grands_prix.findLast((g) => g.sessions.some((s) => s.name === "Race"))?.sessions.find((s) => s.name === "Race");
      const list = last ? (await api.session(last.key)).drivers : [];
      if (live) setDrivers(list);
    }).catch(() => live && setDrivers([]));
    return () => { live = false; };
  }, [year]);

  useEffect(() => {
    let live = true;
    setBlocks(null);
    setError(null);
    const d = tab === "driver" ? [driver || drivers[0]?.code].filter(Boolean) as string[] : [];
    if (tab === "driver" && !d.length) return;
    api.seasonView(year, tab, d).then((r) => live && setBlocks(r.blocks)).catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [year, tab, driver, drivers]);

  return (
    <div className="mx-auto max-w-6xl px-4 pt-6 pb-16 sm:px-6">
      <div className="flex items-end justify-between gap-3">
        <div>
          <div className="eyebrow">Formula 1 · season</div>
          <h1 className="mt-1 font-display text-3xl font-bold text-white">{year} season</h1>
        </div>
        <select value={year} onChange={(e) => set("year", e.target.value)} aria-label="Season"
          className="rounded-lg border border-line2 bg-card px-2.5 py-1.5 text-sm outline-none focus:border-accent">
          {seasons.map((y) => <option key={y}>{y}</option>)}
        </select>
      </div>
      <div className="mt-4 flex gap-1 overflow-x-auto scroll-thin border-b border-line">
        {TABS.map((t) => (
          <button key={t.id} onClick={() => set("tab", t.id)}
            className={clsx("whitespace-nowrap border-b-2 px-3 py-2.5 text-sm", t.id === tab ? "border-accent text-white" : "border-transparent text-muted hover:text-ink")}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "driver" && (
        <div className="mt-4 flex flex-wrap gap-1.5">
          {drivers.map((d) => (
            <button key={d.code} onClick={() => set("driver", d.code)}
              className={clsx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs", (driver || drivers[0]?.code) === d.code ? "border-white/40 bg-white/10 text-white" : "border-line2 text-muted hover:text-white")}>
              <span className="size-2 rounded-full" style={{ background: d.colour }} />{d.code}
            </button>
          ))}
        </div>
      )}
      <div className="mt-5">
        {error && <div className="rounded-xl border border-accent/40 bg-accent/10 px-4 py-3 text-sm">{error}</div>}
        {!blocks && !error && <div className="flex flex-col gap-3">{[0, 1].map((i) => <div key={i} className="h-48 animate-pulse rounded-2xl border border-line bg-card/60" />)}</div>}
        {blocks && <Blocks blocks={blocks} onAsk={(q) => nav("/ask", { state: { ask: q, fresh: Date.now() } })} />}
      </div>
    </div>
  );
}
