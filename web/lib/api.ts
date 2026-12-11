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
  id: number; kind: string; what: string; says?: string; who: string; room: string; task: number | null; at: number;
  why: string; more: string; word: string;
  choices?: string[]; reach?: string;
  plan?: { summary: string; design: string[]; tasks: { title: string; who: string; size: number | null }[];
    docs: { key: string; id: number; version: number | null }[]; raw: Record<string, unknown>[] | null };
  change?: { summary: string; risks: string[]; red: number; amber: number; set_aside: string[];
    rows: { op: string; title: string; task: number | null; worst: string; checks: { level: string; text: string }[] }[] };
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
  events: Happened[]; can: string[]; agents: string[];
};
export type Project = {
  room: string; workspace: string | null; flow: Flow; needs: Ask[];
  agents: { name: string; status: string; on: TaskBrief[] }[]; now: number; phases: Phase[];
};
export type Home = {
  me: { name: string; role: string; call?: string }; version: string;
  projects: { room: string; repo: string; stage: string; count: Partial<Record<State, number>>; total: number;
    needs: number }[];
  rooms: { room: string; topic: string }[];
  needs: Ask[];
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
export type Answer = { approve?: boolean; reason?: string; decision?: "allow_once" | "allow_always" | "deny_once" | "deny_always"; answer?: string;
  plan?: Record<string, unknown>[] };
export const decide = (id: number, a: Answer) =>
  ask<{ id: number; status: string | null }>(`/app/data/decide/${id}`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-AgentCollab": "app" }, body: JSON.stringify(a),
  });

export type Message = { id: number; who: string; kind: string; text: string; at: number; person: boolean };
export type DocBrief = {
  id: number; name: string; kind: string; design: boolean; versions: number; version: number | null;
  by: string; at: number | null; summary: string; proposed: number;
};
export type Doc = {
  id: number; name: string; kind: string; text: string; version: number | null; can_edit: boolean;
  versions: { version: number; status: string; by: string; at: number; summary: string }[];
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

/* ---- creating: a project, its documents, what it should build ---- */
export type Options = {
  teams: { key: string; title: string; about: string; agents: number }[];
  laptops: string[]; kinds: string[]; add_kinds?: string[]; upload_mb: number; decides: boolean; github?: boolean;
};
export type Picked = { file: File; name: string; kind: string };
const change = (path: string, body: unknown) =>
  ask<never>(path, { method: "POST", headers: { "Content-Type": "application/json", "X-AgentCollab": "app" }, body: JSON.stringify(body) });

export const options = () => ask<Options>("/app/data/options");
export const newProject = (p: { name: string; repo: string; new_repo?: boolean; about?: string; team: string; laptop: string; max_agents: number; ci: boolean }) =>
  change("/app/data/project", p) as Promise<{ room: string; done: string[]; notes: string[] }>;
export const start = (room: string, text: string, artifacts: number[], staged = false) =>
  change("/app/data/start", { room, text, artifacts, staged }) as Promise<{ ok: boolean }>;

function base64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => reject(new Error(`${file.name} could not be read`));
    r.readAsDataURL(file);
  });
}
export async function addDoc(room: string, p: Picked) {
  const content_b64 = await base64(p.file);
  return change("/app/data/docs", { room, name: p.name, kind: p.kind, filename: p.file.name, content_b64 }) as Promise<{ id: number; name: string; waits: boolean }>;
}

export const KIND_WORD: Record<string, string> = {
  brd: "BRD", email: "Email", notes: "Notes", spec: "Spec", review: "Review", slides: "Slides", doc: "Other document", skill: "Skill (a SKILL.md the agents work by)",
};
/** What a file probably is, from its name: the person can change it. */
export function guess(filename: string): string {
  const n = filename.toLowerCase();
  if (/\.(eml|msg)$/.test(n) || /e-?mail/.test(n)) return "email";
  if (/brd|requirement/.test(n)) return "brd";
  if (/\.(pptx?|key)$/.test(n) || /deck|slides/.test(n)) return "slides";
  if (/spec/.test(n)) return "spec";
  if (/review/.test(n)) return "review";
  if (/notes?|minutes|\bmom\b/.test(n)) return "notes";
  return "doc";
}

/* ---- the board ---- */
export type Card = TaskBrief & { requires: string[]; after: number[]; findings: number; can_move: boolean };
export type Board = { room: string; columns: { key: string; title: string; total: number; tasks: Card[] }[]; agents: string[]; any: boolean };
export const board = (room: string) => ask<Board>(`/app/data/board?room=${encodeURIComponent(room)}`);
export const newTask = (t: { room: string; title: string; detail: string; assignee: string; requires: string; paths: string; after: string; budget: number | null; how: "task" | "plan" }) =>
  change("/app/data/task", t) as Promise<{ id: number | null }>;
export const act = (id: number, body: { action: "pause" | "resume" | "reopen" | "pr" | "assign" | "move" | "close"; reason?: string; agent?: string; to?: string }) =>
  change(`/app/data/task/${id}/act`, body) as Promise<{ ok: boolean }>;

/* ---- how a project is run ---- */
export type Member = { name: string; roles: string[]; runtime: string; machine: string; state: string; error: string; managed: boolean;
  on: { id: number; title: string }[]; wanted: string; can_run: boolean };
export type Settings = {
  room: string; project: string; repo: string; can: boolean;
  rules: { merge_by: string; safe_by: string; run_by: string; routine_by: string };
  limit: number; supervise: boolean; running: number; attention: string[]; members: Member[]; laptops: string[];
  stage: { name: string | null; title: string; next: string | null; blockers: string[] };
  model: ModelChoice | null;
};
export type ModeQuote = { mode: string; label: string; good: string;
  models: { for: string; model: string; credits: number; week_tokens: number | null; extra_per_m: number | null }[] };
export type ModelChoice = { mode: string; plan: string; week: number | null; window: number | null; extra_rate: number | null; modes: ModeQuote[] };
export const settings = (room: string) => ask<Settings>(`/app/data/settings?room=${encodeURIComponent(room)}`);
export const setProject = (room: string, part: Record<string, string | number | boolean>) =>
  change("/app/data/settings", { room, ...part }) as Promise<{ ok: boolean }>;
export const runAgent = (name: string, action: "start" | "stop", on = "") =>
  change(`/app/data/agent/${encodeURIComponent(name)}/${action}`, { on }) as Promise<{ ok: boolean; machine: string }>;
export const setA2A = (name: string, url: string, token: string) =>
  change(`/app/data/agent/${encodeURIComponent(name)}/a2a`, { url, token }) as Promise<{ ok: boolean; skills: string[] }>;
export const setHook = (name: string, url: string) =>
  change(`/app/data/agent/${encodeURIComponent(name)}/hook`, { url }) as Promise<{ ok: boolean; secret: string | null }>;
export const advance = (room: string) => change("/app/data/stage/advance", { room }) as Promise<{ ok: boolean }>;

/* ---- changes: a document's versions, a task's work ---- */
export type Change = { title: string; diff: string; cut: boolean; source?: string; branch?: string; base?: string; pr?: number | null; note?: string;
  runs?: { who: string; status: string; by: string; at: number; command: string; output: string }[] };
export const docDiff = (id: number, version?: number) => ask<Change>(`/app/data/doc/${id}/diff${version ? `?version=${version}` : ""}`);
export const taskDiff = (id: number) => ask<Change>(`/app/data/task/${id}/diff`);
export const editDoc = (id: number, text: string, summary: string) =>
  change(`/app/data/doc/${id}/edit`, { text, summary }) as Promise<{ version: number; waits: boolean }>;

/* ---- what has happened: requests and answers, rules, laptops, locks, the record ---- */
export type Activity = {
  room: string;
  asked: { id: number; kind: string; word: string; what: string; says?: string; who: string; status: string; at: number; by: string; reason: string; waits_for: string }[];
  rules: { id: number; behavior: string; tool: string; pattern: string; agent: string; room: string; by: string; at: number; can: boolean; says?: string }[];
  laptops: { name: string; owner: string; online: boolean; hosted?: boolean; version?: string; clis?: string[]; says?: string; seen: number | null; accept: number; accept_in: string[]; repos: Record<string, string>;
    workers: { agent: string; project: string; state: string; restarts: number; error: string }[] }[];
  sessions: { agent: string; project: string; client: string; host: string; seen: number; cwd: string }[];
  locks: { resource: string; holder: string; can: boolean }[];
  record: { who: string; what: string; says?: string; of: string; at: number }[];
};
export const activity = (room: string) => ask<Activity>(`/app/data/activity?room=${encodeURIComponent(room)}`);
export const removeRule = (id: number) => change(`/app/data/rule/${id}/remove`, {}) as Promise<{ ok: boolean }>;
export const unlock = (resource: string) => change("/app/data/unlock", { resource }) as Promise<{ ok: boolean }>;

/* ---- what is this person's, and who is here ---- */
export type Account = {
  me: { name: string; access: string; admin: boolean }; url: string; access: string[]; laptops_allowed?: boolean;
  tokens: { id: number; name: string; made: number; used: number | null }[];
  laptops: { name: string; online: boolean; seen: number | null }[];
  people: { name: string; access: string; emails: string[]; agents: number; laptops: string[]; operator: boolean; gone: boolean; waiting?: boolean; projects?: string[] }[];
  projects?: string[];
  alerts?: null | { slack: boolean; teams: boolean; email: boolean };
  invites: null | { google: boolean; list: { id: number; email: string; access: string; by: string; at: number; as: string; open: boolean }[] };
};
export const account = () => ask<Account>("/app/data/account");
export const accountDo = (what: string, body: Record<string, string | number>) =>
  change(`/app/data/account/${what}`, body) as Promise<{ ok: boolean; token: string | null; name: string; email: string | null; sent?: Record<string, string> }>;

/* ---- connections: the tools this hub uses (admins) ---- */
export type ConnField = { name: string; label: string; secret: boolean; set: boolean; value: string; from_server: boolean };
export type Connection = { kind: string; label: string; for: string; connected: boolean; fields: ConnField[];
  updated_by?: string | null; updated_at?: number | null };
export const connections = () => ask<{ ready: boolean; why: string; kinds: Connection[] }>("/app/data/connections");
export const connectionDo = (kind: string, what: "save" | "remove" | "test", values?: Record<string, string | null>) =>
  change(`/app/data/connections/${encodeURIComponent(kind)}/${what}`, { values: values || {} }) as Promise<Connection & { ok?: boolean; said?: string }>;

export const myConnections = () => ask<{ ready: boolean; why?: string; everywhere?: boolean; kinds: Connection[] }>("/app/data/my-connections");
export const myConnectionDo = (kind: string, what: "save" | "remove" | "test", values?: Record<string, string | null>) =>
  change(`/app/data/my-connections/${encodeURIComponent(kind)}/${what}`, { values: values || {} }) as Promise<{ ok?: boolean; said?: string }>;

/* ---- adding agents to a project ---- */
export type Library = { teams: { key: string; title: string; about: string; members: string[] }[];
  roles: { role: string; title: string; about: string; preset: string }[]; presets: string[]; laptops: string[] };
export const library = () => ask<Library>("/app/data/library");
export const addAgents = (b: { room: string; laptop: string; team?: string; role?: string; preset?: string; name?: string }) =>
  change("/app/data/library", b) as Promise<{ added: string[]; laptop: string }>;

/* ---- the rest: order of To do, design, progress, mirrors, an agent started by hand, a question to the board ---- */
export const boardWhole = (room: string, lane: string) => ask<Board>(`/app/data/board?room=${encodeURIComponent(room)}&whole=${lane}`);
export const orderTodo = (ids: number[]) => change("/app/data/board/order", { ids }) as Promise<{ ok: boolean }>;
export const askDesign = (room: string, inputs: string) => change("/app/data/design", { room, inputs }) as Promise<{ ok: boolean }>;
export const askChange = (doc: number) => change(`/app/data/doc/${doc}/change-request`, {}) as Promise<{ ok: boolean }>;
export type Progress = { percent: number; by: Record<string, number>; repo: string; webhook_at: number | null;
  week: number; cycle: { median?: number | null; p90?: number | null }; quality: { ci_failures?: number; review_rework?: number; first_time_right?: number };
  tokens: { total: number; waste: number; estimated: boolean; agents: { name: string; tokens: number; waste: number; cost: number }[] };
  sandbox: { runs: number; passed: number; failed: number; error: number; by_reviewers: number };
  deploys: { env: string; status: string; at: number | null; url: string }[] };
export const progress = (room: string) => ask<Progress>(`/app/data/progress?room=${encodeURIComponent(room)}`);
export type Twin = { ready: boolean; why?: string; can: boolean;
  jira?: { connected: boolean; site: string; project: string; label: string };
  confluence?: { connected: boolean; site: string; space: string; parent: string };
  last?: { at: number | null; created: number; updated: number; imported: number; errors: string[] } | null;
  links?: { system: string; local: string; remote: string; url: string; state: string; pending: boolean; error: string }[] };
export const twin = (room: string) => ask<Twin>(`/app/data/twin?room=${encodeURIComponent(room)}`);
export const setTwin = (room: string, b: Record<string, string | boolean>) => change("/app/data/twin", { room, ...b }) as Promise<{ ok: boolean }>;
export const registerAgent = (b: { room: string; role: string; preset: string; name: string }) =>
  change("/app/data/agent", b) as Promise<{ name: string; token: string; url: string; start: string }>;
export const askBoard = (room: string, text: string) =>
  ask<{ mood: string; reply: string }>(`/ui/q/ask?room=${encodeURIComponent(room)}&text=${encodeURIComponent(text)}`);

export const actors = () => ask<{ me: string; actors: Record<string, { type: "person" | "architect" | "techlead" | "orchestrator" | "reviewer" | "builder" | "hub" | "unknown"; word: string }> }>("/app/data/actors");

/* ---- rooms that are not projects, what is being changed now, signing out ---- */
export const newRoom = (name: string, topic: string) => change("/app/data/room", { name, topic }) as Promise<{ room: string }>;
export type Changing = { tasks: { id: number; title: string; kind: string; status: string; who: string; branch: string; pr: number | null; ci: string; review: string; live: boolean; at: number }[];
  docs: { id: number; name: string; version: number; by: string; summary: string; at: number }[] };
export const changes = (room: string) => ask<Changing>(`/app/data/changes?room=${encodeURIComponent(room)}`);
export const signOut = () => change("/app/data/signout", {}) as Promise<{ ok: boolean }>;

/* ---- where the project is, and what the assistant watches ---- */
export type Phase = { key: string; word: string; state: "done" | "now" | "waits" | "stuck" | "later"; says: string;
  tasks: { id: number; title: string; who: string; status: string }[] };
export type Watch = { mood: string; line: string; items: { id: string; level: "red" | "amber"; room: string; text: string; task?: number | null; ask?: number }[] };
export type CoachStep = { say: string; do: string; label: string };
export type CoachSays = { say: string; chips: string[]; secret: boolean; field: string; action: string; coach: string;
  profile: Record<string, string>; steps: CoachStep[] };
export const coachHello = () => ask<CoachSays>("/app/data/coach");
export const coachSay = (text: string, room: string) => change("/app/data/coach", { text, room }) as Promise<CoachSays>;
export const watch = (room: string) => ask<Watch>(`/app/data/watch?room=${encodeURIComponent(room)}`);

/* ---- consulting: a question worked out before or beside the building ---- */
export type Consult = { can: boolean; asked: { id: number; question: string; by: string; at: number; status: string; who: string; doc: number | null; sim?: number | null; simulate?: boolean; led_to?: number | null; deck?: boolean; says: string }[] };
export const consults = (room: string) => ask<Consult>(`/app/data/consult?room=${encodeURIComponent(room)}`);
export type IntakeQ = { key: string; ask: string; options: string[]; picked: string | string[]; many: boolean; why: string };
export type IntakePart = { kind: string; label: string; questions: IntakeQ[]; plan: string[];
  needs: { kind: string; why: string; required: boolean; connected: boolean }[];
  sandbox: { size: string; what: string; note: string } | null };
export type Intake = { kinds: string[]; parts: IntakePart[]; heard: string; missing: string[]; can_connect: boolean; research_here?: boolean; model?: ModeQuote };
export type IntakeAnswers = Record<string, Record<string, string | string[]>>;
/** The choices as the card showed them: what the person changed and, for the rest, what was picked for them. Sent
 *  with the question, so the work runs on what was seen and not on a second reading of a longer text (a brief that
 *  says "thorough" must not choose the deep research by itself). */
export const shown = (it: Intake | null, answers: IntakeAnswers): IntakeAnswers => {
  if (!it) return answers;
  const out: IntakeAnswers = {};
  for (const k of Object.keys(answers)) out[k] = { ...answers[k] };
  for (const p of it.parts) for (const q of p.questions) {
    out[p.kind] = out[p.kind] || {};
    if (out[p.kind][q.key] === undefined) out[p.kind][q.key] = q.picked;
  }
  return out;
};
export const intake = (room: string, question: string, domain = "") => change("/app/data/consult/intake", { room, question, domain }) as Promise<Intake>;
export const askConsult = (room: string, question: string, simulate = false, answers: IntakeAnswers = {}, kind = "") =>
  change("/app/data/consult", { room, question, simulate, answers, kind }) as Promise<{ id: number }>;
export const newIntake = (text: string, kind = "", domain = "") => change("/app/data/intake", { text, kind, domain }) as Promise<Intake & { can_draft?: boolean }>;
export const draftBrief = (text: string, kind: string, client: string, answers: IntakeAnswers, domain = "", numbers = "") =>
  change("/app/data/intake/draft", { text, kind, client, answers, domain, numbers }) as Promise<{ brief: string }>;
export type Post = { id: number; network: string; label: string; theme: string; text: string; image_url: string; link: string;
  at: number; status: "draft" | "approved" | "posting" | "posted" | "failed" | "rejected"; approved_by: string; url: string;
  error: string; metrics: Record<string, number>; problems: string[]; ready: string; task_id: number | null; owner: string; goes_as: string };
export const posts = (room: string) => ask<{ can: boolean; posts: Post[] }>(`/app/data/posts?room=${encodeURIComponent(room)}`);
export const postDo = (id: number, what: "approve" | "reject" | "retry" | "edit" | "card",
  body: Partial<Pick<Post, "text" | "at" | "image_url" | "link" | "owner">> & { words?: string; style?: number } = {}) =>
  change(`/app/data/posts/${id}/${what}`, body) as Promise<Post>;
export const postImage = (id: number, file: File) =>
  ask<Post>(`/app/data/posts/${id}/image`, { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-AgentCollab": "app" }, body: file });
export const postsReport = (room: string) => change("/app/data/posts/report", { room }) as Promise<{ posts: Post[]; total: Record<string, Record<string, number>> }>;
export const buildConsult = (id: number) => change(`/app/data/consult/${id}/build`, {}) as Promise<{ plan: number }>;
