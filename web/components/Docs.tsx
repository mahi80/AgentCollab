"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Doc, type DocBrief } from "@/lib/api";
import { parse } from "@/components/Markdown";
import AddDoc from "@/components/AddDoc";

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

  const open = picked ?? list?.[0]?.id ?? null;
  const brief = list?.find((d) => d.id === open) || null;
  const current = brief?.version ?? null;

  useEffect(() => {
    api.docs(room).then((d) => { setList(d.docs); setNote(""); }).catch((e) => setNote(e.message));
  }, [room, tick, again]);

  useEffect(() => { setVersion(undefined); setContents(false); }, [open]);

  useEffect(() => {                                    // a new current version is read as soon as there is one
    if (open == null) return;
    let off = false;
    setBusy(true);
    api.doc(open, version)
      .then((d) => { if (off) return; setDoc((was) => { if (was?.id !== d.id) page.current?.scrollTo({ top: 0 }); return d; }); setNote(""); })
      .catch((e) => { if (!off) setNote(e.message); })
      .finally(() => { if (!off) setBusy(false); });
    return () => { off = true; };
  }, [open, version, current]);

  const made = useMemo(() => (doc ? parse(doc.text, room) : null), [doc, room]);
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
        {list === null && !note && <p className="quiet">Fetching the documents…</p>}
        {list && list.length === 0 && <p className="quiet">No documents yet. Add the BRD, emails or notes; the architect writes the design with the first plan.</p>}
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
                <a className="edit" href={`/?room=${encodeURIComponent(room)}&tab=docs`}>Edit or review</a>
              </div>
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
            <div className="body">{made.body}</div>
          </div>
        )}
      </article>
      {adding && <AddDoc room={room} onClose={() => setAdding(false)} onAdded={(id) => { setAdding(false); setAgain((n) => n + 1); if (id) onPick(id); }} />}
    </section>
  );
}
