"use client";

import { useEffect, useRef, useState } from "react";
import { askBoard, watch, type Watch } from "@/lib/api";

const TRY = ["What is stuck?", "What waits for me?", "Who is working on what?", "What is left to do?"];
const KEY = "agentcollab.assistant.at";
type At = { x: number; y: number };                 // the bubble's middle, as a share of the window (0 to 1)

/** The assistant's face: a friendly person, smiling when all is well. Their expression says the project's state
 *  for whoever does not see colour (the ring around them says it too), and stays cheerful: a big smile when things
 *  run, a wave when something waits for you, raised brows and an "oh!" when something is stuck, a calm smile with
 *  closed eyes when nothing is going on. */
export function Face({ mood }: { mood: string }) {
  const worried = mood === "worried", asks = mood === "waving", rests = mood === "resting";
  return (
    <svg className="face" viewBox="0 0 48 48" aria-hidden="true">
      <circle cx="24" cy="24" r="23" className="ring" />
      <path d="M8 44 q16 -14 32 0 v4 h-32 z" className="shirt" />
      <rect x="20.5" y="31" width="7" height="6" rx="2.5" className="skin" />
      <ellipse cx="24" cy="23" rx="11.8" ry="12.6" className="skin" />
      <path d="M12.6 21.5 q-0.6 -11.5 11.4 -12 q12 0.5 11.4 12 q-2.2 -6.6 -7.6 -7.8 q-4.4 3.4 -14.2 7.8 z" className="hair" />
      <ellipse cx="17.6" cy="27.4" rx="2.2" ry="1.4" className="cheek" />
      <ellipse cx="30.4" cy="27.4" rx="2.2" ry="1.4" className="cheek" />
      {rests ? (<><path d="M17 23.4 q2.2 1.8 4.4 0" className="stroke" /><path d="M26.6 23.4 q2.2 1.8 4.4 0" className="stroke" /></>)
        : (<><circle cx="19.2" cy="23" r="1.6" className="ink" /><circle cx="28.8" cy="23" r="1.6" className="ink" />
          <circle cx="19.7" cy="22.5" r=".5" className="glint" /><circle cx="29.3" cy="22.5" r=".5" className="glint" /></>)}
      {worried ? (<><path d="M16.6 17.8 q2.4 -2.2 4.8 -1" className="stroke" /><path d="M31.4 17.8 q-2.4 -2.2 -4.8 -1" className="stroke" /></>)
        : (<><path d="M16.8 19.4 q2.4 -1.6 4.8 -.2" className="stroke" /><path d="M31.2 19.4 q-2.4 -1.6 -4.8 -.2" className="stroke" /></>)}
      {worried ? <ellipse cx="24" cy="29.8" rx="1.9" ry="2.3" className="mouth" />
        : asks ? <path d="M18.8 27.4 q5.2 6.4 10.4 0 z" className="mouth" />
          : rests ? <path d="M21.4 29.4 q2.6 1.6 5.2 0" className="stroke" />
            : <path d="M19.4 28 q4.6 5.2 9.2 0 z" className="mouth" />}
      {asks && <g className="hand"><circle cx="40" cy="31" r="3.6" className="skin" /><path d="M38.6 27.6 v-3 M40.6 27.2 v-3.4 M42.4 28 v-2.6" className="finger" /></g>}
    </svg>
  );
}
const clean = (s: string) => s.replace(/^[^A-Za-z0-9#]+/, "");

/** The assistant in the corner of every page. It says the most important thing about the project (or all of
 *  them) in a line, and answers questions from the hub's own record: no model is asked, so it is at once. */
export default function Assistant({ room, tick, onPick, onNeeds }: {
  room: string; tick: number; onPick: (id: number, room: string) => void; onNeeds: (room: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [m, setM] = useState<Watch | null>(null);
  const known = useRef<Set<string> | null>(null);     // what it has already told the person about
  const [fresh, setFresh] = useState<Watch["items"]>([]);   // what turned up since: said aloud beside the bubble
  const [notify, setNotify] = useState(false);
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

  useEffect(() => { try { setNotify("Notification" in window && Notification.permission === "granted" && window.localStorage.getItem("agentcollab.notify") === "1"); } catch { /* none */ } }, []);
  useEffect(() => { known.current = null; setFresh([]); }, [room]);
  useEffect(() => {                                    // every change on the hub: look again, and speak up about what is new
    let off = false;
    watch(room).then((x) => {
      if (off) return;
      setM(x);
      const was = known.current;
      known.current = new Set(x.items.map((i) => i.id));
      if (!was) return;                                // the first look is the state of things, not news
      const news = x.items.filter((i) => !was.has(i.id));
      if (!news.length) { setFresh((f) => f.filter((i) => known.current!.has(i.id))); return; }
      setFresh(news);
      try {
        if (notify && document.hidden) new Notification(news[0].level === "red" ? "AgentCollab: needs you now" : "AgentCollab: waits for you", { body: news[0].text, tag: news[0].id });
      } catch { /* this browser does not show them */ }
    }).catch(() => undefined);
    return () => { off = true; };
  }, [room, tick, notify]);
  async function wantNotices() {
    try {
      if (notify) { window.localStorage.removeItem("agentcollab.notify"); setNotify(false); return; }
      if (!("Notification" in window)) return;
      const said = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
      if (said === "granted") { window.localStorage.setItem("agentcollab.notify", "1"); setNotify(true); }
    } catch { /* not here */ }
  }
  const go = (i: Watch["items"][number]) => { setOpen(false); setFresh([]); if (i.ask && !i.task) onNeeds(i.room); else if (i.task) onPick(i.task, i.room); else onNeeds(i.room); };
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
    ? <button key={i} className="textlink" onClick={() => { setOpen(false); onPick(Number(part.slice(1)), room); }}>{part}</button> : part));
  const mood = m?.mood || "resting";
  const count = m?.items.length || 0;
  const red = m?.items.some((i) => i.level === "red");

  /** The callout sits beside the bubble, on the side with room for it. */
  function calloutAt(): React.CSSProperties {
    const r = bubble.current?.getBoundingClientRect();
    if (!r) return { right: 16, bottom: 210 };
    const w = Math.min(340, window.innerWidth - 24);
    const left = Math.max(12, Math.min(r.right - w, window.innerWidth - 12 - w));
    return r.top > 150 ? { left, width: w, bottom: window.innerHeight - r.top + 10 } : { left, width: w, top: r.bottom + 10 };
  }

  return (
    <>
      {open && (
        <section className="talk" role="dialog" aria-label="Ask the assistant" style={where}>
          <header><h2>Ask about {room || "your projects"}</h2><button className="close" onClick={() => setOpen(false)}>Close</button></header>
          <ol className="qa" aria-live="polite">
            <li><p className="a">{m ? linked(clean(m.line)) : "One moment…"}</p></li>
            {m && m.items.length > 0 && (
              <li className="attn"><p className="q">Needs you now</p>
                <ul>{m.items.map((i) => (
                  <li key={i.id} className={i.level}><button onClick={() => go(i)}><span className="lamp" aria-hidden="true" />
                    <span>{clean(i.text)}{!room && <span className="quiet"> in {i.room}</span>}</span></button></li>
                ))}</ul></li>
            )}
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
          <p className="quiet small">I watch every change on the hub and say so here when something is stuck or waits for you.{" "}
            {typeof window !== "undefined" && "Notification" in window && <button className="textlink" onClick={() => void wantNotices()}>{notify ? "Stop notifying me on this device" : "Also notify me on this device"}</button>}</p>
        </section>
      )}
      {!open && fresh.length > 0 && (
        <div className={`callout ${fresh[0].level}`} role="alert" style={calloutAt()}>
          <button className="msg" onClick={() => go(fresh[0])}>{clean(fresh[0].text)}{fresh.length > 1 ? ` (and ${fresh.length - 1} more)` : ""}</button>
          <button className="x" onClick={() => setFresh([])} aria-label="Dismiss">×</button>
        </div>
      )}
      <div className={`assistant ${at ? "placed" : ""}`} style={at ? { left: `${at.x * 100}%`, top: `${at.y * 100}%` } : undefined}>
        <button ref={bubble} className={`bubble ${mood} ${red ? "alarm" : ""}`} aria-expanded={open} onPointerDown={down} onPointerMove={move} onPointerUp={up}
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
