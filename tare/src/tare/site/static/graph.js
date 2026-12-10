// The module graph of tare's dashboard, drawn with Cytoscape.js: zoom with the wheel, pan by dragging the
// background, drag a module to move it, click a module to pick it (its links stand out, the rest fades), click the
// background to let go. Cycle breakers are the thick links in the alert colour.
"use strict";

const TareGraph = (() => {
  let cy = null;

  function style(css) {
    const ink = css("--text-primary");
    const quiet = css("--axis");
    const breaker = css("--series-8");
    return [
      { selector: "node", style: {
        label: "data(label)", "font-size": 10, color: ink, "text-valign": "bottom", "text-margin-y": 3,
        "background-color": css("--series-1"), width: "data(size)", height: "data(size)",
        "text-background-color": css("--surface"), "text-background-opacity": 0.7, "text-background-padding": 1,
      } },
      { selector: "edge", style: {
        width: 1, "line-color": quiet, "target-arrow-color": quiet, "target-arrow-shape": "triangle",
        "arrow-scale": 0.6, "curve-style": "bezier", opacity: 0.6,
      } },
      { selector: "edge.breaker", style: {
        width: 3, "line-color": breaker, "target-arrow-color": breaker, opacity: 1, "z-index": 10,
      } },
      { selector: "node.picked", style: { "background-color": css("--series-4"), "font-weight": 600 } },
      { selector: "edge.outgoing", style: { "line-color": css("--series-1"), "target-arrow-color": css("--series-1"), opacity: 1 } },
      { selector: "edge.incoming", style: { "line-color": css("--series-3"), "target-arrow-color": css("--series-3"), opacity: 1 } },
      { selector: "edge.breaker.outgoing, edge.breaker.incoming", style: { "line-color": breaker, "target-arrow-color": breaker } },
      { selector: ".faded", style: { opacity: 0.12 } },
    ];
  }

  // A node's size grows with the modules it holds (a Python package's child squashes its descendants).
  const size = (modules) => 14 + Math.min(34, 6 * Math.sqrt(Math.max(0, modules - 1)));

  function elements(graph) {
    return [
      ...graph.nodes.map((node) => ({ data: { id: node.id, label: node.label, size: size(node.modules) } })),
      ...graph.links.map((link, index) => ({
        data: { id: `link-${index}`, source: link.source, target: link.target },
        classes: link.breaker ? "breaker" : "",
      })),
    ];
  }

  function clear() {
    if (cy) cy.elements().removeClass("faded picked outgoing incoming");
  }

  function pick(id) {
    clear();
    const node = cy.getElementById(id);
    if (!node.length) return;
    const outgoing = node.outgoers("edge");
    const incoming = node.incomers("edge");
    const near = node.union(outgoing).union(incoming).union(outgoing.targets()).union(incoming.sources());
    cy.elements().difference(near).addClass("faded");
    node.addClass("picked");
    outgoing.addClass("outgoing");
    incoming.addClass("incoming");
  }

  // Draw a graph in `container`; `onPick(id)` hears a module picked, `onPick(null)` the background clicked.
  function draw(container, graph, css, onPick) {
    if (cy) cy.destroy();
    cy = cytoscape({
      container,
      elements: elements(graph),
      style: style(css),
      layout: { name: "cose", animate: false, nodeDimensionsIncludeLabels: true, nodeRepulsion: () => 12000,
        idealEdgeLength: () => 60, padding: 20 },
      minZoom: 0.05,
      maxZoom: 4,
    });
    cy.on("tap", "node", (event) => {
      pick(event.target.id());
      onPick(event.target.id());
    });
    cy.on("tap", (event) => {
      if (event.target !== cy) return;
      clear();
      onPick(null);
    });
  }

  function fit() {
    if (cy) cy.fit(undefined, 20);
  }

  function restyle(css) {
    if (cy) cy.style(style(css));
  }

  return { draw, fit, restyle, pick };
})();
