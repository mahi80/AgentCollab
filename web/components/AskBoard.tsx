"use client";

import { useState } from "react";
import { askBoard } from "@/lib/api";
import Sheet from "@/components/Sheet";

const TRY = ["What is stuck?", "What waits for me?", "Who is working on what?", "What is left to do?"];

/** A question about the project, answered from its board: what is stuck, who is on what, where a task is.
 *  No model is asked; the answer is worked out from the hub's own record. */
export default function AskBoard({ room, onClose, onPick }: { room: string; onClose: () => void; onPick: (id: number) => void }) {
  const [text, setText] = useState("");
  const [said, setSaid] = useState<{ q: string; a: string }[]>([]);
  const [busy, setBusy] = useState(false);

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    setBusy(true); setText("");
    try { const got = await askBoard(room, q.trim()); setSaid((s) => [...s, { q: q.trim(), a: got.reply }]); }
    catch (e) { setSaid((s) => [...s, { q: q.trim(), a: (e as Error).message }]); } finally { setBusy(false); }
  }
  // a task number in an answer opens that task
  const linked = (a: string) => a.split(/(#\d+)/).map((part, i) => (/^#\d+$/.test(part)
    ? <button key={i} className="textlink" onClick={() => onPick(Number(part.slice(1)))}>{part}</button> : part));

  return (
    <Sheet title={`Ask about ${room}`} onClose={onClose}>
      <div className="askq-sheet">
        {said.length === 0 && <p className="quiet">Answered from the project's board and record, at once.</p>}
        <ol className="qa" aria-live="polite">{said.map((x, i) => (<li key={i}><p className="q">{x.q}</p><p className="a">{linked(x.a)}</p></li>))}</ol>
        <div className="row wrap">{TRY.map((t) => <button key={t} className="plain" disabled={busy} onClick={() => void ask(t)}>{t}</button>)}</div>
        <form className="row" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
          <label className="sr" htmlFor="askq">Your question</label>
          <input id="askq" value={text} onChange={(e) => setText(e.target.value)} placeholder="Or ask about a task, as in #12" disabled={busy} />
          <button className="go" disabled={busy || !text.trim()}>Ask</button>
        </form>
      </div>
    </Sheet>
  );
}
