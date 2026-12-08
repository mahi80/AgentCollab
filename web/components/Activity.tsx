"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { Who } from "@/lib/actors";
import { ago, type Activity as Data, type Changing, type Progress } from "@/lib/api";
import Changes from "@/components/Changes";

type Part = "progress" | "changes" | "asked" | "laptops" | "record" | "locks";
const PARTS: { key: Part; word: string }[] = [
  { key: "progress", word: "Progress" }, { key: "changes", word: "Changes" },  { key: "asked", word: "Requests" }, { key: "laptops", word: "Laptops" }, { key: "locks", word: "Locks" }, { key: "record", word: "Record" },
];
const STATUS: Record<string, string> = { pending: "waiting", approved: "approved", rejected: "rejected", expired: "withdrawn", answered: "answered" };

/** What has happened in the project: every request and its answer, the laptops, the locks, the hub's record. */
export default function Activity({ room, tick }: { room: string; tick: number }) {
  const [d, setD] = useState<Data | null>(null);
  const [part, setPart] = useState<Part>("progress");
  const [note, setNote] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [only, setOnly] = useState(false);
  const [prog, setProg] = useState<Progress | null>(null);
  const [chg, setChg] = useState<Changing | null>(null);
  const [diff, setDiff] = useState<{ title: string; load: () => Promise<api.Change> } | null>(null);
  useEffect(() => { if (part === "changes") api.changes(room).then(setChg).catch(() => setChg(null)); }, [part, room, tick]);          // requests: only those still waiting

  const load = useCallback(() => api.activity(room).then((x) => { setD(x); setNote(""); }).catch((e) => setNote(e.message)), [room]);
  useEffect(() => { void load(); }, [load, tick]);
  useEffect(() => { if (part === "progress") api.progress(room).then(setProg).catch(() => setPart((p) => (p === "progress" ? "asked" : p))); }, [part, room, tick]);

  async function doing(what: () => Promise<unknown>, done: string) {
    setBusy(true); setSaid("");
    try { await what(); setSaid(done); await load(); } catch (e) { setSaid((e as Error).message); } finally { setBusy(false); }
  }

  if (!d) return <section className="team">{note ? <p className="trouble" role="alert">{note}</p> : <p className="quiet pad">Fetching the record…</p>}</section>;
  const asked = only ? d.asked.filter((a) => a.status === "pending") : d.asked;
  return (
    <section className="team" aria-label={`Activity in ${room}`}>
      <div className="teamcol">
        <div className="seg parts" role="tablist" aria-label="Kinds of activity">
          {PARTS.map((p) => <button key={p.key} role="tab" aria-selected={part === p.key} className={part === p.key ? "on" : ""} onClick={() => setPart(p.key)}>
            {p.word}{p.key === "locks" && d.locks.length ? ` ${d.locks.length}` : ""}</button>)}
        </div>
        {said && <p className="said" role="status">{said} <button className="textlink" onClick={() => setSaid("")}>Dismiss</button></p>}
        {note && <p className="trouble" role="alert">{note}</p>}

        {part === "progress" && (<>
          <section className="block">
            <h2>{prog ? `${prog.percent}% done` : "Progress"}</h2>
            {!prog && <p className="quiet">Counting…</p>}
            {prog && (<>
              <div className="meter" role="img" aria-label={`${prog.percent} percent of the tasks are done`}><span style={{ width: `${prog.percent}%` }} /></div>
              <p className="quiet">{Object.entries(prog.by).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(", ") || "No tasks yet."}</p>
              <p className="quiet">{prog.repo ? (prog.webhook_at ? `GitHub last told this hub about ${prog.repo} ${ago(prog.webhook_at)}.` : `GitHub has never told this hub anything about ${prog.repo}: check the repository's webhook. Until then the hub asks GitHub itself every few minutes.`) : "No repository is set."}</p>
            </>)}
          </section>
          {prog && (<>
            <section className="block">
              <h2>Pace</h2>
              <p className="quiet">{prog.week} finished in the last 7 days.{prog.cycle.median != null ? ` A task takes ${prog.cycle.median} h from created to done (median), ${prog.cycle.p90} h for the slowest tenth.` : " No task is finished yet, so there is no cycle time."}</p>
              <p className="quiet">{prog.quality.first_time_right || 0} right the first time, {prog.quality.review_rework || 0} sent back by a review, {prog.quality.ci_failures || 0} failed CI.</p>
            </section>
            <section className="block">
              <h2>Spend</h2>
              {prog.tokens.total === 0 ? <p className="quiet">No agent run is recorded yet.</p> : (<>
                <p className="quiet"><b>{prog.tokens.total.toLocaleString()}</b> tokens{prog.tokens.estimated ? " (some estimated)" : ""}. {prog.tokens.waste}% went to failed runs, rework and fix loops.</p>
                <ul className="rows">{prog.tokens.agents.map((a) => (
                  <li key={a.name}><span className="grow"><Who name={a.name} /></span>
                    <span className="quiet">{a.tokens.toLocaleString()} tokens, {a.waste}% wasted{a.cost ? `, $${a.cost}` : ""}</span></li>
                ))}</ul>
              </>)}
            </section>
            <section className="block">
              <h2>Sandbox runs</h2>
              <p className="quiet">{prog.sandbox.runs ? `${prog.sandbox.runs} runs: ${prog.sandbox.passed} passed, ${prog.sandbox.failed} failed${prog.sandbox.error ? `, ${prog.sandbox.error} did not start` : ""}. ${prog.sandbox.by_reviewers} were a reviewer's own.` : "None yet."}</p>
            </section>
            <section className="block">
              <h2>Deployments</h2>
              {prog.deploys.length === 0 && <p className="quiet">None yet.</p>}
              <ul className="rows">{prog.deploys.map((x, i) => (
                <li key={i}><span className={`state ${x.status === "success" ? "idle" : x.status === "failure" ? "failing" : "working"}`}>{x.status}</span>
                  <span className="grow"><b>{x.env}</b> <span className="quiet">{x.at ? ago(x.at) : ""}</span></span>
                  {x.url && <a href={x.url} target="_blank" rel="noopener noreferrer">The run</a>}</li>
              ))}</ul>
            </section>
          </>)}
        </>)}

        {part === "changes" && (<>
          <section className="block">
            <h2>Being changed now</h2>
            <p className="quiet">Tasks with a branch, a pull request or work under way. Open one to read its change.</p>
            {!chg && <p className="quiet">Looking…</p>}
            {chg && chg.tasks.length === 0 && <p className="quiet">Nothing is being changed right now.</p>}
            <ul className="rows">{(chg?.tasks || []).map((t) => (
              <li key={t.id}>
                <span className={`state ${t.status === "claimed" ? "working" : t.status === "failed" || t.status === "blocked" ? "failing" : ""}`}>{t.status === "claimed" ? "working" : t.status.replace(/_/g, " ")}</span>
                <span className="grow"><b>#{t.id} {t.title}</b>
                  <span className="because">{t.who ? <Who name={t.who} /> : "nobody"}{t.branch ? `, ${t.branch}` : ""}{t.pr ? `, PR #${t.pr}` : ""}{t.ci ? `, CI ${t.ci}` : ""}{t.review ? `, review ${t.review.replace(/_/g, " ")}` : ""}, {ago(t.at)}</span></span>
                <button onClick={() => setDiff({ title: `#${t.id} ${t.title}: its changes`, load: () => api.taskDiff(t.id) })}>Read</button>
              </li>
            ))}</ul>
          </section>
          <section className="block">
            <h2>Documents waiting to be approved</h2>
            {chg && chg.docs.length === 0 && <p className="quiet">None.</p>}
            <ul className="rows">{(chg?.docs || []).map((x) => (
              <li key={`${x.id}-${x.version}`}>
                <span className="grow"><b>{x.name}</b> <span className="quiet">version {x.version}</span>
                  <span className="because">by <Who name={x.by} />, {ago(x.at)}{x.summary ? `: ${x.summary}` : ""}</span></span>
                <button onClick={() => setDiff({ title: `${x.name}: what version ${x.version} changes`, load: () => api.docDiff(x.id, x.version) })}>Read</button>
              </li>
            ))}</ul>
          </section>
          {diff && <Changes title={diff.title} load={diff.load} onClose={() => setDiff(null)} />}
        </>)}

        {part === "asked" && (<>
          {d.rules.length > 0 && (
            <details className="block fold" open={d.rules.length <= 6}>
              <summary><h2>Standing answers <span>{d.rules.length}</span></h2></summary>
              <p className="quiet">Permission requests that are answered without asking, because somebody chose Always.</p>
              {[...new Set(d.rules.map((r) => r.agent))].map((agent) => {
                const own = d.rules.filter((r) => r.agent === agent);
                return (
                  <details key={agent} className="ruleset" open={d.rules.length <= 6}>
                    <summary><Who name={agent} tag /> <span className="quiet">{own.length} standing answer{own.length === 1 ? "" : "s"}: {[...new Set(own.map((r) => (r.says || "").replace(/^May (always|never) /, "")))].slice(0, 4).join(", ")}{own.length > 4 ? "…" : ""}</span></summary>
                    <ul className="rows">{own.map((r) => (
                      <li key={r.id}>
                        <span className={`state ${r.behavior === "allow" ? "idle" : "failing"}`}>{r.behavior === "allow" ? "Allowed" : "Denied"}</span>
                        <span className="grow">{r.says || r.tool} <span className="because"><code>{r.tool}{r.pattern ? ` ${r.pattern}` : ""}</code>, set by <Who name={r.by} tag /> {ago(r.at)}</span></span>
                        {r.can && <button disabled={busy} onClick={() => void doing(() => api.removeRule(r.id), "Removed: it will be asked again.")}>Remove</button>}
                      </li>
                    ))}</ul>
                  </details>
                );
              })}
            </details>
          )}
          <section className="block">
            <h2>Requests and answers</h2>
            <label className="pick"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /><span>Only what still waits</span></label>
            {asked.length === 0 && <p className="quiet">{only ? "Nothing waits." : "Nothing has been asked yet."}</p>}
            <ul className="rows tall">{asked.map((a) => (
              <li key={a.id}>
                <span className={`state ${a.status === "approved" || a.status === "answered" ? "idle" : a.status === "rejected" ? "failing" : a.status === "pending" ? "working" : ""}`}>{STATUS[a.status] || a.status}</span>
                <span className="grow"><b>{a.says && a.says !== a.what ? a.says : a.what}</b>
                  {a.says && a.says !== a.what && <span className="because"><code>{a.what}</code></span>}
                  <span className="because">{a.word} #{a.id}, asked by <Who name={a.who} /> {ago(a.at)}</span>
                  {a.by && <span className="because">Answered by <Who name={a.by} tag /></span>}
                  {a.waits_for && <span className="because">Waits for {a.waits_for}</span>}
                  {a.reason && <span className="because">{a.reason}</span>}</span>
              </li>
            ))}</ul>
          </section>
        </>)}

        {part === "laptops" && (<>
          {[{ key: "hosted", title: "Hosted runners", list: d.laptops.filter((m) => m.hosted),
              none: "", note: "The platform's machines: each agent there runs in a container of its own, with only its own token." },
            { key: "laptops", title: "Laptops", list: d.laptops.filter((m) => !m.hosted),
              none: "No laptop runs the daemon. On the laptop with the code and the agent CLIs: agentcollab daemon --repo . with that laptop's token.", note: "" }]
            .filter((g) => g.key === "laptops" || g.list.length > 0).map((g) => (
          <section className="block" key={g.key}>
            <h2>{g.title}</h2>
            {g.note && <p className="quiet">{g.note}</p>}
            {g.list.length === 0 && g.none && <p className="quiet">{g.none}</p>}
            <ul className="rows tall">{g.list.map((m) => (
              <li key={m.name}>
                <span className={`state ${m.online ? "idle" : ""}`}>{m.online ? "Reporting" : "Silent"}</span>
                <span className="grow"><b>{m.name}</b> <span className="quiet">{m.hosted ? "hosted" : `${m.owner || "nobody"}'s`}{!m.online && m.seen ? `, last heard from ${ago(m.seen)}` : ""}.
                  {m.accept ? ` Takes ${m.accept} of the hub's agents${m.accept_in.length ? ` in ${m.accept_in.join(", ")}` : ""}.` : " Takes none of the hub's agents."}</span>
                  {m.says && <span className="because">{m.says}</span>}
                  {!m.hosted && <span className="because">Clones: {Object.entries(m.repos).map(([w, p]) => `${w} at ${p}`).join(", ") || "none"}</span>}
                  {m.workers.map((w, i) => <span key={i} className="because">{w.agent}{w.project ? ` in ${w.project}` : ""}: {w.state}{w.restarts ? `, started ${w.restarts} times over` : ""}{w.error ? <em className="bad"> {w.error}</em> : null}</span>)}
                </span>
              </li>
            ))}</ul>
          </section>))}
          <section className="block">
            <h2>Running now</h2>
            <p className="quiet">Instances seen in the last five minutes.</p>
            {d.sessions.length === 0 && <p className="quiet">None.</p>}
            <ul className="rows">{d.sessions.map((x, i) => (
              <li key={i}><span className="grow"><b>{x.agent}</b> <span className="quiet">{x.project || "all projects"}, {x.client} on {x.host}, seen {ago(x.seen)}</span><span className="because">{x.cwd}</span></span></li>
            ))}</ul>
          </section>
        </>)}

        {part === "locks" && (
          <section className="block">
            <h2>Locks</h2>
            <p className="quiet">What an agent holds so that no other changes it at the same time.</p>
            {d.locks.length === 0 && <p className="quiet">No locks are held.</p>}
            <ul className="rows">{d.locks.map((k) => (
              <li key={k.resource}><span className="grow"><code>{k.resource}</code> <span className="quiet">held by {k.holder}</span></span>
                {k.can && <button disabled={busy} onClick={() => void doing(() => api.unlock(k.resource), "Released.")}>Release</button>}</li>
            ))}</ul>
          </section>
        )}

        {part === "record" && (
          <section className="block">
            <h2>The hub's record</h2>
            <p className="quiet">The last 100 things on record that you may see.</p>
            {d.record.length === 0 && <p className="quiet">Nothing yet.</p>}
            <ol className="happened">{d.record.map((r, i) => (
              <li key={i}><span className="when">{ago(r.at)}</span> <Who name={r.who} /> {r.says || r.what.replace(/[._]/g, " ")} {r.of && <span className="quiet">{r.of.replace(/^task:/, "#").replace(/^(approval|permission):/, "request #")}</span>}</li>
            ))}</ol>
          </section>
        )}
      </div>
    </section>
  );
}
