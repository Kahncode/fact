// Insights: the project overview (web/src/routes/insights.tsx, web/src/components/insights/project-insights.tsx), its
// dashboard picked in the left sidebar, over a range switched in the bar pinned to the top.
(() => {
  const C = INSIGHT_CHARTS;
  const RANGE = { "7 days": 7, "30 days": 30, "90 days": 90 };

  /** The overview's numbers over `n` days, or the few of a project that has barely started (`sparse`). */
  function world(n, sparse = false) {
    const labels = C.days(n);
    const zero = (values) => values.map((v, i) => (sparse ? ([n - 3, n - 1].includes(i) ? Math.min(v, 1) : 0) : v));
    const auto = zero(C.series(n, 1, 5, 2)), human = zero(C.series(n, 3, 3, 1.5));
    const other = sparse ? labels.map(() => 0) : C.series(n, 5, 1, 1), failed = zero(C.series(n, 2, 1, 1));
    const costs = C.series(n, 4, 13, 5).map((v, i) => (sparse && !auto[i] && !human[i] && !failed[i] ? 0 : v + ((i * 37) % 100) / 100));
    return { labels, auto, human, other, failed, costs, opened: zero(C.series(n, 6, 3, 2)), resolved: zero(C.series(n, 0, 3, 2)) };
  }
  const runsChart = (w) => ({
    title: "Runs per day", unit: "runs", one: "run", labels: w.labels,
    buckets: [{ label: "Auto merged", color: "var(--chart-auto-merged)", values: w.auto }, { label: "Human review", color: "var(--chart-human-review)", values: w.human }, { label: "Other", color: "var(--chart-other)", values: w.other }, { label: "Failed", color: "var(--chart-failed)", values: w.failed }],
  });
  const mergedChart = (w) => ({
    title: "Change sets merged per day", unit: "change sets", one: "change set", labels: w.labels,
    buckets: [{ label: "No human action", color: "var(--chart-auto-merged)", values: w.auto }, { label: "Human action", color: "var(--chart-human-review)", values: w.human }],
  });

  /** The six headline tiles (`InsightTiles`): Runs, Needed a human and Auto merged link to their runs. */
  function tiles(w, { unknown, sparse }) {
    const runs = C.sum([...w.auto, ...w.human, ...w.other, ...w.failed]);
    const done = C.sum([...w.auto, ...w.human]);
    const cost = C.sum(w.costs);
    const linked = (html) => html.replace('class="fx-stat ', 'class="fx-stat linked ').replace("<div ", `<div${go("runs")} `);
    return [
      linked(stat("Runs", runs)),
      stat("Tasks done", done),
      stat("Total cost", `$${cost.toFixed(2)}${unknown ? "+" : ""}`, unknown ? "4 steps reported no cost" : ""),
      stat("Average cost per task", done ? C.usd(cost / done) : "—", done ? "" : "No task done"),
      linked(stat("Needed a human", sparse ? "50%" : "34%", "of finished runs")),
      linked(stat("Auto merged", sparse ? "50%" : "61%", "of merged PRs")),
    ];
  }

  /** Tokens per harness and model (`TokensTable`), the window's total last. */
  function tokens(phone, sparse) {
    const rows = sparse
      ? [["claude-code / claude-opus-5-5", "9", "48.2K", "1.1M", "96.4K", "38.7K", "$6.12", "—"]]
      : [["claude-code / claude-opus-5-5", "412", "2.3M", "61.4M", "4.8M", "1.9M", "$318.40", "—"], ["claude-code / claude-sonnet-5-5", "186", "940K", "22.8M", "1.7M", "612K", "$64.90", "—"], ["codex / gpt-6.2-sol", "38", "310K", "4.1M", "—", "204K", "$22.10", "4 steps"]];
    if (phone) return list(rows.map((r) => ({ title: r[0], facts: [`${r[1]} steps`, mono(r[6]), `output ${r[5]}`] })));
    const hint = (h) => `<span class="hint">${h}</span>`;
    const cols = ["Harness / model", ["Steps", "num"], [hint("Uncached input"), "num"], [hint("Cache read"), "num"], [hint("Cache write"), "num"], [hint("Output"), "num"], ["Total known cost", "num"], [hint("No cost reported"), "num"]];
    const foot = sparse ? ["Total", "9", "48.2K", "1.1M", "96.4K", "38.7K", "$6.12", "—"] : ["Total", "636", "3.6M", "88.3M", "6.5M", "2.7M", "$405.40", "4 steps"];
    return table(cols, rows.map((r) => [`<b style="font-weight:500;white-space:nowrap">${r[0]}</b>`, ...r.slice(1).map(mono)]), { foot });
  }

  const ranges = (current) => `<div class="end">${Object.keys(RANGE).map((r) => filter(r, undefined, r === current)).join("")}</div>`;
  const rangeBar = (current) => `<div class="fx-rangebar" role="region" aria-label="Time range">${C.spanOf(RANGE[current])}${ranges(current)}</div>`;
  const STATES = ["7 days", "30 days", "90 days", "A bar segment focused", "Some costs unknown", "Too little data", "No runs in this range", "First day", "Loading", "Error", "Public visitor", "Picking a dashboard"];
  const rangeOf = (state) => (RANGE[state] ? state : "7 days");

  /** The dashboard under the bar, in a state: its charts, or what takes their place. */
  function body(state, phone) {
    if (state === "Loading") return loading("Loading the insights…", { page: true });
    if (state === "Error") return errorBox("Could not load the insights: the API did not answer.");
    if (state === "No runs in this range") return empty("boat", "No runs in this range", "A quiet stretch.", phone ? "section" : "page");
    if (state === "First day") return empty("seedling", "The first numbers show tomorrow", "Insights counts full days, up to yesterday.", phone ? "section" : "page");
    const sparse = state === "Too little data";
    const w = world(RANGE[rangeOf(state)], sparse);
    const unknown = state === "Some costs unknown" ? [1, 4] : [];
    const n = w.labels.length;
    const focus = state === "A bar segment focused" ? { index: w.failed.findLastIndex((v) => v > 0), bucket: "Failed" } : sparse ? { index: n - 1, bucket: "Auto merged" } : undefined;
    const draw = () => [C.dayBars(mergedChart(w)), C.dayBars(runsChart(w), { focus }), C.costChart(w.labels, w.costs, { unknown }), C.actionsChart(w.labels, w.opened, w.resolved)];
    const [merged, runs, cost, actions] = C.narrow(draw, phone ? 360 : 440);
    const tileRow = `<div class="${phone ? "fx-stats2" : "fx-stats6"}">${tiles(w, { unknown: unknown.length > 0, sparse }).join("")}</div>`;
    const charts = phone ? merged + runs + cost + actions : `<div class="fx-two">${merged}${runs}</div><div class="fx-two">${cost}${actions}</div>`;
    return `${tileRow}${charts}<section class="fx-chart">${sectionHead("Tokens")}${tokens(phone, sparse)}</section>`;
  }

  const NAV = () => C.linkNav(sideNav([["Overview", "insights"], { group: "Workflows", items: [["standard", "workflow"], ["planning", "workflow"]] }], "Overview"), { standard: ["insights-workflow"], planning: ["insights-workflow"] });

  function desktop(state) {
    const head = pageHead("Insights", "", `<p class="cap" style="font-size:14px;line-height:20px">Overview</p>`);
    const main = C.withSide(NAV(), `${head}${rangeBar(rangeOf(state))}${body(state, false)}`);
    return (state === "Public visitor" ? C.banner("public") : "") + page(main);
  }

  const dashboards = () =>
    sheet([{ title: "Insights" }, { row: ["insights", "Overview"], current: true }, { title: "Workflows" }, { row: ["workflow", "standard"] }, { row: ["workflow", "planning"] }], "Insights");

  function phone(state) {
    const top = `${C.phoneTitle("Insights")}${C.pickerBtn("Overview", "insights")}<div class="row" style="gap:4px">${Object.keys(RANGE).map((r) => filter(r, undefined, r === rangeOf(state))).join("")}</div>${C.spanOf(RANGE[rangeOf(state)])}`;
    return (state === "Public visitor" ? C.banner("public") : "") + top + body(state, true) + (state === "Picking a dashboard" ? dashboards() : "");
  }

  screen({
    id: "insights",
    area: "Insights",
    name: "Insights: Overview",
    tab: "Insights",
    note: "What the work costs, how long it takes, where it fails and what waits on a person, over 7, 30 or 90 days. Every count with runs behind it opens them in Runs.",
    states: STATES,
    desktop,
    phone,
  });
})();
