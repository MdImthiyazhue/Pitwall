import type { Block, Driver, GrandPrix, Latest, Meta, NewsFeed, QueryContext, SessionInfo } from "./types";

const KEY_STORAGE = "pitwall.accessKey";
export const accessKey = {
  get: () => localStorage.getItem(KEY_STORAGE) || "",
  set: (v: string) => (v ? localStorage.setItem(KEY_STORAGE, v) : localStorage.removeItem(KEY_STORAGE)),
};

function headers(extra: Record<string, string> = {}): Record<string, string> {
  const h: Record<string, string> = { ...extra };
  const k = accessKey.get();
  if (k) h["X-Access-Key"] = k;
  return h;
}

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { headers: headers() });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail || msg; } catch { /* keep status text */ }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  meta: () => getJSON<Meta>("/api/meta"),
  news: (days = 7) => getJSON<NewsFeed>(`/api/news?days=${days}`),
  latest: () => getJSON<Latest>("/api/latest"),
  auth: () => getJSON<{ valid: boolean }>("/api/auth"),
  season: (year: number) => getJSON<{ year: number; grands_prix: GrandPrix[] }>(`/api/seasons/${year}`),
  session: (key: number) => getJSON<{ session: SessionInfo; drivers: Driver[] }>(`/api/sessions/${key}`),
  laps: (key: number, code: string) =>
    getJSON<{ laps: { lap: number; time: string; seconds: number; compound: string; best: boolean; pit: boolean }[] }>(
      `/api/sessions/${key}/laps/${code}`),
  view: (key: number, view: string, drivers: string[] = [], laps: number[] = []) => {
    const p = new URLSearchParams();
    if (drivers.length) p.set("drivers", drivers.join(","));
    if (laps.length) p.set("laps", laps.join(","));
    return getJSON<{ blocks: Block[] }>(`/api/sessions/${key}/views/${view}?${p}`);
  },
  seasonView: (year: number, view: string, drivers: string[] = []) =>
    getJSON<{ blocks: Block[] }>(`/api/season/${year}/views/${view}${drivers.length ? `?drivers=${drivers.join(",")}` : ""}`),
};

export type ChatEvent =
  | { event: "source"; source: "engine" | "ai" }
  | { event: "understood"; confident: boolean }
  | { event: "context"; label: string; title: string; intent: string; session: SessionInfo | null; drivers: string[]; year: number }
  | { event: "status"; text: string }
  | { event: "block"; block: Block }
  | { event: "suggestions"; items: string[] }
  | { event: "tool"; id: string; label: string; state: "running" | "done" | "error" }
  | { event: "answer"; markdown: string }
  | { event: "answer_delta"; text: string }
  | { event: "answer_reset" }
  | { event: "plan"; understood: string | null; format: string }
  | { event: "done"; query: QueryContext };

/** POST a question and receive the answer as a stream of server-sent events. */
export async function streamChat(
  body: { message: string; context: QueryContext; history: { role: string; content: string }[]; mode?: string },
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch("/api/chat", {
    method: "POST", headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(body), signal,
  });
  if (!r.ok || !r.body) throw new Error(r.status === 429 ? "Too many requests. Wait a moment and try again." : `Chat failed (${r.status})`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      if (chunk.startsWith("data: ")) {
        try { onEvent(JSON.parse(chunk.slice(6))); } catch { /* ignore a malformed event */ }
      }
    }
  }
}

/** Build a self-contained HTML report on the server and download it. */
export async function downloadReport(title: string, blocks: Block[], subtitle?: string) {
  const r = await fetch("/api/report", {
    method: "POST", headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ title, subtitle, blocks: blocks.filter((b) => b.type !== "suggestions") }),
  });
  if (!r.ok) throw new Error(`Report failed (${r.status})`);
  const blob = await r.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = (title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "pitwall-report") + ".html";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
