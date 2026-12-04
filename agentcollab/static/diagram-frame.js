// Runs in the frame that draws diagrams (served at /ui/diagram-frame). The frame has no origin of its own: no
// cookie of the hub, no reach into the page that holds it, and its content policy lets it load nothing but this
// script and Mermaid. It is sent the text of a diagram and answers with a picture of it, as SVG text. The page
// shows that as an image, where nothing inside it runs.
(() => {
  const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
  mermaid.initialize({
    startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true, htmlLabels: false,
    maxTextSize: 60000, maxEdges: 400, fontFamily: FONT, theme: "base",
    themeVariables: {
      fontFamily: FONT, fontSize: "15px", primaryColor: "#e4deff", primaryTextColor: "#15131d",
      primaryBorderColor: "#5b3df5", lineColor: "#5b5868", secondaryColor: "#d6f4e2", tertiaryColor: "#fff0bf",
      background: "#ffffff", mainBkg: "#e4deff", noteBkgColor: "#fff0bf", noteTextColor: "#15131d",
      actorBkg: "#e4deff", actorBorder: "#5b3df5", signalColor: "#15131d", signalTextColor: "#15131d",
      labelBoxBkgColor: "#e4deff", labelBoxBorderColor: "#5b3df5", edgeLabelBackground: "#ffffff",
    },
    flowchart: { useMaxWidth: false, curve: "basis" }, sequence: { useMaxWidth: false },
    class: { useMaxWidth: false }, state: { useMaxWidth: false }, er: { useMaxWidth: false },
  });
  let n = 0, last = Promise.resolve();
  const sized = (svg) => {       // a picture needs a size of its own: Mermaid's fills whatever holds it
    const el = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
    if (el.nodeName !== "svg") throw new Error("Mermaid drew nothing");
    const box = (el.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    if (box.length === 4 && box[2] > 0 && box[3] > 0) {
      el.setAttribute("width", Math.ceil(box[2]));
      el.setAttribute("height", Math.ceil(box[3]));
      el.style.maxWidth = "";
    }
    el.style.background = "#ffffff";
    return { svg: new XMLSerializer().serializeToString(el), width: Math.ceil(box[2] || 0), height: Math.ceil(box[3] || 0) };
  };
  const draw = async (id, code) => {
    try {
      const made = await mermaid.render("d" + (++n), String(code));
      parent.postMessage({ id, ...sized(made.svg) }, "*");
    } catch (e) {
      // Mermaid's own words, without its list of every token it would have taken instead
      const why = String((e && e.message) || e).split("\n").slice(0, 4).join(" ").split(" Expecting ")[0];
      parent.postMessage({ id, error: why.replace(/\s+/g, " ").replace(/-{3,}\^?/g, "").trim().slice(0, 200) }, "*");
    } finally {         // what a failed drawing leaves in the page
      document.querySelectorAll("body > :not(script)").forEach((x) => x.remove());
    }
  };
  addEventListener("message", (e) => {
    if (e.source !== parent || !e.data || typeof e.data.code !== "string") return;
    const { id, code } = e.data;
    last = last.then(() => draw(id, code));        // one at a time: Mermaid keeps state while it draws
  });
  parent.postMessage({ ready: true }, "*");
})();
