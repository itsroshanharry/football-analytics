// Client for the FastAPI backend (src/faa/api/app.py).

// Empty = same origin (the UI served by `faa api serve`). For `next dev`, set
// NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 in frontend/.env.local.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/$/, "");

export type Match = {
  match_id: number;
  match_date: string;
  stage: string;
  home_team: string;
  away_team: string;
  home_score: number;
  away_score: number;
};

export type Evidence = {
  tool: string;
  arguments: Record<string, unknown>;
  event_ids: string[];
  n_event_ids: number;
};

export type Answer = {
  question: string;
  status: "answered" | "premise_corrected" | "refused" | "needs_clarification" | "unverified" | "provider_error";
  answer: string;
  key_numbers: { label: string; value: string }[];
  category: string;
  evidence: Evidence[];
  charts: string[];
  verified: boolean;
  verifier_attempts: number;
  llm_calls: number;
  cost_usd: number | null;
  latency_s: number;
  cached?: boolean; // served from the answer cache: no LLM call (ADR-033)
  cached_at?: number; // when it was first answered and verified (Unix seconds)
};

export async function getExamples(): Promise<string[]> {
  try {
    const r = await fetch(`${API_URL}/api/examples`);
    return r.ok ? ((await r.json()).examples as string[]) : [];
  } catch {
    return [];
  }
}

export type AgentEvent =
  | { type: "stage"; stage: string }
  | { type: "plan"; category: string; steps: string[] }
  | { type: "tool_call"; tool: string; arguments: Record<string, unknown> }
  | { type: "tool_result"; tool: string; ok: boolean; error: string | null; n_event_ids: number }
  | { type: "verifier"; ok: boolean; unsupported: string[]; misattributed: string[]; contradictions: string[] }
  | { type: "answer"; answer: Answer }
  | { type: "limit"; reason: string; message: string; retry_after_s: number }
  | { type: "error"; message: string };

export type EventRow = {
  id: string;
  match_id: number;
  period: number;
  minute: number;
  clock_minute: number;
  second: number;
  type: string;
  team: string;
  player: string | null;
  position: string | null;
  outcome: string | null;
  play_pattern: string | null;
};

export async function getMatches(): Promise<Match[]> {
  const r = await fetch(`${API_URL}/api/matches`);
  if (!r.ok) throw new Error(`matches: ${r.status}`);
  return (await r.json()).matches as Match[];
}

export async function getEvidence(ids: string[]): Promise<EventRow[]> {
  const r = await fetch(`${API_URL}/api/evidence`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ event_ids: ids.slice(0, 50) }),
  });
  if (!r.ok) throw new Error(`evidence: ${r.status}`);
  return (await r.json()).events as EventRow[];
}

export function chatSocket(): WebSocket {
  const base = API_URL || `${window.location.protocol}//${window.location.host}`;
  return new WebSocket(`${base.replace(/^http/, "ws")}/api/chat`);
}

export const reportUrl = (matchId: number) => `${API_URL}/api/report/${matchId}`;
export const chartUrl = (path: string) => `${API_URL}${path}`;

export type MomentStep = {
  type: "Pass" | "Carry" | "Dribble" | "Shot";
  player: string;
  x: number;
  y: number;
  end_x: number;
  end_y: number;
  outcome: string | null;
  clock_minute: number;
};

export type FramePlayer = { x: number; y: number; teammate: boolean; keeper: boolean; actor?: boolean };

export type Moment = {
  id: string;
  title: string;
  question: string;
  match_id: number;
  match: string;
  stage: string;
  date: string;
  stadium: string | null;
  period: number;
  team: string;
  home_team: string;
  away_team: string;
  home_score: number;
  away_score: number;
  opponent: string;
  colors: { attack: string; defend: string; keeper: string };
  player: string;
  outcome: string;
  clock_minute: number;
  shootout: Record<string, number> | null;
  steps: MomentStep[];
  frame: FramePlayer[];
};

export async function getMoments(): Promise<Moment[]> {
  const r = await fetch(`${API_URL}/api/moments`);
  if (!r.ok) throw new Error(`moments: ${r.status}`);
  return (await r.json()).moments as Moment[];
}

export type Usage = { questions_left_this_hour: number; visitor_budget_left: boolean; site_open: boolean; per_hour: number };

export async function getUsage(): Promise<Usage | null> {
  try {
    const r = await fetch(`${API_URL}/api/usage`);
    return r.ok ? ((await r.json()) as Usage) : null;
  } catch {
    return null;
  }
}
