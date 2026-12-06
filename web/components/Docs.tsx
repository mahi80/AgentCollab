"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Doc, type DocBrief } from "@/lib/api";
import { parse } from "@/components/Markdown";
import AddDoc from "@/components/AddDoc";
import Changes from "@/components/Changes";
import Sheet from "@/components/Sheet";

type Props = { room: string; tick: number; picked: number | null; onPick: (id: number) => void };

/** The project's documents: pick one on the left, read it in the middle, jump by its headings on the right. */
export default function Docs({ room, tick, picked, onPick }: Props) {
  const [list, setList] = useState<DocBrief[] | null>(null);
  const [version, setVersion] = useState<number | undefined>(undefined);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [at, setAt] = useState("");                    // the heading being read
  const [contents, setContents] = useState(false);     // the list of headings, on a narrow screen
  const page = useRef<HTMLElement>(null);
  const [adding, setAdding] = useState(false);
  const [again, setAgain] = useState(0);
  const [draft, setDraft] = useState<string | null>(null);     // the text being edited, when it is
  const [summary, setSummary] = useState("");
  const [look, setLook] = useState(false);                     // the draft as it will read
  const [saving, setSaving] = useState(false);
  const [diffOf, setDiffOf] = useState<number | null>(null);
  const [design, setDesign] = useState<string | null>(null);   // what to look at, while asking for the design
  const [told, setTold] = useState("");

  const open = picked ?? list?.[0]?.id ?? null;
  const brief = list?.find((d) => d.id === open) || null;
  const current = brief?.version ?? null;

  useEffect(() => {
    api.docs(room).then((d) => { setList(d.docs); setNote(""); }).catch((e) => setNote(e.message));
  }, [room, tick, again]);

  useEffect(() => { setVersion(undefined); setContents(false); setDraft(null); setLook(false); }, [open]);

  useEffect(() => {                                    // a new current version is read as soon as there is one
    if (open == null) return;
    let off = false;
    setBusy(true);
    api.doc(open, version)
      .then((d) => { if (off) return; setDoc((was) => { if (was?.id !== d.id) page.current?.scrollTo({ top: 0 }); return d; }); setNote(""); })
      .catch((e) => { if (!off) setNote(e.message); })
      .finally(() => { if (!off) setBusy(false); });
    return () => { off = true; };
  }, [open, version, current, again]);

  const made = useMemo(() => (doc ? parse(draft !== null && look ? draft : doc.text, room) : null), [doc, room, draft, look]);
  const loadDiff = useCallback(() => api.docDiff(open!, diffOf || undefined), [open, diffOf]);

  async function save() {
    if (open == null || draft === null) return;
    setSaving(true); setNote("");
    try {
      const got = await api.editDoc(open, draft, summary);
      setDraft(null); setSummary(""); setLook(false); setVersion(got.waits ? got.version : undefined); setAgain((n) => n + 1);
    } catch (e) { setNote((e as Error).message); } finally { setSaving(false); }
  }
  const heads = useMemo(() => (made ? made.headings.filter((h) => h.level <= 3) : []), [made]);

  useEffect(() => {
    const el = page.current;
    if (!el || heads.length < 2) return;
    const see = () => {
      let on = heads[0].id;
      for (const h of heads) { const n = document.getElementById(h.id); if (n && n.offsetTop - el.scrollTop <= 96) on = h.id; }
      setAt(on);
    };
    see();
    el.addEventListener("scroll", see, { passive: true });
    return () => el.removeEventListener("scroll", see);
  }, [heads]);

  const jump = (id: string) => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    document.getElementById(id)?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
    setContents(false);
  };

  const shown = doc && doc.id === open ? doc : null;
  const reading = shown?.versions.find((v) => v.version === version);

  return (
    <section className="docs" aria-label={`Documents of ${room}`}>
      <nav className="doclist" aria-label="Documents">
        <button className="adddoc" onClick={() => setAdding(true)}>Add document</button>
        <button className="adddoc" onClick={() => setDesign("")}>Ask for the design</button>
        {list === null && !note && <p className="quiet">Fetching the documents…</p>}
        {list && list.length === 0 && <p className="quiet">No documents yet. Add the BRD, emails or notes; the forward deployed engineer writes the design with the first plan.</p>}
        {list && list.map((d) => (
          <button key={d.id} className={open === d.id ? "on" : ""} aria-current={open === d.id ? "page" : undefined} onClick={() => onPick(d.id)}>
            <span className="dname">{d.name}</span>
            <span className="dmeta">{d.design ? "Design" : d.kind}{d.at ? `, ${ago(d.at)}` : ""}</span>
            {d.proposed > 0 && <span className="dnew">{d.proposed} new to review</span>}
          </button>
        ))}
      </nav>
      <article className={`doc ${busy ? "busy" : ""}`} ref={page} aria-busy={busy}>
        {note && (
          <p className="trouble" role="alert">{note}{" "}
            <button className="again" onClick={() => { setNote(""); setList(null); api.docs(room).then((d) => setList(d.docs)).catch((e) => setNote(e.message)); }}>Try again</button></p>
        )}
        {open != null && !shown && !note && <div className="skeleton" role="status" aria-label="Opening the document"><i /><i /><i /><i /></div>}
        {shown && made && (
          <div className={`read ${heads.length > 2 ? "with-toc" : ""}`}>
            <header className="dochead">
              <h2>{shown.name}</h2>
              <p className="docmeta">
                {brief?.design ? "Design document" : "Document"}
                {brief?.version ? `, version ${version ?? brief.version}` : ""}
                {brief?.by && !version ? `, by ${brief.by}` : ""}{brief?.at && !version ? `, ${ago(brief.at)}` : ""}
              </p>
              <div className="doctools">
                {shown.versions.length > 1 && (
                  <label>Version{" "}
                    <select value={version ?? ""} onChange={(e) => setVersion(e.target.value ? Number(e.target.value) : undefined)}>
                      <option value="">Current</option>
                      {shown.versions.slice().reverse().map((v) => <option key={v.version} value={v.version}>{v.version}, {v.status}, by {v.by}</option>)}
                    </select>
                  </label>
                )}
                {shown.versions.length > 1 && draft === null && <button className="edit" onClick={() => setDiffOf(version ?? shown.version ?? 0)}>What changed</button>}
                {draft === null && !brief?.design && ["brd", "spec", "email", "notes", "doc"].includes(shown.kind) && (
                  <button className="edit" title="Ask the forward deployed engineer what this version changes in the planned work"
                    onClick={() => { setTold(""); api.askChange(shown.id).then(() => setTold("The forward deployed engineer was asked what this changes. Its answer comes under what waits for you.")).catch((e) => setTold(e.message)); }}>What does it change?</button>
                )}
                {shown.can_edit && draft === null && <button className="edit" onClick={() => { setDraft(shown.text); setLook(false); }}>Edit</button>}
                {shown.text.trim() && draft === null && <>
                  <button className="edit" title="This version as a PowerPoint deck" onClick={() => { location.href = `/app/data/doc/${shown.id}/export?as=pptx${version ? `&version=${version}` : ""}`; }}>Deck</button>
                  <button className="edit" title="This version as a PDF" onClick={() => { location.href = `/app/data/doc/${shown.id}/export?as=pdf${version ? `&version=${version}` : ""}`; }}>PDF</button>
                </>}
              </div>
              {told && <p className="older" role="status">{told} <button onClick={() => setTold("")}>Dismiss</button></p>}
              {reading && reading.status !== "current" && (
                <p className="older">You are reading version {reading.version} ({reading.status}).{" "}
                  <button onClick={() => setVersion(undefined)}>Read the current one</button></p>
              )}
            </header>
            {heads.length > 2 && (
              <nav className={`toc ${contents ? "open" : ""}`} aria-label="On this page">
                <button className="tocbtn" onClick={() => setContents(!contents)} aria-expanded={contents}>On this page <span aria-hidden="true">{contents ? "−" : "+"}</span></button>
                <p className="toctitle">On this page</p>
                <ol>{heads.map((h) => (
                  <li key={h.id} className={`l${h.level} ${at === h.id ? "on" : ""}`}>
                    <a href={`#${h.id}`} aria-current={at === h.id ? "location" : undefined} onClick={(e) => { e.preventDefault(); jump(h.id); }}>{h.text}</a>
                  </li>
                ))}</ol>
              </nav>
            )}
            {draft !== null && (
              <div className="editor">
                <div className="edbar">
                  <div className="seg" role="radiogroup" aria-label="Write or read the draft">
                    <button type="button" role="radio" aria-checked={!look} className={!look ? "on" : ""} onClick={() => setLook(false)}>Write</button>
                    <button type="button" role="radio" aria-checked={look} className={look ? "on" : ""} onClick={() => setLook(true)}>Read it</button>
                  </div>
                  <label className="sr" htmlFor="edsum">What you changed, in a line</label>
                  <input id="edsum" value={summary} onChange={(e) => setSummary(e.target.value)} placeholder="What you changed, in a line" disabled={saving} />
                  <button className="plain" onClick={() => { setDraft(null); setLook(false); }} disabled={saving}>Discard</button>
                  <button className="go" onClick={() => void save()} disabled={saving || !draft.trim() || draft === shown.text}>{saving ? "Saving…" : "Save as a new version"}</button>
                </div>
                {!look && (<>
                  <label className="sr" htmlFor="edtext">The document's text, in Markdown</label>
                  <textarea id="edtext" value={draft} onChange={(e) => setDraft(e.target.value)} spellCheck disabled={saving} />
                </>)}
              </div>
            )}
            {(draft === null || look) && <div className="body">{made.body}</div>}
          </div>
        )}
      </article>
      {diffOf !== null && open != null && <Changes title={`${shown?.name || "Document"}: what changed`} load={loadDiff} onClose={() => setDiffOf(null)} />}
      {design !== null && (
        <Sheet title={`Ask for the design of ${room}`} onClose={() => setDesign(null)}>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); const what = design; api.askDesign(room, what).then(() => { setDesign(null); setTold("The forward deployed engineer was asked for the design. Its three documents come to you to approve."); }).catch((err) => setNote(err.message)); }}>
            <p className="hint">The forward deployed engineer writes or rewrites the three design documents (architecture, tech stack, low-level design) from the code as it stands. You approve them before they count.</p>
            <label>What should it look at or change? <span className="opt">optional</span>
              <textarea rows={4} value={design} onChange={(e) => setDesign(e.target.value)} placeholder="As in: we moved to PostgreSQL, redraw the data flow" /></label>
            {note && <p className="trouble" role="alert">{note}</p>}
            <div className="row end"><button type="button" className="plain" onClick={() => setDesign(null)}>Cancel</button><button className="go">Ask the forward deployed engineer</button></div>
          </form>
        </Sheet>
      )}
      {adding && <AddDoc room={room} onClose={() => setAdding(false)} onAdded={(id) => { setAdding(false); setAgain((n) => n + 1); if (id) onPick(id); }} />}
    </section>
  );
}
