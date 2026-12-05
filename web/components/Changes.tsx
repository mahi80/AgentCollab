"use client";

import { useEffect, useMemo, useState } from "react";
import { ago, type Change } from "@/lib/api";
import Sheet from "@/components/Sheet";

type FileDiff = { name: string; added: number; removed: number; lines: string[] };

function files(diff: string): FileDiff[] {
  const out: FileDiff[] = [];
  let cur: FileDiff | null = null;
  for (const ln of diff.split("\n")) {
    const head = ln.match(/^diff --git a\/(.+?) b\/(.+)$/);
    if (head || !cur) {
      if (head || ln.trim()) { cur = { name: head ? head[2] : "Changes", added: 0, removed: 0, lines: [] }; out.push(cur); }
      if (head) continue;
      if (!cur) continue;
    }
    if (/^(index |new file|deleted file|similarity|rename |old mode|new mode|--- |\+\+\+ )/.test(ln)) continue;
    if (ln.startsWith("+")) cur.added++;
    else if (ln.startsWith("-")) cur.removed++;
    cur.lines.push(ln);
  }
  return out.filter((f) => f.lines.length);
}

/** A change, file by file: what was added in green, what was removed in red. */
export default function Changes({ title, load, onClose }: { title: string; load: () => Promise<Change>; onClose: () => void }) {
  const [got, setGot] = useState<Change | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => { load().then(setGot).catch((e) => setNote(e.message)); }, [load]);
  const parts = useMemo(() => (got ? files(got.diff) : []), [got]);
  const plus = parts.reduce((n, f) => n + f.added, 0), minus = parts.reduce((n, f) => n + f.removed, 0);

  return (
    <Sheet title={title} onClose={onClose} wide>
      {note && <p className="trouble" role="alert">{note}</p>}
      {!got && !note && <p className="quiet" role="status">Fetching the change…</p>}
      {got && (<div className="changes">
        <p className="quiet">
          {got.source ? `From ${got.source}. ` : ""}{got.branch ? `${got.branch} into ${got.base || "the base branch"}. ` : ""}
          {got.pr ? `Pull request #${got.pr}. ` : ""}{got.note ? `${got.note}. ` : ""}
          {parts.length ? `${parts.length} file${parts.length === 1 ? "" : "s"}, ${plus} added, ${minus} removed.` : "Nothing was changed."}
          {got.cut ? " This is its start: the whole of it is too large for the page." : ""}
        </p>
        {(got.runs || []).map((r, i) => (
          <details key={i} className={`runout ${r.status}`}>
            <summary>{r.who} {r.status}, {ago(r.at)}, by {r.by}: <code>{r.command}</code></summary>
            <pre tabIndex={0}>{r.output || "No output."}</pre>
          </details>
        ))}
        {parts.map((f, i) => (
          <details key={i} className="filediff" open={parts.length <= 6 || i < 3}>
            <summary><span className="fname">{f.name}</span> <span className="plus">+{f.added}</span> <span className="minus">−{f.removed}</span></summary>
            <pre tabIndex={0}>{f.lines.map((ln, j) => (
              <span key={j} className={ln.startsWith("@@") ? "hunk" : ln.startsWith("+") ? "add" : ln.startsWith("-") ? "del" : undefined}>{ln || " "}{"\n"}</span>
            ))}</pre>
          </details>
        ))}
      </div>)}
    </Sheet>
  );
}
