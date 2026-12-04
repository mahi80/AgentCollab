"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { select } from "d3-selection";
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom";
import type { Flow, FlowNode, State } from "@/lib/api";

type Props = {
  flow: Flow;
  picked: number | null;
  lit: State | null;                 // a state chosen in the legend: the rest steps back
  onPick: (id: number) => void;
};

/** The project as a track diagram: a plate per task, a line to the task that comes next. Drag to move, pinch or
 *  scroll to zoom. A picked task lights the line through it: what it waits for, and what waits for it. */
export default function TrackMap({ flow, picked, lit, onPick }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const behaviour = useRef<ZoomBehavior<HTMLDivElement, unknown> | null>(null);
  const [t, setT] = useState<ZoomTransform>(zoomIdentity);

  const near = useMemo(() => {
    if (picked == null) return null;
    const me = flow.nodes.find((n) => n.id === picked);
    return me ? new Set<number>([me.id, ...me.after, ...me.then]) : null;
  }, [flow, picked]);

  const fit = useCallback(() => {
    const el = frame.current;
    if (!el || !behaviour.current) return;
    const k = Math.min(1, (el.clientWidth - 24) / flow.width, (el.clientHeight - 24) / flow.height);
    const scale = Math.max(0.35, k);
    const x = Math.max(12, (el.clientWidth - flow.width * scale) / 2);
    const y = Math.max(12, (el.clientHeight - flow.height * scale) / 2);
    select(el).call(behaviour.current.transform, zoomIdentity.translate(x, y).scale(scale));
  }, [flow.width, flow.height]);

  const open = useCallback(() => {
    // a project opens where the work is: readable, with the first task that is not done a third of the way in
    const el = frame.current;
    if (!el || !behaviour.current) return;
    const whole = Math.min(1, (el.clientWidth - 24) / flow.width, (el.clientHeight - 24) / flow.height);
    if (whole >= 0.8) { fit(); return; }
    const k = 0.9;
    const live = flow.nodes.filter((n) => n.state !== "done").sort((a, b) => a.x - b.x)[0] || flow.nodes[flow.nodes.length - 1];
    const x = Math.min(12, el.clientWidth * 0.3 - live.x * k);
    const y = Math.max(12, (el.clientHeight - flow.height * k) / 2);
    select(el).call(behaviour.current.transform, zoomIdentity.translate(x, y).scale(k));
  }, [flow, fit]);

  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    const z = zoom<HTMLDivElement, unknown>().scaleExtent([0.3, 1.8]).on("zoom", (e) => setT(e.transform));
    behaviour.current = z;
    select(el).call(z).on("dblclick.zoom", null);
    open();
    return () => { select(el).on(".zoom", null); };
    // the map is fitted once for a project; a refresh of its data keeps where the person was looking
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flow.width > 0]);

  useEffect(() => {               // bring a task picked elsewhere (a link in the drawer) into view
    const el = frame.current;
    const n = picked == null ? null : flow.nodes.find((x) => x.id === picked);
    if (!el || !n || !behaviour.current) return;
    const cx = n.x + flow.w / 2, cy = n.y + flow.h / 2;
    const sx = t.applyX(cx), sy = t.applyY(cy);
    if (sx < 40 || sx > el.clientWidth - 40 || sy < 40 || sy > el.clientHeight - 40) {
      select(el).call(behaviour.current.transform,
        zoomIdentity.translate(el.clientWidth / 2 - cx * t.k, el.clientHeight / 2 - cy * t.k).scale(t.k));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [picked]);

  const faded = (n: FlowNode) => (near ? !near.has(n.id) : lit ? n.state !== lit : false);

  return (
    <div className="map" ref={frame} role="group" aria-label="Tasks by what they depend on, left to right">
      <div className="world" style={{ transform: `translate(${t.x}px, ${t.y}px) scale(${t.k})`, width: flow.width, height: flow.height }}>
        <svg width={flow.width} height={flow.height} aria-hidden="true">
          {flow.links.map((l) => {
            const on = near ? l.from === picked || l.to === picked : true;
            return <path key={`${l.from}-${l.to}`} d={l.d} className={`${l.done ? "done" : ""} ${on ? "" : "off"}`} />;
          })}
        </svg>
        {flow.nodes.map((n) => (
          <button key={n.id} className={`plate ${n.state} ${picked === n.id ? "picked" : ""} ${faded(n) ? "off" : ""}`}
            style={{ left: n.x, top: n.y, width: flow.w, height: flow.h }}
            onClick={() => onPick(n.id)} aria-pressed={picked === n.id}
            title={`#${n.id} ${n.title}: ${n.word}`}>
            <span className="lamp" aria-hidden="true" />
            <span className="name">{n.title}</span>
            <span className="under">#{n.id} {n.word}{n.who ? `, ${n.who}` : ""}</span>
            {n.side && n.side.length > 0 && <span className="tag">{n.side[0].kind}{n.side.length > 1 ? ` +${n.side.length - 1}` : ""}</span>}
          </button>
        ))}
      </div>
      <div className="mapkeys">
        <button onClick={fit}>Show all</button>
      </div>
    </div>
  );
}
