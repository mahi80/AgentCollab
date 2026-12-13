"use client";

import { useEffect, useRef, useState } from "react";
import { coachHello, coachSay, watch, type CoachSays, type Watch } from "@/lib/api";
import Face from "@/components/Face";

export { Face };

const TRY = ["What should I do next?", "Connect Jira", "What is stuck?", "About me"];
type Line = { from: "coach" | "me"; text: string };
const KEY = "agentcollab.assistant.at";
type At = { x: number; y: number };                 // the bubble's middle, as a share of the window (0 to 1)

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
  const [chat, setChat] = useState<Line[]>([]);
  const [last, setLast] = useState<CoachSays | null>(null);       // what the coach said last: its chips, its field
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
  const [big, setBig] = useState(false);              // the panel made large: a long answer, a plan, a table

  useEffect(() => {                                    // the panel opens beside the bubble, wherever that is, inside the window
    if (!open) return;
    const place = () => {
      const r = bubble.current?.getBoundingClientRect();
      if (!r) return;
      if (big) {                                       // large: the middle of the window, most of it
        const w = Math.min(820, window.innerWidth - 24), h = Math.min(window.innerHeight - 48, 900);
        setWhere({ left: (window.innerWidth - w) / 2, width: w, top: (window.innerHeight - h) / 2, height: h, maxHeight: h });
        return;
      }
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
  }, [open, at, big]);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {                                    // the coach opens the conversation once, when first opened
    if (!open || last) return;
    coachHello().then((x) => { setLast(x); setChat([{ from: "coach", text: x.say }]); }).catch(() => undefined);
  }, [open, last]);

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

  useEffect(() => { if (open) box.current?.focus(); }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [chat, busy]);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [open]);

  function act(what: string) {                          // a step the app does itself rather than the coach
    if (what === "posts" || what === "needs") { setOpen(false); onNeeds(room); return true; }
    if (what.startsWith("room:")) { setOpen(false); onNeeds(what.slice(5)); return true; }
    if (what === "usage") {                              // on the platform: its usage page, on the platform's address
      const [slug, ...rest] = window.location.hostname.split(".");
      if (rest.length > 1) { window.open(`https://app.${rest.join(".")}/usage/${slug}`, "_blank", "noopener"); return true; }
    }
    return false;
  }
  async function ask(q: string, shown?: string) {
    if (!q.trim() || busy) return;
    if (act(q.trim())) return;
    const secret = !!last?.secret && !shown;
    setBusy(true); setText("");
    setChat((c) => [...c, { from: "me", text: shown || (secret ? "•".repeat(Math.min(12, q.length)) : q.trim()) }]);
    try {
      const got = await coachSay(q.trim(), room);
      setLast(got);
      if (got.say) setChat((c) => [...c, { from: "coach", text: clean(got.say) }]);
      if (got.action) act(got.action);
    } catch (e) { setChat((c) => [...c, { from: "coach", text: (e as Error).message }]); } finally { setBusy(false); }
  }
  // a task number in an answer opens that task
  // the coach writes a little Markdown: **bold**, *emphasis*, list markers; a task number opens that task
  const linked = (a: string) => a.replace(/^\s*[-*] /gm, "• ").replace(/^#{1,6} /gm, "")
    .split(/(#\d+|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/).map((part, i) => (/^#\d+$/.test(part)
      ? <button key={i} className="textlink" onClick={() => { setOpen(false); onPick(Number(part.slice(1)), room); }}>{part}</button>
      : /^\*\*[^*]+\*\*$/.test(part) ? <b key={i}>{part.slice(2, -2)}</b>
        : /^\*[^*]+\*$/.test(part) ? <em key={i}>{part.slice(1, -1)}</em> : part));
  const mood = m?.mood || "resting";
  const coachKey = last?.coach || "maya";
  const who = coachKey === "arjun" ? "Arjun" : "Maya";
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
        <section className={`talk coach ${big ? "big" : ""}`} role="dialog" aria-label={`Your coach ${who}`} style={where}>
          <header>
            <span className="who"><Face mood={mood} who={coachKey} /><span><b>{who}</b><small>your coach</small></span></span>
            <button className="plain" disabled={busy} onClick={() => void ask(`switch to ${coachKey === "arjun" ? "maya" : "arjun"}`, `Switch to ${coachKey === "arjun" ? "Maya" : "Arjun"}`)}>Switch to {coachKey === "arjun" ? "Maya" : "Arjun"}</button>
            <button className="plain size" onClick={() => setBig(!big)} aria-pressed={big}
              aria-label={big ? "Make it smaller" : "Make it larger"} title={big ? "Make it smaller" : "Make it larger"}>
              <span aria-hidden="true">{big ? "⤡" : "⤢"}</span></button>
            <button className="close" onClick={() => setOpen(false)} aria-label="Close">×</button>
          </header>
          <ol className="qa" aria-live="polite">
            {chat.length === 0 && <li className="from-coach"><p className="a">{m ? linked(clean(m.line)) : "One moment…"}</p></li>}
            {chat.map((x, i) => (<li key={i} className={`from-${x.from}`}><p className={x.from === "me" ? "q" : "a"}>{x.from === "me" ? x.text : linked(x.text)}</p></li>))}
            {busy && <li className="from-coach"><p className="a quiet typing" aria-label="Typing">•••</p></li>}
            {!busy && last && last.steps.length > 0 && !last.field && (
              <li className="steps">{last.steps.map((st) => (
                <button key={st.do} className="step" onClick={() => void ask(st.do, st.label)}><span>{st.say}</span><b>{st.label}</b></button>
              ))}</li>
            )}
            {m && m.items.length > 0 && (
              <li className="attn"><p className="q">Needs you now</p>
                <ul>{m.items.map((i) => (
                  <li key={i.id} className={i.level}><button onClick={() => go(i)}><span className="lamp" aria-hidden="true" />
                    <span>{clean(i.text)}{!room && <span className="quiet"> in {i.room}</span>}</span></button></li>
                ))}</ul></li>
            )}
            <li ref={end} aria-hidden="true" />
          </ol>
          <div className="tries">{(last?.chips?.length ? last.chips : TRY).map((t) => <button key={t} disabled={busy} onClick={() => void ask(t, t)}>{t}</button>)}</div>
          <form onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
            <label className="sr" htmlFor="askq">{last?.secret ? "The secret asked for" : "Say something to your coach"}</label>
            <input id="askq" ref={box} value={text} onChange={(e) => setText(e.target.value)} disabled={busy}
              type={last?.secret ? "password" : "text"} autoComplete={last?.secret ? "new-password" : "off"}
              placeholder={last?.secret ? "Paste it here: kept encrypted, never shown" : last?.field ? "Type it here" : "Ask, or say what you want done"} />
            <button className="go" disabled={busy || !text.trim()}>Send</button>
          </form>
          <p className="quiet small">I know your projects and what you asked before, and I watch every change on the hub.{" "}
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
          aria-label={open ? "Close your coach" : `Talk to ${who}, your coach${count ? `: ${count} to look at` : ""}. Drag to move it.`}>
          <Face mood={mood} who={coachKey} />
          <span className="word">{open ? "Close" : who}</span>
          {!open && count > 0 && <span className="badge" aria-hidden="true">{count}</span>}
        </button>
      </div>
    </>
  );
}
