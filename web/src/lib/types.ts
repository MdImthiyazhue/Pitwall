export type Block = BlockBody & { optional?: boolean; origin?: string };

export type BlockBody =
  | { type: "text"; markdown: string }
  | { type: "notice"; level: "info" | "warning" | "error"; markdown: string }
  | { type: "kpis"; items: { label: string; value: string; hint?: string | null }[] }
  | { type: "chart"; title?: string | null; caption?: string | null; figure: { data: unknown[]; layout: Record<string, unknown> } }
  | { type: "table"; title?: string | null; caption?: string | null; columns: string[]; rows: (string | number | null)[][] }
  | { type: "podium"; entries: { position: number; code: string; name: string; team: string; colour: string; time?: string }[] }
  | { type: "suggestions"; items: string[] }
  | { type: "sources"; items: Source[] };

export type Source = { n: number; title: string; url: string | null; kind: string; snippet?: string; cited?: boolean };
export type Step = { id: string; label: string; state: "running" | "done" | "error" };

export type SessionInfo = {
  key: number; meeting_key: number; year: number; round: number; gp: string; name: string; type: string;
  location: string; country: string; circuit: string; date: string; label: string;
};

export type GrandPrix = {
  round: number; meeting_key: number; gp: string; location: string; country: string; date: string;
  sessions: { key: number; name: string }[];
};

export type Driver = { code: string; name: string; team: string; colour: string; number: number; headshot?: string | null };

export type QueryContext = {
  intent: string; year: number | null; round: number | null; session: string | null;
  drivers: string[]; teams: string[]; laps: number[];
} | null;

export type AnswerContext = { label: string; title: string; intent: string; session: SessionInfo | null; drivers: string[]; year: number };

export type ChatMessage =
  | { id: string; role: "user"; text: string }
  | {
      id: string; role: "assistant"; blocks: Block[]; status?: string | null; context?: AnswerContext | null;
      source?: "engine" | "ai"; suggestions?: string[]; done: boolean; question: string;
      answer?: string; steps?: Step[]; plan?: { understood: string | null; format: string } | null;
    };

export type Conversation = { id: string; title: string; updated: number; messages: ChatMessage[]; context: QueryContext };

export type Meta = {
  version: string; default_year: number; years: number[];
  ai: { enabled: boolean; model: string | null; unlimited: boolean; remaining: number | null }; examples: string[];
  knowledge: { chunks: number; by_kind: Record<string, number>; decisions: number };
};

export type Story = {
  source: string; title: string; url: string; summary: string; image: string | null; published: string;
  sources: string[]; also: { source: string; url: string; title: string }[]; breaking: boolean; age_hours: number;
};
export type NewsFeed = { updated: string; sources: string[]; breaking: Story[]; days: { date: string; stories: Story[] }[] };
export type Latest = { session: SessionInfo | null; podium: { position: number; code: string; name: string; team: string; colour: string }[] };
