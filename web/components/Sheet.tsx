"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** A form over the page: it takes the keyboard, Escape closes it unless it is busy. */
export default function Sheet({ title, onClose, busy, wide, children }: { title: string; onClose: () => void; busy?: boolean; wide?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>("input, textarea, select, button")?.focus();
    return () => before?.focus();
  }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [busy, onClose]);
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className={`form-sheet ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title} ref={box}>
        <header><h2>{title}</h2><button type="button" className="close" onClick={onClose} disabled={busy}>Close</button></header>
        {children}
      </div>
    </div>
  );
}
