"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import type { Options, Picked } from "@/lib/api";
import Files from "@/components/Files";
import Sheet from "@/components/Sheet";

type Line = { text: string; state: "doing" | "done" | "failed" };

/** A project in one form: where its code lives, what to build, what to read first, who builds it. */
export default function NewProject({ onClose, onOpen }: { onClose: () => void; onOpen: (room: string) => void }) {
  const [opt, setOpt] = useState<Options | null>(null);
  const [name, setName] = useState("");
  const [repo, setRepo] = useState("");
  const [text, setText] = useState("");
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

  useEffect(() => {
    api.options().then((o) => { setOpt(o); setTeam(o.teams[0]?.key || ""); setLaptop(o.laptops[0] || ""); }).catch((e) => setNote(e.message));
  }, []);

  const nameOk = /^[A-Za-z0-9_.-]+$/.test(name), repoOk = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setNote("");
    const log: Line[] = [];
    const say = (t: string) => { log.push({ text: t, state: "doing" }); setLines([...log]); };
    const end = (ok: boolean, t?: string) => { const l = log[log.length - 1]; l.state = ok ? "done" : "failed"; if (t) l.text = t; setLines([...log]); };
    try {
      say(`Creating ${name}…`);
      const got = await api.newProject({ name, repo, team: who === "team" ? team : "", laptop: who === "team" ? laptop : "",
        max_agents: who === "hub" ? most : 0, ci });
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
        say("Asking for the design and a plan…");
        try {
          await api.start(got.room, text.trim(), ids, staged);
          end(true, staged ? "Started in stages: discovery first. Each stage ends at a gate you approve." : "The forward deployed engineer was asked for the design and a plan. Nothing starts until you approve them.");
        }
        catch (err) { end(false, `The plan was not asked for: ${(err as Error).message}`); }
      }
      if (log.every((l) => l.state === "done")) onOpen(got.room);
    } catch (err) {
      end(false, `${name} was not created: ${(err as Error).message}`);
    } finally { setBusy(false); }
  }

  return (
    <Sheet title="New project" onClose={onClose} busy={busy}>
      {made && !busy ? (
        <div className="stack">
          <ul className="steps-done">{lines.map((l, i) => <li key={i} className={l.state}>{l.text}</li>)}</ul>
          <p className="hint">The project is there. What did not happen can be done from the project: add a document under Documents, or ask for a plan in its chat.</p>
          <div className="row end"><button className="go" onClick={() => onOpen(made)}>Open {made}</button></div>
        </div>
      ) : (
        <form onSubmit={create} className="stack">
          <div className="two">
            <label>Name
              <input value={name} onChange={(e) => setName(e.target.value.replace(/\s+/g, "-"))} placeholder="shop" required disabled={busy}
                aria-invalid={!!name && !nameOk} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
              {name && !nameOk && <span className="bad">Letters, digits, dots, dashes and underscores only.</span>}
            </label>
            <label>GitHub repository
              <input value={repo} onChange={(e) => setRepo(e.target.value.trim().replace(/^https?:\/\/github\.com\//, "").replace(/\.git$/, ""))} placeholder="owner/name" required disabled={busy}
                aria-invalid={!!repo && !repoOk} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
              {repo && !repoOk && <span className="bad">Written owner/name, as in mahi80/shop.</span>}
            </label>
          </div>
          <label>What should it build?
            <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} disabled={busy}
              placeholder="A few lines are enough when the BRD says the rest. Leave it empty to only set the project up." />
          </label>
          <fieldset>
            <legend>Documents to read first <span className="opt">BRD, emails, notes</span></legend>
            {opt ? <Files picked={picked} onChange={setPicked} kinds={opt.kinds} maxMb={opt.upload_mb} disabled={busy} /> : <p className="quiet">One moment…</p>}
          </fieldset>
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
            <span>Run it in stages, with a gate you approve between each <small>Discovery, design, build, verify, release: each stage has its own tasks and what it must hand over. Without this, the forward deployed engineer writes one design and plan and the work starts when you approve them.</small></span></label>
          <label className="pick"><input type="checkbox" checked={ci} onChange={(e) => setCi(e.target.checked)} disabled={busy} /><span>A merge waits for CI to pass</span></label>
          {lines.length > 0 && <ul className="steps-done" role="status">{lines.map((l, i) => <li key={i} className={l.state}>{l.text}</li>)}</ul>}
          {note && <p className="trouble" role="alert">{note}</p>}
          <div className="row end">
            <button type="button" className="plain" onClick={onClose} disabled={busy}>Cancel</button>
            <button className="go" disabled={busy || !nameOk || !repoOk || picked.some((p) => !p.name.trim())}>{busy ? "Creating…" : "Create project"}</button>
          </div>
        </form>
      )}
    </Sheet>
  );
}
