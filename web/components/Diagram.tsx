"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { select } from "d3-selection";
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom";
import { draw, type Drawn } from "@/lib/diagram";

type Picture = { src: string; width: number; height: number; alt: string };

/** The diagram on the whole screen: drag to move, pinch or scroll to zoom. */
function Viewer({ pic, onClose }: { pic: Picture; onClose: () => void }) {
  const stage = useRef<HTMLDivElement>(null);
  const shut = useRef<HTMLButtonElement>(null);
  const behaviour = useRef<ZoomBehavior<HTMLDivElement, unknown> | null>(null);
  const [t, setT] = useState<ZoomTransform>(zoomIdentity);

  const place = useCallback((whole: boolean) => {
    const el = stage.current;
    if (!el || !behaviour.current) return;
    const all = Math.min(2, (el.clientWidth - 32) / pic.width, (el.clientHeight - 32) / pic.height);
    // on a small screen the whole of a large diagram is too small to read: it opens readable, at its middle
    const k = whole || all >= 0.55 ? all : 0.75;
    const x = (el.clientWidth - pic.width * k) / 2, y = (el.clientHeight - pic.height * k) / 2;
    select(el).call(behaviour.current.transform, zoomIdentity.translate(x, y).scale(k));
  }, [pic.width, pic.height]);
  const fit = useCallback(() => place(true), [place]);

  const step = (by: number) => { if (stage.current && behaviour.current) select(stage.current).call(behaviour.current.scaleBy, by); };

  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const z = zoom<HTMLDivElement, unknown>().scaleExtent([0.1, 6]).on("zoom", (e) => setT(e.transform));
    behaviour.current = z;
    select(el).call(z);
    place(false);
    const before = document.activeElement as HTMLElement | null;
    shut.current?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); onClose(); }
      if (e.key === "+" || e.key === "=") step(1.3);
      if (e.key === "-") step(1 / 1.3);
      if (e.key === "0") fit();
    };
    window.addEventListener("keydown", key, true);
    window.addEventListener("resize", fit);
    return () => { select(el).on(".zoom", null); window.removeEventListener("keydown", key, true); window.removeEventListener("resize", fit); before?.focus(); };
  }, [fit, place, onClose]);

  return (
    <div className="viewer" role="dialog" aria-modal="true" aria-label="Diagram, full screen">
      <div className="stage" ref={stage}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img alt={pic.alt} src={pic.src} width={pic.width} height={pic.height} draggable={false}
          style={{ transform: `translate(${t.x}px, ${t.y}px) scale(${t.k})` }} />
      </div>
      <div className="viewkeys">
        <button onClick={() => step(1 / 1.3)} aria-label="Zoom out">−</button>
        <span aria-live="polite">{Math.round(t.k * 100)}%</span>
        <button onClick={() => step(1.3)} aria-label="Zoom in">+</button>
        <button onClick={fit}>Fit</button>
        <button ref={shut} className="shut" onClick={onClose}>Close</button>
      </div>
      <p className="viewhint">Drag to move. Pinch or scroll to zoom.</p>
    </div>
  );
}

export default function Diagram({ code, room }: { code: string; room: string }) {
  const [got, setGot] = useState<Drawn | null>(null);
  const [big, setBig] = useState(false);
  const [text, setText] = useState(false);
  const close = useCallback(() => setBig(false), []);
  useEffect(() => { let off = false; setGot(null); draw(code).then((d) => { if (!off) setGot(d); }); return () => { off = true; }; }, [code]);

  if (got?.svg) {
    const kind = code.trim().split("\n")[0].trim().split(/\s+/)[0];
    const pic: Picture = { src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(got.svg)}`, width: got.width || 600, height: got.height || 400,
      alt: `Diagram (${kind}). Its text is under "Show as text".` };
    return (
      <figure className="diagram drawn">
        <button className="open" onClick={() => setBig(true)} aria-label="Open the diagram on the full screen">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img alt={pic.alt} src={pic.src} width={pic.width} height={pic.height} />
        </button>
        <figcaption>
          <button onClick={() => setBig(true)}>Full screen</button>
          <button onClick={() => setText(!text)} aria-expanded={text}>{text ? "Hide the text" : "Show as text"}</button>
        </figcaption>
        {text && <pre tabIndex={0}><code>{code}</code></pre>}
        {big && <Viewer pic={pic} onClose={close} />}
      </figure>
    );
  }
  return (
    <figure className="diagram">
      {!got && <div className="drawing" role="status">Drawing the diagram…</div>}
      {got?.error && (<>
        <figcaption className="failed">This diagram could not be drawn ({got.error}). Its text is below.{" "}
          <a href={`/?view=classic&room=${encodeURIComponent(room)}&tab=docs`}>Open in the classic view</a></figcaption>
        <pre tabIndex={0}><code>{code}</code></pre>
      </>)}
    </figure>
  );
}
