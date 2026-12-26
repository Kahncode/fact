// Insights: one workflow's dashboard (web/src/components/insights/workflow-insights.tsx), picked in the sidebar's
// Workflows group: the version bar, headline numbers, run time and cost, the day charts, the stage graph and its table,
// the versions and the tokens; a stage picked opens its panel beside the page.
(() => {
  const C = INSIGHT_CHARTS;
  const N = 30;
  const LABELS = C.days(N);
  const VERSIONS = [
    { n: 3, first: "Dec 9", days: "Dec 9 – Dec 23", changed: "Added Verify · Removed Lint", runs: 54, ok: "86%", time: "38m", tries: "1.18", index: 15 },
    { n: 2, first: "Nov 30", days: "Nov 30 – Dec 8", changed: "Added Checks", runs: 32, ok: "81%", time: "44m", tries: "1.24", index: 6 },
    { n: 1, first: "Nov 12", days: "Nov 12 – Nov 29", changed: "", runs: 10, ok: "70%", time: "51m", tries: "1.31", index: -1 },
  ];
  // stage, runs, share, attempts, [once, twice, three, four+], time, its line, change, cost, its line, change, failed
  const STAGES = [
    ["Plan", 96, "100%", "1.0", [96, 0, 0, 0], "2m 10s", [3, 2, 2, 3, 2, 2], "−4%", "$0.18", [3, 3, 2, 2, 2, 2], "−2%", "0"],
    ["Implement", 96, "100%", "1.2", [80, 12, 3, 1], "14m 20s", [18, 17, 16, 15, 14, 14], "−9%", "$1.42", [1.7, 1.6, 1.6, 1.5, 1.4, 1.4], "−11%", "3 (3%)"],
    ["Verify", 93, "97%", "1.1", [84, 8, 1, 0], "3m 05s", [3, 3, 3], "—", "$0.21", [0.2, 0.2, 0.21], "—", "2 (2%)", 3],
    ["Checks", 91, "95%", "1.4", [62, 20, 6, 3], "6m 40s", [6, 6, 7, 6, 7, 7], "+5%", "$0.38", [0.35, 0.36, 0.38, 0.37, 0.39, 0.38], "+4%", "6 (7%)"],
    ["Review", 85, "89%", "1.3", [64, 17, 4, 0], "4m 12s", [5, 4, 4, 5, 4, 4], "−3%", "$0.31", [0.32, 0.31, 0.31, 0.3, 0.31, 0.31], "−1%", "1 (1%)"],
    ["Wait for CI", 84, "88%", "1.1", [76, 7, 1, 0], "9m 30s", [9, 10, 9, 9, 10, 9], "+2%", "$0.00", [], "0%", "2 (2%)"],
    ["Fix CI", 10, "10%", "1.1", [9, 1, 0, 0], "5m 40s", [5, 6, 5], "—", "$0.44", [0.4, 0.45, 0.44], "—", "1 (1%)"],
    ["Merge", 82, "85%", "1.0", [82, 0, 0, 0], "40s", [1, 1, 1, 1, 1, 1], "0%", "$0.00", [], "0%", "0"],
  ];
  const OLDER = [["Lint", 22, "23%", "1.1", [20, 2, 0, 0], "1m 50s", [2, 2, 2], "—", "$0.06", [0.06, 0.06], "—", "0"]];
  const STATES = ["Every version", "A version picked", "Stage panel open", "Waiting for you shown", "No runs in this range", "Loading", "Error"];

  const attempts = (b) => {
    const all = C.sum(b);
    const alpha = [0.35, 0.65, 1, 1];
    return `<span class="row" style="gap:8px;flex-wrap:nowrap"><span class="fx-attempts">${b.map((v, i) => (v ? `<i style="width:${(v / all) * 100}%;opacity:${alpha[i]}${i === 3 ? ";background:var(--sage-ink)" : ""}"></i>` : "")).join("")}</span>`;
  };
  const perRun = (value, line, delta) => `<span class="row" style="gap:8px;flex-wrap:nowrap;justify-content:flex-end"><span style="font-family:var(--font-mono);white-space:nowrap">${value}</span>${C.sparkline(line)}${delta === "—" ? muted("—") : C.change(delta)}</span>`;
  const stageRow = (s, picked) => ({
    cells: [`${s[0]}${s[12] ? ` ${tag(`new in v${s[12]}`, true)}` : ""}`, `${mono(s[1])} ${muted(s[2])}`, `${attempts(s[4])}${mono(s[3])}</span>`, perRun(s[5], s[6], s[7]), perRun(s[8], s[9], s[10]), mono(s[11])],
    selected: picked === s[0],
  });
  const hint = (h) => `<span class="hint">${h}</span>`;
  const STAGE_COLS = ["Stage", [hint("Runs"), "num"], hint("Attempts per run"), [hint("Time per run"), "num"], [hint("Cost per run"), "num"], [hint("Failed here"), "num"]];
  const stageTable = (rows, picked) => table(STAGE_COLS, rows.map((s) => stageRow(s, picked)));

  /** The stage graph (`RunGraph` with annotations): the run graph's shape, each node its time and attempts per run,
   * each edge out of a stage the share of the runs that reached it and took that edge. */
  const EXEC_OF = { Plan: "agent", Implement: "agent", Verify: "script", Checks: "checks", Review: "agent", "Wait for CI": "github", Merge: "github", "Fix CI": "agent" };
  const statLines = (s) => [`${s[5]} per run`, `${s[3]} ${s[3] === "1.0" ? "attempt" : "attempts"} per run`];
  function graph(picked) {
    const main = STAGES.filter((s) => s[0] !== "Fix CI");
    const fix = STAGES.find((s) => s[0] === "Fix CI");
    const node = (s) => [s[0], EXEC_OF[s[0]], "passed", null, 1];
    return RUN_GRAPH.graph(main.map(node), {
      lines: (i) => statLines(main[i]),
      selected: main.findIndex((s) => s[0] === picked),
      shares: { 1: "97%", 2: "98%", 3: "70%", 4: "99%", 5: "88%" },
      loops: [[3, 1, false, "30%"]],
      alts: [{ from: 5, back: 5, node: node(fix), lines: statLines(fix), share: "12%" }],
      aside: { nodes: [["Needs human", "gate", "passed", null, 1], ["Read the answer", "agent", "passed", null, 1]], lines: [["Asked in 6% of runs", "12m 30s waiting"], ["6 runs", "1m 05s per run"]] },
    });
  }

  function versionsTable(picked, phone) {
    if (phone) return list(VERSIONS.map((v) => ({ title: `v${v.n}${v.n === 3 ? " · Current" : ""}`, facts: [v.first, v.changed || "First", `${v.runs} runs`, v.ok] })));
    const rows = VERSIONS.map((v) => ({ cells: [`${mono(`<b>v${v.n}</b>`)}${v.n === 3 ? ` ${muted("Current")}` : ""}`, v.first, v.changed || muted("First"), mono(v.runs), mono(v.ok), mono(v.time), mono(v.tries)], selected: picked === v.n }));
    return table(["Version", "First ran", "What changed", ["Runs", "num"], ["Succeeded", "num"], [hint("Median total time"), "num"], [hint("Attempts per stage"), "num"]], rows);
  }

  /** The version bar: Every version, or one picked with its days, runs and what changed. */
  function versionBar(picked) {
    const v = VERSIONS.find((x) => x.n === picked);
    const ranges = `<div class="end">${["7 days", "30 days", "90 days"].map((r) => filter(r, undefined, r === "30 days")).join("")}</div>`;
    const about = v ? `<p><span>${v.days}</span><span>${mono(`<b>${v.runs}</b>`)} runs</span>${muted(v.changed)}</p>${btn("", { variant: "ghost", size: "icon-xs", icon: "close", aria: "Show every version" })}` : "";
    return `<div class="fx-rangebar${v ? " picked" : ""}" role="region" aria-label="Workflow version"><label>Version ${select(v ? `v${v.n} (current)` : "Every version")}</label>${about}${ranges}</div>`;
  }

  function headline(picked, phone, cols3) {
    const against = picked ? "vs v2" : "vs previous 30 days";
    const t = (k, v, d) => stat(k, v, `<b>${d}</b> ${against}`);
    const runs = t("Runs", picked ? 54 : 96, picked ? "+22" : "+10").replace('class="fx-stat ', 'class="fx-stat linked ').replace("<div ", `<div${go("runs")} `);
    const tiles = [runs, t("Succeeded", picked ? "86%" : "84%", picked ? "+5 pts" : "+3 pts"), t("Median total time", picked ? "38m" : "41m", "−9%"), t("Median machine time", picked ? "21m" : "23m", "−6%"), t("Average cost per run", picked ? "$2.41" : "$2.58", "−7%"), t("Attempts per stage", picked ? "1.18" : "1.21", "−0.06")];
    return `<div class="${phone ? "fx-stats2" : cols3 ? "fx-stats3" : "fx-stats6"}">${tiles.join("")}</div>`;
  }

  /** How long a run takes, or what a run costs (`RunTimeChart`, `RunCostChart`): a median over a band, per day. */
  function spreadChart(title, { cost, picked, view }) {
    const scale = cost ? 1 : view === "Waiting for you" ? 0.4 : 1;
    const base = C.series(N, cost ? 3 : 1, cost ? 2.4 : 40, cost ? 0.5 : 8);
    const cols = base.map((m, i) => ((i + 2) % 7 >= 5 ? null : { median: m * scale, low: m * scale * 0.7, high: m * scale * 1.45 }));
    const marks = VERSIONS.filter((v) => v.index >= 0).map((v) => ({ index: v.index, label: `v${v.n}`, version: v.n }));
    const fade = picked ? (i) => i < 15 : undefined;
    const fmt = cost ? (t) => `$${t}` : (t) => `${t}m`;
    const svg = C.spread(cols, { labels: LABELS, marks, fade, rings: cost ? [4, 18] : [], fmt, picked });
    const lg = C.legend([{ label: "Median", color: "var(--sage-ink)", mark: "ln", link: true }, { label: "Half of the runs (25th to 75th percentile)", color: "var(--sage)", mark: "ar" }, ...(cost ? [{ label: "No cost reported", color: "var(--status-waiting)", mark: "rg" }] : [])]);
    const controls = cost ? "" : seg(["Total time", "Machine time", "Waiting for you"], view);
    return `<section class="fx-chart">${C.head(title, controls)}${lg}${svg}</section>`;
  }

  function dayCharts(picked) {
    const fade = picked ? (i) => i < 15 : undefined;
    const a = C.series(N, 1, 3, 1.5), h = C.series(N, 3, 1, 1), o = C.series(N, 5, 0, 1), f = C.series(N, 2, 1, 0.8);
    const merged = { title: "Change sets merged per day", unit: "change sets", one: "change set", labels: LABELS, buckets: [{ label: "No human action", color: "var(--chart-auto-merged)", values: a }, { label: "Human action", color: "var(--chart-human-review)", values: h }] };
    const runs = { title: "Runs per day", unit: "runs", one: "run", labels: LABELS, buckets: [{ label: "Auto merged", color: "var(--chart-auto-merged)", values: a }, { label: "Human review", color: "var(--chart-human-review)", values: h }, { label: "Other", color: "var(--chart-other)", values: o }, { label: "Failed", color: "var(--chart-failed)", values: f }] };
    return [C.dayBars(merged, { fade }), C.dayBars(runs, { fade })];
  }

  const tokens = () =>
    `<section class="fx-chart">${sectionHead("Tokens")}${table(["Harness / model", ["Steps", "num"], [hint("Uncached input"), "num"], [hint("Cache read"), "num"], [hint("Cache write"), "num"], [hint("Output"), "num"], ["Total known cost", "num"], [hint("No cost reported"), "num"]], [["claude-code / claude-opus-5-5", "288", "1.6M", "42.0M", "3.3M", "1.3M", "$221.70", "—"], ["claude-code / claude-sonnet-5-5", "96", "480K", "11.9M", "880K", "301K", "$33.80", "—"]].map((r) => [`<span style="white-space:nowrap">${r[0]}</span>`, ...r.slice(1).map(mono)]), { foot: ["Total", "384", "2.1M", "53.9M", "4.2M", "1.6M", "$255.50", "—"] })}</section>`;

  /** The dashboard's sections, top to bottom, at a width. */
  function sections(state, phone) {
    const picked = state === "A version picked" ? 3 : undefined;
    const stage = state === "Stage panel open" ? "Implement" : undefined;
    const view = state === "Waiting for you shown" ? "Waiting for you" : "Total time";
    const draw = () => [spreadChart("How long a run takes", { picked, view }), spreadChart("What a run costs", { cost: true, picked }), ...dayCharts(picked)];
    const [time, cost, merged, runs] = C.narrow(draw, phone ? 360 : stage ? 520 : 600);
    const charts = phone || stage ? time + cost + merged + runs : `${time}${cost}<div class="fx-two">${merged}${runs}</div>`;
    const stageList = (rows) => list(rows.map((s) => ({ title: s[0], facts: [`${s[1]} runs`, `${s[3]} attempts`, mono(s[5]), mono(s[8]), `failed ${s[11]}`], to: ["insights-workflow", "Stage panel open"] })));
    const stages = phone ? stageList(STAGES) : stageTable(STAGES, stage);
    const older = picked ? "" : `<h5 style="font:600 16px/24px var(--font-heading);margin:16px 0 0">Not in the current version</h5>${phone ? stageList(OLDER) : stageTable(OLDER)}`;
    return `${headline(picked, phone, Boolean(stage))}${charts}${phone ? "" : graph(stage)}<section class="fx-chart">${sectionHead("Stages")}${stages}${older}</section><section class="fx-chart">${sectionHead("Versions")}${versionsTable(picked, phone)}</section>${phone ? "" : tokens()}`;
  }

  /** The stage panel (`StagePanel`): its time and cost per run day by day, runs by attempts, totals, tokens, failed runs. */
  function panel(phone) {
    const s = STAGES[1];
    const draw = () => C.spread(C.series(N, 2, 14, 3).map((m, i) => ((i + 2) % 7 >= 5 ? null : { median: m, low: m * 0.8, high: m * 1.3 })), { labels: LABELS, fmt: (t) => `${t}m`, height: 110 });
    const chart = `<section class="fx-chart"><div class="fx-chart-top"><h5>Time per run, day by day</h5></div>${C.narrow(draw, 360)}</section>`;
    const buckets = ["Once", "Twice", "Three times", "Four or more"].map((b, i) => `<li class="row" style="justify-content:space-between"><a href="#"${go("runs")} class="fx-link-mono" style="font-family:var(--font-sans)">${muted(b)}</a>${mono(`${s[4][i]} runs`)}</li>`).join("");
    const totals = `<div class="fx-stats2">${stat("Cost", "$136.32", "$1.42 per run", "", true)}${stat("Machine time", "22h 56m", "14m 20s per run", "", true)}${stat("Attempts", "117", "21 repeats", "", true)}${stat("Share of the workflow", "55%", "of cost · 41% of machine time", "", true)}</div>`;
    const tokensKv = keyValue([["Tokens", [["Uncached input", "820K"], ["Cache read", "24.1M"], ["Cache write", "1.9M"], ["Output", "760K"]]]]);
    const failed = list([["#224", "Fix the flaky login test", "2 h ago", "$2.08"], ["#219", "Paginate the run list", "3 days ago", "$1.94"], ["#207", "Drop the old webhook table", "8 days ago", "$2.71"]].map(([k, t, a, c]) => ({ title: t, facts: [dot("failed"), "Failed", mono(k), a, mono(c)], to: ["run", "Failed"] })));
    const close = phone ? "" : btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close the stage panel" });
    return `<div class="hd"><div class="stack" style="gap:2px"><h4 style="font-size:18px;line-height:28px">${s[0]}</h4>${muted(`${s[1]} runs reached it`)}</div>${close}</div>${chart}<section class="stack" style="gap:8px"><h5 style="font:600 16px/24px var(--font-heading);margin:0">Runs by attempts</h5><ul style="margin:0;padding:0;list-style:none" class="stack">${buckets}</ul></section><section class="stack" style="gap:8px"><h5 style="font:600 16px/24px var(--font-heading);margin:0">Totals</h5>${totals}</section>${tokensKv}<section class="stack" style="gap:8px">${sectionHead("Failed runs", 3, ["View all 3 in Runs", "runs"])}${failed}</section>`;
  }

  const NAV = () => C.linkNav(sideNav([["Overview", "insights"], { group: "Workflows", items: [["standard", "workflow"], ["planning", "workflow"]] }], "standard"), { Overview: ["insights"] });
  const subtitle = `<p class="cap" style="font-size:14px;line-height:20px">Workflow ${mono("<b>standard</b>")}</p>`;

  function inner(state, phone) {
    if (state === "Loading") return loading("Loading the insights…", { page: true });
    if (state === "Error") return errorBox("Could not load the insights of standard: the API did not answer.");
    if (state === "No runs in this range") {
      const none = (title, sketch) => `<section class="fx-chart">${sectionHead(title)}${empty(sketch, `No ${title.toLowerCase()} in this range`, "", "small")}</section>`;
      return `${none("Stages", "boat")}${none("Versions", "boat")}<section class="fx-chart">${sectionHead("Tokens")}${empty("clock", "No agent steps in this range", "", "small")}</section>`;
    }
    return sections(state, phone);
  }

  function desktop(state) {
    const picked = state === "A version picked" ? 3 : undefined;
    const main = page(C.withSide(NAV(), `${pageHead("Insights", "", subtitle)}${versionBar(picked)}${inner(state, false)}`));
    if (state !== "Stage panel open") return main;
    return `<div class="fx-split">${main}<aside aria-label="Stage Implement">${panel(false)}</aside></div>`;
  }

  function phone(state) {
    if (state === "Stage panel open") return panel(true);
    const picked = state === "A version picked" ? 3 : undefined;
    return `${C.phoneTitle("Insights")}${C.pickerBtn("standard", "workflow")}${versionBar(picked)}${inner(state, true)}`;
  }

  screen({
    id: "insights-workflow",
    area: "Insights",
    name: "Insights: a workflow",
    tab: "Insights",
    note: "How one workflow's runs behave and what each version changed: total time, machine time and waiting for you, cost, and each stage's share of it.",
    states: STATES,
    desktop,
    phone,
    narrow: (state) => (state === "Stage panel open" ? { back: true, title: "Implement", line: "standard · Insights" } : {}),
  });
})();
