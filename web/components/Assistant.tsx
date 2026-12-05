"use client";

import { useEffect, useRef, useState } from "react";
import { askBoard } from "@/lib/api";

type Mood = { mood: string; line: string; waiting: number; stuck: number };
const TRY = ["What is stuck?", "What waits for me?", "Who is working on what?", "What is left to do?"];
const FACE: Record<string, string> = { worried: "!", waving: "?", cheering: "✓", happy: "✓", resting: "…" };
const clean = (s: string) => s.replace(/^[^A-Za-z0-9#]+/, "");

/** The assistant in the corner of every page. It says the most important thing about the project (or all of
 *  them) in a line, and answers questions from the hub's own record: no model is asked, so it is at once. */
export default function Assistant({ room, tick, onPick }: { room: string; tick: number; onPick: (id: number) => void }) {
  const [open, setOpen] = useState(false);
  const [m, setM] = useState<Mood | null>(null);
  const [text, setText] = useState("");
  const [said, setSaid] = useState<{ q: string; a: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLLIElement>(null);
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch(`/ui/q?room=${encodeURIComponent(room)}`, { credentials: "same-origin", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null)).then((x) => { if (x) setM(x); }).catch(() => undefined);
  }, [room, tick]);
  useEffect(() => { setSaid([]); }, [room]);
  useEffect(() => { if (open) box.current?.focus(); }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [said, busy]);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [open]);

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    setBusy(true); setText("");
    try { const got = await askBoard(room, q.trim()); setSaid((s) => [...s, { q: q.trim(), a: clean(got.reply) }]); }
    catch (e) { setSaid((s) => [...s, { q: q.trim(), a: (e as Error).message }]); } finally { setBusy(false); }
  }
  // a task number in an answer opens that task
  const linked = (a: string) => a.split(/(#\d+)/).map((part, i) => (/^#\d+$/.test(part)
    ? <button key={i} className="textlink" onClick={() => { setOpen(false); onPick(Number(part.slice(1))); }}>{part}</button> : part));
  const mood = m?.mood || "resting";
  const count = (m?.waiting || 0) + (m?.stuck || 0);

  return (
    <div className={`assistant ${open ? "open" : ""}`}>
      {open && (
        <section className="talk" role="dialog" aria-label="Ask the assistant">
          <header><h2>Ask about {room || "your projects"}</h2><button className="close" onClick={() => setOpen(false)}>Close</button></header>
          <ol className="qa" aria-live="polite">
            <li><p className="a">{m ? linked(clean(m.line)) : "One moment…"}</p></li>
            {said.map((x, i) => (<li key={i}><p className="q">{x.q}</p><p className="a">{linked(x.a)}</p></li>))}
            {busy && <li><p className="a quiet">Looking…</p></li>}
            <li ref={end} aria-hidden="true" />
          </ol>
          <div className="tries">{TRY.map((t) => <button key={t} disabled={busy} onClick={() => void ask(t)}>{t}</button>)}</div>
          <form onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
            <label className="sr" htmlFor="askq">Your question</label>
            <input id="askq" ref={box} value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask, or a task as in #12" disabled={busy} />
            <button className="go" disabled={busy || !text.trim()}>Ask</button>
          </form>
          <p className="quiet small">Answered from the hub's own record, with no model. For the agents themselves, write in Chat.</p>
        </section>
      )}
      <button className={`bubble ${mood}`} onClick={() => setOpen(!open)} aria-expanded={open}
        aria-label={open ? "Close the assistant" : `Ask the assistant${count ? `: ${count} to look at` : ""}`}>
        <span className="face" aria-hidden="true">{FACE[mood] || "?"}</span>
        <span className="word">{open ? "Close" : "Ask"}</span>
        {!open && count > 0 && <span className="badge" aria-hidden="true">{count}</span>}
      </button>
    </div>
  );
}
