// Runs in the frame that draws diagrams (served at /ui/diagram-frame). The frame has no origin of its own: no
// cookie of the hub, no reach into the page that holds it, and its content policy lets it load nothing but this
// script and Mermaid. It is sent the text of a diagram and answers with a picture of it, as SVG text. The page
// shows that as an image, where nothing inside it runs.
(() => {
  const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
  const common = {
    startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true, htmlLabels: false,
    maxTextSize: 60000, maxEdges: 400, fontFamily: FONT, theme: "base",
    sequence: { useMaxWidth: false }, class: { useMaxWidth: false }, state: { useMaxWidth: false },
    er: { useMaxWidth: false },
  };
  // Two looks. "classic" is the classic view's. "clear" is the new view's: white boxes with a dark edge, straight
  // lines, groups as quiet dashed areas, stores tinted, so a drawing reads as a drawing and not as decoration.
  const LOOKS = {
    classic: {
      themeVariables: {
        fontFamily: FONT, fontSize: "15px", primaryColor: "#e4deff", primaryTextColor: "#15131d",
        primaryBorderColor: "#5b3df5", lineColor: "#5b5868", secondaryColor: "#d6f4e2", tertiaryColor: "#fff0bf",
        background: "#ffffff", mainBkg: "#e4deff", noteBkgColor: "#fff0bf", noteTextColor: "#15131d",
        actorBkg: "#e4deff", actorBorder: "#5b3df5", signalColor: "#15131d", signalTextColor: "#15131d",
        labelBoxBkgColor: "#e4deff", labelBoxBorderColor: "#5b3df5", edgeLabelBackground: "#ffffff",
      },
      flowchart: { useMaxWidth: false, curve: "basis" },
    },
    clear: {
      themeVariables: {
        fontFamily: FONT, fontSize: "16px", primaryColor: "#ffffff", primaryTextColor: "#13201c",
        primaryBorderColor: "#13201c", lineColor: "#44524d", secondaryColor: "#e3eafc", tertiaryColor: "#f3f6f4",
        background: "#ffffff", mainBkg: "#ffffff", nodeBorder: "#13201c", clusterBkg: "#f3f6f4",
        clusterBorder: "#9aa7a1", titleColor: "#13201c", noteBkgColor: "#fbefd2", noteTextColor: "#13201c",
        noteBorderColor: "#b97800", actorBkg: "#ffffff", actorBorder: "#13201c", actorTextColor: "#13201c",
        actorLineColor: "#9aa7a1", signalColor: "#13201c", signalTextColor: "#13201c", labelBoxBkgColor: "#e3eafc",
        labelBoxBorderColor: "#2456d6", labelTextColor: "#13201c", loopTextColor: "#13201c",
        activationBkgColor: "#e3eafc", activationBorderColor: "#2456d6", edgeLabelBackground: "#ffffff",
        classText: "#13201c",
      },
      themeCSS: ".node rect,.node polygon,.node circle,.node path,.node ellipse{stroke-width:1.6px}"
        + ".node rect.basic{rx:9px;ry:9px}"
        + ".node path{fill:#e3eafc;stroke:#2456d6}"
        + ".cluster rect{rx:14px;ry:14px;stroke-dasharray:5 4;stroke-width:1.2px}"
        + ".cluster-label text,.cluster-label span{font-weight:600;paint-order:stroke;stroke:#f3f6f4;stroke-width:6px;stroke-linejoin:round}"
        + ".flowchart-link,.relation,.messageLine0,.messageLine1,.transition{stroke-width:1.6px}"
        + ".edgeLabel text{font-size:13.5px}"
        + ".classGroup rect,.classBox{rx:6px;ry:6px}",
      flowchart: { useMaxWidth: false, curve: "stepAfter", nodeSpacing: 46, rankSpacing: 58, wrappingWidth: 260,
        subGraphTitleMargin: { top: 10, bottom: 6 } },
    },
  };
  let look = "";
  // Lines with right angles end in an arrow that points the way the chart runs: down in a chart drawn from the
  // top, sideways in one drawn from the left.
  const sideways = (code) => /^\s*(?:flowchart|graph)\s+(?:LR|RL)\b/m.test(String(code).replace(/^\s*%%.*$/gm, ""));
  const dress = (as, code) => {
    const k = Object.prototype.hasOwnProperty.call(LOOKS, as) ? as : "classic";
    const turn = k === "clear" && sideways(code) ? "stepBefore" : "";
    if (k + turn === look) return;
    const made = { ...common, ...LOOKS[k] };
    if (turn) made.flowchart = { ...made.flowchart, curve: turn };
    mermaid.initialize(made);
    look = k + turn;
  };
  dress("classic", "");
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
  const draw = async (id, code, as) => {
    try {
      dress(as, code);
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
    const as = typeof e.data.look === "string" ? e.data.look : "classic";
    last = last.then(() => draw(id, code, as));        // one at a time: Mermaid keeps state while it draws
  });
  parent.postMessage({ ready: true }, "*");
})();
