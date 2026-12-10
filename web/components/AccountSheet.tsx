"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { ago, type Account } from "@/lib/api";
import Sheet from "@/components/Sheet";
import Connections from "@/components/Connections";

type Made = { kind: "token" | "laptop"; name: string; token: string };
const MAY: Record<string, string> = {
  developer: "takes part, answers agents' questions, registers agents and runs them on their own laptop",
  lead: "also approves plans, documents, gates, merges and go-live, and sets a project's settings",
  admin: "also invites people, changes access and removes people",
};

/** Your tokens and laptops, and who is here. A new token is shown once, here, and nowhere after. */
export default function AccountSheet({ onClose }: { onClose: () => void }) {
  const [a, setA] = useState<Account | null>(null);
  const [part, setPart] = useState<"yours" | "people" | "tools" | "social">("yours");
  const [note, setNote] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<Made | null>(null);
  const [copied, setCopied] = useState(false);
  const [tname, setTname] = useState("");
  const [lname, setLname] = useState("");
  const [email, setEmail] = useState("");
  const [access, setAccess] = useState("developer");
  const [sure, setSure] = useState("");
  const [projFor, setProjFor] = useState("");          // whose projects are being chosen
  const [pick, setPick] = useState<string[]>([]);               // what is about to be removed, until it is confirmed

  const load = useCallback(() => api.account().then((x) => { setA(x); setNote(""); }).catch((e) => setNote(e.message)), []);
  useEffect(() => { void load(); }, [load]);

  async function doing(what: string, body: Record<string, string | number>, done: string, show?: "token" | "laptop") {
    setBusy(true); setSaid(""); setSure("");
    try {
      const got = await api.accountDo(what, body);
      if (show && got.token) { setMade({ kind: show, name: got.name, token: got.token }); setCopied(false); }
      setSaid(done); await load();
    } catch (e) { setSaid((e as Error).message); } finally { setBusy(false); }
  }
  const confirm = (key: string, label: string, run: () => void) => (
    sure === key ? <span className="sure"><button className="deny" disabled={busy} onClick={run}>Yes, {label.toLowerCase()}</button><button disabled={busy} onClick={() => setSure("")}>Keep</button></span>
      : <button disabled={busy} onClick={() => setSure(key)}>{label}</button>
  );

  return (
    <Sheet title="You and the people here" onClose={onClose} busy={busy} wide>
      {note && <p className="trouble" role="alert">{note}</p>}
      {!a && !note && <p className="quiet">One moment…</p>}
      {a && (<div className="account">
        <div className="seg" role="tablist" aria-label="Yours or everyone's">
          <button role="tab" aria-selected={part === "yours"} className={part === "yours" ? "on" : ""} onClick={() => setPart("yours")}>{a?.laptops_allowed === false ? "Tokens" : "Tokens and laptops"}</button>
          <button role="tab" aria-selected={part === "social"} className={part === "social" ? "on" : ""} onClick={() => setPart("social")}>Your social accounts</button>
          <button role="tab" aria-selected={part === "people"} className={part === "people" ? "on" : ""} onClick={() => setPart("people")}>People</button>
          {a.me.admin && <button role="tab" aria-selected={part === "tools"} className={part === "tools" ? "on" : ""} onClick={() => setPart("tools")}>Connections</button>}
        </div>
        {said && <p className="said" role="status">{said}</p>}

        {part === "tools" && <Connections />}
        {part === "social" && <Connections mine />}

        {part === "yours" && (<>
          {made && (
            <div className="once" role="status">
              <p><b>{made.kind === "token" ? `Your new token${made.name ? ` "${made.name}"` : ""}` : `The token of the laptop "${made.name}"`}</b>, shown this once. Copy it now.</p>
              <pre tabIndex={0}>{made.token}</pre>
              <div className="row"><button className="go" onClick={() => { void navigator.clipboard.writeText(made.token).then(() => setCopied(true)); }}>{copied ? "Copied" : "Copy"}</button>
                <button className="plain" onClick={() => setMade(null)}>I have it, hide it</button></div>
              {made.kind === "token"
                ? <p className="hint">It is you, with your access ({a.me.access}): keep it like a password. In a terminal, set AGENTCOLLAB_URL to {a.url} and AGENTCOLLAB_TOKEN to this token.</p>
                : <p className="hint">On that laptop, in a clone of the project: <code>agentcollab --url {a.url} --token-file FILE daemon --accept 2</code>, with this token saved in FILE. It can report as that laptop and fetch the tokens of agents asked to run there. It cannot approve, read rooms or act as you.</p>}
            </div>
          )}
          <section>
            <h3>Your tokens</h3>
            <p className="quiet">For <code>agentcollab</code> in a terminal. Each one is you, with your access.</p>
            <ul className="rows">{a.tokens.map((t) => (
              <li key={t.id}><span className="grow"><b>{t.name || `token ${t.id}`}</b> <span className="quiet">made {ago(t.made)}, {t.used ? `last used ${ago(t.used)}` : "never used"}</span></span>
                {confirm(`t${t.id}`, "Revoke", () => void doing("token-revoke", { id: t.id }, "Revoked. What used it stops working."))}</li>
            ))}{a.tokens.length === 0 && <li><span className="quiet">None yet.</span></li>}</ul>
            <form className="inline" onSubmit={(e) => { e.preventDefault(); void doing("token", { name: tname }, "Made.", "token"); setTname(""); }}>
              <label className="sr" htmlFor="tname">A name for the new token</label>
              <input id="tname" value={tname} onChange={(e) => setTname(e.target.value)} placeholder="A name, as in work laptop terminal" disabled={busy} />
              <button className="go" disabled={busy}>New token</button></form>
          </section>
          {a.laptops_allowed !== false && <section>
            <h3>Your laptops</h3>
            <p className="quiet">A laptop runs agents for you: it has the code and the agent CLIs.</p>
            <ul className="rows">{a.laptops.map((m) => (
              <li key={m.name}><span className={`state ${m.online ? "idle" : ""}`}>{m.online ? "Reporting" : "Silent"}</span>
                <span className="grow"><b>{m.name}</b>{!m.online && m.seen ? <span className="quiet"> last heard from {ago(m.seen)}</span> : null}</span>
                {confirm(`l${m.name}`, "Forget", () => void doing("laptop-remove", { name: m.name }, `${m.name} is forgotten. Its token no longer works.`))}</li>
            ))}{a.laptops.length === 0 && <li><span className="quiet">None yet.</span></li>}</ul>
            <form className="inline" onSubmit={(e) => { e.preventDefault(); void doing("laptop", { name: lname }, "Made.", "laptop"); setLname(""); }}>
              <label className="sr" htmlFor="lname">A name for the laptop</label>
              <input id="lname" value={lname} onChange={(e) => setLname(e.target.value.replace(/\s+/g, "-"))} placeholder="A name, as in office-mac" required disabled={busy} autoCapitalize="none" />
              <button className="go" disabled={busy || !lname}>Add laptop</button></form>
          </section>}
        </>)}

        {part === "people" && (<>
          <section>
            <h3>Who is here</h3>
            <ul className="rows tall">{a.people.map((p) => (
              <li key={p.name} className={p.gone ? "gone" : ""}>
                <span className="grow"><b>{p.name}</b>{p.name === a.me.name ? <span className="quiet"> you</span> : null}{p.operator ? <span className="quiet"> operator</span> : null}
                  <span className="because">{p.emails.join(", ")}{p.emails.length ? ". " : ""}{p.agents} agent{p.agents === 1 ? "" : "s"}{p.laptops.length ? `, laptops: ${p.laptops.join(", ")}` : ""}</span>
                  <span className="because">Projects: {p.access === "admin" ? "every one (an admin)" : p.projects?.length ? p.projects.join(", ") : "every one"}</span>
                  {projFor === p.name && (
                    <span className="picks">
                      {(a.projects || []).map((w) => (
                        <label key={w}><input type="checkbox" checked={pick.includes(w)} onChange={(e) => setPick(e.target.checked ? [...pick, w] : pick.filter((y) => y !== w))} /> {w}</label>))}
                      <button className="go" disabled={busy} onClick={() => { void doing("projects", { name: p.name, projects: pick.join(",") }, pick.length ? `${p.name} sees ${pick.join(", ")} only.` : `${p.name} sees every project.`); setProjFor(""); }}>Save</button>
                      <button disabled={busy} onClick={() => setProjFor("")}>Cancel</button>
                      <span className="quiet">None ticked: every project.</span>
                    </span>)}</span>
                {p.gone ? (a.me.admin ? <button className={p.waiting ? "go" : ""} disabled={busy} onClick={() => void doing("access", { name: p.name, access: p.access }, p.waiting ? `${p.name} is let in, as a ${p.access}.` : `${p.name} is let back in.`)}>{p.waiting ? "Let in" : "Let back in"}</button> : <span className={`state ${p.waiting ? "working" : "failing"}`}>{p.waiting ? "Waits to be let in" : "Removed"}</span>)
                  : a.me.admin && !p.operator && p.name !== a.me.name ? (<>
                    <label className="sr" htmlFor={`acc-${p.name}`}>What {p.name} may do</label>
                    <select id={`acc-${p.name}`} value={p.access} disabled={busy} onChange={(e) => void doing("access", { name: p.name, access: e.target.value }, `${p.name} is a ${e.target.value} now.`)}>
                      {a.access.map((x) => <option key={x}>{x}</option>)}</select>
                    {p.access !== "admin" && projFor !== p.name && <button disabled={busy} onClick={() => { setProjFor(p.name); setPick(p.projects || []); }}>Projects</button>}
                    {confirm(`p${p.name}`, "Remove", () => void doing("remove", { name: p.name }, `${p.name} is removed. No sign-in and no token of theirs works.`))}
                  </>) : <span className="state">{p.access}</span>}
              </li>
            ))}</ul>
            <dl className="may">{a.access.map((x) => <div key={x}><dt>{x}</dt><dd>{MAY[x] || ""}</dd></div>)}</dl>
          </section>
          {a.alerts && (
            <section>
              <h3>Alerts outside the hub</h3>
              <p className="quiet">What waits for a person, and stuck work, is sent once to: {(["slack", "teams", "email"] as const).filter((k) => a.alerts?.[k]).map((k) => ({ slack: "Slack", teams: "Microsoft Teams", email: "email" })[k]).join(", ") || "nowhere yet"}.</p>
              {!a.alerts.slack && !a.alerts.teams && !a.alerts.email
                ? <p className="quiet">Set AGENTCOLLAB_ALERT_SLACK, AGENTCOLLAB_ALERT_TEAMS or AGENTCOLLAB_ALERT_EMAIL (with AGENTCOLLAB_SMTP_HOST) where the hub runs.</p>
                : <button disabled={busy} onClick={async () => {
                    setBusy(true); setSaid("");
                    try { const got = await api.accountDo("alert-test", {}); setSaid("Test alert: " + Object.entries(got.sent || {}).map(([k, v]) => `${k} ${v}`).join(", ")); }
                    catch (e) { setSaid((e as Error).message); } finally { setBusy(false); }
                  }}>Send a test alert</button>}
            </section>
          )}
          {a.invites && (
            <section>
              <h3>Invite</h3>
              {!a.invites.google && <p className="trouble">Sign-in with Google is not set up on this hub, so an invite lets nobody in yet.</p>}
              <form className="inline" onSubmit={(e) => { e.preventDefault(); void doing("invite", { email, access }, `${email} can sign in with Google now, as a ${access}. No mail is sent: send them ${a.url} yourself.`); setEmail(""); }}>
                <label className="sr" htmlFor="invmail">Address to invite</label>
                <input id="invmail" type="text" value={email} onChange={(e) => setEmail(e.target.value.trim())} placeholder="ann@example.com, or @example.com for a whole domain" required disabled={busy} autoCapitalize="none" />
                <label className="sr" htmlFor="invacc">Access</label>
                <select id="invacc" value={access} onChange={(e) => setAccess(e.target.value)} disabled={busy}>{a.access.map((x) => <option key={x}>{x}</option>)}</select>
                <button className="go" disabled={busy || !email}>Invite</button></form>
              <ul className="rows">{a.invites.list.map((i) => (
                <li key={i.id}><span className="grow"><b>{i.email}</b> <span className="quiet">{i.access}, {i.as ? `signed in as ${i.as}` : `invited by ${i.by} ${ago(i.at)}, not signed in yet`}</span></span>
                  {i.open && <button disabled={busy} onClick={() => void doing("invite-remove", { id: i.id }, "Withdrawn.")}>Withdraw</button>}</li>
              ))}</ul>
            </section>
          )}
        </>)}
      </div>)}
    </Sheet>
  );
}
