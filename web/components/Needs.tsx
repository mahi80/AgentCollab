"use client";

import { useState } from "react";
import { ago, decide, type Ask } from "@/lib/api";

/** What waits for this person, with the answer one press away. */
export default function Needs({ asks, onDone, onPick }: { asks: Ask[]; onDone: () => void; onPick: (id: number) => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [why, setWhy] = useState<Record<number, string>>({});
  const [said, setSaid] = useState<string>("");

  async function answer(a: Ask, yes: boolean) {
    setBusy(a.id); setSaid("");
    try {
      await decide(a.id, yes, why[a.id] || "");
      setSaid(yes ? `Approved #${a.id}` : `Rejected #${a.id}`);
      onDone();
    } catch (e) {
      setSaid(`#${a.id} was not answered: ${(e as Error).message}`);
    } finally { setBusy(null); }
  }

  if (asks.length === 0) return <div className="needs empty"><p>Nothing waits for you.</p>{said && <p role="status" className="quiet">{said}</p>}</div>;
  return (
    <div className="needs" aria-label="What waits for you">
      {said && <p role="status" className="quiet">{said}</p>}
      {asks.map((a) => (
        <article key={a.id} className="ask">
          <p className="quiet">{a.who} asks, {ago(a.at)}{a.task ? <> · <button className="textlink" onClick={() => onPick(a.task!)}>task #{a.task}</button></> : null}</p>
          <p className="what">{a.what}</p>
          {a.why && <p className="why">{a.why}</p>}
          {a.more && <details><summary>The whole request</summary><pre>{a.more}</pre></details>}
          <label className="sr" htmlFor={`why-${a.id}`}>A note with your answer (needed to reject)</label>
          <input id={`why-${a.id}`} placeholder="A note with your answer" value={why[a.id] || ""}
            onChange={(e) => setWhy({ ...why, [a.id]: e.target.value })} />
          <div className="row">
            <button className="yes" disabled={busy === a.id} onClick={() => answer(a, true)}>Approve</button>
            <button className="no" disabled={busy === a.id} onClick={() => answer(a, false)}>Reject</button>
          </div>
        </article>
      ))}
    </div>
  );
}
