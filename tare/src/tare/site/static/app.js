// tare's dashboard: loads data.json, draws each chart of charts.js with Chart.js, the module graphs of graph.js, and
// the layout and tools tables.
"use strict";

(() => {
  const state = { range: "all", resolution: "daily", scale: "linear", theme: "auto" };
  const drawn = [];
  let data = { title: "", days: [], graphs: [] };

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const number = (value) => (value == null ? "–" : Number(value).toLocaleString("en-US"));

  function el(tag, props = {}, children = []) {
    const node = Object.assign(document.createElement(tag), props);
    for (const child of [].concat(children)) node.append(child instanceof Node ? child : String(child));
    return node;
  }

  function daysInRange() {
    const days = data.days;
    if (state.range === "all" || !days.length) return days;
    const end = new Date(`${days[days.length - 1].date}T00:00:00Z`);
    end.setUTCDate(end.getUTCDate() - Number(state.range) + 1);
    const start = end.toISOString().slice(0, 10);
    return days.filter((day) => day.date >= start);
  }

  function colourOf(line, index) {
    return line.ramp ? css(`--ramp-${Math.min(line.ramp, 6)}`) : css(`--series-${(index % 8) + 1}`);
  }

  function dataset(spec, line, index, buckets) {
    const colour = colourOf(line, index);
    const values = buckets.map((bucket) => line.value(bucket));
    const common = { label: line.label, data: values, borderColor: colour, backgroundColor: colour };
    if (spec.type === "bar") {
      // stacked segments keep a thin gap of the surface between them
      const gap = spec.stacked ? { borderColor: css("--surface"), borderWidth: { top: 1 } } : { borderWidth: 0 };
      return { ...common, ...gap, borderRadius: 2, maxBarThickness: 24 };
    }
    return { ...common, borderWidth: 2, pointRadius: buckets.length > 1 ? 0 : 4, pointHoverRadius: 5, spanGaps: false,
      tension: 0 };
  }

  function options(spec, lines) {
    const ink = css("--text-secondary");
    const grid = css("--grid");
    const log = spec.log && state.scale === "log";
    const axis = { ticks: { color: ink }, grid: { color: grid }, border: { color: css("--axis") } };
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: lines.length > 1, position: "bottom", labels: { color: ink, boxWidth: 12, boxHeight: 12 } },
        tooltip: { callbacks: { label: (item) => ` ${item.dataset.label}: ${number(item.raw)}` } },
      },
      scales: {
        x: { ...axis, stacked: Boolean(spec.stacked), grid: { display: false }, ticks: { color: ink, maxTicksLimit: 8 } },
        y: { ...axis, stacked: Boolean(spec.stacked), type: log ? "logarithmic" : "linear", beginAtZero: !log },
      },
    };
  }

  function drawChart(spec, card, days) {
    const lines = spec.series(data.days);
    const buckets = TareCharts.buckets(days, spec.weekly ? "weekly" : state.resolution);
    const datasets = lines.map((line, index) => dataset(spec, line, index, buckets));
    const plot = card.querySelector(".plot");
    const measured = datasets.some((set) => set.data.some((value) => value != null));
    plot.replaceChildren();
    if (!measured) {
      plot.append(el("p", { className: "missing", textContent: "Not measured in this range" }));
      return;
    }
    const canvas = el("canvas", { role: "img", ariaLabel: `${spec.title}: ${spec.note}` });
    plot.append(canvas);
    const labels = buckets.map((bucket) => bucket.label);
    drawn.push(new Chart(canvas, { type: spec.type || "line", data: { labels, datasets }, options: options(spec, lines) }));
  }

  const WINDOWS = ["14", "30"];
  const TOP_FILES = 20;
  const percent = (part, whole) => (whole ? `${(Math.round((1000 * part) / whole) / 10).toFixed(1)}%` : "–");

  // Per module and per file, the rework of the days in range, summed per window (only the days it matured for).
  function drawRework(days) {
    const modules = {};
    const files = {};
    for (const day of days) {
      for (const window of WINDOWS) {
        const fate = day.rework?.[window];
        if (!fate) continue;
        for (const [name, counts] of Object.entries(fate.modules)) {
          const entry = (modules[name] ??= { 14: { added: 0, reworked: 0 }, 30: { added: 0, reworked: 0 } });
          entry[window].added += counts.added;
          entry[window].reworked += counts.reworked;
        }
        for (const [path, reworked] of Object.entries(fate.files)) {
          const entry = (files[path] ??= { 14: 0, 30: 0 });
          entry[window] += reworked;
        }
      }
    }
    const moduleRows = Object.entries(modules)
      .sort((a, b) => b[1][30].reworked - a[1][30].reworked || b[1][14].reworked - a[1][14].reworked)
      .map(([name, entry]) => el("tr", {}, [
        el("td", { textContent: name === "." ? ". (root)" : name }),
        el("td", { className: "number" }, number(entry[14].added)),
        el("td", { className: "number" }, percent(entry[14].reworked, entry[14].added)),
        el("td", { className: "number" }, percent(entry[30].reworked, entry[30].added)),
      ]));
    const fileRows = Object.entries(files)
      .sort((a, b) => b[1][30] - a[1][30] || b[1][14] - a[1][14] || a[0].localeCompare(b[0]))
      .slice(0, TOP_FILES)
      .map(([path, entry]) => el("tr", {}, [
        el("td", { textContent: path }),
        el("td", { className: "number" }, number(entry[14])),
        el("td", { className: "number" }, number(entry[30])),
      ]));
    document.getElementById("rework-tables").replaceChildren(
      table("Rework by module", ["module", "lines added", "reworked in 14 days", "in 30 days"], moduleRows),
      table(`The ${TOP_FILES} most reworked files`, ["file", "lines reworked in 14 days", "in 30 days"], fileRows),
    );
  }

  function drawCharts() {
    drawn.splice(0).forEach((chart) => chart.destroy());
    const days = daysInRange();
    drawRework(days);
    document.querySelectorAll(".card[data-chart]").forEach((card) => {
      drawChart(TareCharts.CHARTS[Number(card.dataset.chart)], card, days);
    });
  }

  function cards() {
    TareCharts.CHARTS.forEach((spec, index) => {
      const card = el("article", { className: "card" }, [
        el("h3", { textContent: spec.title }),
        el("p", { className: "note", textContent: spec.note }),
        el("div", { className: "plot" }),
      ]);
      card.dataset.chart = String(index);
      document.querySelector(`.grid[data-section="${spec.section}"]`).append(card);
    });
  }

  function table(caption, head, rows) {
    return el("table", {}, [
      el("caption", { textContent: caption }),
      el("thead", {}, el("tr", {}, head.map((name) => el("th", { textContent: name })))),
      el("tbody", {}, rows),
    ]);
  }

  function countRows(counts) {
    return Object.entries(counts || {})
      .sort((a, b) => b[1] - a[1])
      .map(([name, files]) => el("tr", {}, [el("td", { textContent: name }), el("td", { className: "number" }, number(files))]));
  }

  function drawLayout(day) {
    const layout = day.layout;
    const files = { tests: layout.tests, generated: layout.generated, docs: layout.docs, excluded: layout.excluded };
    const config = Object.entries(layout.config || {}).map(([key, value]) =>
      el("tr", {}, [el("td", { textContent: key }), el("td", { textContent: JSON.stringify(value) })]),
    );
    const commit = [["commit", (day.commit || "").slice(0, 12)], ["tare", day.tare]].map(([key, value]) =>
      el("tr", {}, [el("td", { textContent: key }), el("td", { textContent: value || "–" })]),
    );
    document.getElementById("layout-tables").replaceChildren(
      table("Languages", ["language", "files"], countRows(layout.languages)),
      table("Modules", ["module", "files"], countRows(layout.modules)),
      table("Files by category", ["category", "files"], countRows(files)),
      table("tare.yaml and commit", ["key", "value"], [...commit, ...config]),
    );
  }

  // One row per run of days with the same versions; a version that moved from the row before stands out.
  function drawTools() {
    const names = [...new Set(data.days.flatMap((day) => Object.keys(day.tools || {})))].sort();
    const runs = [];
    for (const day of data.days) {
      const versions = { tare: day.tare, ...day.tools };
      const previous = runs[runs.length - 1];
      if (previous && JSON.stringify(previous.versions) === JSON.stringify(versions)) previous.to = day.date;
      else runs.push({ from: day.date, to: day.date, versions });
    }
    const rows = runs.reverse().map((run, index, all) => {
      const older = all[index + 1];
      const cells = ["tare", ...names].map((name) => {
        const changed = older && older.versions[name] !== run.versions[name];
        return el("td", { className: changed ? "changed" : "", textContent: run.versions[name] || "–" });
      });
      const span = run.from === run.to ? run.from : `${run.from} – ${run.to}`;
      return el("tr", {}, [el("td", { textContent: span }), ...cells]);
    });
    document.getElementById("tools").replaceChildren(table("Versions per day", ["days", "tare", ...names], rows));
  }

  function fillDays() {
    const picker = document.getElementById("day");
    const options = [...data.days].reverse().map((day, index) => el("option", { value: String(data.days.length - 1 - index), textContent: day.date }));
    picker.replaceChildren(...options);
    picker.addEventListener("change", () => drawLayout(data.days[Number(picker.value)]));
    drawLayout(data.days[data.days.length - 1]);
  }

  // --- the module graph of the package or project picked, its cycle breakers and every graph's counts

  const graphs = () => data.graphs || [];

  function graphHint() {
    document.getElementById("graph-detail").replaceChildren(
      el("p", { className: "note", textContent: "Click a module to see what it imports and what imports it." }),
    );
  }

  // What one module imports and what imports it, each with the number of imports and whether a cycle breaker is one.
  function drawPicked(graph, id) {
    if (id == null) return graphHint();
    const labels = Object.fromEntries(graph.nodes.map((node) => [node.id, node]));
    const row = (other, link) => el("tr", {}, [
      el("td", { title: other }, [labels[other]?.label ?? other, link.breaker ? el("span", { className: "breaker", textContent: " cycle breaker" }) : ""]),
      el("td", { className: "number" }, number(link.imports)),
    ]);
    const imports = graph.links.filter((link) => link.source === id).map((link) => row(link.target, link));
    const dependents = graph.links.filter((link) => link.target === id).map((link) => row(link.source, link));
    const node = labels[id];
    const modules = node && node.modules > 1 ? ` (${number(node.modules)} modules)` : "";
    document.getElementById("graph-detail").replaceChildren(
      el("h3", { textContent: `${id}${modules}` }),
      table(`Imports (${imports.length})`, ["module", "imports"], imports),
      table(`Imported by (${dependents.length})`, ["module", "imports"], dependents),
    );
  }

  function graphTables(graph) {
    const breakers = graph.cycle_breakers.map(([importer, imported]) =>
      el("tr", {}, [el("td", { textContent: importer }), el("td", { textContent: imported })]));
    const counts = graphs().map((each) => el("tr", {}, [
      el("td", { textContent: each.label }),
      el("td", { className: "number" }, number(each.modules)),
      el("td", { className: "number" }, number(each.edges)),
      el("td", { className: "number" }, number(each.cycle_breakers.length)),
      el("td", { className: "number" }, number(each.cycles.length)),
    ]));
    document.getElementById("graph-tables").replaceChildren(
      table(`Cycle breakers of ${graph.label} (${breakers.length})`, ["importer", "imported"], breakers),
      table("Every package and project", ["package", "modules", "edges", "cycle breakers", "cycles"], counts),
    );
  }

  function showGraph(index) {
    const graph = graphs()[index];
    const level = graph.language === "python" ? "each node a child of the package, its descendants squashed into it"
      : "each node a file";
    document.getElementById("graph-note").textContent =
      `${number(graph.nodes.length)} nodes, ${number(graph.links.length)} links (${level}); `
      + `${number(graph.cycle_breakers.length)} cycle breakers drawn thick in red`;
    graphHint();
    graphTables(graph);
    TareGraph.draw(document.getElementById("graph"), graph, css, (id) => drawPicked(graph, id));
  }

  function fillGraphs() {
    const all = graphs();
    const card = document.getElementById("graph-card");
    document.getElementById("graph-missing").hidden = all.length > 0;
    card.querySelectorAll(".graph-head, .graph-body, #graph-tables").forEach((part) => (part.hidden = !all.length));
    if (!all.length || typeof cytoscape === "undefined") return;
    const picker = document.getElementById("graph-package");
    picker.replaceChildren(...all.map((graph, index) => el("option", {
      value: String(index), textContent: `${graph.label} (${number(graph.cycle_breakers.length)} cycle breakers)`,
    })));
    // the most tangled first: the most cycle breakers, then the most edges
    const first = all.reduce((best, graph, index) => {
      const top = all[best];
      return graph.cycle_breakers.length > top.cycle_breakers.length
        || (graph.cycle_breakers.length === top.cycle_breakers.length && graph.edges > top.edges) ? index : best;
    }, 0);
    picker.value = String(first);
    picker.addEventListener("change", () => showGraph(Number(picker.value)));
    document.getElementById("graph-fit").addEventListener("click", () => TareGraph.fit());
    showGraph(first);
  }

  function applyTheme() {
    if (state.theme === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = state.theme;
  }

  function listen() {
    document.getElementById("controls").addEventListener("change", (event) => {
      state[event.target.name] = event.target.value;
      if (event.target.name === "theme") {
        applyTheme();
        TareGraph.restyle(css);
      }
      drawCharts();
    });
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (state.theme !== "auto") return;
      TareGraph.restyle(css);
      drawCharts();
    });
  }

  async function start() {
    const response = await fetch("data.json", { cache: "no-cache" });
    data = await response.json();
    if (!data.days.length) {
      document.getElementById("empty").hidden = false;
      document.querySelectorAll("section").forEach((section) => (section.hidden = true));
      return;
    }
    const days = data.days;
    document.getElementById("span").textContent =
      `${days.length} days measured by tare, ${days[0].date} to ${days[days.length - 1].date}`;
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    cards();
    fillDays();
    drawTools();
    listen();
    drawCharts();
    fillGraphs();
  }

  document.addEventListener("DOMContentLoaded", start);
})();
