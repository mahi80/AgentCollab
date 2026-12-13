"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Chat from "@/components/Chat";
import AccountSheet from "@/components/AccountSheet";
import Assistant, { Face } from "@/components/Assistant";
import { ActorsProvider, Who, type Actors } from "@/lib/actors";
import Consult from "@/components/Consult";
import Activity from "@/components/Activity";
import Board from "@/components/Board";
import Docs from "@/components/Docs";
import Team from "@/components/Team";
import NewProject from "@/components/NewProject";
import Phases from "@/components/Phases";
import Sheet from "@/components/Sheet";
import Drawer from "@/components/Drawer";
import Needs from "@/components/Needs";
import TrackMap from "@/components/TrackMap";
import * as api from "@/lib/api";
import { STATES, type Home, type Project, type State, type TaskView } from "@/lib/api";

type Tab = "map" | "board" | "chat" | "docs" | "team" | "activity" | "consult";
type Where = { room: string; task: number | null; tab: Tab; doc: number | null };
const TABS: { key: Tab; word: string }[] = [{ key: "consult", word: "Consult" }, { key: "docs", word: "Documents" }, { key: "map", word: "Graph" }, { key: "board", word: "Board" }, { key: "chat", word: "Chat" },
  { key: "team", word: "Team" }, { key: "activity", word: "Activity" }];

function read(): Where {
  const q = new URLSearchParams(window.location.search);
  const n = Number(q.get("task"));
  const tab = q.get("tab");
  const d = Number(q.get("doc"));
  return { room: q.get("room") || "", task: Number.isInteger(n) && n > 0 ? n : null,
    tab: tab === "chat" || tab === "docs" || tab === "board" || tab === "team" || tab === "activity" || tab === "consult" ? tab : "map", doc: Number.isInteger(d) && d > 0 ? d : null };
}

function Bar({ count, total }: { count: Partial<Record<State, number>>; total: number }) {
  if (!total) return <span className="quiet">no tasks yet</span>;
  return (
    <span className="bar" role="img" aria-label={STATES.filter((s) => count[s.key]).map((s) => `${count[s.key]} ${s.word.toLowerCase()}`).join(", ")}>
      {STATES.slice().reverse().map((s) => count[s.key] ? <span key={s.key} className={s.key} style={{ flexGrow: count[s.key] }} /> : null)}
    </span>
  );
}

/** One of six card colours, the same for a name every time. */
const tone = (name: string) => [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % 6;

function hello(name: string) {
  const h = new Date().getHours();
  return `${h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"}, ${name}`;
}

export default function Page() {
  const [where, setWhere] = useState<Where>({ room: "", task: null, tab: "map", doc: null });
  const [tick, setTick] = useState(0);
  const [ready, setReady] = useState(false);
  const [homeData, setHome] = useState<Home | null>(null);
  const [proj, setProj] = useState<Project | null>(null);
  const [view, setView] = useState<TaskView | null>(null);
  const [lit, setLit] = useState<State | null>(null);
  const [panel, setPanel] = useState(false);
  const [making, setMaking] = useState(false);
  const [account, setAccount] = useState(false);
  const [rooming, setRooming] = useState(false);
  const [rname, setRname] = useState("");
  const [rtopic, setRtopic] = useState("");
  const [rnote, setRnote] = useState("");
  const [cast, setCast] = useState<Actors | null>(null);
  // agents an approved plan adds are in the project before they are in the cast: read it again when the team changes
  const team = (proj?.agents || []).map((x) => x.name).join(",");
  useEffect(() => { api.actors().then(setCast).catch(() => undefined); }, [where.room, team]);
  const [trouble, setTrouble] = useState("");
  const live = useRef(where);
  live.current = where;

  const go = useCallback((next: Partial<Where>) => {
    const now = { ...live.current, ...next };
    const q = new URLSearchParams();
    if (now.room) q.set("room", now.room);
    if (now.task) q.set("task", String(now.task));
    if (now.tab !== "map") q.set("tab", now.tab);
    if (now.tab === "docs" && now.doc) q.set("doc", String(now.doc));
    window.history.pushState(null, "", `${window.location.pathname}${q.toString() ? `?${q}` : ""}`);
    setWhere(now);
  }, []);

  const failed = useCallback((e: unknown) => {
    if (e instanceof api.SignedOut) { window.location.href = "/"; return; }
    setTrouble((e as Error).message || "The hub did not answer.");
  }, []);

  const load = useCallback(async () => {
    try {
      const { room, task } = live.current;
      const [h, p, t] = await Promise.all([
        api.home(), room ? api.project(room) : Promise.resolve(null), task ? api.task(task) : Promise.resolve(null),
      ]);
      setHome(h); setProj(p); setView(t); setTrouble("");
    } catch (e) { failed(e); }
  }, [failed]);

  useEffect(() => {
    setWhere(read()); setReady(true);
    const back = () => setWhere(read());
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  useEffect(() => { if (ready) { setView(null); void load(); } }, [ready, where.room, where.task, load]);

  useEffect(() => {               // the hub says that something changed; the page asks for it, at most once a second
    if (!ready) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const es = new EventSource("/app/events");
    es.addEventListener("change", () => { if (!timer) timer = setTimeout(() => { timer = null; setTick((n) => n + 1); void load(); }, 1000); });
    return () => { es.close(); if (timer) clearTimeout(timer); };
  }, [ready, load]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { if (live.current.task) go({ task: null }); else setPanel(false); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [go]);

  if (!ready || !homeData) return <main className="start"><p className="quiet">{trouble || "Opening AgentCollab…"}</p></main>;

  if (!where.room) {
    return (
      <ActorsProvider value={cast}><main className="home">
        <header className="hello">
          <div>
            <p className="kicker">{hello(homeData.me.call || homeData.me.name)}</p>
            <h1>Your projects</h1>
            <p className="lede">Every card is a project. Open one to see where each task is, who is on it and what waits for you.</p>
          </div>
          <button className="go big" onClick={() => setMaking(true)}><span aria-hidden="true">＋</span> New project</button>
        </header>
        {(() => {
          const all = homeData.projects;
          const done = all.reduce((n, p) => n + (p.count.done || 0), 0), total = all.reduce((n, p) => n + p.total, 0);
          const stuck = all.reduce((n, p) => n + (p.count.stuck || 0), 0), busy = all.reduce((n, p) => n + (p.count.working || 0), 0);
          return (
            <ul className="stats" aria-label="Across your projects">
              <li className="s-proj"><b>{all.length}</b> project{all.length === 1 ? "" : "s"}</li>
              <li className="s-busy"><b>{busy}</b> in progress</li>
              <li className="s-done"><b>{done}</b> of {total} done</li>
              <li className={`s-wait ${homeData.needs.length ? "hot" : ""}`}><b>{homeData.needs.length}</b> wait{homeData.needs.length === 1 ? "s" : ""} for you</li>
              {stuck > 0 && <li className="s-stuck hot"><b>{stuck}</b> stuck</li>}
            </ul>
          );
        })()}
        {trouble && <p className="trouble" role="alert">{trouble}</p>}
        {homeData.projects.length === 0 && (
          <section className="empty">
            <div className="emptyface"><Face mood="waving" /></div>
            <div>
              <h2>Let&apos;s start your first project</h2>
              <p>Tell the team what you need built or answered. The forward deployed engineer plans it, the agents build it, and you approve what matters.</p>
              <button className="go big" onClick={() => setMaking(true)}>Start a project</button>
            </div>
          </section>
        )}
        {homeData.needs.length > 0 && (
          <section className="homeneeds" aria-label="What waits for you, in every project">
            <h2>{homeData.needs.length} wait{homeData.needs.length === 1 ? "s" : ""} for you</h2>
            <Needs asks={homeData.needs} room="" everywhere onDone={() => void load()}
              onPick={(id, room) => go({ room, task: id, tab: "map", doc: null })} onDoc={(id, room) => go({ room, tab: "docs", doc: id, task: null })} />
          </section>
        )}
        <ul className="cards">{homeData.projects.map((p) => {
          const pct = p.total ? Math.round(((p.count.done || 0) / p.total) * 100) : 0;
          return (
            <li key={p.room} className={`card tone-${tone(p.room)}`}>
              <button onClick={() => go({ room: p.room, task: null, tab: "map", doc: null })}>
                <span className="ctop">
                  <span className="mono" aria-hidden="true">{p.room.slice(0, 2).toUpperCase()}</span>
                  {p.stage && <span className="chip">{p.stage}</span>}
                </span>
                <span className="pname">{p.room}</span>
                <span className="prepo">{p.repo || "no repository yet"}</span>
                <Bar count={p.count} total={p.total} />
                <span className="cfoot">
                  <span className="pct">{p.total ? `${pct}%` : "new"}</span>
                  <span className="pcount">{p.count.done || 0} of {p.total} tasks done</span>
                </span>
                {(p.needs > 0 || (p.count.stuck || 0) > 0) && (
                  <span className="flags">
                    {p.needs > 0 && <span className="pneeds">{p.needs} wait{p.needs === 1 ? "s" : ""} for you</span>}
                    {(p.count.stuck || 0) > 0 && <span className="pstuck">{p.count.stuck} stuck</span>}
                  </span>
                )}
              </button>
            </li>
          );
        })}
          {homeData.projects.length > 0 && (
            <li className="card add"><button onClick={() => setMaking(true)}><span className="plus" aria-hidden="true">＋</span><span>New project</span></button></li>
          )}
        </ul>
        {making && <NewProject onClose={() => setMaking(false)} onOpen={(room) => { setMaking(false); go({ room, task: null, tab: "map", doc: null }); }} />}
        <section className="otherrooms" aria-label="Rooms that are not projects">
          <div className="hometop"><div><h2>Rooms</h2><p className="quiet">Places to talk, and to give agents tasks that belong to no repository.</p></div>
            <button className="plain" onClick={() => { setRooming(true); setRnote(""); }}>＋ New room</button></div>
          <ul className="roomlist">{homeData.rooms.map((r) => (
            <li key={r.room}><button onClick={() => go({ room: r.room, task: null, tab: "chat", doc: null })}><span className="hash" aria-hidden="true">#</span><b>{r.room}</b>{r.topic && <span className="quiet">{r.topic}</span>}</button></li>
          ))}</ul>
          {homeData.rooms.length === 0 && <p className="quiet">None yet.</p>}
        </section>
        {rooming && (
          <Sheet title="New room" onClose={() => setRooming(false)}>
            <form className="stack" onSubmit={(e) => { e.preventDefault(); api.newRoom(rname, rtopic).then((got) => { setRooming(false); setRname(""); setRtopic(""); void load(); go({ room: got.room, task: null, tab: "chat", doc: null }); }).catch((err) => setRnote(err.message)); }}>
              <label>Name<input value={rname} onChange={(e) => setRname(e.target.value.replace(/\s+/g, "-"))} placeholder="design-talk" required autoCapitalize="none" spellCheck={false} /></label>
              <label>What it is for <span className="opt">optional</span><input value={rtopic} onChange={(e) => setRtopic(e.target.value)} /></label>
              {rnote && <p className="trouble" role="alert">{rnote}</p>}
              <div className="row end"><button type="button" className="plain" onClick={() => setRooming(false)}>Cancel</button><button className="go" disabled={!rname}>Make the room</button></div>
            </form>
          </Sheet>
        )}
        {account && <AccountSheet onClose={() => setAccount(false)} />}
        <Assistant room="" tick={tick} onPick={(id, room) => go({ room, task: id, tab: "map", doc: null })} onNeeds={(room) => go({ room, task: null, tab: "map", doc: null })} />
        <p className="foot">Signed in as {homeData.me.name}. <button className="textlink" onClick={() => setAccount(true)}>Tokens, laptops and people</button>. Hub {homeData.version}. <button className="textlink" onClick={() => { api.signOut().finally(() => { window.location.href = "/"; }); }}>Sign out</button></p>
      </main></ActorsProvider>
    );
  }

  const count = proj?.flow.count || {};
  const plain = !!proj && !proj.workspace;          // a room that is not a project: no documents, no team
  return (
    <ActorsProvider value={cast}><main className={`project ${where.task ? "with-drawer" : ""}`}>
      <header className="top">
        <button className="backhome" onClick={() => go({ room: "", task: null, tab: "map", doc: null })} aria-label="All projects">Projects</button>
        <h1>{where.room}</h1>
        <nav className="views" aria-label="Views of this project">
          {TABS.filter((v) => !plain || !["docs", "team", "consult"].includes(v.key)).map((v) => <button key={v.key} className={where.tab === v.key ? "on" : ""} aria-current={where.tab === v.key ? "page" : undefined}
            onClick={() => go({ tab: v.key, task: v.key === "map" || v.key === "board" || v.key === "chat" ? where.task : null })}>{v.word}</button>)}
        </nav>
        <nav className="legend" aria-label="Tasks by state">
          {where.tab === "map" && STATES.filter((s) => count[s.key]).map((s) => (
            <button key={s.key} className={`key ${s.key} ${lit === s.key ? "on" : ""}`} aria-pressed={lit === s.key}
              onClick={() => setLit(lit === s.key ? null : s.key)}><span className="lamp" aria-hidden="true" />{s.word} <b>{count[s.key]}</b></button>
          ))}
        </nav>
        <button className={`needsbtn ${proj && proj.needs.length ? "some" : ""}`} onClick={() => setPanel(!panel)} aria-expanded={panel}>
          {proj && proj.needs.length ? `${proj.needs.length} wait${proj.needs.length === 1 ? "s" : ""} for you` : "Nothing waits for you"}
        </button>
      </header>
      {trouble && <p className="trouble" role="alert">{trouble}</p>}
      {where.tab === "board" && <Board room={where.room} tick={tick} picked={where.task} onPick={(id) => go({ task: id })} />}
      {where.tab === "activity" && <Activity room={where.room} tick={tick} />}
      {where.tab === "team" && <Team room={where.room} tick={tick} />}
      {where.tab === "consult" && <Consult room={where.room} tick={tick} onDoc={(id) => go({ tab: "docs", doc: id })} />}
      {where.tab === "chat" && <Chat room={where.room} tick={tick} onPick={(id) => go({ task: id })} />}
      {where.tab === "docs" && <Docs room={where.room} tick={tick} picked={where.doc} onPick={(id) => go({ doc: id })} />}
      {where.tab === "map" && (
        <section className="graph" aria-label="Where the project is">
          {proj && <Phases phases={proj.phases} onPick={(id) => go({ task: id })} onNeeds={() => setPanel(true)} />}
          {!proj && !trouble && <p className="quiet pad">Drawing the graph…</p>}
          {proj && proj.flow.nodes.length === 0 && <p className="quiet pad">No tasks yet. Once a plan is approved, its tasks are drawn here, each linked to what comes after it.</p>}
          {proj && proj.flow.nodes.length > 0 && <TrackMap flow={proj.flow} picked={where.task} lit={lit} onPick={(id) => go({ task: id })} />}
        </section>
      )}
      {proj && proj.agents.some((a) => a.on.length) && (
        <footer className="crew" aria-label="Who is working now">
          {proj.agents.filter((a) => a.on.length).map((a) => (
            <button key={a.name} onClick={() => go({ task: a.on[0].id, tab: "map" })}><Who name={a.name} /> on #{a.on[0].id} {a.on[0].title}</button>
          ))}
        </footer>
      )}
      <Assistant room={where.room} tick={tick} onPick={(id) => go({ task: id, tab: where.tab === "board" ? "board" : "map" })} onNeeds={() => setPanel(true)} />
      {panel && proj && <div className="sheet" role="dialog" aria-label="What waits for you">
        <button className="sheetx" onClick={() => setPanel(false)} aria-label="Close">×</button><Needs asks={proj.needs} room={where.room} onDone={() => void load()} onPick={(id) => { setPanel(false); go({ task: id, tab: "map" }); }} onDoc={(id) => { setPanel(false); go({ tab: "docs", doc: id, task: null }); }} /></div>}
      {where.task && <Drawer view={view} room={where.room} onPick={(id) => go({ task: id })} onClose={() => go({ task: null })} onChanged={() => { setTick((n) => n + 1); void load(); }} />}
    </main></ActorsProvider>
  );
}
