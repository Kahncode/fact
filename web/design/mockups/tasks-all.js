// Tasks: the All tasks (tasks-all.tsx) and Finished (finished-tasks.tsx) views, under their toolbar (task-filters.tsx).
addIcons({ filters: '<path d="M2 5h20"/><path d="M6 12h12"/><path d="M9 19h6"/>' });
(() => {
  const VIEWS = [["Queue", "queue", "tasks"], ["Scheduled", "scheduled", "tasks-scheduled"], ["All tasks", "tasks", "tasks-all"], ["Finished", "finished", "tasks-finished"]];
  const wait = (key, tone) => `<span class="fx-wait">${dot(tone)}<a class="fx-link-mono" href="#"${go("task", "Waiting at a gate")}>${key}</a></span>`;
  /** A long list of tasks on a line: the first three, then how many more (`MoreKeys`). */
  const waits = (list, more) => list.map((k) => wait(k, "queued")).join("") + `<span>+${more} more</span>`;
  const status = (tone, label, detail, run) => {
    const words = run ? `<a class="w" href="#"${go("run")}>${dot(tone)}${label}</a>` : `<span class="w">${dot(tone)}${label}</span>`;
    return `<div class="fx-tstat">${words}${detail ? `<span class="d">${detail}</span>` : ""}</div>`;
  };
  const runs = (r) => (r ? `<span class="fx-truns"><span>${r[0]} run${r[0] === 1 ? "" : "s"}</span><span class="m">${r[1]}</span><span class="m">${r[2]}</span></span>` : muted("—"));
  const cell = (key, title, state, labels = []) => {
    const tags = labels.length ? `<ul aria-label="Labels">${labels.map((l) => `<li>${tag(l, true)}</li>`).join("")}</ul>` : "";
    return `<div class="fx-tcell">${taskRef(key, ["task", state])}<span class="t">${title}</span>${tags}</div>`;
  };

  // [key, title, tone, state, detail, priority, type, runs, run going, the task page's state, other labels]
  const OPEN = [
    ["#228", "Retry failed webhook deliveries with backoff", "waiting", "Needs you", "waiting for you", "high", "feature · complex", [1, "38m", "$1.20"], true, "Waiting at a gate", ["area:webhooks"]],
    ["#224", "Fix the flaky login test", "waiting", "Needs you", "run failed", "urgent", "bug · trivial", [1, "51m", "$2.08"], false, "Held by a run's end", []],
    ["#237", "Rotate the webhook signing secret", "waiting", "Needs you", "a task for you", "high", "chore · standard", null, false, "Held with no run", ["area:webhooks"]],
    ["#233", "Cache the repository list so the picker opens at once", "passed", "Ready", mono("#1 in queue"), "high", "feature · standard", null, false, "Ready", []],
    ["#231", "Wire the settings form to the API", "running", "Running", "implement", "medium", "feature · standard", [1, "6m", "$0.42"], true, "Running", []],
    ["#226", "Show merged PRs per day on Insights", "running", "Running", prRef(415), "medium", "feature · standard", [1, "52m", "$0.96"], true, "Running", []],
    ["#222", "Archive runs after 90 days", "waiting", "In review", prRef(408), "medium", "feature · standard", [2, "1h 4m", "$6.02"], true, "Running", []],
    ["#240", "Add the deploy key to the repository's secrets", "waiting", "Needs you", "a task for you", "medium", "human", null, false, "Human task", []],
    ["#236", "Import tasks from a CSV file", "passed", "Ready", wait("#228", "waiting"), "low", "feature · standard", null, false, "Blocked by another task", []],
    ["#244", "Group runs by workflow", "running", "Planning", "", "low", "feature · standard", [1, "4m", "$0.31"], true, "Planning", ["type:epic"]],
    ["#245", "Move the settings to the new layout", "passed", "Ready", waits(["#246", "#247", "#248"], 9), "low", "feature · complex", null, false, "Blocked by many tasks", ["type:epic"]],
    ["#241", "A weekly digest of what merged", "queued", "Planned", "", "low", "feature · standard", null, false, "Planned", []],
    ["#242", "Export runs to CSV", "queued", "Idea", "", "low", "feature · standard", null, false, "Idea", []],
  ];
  const CLOSED = [
    ["#214", "Retry flaky checks once", "passed", "Done", prRef(412, "merged"), "medium", "feature · standard", [1, "38m", "$2.83"], false, "Done", []],
    ["#210", "Tidy the header", "passed", "Done", prRef(409, "merged"), "low", "chore · trivial", [1, "21m", "$0.88"], false, "Done", []],
    ["#205", "Dark mode for charts", "queued", "Dropped", "", "low", "feature · standard", null, false, "Dropped", []],
    ["#203", "Set up the sending domain", "passed", "Done", "", "medium", "human", null, false, "Done", []],
    ["#199", "Faster imports", "queued", "Dropped", "", "medium", "feature · complex", [1, "12m", "$0.74"], false, "Dropped", []],
  ];
  const tableOf = (rows) =>
    table(["Task", "Status", "Priority", "Type", "Runs"], rows.map((r) => ({ cells: [cell(r[0], r[1], r[9], r[10]), status(r[2], r[3], r[4], r[8]), r[5], `<span style="white-space:nowrap;color:var(--muted-foreground)">${r[6]}</span>`, runs(r[7])], to: ["task", r[9]] })));

  const labeled = (label, control) => `<div class="stack" style="gap:4px"><span class="fx-label">${label}</span>${control}</div>`;
  const search = (text) => labeled("Search", `<span style="position:relative;display:inline-flex">${icon("search")}<input class="fx-field sm" style="width:224px;padding-left:32px" placeholder="Key or title"${text ? ` value="${text}"` : ""}></span>`).replace(icon("search"), `<svg class="fx-icon" style="position:absolute;left:10px;top:8px;color:var(--ink-muted)" aria-hidden="true"><use href="#i-search"/></svg>`);
  const chipOf = (label, on) => `<button class="fx-filter" aria-pressed="${on}">${label}</button>`;
  const showToggle = (closed) => labeled("Show", `<div class="row" style="gap:4px" role="group" aria-label="Open or closed">${chipOf("12 Open", !closed)}${chipOf("38 Closed", closed)}</div>`);
  const pick = (label, value) => labeled(label, select(value, { width: 120 }));

  /** The toolbar: a search, Open / Closed, the filters; the Finished view's has no Show, Status nor Order. */
  function toolbar({ text = "", priority = "Any", closed = false, finished = false } = {}) {
    const filtered = text || priority !== "Any";
    const parts = [search(text), finished ? "" : showToggle(closed), finished ? "" : pick("Status", "All"), pick("Label", "Any"), pick("Type", "Any"), pick("Complexity", "Any"), pick("Priority", priority), finished ? "" : pick("Order", "Priority")];
    const clear = filtered ? btn("Clear filters", { variant: "link", size: "sm" }) : "";
    const notice = `<p class="fx-tnote" role="note"><span>Searching fact's copy of the tasks it knows (those with a fact label).</span><a href="#">For a full search, open this search in the task tracker${icon("external")}</a></p>`;
    return `<form class="fx-tfilters" role="search" aria-label="Filter tasks">${parts.join("")}${clear}</form>${notice}`;
  }
  const LEGEND = `<p class="fx-tnote"><span><b>Planning</b>: a planning session is open on the task. <b>Idea</b>: it needs planning, and no session is open.</span></p>`;
  const noMatchLine = (text, clear = true) => `<div class="fx-nomatch" role="status" style="padding:24px 0">${icon("search")}${text}${clear ? " <button>Clear filters</button>" : ""}</div>`;

  const nav = (view) => `<nav class="fx-side"><ul>${VIEWS.map(([label, name, id]) => `<li><a href="#"${go(id)}${label === view ? ' aria-current="page"' : ""}>${icon(name)}${label}</a></li>`).join("")}</ul></nav>`;
  const layout = (view, body) => {
    const actions = split("New task", { variant: "default", to: ["chat"] }) + btn("Open task tracker", { after: "external" });
    return page(`<div style="display:grid;grid-template-columns:13rem minmax(0,1fr);gap:24px;align-items:start">${nav(view)}<div class="stack" style="gap:24px">${pageHead("Tasks", actions)}<div class="stack">${body}</div></div></div>`).replace('class="fx-page"', 'class="fx-page fx-tfull"');
  };

  const webhook = OPEN.filter((r) => r[1].includes("webhook"));
  const loadingMore = `<div class="row" style="justify-content:center">${loading("Loading more…")}</div>`;
  const ALL = {
    "Open tasks": () => toolbar() + tableOf(OPEN) + LEGEND,
    "Loading more": () => toolbar() + tableOf(OPEN) + loadingMore + LEGEND,
    "Closed tasks": () => toolbar({ closed: true }) + tableOf(CLOSED) + LEGEND,
    "Searched and filtered": () => toolbar({ text: "webhook", priority: "high" }) + tableOf(webhook) + LEGEND,
    "Filter matches nothing": () => toolbar({ text: "invoice" }) + noMatchLine("No open task matches.") + LEGEND,
    "Filters sheet": () => toolbar({ priority: "high" }) + tableOf(OPEN.filter((r) => r[5] === "high")) + LEGEND,
    Loading: () => toolbar() + loading("Loading the tasks…") + LEGEND,
    Error: () => toolbar() + errorBox("Could not load the tasks: the API did not answer.") + LEGEND,
  };

  // The narrow layout: the view's button, then Filters (how many are on) and the search under it.
  function phoneHead(view, on) {
    const head = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Tasks</h2><span class="row" style="gap:8px">${split("New task", { variant: "default", to: ["chat"] })}${btn("", { icon: "actions", size: "icon", aria: "More actions" })}</span></div>`;
    const name = VIEWS.find((v) => v[0] === view)[1];
    const filters = btn(`Filters${on ? ` ${mono(`<b>${on}</b>`)}` : ""}`, { icon: "filters", size: "lg" });
    return head + `<div class="row" style="gap:8px;flex-wrap:nowrap"><button class="fx-pick" style="width:auto;margin-right:auto">${icon(name)}${view}${icon("picker")}</button>${filters}</div>`;
  }
  const phoneRow = (r) => {
    const facts = [dot(r[2]), r[4] ? `${r[3]} · ${r[4]}` : r[3], mono(r[0]), r[5]];
    if (r[7]) facts.push(`${r[7][0]} run${r[7][0] === 1 ? "" : "s"}, ${r[7][1]}, ${r[7][2]}`);
    return { title: r[1], facts, end: "", to: ["task", r[9]] };
  };
  const filtersSheet = (finished) => {
    const wide = (label, value) => labeled(label, select(value, { size: "", width: 334 }));
    const fields = [finished ? "" : wide("Status", "All"), wide("Label", "Any"), wide("Type", "Any"), wide("Complexity", "Any"), wide("Priority", "high"), finished ? "" : wide("Order", "Priority")];
    const html = `<div class="stack" style="padding:8px 12px">${finished ? "" : showToggle(false)}${fields.join("")}<div class="row">${btn("Clear filters", { variant: "link", size: "sm" })}</div>${btn("Show results", { variant: "default", icon: "filters" })}</div>`;
    return sheet([{ title: "Filters" }, { html }], "Filters");
  };
  const field = (text) => `<input class="fx-field" placeholder="Key or title"${text ? ` value="${text}"` : ""} style="width:100%">`;
  /** A filter that is on, above the list: a tap removes it. */
  const chipOn = (label, value) => `<button class="fx-filter" aria-pressed="true" aria-label="Remove ${label}: ${value}">${label}: ${value}${icon("close")}</button>`;
  function allPhone(state) {
    const on = { "Searched and filtered": 1, "Filters sheet": 1 }[state] ?? 0;
    const text = { "Searched and filtered": "webhook", "Filter matches nothing": "invoice" }[state] ?? "";
    const closed = state === "Closed tasks";
    const chips = (closed ? chipOn("Show", "Closed") : "") + (on ? chipOn("Priority", "high") : "");
    const head = phoneHead("All tasks", on + (closed ? 1 : 0)) + field(text) + (chips ? `<div class="row" style="gap:8px">${chips}</div>` : "");
    const body = {
      "Open tasks": () => list(OPEN.map(phoneRow)),
      "Loading more": () => list(OPEN.map(phoneRow)) + loadingMore,
      "Closed tasks": () => list(CLOSED.map(phoneRow)),
      "Searched and filtered": () => list(webhook.map(phoneRow)),
      "Filter matches nothing": () => noMatchLine("No open task matches."),
      "Filters sheet": () => list(OPEN.filter((r) => r[5] === "high").map(phoneRow)) + filtersSheet(false),
      Loading: () => loading("Loading the tasks…"),
      Error: () => errorBox("Could not load the tasks: the API did not answer."),
    }[state]();
    return head + body;
  }

  screen({
    id: "tasks-all",
    area: "Tasks",
    name: "Tasks: All tasks",
    tab: "Tasks",
    note: "Every task fact knows, open or closed, searched and filtered on fact's own fields. The task tracker holds the rest: the notice opens the same search there.",
    states: ["Open tasks", "Loading more", "Closed tasks", "Searched and filtered", "Filter matches nothing", "Filters sheet", "Loading", "Error"],
    desktop: (state) => layout("All tasks", ALL[state]()),
    phone: allPhone,
  });

  // Finished: [key, title, how it closed, priority, runs, closed, the task page's state]
  const FINISHED = [
    ["#214", "Retry flaky checks once", "Merged", "medium", [1, "38m", "$2.83"], "yesterday", "Done"],
    ["#210", "Tidy the header", "Merged", "low", [1, "21m", "$0.88"], "2 days ago", "Done"],
    ["#205", "Dark mode for charts", "Not planned", "low", null, "3 days ago", "Dropped"],
    ["#203", "Set up the sending domain", "Completed", "medium", null, "4 days ago", "Done"],
    ["#199", "Faster imports", "Duplicate", "medium", [1, "12m", "$0.74"], "5 days ago", "Dropped"],
    ["#197", "Sort projects by activity", "Merged", "high", [3, "1h 52m", "$9.40+?"], "6 days ago", "Done"],
  ];
  const finishedCount = `<p class="cap">${mono("38")} finished</p>`;
  const finishedTable = (rows) => finishedCount + table(["Task", "Outcome", "Priority", "Runs", "Closed"], rows.map((r) => ({ cells: [cell(r[0], r[1], r[6]), `<span style="white-space:nowrap">${r[2]}</span>`, r[3], runs(r[4]), muted(r[5])], to: ["task", r[6]] })));
  const more = `<div class="row" style="justify-content:center">${btn("Load more", { size: "sm" })}</div>`;
  const FINISHED_BODY = {
    Finished: () => toolbar({ finished: true }) + finishedTable(FINISHED) + more,
    "Loading more": () => toolbar({ finished: true }) + finishedTable(FINISHED) + loadingMore,
    "Filter matches nothing": () => toolbar({ finished: true, text: "invoice" }) + noMatchLine("No finished task matches."),
    "None finished": () => toolbar({ finished: true }) + noMatchLine("No finished task matches.", false),
    Loading: () => toolbar({ finished: true }) + loading("Loading the finished tasks…"),
    Error: () => toolbar({ finished: true }) + errorBox("Could not load the finished tasks: the API did not answer."),
  };
  function finishedPhone(state) {
    const head = phoneHead("Finished", 0) + field(state === "Filter matches nothing" ? "invoice" : "");
    const row = (r) => ({ title: r[1], facts: [dot(r[2] === "Merged" || r[2] === "Completed" ? "passed" : "queued"), r[2], mono(r[0]), r[3], r[5], ...(r[4] ? [`${r[4][0]} run${r[4][0] === 1 ? "" : "s"}, ${r[4][1]}, ${r[4][2]}`] : [])], end: "", to: ["task", r[6]] });
    if (state === "Finished") return head + finishedCount + list(FINISHED.map(row)) + more;
    if (state === "Loading more") return head + finishedCount + list(FINISHED.map(row)) + loading("Loading more…");
    return head + FINISHED_BODY[state]().replace(/^<form[\s\S]*?<\/p>/, "");
  }

  screen({
    id: "tasks-finished",
    area: "Tasks",
    name: "Tasks: Finished",
    tab: "Tasks",
    note: "Every closed task, newest closed first, a page at a time: how it closed, its runs' machine time and known cost, and when.",
    states: ["Finished", "Loading more", "Filter matches nothing", "None finished", "Loading", "Error"],
    desktop: (state) => layout("Finished", FINISHED_BODY[state]()),
    phone: finishedPhone,
  });
})();
