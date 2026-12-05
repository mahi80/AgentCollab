"use client";

import { useEffect, useRef, useState } from "react";
import { askBoard } from "@/lib/api";

type Mood = { mood: string; line: string; waiting: number; stuck: number };
const TRY = ["What is stuck?", "What waits for me?", "Who is working on what?", "What is left to do?"];
const KEY = "agentcollab.assistant.at";
type At = { x: number; y: number };                 // the bubble's middle, as a share of the window (0 to 1)

/** The assistant's face: a small signal lamp with eyes. Its ring is the colour of the project's state, and its
 *  eyes and mouth say the same thing for whoever does not see colour. */
function Face({ mood }: { mood: string }) {
  const worried = mood === "worried", asks = mood === "waving", rests = mood === "resting";
  return (
    <svg className="face" viewBox="0 0 44 44" aria-hidden="true">
      <line x1="22" y1="3" x2="22" y2="9" className="stem" /><circle cx="22" cy="3.4" r="2.6" className="lampdot" />
      <rect x="5" y="9" width="34" height="30" rx="11" className="head" />
      <rect x="9.5" y="13.5" width="25" height="21" rx="7.5" className="glass" />
      {rests ? (<><path d="M14 23.5 q3 2.6 6 0" className="line" /><path d="M24 23.5 q3 2.6 6 0" className="line" /></>)
        : (<><circle cx="17" cy="22" r="2.7" className="eye" /><circle cx="27" cy="22" r="2.7" className="eye" /></>)}
      {worried && (<><path d="M13 17.2 l6.5 1.8" className="line" /><path d="M31 17.2 l-6.5 1.8" className="line" /></>)}
      {worried ? <path d="M17.5 30.5 q4.5 -3.4 9 0" className="line" />
        : asks ? <circle cx="22" cy="29.6" r="1.9" className="eye" />
          : rests ? <path d="M19 30 h6" className="line" />
            : <path d="M16.5 28.2 q5.5 4.6 11 0" className="line" />}
    </svg>
  );
}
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
  const [at, setAt] = useState<At | null>(null);      // where the person put it; the corner until they do
  const drag = useRef<{ id: number; x: number; y: number; moved: boolean } | null>(null);

  useEffect(() => {                                    // a remembered place is a convenience: without one, the corner
    try {
      const was = JSON.parse(window.localStorage.getItem(KEY) || "null");
      if (was && typeof was.x === "number" && typeof was.y === "number") setAt({ x: Math.min(1, Math.max(0, was.x)), y: Math.min(1, Math.max(0, was.y)) });
    } catch { /* no storage here */ }
  }, []);

  function down(e: React.PointerEvent<HTMLButtonElement>) {
    if (e.button !== 0) return;
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e: React.PointerEvent<HTMLButtonElement>) {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 6) return;      // a press, not a drag, so far
    d.moved = true;
    const pad = 34;
    setAt({ x: Math.min(window.innerWidth - pad, Math.max(pad, e.clientX)) / window.innerWidth,
      y: Math.min(window.innerHeight - pad, Math.max(pad, e.clientY)) / window.innerHeight });
  }
  function up(e: React.PointerEvent<HTMLButtonElement>) {
    const d = drag.current;
    drag.current = null;
    if (!d || d.id !== e.pointerId) return;
    if (!d.moved) { setOpen((o) => !o); return; }
    setAt((now) => { try { if (now) window.localStorage.setItem(KEY, JSON.stringify(now)); } catch { /* not kept */ } return now; });
  }
  function keys(e: React.KeyboardEvent<HTMLButtonElement>) {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen((o) => !o); }
    if (e.key === "Home" && at) { try { window.localStorage.removeItem(KEY); } catch { /* nothing kept */ } setAt(null); }   // back to the corner
  }
  const bubble = useRef<HTMLButtonElement>(null);
  const [where, setWhere] = useState<React.CSSProperties>({});

  useEffect(() => {                                    // the panel opens beside the bubble, wherever that is, inside the window
    if (!open) return;
    const place = () => {
      const r = bubble.current?.getBoundingClientRect();
      if (!r) return;
      const w = Math.min(400, window.innerWidth - 24);
      const x = r.left + r.width / 2 < window.innerWidth / 2 ? r.left : r.right - w;
      const side = { left: Math.max(12, Math.min(x, window.innerWidth - 12 - w)), width: w };
      setWhere(r.top + r.height / 2 < window.innerHeight / 2
        ? { ...side, top: r.bottom + 10, maxHeight: window.innerHeight - r.bottom - 22 }
        : { ...side, bottom: window.innerHeight - r.top + 10, maxHeight: r.top - 22 });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open, at]);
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
    <>
      {open && (
        <section className="talk" role="dialog" aria-label="Ask the assistant" style={where}>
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
      <div className={`assistant ${at ? "placed" : ""}`} style={at ? { left: `${at.x * 100}%`, top: `${at.y * 100}%` } : undefined}>
        <button ref={bubble} className={`bubble ${mood}`} aria-expanded={open} onPointerDown={down} onPointerMove={move} onPointerUp={up}
          onPointerCancel={() => { drag.current = null; }} onKeyDown={keys} title="Drag me anywhere"
          aria-label={open ? "Close the assistant" : `Ask the assistant${count ? `: ${count} to look at` : ""}. Drag to move it.`}>
          <Face mood={mood} />
          <span className="word">{open ? "Close" : "Ask"}</span>
          {!open && count > 0 && <span className="badge" aria-hidden="true">{count}</span>}
        </button>
      </div>
    </>
  );
}
