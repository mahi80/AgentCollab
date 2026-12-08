"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import type { Post } from "@/lib/api";

const NET_ICON: Record<string, string> = { linkedin: "in", facebook: "f", instagram: "◎" };
const STATE: Record<Post["status"], string> = { draft: "Waits for your approval", approved: "Approved: goes out at its time",
  posting: "Going out now", posted: "Posted", failed: "Did not go out", rejected: "Turned down" };

function when(at: number) {
  return new Date(at * 1000).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function local(at: number) {           // for <input type="datetime-local">
  const d = new Date(at * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

/** A campaign's posts: nothing goes out until a person approves it here. */
export default function Posts({ room, tick }: { room: string; tick: number }) {
  const [d, setD] = useState<{ can: boolean; posts: Post[] } | null>(null);
  const [edit, setEdit] = useState<number | null>(null);
  const [draft, setDraft] = useState<{ text: string; at: string; image_url: string; link: string }>({ text: "", at: "", image_url: "", link: "" });
  const [said, setSaid] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [total, setTotal] = useState<Record<string, Record<string, number>> | null>(null);
  const load = useCallback(() => { api.posts(room).then(setD).catch(() => setD(null)); }, [room]);
  useEffect(() => { load(); }, [load, tick]);

  const run = async (p: Post, what: "approve" | "reject" | "retry" | "edit") => {
    setBusy(true);
    try {
      const body = what === "edit" ? { text: draft.text, at: new Date(draft.at).getTime() / 1000, image_url: draft.image_url, link: draft.link } : {};
      await api.postDo(p.id, what, body);
      setSaid((s) => ({ ...s, [p.id]: "" })); setEdit(null); load();
    } catch (e) { setSaid((s) => ({ ...s, [p.id]: (e as Error).message })); } finally { setBusy(false); }
  };
  const [style, setStyle] = useState<Record<number, number>>({});
  const picture = async (p: Post, how: { file?: File; next?: boolean }) => {
    setBusy(true);
    try {
      if (how.file) await api.postImage(p.id, how.file);
      else {
        const pick = how.next ? ((style[p.id] ?? -1) + 1) % 5 : style[p.id];
        if (pick !== undefined) setStyle((s) => ({ ...s, [p.id]: pick }));
        await api.postDo(p.id, "card", pick === undefined ? {} : { style: pick });
      }
      setSaid((s) => ({ ...s, [p.id]: "" })); load();
    } catch (e) { setSaid((s) => ({ ...s, [p.id]: (e as Error).message })); } finally { setBusy(false); }
  };
  const report = async () => {
    setBusy(true);
    try { const r = await api.postsReport(room); setTotal(r.total); load(); } catch { /* the list shows what is known */ } finally { setBusy(false); }
  };

  if (!d || d.posts.length === 0) return null;
  const waiting = d.posts.filter((p) => p.status === "draft").length;
  return (
    <section className="block posts">
      <div className="row between">
        <h2>Posts{waiting ? <span className="count"> {waiting} to approve</span> : null}</h2>
        {d.posts.some((p) => p.status === "posted") && <button disabled={busy} onClick={() => void report()}>How did they do</button>}
      </div>
      {total && Object.keys(total).length > 0 && (
        <p className="quiet">{Object.entries(total).map(([n, m]) => `${n}: ${Object.entries(m).map(([k, v]) => `${v} ${k}`).join(", ")}`).join(" · ")}</p>
      )}
      <ul className="postlist">{d.posts.map((p) => (
        <li key={p.id} className={`post ${p.network} ${p.status}`}>
          <div className="post-head">
            <span className="net" aria-hidden>{NET_ICON[p.network]}</span>
            <b>{p.label}</b><span className="quiet">{when(p.at)}</span>
            <span className={`pill ${p.status}`}>{STATE[p.status]}</span>
          </div>
          {p.theme && <p className="quiet">{p.theme}</p>}
          <p className="quiet">Goes out on {p.goes_as}.{p.owner && !p.goes_as.startsWith(p.owner) ? ` ${p.owner} can connect their own under Account → Your social accounts.` : ""}</p>
          {edit === p.id ? (
            <div className="post-edit">
              <label className="sr" htmlFor={`pt-${p.id}`}>Text</label>
              <textarea id={`pt-${p.id}`} rows={6} value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
              <label>When<input type="datetime-local" value={draft.at} onChange={(e) => setDraft({ ...draft, at: e.target.value })} /></label>
              <label>Image (a public https link){p.network === "instagram" ? ", needed for Instagram" : ""}<input value={draft.image_url} onChange={(e) => setDraft({ ...draft, image_url: e.target.value })} /></label>
              <label>Link<input value={draft.link} onChange={(e) => setDraft({ ...draft, link: e.target.value })} /></label>
              <div className="row"><button className="go" disabled={busy} onClick={() => void run(p, "edit")}>Save</button><button disabled={busy} onClick={() => setEdit(null)}>Cancel</button></div>
            </div>
          ) : (<>
            <p className="post-text">{p.text}</p>
            {p.image_url && <a className="post-image" href={p.image_url} target="_blank" rel="noreferrer"><img src={p.image_url} alt={`The picture for this ${p.label} post`} loading="lazy" /></a>}
            {d.can && !["posted", "posting"].includes(p.status) && p.network !== "linkedin" && (
              <div className="row post-pics">
                <button disabled={busy} onClick={() => void picture(p, { next: !!p.image_url })}>{p.image_url ? "Another card" : "Make a card"}</button>
                <label className="button">Upload a picture<input type="file" accept="image/jpeg,image/png,image/webp" className="sr" disabled={busy}
                  onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void picture(p, { file: f }); }} /></label>
              </div>
            )}
            {p.url && <p><a href={p.url} target="_blank" rel="noreferrer">See it on {p.label}</a>{Object.keys(p.metrics || {}).filter((k) => k !== "at").length > 0 && <span className="quiet"> · {Object.entries(p.metrics).filter(([k]) => k !== "at").map(([k, v]) => `${v} ${k}`).join(", ")}</span>}</p>}
            {p.error && <p className="trouble">{p.error}</p>}
            {p.status === "draft" && (p.problems[0] || p.ready) && <p className="trouble">{p.problems[0] || p.ready}</p>}
            {d.can && (
              <div className="row">
                {(p.status === "draft" || p.status === "rejected") && <button className="go" disabled={busy || !!p.problems.length || !!p.ready} onClick={() => void run(p, "approve")}>Approve</button>}
                {p.status === "failed" && <button className="go" disabled={busy} onClick={() => void run(p, "retry")}>Try again</button>}
                {!["posted", "posting"].includes(p.status) && <button disabled={busy} onClick={() => { setEdit(p.id); setDraft({ text: p.text, at: local(p.at), image_url: p.image_url, link: p.link }); }}>Edit</button>}
                {!["posted", "posting", "rejected"].includes(p.status) && <button className="deny" disabled={busy} onClick={() => void run(p, "reject")}>Turn down</button>}
              </div>
            )}
          </>)}
          {said[p.id] && <p className="trouble" role="alert">{said[p.id]}</p>}
        </li>
      ))}</ul>
    </section>
  );
}
