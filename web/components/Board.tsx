"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Board as BoardData, type Card } from "@/lib/api";
import Sheet from "@/components/Sheet";
import { useActors, Who } from "@/lib/actors";

const WORD: Record<string, string> = {
  approved: "approved", changes_requested: "changes asked", failed: "failed", blocked: "paused", review: "in review", mr_review: "internal review",
};
const who = (t: Card) => t.claimed_by || (t.assignee && t.assignee !== "any" ? t.assignee : t.requires.join(" ") || "anyone");

function NewTask({ room, agents, onClose, onAdded }: { room: string; agents: string[]; onClose: () => void; onAdded: () => void }) {
  const [title, setTitle] = useState("");
  const [detail, setDetail] = useState("");
  const [assignee, setAssignee] = useState("any");
  const [how, setHow] = useState<"task" | "plan">("task");
  const [requires, setRequires] = useState("");
  const [paths, setPaths] = useState("");
  const [after, setAfter] = useState("");
  const [budget, setBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setNote("");
    try {
      await api.newTask({ room, title: title.trim(), detail, assignee, requires, paths, after, budget: Number(budget) > 0 ? Math.round(Number(budget)) : null, how });
      onAdded();
    } catch (err) { setNote((err as Error).message); } finally { setBusy(false); }
  }

  return (
    <Sheet title={`Add work to ${room}`} onClose={onClose} busy={busy}>
      <form className="stack" onSubmit={add}>
        <label>What needs doing?
          <input value={title} onChange={(e) => setTitle(e.target.value)} required disabled={busy} placeholder="Export orders as CSV" /></label>
        <label>Details <span className="opt">what done looks like</span>
          <textarea rows={4} value={detail} onChange={(e) => setDetail(e.target.value)} disabled={busy} /></label>
        <fieldset>
          <legend>How</legend>
          <label className="pick"><input type="radio" name="how" checked={how === "task"} onChange={() => setHow("task")} disabled={busy} />
            <span>As one task <small>An agent that fits takes it when it is free.</small></span></label>
          <label className="pick"><input type="radio" name="how" checked={how === "plan"} onChange={() => setHow("plan")} disabled={busy} />
            <span>Plan it first <small>An agent that can plan breaks it into tasks. Nothing starts until you approve them.</small></span></label>
        </fieldset>
        <label>{how === "plan" ? "Who plans it" : "Who does it"}
          <select className="wide" value={assignee} onChange={(e) => setAssignee(e.target.value)} disabled={busy}>
            <option value="any">Anyone who fits</option>{agents.map((a) => <option key={a}>{a}</option>)}</select></label>
        {how === "task" && (
          <details className="more">
            <summary>More: what it needs, what it may change, its size</summary>
            <div className="stack">
              <label>Needs <span className="opt">a role or skill, as in role:backend</span>
                <input value={requires} onChange={(e) => setRequires(e.target.value)} disabled={busy} autoCapitalize="none" spellCheck={false} /></label>
              <label>May change <span className="opt">paths, as in src/api/*</span>
                <input value={paths} onChange={(e) => setPaths(e.target.value)} disabled={busy} autoCapitalize="none" spellCheck={false} /></label>
              <div className="two">
                <label>Comes after <span className="opt">task numbers</span>
                  <input value={after} onChange={(e) => setAfter(e.target.value)} disabled={busy} placeholder="#12 #14" inputMode="numeric" /></label>
                <label>Size <span className="opt">changed lines</span>
                  <input type="number" min={1} value={budget} onChange={(e) => setBudget(e.target.value)} disabled={busy} placeholder="120" /></label>
              </div>
            </div>
          </details>
        )}
        {note && <p className="trouble" role="alert">{note}</p>}
        <div className="row end">
          <button type="button" className="plain" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="go" disabled={busy || !title.trim()}>{busy ? "Adding…" : how === "plan" ? "Ask for a plan" : "Add task"}</button>
        </div>
      </form>
    </Sheet>
  );
}

/** The project's tasks by where they are. A card opens its task; dragging one to another column pauses, resumes or
 *  reopens it, or says why it stays. */
export default function Board({ room, tick, picked, onPick }: { room: string; tick: number; picked: number | null; onPick: (id: number) => void }) {
  const cast = useActors();
  const [data, setData] = useState<BoardData | null>(null);
  const [note, setNote] = useState("");
  const [said, setSaid] = useState("");
  const [adding, setAdding] = useState(false);
  const [held, setHeld] = useState<number | null>(null);
  const [over, setOver] = useState("");
  const [whole, setWhole] = useState("");
  const [find, setFind] = useState("");               // the column shown whole

  const load = useCallback(() => (whole ? api.boardWhole(room, whole) : api.board(room)).then((b) => { setData(b); setNote(""); }).catch((e) => setNote(e.message)), [room, whole]);
  useEffect(() => { void load(); }, [load, tick]);

  async function drop(to: string) {
    const id = held;
    setHeld(null); setOver("");
    if (!id) return;
    try { await api.act(id, { action: "move", to }); setSaid(`#${id} moved.`); void load(); }
    catch (e) { setSaid((e as Error).message); }
  }

  /** A To do card dropped on another To do card goes before it: the order agents take them in. */
  async function before(target: number) {
    const id = held;
    setHeld(null); setOver("");
    const todo = data?.columns.find((c) => c.key === "todo")?.tasks.map((t) => t.id) || [];
    if (!id || id === target || !todo.includes(id) || !todo.includes(target)) return false;
    const rest = todo.filter((x) => x !== id);
    rest.splice(rest.indexOf(target), 0, id);
    try { await api.orderTodo(rest); setSaid(`#${id} now comes before #${target}.`); void load(); }
    catch (e) { setSaid((e as Error).message); }
    return true;
  }

  const want = find.trim().toLowerCase();
  const matches = (t: Card) => !want || `#${t.id} ${t.title} ${who(t)} ${t.kind} ${t.status} ${t.pr_number ? `pr #${t.pr_number}` : ""}`.toLowerCase().includes(want);

  if (!data) return <section className="board">{note ? <p className="trouble" role="alert">{note}</p> : <p className="quiet pad">Laying out the board…</p>}</section>;
  return (
    <section className="board" aria-label={`Board of ${room}`}>
      <div className="boardbar">
        <button className="go" onClick={() => setAdding(true)}>Add work</button>
        <label className="sr" htmlFor="findtask">Find a task</label>
        <input id="findtask" className="find" type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find: words, #12, an agent" />
        {said && <p className="said" role="status">{said} <button className="textlink" onClick={() => setSaid("")}>Dismiss</button></p>}
        {note && <p className="trouble" role="alert">{note}</p>}
      </div>
      {!data.any && <p className="quiet pad">No tasks yet. Add work, or ask for a plan: once you approve it, its tasks land in To do.</p>}
      <div className="lanes">
        {data.columns.map((c) => (
          <section key={c.key} className={`lane ${c.key} ${over === c.key ? "over" : ""}`} aria-label={`${c.title}, ${c.total}`}
            onDragOver={(e) => { if (held) { e.preventDefault(); setOver(c.key); } }} onDragLeave={() => setOver((o) => (o === c.key ? "" : o))}
            onDrop={(e) => { e.preventDefault(); void drop(c.key); }}>
            <h2>{c.title} <span>{c.total}</span></h2>
            <ul>
              {c.tasks.filter(matches).map((t) => (
                <li key={t.id}>
                  <button className={`card ${picked === t.id ? "picked" : ""}`} draggable={t.can_move} onClick={() => onPick(t.id)}
                    onDrop={(e) => { if (c.key === "todo" && held && held !== t.id && data.columns[0].tasks.some((x) => x.id === held)) { e.preventDefault(); e.stopPropagation(); void before(t.id); } }}
                    onDragStart={(e) => { setHeld(t.id); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(t.id)); }}
                    onDragEnd={() => { setHeld(null); setOver(""); }}>
                    <span className="cardtop"><span className="no">#{t.id}</span>
                      {t.kind !== "work" && <span className="tagk">{t.kind}</span>}
                      {WORD[t.status] && <span className={`tags ${t.status}`}>{WORD[t.status]}</span>}
                      {t.after.length > 0 && <span className="tagk">after #{t.after.join(", #")}</span>}</span>
                    <span className="cardtitle">{t.title}</span>
                    <span className="cardfoot"><span className="by">{cast.actors[who(t)] ? <Who name={who(t)} /> : who(t)}</span>
                      {t.pr_number && <span>PR #{t.pr_number}</span>}
                      {t.ci_status && <span className={`ci ${t.ci_status}`}>CI {t.ci_status === "success" ? "passed" : t.ci_status === "failure" ? "failed" : t.ci_status}</span>}
                      {t.findings > 0 && <span className="ci failure">{t.findings} finding{t.findings === 1 ? "" : "s"}</span>}
                      <span className="when">{ago(t.updated_at)}</span></span>
                  </button>
                </li>
              ))}
            </ul>
            {c.total > c.tasks.length && <p className="quiet more">and {c.total - c.tasks.length} more. <button className="textlink" onClick={() => setWhole(c.key)}>Show all</button></p>}
            {whole === c.key && c.total > 30 && <p className="quiet more"><button className="textlink" onClick={() => setWhole("")}>Show fewer</button></p>}
            {c.tasks.filter(matches).length === 0 && <p className="quiet empty">{want && c.tasks.length ? "No match here." : "Nothing here."}</p>}
          </section>
        ))}
      </div>
      {adding && <NewTask room={room} agents={data.agents} onClose={() => setAdding(false)} onAdded={() => { setAdding(false); setSaid("Added."); void load(); }} />}
    </section>
  );
}
