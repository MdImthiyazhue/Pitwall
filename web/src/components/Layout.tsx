import clsx from "clsx";
import { BarChart3, Flag, KeyRound, Menu, MessageSquarePlus, MessagesSquare, Trash2, Trophy, X } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { accessKey, api } from "../lib/api";
import { useConversations } from "../lib/conversations";
import type { Meta } from "../lib/types";
import { Logo } from "./Logo";

export type Shell = ReturnType<typeof useConversations> & { meta: Meta | null; refreshMeta: () => void };

function AccessDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState(accessKey.get());
  const [state, setState] = useState<"idle" | "checking" | "ok" | "bad">("idle");
  const save = async () => {
    accessKey.set(value.trim());
    if (!value.trim()) { onSaved(); onClose(); return; }
    setState("checking");
    try {
      const r = await api.auth();
      setState(r.valid ? "ok" : "bad");
      if (r.valid) { onSaved(); setTimeout(onClose, 700); }
    } catch { setState("bad"); }
  };
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4" onClick={onClose}>
      <div className="w-full max-w-md rounded-2xl border border-line bg-panel p-6" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Team access">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-lg font-bold">Team access</h2>
          <button onClick={onClose} aria-label="Close" className="text-muted hover:text-white"><X className="size-5" /></button>
        </div>
        <p className="mt-2 text-sm text-muted">Built-in answers are free and unlimited. If the server has an AI assistant, an access key removes its usage limits.</p>
        <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="Paste your access key" type="password"
          className="mt-4 w-full rounded-xl border border-line2 bg-card px-3 py-2.5 text-sm outline-none focus:border-accent" />
        <div className="mt-3 h-5 text-sm">
          {state === "checking" && <span className="text-muted">Checking…</span>}
          {state === "ok" && <span className="text-ok">Key accepted: unlimited AI answers.</span>}
          {state === "bad" && <span className="text-accent">That key was not accepted.</span>}
        </div>
        <div className="mt-2 flex justify-end gap-2">
          <button onClick={() => { setValue(""); accessKey.set(""); onSaved(); onClose(); }} className="rounded-lg px-3 py-2 text-sm text-muted hover:text-white">Remove key</button>
          <button onClick={save} className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent2">Save</button>
        </div>
      </div>
    </div>
  );
}

export function Layout() {
  const convs = useConversations();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState(false);
  const nav = useNavigate();
  const loc = useLocation();
  const refreshMeta = () => { api.meta().then(setMeta).catch(() => setMeta(null)); };
  useEffect(refreshMeta, []);
  useEffect(() => setOpen(false), [loc.pathname]);

  const link = (to: string, Icon: typeof Flag, label: string) => (
    <NavLink to={to} end={to === "/"} className={({ isActive }) => clsx(
      "flex items-center gap-3 rounded-xl px-3 py-2 text-[14px] transition",
      isActive ? "bg-white/[0.06] text-white" : "text-muted hover:bg-white/[0.03] hover:text-ink")}>
      <Icon className="size-4" />{label}
    </NavLink>
  );

  const sidebar = (
    <aside className="flex h-full w-72 flex-col border-r border-line bg-panel">
      <div className="flex items-center justify-between px-5 pt-5 pb-4">
        <button onClick={() => nav("/")} className="text-left"><Logo /></button>
        <button className="lg:hidden text-muted" onClick={() => setOpen(false)} aria-label="Close menu"><X className="size-5" /></button>
      </div>
      <div className="px-3">
        <button onClick={() => nav("/", { state: { fresh: Date.now() } })}
          className="mb-3 flex w-full items-center justify-center gap-2 rounded-xl border border-line2 bg-card py-2.5 text-sm font-medium hover:border-accent/60">
          <MessageSquarePlus className="size-4 text-accent" /> New question
        </button>
        <nav className="flex flex-col gap-0.5">
          {link("/", MessagesSquare, "Ask the pit wall")}
          {link("/race", Flag, "Race hub")}
          {link("/season", Trophy, "Season")}
        </nav>
      </div>
      <div className="mt-5 px-5 eyebrow">Recent</div>
      <div className="mt-2 flex-1 overflow-y-auto scroll-thin px-3 pb-3">
        {convs.list.length === 0 && <p className="px-2 text-xs text-faint">Your questions will appear here.</p>}
        {convs.list.map((c) => (
          <div key={c.id} className="group flex items-center rounded-lg hover:bg-white/[0.03]">
            <NavLink to={`/c/${c.id}`} className={({ isActive }) => clsx("flex-1 truncate px-2 py-1.5 text-[13px]", isActive ? "text-white" : "text-muted")}>
              {c.title}
            </NavLink>
            <button onClick={() => { convs.remove(c.id); if (loc.pathname === `/c/${c.id}`) nav("/"); }}
              className="mr-1 hidden rounded p-1 text-faint hover:text-accent group-hover:block" aria-label={`Delete ${c.title}`}>
              <Trash2 className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
      <div className="border-t border-line px-4 py-3 text-xs text-muted">
        <div className="flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5"><BarChart3 className="size-3.5" /> Built-in engine · unlimited</span>
        </div>
        <div className="mt-1 text-faint">
          Knowledge: {meta?.knowledge ? `${meta.knowledge.by_kind.regulation ?? 0} rule clauses · ${meta.knowledge.decisions} stewards' docs · ${meta.knowledge.by_kind.wiki ?? 0} articles` : "–"}
        </div>
        <div className="mt-1.5 flex items-center justify-between">
          <span className={clsx("inline-flex items-center gap-1.5", meta?.ai.enabled ? "text-ai" : "text-faint")}>
            ● AI {meta?.ai.enabled ? (meta.ai.unlimited ? "· unlimited" : `· ${meta.ai.remaining ?? 0}/h left`) : "· off"}
          </span>
          <button onClick={() => setDialog(true)} className="inline-flex items-center gap-1 text-muted hover:text-white"><KeyRound className="size-3.5" />Access</button>
        </div>
        <p className="mt-2 text-[11px] leading-snug text-faint">Official F1 timing via OpenF1. Unofficial; not associated with Formula 1.</p>
      </div>
    </aside>
  );

  const shell: Shell = { ...convs, meta, refreshMeta };
  return (
    <div className="flex h-full">
      <div className="hidden lg:block">{sidebar}</div>
      {open && <div className="fixed inset-0 z-40 flex lg:hidden"><div className="h-full">{sidebar}</div><div className="flex-1 bg-black/60" onClick={() => setOpen(false)} /></div>}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-3 border-b border-line px-4 py-3 lg:hidden">
          <button onClick={() => setOpen(true)} aria-label="Open menu"><Menu className="size-5" /></button>
          <Logo size={18} />
        </div>
        <main className="min-h-0 flex-1 overflow-y-auto scroll-thin grid-bg"><Outlet context={shell} /></main>
      </div>
      {dialog && <AccessDialog onClose={() => setDialog(false)} onSaved={refreshMeta} />}
    </div>
  );
}
