"use client";

import { useRef, useState } from "react";
import { KIND_WORD, guess, type Picked } from "@/lib/api";

const title = (filename: string) => filename.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim() || filename;
const size = (n: number) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

/** Files to add as documents: pick or drop them, name each and say what it is. */
export default function Files({ picked, onChange, kinds, maxMb, disabled }: {
  picked: Picked[]; onChange: (p: Picked[]) => void; kinds: string[]; maxMb: number; disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [said, setSaid] = useState("");

  function add(list: FileList | null) {
    if (!list) return;
    const big: string[] = [];
    const more: Picked[] = [];
    for (const f of Array.from(list)) {
      if (f.size > maxMb * 1048576) { big.push(f.name); continue; }
      if (picked.some((p) => p.file.name === f.name && p.file.size === f.size)) continue;
      more.push({ file: f, name: title(f.name), kind: guess(f.name) });
    }
    setSaid(big.length ? `Not added, larger than ${maxMb} MB: ${big.join(", ")}` : "");
    onChange([...picked, ...more]);
    if (input.current) input.current.value = "";
  }
  const edit = (i: number, part: Partial<Picked>) => onChange(picked.map((p, j) => (j === i ? { ...p, ...part } : p)));

  return (
    <div className="files">
      <div className={`drop ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); if (!disabled) add(e.dataTransfer.files); }}>
        <button type="button" disabled={disabled} onClick={() => input.current?.click()}>Choose files</button>
        <span>or drop them here. Word, PDF, PowerPoint, Excel, saved emails (.eml), Markdown or text, up to {maxMb} MB each.</span>
        <input ref={input} type="file" multiple hidden onChange={(e) => add(e.target.files)}
          accept=".docx,.pdf,.pptx,.xlsx,.eml,.md,.txt,.csv,.json,.html,.rtf" />
      </div>
      {said && <p className="trouble" role="alert">{said}</p>}
      {picked.length > 0 && (
        <ul className="picked">{picked.map((p, i) => (
          <li key={`${p.file.name}-${p.file.size}`}>
            <label className="sr" htmlFor={`fname-${i}`}>Name of {p.file.name}</label>
            <input id={`fname-${i}`} value={p.name} disabled={disabled} onChange={(e) => edit(i, { name: e.target.value })} />
            <label className="sr" htmlFor={`fkind-${i}`}>What {p.file.name} is</label>
            <select id={`fkind-${i}`} value={p.kind} disabled={disabled} onChange={(e) => edit(i, { kind: e.target.value })}>
              {kinds.map((k) => <option key={k} value={k}>{KIND_WORD[k] || k}</option>)}
            </select>
            <span className="fmeta">{p.file.name}, {size(p.file.size)}</span>
            <button type="button" className="drop-one" disabled={disabled} onClick={() => onChange(picked.filter((_, j) => j !== i))} aria-label={`Remove ${p.file.name}`}>Remove</button>
          </li>
        ))}</ul>
      )}
    </div>
  );
}
