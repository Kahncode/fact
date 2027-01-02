// Tasks: the project's Tasks tab (web/src/routes/tasks.tsx), its views picked in the left sidebar: the Queue
// (tasks-list.tsx) and Scheduled (tasks-scheduled.tsx) here, All tasks and Finished in tasks-all.js.
(() => {
  const VIEWS = [["Queue", "queue"], ["Scheduled", "scheduled"], ["All tasks", "tasks"], ["Finished", "finished"]];
  const VIEW_IDS = { Queue: "tasks", Scheduled: "tasks-scheduled", "All tasks": "tasks-all", Finished: "tasks-finished" };
  const title = (key) => DATA.tasks.find((t) => t.key === key)?.title ?? LOCAL[key];
  const LOCAL = { "#237": "Rotate the webhook signing secret", "#239": "Show the import's progress", "#235": "Bulk import" };

  /** A waited-on task: its own status's small dot, then its short link. */
  const wait = (key, tone) => `<span class="fx-wait">${dot(tone)}<a class="fx-link-mono" href="#"${go("task", "Blocked by another task")}>${key}</a></span>`;
  /** The Status cell: the state's dot and word (a link to the run while one goes), over its detail line. */
  const status = (tone, label, detail, run) => {
    const words = run ? `<a class="w" href="#"${go("run")}>${dot(tone)}${label}</a>` : `<span class="w">${dot(tone)}${label}</span>`;
    return `<div class="fx-tstat">${words}${detail ? `<span class="d${tone === "paused" ? " wraps" : ""}">${detail}</span>` : ""}</div>`;
  };
  const runs = (r) => (r ? `<span class="fx-truns"><span>${r[0]} run${r[0] === 1 ? "" : "s"}</span><span class="m">${r[1]}</span><span class="m">${r[2]}</span></span>` : muted("—"));
  const cell = (key, state) => `<div class="fx-tcell">${taskRef(key, ["task", state])}<span class="t">${title(key)}</span></div>`;

  // Each queue row: [key, tone, state, detail, priority, type, runs ([count, time, cost]), its run going, the task page's state]
  const ROWS = {
    "#228": ["waiting", "Needs you", "waiting for you", "high", "feature · complex", [1, "38m", "$1.20"], true, "Waiting at a gate"],
    "#231": ["running", "Running", "implement", "medium", "feature · standard", [1, "6m", "$0.42"], true, "Running"],
    "#226": ["running", "Running", prRef(415), "medium", "feature · standard", [1, "52m", "$0.96"], true, "Running"],
    "#233": ["passed", "Ready", mono("#1 in queue"), "high", "feature · standard", null, false, "Ready"],
    "#236": ["passed", "Ready", `after ${wait("#228", "waiting")}`, "low", "feature · standard", null, false, "Blocked by another task"],
    "#235": ["passed", "Ready", "in queue", "low", "feature · standard", null, false, "Ready"],
    "#224": ["waiting", "Needs you", "run failed", "urgent", "bug · trivial", [1, "51m", "$2.08"], false, "Held by a run's end"],
    "#237": ["waiting", "Needs you", "a task for you", "high", "chore · standard", null, false, "Held with no run"],
    "#240": ["waiting", "Needs you", "a task for you", "medium", "human", null, false, "Human task"],
    "#239": ["passed", "Ready", wait("#235", "queued"), "medium", "feature · standard", null, false, "Blocked by another task"],
  };
  const PAUSED = { "#233": ["passed", "Ready", "project paused"], "#236": ["passed", "Ready", wait("#228", "waiting")] };
  /** Runs that wait for capacity: their pool paused, their machine gone. */
  const RUNS_PAUSED = { "#231": ["paused", "Paused", "until Dec 24, 2026, 4:01 AM: Claude Code reached its usage limit on pool linux"], "#226": ["paused", "Paused", "runner build-01 is disconnected"] };
  /** An approved PR held for a deployment approval. */
  const DEPLOYING = { "#226": ["waiting", "Needs you", "waiting for a deployment approval"] };
  /** The daily budget reached: a ready task that would start next says so. */
  const BUDGET = { "#233": ["passed", "Ready", "daily budget reached"] };
  const overrides = (paused) => ({ deploying: DEPLOYING, runs: RUNS_PAUSED, budget: BUDGET, true: PAUSED })[paused] || {};
  const rowOf = (key, paused) => {
    const r = ROWS[key];
    const [tone, label, detail] = overrides(paused)[key] || r;
    return [cell(key, r[7]), status(tone, label, detail, r[6]), r[3], `<span style="white-space:nowrap;color:var(--muted-foreground)">${r[4]}</span>`, runs(r[5])];
  };
  const COLUMNS = ["Task", "Status", "Priority", "Type", "Runs"];
  const group = (name, label, count, html, extra = "") =>
    `<section class="fx-tgroup" aria-label="${label}"><h4 class="fx-grouph">${icon(name)}${label} <b>${count}</b>${extra}</h4>${html}</section>`;
  const plain = (keys, paused) => table(COLUMNS, keys.map((k) => ({ cells: rowOf(k, paused), to: ["task", ROWS[k][7]] })));
  const OPTIMISTIC = "Optimistic: assumes each task it waits on finishes and merges first. The scheduler decides when it gets there.";

  /** A group's end while more of its tasks wait: the next page loads as it scrolls into view. */
  const more = `<div class="row" style="justify-content:center">${loading("Loading more…")}</div>`;
  /** Past the first 50 a ready task has no number, and the rest of Next up loads as you scroll. */
  function longNextUp() {
    const past = { cells: ["", ...rowOf("#235")], to: ["task", "Ready"] };
    const last = { cells: [`<span class="fx-tposn on">50</span>`, ...rowOf("#233").map((c, at) => (at === 1 ? status("passed", "Ready", mono("#50 in queue")) : c))], to: ["task", "Ready"] };
    return group("queue", "Next up", 84, table(["#", ...COLUMNS], [last, past]) + more);
  }
  function nextUp(paused) {
    if (paused) return ""; // no task is ready: a group shows only with something in it
    const first = { cells: [`<span class="fx-tposn on">1</span>`, ...rowOf("#233")], to: ["task", "Ready"] };
    const joined = { cells: [`<span class="fx-tposn">2</span>`, ...rowOf("#236")], to: ["task", "Blocked by another task"] };
    const html = table(["#", ...COLUMNS], [first, joined]).replace('<tr class="row-link"' + go("task", "Blocked by another task"), '<tr class="row-link optimistic"' + go("task", "Blocked by another task"));
    return group("queue", "Next up", 1, html, ` <span class="plus">+1</span><span title="${OPTIMISTIC}">${icon("info")}</span>`);
  }
  function held(paused) {
    const rows = (heading, keys) => [{ group: `${heading} · ${keys.length}` }, ...keys.map((k) => ({ cells: rowOf(k, paused), to: ["task", ROWS[k][7]] }))];
    const groups = paused
      ? [...rows("Needs you", ["#224", "#237", "#240"]), ...rows("Waiting on other tasks", ["#236"]), ...rows("Parent not ready", ["#239"]), ...rows("Paused", ["#233"])]
      : [...rows("Needs you", ["#224", "#237", "#240"]), ...rows("Parent not ready", ["#239"])];
    return group("held", "Held", paused ? 6 : 4, table(COLUMNS, groups));
  }
  const queue = (paused) =>
    (paused ? `<p class="cap" role="status" style="font-size:14px">The project's tasks are held: project paused. The banner at the top of the page says why.</p>` : "") +
    group("gate", "Needs you", 1, plain(["#228"])) + group("runs", "Running", 2, plain(["#231", "#226"])) + nextUp(paused) + held(paused);

  const deploying = () => group("gate", "Needs you", 2, plain(["#228", "#226"], "deploying")) + group("runs", "Running", 1, plain(["#231"])) + nextUp(false) + held(false);

  /** Paused runs in a group of their own, under Running and not in its count. Here nothing runs, so Running is left out. */
  const runsPaused = () => group("gate", "Needs you", 1, plain(["#228"])) + group("held", "Paused", 2, plain(["#231", "#226"], "runs")) + nextUp(false) + held(false);

  /** Held by the daily budget: nothing is next, and the tasks it holds are a group of their own, headed Paused. */
  function budgetHeld() {
    const rows = (heading, keys) => [{ group: `${heading} · ${keys.length}` }, ...keys.map((k) => ({ cells: rowOf(k, "budget"), to: ["task", ROWS[k][7]] }))];
    const html = table(COLUMNS, [...rows("Needs you", ["#224", "#237", "#240"]), ...rows("Parent not ready", ["#239"]), ...rows("Paused", ["#233"])]);
    return group("gate", "Needs you", 1, plain(["#228"])) + group("runs", "Running", 2, plain(["#231", "#226"])) + group("held", "Held", 5, html);
  }

  const VIEWER = `<div class="fx-callout banner" role="status">${icon("user")}<span><b>Read only.</b> You can view this project. Your access comes from GitHub: write access to the repository lets you act here.</span></div>`;
  const PUBLIC = `<div class="fx-callout banner" role="status">${icon("makePublic")}<span><b>Public view, read only.</b> Sign in to interact.</span><a href="#" style="color:var(--sage-ink)"${go("login")}>Sign in</a></div>`;
  const BANNERS = { Paused: HOME_PARTS.BANNERS.paused, "Daily budget reached": HOME_PARTS.BANNERS.budget, "Read viewer": VIEWER, "Public visitor": PUBLIC };
  const full = (html) => html.replace('class="fx-page"', 'class="fx-page fx-tfull"');
  const READING = loading("Reading tasks from GitHub…");

  /** The tab: its sidebar beside its title (New task, Open task tracker) and the view. */
  function layout(view, state, body) {
    const off = state === "Read viewer" || state === "Public visitor";
    const actions = split("New task", { variant: "default", to: ["chat"], disabled: off }) + btn("Open task tracker", { after: "external" });
    const links = `<nav class="fx-side"><ul>${VIEWS.map(([label, name]) => `<li><a href="#"${go(VIEW_IDS[label])}${label === view ? ' aria-current="page"' : ""}>${icon(name)}${label}</a></li>`).join("")}</ul></nav>`;
    const tip = off ? `<div class="mk-float" style="top:150px;right:200px"><span class="fx-tip">${state === "Read viewer" ? "You can view this project, not change it: that needs write access to the repository on GitHub." : "This is a public view: it cannot be modified."}</span></div>` : "";
    return (BANNERS[state] ?? "") + full(page(`<div style="display:grid;grid-template-columns:13rem minmax(0,1fr);gap:24px;align-items:start">${links}<div class="stack" style="gap:24px">${pageHead("Tasks", actions)}${body}</div></div>`)) + tip;
  }

  const QUEUE_BODY = {
    Queue: () => queue(false),
    Paused: () => queue(true),
    "Runs paused": runsPaused,
    "Daily budget reached": budgetHeld,
    "A deployment approval": deploying,
    "A long queue": () => group("runs", "Running", 2, plain(["#231", "#226"])) + longNextUp() + held(false),
    "Read viewer": () => queue(false),
    "Public visitor": () => queue(false),
    "Reading from GitHub": () => READING + group("runs", "Running", 1, plain(["#231"])),
    "Nothing queued": () => empty("ticked", "The queue is empty", "What's next?", "page"),
    "No open tasks": () => empty("ticked", "No open tasks", "What's next?", "page"),
    "Views sheet": () => queue(false),
    Loading: () => loading("Loading the tasks…"),
    Error: () => errorBox("Could not load the tasks: the API did not answer."),
  };

  // The narrow layout: the title with New task and ⋯, the views as one button opening a sheet, each group a list.
  const phoneHead = (view, state) => {
    const off = state === "Read viewer" || state === "Public visitor";
    const head = `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">Tasks</h2><span class="row" style="gap:8px">${split("New task", { variant: "default", disabled: off, to: ["chat"] })}${btn("", { icon: "actions", size: "icon", aria: "More actions" })}</span></div>`;
    const name = VIEWS.find((v) => v[0] === view)[1];
    return head + `<button class="fx-pick">${icon(name)}${view}${icon("picker")}</button>`;
  };
  const listRow = (key, paused) => {
    const r = ROWS[key];
    const [tone, label, detail] = overrides(paused)[key] || r;
    const words = `${label} · ${detail}`;
    const facts = [...(tone === "paused" ? [`<span>${dot(tone)} ${words}</span>`] : [dot(tone), words]), mono(key), r[3]];
    if (r[5]) facts.push(`${r[5][0]} run${r[5][0] === 1 ? "" : "s"}, ${r[5][1]}, ${r[5][2]}`);
    return { title: title(key), facts, end: "", to: ["task", r[7]] };
  };
  const phoneGroup = (label, count, keys, paused) => `<h3 style="font-size:16px">${label} <b style="font-family:var(--font-mono)">${count}</b></h3>${list(keys.map((k) => listRow(k, paused)))}`;
  const viewsSheet = (view) => sheet([{ title: "Tasks" }, ...VIEWS.map(([label, name]) => ({ row: [name, label], current: label === view }))], "Tasks");
  const banner = (state) => (BANNERS[state] ? `<div style="margin:-16px -16px 0">${BANNERS[state]}</div>` : "");

  function queuePhone(state) {
    const head = banner(state) + phoneHead("Queue", state);
    if (state === "Loading") return head + loading("Loading the tasks…");
    if (state === "Error") return head + errorBox("Could not load the tasks: the API did not answer.");
    if (state === "Nothing queued") return head + empty("ticked", "The queue is empty", "What's next?", "page");
    if (state === "No open tasks") return head + empty("ticked", "No open tasks", "What's next?", "page");
    const paused = state === "Paused";
    if (state === "Reading from GitHub") return head + READING + phoneGroup("Running", 1, ["#231"]);
    if (state === "A deployment approval") return head + phoneGroup("Needs you", 2, ["#228", "#226"], "deploying") + phoneGroup("Running", 1, ["#231"]);
    if (state === "Runs paused") return head + phoneGroup("Needs you", 1, ["#228"]) + phoneGroup("Paused", 2, ["#231", "#226"], "runs") + phoneGroup("Next up", "1 +1", ["#233", "#236"]) + phoneGroup("Held", 4, ["#224", "#237", "#240", "#239"]);
    if (state === "Daily budget reached") return head + phoneGroup("Needs you", 1, ["#228"]) + phoneGroup("Running", 2, ["#231", "#226"]) + phoneGroup("Held", 5, ["#224", "#237", "#240", "#239", "#233"], "budget");
    if (state === "A long queue") return head + phoneGroup("Running", 2, ["#231", "#226"]) + phoneGroup("Next up", 84, ["#233", "#235"]) + more;
    const next = paused ? "" : phoneGroup("Next up", "1 +1", ["#233", "#236"]);
    const heldKeys = paused ? ["#224", "#237", "#240", "#236", "#239", "#233"] : ["#224", "#237", "#240", "#239"];
    const note = paused ? `<p class="cap" style="font-size:14px">The project's tasks are held: project paused. The banner at the top of the page says why.</p>` : "";
    const body = note + phoneGroup("Needs you", 1, ["#228"]) + phoneGroup("Running", 2, ["#231", "#226"]) + next + phoneGroup("Held", heldKeys.length, heldKeys, paused);
    return head + body + (state === "Views sheet" ? viewsSheet("Queue") : "");
  }

  screen({
    id: "tasks",
    area: "Tasks",
    name: "Tasks: Queue",
    tab: "Tasks",
    note: "What comes next, in the scheduler's order: what needs you, what runs, what is paused, what starts next and what is held, grouped by what holds it. Rows have no actions: a run starts on the task's page.",
    states: ["Queue", "Paused", "Runs paused", "Daily budget reached", "A long queue", "Reading from GitHub", "Nothing queued", "No open tasks", "Loading", "Error", "Read viewer", "Public visitor", "Views sheet"],
    desktop: (state) => layout("Queue", state, QUEUE_BODY[state]()),
    phone: queuePhone,
  });

  // Scheduled: [key, title, cron, its words, next fire, last run, when, tone, state, detail, its run going]
  const SCHEDULED = [
    ["fact:atlas/weekly-report", "Weekly performance report", "0 6 * * 1", "At 06:00, only on Monday", muted("Running now"), "Started", "4 min ago", "running", "Running", "explore", true],
    ["fact:atlas/dead-links", "Check dead links", "0 2 * * *", "At 02:00", muted("Due now"), "Failed", "yesterday", "passed", "Ready", mono("#2 in queue"), false],
    ["fact:atlas/dependency-review", "Review dependencies", "0 5 1 * *", "At 05:00, on day 1 of the month", "in 9 days", "Succeeded", "22 days ago", "passed", "Ready", "", false],
    ["fact:atlas/triage", "Triage old issues", "0 4 * * 1-5", "At 04:00, Monday through Friday", `<span style="white-space:nowrap">in 11 hours</span> <span class="cap" title="Computed from the cron: the Temporal Schedule could not be read">(from the cron)</span>`, null, "", "queued", "Planned", "", false],
  ];
  const internal = (key, name) => `<div class="fx-tcell"><a class="fx-link-mono" href="#"${go("task", "Scheduled")}>${key}</a><span class="t">${name}</span></div>`;
  const cron = (c, words) => `<span class="fx-cron"><span class="c">${c} <span>UTC</span></span><span class="e">${words}</span></span>`;
  const last = (words, when) => (words ? `<span class="fx-tstat"><a class="w" href="#"${go("run")}>${words}</a><span class="cap">${when}</span></span>` : muted("Never ran"));
  const scheduledTable = () =>
    table(["Task", "Cron", "Next fire", "Last run", "Status"], SCHEDULED.map((s) => ({ cells: [internal(s[0], s[1]), cron(s[2], s[3]), s[4], last(s[5], s[6]), status(s[7], s[8], s[9], s[10])], to: ["task", "Scheduled"] })));
  const SCHEDULED_BODY = {
    Scheduled: scheduledTable,
    "No scheduled tasks": () => empty("clock", "No scheduled tasks", "Snoozing.", "page"),
    Loading: () => loading("Loading the scheduled tasks…"),
    Error: () => errorBox("Could not load the scheduled tasks: the API did not answer."),
  };
  function scheduledPhone(state) {
    const head = phoneHead("Scheduled", state);
    if (state !== "Scheduled") return head + SCHEDULED_BODY[state]();
    const NEXT = { Running: "", Ready: "next in 9 days", Planned: "off" };
    const next = (s) => (s[9].includes("in queue") ? "due now" : NEXT[s[8]]);
    const ran = (s) => (s[5] ? (s[5] === "Started" ? "" : `last run ${s[5].toLowerCase()}`) : "never ran");
    const facts = (s) => [dot(s[7]), `${s[8]}${s[9] ? ` · ${s[9]}` : ""}`, mono(s[0].replace("fact:", "")), "medium", next(s), `${s[3]} (UTC)`, ran(s)].filter(Boolean);
    return head + list(SCHEDULED.map((s) => ({ title: s[1], facts: facts(s), end: "", to: ["task", "Scheduled"] })));
  }

  screen({
    id: "tasks-scheduled",
    area: "Tasks",
    name: "Tasks: Scheduled",
    tab: "Tasks",
    note: "The project's scheduled tasks: each cron, its next fire and how its last run went. Running ones come first, then due ones, then by next fire. A schedule changes through a PR to its file.",
    states: ["Scheduled", "No scheduled tasks", "Loading", "Error"],
    desktop: (state) => layout("Scheduled", state, SCHEDULED_BODY[state]()),
    phone: scheduledPhone,
  });
})();
