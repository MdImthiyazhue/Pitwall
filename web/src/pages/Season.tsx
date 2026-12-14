import clsx from "clsx";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Blocks } from "../components/Blocks";
import { api } from "../lib/api";
import type { Block, Driver } from "../lib/types";

const TABS = [
  { id: "drivers", label: "Drivers' championship" }, { id: "constructors", label: "Constructors" },
  { id: "teammates", label: "Teammate head-to-heads" }, { id: "driver", label: "Driver season" }, { id: "tyres", label: "Tyre wear by circuit" },
];

export default function Season() {
  const [params, setParams] = useSearchParams();
  const year = Number(params.get("year") || 2026);
  const tab = params.get("tab") || "drivers";
  const driver = params.get("driver") || "";
  const [blocks, setBlocks] = useState<Block[] | null>(null);
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [error, setError] = useState<string | null>(null);
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); n.set(k, v); setParams(n, { replace: true }); };

  useEffect(() => {
    api.season(year).then(async (r) => {
      const last = r.grands_prix.at(-1)?.sessions.find((s) => s.name === "Race");
      if (last) setDrivers((await api.session(last.key)).drivers);
    }).catch(() => setDrivers([]));
  }, [year]);

  useEffect(() => {
    setBlocks(null);
    setError(null);
    const d = tab === "driver" ? [driver || drivers[0]?.code].filter(Boolean) as string[] : [];
    if (tab === "driver" && !d.length) return;
    api.seasonView(year, tab, d).then((r) => setBlocks(r.blocks)).catch((e) => setError(e.message));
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
          {[2026, 2025, 2024, 2023].map((y) => <option key={y}>{y}</option>)}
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
        {blocks && <Blocks blocks={blocks} />}
      </div>
    </div>
  );
}
