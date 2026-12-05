"use client";

import { useActors, Who, WhoIsWho } from "@/lib/actors";
import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Message } from "@/lib/api";

/** The project's room: what the agents, the hub and the people say, and a line to write in. */
export default function Chat({ room, tick }: { room: string; tick: number }) {
  const cast = useActors();
  const [rows, setRows] = useState<Message[] | null>(null);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const last = useRef(0);
  const stick = useRef(true);

  useEffect(() => { setRows(null); last.current = 0; stick.current = true; }, [room]);

  useEffect(() => {
    let off = false;
    (async () => {
      try {
        const got = await api.chat(room, last.current);
        if (off || got.room !== room) return;
        if (got.messages.length) last.current = got.messages[got.messages.length - 1].id;
        setRows((have) => (have && got.messages.length ? [...have, ...got.messages] : have || got.messages));
      } catch (e) { setNote((e as Error).message); }
    })();
    return () => { off = true; };
  }, [room, tick]);

  useEffect(() => { if (stick.current) end.current?.scrollIntoView({ block: "end" }); }, [rows]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true); setNote("");
    try { await api.say(room, text); setText(""); stick.current = true; }
    catch (err) { setNote(`Not sent: ${(err as Error).message}`); }
    finally { setBusy(false); }
  }

  return (
    <section className="chat" aria-label={`Conversation in ${room}`}>
      <WhoIsWho />
      <div className="said" onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
        {rows === null && <p className="quiet pad">Fetching the conversation…</p>}
        {rows && rows.length === 0 && <p className="quiet pad">Nobody has said anything here yet. Write to the agents below; put @ before a name to address one.</p>}
        {rows && rows.map((m) => (
          <article key={m.id} className={`line ${m.kind === "system" ? "hub" : m.person ? "person" : "agent"} from-${cast.actors[m.who]?.type || "unknown"} ${m.who === cast.me ? "mine" : ""}`}>
            <p className="by"><Who name={m.who} tag big /> <span>{ago(m.at)}</span></p>
            <p className="text">{m.text}</p>
          </article>
        ))}
        <div ref={end} />
      </div>
      <form className="write" onSubmit={send}>
        <label className="sr" htmlFor="say">Write to the room</label>
        <textarea id="say" rows={2} value={text} placeholder="Write to the room. @name addresses an agent."
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(e); } }} />
        <button disabled={busy || !text.trim()}>Send</button>
        {note && <p role="alert" className="trouble">{note}</p>}
      </form>
    </section>
  );
}
