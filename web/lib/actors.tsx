"use client";

import { createContext, useContext, type ReactNode } from "react";

export type Actor = { type: "person" | "architect" | "techlead" | "orchestrator" | "reviewer" | "builder" | "hub" | "unknown"; word: string };
export type Actors = { me: string; actors: Record<string, Actor> };
const None: Actors = { me: "", actors: {} };
const Ctx = createContext<Actors>(None);
export const ActorsProvider = ({ value, children }: { value: Actors | null; children: ReactNode }) => <Ctx.Provider value={value || None}>{children}</Ctx.Provider>;
export const useActors = () => useContext(Ctx);

export const KINDS: { type: Actor["type"]; word: string; does: string }[] = [
  { type: "person", word: "A person", does: "You and your colleagues: admins and leads approve what is a business decision." },
  { type: "architect", word: "Forward deployed engineer", does: "Reads what was asked, asks what is unclear, plans the work, writes the design, answers the other agents' routine requests." },
  { type: "techlead", word: "Tech lead", does: "Reviews every pull request against the architect's plan, asks the author the hard questions, watches the work." },
  { type: "orchestrator", word: "Orchestrator", does: "Hands out the work and watches that agents do not drift or stall." },
  { type: "reviewer", word: "Reviewer", does: "Reads each change and approves it or asks for fixes." },
  { type: "builder", word: "Builder", does: "Writes the code for a task: backend, frontend, DevOps, ML and so on." },
  { type: "hub", word: "Hub", does: "Not an agent: the hub itself speaking for pull requests, CI, merges and the rules." },
];

/** One glyph per kind, so who is speaking is clear without reading the name and without relying on colour. */
export function Glyph({ type }: { type: Actor["type"] }) {
  const g = {
    person: <><circle cx="10" cy="7.2" r="3.1" /><path d="M4 16.5 c0-3.6 2.7-5.4 6-5.4 s6 1.8 6 5.4" /></>,
    architect: <><path d="M4.5 15.5 L4.5 5 L15 15.5 Z" /><path d="M7.4 13 v-2.3 l2.3 2.3 z" /></>,
    techlead: <><path d="M10 3.2 l5.5 2 v4.3 c0 3.4 -2.3 5.8 -5.5 7.3 c-3.2 -1.5 -5.5 -3.9 -5.5 -7.3 V5.2 Z" /><path d="M7.4 10 l1.9 1.9 l3.4 -3.7" /></>,
    orchestrator: <><circle cx="10" cy="5" r="2" /><circle cx="5" cy="14.5" r="2" /><circle cx="15" cy="14.5" r="2" /><path d="M10 7 v3 M10 10 L5.6 12.7 M10 10 l4.4 2.7" /></>,
    reviewer: <><circle cx="8.8" cy="8.8" r="4.4" /><path d="M12.2 12.2 L16 16" /><path d="M6.9 8.9 l1.4 1.4 l2.5 -2.7" /></>,
    builder: <><path d="M7.5 6 L4 10 l3.5 4" /><path d="M12.5 6 L16 10 l-3.5 4" /></>,
    hub: <><circle cx="5.5" cy="5.5" r="1.9" /><circle cx="5.5" cy="14.5" r="1.9" /><circle cx="14.5" cy="10" r="1.9" /><path d="M5.5 7.4 v5.2 M5.5 9 c0 1 1 1 2.5 1 h4.6" /></>,
    unknown: <><circle cx="10" cy="10" r="5.5" /></>,
  }[type];
  return <svg className={`glyph ${type}`} viewBox="0 0 20 20" aria-hidden="true">{g}</svg>;
}

/** A name with its face: the same everywhere it appears. `tag` adds the role in words beside it. */
export function Who({ name, tag, big }: { name: string; tag?: boolean; big?: boolean }) {
  const { me, actors } = useActors();
  const a = actors[name] || { type: "unknown" as const, word: "" };
  return (
    <span className={`whois ${a.type} ${big ? "big" : ""}`} title={a.word ? `${name}: ${a.word}` : name}>
      <Glyph type={a.type} /><b>{name}</b>{name === me && <span className="you">you</span>}
      {tag && a.word && <span className="role">{a.word}</span>}
      {!tag && a.word && <span className="sr">, {a.word}</span>}
    </span>
  );
}

/** What each face means. */
export function WhoIsWho() {
  return (
    <details className="whoiswho">
      <summary>Who is who</summary>
      <ul>{KINDS.map((k) => <li key={k.type}><span className={`whois ${k.type}`}><Glyph type={k.type} /><b>{k.word}</b></span> <span className="quiet">{k.does}</span></li>)}</ul>
    </details>
  );
}
