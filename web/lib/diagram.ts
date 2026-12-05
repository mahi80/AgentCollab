// Diagrams are drawn by the hub's own frame (/ui/diagram-frame): it has no origin, no cookie and no reach into
// this page. It is sent a diagram's text and answers with a picture, shown here as an image, in which nothing runs.

export type Drawn = { svg?: string; width?: number; height?: number; error?: string };

let frame: HTMLIFrameElement | null = null;
let ready: Promise<void> | null = null;
let n = 0;
const waiting = new Map<number, (d: Drawn) => void>();
const drawn = new Map<string, Drawn>();          // a diagram drawn once is not drawn again

function open(): Promise<void> {
  if (ready) return ready;
  ready = new Promise<void>((resolve, reject) => {
    const f = document.createElement("iframe");
    frame = f;
    f.setAttribute("sandbox", "allow-scripts");
    f.setAttribute("aria-hidden", "true");
    f.tabIndex = -1;
    f.style.cssText = "position:fixed;left:-10000px;top:0;width:1400px;height:900px;border:0;visibility:hidden";
    const late = setTimeout(() => reject(new Error("the part of the page that draws diagrams did not load")), 45000);
    window.addEventListener("message", (e) => {
      if (e.source !== f.contentWindow || !e.data) return;
      if (e.data.ready) { clearTimeout(late); resolve(); return; }
      const answer = waiting.get(e.data.id);
      if (answer) { waiting.delete(e.data.id); answer(e.data); }
    });
    f.src = "/ui/diagram-frame";
    document.body.appendChild(f);
  });
  ready.catch(() => { ready = null; frame?.remove(); });
  return ready;
}

export async function draw(code: string): Promise<Drawn> {
  const had = drawn.get(code);
  if (had) return had;
  try { await open(); } catch (e) { return { error: (e as Error).message }; }
  return new Promise((resolve) => {
    const id = ++n;
    const late = setTimeout(() => { waiting.delete(id); resolve({ error: "it took too long to draw" }); }, 30000);
    waiting.set(id, (d) => { clearTimeout(late); if (d.svg) drawn.set(code, d); resolve(d); });
    frame!.contentWindow!.postMessage({ id, code, look: "clear" }, "*");
  });
}
