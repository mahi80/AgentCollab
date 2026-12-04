"use client";

import { ago, type TaskBrief, type TaskView } from "@/lib/api";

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
export default function Drawer({ view, room, onPick, onClose }: {
  view: TaskView | null; room: string; onPick: (id: number) => void; onClose: () => void;
}) {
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

      <div className="links">
        {t.pr_url && <a href={t.pr_url} target="_blank" rel="noopener">Pull request #{t.pr_number} on GitHub</a>}
        <a href={`/?room=${encodeURIComponent(room)}&tab=tasks`}>Open in the classic view</a>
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
          <li key={i}><span className="when">{ago(e.at)}</span> <b>{e.who}</b> {plain(e.what)}{e.of ? ` (${e.of})` : ""}
            {e.detail && <span className="detail">{e.detail}</span>}</li>
        ))}</ol>
      </section>

      {t.detail && <section><h3>What was asked</h3><p className="asked">{t.detail}</p></section>}
    </aside>
  );
}
