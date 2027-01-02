// A task's page (web/src/components/tasks/task-detail.tsx): the header it shares with a run's page (task-actions.tsx,
// use-task-page-actions.tsx, run-now-form.tsx, drop-task.tsx), the main column (the Needs you card, the description,
// task-runs.tsx) and the sidebar (task-sidebar.tsx, task-fields.tsx, task-schedule.tsx). Its parts are task-parts.js.
(() => {
  const P = TASK_PAGE_PARTS;
  const B = (label, icon, variant = "secondary", extra = {}) => btn(label, { icon, variant, ...extra });
  const RUN_NOW = B("Run now", "start", "default");
  const RUN_NOW_OFF = B("Run now", "start", "default", { disabled: true });
  const CHAT = split("Chat", { to: ["chat"] });
  /** Chat in a sheet of actions: a row per choice, as a menu has no room to open there. */
  const CHAT_ROWS = [["ai", "Chat"], ["yourAgent", "Copy prompt"]];
  const MANY = Array.from({ length: 12 }, (_, n) => `#${246 + n}`);
  const DROP = ["drop", "Drop", true];
  const MARK_READY = B("Mark ready", "ready");
  /** Copies a past task, done and run by fact, into a benchmark task and opens it: always behind ⋯. */
  const BENCH = ["benchmark", "Add to benchmarks"];
  const OPEN_RUN = B("Open the run", "runs", "default", { to: ["run"] });
  const desc = (...parts) => parts.map((p) => (p.startsWith("<") ? p : `<p>${p}</p>`)).join("");

  // Each task the page shows: [key, title], its state chip, figures, actions (main, the second in view, the rest behind ⋯), Needs you card,
  // description, runs and sidebar (P.sidebar's fields).
  const TASKS = {
    ready: {
      key: "gh:acme/atlas#233", title: "Cache the repository list so the picker opens at once", tone: "passed", state: "Ready",
      main: RUN_NOW, second: CHAT, more: [DROP], sheet: [...CHAT_ROWS, ["drop", "Drop", true]],
      body: desc("Opening New project reads every repository from GitHub and takes seconds. Keep the list for a few minutes and refresh it in the background.", "<h3>Acceptance criteria</h3>", "<ul><li>The picker opens at once.</li><li>A new repository shows within five minutes.</li></ul>"),
      runs: [], place: `<span><b style="font-family:var(--font-mono)">#1</b> in the queue</span>`, ready: true, priority: "high", type: "feature", complexity: "standard",
      relations: { parent: ["#220"] },
    },
    planned: {
      key: "gh:acme/atlas#241", title: "A weekly digest of what merged", tone: "queued", state: "Planned",
      main: split("Plan", { variant: "default", to: ["chat", "Plan on a task: starting"] }), second: MARK_READY, more: [DROP], sheet: [["ready", "Mark ready"], ["drop", "Drop", true]],
      body: desc("Every Monday, send each member a short digest of the PRs that merged in their projects last week, with their tasks' keys and the time each took."),
      runs: [], place: "Not marked ready", ready: false, priority: "low", type: "feature", complexity: "standard", plannedIn: "fact:atlas/plan-10",
    },
    idea: {
      key: "gh:acme/atlas#242", title: "Export runs to CSV", tone: "queued", state: "Idea",
      main: split("Plan", { variant: "default", to: ["chat", "Plan on a task: starting"] }), second: MARK_READY, more: [DROP], sheet: [["ready", "Mark ready"], ["drop", "Drop", true]],
      body: desc("Filed by the weekly performance report: people copy the Runs table into a spreadsheet by hand to share costs. A CSV of the filtered runs would save it."),
      runs: [], place: "Not marked ready", ready: false, priority: "low", type: "feature", complexity: "standard", labels: ["fact:idea"],
    },
    planning: {
      key: "gh:acme/atlas#244", title: "Group runs by workflow", tone: "running", state: "Planning",
      main: B("Open chat", "ai", "default", { to: ["chat"] }) + B("Open the run", "runs", "secondary", { to: ["run"] }),
      body: desc("The Runs tab lists every workflow's runs together. Group them by workflow, each group with its own totals."),
      figures: ["4m", "$0.31"], runs: [["running", "Running", "planning", "4 min ago", "4m", "$0.31", ""]], place: "Not marked ready", ready: false, priority: "low", type: "feature", complexity: "standard", labels: ["type:epic"],
    },
    planningReady: {
      key: "gh:acme/atlas#233", title: "Cache the repository list so the picker opens at once", tone: "running", state: "Planning",
      main: B("Open chat", "ai", "default", { to: ["chat"] }), second: B("Run now", "start"), sheet: [["start", "Run now"]],
      body: desc("Opening New project reads every repository from GitHub and takes seconds. Keep the list for a few minutes and refresh it in the background."),
      figures: ["2m", "$0.12"], runs: [["running", "Running", "planning", "2 min ago", "2m", "$0.12", ""]], place: "A chat is open on it", ready: true, priority: "high", type: "feature", complexity: "standard",
    },
    running: {
      key: "gh:acme/atlas#231", title: "Wire the settings form to the API", tone: "running", state: "Running", main: OPEN_RUN, second: CHAT, sheet: CHAT_ROWS,
      body: desc("The settings form is drawn but saves nothing. Connect it to the API and show what was refused beside its field."),
      figures: ["6m", "$0.42"], runs: [["running", "Running", "standard", "6 min ago", "6m", "$0.42", ""]], place: "Running", ready: true, priority: "medium", type: "feature", complexity: "standard",
    },
    paused: {
      key: "gh:acme/atlas#231", title: "Wire the settings form to the API", tone: "paused", state: "Paused", main: OPEN_RUN, second: CHAT, sheet: CHAT_ROWS,
      body: desc("The settings form is drawn but saves nothing. Connect it to the API and show what was refused beside its field."),
      figures: ["19m", "$0.42"], runs: [["paused", "Paused", "standard", "2 h ago", "19m", "$0.42", ""]], place: "Until Dec 24, 2026, 4:01 AM: pool linux reached the usage reserve", ready: true, priority: "medium", type: "feature", complexity: "standard",
    },
    gate: {
      key: "gh:acme/atlas#228", title: "Retry failed webhook deliveries with backoff", tone: "waiting", state: "Needs you", main: OPEN_RUN, needs: "gate",
      body: desc("A webhook delivery that fails is lost. Retry it with an exponential backoff, and show the deliveries that gave up in the project's Inbox."),
      figures: ["38m", "$1.20"], runs: [["waiting", "Waiting", "standard", "38 min ago", "38m", "$1.20", ""]], place: "Running", ready: true, priority: "high", type: "feature", complexity: "complex",
      labels: ["area:webhooks"], relations: { blocks: ["#236"] },
    },
    heldNoRun: {
      key: "gh:acme/atlas#237", title: "Rotate the webhook signing secret", tone: "waiting", state: "Needs you", main: RUN_NOW_OFF, second: CHAT, sheet: CHAT_ROWS, needs: "action",
      body: desc("The signing secret has not changed since the project started. Rotate it, and keep the old one valid for a day so no delivery is refused."),
      runs: [], place: "Held: Needs you", ready: true, priority: "high", type: "chore", complexity: "standard", labels: ["area:webhooks", "fact:needs-human"],
    },
    heldRun: {
      key: "gh:acme/atlas#224", title: "Fix the flaky login test", tone: "waiting", state: "Needs you", main: RUN_NOW_OFF, second: CHAT, sheet: [...CHAT_ROWS], needs: "reschedule",
      body: desc("`test_login_redirect` fails about one run in ten on CI, never locally. Find why and make it pass every time."),
      figures: ["51m", "$2.08"], runs: [["waiting", "Needs you", "standard", "2 hours ago", "51m", "$2.08", ""]], place: "Held: Needs you", ready: true, priority: "urgent", type: "bug", complexity: "trivial", labels: ["fact:needs-human"],
    },
    human: {
      key: "gh:acme/atlas#240", title: "Add the deploy key to the repository's secrets", tone: "waiting", state: "Needs you", main: CHAT, needs: "human",
      body: desc("Create a deploy key for `acme/atlas` with write access, and add its private half as the `DEPLOY_KEY` secret of the repository."),
      runs: [], place: "Held: Needs you", ready: true, priority: "medium", type: "human", complexity: "standard",
    },
    blocked: {
      key: "gh:acme/atlas#236", title: "Import tasks from a CSV file", tone: "passed", state: "Ready", main: RUN_NOW_OFF, tip: "gh:acme/atlas#236 waits on gh:acme/atlas#228", second: CHAT, more: [DROP], sheet: [...CHAT_ROWS, ["drop", "Drop", true]],
      body: desc("Let a person import tasks from a CSV file with a title, a body and labels per row. It uses the retry of #228 for the tracker's rate limit."),
      runs: [], place: `<span>Held: Waiting on other tasks</span><span class="cap" style="font-size:14px">Would be ${mono("#2")} after ${taskRef("#228", ["task", "Waiting at a gate"])}</span>`, ready: true, priority: "low", type: "feature", complexity: "standard",
      relations: { waiting: ["#228"], depends: [["#228", "not done"]] },
    },
    blockedByMany: {
      key: "gh:acme/atlas#245", title: "Move the settings to the new layout", tone: "passed", state: "Ready", main: RUN_NOW_OFF, tip: "gh:acme/atlas#245 waits on gh:acme/atlas#246, gh:acme/atlas#247", second: CHAT, more: [DROP], sheet: [...CHAT_ROWS, ["drop", "Drop", true]],
      body: desc("Every settings page moves to the new layout, one task per page."),
      runs: [], place: `<span>Held: Waiting on other tasks</span>`, ready: true, priority: "low", type: "feature", complexity: "complex", labels: ["type:epic"],
      relations: { waiting: MANY, depends: MANY.map((k) => [k, "not done"]) },
    },
    hiddenBlocker: {
      key: "gh:acme/atlas#248", title: "Read the billing plan from the shared library", tone: "passed", state: "Ready", main: RUN_NOW_OFF, tip: "gh:acme/atlas#248 waits on a blocker fact cannot see", second: CHAT, more: [DROP], sheet: [...CHAT_ROWS, ["drop", "Drop", true]],
      body: desc("The plan's limits come from the shared library instead of a copy in this repository."),
      runs: [], place: `<span>Held: Waiting on other tasks</span>`, ready: true, priority: "medium", type: "feature", complexity: "standard",
      relations: { hidden: true },
    },
    scheduled: {
      key: "fact:atlas/dependency-review", title: "Review dependencies", tone: "passed", state: "Ready", main: RUN_NOW, second: CHAT, sheet: [...CHAT_ROWS],
      body: desc("List the dependencies of every repository of the project that have a newer version, with what changed, and file one task per upgrade worth making."),
      figures: ["1h 44m", "$4.34"], runs: [["passed", "Succeeded", "explore", "22 days ago", "41m", "$2.10", ""], ["passed", "Succeeded", "explore", "2 months ago", "1h 3m", "$2.24", ""]],
      place: "Waiting for the next fire", schedule: true, priority: "high", type: "chore", complexity: "standard", internal: true,
    },
    done: {
      key: "gh:acme/atlas#214", title: "Retry flaky checks once", tone: "passed", state: "Done", main: RUN_NOW_OFF, tip: "gh:acme/atlas#214 is closed: reopen it to run it again", more: [BENCH], sheet: [["benchmark", "Add to benchmarks"]],
      body: desc("A check marked flaky that fails runs again, once. The step fails only when both attempts fail."),
      figures: ["38m", "$2.83"], runs: [["passed", "Succeeded", "standard", "yesterday", "38m", "$2.83", prRef(412, "merged")]], place: `<span class="cap" style="font-size:14px">Not in fact's queue</span>`, closed: true, priority: "medium", type: "feature", complexity: "standard",
    },
    dropped: {
      key: "gh:acme/atlas#205", title: "Dark mode for charts", tone: "queued", state: "Dropped", main: RUN_NOW_OFF, tip: "gh:acme/atlas#205 is closed: reopen it to run it again",
      body: desc("The charts keep their light colours in the dark theme. Give each chart colour a dark value."),
      runs: [], place: `<span class="cap" style="font-size:14px">Not in fact's queue</span>`, closed: true, priority: "low", type: "feature", complexity: "standard",
    },
  };

  // Each state: the task it shows, then what changes on it.
  const STATES = {
    Ready: ["ready"],
    "Run now form open": ["ready", { below: "runNow" }],
    "Drop form open": ["ready", { below: "drop" }],
    Planned: ["planned"],
    Idea: ["idea"],
    Planning: ["planning"],
    "Planning a ready task": ["planningReady"],
    Running: ["running"],
    Paused: ["paused"],
    "Waiting at a gate": ["gate"],
    "Held with no run": ["heldNoRun"],
    "Held by a run's end": ["heldRun"],
    "Human task": ["human"],
    "Blocked by another task": ["blocked", { tipOpen: true }],
    "Blocked by many tasks": ["blockedByMany"],
    "Blocked by a task fact cannot see": ["hiddenBlocker"],
    Scheduled: ["scheduled"],
    Done: ["done"],
    Dropped: ["dropped"],
    "More actions open": ["ready", { sheetOpen: true }],
    "Opening (fact's copy)": ["ready", { placeholder: true }],
    "Refresh failed": ["ready", { below: "refreshFailed" }],
    "Read viewer": ["ready", { viewer: "read" }],
    "Public visitor": ["ready", { viewer: "public" }],
    Loading: [null],
    "Not found": [null],
  };
  const taskOf = (state) => {
    const [base, change = {}] = STATES[state];
    return base && { ...TASKS[base], ...change };
  };

  const full = (html) => html.replace('class="fx-page"', 'class="fx-page fx-tfull"');
  const desktop = (state) => {
    if (state === "Loading") return page(loading("Loading the task…", { page: true }));
    if (state === "Not found") return page(errorBox("Could not load gh:acme/atlas#999: no task gh:acme/atlas#999 in atlas."));
    return P.banner(taskOf(state)) + full(page(P.off(taskOf(state), P.detail(taskOf(state), false))));
  };
  const phone = (state) => {
    if (state === "Loading") return loading("Loading the task…", { page: true });
    if (state === "Not found") return errorBox("Could not load gh:acme/atlas#999: no task gh:acme/atlas#999 in atlas.");
    const t = taskOf(state);
    const banner = P.banner(t) ? `<div style="margin:-16px -16px 0">${P.banner(t)}</div>` : "";
    return banner + P.off(t, P.detail(t, true));
  };

  screen({
    id: "task",
    area: "Tasks",
    name: "A task",
    tab: "Tasks",
    note: "One task, laid out like an issue: its state and runs' figures with the one action that matters now, what it needs from you, its description whole, every run of it, and the labels fact controls beside them.",
    states: Object.keys(STATES),
    desktop,
    phone,
    narrow: () => ({ back: true, title: "Tasks", line: DATA.project }),
  });
})();
