"use client";

import { useState } from "react";
import { Who } from "@/lib/actors";
import { ago, decide, type Answer, type Ask } from "@/lib/api";

const DOC: Record<string, string> = { architecture: "Architecture", stack: "Tech stack", detail: "Low-level design", delivery: "Delivery plan",
  cloud: "Cloud and deployment", security: "Security design", api: "API contracts" };

/** What waits for this person, each answered where it is: a question by one of its choices or a line, a permission
 *  once or always, a plan after a look at its tasks, anything else with Approve or Reject. */
export default function Needs({ asks, room, onDone, onPick, onDoc, everywhere }: { asks: Ask[]; room: string; onDone: () => void; onPick: (id: number, room: string) => void; onDoc: (id: number, room: string) => void; everywhere?: boolean }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [why, setWhy] = useState<Record<number, string>>({});
  const [said, setSaid] = useState<string>("");
  const [edit, setEdit] = useState<Record<number, Record<string, unknown>[]>>({});   // a plan's tasks as the person changed them

  async function answer(a: Ask, body: Answer, done: string) {
    setBusy(a.id); setSaid("");
    try {
      await decide(a.id, { reason: why[a.id] || "", ...body });
      setSaid(`${done} #${a.id}`);
      onDone();
    } catch (e) {
      setSaid(`#${a.id} was not answered: ${(e as Error).message}`);
    } finally { setBusy(null); }
  }

  if (asks.length === 0) return <div className="needs empty"><p>Nothing waits for you.</p>{said && <p role="status" className="quiet">{said}</p>}</div>;
  return (
    <div className="needs" aria-label="What waits for you">
      {said && <p role="status" className="quiet">{said}</p>}
      {asks.map((a) => {
        const off = busy === a.id;
        const note = (label: string, hint: string) => (<>
          <label className="sr" htmlFor={`why-${a.id}`}>{label}</label>
          <input id={`why-${a.id}`} placeholder={hint} value={why[a.id] || ""} onChange={(e) => setWhy({ ...why, [a.id]: e.target.value })} />
        </>);
        return (
          <article key={a.id} className={`ask ${a.kind}`}>
            <p className="quiet"><span className="askkind">{a.word}</span> <Who name={a.who} tag /> asks{everywhere ? ` in ${a.room}` : ""}, {ago(a.at)}{a.task ? <> · <button className="textlink" onClick={() => onPick(a.task!, a.room)}>task #{a.task}</button></> : null}</p>
            <p className="what">{a.says && a.says !== a.what ? a.says : a.what}</p>
            {a.says && a.says !== a.what && <details className="exact"><summary>The exact command</summary><pre>{a.what}</pre></details>}
            {a.why && <p className="why">{a.why}</p>}
            {a.more && <details><summary>The whole request</summary><pre>{a.more}</pre></details>}

            {a.plan && (a.plan.tasks.length > 0 || a.plan.summary) && (
              <details className="planlook" open={a.plan.tasks.length <= 8 || !!edit[a.id]}>
                <summary>{a.plan.tasks.length ? `The plan: ${(edit[a.id] || a.plan.tasks).length} task${(edit[a.id] || a.plan.tasks).length === 1 ? "" : "s"}` : "What it says"}</summary>
                {a.plan.summary && <p>{a.plan.summary}</p>}
                {a.plan.docs.length > 0 && <p className="quiet">Comes with the design:{" "}
                  {a.plan.docs.map((d, i) => <span key={d.id}>{i ? ", " : ""}<button className="textlink" onClick={() => onDoc(d.id, a.room)}>{DOC[d.key] || d.key}</button></span>)}. Read them under Documents, then come back.</p>}
                {edit[a.id] ? (
                  <ol className="planedit">{edit[a.id].map((t, i) => {
                    const set = (part: Record<string, unknown>) => setEdit({ ...edit, [a.id]: edit[a.id].map((x, j) => (j === i ? { ...x, ...part } : x)) });
                    return (
                      <li key={i}>
                        <label className="sr" htmlFor={`pt-${a.id}-${i}`}>Task {i + 1}</label>
                        <input id={`pt-${a.id}-${i}`} value={String(t.title || "")} onChange={(e) => set({ title: e.target.value })} />
                        <label className="sr" htmlFor={`ps-${a.id}-${i}`}>Size of task {i + 1} in changed lines</label>
                        <input id={`ps-${a.id}-${i}`} className="size" type="number" min={1} placeholder="lines" value={typeof t.budget === "number" ? t.budget : ""}
                          onChange={(e) => set({ budget: Number(e.target.value) > 0 ? Math.round(Number(e.target.value)) : null })} />
                        <button type="button" className="textlink" disabled={edit[a.id].length < 2} onClick={() => setEdit({ ...edit, [a.id]: edit[a.id].filter((_, j) => j !== i) })}>Remove</button>
                      </li>
                    );
                  })}</ol>
                ) : <ol>{a.plan.tasks.map((t, i) => <li key={i}>{t.title} <span className="quiet">{t.who}{t.size ? `, about ${t.size} lines` : ""}</span></li>)}</ol>}
                {a.plan.raw && a.plan.raw.length > 0 && (edit[a.id]
                  ? <button type="button" className="textlink" onClick={() => { const rest = { ...edit }; delete rest[a.id]; setEdit(rest); }}>Discard my changes to the tasks</button>
                  : <button type="button" className="textlink" onClick={() => setEdit({ ...edit, [a.id]: a.plan!.raw!.map((x) => ({ ...x })) })}>Change the tasks before approving</button>)}
              </details>
            )}

            {a.change && (
              <details className="planlook" open>
                <summary>What it changes: {a.change.rows.length} change{a.change.rows.length === 1 ? "" : "s"}{a.change.red ? `, ${a.change.red} to look at closely` : ""}</summary>
                {a.change.summary && <p>{a.change.summary}</p>}
                {a.change.risks.length > 0 && <ul className="risks">{a.change.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>}
                <ul className="changerows">{a.change.rows.map((r, i) => (
                  <li key={i} className={r.worst}>
                    <span className="askkind">{r.op}</span> <b>{r.title}</b>{r.task ? <> <button className="textlink" onClick={() => onPick(r.task!, a.room)}>#{r.task}</button></> : null}
                    {r.checks.map((c, j) => <span key={j} className={`because ${c.level}`}>{c.text}</span>)}
                  </li>
                ))}</ul>
                {a.change.set_aside.length > 0 && <p className="quiet">Set aside, not planned: {a.change.set_aside.join("; ")}.</p>}
              </details>
            )}

            {a.kind === "question" ? (<>
              {a.choices && a.choices.length > 0 && (
                <div className="row wrap">{a.choices.map((c) => <button key={c} className="choice" disabled={off} onClick={() => answer(a, { answer: c }, "Answered")}>{c}</button>)}</div>
              )}
              <form className="row" onSubmit={(e) => { e.preventDefault(); void answer(a, { answer: why[a.id] || "" }, "Answered"); }}>
                {note("Your answer", a.choices?.length ? "Or type an answer" : "Your answer")}
                <button className="yes" disabled={off || !(why[a.id] || "").trim()}>Send</button>
              </form>
            </>) : a.kind === "permission" ? (<>
              {note("A note for the agent (what to do instead, if you deny)", "A note for the agent, if you deny")}
              <div className="row wrap">
                <button className="yes" disabled={off} onClick={() => answer(a, { decision: "allow_once" }, "Allowed")}>Allow once</button>
                <button className="no" disabled={off} onClick={() => answer(a, { decision: "allow_always" }, "Always allowed")}>Allow always</button>
                <button className="no deny" disabled={off} onClick={() => answer(a, { decision: "deny_once" }, "Denied")}>Deny</button>
                <button className="no deny" disabled={off} onClick={() => answer(a, { decision: "deny_always" }, "Always denied")}>Deny always</button>
              </div>
              {a.reach && <p className="quiet reach">Always covers every <code>{a.reach}</code> by {a.who} in {a.room}.</p>}
            </>) : (<>
              {note("A note with your answer", "A note with your answer")}
              <div className="row wrap">
                <button className="yes" disabled={off} onClick={() => answer(a, edit[a.id] ? { approve: true, plan: edit[a.id] } : { approve: true }, edit[a.id] ? "Approved with your changes" : "Approved")}>{edit[a.id] ? "Approve with my changes" : "Approve"}</button>
                <button className="no" disabled={off} onClick={() => answer(a, { approve: false }, "Rejected")}>Reject</button>
              </div>
            </>)}
          </article>
        );
      })}
    </div>
  );
}
