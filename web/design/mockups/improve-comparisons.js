// Improve: the Comparisons view (docs/spec/benchmarks.md, Comparisons): every comparison of the project, the ones that
// ended included, and New comparison's form: the experiment, its variants, the tasks, the runs each.
(() => {
  const I = IMPROVE;
  const SUB = "An experiment's variants beside the default on the same benchmark tasks, run dry.";
  // experiment, variants beside the default, tasks, [status, state], runs, result in one line, started, the state it opens
  const COMPARISONS = [
    ["sonnet_review", ["sonnet", "haiku"], 3, ["running", "Running"], "7 of 27", null, "2 hours ago", "Running"],
    ["deploy_preview", ["preview"], 1, ["queued", "Waiting"], "0 of 6", null, "40 minutes ago", "Waiting"],
    ["verify_tool", ["tool"], 4, ["passed", "Finished"], "24 of 24", ["Try on live runs", "tool costs 14% less and succeeds as often."], "5 days ago", "Finished"],
    ["implement_model", ["sonnet", "gpt", "glm"], 4, ["passed", "Finished"], "48 of 48", ["Drop", "No model does as well as the default."], "2 weeks ago", "Finished"],
    ["short_plan", ["short"], 2, ["failed", "Stopped"], "5 of 12", null, "3 weeks ago", "Stopped"],
  ];
  const ended = (c) => c[3][1] === "Finished" || c[3][1] === "Stopped";
  const to = (c) => ["improve-comparison", c[7]];
  const NONE = { Running: "—", Waiting: "—", Stopped: "Not analysed" };
  const result = (c) => (c[5] ? `<div class="stack" style="gap:2px;min-width:160px"><b style="font-weight:500">${c[5][0]}</b><span class="cap">${c[5][1]}</span></div>` : muted(NONE[c[3][1]]));
  const tasksOf = (c) => `${c[2]} ${c[2] === 1 ? "task" : "tasks"}`;

  function rows(who) {
    const stop = (c) => (ended(c) ? "" : I.act("Stop comparison", who, { size: "sm", icon: "stop" }));
    const line = (html) => `<span style="white-space:nowrap">${html}</span>`;
    const row = (c) => ({ cells: [`<div class="stack" style="gap:4px"><b style="font:500 14px var(--font-mono)">${c[0]}</b><span class="row" style="gap:4px;flex-wrap:nowrap">${["default", ...c[1]].map((v) => tag(v, true)).join("")}</span></div>`, chip(...c[3]), line(`${mono(c[4])}<br><span class="cap">${tasksOf(c)}</span>`), result(c), line(muted(c[6])), stop(c)], to: to(c) });
    return table(["Experiment and variants", "State", ["Runs done", "num"], "Result", ["Started", "num"], ""], COMPARISONS.map(row));
  }
  const listRows = () => list(COMPARISONS.map((c) => ({ title: mono(c[0]), facts: [chip(...c[3]), `${mono(c[4])} runs`, tasksOf(c), `default, ${c[1].join(", ")}`, ...(c[5] ? [c[5][0]] : []), c[6]], to: to(c) })));
  const action = (who) => I.act("New comparison", who, { icon: "compare", variant: "default", to: ["improve-comparisons-new"] });

  const body = (state, phone) =>
    ({ Empty: () => empty("cups", "No comparisons yet", "Two cups, one winner.", phone ? "section" : "page"), Loading: () => loading("Loading the comparisons…"), Error: () => errorBox("Could not load the comparisons.") })[state]?.() ?? (phone ? listRows() : rows(I.viewer(state)));
  screen({
    id: "improve-comparisons",
    area: "Improve",
    name: "Improve: Comparisons",
    tab: "Improve",
    note: "Every comparison of the project, newest first. One that finished or was stopped stays here with its result, also once its experiment has ended.",
    states: ["Comparisons", "Empty", "Loading", "Error", "Read viewer", "Public visitor"],
    desktop: (state) => I.desktop({ view: "Comparisons", title: "Comparisons", subtitle: SUB, actions: action(I.viewer(state)), body: body(state, false), who: I.viewer(state) }) + I.why(I.viewer(state)),
    phone: (state) => I.phone({ view: "Comparisons", title: "Comparisons", actions: action(I.viewer(state)), body: body(state, true), who: I.viewer(state) }),
  });

  // The form. Each benchmark task: title, copied from, runs of these variants done already at the current version.
  const TASKS = [["Retry flaky checks once", "#214", 3], ["Tidy the header", "#210", 1], ["Paginate the run list", "#198", 0], ["Add a health check endpoint", null, 0]];
  const PAST = [["#187", "Show a run's cost by step"], ["#176", "Cost alerts per project"], ["#169", "Sort the runs by cost"]];
  const STATES = ["Choosing", "From an experiment", "Searching past tasks", "A past task added", "Everything already done", "No experiment declared", "Refused"];
  const NO_EXPERIMENT = "The project declares no experiment. Start one from the Experiments view; it can be compared once its PR has merged.";
  const label = (text) => `<span class="fx-label">${text}</span>`;
  const help = (text) => `<span class="fx-help">${text}</span>`;
  const locked = (html) => html.replace('type="checkbox"', 'type="checkbox" disabled');

  /** One task to tick: its title, what it copies and how many of its runs exist already. */
  const taskRow = ([title, key, done], checked) =>
    `<div class="row" style="justify-content:space-between;gap:4px 12px;min-height:32px">${checkbox(title, checked)}<span class="cap row" style="gap:8px">${key ? mono(key) : "Written by hand"}${done ? `<span>${done} ${done === 1 ? "run" : "runs"} done</span>` : ""}</span></div>`;
  function search(state) {
    const open = state === "Searching past tasks";
    const found = menu([{ group: "Done tasks that fact ran" }, ...PAST.map(([key, title], i) => ({ row: ["", `<span class="row" style="gap:8px;flex-wrap:nowrap">${mono(key)}<span>${title}</span></span>`], active: i === 0 }))], "100%");
    const input = field("Find another past task, by number or title…", { value: open ? "cost" : undefined, help: open ? undefined : "Choosing one adds it to the benchmarks." });
    return input + (open ? `<div aria-label="Past tasks">${found}</div>` : "");
  }
  /** What starting makes: [runs, done already, left, cost, the button]. */
  function total(state) {
    if (state === "Choosing") return ["Choose an experiment, a variant and a task.", "Start"];
    if (state === "Everything already done") return [`<b>27 runs</b>, all done already: the result shows at once.`, "Compare"];
    if (state === "A past task added") return [`<b>36 runs</b>: 4 done already, 32 to run. About ${mono("$68")}, from what these tasks have cost.`, "Start 32 runs"];
    return [`<b>27 runs</b>: 4 done already, 23 to run. About ${mono("$48")}, from what these tasks have cost.`, "Start 23 runs"];
  }
  function form(state) {
    const blank = state === "Choosing";
    const all = state === "Everything already done";
    const variants = blank ? help("Shown once an experiment is chosen.") : `<div class="row" style="gap:8px 20px">${locked(checkbox(mono("default"), true))}${checkbox(mono("sonnet"), true)}${checkbox(mono("haiku"), true)}</div>`;
    const tasks = [...TASKS, ...(state === "A past task added" ? [["Show a run's cost by step", "#187", 0]] : [])];
    const checked = (i) => !blank && i !== 3;
    const [sum, start] = total(state);
    const error = state === "Refused" ? `<p role="alert" style="margin:0;font-size:14px;color:var(--status-failed)">Could not start the comparison: sonnet_review no longer declares the variant haiku.</p>` : "";
    const part = (title, html) => `<div class="stack" style="gap:4px">${label(title)}${html}</div>`;
    return `<form class="fx-form" aria-label="New comparison" style="max-width:720px;gap:20px">
      ${part("Experiment", `<div style="display:flex">${select(blank ? "Choose an experiment" : "sonnet_review", { size: "", width: 280 })}</div>` + (blank ? "" : help("Review with Sonnet instead of Opus. Expect a lower cost per review at the same number of review rounds.")))}
      ${part("Variants", variants)}
      ${part("Benchmark tasks", `<div>${tasks.map((t, i) => taskRow(all && i < 3 ? [t[0], t[1], 9] : t, checked(i))).join("")}</div>${search(state)}`)}
      <div style="max-width:200px">${field("", { label: "Runs each", value: "3", mono: true, help: "Per variant, on each task." })}</div>
      <p style="margin:0;padding-top:12px;border-top:1px solid var(--border)">${sum}</p>${error}
      <div class="row" style="gap:8px">${btn(start, { variant: "default", icon: all ? "compare" : "start", disabled: blank, to: ["improve-comparison", all ? "Finished" : "Waiting"] })}${btn("Cancel", { icon: "close", to: ["improve-comparisons"] })}</div></form>`;
  }
  const formBody = (state) => (state === "No experiment declared" ? callout("neutral", "info", NO_EXPERIMENT, btn("Experiments", { size: "sm", icon: "improve", to: ["improve-experiments"] })) : form(state));
  screen({
    id: "improve-comparisons-new",
    area: "Improve",
    name: "Comparisons: New comparison",
    tab: "Improve",
    note: "What to compare, on which tasks and how many times. Benchmark tasks come first; a search finds any other past task. It says how many runs are done already and how many it starts. Compare on an experiment's page opens it filled in.",
    states: STATES,
    desktop: (state) => I.desktop({ view: "Comparisons", sub: "New comparison", subTo: ["improve-comparisons-new"], title: "New comparison", subtitle: SUB, actions: "", body: formBody(state), who: "admin" }),
    phone: (state) => I.phone({ view: "Comparisons", title: "New comparison", body: formBody(state), who: "admin", detail: true }),
    narrow: () => ({ back: true, title: "Comparisons", line: "atlas" }),
  });
})();
