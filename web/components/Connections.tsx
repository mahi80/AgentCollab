"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Connection } from "@/lib/api";

/** The tools this hub works with — GitHub, Jira, Slack… — set here by an admin. Secrets go in and never come back
 *  out: the page only says whether one is set. */
export default function Connections({ only, onChange, mine }: { only?: string[]; onChange?: () => void; mine?: boolean } = {}) {
  const [all, setAll] = useState<{ ready: boolean; why?: string; everywhere?: boolean; kinds: Connection[] } | null>(null);
  const [open, setOpen] = useState(only?.length === 1 ? only[0] : "");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [said, setSaid] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  const load = useCallback(() => (mine ? api.myConnections() : api.connections()).then((x) => { setAll(x); setNote(""); }).catch((e) => setNote(e.message)), [mine]);
  useEffect(() => { void load(); }, [load]);

  async function run(kind: string, what: "save" | "remove" | "test") {
    setBusy(true);
    try {
      const got = mine ? await api.myConnectionDo(kind, what, what === "save" ? draft : undefined)
        : await api.connectionDo(kind, what, what === "save" ? draft : undefined);
      const text = what === "test" || (mine && what === "save") ? (mine && what === "save" ? (got.ok ? "Saved, and it works: " : "Saved, but trying it said: ") : "") + (got.said || "")
        : what === "save" ? "Saved. The hub uses it now." : "Removed.";
      setSaid((s) => ({ ...s, [kind]: { ok: (what !== "test" && !mine) || what === "remove" || !!got.ok, text } }));
      if (what !== "test") { setDraft({}); await load(); onChange?.(); }
    } catch (e) { setSaid((s) => ({ ...s, [kind]: { ok: false, text: (e as Error).message } })); } finally { setBusy(false); }
  }

  if (note) return <p className="trouble" role="alert">{note}</p>;
  if (!all) return <p className="quiet">One moment…</p>;
  return (
    <div className="conns">
      <p className="hint">{mine ? "Your own accounts. Posts you ask for go out here, and only you approve them. Give the token: your LinkedIn id, your Page and the Instagram account linked to it are found from it. Kept encrypted, never shown again." + (all?.everywhere ? " They follow you to every workspace you sign in to." : "")
        : "What agents may reach for this hub’s projects. Secrets are kept encrypted and are never shown again; leave a field blank to keep what is set."}</p>
      {!all.ready && <p className="trouble" role="alert">{all.why}</p>}
      {all.kinds.filter((c) => !only || only.includes(c.kind)).map((c) => (
        <div key={c.kind} className={`conn ${c.connected ? "on" : ""}`}>
          <button className="conn-head" aria-expanded={open === c.kind} onClick={() => { setOpen(open === c.kind ? "" : c.kind); setDraft({}); }}>
            <b>{c.label}</b><span className="quiet">{c.for}</span>
            <span className={`pill ${c.connected ? "ok" : ""}`}>{c.connected ? "Connected" : "Not connected"}</span>
          </button>
          {open === c.kind && (
            <form className="conn-body" onSubmit={(e) => { e.preventDefault(); void run(c.kind, "save"); }}>
              {c.fields.map((f) => (
                <label key={f.name}>{f.label}
                  <input type={f.secret ? "password" : "text"} autoComplete="off" disabled={!all.ready || busy}
                    placeholder={f.set ? (f.secret ? "set — type to replace" : "") : f.from_server ? "set on the server" : ""}
                    value={draft[f.name] ?? (f.secret ? "" : f.value)}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))} />
                </label>
              ))}
              <div className="row">
                <button className="go" type="submit" disabled={!all.ready || busy || !Object.keys(draft).length}>Save</button>
                <button type="button" disabled={busy || !c.connected} onClick={() => void run(c.kind, "test")}>Try it</button>
                {c.updated_at ? <button type="button" className="deny" disabled={busy} onClick={() => void run(c.kind, "remove")}>Remove</button> : null}
              </div>
              {c.updated_at ? <p className="quiet">Saved {mine ? "" : `by ${c.updated_by} `}{ago(c.updated_at)}</p> : null}
              {said[c.kind] && <p className={said[c.kind].ok ? "said" : "trouble"} role="status">{said[c.kind].text}</p>}
            </form>
          )}
        </div>
      ))}
    </div>
  );
}
