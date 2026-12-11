"use client";

import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import type { Intake, IntakeAnswers, Options, Picked } from "@/lib/api";
import Files from "@/components/Files";
import Sheet from "@/components/Sheet";

type Line = { text: string; state: "doing" | "done" | "failed" };
type Kind = "software" | "deck" | "campaign" | "advice";

const KINDS: { key: Kind; label: string; hint: string }[] = [
  { key: "software", label: "Build software", hint: "An app, an API, a pipeline: code in a repository" },
  { key: "deck", label: "Research and a deck", hint: "Sources with citations, then slides or a PDF" },
  { key: "campaign", label: "A social campaign", hint: "Posts drafted for you; each waits for your yes" },
  { key: "advice", label: "A consulting answer", hint: "A question worked out: options, costs, a recommendation" },
];
const PLACEHOLDER: Record<Kind, string> = {
  software: "What should it do, for whom? e.g. A booking app for a clinic chain: patients book and pay by UPI, staff see the day's list, WhatsApp reminders.",
  deck: "What should the research answer, for whom? e.g. The GLP-1 market in India: size, players, pricing, what it means for our client's launch.",
  campaign: "What is it for, and about what? e.g. A launch week for our clinic booking app on LinkedIn and Instagram.",
  advice: "What must be decided? e.g. Should our client build its own claims platform or buy one, and what would each cost over three years?",
};
// a start for someone who does not know how to put it: improvement work in the areas consultants are asked for most
const STARTERS: { label: string; kind: Kind; text: string }[] = [
  { label: "Faster month-end close", kind: "advice", text: "Our month-end close takes 12 days, mostly reconciliations in Excel next to SAP. We want it in 5 days with fewer manual journals." },
  { label: "Lower UFG in a city gas network", kind: "advice", text: "Unaccounted-for gas in our city gas network is around 4%. Find where it is lost (metering, leaks, billing) and how to bring it under 2%." },
  { label: "Faster PNG connections", kind: "software", text: "New domestic PNG connections take 45 days from application to gas-in. Build a tracker for applications, site surveys and installation so it takes 15." },
  { label: "Fewer stockouts, less inventory", kind: "advice", text: "Our distributors run out of fast movers while slow ones pile up. Improve forecasting and replenishment: better OTIF with fewer inventory days." },
  { label: "See and control spend", kind: "software", text: "We cannot see what we spend by supplier and category, and people buy outside contracts. Build a spend dashboard and show where to save." },
  { label: "Cut AT&C losses at a discom", kind: "advice", text: "Our discom's AT&C losses are 22% and collection efficiency is 85%. Find where the losses are by feeder and how to get under 15% in a year." },
  { label: "Fewer people leaving", kind: "advice", text: "Attrition in our operations team is 45%, mostly in the first six months, and hiring takes 40 days. Find why and what to change." },
  { label: "Faster batch release", kind: "advice", text: "Batch release at our formulation plant takes 20 days and deviations keep coming back before our USFDA audit. Cut release to 10 days and get audit-ready." },
  { label: "Faster loan approvals", kind: "advice", text: "Loans take 9 days from application to disbursal and many customers drop off during KYC. Get it to 2 days without raising credit risk." },
  { label: "Raise OEE on a line", kind: "advice", text: "OEE on our press line is 55%, with long changeovers and 6% scrap. Find the biggest losses and get it to 70%." },
  { label: "A board deck on a market", kind: "deck", text: "Deep research on the GLP-1 market in India: size, players, pricing and what it means for our client's launch, in a 10-slide deck for the board." },
];
const slug = (s: string) => s.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

/** A project from a brief: the kind of work, for whom, what it must do, the questions that kind of work and the
 * client's industry raise, a fuller brief drafted on request; then documents, and who builds it. */
export default function NewProject({ onClose, onOpen }: { onClose: () => void; onOpen: (room: string) => void }) {
  const [opt, setOpt] = useState<Options | null>(null);
  const [kind, setKind] = useState<Kind | "">("");
  const [name, setName] = useState("");
  const [named, setNamed] = useState(false);       // the person typed the name: the client's no longer fills it
  const [client, setClient] = useState("");
  const [repo, setRepo] = useState("");
  const [newRepo, setNewRepo] = useState(false);   // make a private repository on their GitHub for it
  const [text, setText] = useState("");
  const [success, setSuccess] = useState("");
  const [outScope, setOutScope] = useState("");
  const [domain, setDomain] = useState("");        // the area of improvement the person picked, over what was read
  const [numbers, setNumbers] = useState("");
  const [it, setIt] = useState<Intake & { can_draft?: boolean } | null>(null);
  const [answers, setAnswers] = useState<IntakeAnswers>({});
  const [draft, setDraft] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [who, setWho] = useState<"hub" | "team" | "later">("hub");
  const [most, setMost] = useState(4);
  const [team, setTeam] = useState("");
  const [laptop, setLaptop] = useState("");
  const [ci, setCi] = useState(true);
  const [staged, setStaged] = useState(true);
  const [busy, setBusy] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [note, setNote] = useState("");
  const [made, setMade] = useState("");            // the project exists: whatever failed after, it can be opened
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    api.options().then((o) => { setOpt(o); setTeam(o.teams[0]?.key || ""); setLaptop(o.laptops[0] || ""); }).catch((e) => setNote(e.message));
  }, []);
  // the questions follow the words and the kind, a moment after the typing stops
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current);
    if (text.trim().length < 12 && !kind) { setIt(null); return; }
    timer.current = setTimeout(() => {
      api.newIntake(text.trim() || KINDS.find((k) => k.key === kind)?.label || "", kind, domain).then(setIt).catch(() => setIt(null));
    }, 600);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [text, kind, domain]);

  const read = (it?.kinds[0] || "software") as Kind;
  const work: Kind = kind || read;
  const software = work === "software";
  const nameOk = /^[A-Za-z0-9_.-]+$/.test(name), repoOk = newRepo || !repo || /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo);

  const now = (k: string, key: string, def: string | string[]) => answers[k]?.[key] ?? def;
  // improvement work: the measures picked, for "where they are now, and where they should be"
  const mq = it?.parts[0]?.questions.find((q) => q.key === "measure");
  const measures: string[] = mq ? ([] as string[]).concat(now(it!.parts[0].kind, "measure", mq.picked)) : [];
  const choose = (k: string, key: string, o: string, many: boolean, def: string | string[]) => {
    if (key === "domain") setDomain(o);
    setAnswers((a) => {
      const was = a[k]?.[key] ?? def;
      let next: string | string[] = o;
      if (many) {
        const list = Array.isArray(was) ? was : [was];
        next = list.includes(o) ? list.filter((x) => x !== o) : [...list.filter((x) => x !== "None that I know of" && x !== "Nothing yet"), o];
        if (o === "None that I know of" || o === "Nothing yet") next = [o];
        if (!next.length) next = def;
      }
      return { ...a, [k]: { ...(a[k] || {}), [key]: next } };
    });
  };

  /** What the agent reads: the words, the client, what success is and is not, the settled answers, the brief. */
  function whole(): string {
    const out = [text.trim()];
    if (client.trim()) out.push(`Client: ${client.trim()}`);
    if (success.trim()) out.push(`Success looks like: ${success.trim()}`);
    if (outScope.trim()) out.push(`Out of scope: ${outScope.trim()}`);
    if (numbers.trim()) out.push(`The numbers, now and the target: ${numbers.trim()}`);
    if (it && (software || measures.length)) {
      out.push("Settled at the start:");
      for (const p of it.parts) for (const q of p.questions) {
        const v = now(p.kind, q.key, q.picked);
        out.push(`- ${q.ask} ${Array.isArray(v) ? v.join(", ") : v}`);
      }
    }
    if (draft.trim()) out.push("", "The brief:", draft.trim());
    return out.join("\n");
  }

  async function writeBrief() {
    setDrafting(true); setNote("");
    try { setDraft((await api.draftBrief(text.trim(), kind, client.trim(), answers, domain, numbers.trim())).brief); }
    catch (e) { setNote((e as Error).message); } finally { setDrafting(false); }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setNote("");
    const log: Line[] = [];
    const say = (t: string) => { log.push({ text: t, state: "doing" }); setLines([...log]); };
    const end = (ok: boolean, t?: string) => { const l = log[log.length - 1]; l.state = ok ? "done" : "failed"; if (t) l.text = t; setLines([...log]); };
    try {
      say(software && newRepo ? `Making a private repository and ${name}…` : `Creating ${name}…`);
      const got = await api.newProject({ name, repo: software && !newRepo ? repo : "", new_repo: software && newRepo, about: text.split("\n")[0].slice(0, 200), team: software && who === "team" ? team : "",
        laptop: software && who === "team" ? laptop : "", max_agents: !software || who === "hub" ? most : 0, ci });
      setMade(got.room);
      end(true, got.done.join(". ") + ".");
      for (const n of got.notes) { log.push({ text: n, state: "failed" }); setLines([...log]); }
      const ids: number[] = [];
      for (const p of picked) {
        say(`Adding ${p.name}…`);
        try { ids.push((await api.addDoc(got.room, p)).id); end(true, `${p.name} added.`); }
        catch (err) { end(false, `${p.name} was not added: ${(err as Error).message}`); }
      }
      if (text.trim()) {
        if (software) {
          say("Asking for the design and a plan…");
          try {
            await api.start(got.room, whole(), ids, staged);
            end(true, staged ? "Started in stages: discovery first. Each stage ends at a gate you approve." : "The forward deployed engineer was asked for the design and a plan. Nothing starts until you approve them.");
          } catch (err) { end(false, `The plan was not asked for: ${(err as Error).message}`); }
        } else {
          say(work === "deck" ? "Starting the research…" : work === "campaign" ? "Asking for the campaign…" : "Asking for the answer…");
          try {
            const t = await api.askConsult(got.room, whole(), false, api.shown(it, answers), kind);
            end(true, work === "campaign" ? `Started #${t.id}: the posts are drafted, and each waits for your approval under Posts.`
              : `Started #${t.id}: it appears under Consult, and the result is kept under Documents.`);
          } catch (err) { end(false, `It was not started: ${(err as Error).message}`); }
        }
      }
      if (log.every((l) => l.state === "done")) onOpen(got.room);
    } catch (err) {
      end(false, `${name} was not created: ${(err as Error).message}`);
    } finally { setBusy(false); }
  }

  return (
    <Sheet title="New project" onClose={onClose} busy={busy} wide>
      {made && !busy ? (
        <div className="stack">
          <ul className="steps-done">{lines.map((l, i) => <li key={i} className={l.state}>{l.text}</li>)}</ul>
          <p className="hint">The project is there. What did not happen can be done from the project: add a document under Documents, or ask in its chat.</p>
          <div className="row end"><button className="go" onClick={() => onOpen(made)}>Open {made}</button></div>
        </div>
      ) : (
        <form onSubmit={create} className="newproj">
          <div className="np-main stack">
            <fieldset>
              <legend>What kind of work</legend>
              <div className="np-kinds" role="radiogroup" aria-label="Kind of work">
                {KINDS.map((k) => (
                  <button key={k.key} type="button" role="radio" aria-checked={work === k.key} className={`np-kind ${work === k.key ? "on" : ""}`}
                    onClick={() => setKind(k.key)} disabled={busy}>
                    <b>{k.label}</b><small>{k.hint}</small>
                  </button>
                ))}
              </div>
              {!kind && it && <p className="quiet">{it.heard} Pick another if that is wrong.</p>}
            </fieldset>
            <div className="two">
              <label>Client or project
                <input value={client} onChange={(e) => { setClient(e.target.value); if (!named) setName(slug(e.target.value)); }} placeholder="Zydus Lifesciences" disabled={busy} />
              </label>
              <label>Short name
                <input value={name} onChange={(e) => { setNamed(true); setName(e.target.value.replace(/\s+/g, "-")); }} placeholder="zydus-glp1" required disabled={busy}
                  aria-invalid={!!name && !nameOk} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
                {name && !nameOk ? <span className="bad">Letters, digits, dots, dashes and underscores only.</span> : <small className="quiet">Its room and address in the hub.</small>}
              </label>
            </div>
            {software && (
              <div className="repo-choice">
                {opt?.github && (
                  <label className="pick"><input type="checkbox" checked={newRepo} onChange={(e) => setNewRepo(e.target.checked)} disabled={busy} />
                    <span>Create a new private repository for it <small>Made on your GitHub as {name || "its short name"}, and the agents can work in it straight away.</small></span></label>
                )}
                {!newRepo && (
                  <label>{opt?.github ? "Or use a repository you have" : "GitHub repository"} <span className="opt">optional: add it later</span>
                    <input value={repo} onChange={(e) => setRepo(e.target.value.trim().replace(/^https?:\/\/github\.com\//, "").replace(/\.git$/, ""))} placeholder="owner/name" disabled={busy}
                      aria-invalid={!repoOk} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
                    {!repoOk ? <span className="bad">Written owner/name, as in mahi80/shop.</span>
                      : !opt?.github && <small className="quiet">Connect GitHub on your workspace list and the hub can make one for you.</small>}
                  </label>
                )}
              </div>
            )}
            <label>{software ? "What should it build?" : work === "deck" ? "What should the research answer?" : work === "campaign" ? "What is the campaign for?" : "What must be decided?"}
              <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} disabled={busy} placeholder={PLACEHOLDER[work]} />
            </label>
            {!text.trim() && (
              <div className="row starters" aria-label="Examples to start from">
                <small className="quiet">Not sure how to put it? Start from one:</small>
                {STARTERS.map((x) => <button key={x.label} type="button" className="chip" onClick={() => { setText(x.text); setKind(x.kind); }}>{x.label}</button>)}
              </div>
            )}
            <div className="two">
              <label>Success looks like <span className="opt">optional</span>
                <input value={success} onChange={(e) => setSuccess(e.target.value)} disabled={busy}
                  placeholder={software ? "Clinics take 80% of bookings online by March" : work === "deck" ? "The board approves the launch budget" : work === "campaign" ? "50 demo requests in a month" : "A decision the client can defend"} />
              </label>
              <label>Out of scope <span className="opt">optional</span>
                <input value={outScope} onChange={(e) => setOutScope(e.target.value)} disabled={busy} placeholder={software ? "No mobile app in the first release" : "No pricing for markets outside India"} />
              </label>
            </div>
            {it && it.parts.length > 0 && (
              <fieldset className="np-questions">
                <legend>Settle the details <span className="opt">picked from what you wrote; change what is wrong</span></legend>
                {it.parts.map((p) => (
                  <div key={p.kind}>
                    {it.parts.length > 1 && <h3>{p.label}</h3>}
                    {p.questions.map((q) => {
                      const v = now(p.kind, q.key, q.picked);
                      return (
                        <div key={q.key} className="iq" role="group" aria-label={q.ask}>
                          <span className="ask">{q.ask}{q.why && <small> ({q.why})</small>}</span>
                          <span className="chips">{q.options.map((o) => {
                            const on = Array.isArray(v) ? v.includes(o) : v === o;
                            return <button key={o} type="button" className={`chip ${on ? "on" : ""}`} aria-pressed={on} disabled={busy || q.options.length === 1}
                              onClick={() => choose(p.kind, q.key, o, q.many, q.picked)}>{o}</button>;
                          })}</span>
                        </div>
                      );
                    })}
                  </div>
                ))}
              </fieldset>
            )}
            {measures.length > 0 && (
              <label>Where are the numbers now, and where should they be? <span className="opt">rough is fine</span>
                <textarea rows={3} value={numbers} onChange={(e) => setNumbers(e.target.value)} disabled={busy}
                  placeholder={measures.map((m) => `${m}: now …, target …`).join("\n")} />
                <small className="quiet">The team measures these before and after, and works out what the change is worth.</small>
              </label>
            )}
            <fieldset>
              <legend>The brief <span className="opt">{it?.can_draft ? "a full one, drafted from the above for you to edit" : "optional: anything more the team should know"}</span></legend>
              {it?.can_draft && (
                <div className="row">
                  <button type="button" onClick={() => void writeBrief()} disabled={busy || drafting || text.trim().length < 12}>
                    {drafting ? "Drafting…" : draft ? "Draft it again" : "Draft the brief"}</button>
                  <small className="quiet">Goal, users, must-haves, acceptance criteria, assumptions, risks and questions for the client. It uses a few credits.</small>
                </div>
              )}
              <textarea rows={draft ? 14 : 3} value={draft} onChange={(e) => setDraft(e.target.value)} disabled={busy || drafting}
                placeholder="Must-haves, users, constraints, what the client already has…" aria-label="The brief" />
            </fieldset>
          </div>
          <aside className="np-side stack">
            <fieldset>
              <legend>Documents to read first <span className="opt">BRD, emails, notes, data</span></legend>
              {opt ? <Files picked={picked} onChange={setPicked} kinds={opt.kinds} maxMb={opt.upload_mb} disabled={busy} /> : <p className="quiet">One moment…</p>}
            </fieldset>
            {software ? (<>
              <fieldset>
                <legend>Who builds it</legend>
                <label className="pick"><input type="radio" name="who" checked={who === "hub"} onChange={() => setWho("hub")} disabled={busy} />
                  <span>The hub runs the agents it needs, up to{" "}
                    <input type="number" min={1} max={16} value={most} onChange={(e) => setMost(Math.max(1, Math.min(16, Number(e.target.value) || 1)))} disabled={busy || who !== "hub"} aria-label="Agents at once" />{" "}
                    at once <small>It starts with a forward deployed engineer, on any laptop that accepts work and has a clone of the repository.</small></span></label>
                <label className="pick"><input type="radio" name="who" checked={who === "team"} onChange={() => setWho("team")} disabled={busy || !opt || !opt.laptops.length || !opt.teams.length} />
                  <span>A ready-made team{" "}
                    {opt && opt.laptops.length > 0 ? (<>
                      <select value={team} onChange={(e) => setTeam(e.target.value)} disabled={busy || who !== "team"} aria-label="Team">
                        {opt.teams.map((t) => <option key={t.key} value={t.key}>{t.title}, {t.agents} agents</option>)}</select>{" "}on{" "}
                      <select value={laptop} onChange={(e) => setLaptop(e.target.value)} disabled={busy || who !== "team"} aria-label="Laptop">
                        {opt.laptops.map((l) => <option key={l}>{l}</option>)}</select>
                    </>) : <small>None of your laptops is reporting now, so there is nowhere to start one.</small>}</span></label>
                <label className="pick"><input type="radio" name="who" checked={who === "later"} onChange={() => setWho("later")} disabled={busy} />
                  <span>Decide later</span></label>
              </fieldset>
              <label className="pick"><input type="checkbox" checked={staged} onChange={(e) => setStaged(e.target.checked)} disabled={busy} />
                <span>Run it in stages, with a gate you approve between each <small>Discovery, design, build, verify, release: each stage has its own tasks and what it must hand over.</small></span></label>
              <label className="pick"><input type="checkbox" checked={ci} onChange={(e) => setCi(e.target.checked)} disabled={busy} /><span>A merge waits for CI to pass</span></label>
            </>) : (
              <p className="hint">{work === "deck" ? "The research runs on our servers: no laptop needed. Every claim links to its source, and the deck is kept under Documents."
                : work === "campaign" ? "The posts are drafted with a picture for Instagram. Nothing is posted until you approve each one under Posts."
                : "The forward deployed engineer works it out as a consultant would: options, costs, risks and a recommendation, kept under Documents."}</p>
            )}
            {lines.length > 0 && <ul className="steps-done" role="status">{lines.map((l, i) => <li key={i} className={l.state}>{l.text}</li>)}</ul>}
            {note && <p className="trouble" role="alert">{note}</p>}
            <div className="row end">
              <button type="button" className="plain" onClick={onClose} disabled={busy}>Cancel</button>
              <button className="go" disabled={busy || !nameOk || !repoOk || picked.some((p) => !p.name.trim())}>{busy ? "Creating…" : text.trim() ? "Create and start" : "Create project"}</button>
            </div>
          </aside>
        </form>
      )}
    </Sheet>
  );
}
