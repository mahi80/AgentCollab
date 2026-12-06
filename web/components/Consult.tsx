"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { Who } from "@/lib/actors";
import { ago, type Consult as Data } from "@/lib/api";

const STATE: Record<string, [string, string]> = {
  open: ["working", "Waits for the forward deployed engineer"], claimed: ["working", "Being worked out"],
  done: ["idle", "Answered"], blocked: ["failing", "Paused"], failed: ["failing", "Could not be answered"],
};
const STARTERS = [
  "Which architecture should we choose for this, and what does each option cost over three years?",
  "Where is the largest saving in our procurement, and in which order should we go after it?",
  "Which market should we enter first, and what would make that the wrong call?",
];

/** A question worked out the way an independent consultant would: a position, how it was reached, three scenarios. */
export default function Consult({ room, tick, onDoc }: { room: string; tick: number; onDoc: (id: number) => void }) {
  const [d, setD] = useState<Data | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [sim, setSim] = useState(false);
  const [note, setNote] = useState("");
  const load = useCallback(() => { api.consults(room).then(setD).catch((e) => setNote(String(e.message || e))); }, [room]);
  useEffect(() => { load(); }, [load, tick]);
  const send = async () => {
    setBusy(true); setNote("");
    try { await api.askConsult(room, text, sim); setText(""); setSim(false); load(); } catch (e) { setNote(String((e as Error).message || e)); } finally { setBusy(false); }
  };
  const build = async (id: number) => {
    setBusy(true); setNote("");
    try { const got = await api.buildConsult(id); setNote(`Plan #${got.plan} is asked for: the forward deployed engineer writes the design and the plan from this answer.`); load(); }
    catch (e) { setNote(String((e as Error).message || e)); } finally { setBusy(false); }
  };
  return (
    <section className="team"><div className="teamcol">
      <section className="block">
        <h2>Ask for a consulting answer</h2>
        <p className="quiet">For a question that wants working out before you build, or beside it: software or business. The forward deployed engineer answers as an independent consultant would. It takes one position, names the framework it used, sorts the options on a 2x2 grid (priority 1, 2, 3 or discard), tests a product on the golden triangle (price, distribution, value), works with the data it has, and runs the recommendation through three scenarios: the next 12 months, one to three years, eight to ten years. The answer is kept in Documents.</p>
        {d && !d.can ? <p className="quiet">A lead or an admin asks.</p> : (<>
          <label className="sr" htmlFor="consult-q">Your question</label>
          <textarea id="consult-q" rows={4} value={text} disabled={busy} onChange={(e) => setText(e.target.value)} placeholder="What do you want worked out? Say what you already know and what you must decide." />
          <div className="chips starters">{STARTERS.map((s) => <button key={s} type="button" className="chip" disabled={busy} onClick={() => setText(s)}>{s}</button>)}</div>
          <label className="pick"><input type="checkbox" checked={sim} disabled={busy} onChange={(e) => setSim(e.target.checked)} /><span>Simulate the launch first: 12 to 20 buyers, competitors and partners react over four rounds (the announcement, a month, a quarter, a year), and the answer is written from what happened. Separate agents play them when the laptop has a model set for the swarm. A rehearsal by models, not market data.</span></label>
          <div className="row end"><button className="go" disabled={busy || text.trim().length < 12} onClick={() => void send()}>{busy ? "Asking…" : "Ask"}</button></div>
        </>)}
        {note && <p className="trouble" role="alert">{note}</p>}
      </section>
      <section className="block">
        <h2>Questions and answers</h2>
        {!d && <p className="quiet">One moment…</p>}
        {d && d.asked.length === 0 && <p className="quiet">Nothing has been asked yet.</p>}
        <ul className="rows tall">{(d?.asked || []).map((a) => (
          <li key={a.id}>
            <span className={`state ${(STATE[a.status] || ["", ""])[0]}`}>{(STATE[a.status] || ["", a.status])[1]}</span>
            <span className="grow"><b>{a.question.length > 220 ? a.question.slice(0, 218) + "…" : a.question}</b>
              <span className="because">#{a.id}{a.simulate ? ", with a simulation" : ""}, asked by <Who name={a.by} tag /> {ago(a.at)}{a.who && a.status !== "done" ? <> · with <Who name={a.who} /></> : null}</span>
              {a.says && <span className="because">{a.says}</span>}
              {a.led_to && <span className="because">Led to plan #{a.led_to}: the forward deployed engineer designs and plans it; you approve the plan under what waits for you.</span>}</span>
            {a.doc && d?.can && !a.led_to && <button className="go" disabled={busy} onClick={() => void build(a.id)}>Build this</button>}
            {a.sim && <button onClick={() => onDoc(a.sim as number)}>The simulation</button>}
            {a.doc && <button onClick={() => onDoc(a.doc as number)}>Read the answer</button>}
            {a.doc && <button onClick={() => { location.href = `/app/data/doc/${a.doc}/export?as=pptx`; }} title="The answer as a PowerPoint deck for your client">Deck</button>}
            {a.doc && <button onClick={() => { location.href = `/app/data/doc/${a.doc}/export?as=pdf`; }} title="The answer as a PDF">PDF</button>}
          </li>
        ))}</ul>
      </section>
    </div></section>
  );
}
