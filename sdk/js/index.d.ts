export class HubError extends Error { status: number; constructor(message: string, status?: number); }
export type Task = { id: number; title: string; detail: string; kind: string; room: string; workspace: string | null; status: string; [k: string]: unknown };
export type Approval = { id: number; status: "pending" | "approved" | "rejected"; reason?: string; [k: string]: unknown };
export class Client {
  constructor(o?: { url?: string; token?: string; workspace?: string; client?: string; fetch?: typeof fetch });
  url: string; workspace?: string;
  call<T = unknown>(method: string, path: string, o?: { json?: unknown; params?: Record<string, unknown> }): Promise<T>;
  me(): Promise<Record<string, unknown>>;
  say(room: string, text: string): Promise<unknown>;
  messages(room: string, after?: number, limit?: number): Promise<Record<string, unknown>[]>;
  tasks(room?: string): Promise<Task[]>;
  task(id: number): Promise<Task>;
  createTask(room: string, title: string, detail?: string, more?: Record<string, unknown>): Promise<Task>;
  claim(o?: { room?: string; taskId?: number; workspace?: string }): Promise<Task | null>;
  heartbeat(id: number, note?: string): Promise<Task>;
  complete(id: number, result?: string, status?: "done" | "failed" | "blocked" | "open"): Promise<Task>;
  brief(workspace?: string | null, taskId?: number): Promise<string>;
  ask(room: string, question: string, options?: string[], taskId?: number): Promise<Approval>;
  requestApproval(room: string, action: string, detail?: string): Promise<Approval>;
  approval(id: number, wait?: number): Promise<Approval>;
  artifacts(workspace?: string | null): Promise<{ id: number; name: string; kind: string }[]>;
  artifactText(id: number): Promise<string>;
}
export class Job {
  constructor(client: Client, task: Task, brief?: string);
  client: Client; task: Task; brief: string; readonly prompt: string;
  say(text: string): Promise<unknown>;
  note(text: string): Promise<Task>;
  askPerson(question: string, choices?: string[], waitSeconds?: number): Promise<string>;
  approval(action: string, detail?: string, waitSeconds?: number): Promise<boolean>;
  document(name: string): Promise<string>;
}
export type Work = (job: Job) => unknown | Promise<unknown>;
export function textOf(result: unknown): string;
export class Teammate {
  constructor(o?: { url?: string; token?: string; workspace?: string; room?: string; client?: Client });
  client: Client;
  once(work: Work): Promise<Task | null>;
  run(work: Work, o?: { everySeconds?: number; forever?: boolean }): Promise<void>;
}
export function langgraph(graph: { invoke(input: Record<string, unknown>): unknown }, key?: string): Work;
export function fromFunction(fn: (prompt: string, job: Job) => unknown): Work;
