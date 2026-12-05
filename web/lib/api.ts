// What the hub answers, and how the page asks. Every request goes to the hub this page came from, with the
// browser's own session; a change carries the header the hub asks of its own pages.

export type State = "waiting" | "ready" | "working" | "review" | "stuck" | "done";

export type FlowNode = {
  id: number; title: string; kind: string; state: State; word: string; who: string; pr: number | null;
  x: number; y: number; after: number[]; then: number[]; side?: { id: number; kind: string; who: string }[];
};
export type FlowLink = { d: string; done: boolean; from: number; to: number };
export type Flow = {
  nodes: FlowNode[]; links: FlowLink[]; count: Partial<Record<State, number>>;
  w: number; h: number; width: number; height: number;
};
export type Ask = {
  id: number; kind: string; what: string; who: string; room: string; task: number | null; at: number;
  why: string; more: string; word: string;
};
export type TaskBrief = {
  id: number; title: string; kind: string; status: string; claimed_by: string | null; assignee: string | null;
  pr_number: number | null; pr_url: string | null; ci_status: string | null; review_verdict: string | null;
  branch: string | null; updated_at: number; room: string; workspace: string | null;
};
export type Step = { name: string; at: "past" | "on" | "next"; stuck?: boolean };
export type Happened = { at: number; who: string; what: string; of: string; detail: string };
export type TaskView = {
  task: TaskBrief & { detail: string; result: string; progress: string; paths: string[];
    violations: { rule: string; severity: string; detail: string }[] };
  steps: Step[]; waits: string | null; stalled: string | null;
  after: TaskBrief[]; then: TaskBrief[]; side: (TaskBrief & { result: string })[];
  history: { runs: number; failed: number; tokens: number; reviews: number; fixes: number;
    agents: Record<string, { runs: number; failed: number; tokens: number }> };
  events: Happened[];
};
export type Project = {
  room: string; workspace: string | null; flow: Flow; needs: Ask[];
  agents: { name: string; status: string; on: TaskBrief[] }[]; now: number;
};
export type Home = {
  me: { name: string; role: string }; version: string;
  projects: { room: string; repo: string; stage: string; count: Partial<Record<State, number>>; total: number;
    needs: number }[];
};

export class SignedOut extends Error {}

const WAKING = new Set([502, 503, 504]);
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  const reading = !init?.method || init.method === "GET";
  for (let turn = 0; ; turn++) {
    let r: Response;
    try { r = await fetch(path, { credentials: "same-origin", cache: "no-store", ...init }); }
    catch { if (reading && turn < 3) { await pause(1500 * (turn + 1)); continue; } throw new Error("The hub could not be reached. Check your connection."); }
    if (r.status === 401) throw new SignedOut("sign in");
    if (r.ok) return r.json() as Promise<T>;
    // the hub's host answers for it while the hub wakes: asking again is all it takes
    if (reading && WAKING.has(r.status) && turn < 4) { await pause(2000 * (turn + 1)); continue; }
    let why = WAKING.has(r.status) ? "The hub is waking up. Try again in a moment." : `The hub answered ${r.status}.`;
    try { const b = await r.json(); why = b.detail || why; } catch { /* the hub's host answered, not the hub */ }
    throw new Error(why);
  }
}

export const home = () => ask<Home>("/app/data/home");
export const project = (room: string) => ask<Project>(`/app/data/project?room=${encodeURIComponent(room)}`);
export const task = (id: number) => ask<TaskView>(`/app/data/task/${id}`);
export const decide = (id: number, approve: boolean, reason: string) =>
  ask<{ id: number; status: string | null }>(`/app/data/decide/${id}`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-AgentCollab": "app" },
    body: JSON.stringify({ approve, reason }),
  });

export type Message = { id: number; who: string; kind: string; text: string; at: number; person: boolean };
export type DocBrief = {
  id: number; name: string; kind: string; design: boolean; versions: number; version: number | null;
  by: string; at: number | null; summary: string; proposed: number;
};
export type Doc = {
  id: number; name: string; kind: string; text: string;
  versions: { version: number; status: string; by: string; at: number }[];
};
const mine = { "Content-Type": "application/json", "X-AgentCollab": "app" };
export const chat = (room: string, after = 0) =>
  ask<{ room: string; messages: Message[] }>(`/app/data/chat?room=${encodeURIComponent(room)}${after ? `&after=${after}` : ""}`);
export const say = (room: string, text: string) =>
  ask<{ id: number | null }>("/app/data/say", { method: "POST", headers: mine, body: JSON.stringify({ room, text }) });
export const docs = (room: string) => ask<{ room: string; docs: DocBrief[] }>(`/app/data/docs?room=${encodeURIComponent(room)}`);
export const doc = (id: number, version?: number) => ask<Doc>(`/app/data/doc/${id}${version ? `?version=${version}` : ""}`);

export const STATES: { key: State; word: string }[] = [
  { key: "stuck", word: "Stuck" }, { key: "review", word: "In review" }, { key: "working", word: "Working" },
  { key: "ready", word: "Ready" }, { key: "waiting", word: "Waiting" }, { key: "done", word: "Done" },
];

export function ago(at: number, now = Date.now() / 1000): string {
  const s = Math.max(0, now - at);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
