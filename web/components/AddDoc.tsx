"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import type { Options, Picked } from "@/lib/api";
import Files from "@/components/Files";
import Sheet from "@/components/Sheet";

/** Add documents to a project: a BRD, an email, notes. */
export default function AddDoc({ room, onClose, onAdded }: { room: string; onClose: () => void; onAdded: (id: number) => void }) {
  const [opt, setOpt] = useState<Options | null>(null);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => { api.options().then(setOpt).catch((e) => setNote(e.message)); }, []);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setNote("");
    let first = 0;
    const left = [...picked];
    try {
      for (const p of picked) {
        setBusy(`Adding ${p.name}…`);
        const got = await api.addDoc(room, p);
        first = first || got.id;
        left.shift(); setPicked([...left]);
      }
      onAdded(first);
    } catch (err) {
      setNote(`${left[0]?.name || "A file"} was not added: ${(err as Error).message}`);
      if (first) onAdded(0);
    } finally { setBusy(""); }
  }

  return (
    <Sheet title={`Add documents to ${room}`} onClose={onClose} busy={!!busy}>
      <form onSubmit={send} className="stack">
        {opt ? <Files picked={picked} onChange={setPicked} kinds={opt.add_kinds || opt.kinds} maxMb={opt.upload_mb} disabled={!!busy} /> : !note && <p className="quiet">One moment…</p>}
        <p className="hint">Every agent can read what you add. When the project already has a plan, a BRD, spec, email or notes makes the hub ask the forward deployed engineer what it changes.
          {opt && !opt.decides ? " What you add waits for a lead or an admin to approve it." : ""}</p>
        {note && <p className="trouble" role="alert">{note}</p>}
        {busy && <p className="quiet" role="status">{busy}</p>}
        <div className="row end">
          <button type="button" className="plain" onClick={onClose} disabled={!!busy}>Cancel</button>
          <button className="go" disabled={!!busy || picked.length === 0 || picked.some((p) => !p.name.trim())}>
            {picked.length > 1 ? `Add ${picked.length} documents` : "Add document"}</button>
        </div>
      </form>
    </Sheet>
  );
}
