"use client";

import { useState } from "react";
import type { Phase } from "@/lib/api";
import { Who } from "@/lib/actors";

const SAYS: Record<Phase["state"], string> = { done: "Done", now: "Under way", waits: "Waits for you", stuck: "Stuck", later: "Not reached" };

/** Where the project is, as the stations of a delivery. The one under way pulses blue, one that waits for a person
 *  amber, a stuck one blinks red, a finished one is green. A station opens the tasks that put it there. */
export default function Phases({ phases, onPick, onNeeds }: { phases: Phase[]; onPick: (id: number) => void; onNeeds: () => void }) {
  const [open, setOpen] = useState("");
  const shown = phases.find((p) => p.key === open);
  return (
    <div className="phases">
      <ol aria-label="Where the project is">
        {phases.map((p) => (
          <li key={p.key} className={p.state}>
            <button aria-expanded={open === p.key} onClick={() => setOpen(open === p.key ? "" : p.key)}>
              <span className="lamp" aria-hidden="true" />
              <span className="pword">{p.word}</span>
              <span className="psays"><span className="sr">{SAYS[p.state]}: </span>{p.says}</span>
            </button>
          </li>
        ))}
      </ol>
      {shown && (
        <div className={`bucket ${shown.state}`} role="region" aria-label={`${shown.word}: ${SAYS[shown.state]}`}>
          <p><b>{shown.word}</b> <span className={`state ${shown.state}`}>{SAYS[shown.state]}</span> {shown.says}
            {shown.state === "waits" && <> <button className="textlink" onClick={onNeeds}>Answer it</button></>}
            <button className="textlink shut" onClick={() => setOpen("")}>Close</button></p>
          {shown.tasks.length > 0 ? (
            <ul>{shown.tasks.map((t) => (
              <li key={t.id}><button className="textlink" onClick={() => onPick(t.id)}>#{t.id} {t.title}</button>
                <span className="quiet"> {t.status.replace(/_/g, " ")}{t.who ? ", " : ""}</span>{t.who && <Who name={t.who} />}</li>
            ))}</ul>
          ) : <p className="quiet">No tasks in this bucket. Open a task on the graph for everything that happened to it.</p>}
        </div>
      )}
    </div>
  );
}
