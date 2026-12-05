"use client";

import { useState } from "react";
import { ago, decide, type Answer, type Ask } from "@/lib/api";

const DOC: Record<string, string> = { architecture: "Architecture", tech_stack: "Tech stack", lld: "Low-level design" };

/** What waits for this person, each answered where it is: a question by one of its choices or a line, a permission
 *  once or always, a plan after a look at its tasks, anything else with Approve or Reject. */
export default function Needs({ asks, room, onDone, onPick }: { asks: Ask[]; room: string; onDone: () => void; onPick: (id: number) => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [why, setWhy] = useState<Record<number, string>>({});
  const [said, setSaid] = useState<string>("");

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
            <p className="quiet"><span className="askkind">{a.word}</span> {a.who} asks, {ago(a.at)}{a.task ? <> · <button className="textlink" onClick={() => onPick(a.task!)}>task #{a.task}</button></> : null}</p>
            <p className="what">{a.what}</p>
            {a.why && <p className="why">{a.why}</p>}
            {a.more && <details><summary>The whole request</summary><pre>{a.more}</pre></details>}

            {a.plan && (a.plan.tasks.length > 0 || a.plan.summary) && (
              <details className="planlook" open={a.plan.tasks.length <= 8}>
                <summary>{a.plan.tasks.length ? `The plan: ${a.plan.tasks.length} task${a.plan.tasks.length === 1 ? "" : "s"}` : "What it says"}</summary>
                {a.plan.summary && <p>{a.plan.summary}</p>}
                {a.plan.design.length > 0 && <p className="quiet">Comes with the design: {a.plan.design.map((k) => DOC[k] || k).join(", ")}.</p>}
                <ol>{a.plan.tasks.map((t, i) => <li key={i}>{t.title} <span className="quiet">{t.who}{t.size ? `, about ${t.size} lines` : ""}</span></li>)}</ol>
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
                <button className="yes" disabled={off} onClick={() => answer(a, { approve: true }, "Approved")}>Approve</button>
                <button className="no" disabled={off} onClick={() => answer(a, { approve: false }, "Rejected")}>Reject</button>
                {(a.kind === "plan" || a.kind === "change" || a.kind === "design") && (
                  <a className="textlink" href={`/?room=${encodeURIComponent(room || a.room)}&tab=work`}>Edit or read it whole in the classic view</a>
                )}
              </div>
            </>)}
          </article>
        );
      })}
    </div>
  );
}
