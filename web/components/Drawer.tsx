"use client";

import { useCallback, useState } from "react";
import { act, ago, taskDiff, type TaskBrief, type TaskView } from "@/lib/api";
import Changes from "@/components/Changes";
import { Who } from "@/lib/actors";

const done = (t: TaskBrief) => t.status === "done" || t.status === "merged";

// what the hub's record calls a thing, in the words a person would use
const SAID: Record<string, string> = {
  "task.create": "created the task", "task.claim": "took the task", "task.done": "finished it", "task.pause": "paused it",
  "task.resume": "set it going again", "task.reassign": "gave it to somebody else", "pr.opened": "opened the pull request",
  "pr.synced": "updated the pull request with the base branch", "ci.success": "CI passed", "ci.failure": "CI failed",
  "review.approve": "approved the review", "review.changes": "asked for changes", "merge.auto": "started the merge",
  "task.merged": "merged it", "policy.violation": "the hub's policy found something", "permission.asked": "asked for permission",
  "permission.auto": "was allowed by the hub's rules", "started": "started",
};
const plain = (what: string) => SAID[what] || what.replace(/[._]/g, " ");

function Chip({ t, onPick }: { t: TaskBrief; onPick: (id: number) => void }) {
  return (
    <button className={`chip ${done(t) ? "done" : ""}`} onClick={() => onPick(t.id)}>
      {done(t) ? "✓ " : ""}#{t.id} {t.title}
    </button>
  );
}

/** One task: which step it is at, what it waits for, the tasks before and after it, and what happened to it. */
const DO: Record<string, string> = { pause: "Pause", resume: "Resume", pr: "Open its pull request", reopen: "Back to To do", close: "Close, not needed" };

/** What a person can do with the task as it stands. Pausing asks why; the reason goes on the task's record. */
function Actions({ view, onDone }: { view: TaskView; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const [why, setWhy] = useState<string | null>(null);        // open while a pause or a closing is being explained
  const [doing, setDoing] = useState<"pause" | "close">("pause");
  const [to, setTo] = useState("");
  const id = view.task.id;
  if (!view.can.length) return null;

  async function run(action: "pause" | "resume" | "reopen" | "pr" | "assign" | "close", extra: { reason?: string; agent?: string } = {}) {
    setBusy(true); setSaid("");
    try { await act(id, { action, ...extra }); setWhy(null); setTo(""); onDone(); }
    catch (e) { setSaid((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <section className="actions" aria-label="What you can do with this task">
      <div className="row">
        {view.can.filter((a) => a !== "assign").map((a) => (
          <button key={a} disabled={busy} className={a === "pr" || a === "resume" ? "yes" : ""}
            onClick={() => (a === "pause" || a === "close" ? (setDoing(a), setWhy("")) : void run(a as "resume" | "reopen" | "pr"))}>{DO[a]}</button>
        ))}
      </div>
      {why !== null && (
        <form className="whyform" onSubmit={(e) => { e.preventDefault(); void run(doing, { reason: why }); }}>
          <label htmlFor={`why-pause-${id}`}>{doing === "pause" ? "Why pause it?" : "Why is it not needed?"}</label>
          <input id={`why-pause-${id}`} value={why} onChange={(e) => setWhy(e.target.value)} autoFocus placeholder={doing === "pause" ? "The agent reads this when it is resumed" : "Kept on the task's record"} />
          <div className="row"><button className="yes" disabled={busy}>{doing === "pause" ? "Pause" : "Close the task"}</button><button type="button" onClick={() => setWhy(null)} disabled={busy}>Cancel</button></div>
        </form>
      )}
      {view.can.includes("assign") && view.agents.length > 0 && (
        <div className="give">
          <label htmlFor={`give-${id}`}>Give it to</label>
          <select id={`give-${id}`} value={to} onChange={(e) => setTo(e.target.value)} disabled={busy}>
            <option value="">Pick an agent</option>{view.agents.filter((a) => a !== view.task.claimed_by).map((a) => <option key={a}>{a}</option>)}</select>
          <button disabled={busy || !to} onClick={() => void run("assign", { agent: to })}>Give</button>
        </div>
      )}
      {said && <p className="trouble" role="alert">{said}</p>}
    </section>
  );
}

export default function Drawer({ view, room, onPick, onClose, onChanged }: {
  view: TaskView | null; room: string; onPick: (id: number) => void; onClose: () => void; onChanged: () => void;
}) {
  const [diff, setDiff] = useState(false);
  const id = view?.task.id || 0;
  const loadDiff = useCallback(() => taskDiff(id), [id]);
  if (!view) return <aside className="drawer" aria-busy="true"><p className="quiet">Opening the task…</p></aside>;
  const t = view.task;
  const at = view.steps.find((s) => s.at === "on");
  const who = t.claimed_by || (t.assignee && t.assignee !== "any" ? t.assignee : "");
  const where = at ? (at.stuck ? `Stuck at the step ${at.name}` : `At the step ${at.name}`) : "Finished";
  return (
    <aside className="drawer" aria-label={`Task ${t.id}`}>
      <header>
        <p className="quiet">Task #{t.id}</p>
        <h2>{t.title}</h2>
        <button className="close" onClick={onClose} aria-label="Close this task">Close</button>
      </header>

      <ol className="track" aria-label="The steps of this task">
        {view.steps.map((s) => (
          <li key={s.name} className={`${s.at} ${s.stuck ? "stuck" : ""}`} aria-current={s.at === "on" ? "step" : undefined}>
            <span className="stop" aria-hidden="true" />{s.name}
          </li>
        ))}
      </ol>

      <p className="where"><b>{where}</b>{who ? ` with ${who}` : ""}. Last change {ago(t.updated_at)}.</p>
      {(view.stalled || view.waits) && <p className="waits">It waits for: {view.stalled || view.waits}</p>}
      {view.task.violations.length > 0 && (
        <ul className="findings">{view.task.violations.map((v, i) => <li key={i} className={v.severity}>{v.detail}</li>)}</ul>
      )}

      <Actions view={view} onDone={onChanged} />

      <div className="links">
        {(t.branch || t.pr_number) && <button className="textlink" onClick={() => setDiff(true)}>View its changes</button>}
        {t.pr_url && <a href={t.pr_url} target="_blank" rel="noopener">Pull request #{t.pr_number} on GitHub</a>}
        <a href={`/?view=classic&room=${encodeURIComponent(room)}&tab=tasks`}>Open in the classic view</a>
      </div>

      {view.after.length > 0 && (<section><h3>Comes after</h3><div className="chips">{view.after.map((x) => <Chip key={x.id} t={x} onPick={onPick} />)}</div></section>)}
      {view.then.length > 0 && (<section><h3>Then comes</h3><div className="chips">{view.then.map((x) => <Chip key={x.id} t={x} onPick={onPick} />)}</div></section>)}

      {view.side.length > 0 && (
        <section><h3>Reviews and fixes on it</h3>
          <ul className="side">{view.side.map((x) => (
            <li key={x.id}><b>{x.kind}</b> #{x.id}, {x.status}{x.claimed_by ? `, ${x.claimed_by}` : ""}</li>
          ))}</ul>
        </section>
      )}

      <section>
        <h3>What it has taken</h3>
        <p className="cost">{view.history.runs} agent run{view.history.runs === 1 ? "" : "s"}
          {view.history.failed ? ` (${view.history.failed} failed)` : ""}, {view.history.tokens.toLocaleString()} tokens,
          {" "}{view.history.reviews} review{view.history.reviews === 1 ? "" : "s"}, {view.history.fixes} fix{view.history.fixes === 1 ? "" : "es"}.</p>
        {Object.keys(view.history.agents).length > 0 && (
          <table><thead><tr><th>Who</th><th>Runs</th><th>Failed</th><th>Tokens</th></tr></thead>
            <tbody>{Object.entries(view.history.agents).map(([name, a]) => (
              <tr key={name}><td>{name}</td><td>{a.runs}</td><td>{a.failed}</td><td>{a.tokens.toLocaleString()}</td></tr>
            ))}</tbody></table>
        )}
      </section>

      <section>
        <h3>What happened</h3>
        {view.events.length === 0 && <p className="quiet">Nothing is on record yet.</p>}
        <ol className="happened">{[...view.events].reverse().map((e, i) => (
          <li key={i}><span className="when">{ago(e.at)}</span> <Who name={e.who} /> {plain(e.what)}{e.of ? ` (${e.of})` : ""}
            {e.detail && <span className="detail">{e.detail}</span>}</li>
        ))}</ol>
      </section>

      {t.detail && <section><h3>What was asked</h3><p className="asked">{t.detail}</p></section>}
      {diff && <Changes title={`#${t.id} ${t.title}: its changes`} load={loadDiff} onClose={() => setDiff(false)} />}
    </aside>
  );
}
