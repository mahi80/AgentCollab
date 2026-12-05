"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import type { Library, Member, Settings } from "@/lib/api";
import Sheet from "@/components/Sheet";

type Rule = { key: keyof Settings["rules"]; title: string; ask: string; choices: { value: string; word: string; means: string }[] };
const RULES: Rule[] = [
  { key: "merge_by", title: "Pull requests", ask: "Who merges a pull request that is reviewed and green?", choices: [
    { value: "agents", word: "The agents", means: "The hub merges it as soon as review and CI agree." },
    { value: "people", word: "A person", means: "Each merge waits for your approval." }] },
  { key: "safe_by", title: "Safe requests", ask: "Who allows what the hub's rules call safe?", choices: [
    { value: "laptop", word: "The agent's laptop", means: "At once, by the hub's rules, and reported to the hub's record." },
    { value: "hub", word: "The hub", means: "Each one is asked of the hub." }] },
  { key: "routine_by", title: "Routine requests", ask: "Who answers routine requests and changes elsewhere inside the project?", choices: [
    { value: "architect", word: "The architect", means: "A reviewer answers what the architect asks itself. You are called only when no agent answers within 5 minutes." },
    { value: "people", word: "People", means: "Every request that is not safe comes to people." }] },
  { key: "run_by", title: "Programs the rules cannot read", ask: "May agents run them in their own task folder without asking?", choices: [
    { value: "ask", word: "Ask as routine", means: "Somebody looks at each. Cloud, cluster, database and deploy tools are asked about either way." },
    { value: "agents", word: "Run without asking", means: "Nobody sees these before they run. Leave this on only where agents run in a sandbox or a container." }] },
];
const STATE: Record<string, string> = { working: "Working", idle: "Free", waiting: "Waiting", offline: "Not running", stopped: "Stopped", failing: "Failing", starting: "Starting" };

function Agent({ m, laptops, busy, onRun }: { m: Member; laptops: string[]; busy: boolean; onRun: (m: Member, a: "start" | "stop", on: string) => void }) {
  const [on, setOn] = useState(m.machine && laptops.includes(m.machine) ? m.machine : laptops[0] || "");
  const runs = m.wanted === "run";
  return (
    <li className={`member ${m.state}`}>
      <div className="who"><b>{m.name}</b><span className="quiet">{m.roles.join(", ") || m.runtime}</span></div>
      <div className="does">
        <span className={`state ${m.state}`}>{STATE[m.state] || m.state || "Unknown"}</span>
        {m.machine && <span className="quiet"> on {m.machine}</span>}
        {m.on.map((t) => <span key={t.id} className="quiet onit">#{t.id} {t.title}</span>)}
        {m.error && <span className="bad">{m.error}</span>}
      </div>
      {m.can_run && (
        <div className="run">
          {runs ? <button disabled={busy} onClick={() => onRun(m, "stop", "")}>Stop</button> : (<>
            {laptops.length > 1 && (<><label className="sr" htmlFor={`on-${m.name}`}>Laptop for {m.name}</label>
              <select id={`on-${m.name}`} value={on} onChange={(e) => setOn(e.target.value)} disabled={busy}>{laptops.map((l) => <option key={l}>{l}</option>)}</select></>)}
            <button className="yes" disabled={busy || !laptops.length} title={laptops.length ? "" : "None of your laptops is reporting now"} onClick={() => onRun(m, "start", on)}>Start</button>
          </>)}
        </div>
      )}
    </li>
  );
}

function AddAgents({ room, onClose, onAdded }: { room: string; onClose: () => void; onAdded: (said: string) => void }) {
  const [lib, setLib] = useState<Library | null>(null);
  const [what, setWhat] = useState<"team" | "one">("team");
  const [team, setTeam] = useState("");
  const [role, setRole] = useState("");
  const [preset, setPreset] = useState("claude");
  const [name, setName] = useState("");
  const [laptop, setLaptop] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => {
    api.library().then((l) => { setLib(l); setTeam(l.teams[0]?.key || ""); setRole(l.roles[0]?.role || ""); setPreset(l.roles[0]?.preset || "claude"); setLaptop(l.laptops[0] || ""); })
      .catch((e) => setNote(e.message));
  }, []);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setNote("");
    try {
      const got = await api.addAgents(what === "team" ? { room, laptop, team } : { room, laptop, role, preset, name });
      onAdded(`${got.added.join(", ")} added and asked to start on ${got.laptop}.`);
    } catch (err) { setNote((err as Error).message); } finally { setBusy(false); }
  }
  const picked = lib?.teams.find((t) => t.key === team), one = lib?.roles.find((r) => r.role === role);
  return (
    <Sheet title={`Add agents to ${room}`} onClose={onClose} busy={busy}>
      {!lib && !note && <p className="quiet">One moment…</p>}
      {lib && (
        <form className="stack" onSubmit={add}>
          {lib.laptops.length === 0 && <p className="trouble">None of your laptops is reporting now, so there is nowhere to start an agent. On the laptop with the code: <code>agentcollab daemon --repo .</code></p>}
          <fieldset>
            <legend>What to add</legend>
            <label className="pick"><input type="radio" name="what" checked={what === "team"} onChange={() => setWhat("team")} disabled={busy} />
              <span>A ready-made team{" "}
                <select value={team} onChange={(e) => setTeam(e.target.value)} disabled={busy || what !== "team"} aria-label="Team">{lib.teams.map((t) => <option key={t.key} value={t.key}>{t.title}</option>)}</select>
                {what === "team" && picked && <small>{picked.about} It adds: {picked.members.join(", ")}.</small>}</span></label>
            <label className="pick"><input type="radio" name="what" checked={what === "one"} onChange={() => setWhat("one")} disabled={busy} />
              <span>One agent, as a{" "}
                <select value={role} onChange={(e) => { setRole(e.target.value); setPreset(lib.roles.find((r) => r.role === e.target.value)?.preset || preset); }} disabled={busy || what !== "one"} aria-label="Role">{lib.roles.map((r) => <option key={r.role} value={r.role}>{r.title}</option>)}</select>
                {what === "one" && one && <small>{one.about}</small>}</span></label>
          </fieldset>
          {what === "one" && (
            <div className="two">
              <label>Its name <span className="opt">optional</span>
                <input value={name} onChange={(e) => setName(e.target.value.replace(/\s+/g, "-"))} placeholder={`${room}-${role}`} disabled={busy} autoCapitalize="none" spellCheck={false} /></label>
              <label>The CLI it runs
                <select className="wide" value={preset} onChange={(e) => setPreset(e.target.value)} disabled={busy}>{lib.presets.map((x) => <option key={x}>{x}</option>)}</select></label>
            </div>
          )}
          <label>Start on
            <select className="wide" value={laptop} onChange={(e) => setLaptop(e.target.value)} disabled={busy || !lib.laptops.length}>{lib.laptops.map((l) => <option key={l}>{l}</option>)}</select></label>
          <p className="hint">That laptop needs a clone of the project's repository and the agent's CLI signed in. Its daemon gets each agent its token: none is shown here.</p>
          {note && <p className="trouble" role="alert">{note}</p>}
          <div className="row end"><button type="button" className="plain" onClick={onClose} disabled={busy}>Cancel</button>
            <button className="go" disabled={busy || !laptop}>{busy ? "Adding…" : "Add and start"}</button></div>
        </form>
      )}
      {!lib && note && <p className="trouble" role="alert">{note}</p>}
    </Sheet>
  );
}

/** How the project is run and who is on it: the rules, the agents, the stage. */
export default function Team({ room, tick }: { room: string; tick: number }) {
  const [s, setS] = useState<Settings | null>(null);
  const [note, setNote] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [most, setMost] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(() => api.settings(room).then((d) => { setS(d); setNote(""); }).catch((e) => setNote(e.message)), [room]);
  useEffect(() => { void load(); }, [load, tick]);

  async function doing(what: () => Promise<unknown>, done: string) {
    setBusy(true); setSaid("");
    try { await what(); setSaid(done); await load(); }
    catch (e) { setSaid((e as Error).message); } finally { setBusy(false); }
  }

  if (!s) return <section className="team">{note ? <p className="trouble" role="alert">{note}</p> : <p className="quiet pad">Fetching the team…</p>}</section>;
  const limit = most ?? s.limit;
  return (
    <section className="team" aria-label={`Team and settings of ${room}`}>
      <div className="teamcol">
        {said && <p className="said" role="status">{said} <button className="textlink" onClick={() => setSaid("")}>Dismiss</button></p>}
        {note && <p className="trouble" role="alert">{note}</p>}

        <section className="block">
          <div className="blockhead"><h2>Agents</h2><button className="plain" onClick={() => setAdding(true)}>Add agents</button></div>
          <p className="quiet">{s.repo ? `Working on ${s.repo}. ` : ""}{s.running} running now.</p>
          {s.attention.length > 0 && <ul className="attention">{s.attention.map((a, i) => <li key={i}>{a}</li>)}</ul>}
          {s.members.length === 0 && <p className="quiet">No agents yet. Let the hub run them below, or add a team.</p>}
          <ul className="members">{s.members.map((m) => (
            <Agent key={m.name} m={m} laptops={s.laptops} busy={busy}
              onRun={(mm, a, on) => void doing(() => api.runAgent(mm.name, a, on), a === "start" ? `${mm.name} was asked to start.` : `${mm.name} was asked to stop.`)} />
          ))}</ul>
          <form className="staff" onSubmit={(e) => { e.preventDefault(); void doing(() => api.setProject(room, { max_agents: limit }), limit ? `The hub may run up to ${limit} agents.` : "The hub runs no agents of its own for this project."); setMost(null); }}>
            <label htmlFor="most">Agents the hub may run at once</label>
            <input id="most" type="number" min={0} max={16} value={limit} disabled={!s.can || busy} onChange={(e) => setMost(Math.max(0, Math.min(16, Number(e.target.value) || 0)))} />
            <button disabled={!s.can || busy || limit === s.limit}>Save</button>
            <label className="pick"><input type="checkbox" checked={s.supervise} disabled={!s.can || busy}
              onChange={(e) => void doing(() => api.setProject(room, { supervise: e.target.checked }), e.target.checked ? "The architect supervises the work." : "The architect no longer supervises.")} />
              <span>The architect supervises the work <small>It reads each fresh change against the plan and corrects or pauses an agent.</small></span></label>
          </form>
        </section>

        <section className="block">
          <h2>Who decides what</h2>
          {!s.can && <p className="quiet">A lead or an admin changes these.</p>}
          {RULES.map((r) => {
            const now = s.rules[r.key];
            return (
              <fieldset key={r.key} className="rule" disabled={!s.can || busy}>
                <legend>{r.title}</legend>
                <p className="quiet">{r.ask}</p>
                <div className="seg" role="radiogroup" aria-label={r.title}>
                  {r.choices.map((c) => (
                    <button key={c.value} type="button" role="radio" aria-checked={now === c.value} className={now === c.value ? "on" : ""}
                      onClick={() => { if (now !== c.value) void doing(() => api.setProject(room, { [r.key]: c.value }), `${r.title}: ${c.word.toLowerCase()}.`); }}>{c.word}</button>
                  ))}
                </div>
                <p className="means">{r.choices.find((c) => c.value === now)?.means}</p>
              </fieldset>
            );
          })}
        </section>

        <section className="block">
          <h2>Stage</h2>
          {s.stage.name ? (<>
            <p><b>{s.stage.title || s.stage.name}</b></p>
            {s.stage.blockers.length > 0 ? (<><p className="quiet">Before the next gate:</p><ul className="blockers">{s.stage.blockers.map((b, i) => <li key={i}>{b}</li>)}</ul></>)
              : s.stage.next ? <button className="go" disabled={busy} onClick={() => void doing(() => api.advance(room), `The gate to ${s.stage.next} was asked for. It waits for approval.`)}>Request the gate to {s.stage.next}</button>
                : <p className="quiet">This is the last stage.</p>}
          </>) : <p className="quiet">This project is not run in stages.</p>}
        </section>
        {adding && <AddAgents room={room} onClose={() => setAdding(false)} onAdded={(t) => { setAdding(false); setSaid(t); void load(); }} />}
      </div>
    </section>
  );
}
