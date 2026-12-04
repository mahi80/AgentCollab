// A document's Mermaid diagrams, drawn. A diagram arrives as text in <figure class="diagram"><pre>: a model wrote
// it. It is drawn by a frame that can reach nothing (see diagram-frame.js) and shown here as an image, in which
// nothing runs. Until then, and if it cannot be drawn, its text is what the reader sees.
(() => {
  let frame = null, ready = null, n = 0;
  const waiting = new Map();
  const open = () => {
    if (ready) return ready;
    ready = new Promise((resolve, reject) => {
      frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "allow-scripts");       // scripts, and nothing else: no origin, no cookies
      frame.setAttribute("aria-hidden", "true");
      frame.setAttribute("title", "Draws diagrams");
      frame.tabIndex = -1;
      frame.style.cssText = "position:fixed;left:-10000px;top:0;width:1400px;height:900px;border:0;visibility:hidden";
      const late = setTimeout(() => reject(new Error("the part of the page that draws diagrams did not load")), 45000);
      addEventListener("message", (e) => {
        if (e.source !== frame.contentWindow || !e.data) return;
        if (e.data.ready) { clearTimeout(late); resolve(); return; }
        const answer = waiting.get(e.data.id);
        if (answer) { waiting.delete(e.data.id); answer(e.data); }
      });
      frame.src = "/ui/diagram-frame";
      document.body.appendChild(frame);
    });
    ready.catch(() => { ready = null; if (frame) frame.remove(); });       // a later page tries again
    return ready;
  };
  const drawn = (code) => open().then(() => new Promise((resolve) => {
    const id = ++n;
    const late = setTimeout(() => { waiting.delete(id); resolve({ error: "it took too long to draw" }); }, 30000);
    waiting.set(id, (d) => { clearTimeout(late); resolve(d); });
    frame.contentWindow.postMessage({ id, code }, "*");
  }));
  const show = async (fig) => {
    const src = fig.querySelector("pre.diagram-src");
    if (!src || fig.dataset.drawn) return;
    fig.dataset.drawn = "wait";
    let d;
    try { d = await drawn(src.textContent); } catch (e) { d = { error: e.message }; }
    if (!fig.isConnected) return;
    if (d.error || !d.svg) {
      fig.dataset.drawn = "no";
      const why = document.createElement("figcaption");
      why.className = "flag amber";
      why.textContent = "This diagram could not be drawn (" + (d.error || "nothing came back") + "). Its text:";
      fig.prepend(why);
      return;
    }
    const img = new Image();
    img.alt = "Diagram: " + src.textContent.trim().split("\n")[0].slice(0, 80);
    img.width = d.width; img.height = d.height;
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(d.svg);
    // On a narrow screen a wide diagram is not shrunk until nobody can read it: it keeps six tenths of its
    // size and is moved sideways with a finger. A tap shows it at full size.
    img.style.minWidth = Math.round(d.width * 0.6) + "px";
    const view = document.createElement("div");
    view.className = "diagram-view";
    view.tabIndex = 0;
    view.setAttribute("role", "button");
    view.setAttribute("aria-label", img.alt + ". Show it at full size, or fitted to the page.");
    view.appendChild(img);
    const toggle = () => view.classList.toggle("wide");
    view.addEventListener("click", toggle);
    view.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    const text = document.createElement("details");
    text.className = "raw";
    const label = document.createElement("summary");
    label.textContent = "The diagram as text";
    text.append(label, src);
    fig.append(view, text);
    fig.dataset.drawn = "yes";
  };
  // Only what the reader can see is drawn: a document inside a closed <details> waits until it is opened.
  const visible = (fig) => !!fig.offsetParent;
  window.drawDiagrams = (root) => {
    (root && root.querySelectorAll ? root : document).querySelectorAll("figure.diagram:not([data-drawn])")
      .forEach((fig) => { if (visible(fig)) show(fig); });
  };
  addEventListener("load", () => window.drawDiagrams());
  document.addEventListener("htmx:afterSettle", () => window.drawDiagrams());
  document.addEventListener("toggle", (e) => { if (e.target.open) window.drawDiagrams(e.target); }, true);
})();
