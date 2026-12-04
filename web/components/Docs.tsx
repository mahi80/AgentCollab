"use client";

import { useEffect, useState, type ReactNode } from "react";
import * as api from "@/lib/api";
import { ago, type Doc, type DocBrief } from "@/lib/api";
import { draw } from "@/lib/diagram";

function Diagram({ code, room }: { code: string; room: string }) {
  const [got, setGot] = useState<{ svg?: string; width?: number; height?: number; error?: string } | null>(null);
  useEffect(() => { let off = false; draw(code).then((d) => { if (!off) setGot(d); }); return () => { off = true; }; }, [code]);
  if (got?.svg) {
    return (
      <figure className="diagram drawn">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img alt={`Diagram: ${code.trim().split("\n")[0].slice(0, 80)}`} width={got.width} height={got.height}
          src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(got.svg)}`} />
      </figure>
    );
  }
  return (
    <figure className="diagram">
      <figcaption>{got?.error ? `This diagram could not be drawn (${got.error}). Its text:` : "Drawing the diagram…"}
        {got?.error && <> <a href={`/?room=${encodeURIComponent(room)}&tab=docs`}>Open in the classic view</a></>}</figcaption>
      <pre>{code}</pre>
    </figure>
  );
}

/** A document's text as headings, lists, paragraphs and code. Built as elements, never as markup: what an agent
 *  wrote is shown, not run. A diagram is drawn by the hub's sealed frame and shown as a picture. */
function Body({ text, room }: { text: string; room: string }) {
  const out: ReactNode[] = [];
  const lines = text.split("\n");
  let list: string[] = [], para: string[] = [];
  const inline = (s: string, k: number) => s.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((p, i) =>
    p.startsWith("`") ? <code key={`${k}-${i}`}>{p.slice(1, -1)}</code>
      : p.startsWith("**") ? <b key={`${k}-${i}`}>{p.slice(2, -2)}</b> : p);
  const flush = (k: number) => {
    if (para.length) { out.push(<p key={`p${k}`}>{inline(para.join(" "), k)}</p>); para = []; }
    if (list.length) { out.push(<ul key={`u${k}`}>{list.map((x, i) => <li key={i}>{inline(x, k * 1000 + i)}</li>)}</ul>); list = []; }
  };
  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    const fence = ln.match(/^```(\w*)/);
    if (fence) {
      flush(i);
      const code: string[] = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      out.push(fence[1] === "mermaid" ? <Diagram key={`d${i}`} code={code.join("\n")} room={room} />
        : <pre key={`c${i}`}>{code.join("\n")}</pre>);
      continue;
    }
    const h = ln.match(/^(#{1,4})\s+(.*)/);
    if (h) { flush(i); const T = (`h${Math.min(4, h[1].length + 1)}`) as "h2" | "h3" | "h4"; out.push(<T key={`h${i}`}>{h[2]}</T>); continue; }
    const li = ln.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (li) { if (para.length) flush(i); list.push(li[1]); continue; }
    if (!ln.trim()) { flush(i); continue; }
    if (list.length) flush(i);
    para.push(ln.trim());
  }
  flush(lines.length);
  return <div className="body">{out}</div>;
}

export default function Docs({ room, tick }: { room: string; tick: number }) {
  const [list, setList] = useState<DocBrief[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [version, setVersion] = useState<number | undefined>(undefined);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [note, setNote] = useState("");

  useEffect(() => {
    api.docs(room).then((d) => { setList(d.docs); setOpen((o) => o ?? (d.docs[0]?.id ?? null)); }).catch((e) => setNote(e.message));
  }, [room, tick]);
  useEffect(() => {
    if (open == null) return;
    setDoc(null);
    api.doc(open, version).then(setDoc).catch((e) => setNote(e.message));
  }, [open, version]);

  return (
    <section className="docs" aria-label={`Documents of ${room}`}>
      <nav className="doclist" aria-label="Documents">
        {list === null && <p className="quiet">Fetching the documents…</p>}
        {list && list.length === 0 && <p className="quiet">No documents yet. The architect writes the design with the first plan; you can add a brief in the classic view.</p>}
        {list && list.map((d) => (
          <button key={d.id} className={open === d.id ? "on" : ""} aria-current={open === d.id ? "page" : undefined}
            onClick={() => { setOpen(d.id); setVersion(undefined); }}>
            <span className="dname">{d.name}</span>
            <span className="dmeta">{d.design ? "design" : d.kind}, version {d.version ?? "none"}{d.at ? `, ${ago(d.at)}` : ""}</span>
            {d.proposed > 0 && <span className="dnew">{d.proposed} new version{d.proposed === 1 ? "" : "s"} to look at</span>}
          </button>
        ))}
      </nav>
      <article className="doc">
        {note && <p className="trouble" role="alert">{note}</p>}
        {open != null && !doc && !note && <p className="quiet">Opening the document…</p>}
        {doc && (<>
          <header>
            <h2>{doc.name}</h2>
            {doc.versions.length > 1 && (
              <label>Version <select value={version ?? ""} onChange={(e) => setVersion(e.target.value ? Number(e.target.value) : undefined)}>
                <option value="">current</option>
                {doc.versions.map((v) => <option key={v.version} value={v.version}>{v.version} ({v.status}, {v.by})</option>)}
              </select></label>
            )}
            <a href={`/?room=${encodeURIComponent(room)}&tab=docs`}>Edit or review it in the classic view</a>
          </header>
          <Body text={doc.text} room={room} />
        </>)}
      </article>
    </section>
  );
}
