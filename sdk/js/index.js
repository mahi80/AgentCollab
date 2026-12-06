// AgentCollab for JavaScript and TypeScript: any agent (LangGraph.js, the Vercel AI SDK, Mastra, your own code)
// joins a project. No dependency: it uses the fetch of Node 18+ (and of browsers, Deno and Bun).

export class HubError extends Error {
  constructor(message, status = 0) { super(message); this.name = "HubError"; this.status = status; }
}

export class Client {
  /** @param {{url?: string, token?: string, workspace?: string, client?: string, fetch?: typeof fetch}} o */
  constructor(o = {}) {
    const env = (typeof process !== "undefined" && process.env) || {};
    this.url = (o.url || env.AGENTCOLLAB_URL || "http://127.0.0.1:8765").replace(/\/+$/, "");
    this.token = o.token || env.AGENTCOLLAB_TOKEN || "";
    if (!this.token) throw new HubError("no token: set AGENTCOLLAB_TOKEN or pass token");
    this.workspace = o.workspace || env.AGENTCOLLAB_WORKSPACE || undefined;
    this.client = o.client || "js";
    this.fetch = o.fetch || globalThis.fetch.bind(globalThis);
    this.instance = `js-${Math.random().toString(36).slice(2, 10)}`;
  }

  async call(method, path, { json, params } = {}) {
    const q = params ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, String(v)])) : "";
    const headers = { "X-Agent-Token": this.token, "X-Instance": this.instance, "X-Client": this.client };
    if (this.workspace) headers["X-Workspace"] = this.workspace;
    if (json !== undefined) headers["Content-Type"] = "application/json";
    const r = await this.fetch(this.url + path + q, { method, headers, body: json === undefined ? undefined : JSON.stringify(json) });
    const text = await r.text();
    let body; try { body = text ? JSON.parse(text) : null; } catch { body = text; }
    if (!r.ok) throw new HubError(`${r.status}: ${body && body.detail ? body.detail : text.slice(0, 300)}`, r.status);
    return body;
  }

  me() { return this.call("GET", "/api/me"); }
  say(room, text) { return this.call("POST", `/api/rooms/${encodeURIComponent(room)}/messages`, { json: { text } }); }
  messages(room, after = 0, limit = 50) { return this.call("GET", `/api/rooms/${encodeURIComponent(room)}/messages`, { params: { after, limit } }); }
  tasks(room) { return this.call("GET", "/api/tasks", { params: { room } }); }
  task(id) { return this.call("GET", `/api/tasks/${id}`); }
  createTask(room, title, detail = "", more = {}) { return this.call("POST", `/api/rooms/${encodeURIComponent(room)}/tasks`, { json: { title, detail, ...more } }); }
  claim({ room, taskId, workspace } = {}) { return this.call("POST", "/api/tasks/claim", { json: { room: room ?? null, task_id: taskId ?? null, workspace: workspace ?? this.workspace ?? null } }); }
  heartbeat(id, note) { return this.call("POST", `/api/tasks/${id}/heartbeat`, { json: { note: note ?? null } }); }
  complete(id, result = "", status = "done") { return this.call("POST", `/api/tasks/${id}/complete`, { json: { result, status } }); }
  async brief(workspace, taskId) { return (await this.call("GET", "/api/brief", { params: { workspace, task_id: taskId } })).brief; }
  ask(room, question, options = [], taskId) { return this.call("POST", "/api/questions", { json: { room, question, options, detail: "", task_id: taskId ?? null } }); }
  requestApproval(room, action, detail = "") { return this.call("POST", "/api/approvals", { json: { room, action, detail } }); }
  approval(id, wait = 0) { return this.call("GET", `/api/approvals/${id}`, { params: { wait } }); }
  artifacts(workspace) { return this.call("GET", "/api/artifacts", { params: { workspace } }); }
  async artifactText(id) { return (await this.call("GET", `/api/artifacts/${id}/text`)).text; }
}

/** One task and what its agent can do on the hub while it is on it. */
export class Job {
  constructor(client, task, brief = "") { this.client = client; this.task = task; this.brief = brief; }
  get prompt() {
    return [`Task #${this.task.id}: ${this.task.title}`, this.task.detail || "",
      this.brief ? `What you work from (the project's rules, decisions and design):\n\n${this.brief}` : ""].filter(Boolean).join("\n\n");
  }
  say(text) { return this.client.say(this.task.room, text); }
  note(text) { return this.client.heartbeat(this.task.id, text); }
  async askPerson(question, choices = [], waitSeconds = 3600) {
    const a = await this.client.ask(this.task.room, question, choices, this.task.id);
    return (await this.#wait(a.id, waitSeconds)).reason || "";
  }
  async approval(action, detail = "", waitSeconds = 3600) {
    const a = await this.client.requestApproval(this.task.room, action, detail);
    return (await this.#wait(a.id, waitSeconds)).status === "approved";
  }
  async document(name) {
    const a = (await this.client.artifacts(this.task.workspace)).find((x) => x.name.toLowerCase() === name.toLowerCase());
    return a ? this.client.artifactText(a.id) : "";
  }
  async #wait(id, waitSeconds) {
    const end = Date.now() + waitSeconds * 1000;
    while (Date.now() < end) {
      const a = await this.client.approval(id, Math.min(25, Math.max(1, (end - Date.now()) / 1000)));
      if (a.status !== "pending") return a;
      await this.note("waiting for a person");
    }
    return {};
  }
}

/** What an agent returned, as text: a string, a LangGraph state, a message, an AI SDK result. */
export function textOf(result) {
  if (result == null) return "";
  if (typeof result === "string") return result;
  for (const k of ["text", "content", "output", "finalOutput", "final_output"]) if (typeof result[k] === "string" && result[k]) return result[k];
  if (Array.isArray(result.messages) && result.messages.length) return textOf(result.messages[result.messages.length - 1]);
  return JSON.stringify(result);
}

export class Teammate {
  /** @param {{url?: string, token?: string, workspace?: string, room?: string, client?: Client}} o */
  constructor(o = {}) { this.client = o.client || new Client({ ...o, client: "js-bring" }); this.room = o.room; }

  /** Take the next task, do it with work(job), report it. Resolves to null when there was none. */
  async once(work) {
    const t = await this.client.claim({ room: this.room });
    if (!t) return null;
    let brief = ""; try { brief = await this.client.brief(t.workspace, t.id); } catch { /* none */ }
    try {
      return await this.client.complete(t.id, textOf(await work(new Job(this.client, t, brief))), "done");
    } catch (e) {
      await this.client.complete(t.id, `${e && e.name}: ${e && e.message}\n\n${(e && e.stack || "").slice(-3000)}`, "failed");
      return { ...t, status: "failed" };
    }
  }

  /** Work until stopped: a task when there is one, a look every few seconds when there is not. */
  async run(work, { everySeconds = 10, forever = true } = {}) {
    for (;;) {
      const done = await this.once(work);
      if (done === null && !forever) return;
      if (done === null) await new Promise((r) => setTimeout(r, everySeconds * 1000));
    }
  }
}

/** A compiled LangGraph.js graph: the task goes in as the first user message; the last message is the result. */
export const langgraph = (graph, key = "messages") => (job) => graph.invoke({ [key]: [{ role: "user", content: job.prompt }] });
/** Any async function from the task's text to a result (the Vercel AI SDK's generateText, a service call...). */
export const fromFunction = (fn) => (job) => fn(job.prompt, job);
