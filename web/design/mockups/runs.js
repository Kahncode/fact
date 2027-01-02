// Runs: the project's Runs tab, every run in progress first, filters and paging in the URL (web/src/routes/runs.tsx,
// components/runs/).
(() => {
  addIcons({ filter: '<path d="M2 5h20"/><path d="M6 12h12"/><path d="M9 19h6"/>' });

  const title = (key) => DATA.tasks.find((t) => t.key === key)?.title ?? "";
  const ENDED = { passed: "Succeeded", failed: "Failed" };
  // DATA's runs, then the older ones only this tab shows: two paused runs, a stopped one, one whose PR a
  // reviewer closed, one with nothing to do
  const RUNS = [
    { id: "run_01JF3R1A", task: "#233", workflow: "standard", status: "paused", step: "Paused", started: "2 h ago", time: "19m", cost: "$0.42", held: "Until Dec 24, 2026, 4:01 AM: Claude Code reached its usage limit on pool linux" },
    { id: "run_01JF3R0C", task: "#241", workflow: "standard", status: "paused", step: "Paused", started: "3 h ago", time: "31m", cost: "$0.77", held: "Runner build-01 is disconnected" },
    ...DATA.runs.map((r) => ({ ...r, step: r.status === "passed" || r.status === "failed" ? ENDED[r.status] : r.step })),
    { id: "run_01JEZQ2B", task: "#236", workflow: "standard", status: "queued", step: "Stopped", started: "3 days ago", time: "12m", cost: "$0.31" },
    { id: "run_01JEX5TQ", task: "#228", workflow: "standard", status: "passed", step: "Succeeded", started: "5 days ago", time: "44m", cost: "$2.61", pr: 401, prState: "closed" },
    { id: "run_01JEYH7M", task: "#241", workflow: "plan", status: "passed", step: "Nothing to do", started: "4 days ago", time: "3m", cost: "$0.12", unknown: true },
  ];
  const prs = (r) => (r.pr ? prRef(r.pr, r.prState ?? "merged") : r.task === "#226" ? `${prRef(418)} ${prRef(77)}` : muted("—"));
  const status = (r) =>
    `<div class="stack" style="gap:0"><span class="row" style="gap:6px;flex-wrap:nowrap">${dot(r.status)}<a href="#"${go("run", stateOf(r))} style="color:inherit;text-decoration:none">${r.step}</a></span>${r.held ? muted(r.held) : ""}</div>`;
  const stateOf = (r) => ({ queued: r.step === "Stopped" ? "Stopped" : "Queued", paused: r.held?.startsWith("Runner") ? "Paused: runner disconnected" : "Paused: usage reserve reached", running: "Running", waiting: "Waiting at a gate: a choice", failed: "Failed", passed: "Succeeded with a merged PR" })[r.status];
  const cost = (r) => mono(r.cost) + (r.unknown ? muted("+?") : "");
  const rowOf = (r) => ({
    cells: [status(r), `<div class="stack" style="gap:0;max-width:20rem">${taskRef(r.task)}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${title(r.task)}</span></div>`, r.workflow, `<span style="white-space:nowrap">${r.started}</span>`, mono(r.time), cost(r), prs(r)],
    to: ["run", stateOf(r)],
  });
  const runsTable = (rows) => table(["Status", "Task", "Workflow", "Started", ["Duration", "num"], ["Cost", "num"], "PRs"], rows.map(rowOf));

  const labeled = (label, control) => `<div class="stack" style="gap:4px"><span class="fx-label">${label}</span>${control}</div>`;
  const choice = (label, value = "Any") => labeled(label, select(value, { width: 140 }));
  const workflowTrigger = (value) =>
    labeled("Workflow", `<button class="fx-field sm" style="width:144px;display:flex;align-items:center;justify-content:space-between" aria-haspopup="true">${value}${icon("picker")}</button>`);
  function filters({ status = "Any", outcome = "Any", workflow = "Any", from = "" } = {}) {
    const active = status !== "Any" || outcome !== "Any" || workflow !== "Any" || from;
    const day = (label, value) => labeled(label, field("dd/mm/yyyy", { size: "sm", width: 140, value: value || undefined }));
    const clear = active ? btn("Clear filters", { variant: "link", size: "sm" }) : "";
    return `<form role="search" aria-label="Filter runs" class="row" style="align-items:flex-end">${choice("Status", status)}${choice("Outcome", outcome)}${choice("Started by")}${workflowTrigger(workflow)}${day("From", from)}${day("To")}${clear}</form>`;
  }
  const chipOf = (label, value) => `<button class="fx-filter" aria-pressed="true" aria-label="Remove ${label}: ${value}">${label} <b style="font-family:var(--font-mono)">${value}</b>${icon("close")}</button>`;
  const fromInsights = () =>
    `<div class="fx-callout attention"><div class="row" role="group" aria-label="From Insights" style="gap:8px;flex:1"><span style="font-weight:500">From Insights</span>${chipOf("Workflow", "standard")}${chipOf("Failed stage", "Checks")}${chipOf("Range", "7 days")}</div>${btn("Clear filters", { variant: "link", size: "sm" })}</div>`;
  const showing = (first, last, total) => `<p class="cap" style="font-size:14px;line-height:20px">Showing ${first}–${last} of <b style="font-family:var(--font-mono);color:var(--ink)">${total}</b> runs</p>`;
  const pager = (n, older = true) =>
    `<nav aria-label="Pages" class="row" style="justify-content:flex-end;gap:12px">${btn("Newer", { size: "sm", disabled: n === 1 })}${mono(`Page ${n}`)}${btn("Older", { size: "sm", disabled: !older })}</nav>`;
  const workflowMenu = () =>
    `<div class="mk-float" style="top:238px;left:476px"><div class="fx-popover" style="width:224px;padding:4px;display:flex;flex-direction:column">${["plan", "report", "standard"].map((w) => `<div style="padding:6px 8px">${checkbox(w, w !== "report")}</div>`).join("")}<div class="row" style="justify-content:space-between;padding:6px 8px;border-top:1px solid var(--border)">${muted("2 selected")}${btn("Clear", { variant: "link", size: "sm" })}</div></div></div>`;

  const paused = RUNS.filter((r) => r.status === "paused");
  const failed = RUNS.filter((r) => r.status === "failed");
  const BODY = {
    Runs: () => filters() + showing(1, RUNS.length, RUNS.length) + runsTable(RUNS),
    "Filtered: paused": () => filters({ status: "paused" }) + showing(1, 2, 2) + runsTable(paused),
    Filtered: () => filters({ status: "finished", outcome: "failed" }) + showing(1, 1, 1) + runsTable(failed),
    "From Insights": () => filters({ workflow: "standard" }) + fromInsights() + showing(1, 1, 3) + runsTable(failed),
    "Workflow filter open": () => filters({ workflow: "2 workflows" }) + showing(1, RUNS.length, RUNS.length) + runsTable(RUNS) + workflowMenu(),
    "No match": () => filters({ status: "waiting", from: "01/12/2026" }) + noMatch("No runs match these filters."),
    Empty: () => filters() + empty("boat", "No runs yet", "Smooth sailing.", "page"),
    Loading: () => filters() + loading("Loading the runs…"),
    Error: () => filters() + errorBox("Could not load the runs: the API did not answer."),
    "Many runs": () => filters() + showing(51, 60, "1,284") + runsTable([...RUNS, ...RUNS.slice(5, 6)]) + pager(2),
  };
  const desktop = (state) => page(pageHead("Runs") + `<div class="stack" style="gap:16px">${BODY[state]()}</div>`);

  const GOING = { running: "Running · ", waiting: "Waiting · " };
  const stage = (r) => (GOING[r.status] ?? "") + r.step + (r.held ? ` · ${r.held}` : "");
  const chipOn = (label, value) => `<button class="fx-filter" aria-pressed="true" aria-label="Remove ${label}: ${value}">${label}: ${value}${icon("close")}</button>`;
  const listRow = (r) => ({ title: title(r.task), facts: [...(r.held ? [`<span>${dot(r.status)} ${stage(r)}</span>`] : [dot(r.status), stage(r)]), taskRef(r.task), ...(r.time === "—" ? [] : [r.time]), mono(r.cost + (r.unknown ? "+?" : ""))], end: "", to: ["run", stateOf(r)] });
  const filterSheet = () =>
    sheet([{ title: "Filters" }, { html: `<div class="stack" style="padding:0 12px 8px">${choice("Status")}${choice("Outcome")}${choice("Started by")}<span class="fx-label">Workflow</span>${["plan", "report", "standard"].map((w) => checkbox(w, w !== "report")).join("")}${labeled("From", field("dd/mm/yyyy", { size: "sm" }))}${labeled("To", field("dd/mm/yyyy", { size: "sm" }))}${choice("Order", "In progress first")}${btn("Clear filters", { variant: "link", size: "sm" })}${btn("Show results", { variant: "default", icon: "filters" })}</div>` }], "Filters");
  const PHONE = {
    Runs: () => list(RUNS.map(listRow)),
    "Filtered: paused": () => `<span class="row">${chipOn("Status", "paused")}</span>` + list(paused.map(listRow)),
    Filtered: () => `<span class="row">${chipOn("Status", "finished")}${chipOn("Outcome", "failed")}</span>` + list(failed.map(listRow)),
    "From Insights": () => fromInsights() + list(failed.map(listRow)),
    "Workflow filter open": () => list(RUNS.map(listRow)) + filterSheet(),
    "No match": () => `<span class="row">${chipOn("Status", "waiting")}${chipOn("From", "2026-12-01")}</span>` + noMatch("No runs match these filters."),
    Empty: () => empty("boat", "No runs yet", "Smooth sailing.", "page"),
    Loading: () => loading("Loading the runs…"),
    Error: () => errorBox("Could not load the runs: the API did not answer."),
    "Many runs": () => showing(51, 60, "1,284") + list(RUNS.map(listRow)) + pager(2),
  };
  const phone = (state) => {
    const on = { "Filtered: paused": 1, Filtered: 2, "No match": 2, "From Insights": 1, "Workflow filter open": 1 }[state];
    const head = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Runs</h2>${btn(on ? `Filters ${mono(`<b>${on}</b>`)}` : "Filters", { icon: "filter" })}</div>`;
    return head + PHONE[state]();
  };

  screen({
    id: "runs",
    area: "Runs",
    name: "Runs",
    tab: "Runs",
    note: "Every run of the project, those in progress first. One Status column says where a run stands: its stage while it goes, its outcome once it ended.",
    states: Object.keys(BODY),
    desktop,
    phone,
  });
})();
