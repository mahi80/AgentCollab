"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Sheet from "@/components/Sheet";
import Connections from "@/components/Connections";
import Posts from "@/components/Posts";
import * as api from "@/lib/api";
import { Who } from "@/lib/actors";
import { ago, type Consult as Data, type Intake, type IntakeAnswers } from "@/lib/api";

const STATE: Record<string, [string, string]> = {
  open: ["working", "Waits for the forward deployed engineer"], claimed: ["working", "Being worked out"],
  done: ["idle", "Answered"], blocked: ["failing", "Paused"], failed: ["failing", "Could not be answered"],
};
const KIND_ICON: Record<string, string> = { software: "🛠️", deck: "📊", campaign: "📣", advice: "🧭" };
const CONN: Record<string, string> = { github: "GitHub", jira: "Jira", slack: "Slack", linkedin: "LinkedIn",
  facebook: "Facebook Page", instagram: "Instagram Business" };
const STARTERS = [
  "Build a web app for clinic appointment booking with payments, on Next.js and Python, tracked in Jira.",
  "Do deep research on the GLP-1 market in India and make a 12-slide deck for our client's board.",
  "Plan a 4-week LinkedIn and Instagram campaign announcing our new product, 3 posts a week.",
  "Which architecture should we choose for this, and what does each option cost over three years?",
  "Where is the largest saving in our procurement, and in which order should we go after it?",
  "Unaccounted-for gas in our city gas network is about 4%: where is it lost, and how do we get under 2%?",
  "Our month-end close takes 12 days in SAP and Excel: how do we get it to 5?",
  "Distributors run out of fast movers while slow ones pile up: how do we fix OTIF and inventory together?",
  "Which market should we enter first, and what would make that the wrong call?",
];

/** A question worked out the way an independent consultant would: a position, how it was reached, three scenarios. */
export default function Consult({ room, tick, onDoc }: { room: string; tick: number; onDoc: (id: number) => void }) {
  const [d, setD] = useState<Data | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [sim, setSim] = useState(false);
  const [note, setNote] = useState("");
  const [it, setIt] = useState<Intake | null>(null);
  const [answers, setAnswers] = useState<IntakeAnswers>({});
  const [connect, setConnect] = useState<string[] | null>(null);
  const [domain, setDomain] = useState("");        // the area of improvement picked, over what the words read as
  const [numbers, setNumbers] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const read = useCallback((q: string) => {
    if (timer.current) clearTimeout(timer.current);
    if (q.trim().length < 12) { setIt(null); return; }
    timer.current = setTimeout(() => { api.intake(room, q, domain).then(setIt).catch(() => setIt(null)); }, 500);
  }, [room, domain]);
  useEffect(() => { read(text); }, [text, read]);
  const picked = (kind: string, key: string, dflt: string | string[]) => answers[kind]?.[key] ?? dflt;
  const choose = (kind: string, key: string, value: string, many: boolean, dflt: string | string[]) => { if (key === "domain") setDomain(value); setAnswers((a) => {
    let v: string | string[] = value;
    if (many) { const now = (a[kind]?.[key] ?? dflt) as string[]; v = now.includes(value) ? now.filter((x) => x !== value) : [...now, value]; if (!v.length) return a; }
    return { ...a, [kind]: { ...(a[kind] || {}), [key]: v } };
  }); };
  // improvement work: the measures picked, for "where they are now, and where they should be"
  const mq = it?.parts[0]?.questions.find((q) => q.key === "measure");
  const measures: string[] = mq && it ? ([] as string[]).concat(picked(it.parts[0].kind, "measure", mq.picked)) : [];
  const load = useCallback(() => { api.consults(room).then(setD).catch((e) => setNote(String(e.message || e))); }, [room]);
  useEffect(() => { load(); }, [load, tick]);
  const send = async () => {
    setBusy(true); setNote("");
    const asked = text + (numbers.trim() ? `\n\nThe numbers, now and the target: ${numbers.trim()}` : "");
    try { await api.askConsult(room, asked, sim, api.shown(it, answers)); setText(""); setSim(false); setAnswers({}); setIt(null); setDomain(""); setNumbers(""); load(); } catch (e) { setNote(String((e as Error).message || e)); } finally { setBusy(false); }
  };
  const build = async (id: number) => {
    setBusy(true); setNote("");
    try { const got = await api.buildConsult(id); setNote(`Plan #${got.plan} is asked for: the forward deployed engineer writes the design and the plan from this answer.`); load(); }
    catch (e) { setNote(String((e as Error).message || e)); } finally { setBusy(false); }
  };
  return (
    <section className="team"><div className="teamcol">
      <section className="block">
        <h2>What do you want done?</h2>
        <p className="quiet">For a question that wants working out before you build, or beside it: software or business. The forward deployed engineer answers as an independent consultant would. It takes one position, names the framework it used, sorts the options on a 2x2 grid (priority 1, 2, 3 or discard), tests a product on the golden triangle (price, distribution, value), works with the data it has, and runs the recommendation through three scenarios: the next 12 months, one to three years, eight to ten years. The answer is kept in Documents.</p>
        {d && !d.can ? <p className="quiet">A lead or an admin asks.</p> : (<>
          <label className="sr" htmlFor="consult-q">Your question</label>
          <textarea id="consult-q" rows={4} value={text} disabled={busy} onChange={(e) => setText(e.target.value)} placeholder="What do you want worked out? Say what you already know and what you must decide." />
          {it && (
            <div className="intake" aria-live="polite">
              <p className="heard">{it.heard} Check the choices below; change what is wrong, then start.</p>
              {it.parts.map((p) => (
                <div key={p.kind} className="ipart">
                  <h3><span aria-hidden>{KIND_ICON[p.kind]}</span> {p.label}</h3>
                  {p.questions.map((q) => {
                    const now = picked(p.kind, q.key, q.picked);
                    return (
                      <div key={q.key} className="iq" role="group" aria-label={q.ask}>
                        <span className="ask">{q.ask}{q.why && <small> ({q.why})</small>}</span>
                        <span className="chips">{q.options.map((o) => {
                          const on = Array.isArray(now) ? now.includes(o) : now === o;
                          return <button key={o} type="button" className={`chip ${on ? "on" : ""}`} aria-pressed={on} disabled={busy || q.options.length === 1}
                            onClick={() => choose(p.kind, q.key, o, q.many, q.picked)}>{o}</button>;
                        })}</span>
                      </div>
                    );
                  })}
                  {p.kind === "deck" && <p className="quiet">{it.research_here ? "Our servers research it on the web and write it: no laptop needed. Every claim links to its source." : "An agent researches it with its own web search; every claim links to its source."}</p>}
                  {p.sandbox && <p className="quiet">Sandbox on our servers: <b>{p.sandbox.size}</b>, {p.sandbox.what}; {p.sandbox.note}.</p>}
                  {p.needs.length > 0 && <ul className="ineeds">{p.needs.map((n) => (
                    <li key={n.kind} className={n.connected ? "ok" : n.required ? "miss" : ""}>
                      <span>{n.connected ? "✓" : n.required ? "!" : "○"} {CONN[n.kind] || n.kind}</span>
                      <span className="quiet">{n.why}{!n.connected && !n.required ? " (optional)" : ""}</span>
                      {!n.connected && (it.can_connect ? <button type="button" className="plain" onClick={() => setConnect([n.kind])}>Connect</button>
                        : <span className="quiet">an admin connects it</span>)}
                    </li>
                  ))}</ul>}
                  <ol className="iplan">{p.plan.map((s) => <li key={s}>{s}</li>)}</ol>
                </div>
              ))}
              {it.model && (() => {
                const m = it.model.models[0];
                return <p className="quiet modeline">Runs on <b>{it.model.label}</b> ({m.model.split("/").pop()}): {m.credits}× credits
                  {m.week_tokens ? `, a plan week ≈ ${m.week_tokens.toLocaleString("en-IN")} tokens` : ""}
                  {m.extra_per_m != null ? `, past the plan ₹${Math.round(m.extra_per_m / 100).toLocaleString("en-IN")} per 1M tokens` : ""}.
                  {" "}Change it under Team → Model.</p>;
              })()}
              {it.missing.length > 0 && <p className="trouble">Before the work can run, connect {it.missing.map((m) => CONN[m] || m).join(" and ")}. You can still ask now.</p>}
              {measures.length > 0 && (
                <label>Where are the numbers now, and where should they be? <span className="opt">rough is fine</span>
                  <textarea rows={3} value={numbers} onChange={(e) => setNumbers(e.target.value)} disabled={busy}
                    placeholder={measures.map((m) => `${m}: now …, target …`).join("\n")} />
                  <small className="quiet">The team works as a top consulting firm would on this: the answer first, the baseline and the target, the value in rupees, quick wins in 30 days and a 90-day plan.</small>
                </label>
              )}
            </div>
          )}
          <div className="chips starters">{STARTERS.map((s) => <button key={s} type="button" className="chip" disabled={busy} onClick={() => setText(s)}>{s}</button>)}</div>
          <label className="pick"><input type="checkbox" checked={sim} disabled={busy} onChange={(e) => setSim(e.target.checked)} /><span>Simulate the launch first: 12 to 20 buyers, competitors and partners react over four rounds (the announcement, a month, a quarter, a year), and the answer is written from what happened. Separate agents play them when the laptop has a model set for the swarm. A rehearsal by models, not market data.</span></label>
          <div className="row end"><button className="go" disabled={busy || text.trim().length < 12} onClick={() => void send()}>{busy ? "Starting…" : "Start"}</button></div>
        </>)}
        {note && <p className="trouble" role="alert">{note}</p>}
        {connect && <Sheet title="Connect" onClose={() => setConnect(null)}><Connections only={connect} onChange={() => read(text)} /></Sheet>}
      </section>
      <Posts room={room} tick={tick} />
      <section className="block">
        <h2>Questions and answers</h2>
        {!d && <p className="quiet">One moment…</p>}
        {d && d.asked.length === 0 && <p className="quiet">Nothing has been asked yet.</p>}
        <ul className="rows tall">{(d?.asked || []).map((a) => (
          <li key={a.id}>
            <span className={`state ${(STATE[a.status] || ["", ""])[0]}`}>{(STATE[a.status] || ["", a.status])[1]}</span>
            <span className="grow"><b>{a.question.length > 220 ? a.question.slice(0, 218) + "…" : a.question}</b>
              <span className="because">#{a.id}{a.simulate ? ", with a simulation" : ""}, asked by <Who name={a.by} tag /> {ago(a.at)}{a.who && a.status !== "done" ? <> · with <Who name={a.who} /></> : null}</span>
              {a.says && <span className="because">{a.says}</span>}
              {a.led_to && <span className="because">Led to plan #{a.led_to}: the forward deployed engineer designs and plans it; you approve the plan under what waits for you.</span>}</span>
            {a.doc && d?.can && !a.led_to && !a.deck && <button className="go" disabled={busy} onClick={() => void build(a.id)}>Build this</button>}
            {a.sim && <button onClick={() => onDoc(a.sim as number)}>The simulation</button>}
            {a.doc && <button onClick={() => onDoc(a.doc as number)}>{a.deck ? "Read the deck" : "Read the answer"}</button>}
            {a.doc && <button onClick={() => { location.href = `/app/data/doc/${a.doc}/export?as=pptx`; }} title="The answer as a PowerPoint deck for your client">Deck</button>}
            {a.doc && <button onClick={() => { location.href = `/app/data/doc/${a.doc}/export?as=pdf`; }} title="The answer as a PDF">PDF</button>}
          </li>
        ))}</ul>
      </section>
    </div></section>
  );
}
