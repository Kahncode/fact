// Improve: the tab's frame (its sidebar, its page, a viewer who cannot act) and its Benchmarks view, the default
// (web/src/improve-routes.tsx, web/src/components/improve/). The one global this file adds is IMPROVE, the frame read by
// improve-*.js; benchmark data only this view needs stays here.
const IMPROVE = (() => {
  const C = INSIGHT_CHARTS;
  const VIEWS = [["Benchmarks", "benchmark", 4, "improve"], ["Experiments", "improve", 4, "improve-experiments"], ["Scorers", "scorer", 2, "improve-scorers"]];
  /** Who looks: an admin acts; a member cannot open AI edit; a reader and a public visitor act on nothing. */
  const VIEWER_STATES = { Member: "member", "Read viewer": "reader", "Public visitor": "public" };
  const viewer = (state) => VIEWER_STATES[state] ?? "admin";

  /** The sidebar (`ImproveNav`): each view with its count; the page opened under one is its sub-item. */
  function nav(view, sub, subTo) {
    const link = ([label, name, count, id]) => {
      const on = label === view && !sub ? ' aria-current="page"' : "";
      const under = label === view && sub ? `<li><a href="#" class="sub" aria-current="page"${go(...subTo)}>${sub}</a></li>` : "";
      return `<li><a href="#"${on}${go(id)}>${icon(name)}${label}<b>${count}</b></a></li>${under}`;
    };
    return `<nav class="fx-side"><ul>${VIEWS.map(link).join("")}</ul></nav>`;
  }
  const banner = (who) => (who === "reader" || who === "public" ? C.banner(who) : "");
  /** A call to action: disabled for whoever cannot act (`writes`); `admin` ones (AI edit) also for a member. */
  const act = (label, who, opts = {}) => btn(label, { ...opts, disabled: opts.disabled || who === "reader" || who === "public" || (opts.admin && who === "member") });
  /** The same for an action that starts a chat: a split button. */
  const chatAct = (label, who, opts = {}) => split(label, { ...opts, disabled: opts.disabled || who === "reader" || who === "public" || (opts.admin && who === "member") });
  /** A note of why the buttons are off, as their tooltip says it. */
  const why = (who, admin = false) => {
    const text = { reader: "You can view this project, not change it: that needs write access to its repository on GitHub.", public: "This is a public view: it cannot be modified.", member: admin ? "AI edit is for the project's admins: it changes .fact/, which runs on the factory." : "" }[who];
    return text ? `<div class="mk-float" style="top:178px;right:20px"><span class="fx-tip">${text}</span></div>` : "";
  };

  /** A page of the tab at desktop width: the sidebar, then the title, its actions and the body (no title: the body's). */
  function desktop({ view, sub, subTo, title, subtitle, actions, body, who }) {
    const head = !title ? "" : pageHead(title, actions, subtitle ? `<p class="cap" style="font-size:14px;line-height:20px;max-width:72ch">${subtitle}</p>` : "");
    return banner(who) + `<div style="position:relative">${page(C.withSide(nav(view, sub, subTo), head + body))}</div>`;
  }
  /** A page in the narrow layout: the title, the view's button (its sheet), the actions under it, then the body. */
  function phone({ view, title, actions = "", body, who, sheetOpen, detail }) {
    const current = VIEWS.find((v) => v[0] === view);
    const picker = detail ? "" : C.pickerBtn(view, current[1], current[2]);
    const rows = [{ title: "Improve" }, ...VIEWS.map(([label, name, count]) => ({ row: [name, label, count], current: label === view }))];
    return `${banner(who)}${title ? C.phoneTitle(title) : ""}${picker}${actions ? `<div class="row" style="gap:8px">${actions}</div>` : ""}${body}${sheetOpen ? sheet(rows, "Improve") : ""}`;
  }
  /** A detail page's header (`DetailHeader`): the line over the title, the facts under it, the actions; the others in ⋯. */
  function head({ above, title, facts, main, more = "", below = "", phone }) {
    const heading = `<div class="stack"><div style="font-size:14px;color:var(--ink-muted)">${above}</div><h1${phone ? ' style="font-size:24px;line-height:32px"' : ""}>${title}</h1></div>`;
    const others = phone && more ? btn("", { icon: "actions", size: "icon", aria: "More actions" }).replace("fx-btn secondary icon", "fx-btn secondary icon fx-pmore") : more;
    const acts = `<div class="acts"${phone ? ' style="justify-content:flex-start"' : ""}>${main}${others}</div>`;
    return `<header class="fx-dhead">${phone ? heading + acts : `<div class="top">${heading}${acts}</div>`}<div class="facts">${facts}</div>${below}</header>`;
  }
  const RUN_DOTS = { p: ["passed", "Succeeded"], f: ["failed", "Failed"], r: ["running", "Running"], q: ["queued", "Queued"] };
  /** A version's runs, a dot each, linking to its run (`RunDots`): "ppf" is two succeeded and one failed. */
  const dots = (runs) => (runs ? `<span class="row" style="gap:6px;flex-wrap:nowrap">${[...runs].map((r, i) => `<a href="#" aria-label="Run ${i + 1}: ${RUN_DOTS[r][1]}" style="display:inline-flex"${go("run")}>${dot(RUN_DOTS[r][0])}</a>`).join("")}</span>` : muted("—"));
  /** A change without a colour: a score's, whose better way fact does not know. */
  const plain = (text) => `<span class="cap" style="font-family:var(--font-mono)">${text}</span>`;
  /** The field that takes a task (`TaskPicker`): its text, and `open` the tasks its number or words find, under it. */
  function taskPicker({ label, text, help, open }) {
    const found = [["#214", "Retry flaky checks once", "queued", "Closed"], ["#210", "Tidy the header", "queued", "Closed"], ["#218", "Say why a run waits", "passed", "Ready"]];
    const rows = found.map((t, i) => ({ row: ["", `<span class="row" style="gap:8px;flex-wrap:nowrap;width:100%">${mono(t[0])}<span style="flex:1;min-width:0">${t[1]}</span><span class="cap row" style="gap:6px;flex-wrap:nowrap">${dot(t[2])}${t[3]}</span></span>`], active: i === 0 }));
    return `<div class="stack" style="gap:4px">${field("A number, or words of its title", { label, value: text, mono: true, ...(open ? {} : { help }) })}${open ? `<div aria-label="Tasks">${menu(rows, "100%")}</div>` : ""}</div>`;
  }
  return { viewer, act, chatAct, why, desktop, phone, head, dots, plain, taskPicker };
})();

(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  // title, copied from, [status, state], latest runs, cost, change, time, change, code quality, change, the cost's line
  const TASKS = [
    ["Retry flaky checks once", "#214", ["passed", "Up to date"], "ppf", "$2.31", "−12%", "19m 00s", "−5%", "0.79", "+1%", [2.9, 2.8, 2.7, 2.6, 2.62, 2.31]],
    ["Tidy the header", "#210", ["running", "Running, 1 of 3"], "prq", "$0.62", "+8%", "6m 10s", "+3%", "0.88", "0%", [0.7, 0.6, 0.58, 0.57, 0.62]],
    ["Paginate the run list", "#198", ["queued", "Waiting"], "qqq", "$3.40", "−4%", "27m 05s", "+1%", "0.74", "−2%", [3.1, 3.6, 3.5, 3.7, 3.54, 3.4]],
    ["Add a health check endpoint", null, ["queued", "Never run"], "", "", "", "", "", "", "", []],
  ];
  const SUB = "Copies of past tasks, run dry again whenever the workflow, fact or the harness changes.";
  const hint = (h) => `<span class="hint">${h}</span>`;
  const to = (t) => ["improve-benchmark", { Waiting: "Results", "Never run": "Never run" }[t[2][1]] ?? (t[2][0] === "running" ? "First runs" : "Results")];
  const origin = (t) => (t[1] ? taskRef(t[1]) : `<span class="cap">Written by hand</span>`);

  /** A measure's newest median and its change, over its line (`LatestMeasure`). */
  const latest = (value, delta, line) => (value ? `<div class="stack" style="gap:4px;align-items:flex-end"><span style="white-space:nowrap">${mono(value)} ${delta}</span>${C.sparkline(line)}</div>` : muted("—"));
  function rows() {
    const cols = ["Benchmark task", hint("State"), "Latest runs", ["Cost", "num"], ["Machine time", "num"], ["Code quality", "num"]];
    const row = (t) => ({ cells: [`<div class="stack" style="gap:2px;align-items:flex-start"><b style="font-weight:500">${t[0]}</b>${origin(t)}</div>`, chip(...t[2]), I.dots(t[3]), latest(t[4], C.change(t[5]), t[10]), latest(t[6], C.change(t[7]), t[10].map((v, i) => v * 7 + (i % 2))), latest(t[8], I.plain(t[9]), t[10].map((v, i) => 3 + i * 0.1 + (v % 0.3)))], to: to(t) });
    return table(cols, TASKS.map(row));
  }
  const listRows = () => list(TASKS.map((t) => ({ title: t[0], facts: [chip(...t[2]), ...(t[3] ? [I.dots(t[3]), `${mono(t[4])} ${C.change(t[5])}`, `${mono(t[6])} ${C.change(t[7])}`] : []), t[1] ? mono(t[1]) : "Written by hand"], to: to(t) })));

  /** The view's buttons: Add task, Run all (off while nothing is left to run), Compare (an experiment's variants). */
  const others = (who, { idle } = {}) => I.act("Run all", who, { icon: "start", disabled: idle }) + I.act("Compare", who, { icon: "compare", after: "picker" });
  const actions = (who, opts) => I.act("Add task", who, { icon: "add", variant: "default" }) + others(who, opts);
  const phoneActions = (who) => I.act("Add task", who, { icon: "add", variant: "default" }) + btn("", { icon: "actions", size: "icon", aria: "More actions" });
  /** What still runs, and what asked for it (`BenchmarkFill`); nothing once every run ended. */
  const running = callout("neutral", "time", "<b>Running 2 benchmarks</b>: 1 of 6 runs done. Workflow changed, 20 minutes ago.");

  // The list screen.
  const LIST = ["Benchmark tasks", "Empty", "Loading", "Error", "Read viewer", "Public visitor", "Picking a view"];
  const listBody = (state, phone) =>
    ({ Empty: () => empty("boat", "No benchmark tasks yet", "Same task, again and again.", phone ? "section" : "page"), Loading: () => loading("Loading the benchmarks…"), Error: () => errorBox("Could not load the benchmarks.") })[state]?.() ?? running + (phone ? listRows() : rows());
  screen({
    id: "improve",
    area: "Improve",
    name: "Improve: Benchmarks",
    tab: "Improve",
    note: "The tab opens on Benchmarks: copies of past tasks, run dry again whenever the workflow, fact or the harness changes. Each says where it stands, how its latest runs went, and how its cost, its time and its first score moved.",
    states: LIST,
    desktop: (state) => I.desktop({ view: "Benchmarks", title: "Benchmarks", subtitle: SUB, actions: actions(I.viewer(state), { idle: state === "Empty" }), body: listBody(state, false), who: I.viewer(state) }) + I.why(I.viewer(state)),
    phone: (state) => I.phone({ view: "Benchmarks", title: "Benchmarks", actions: phoneActions(I.viewer(state)), body: listBody(state, true), who: I.viewer(state), sheetOpen: state === "Picking a view" }),
  });

  // The actions screen: Add task's form with the task found by its number, Compare's menu.
  const ACTS = ["Add task: finding a task", "Add task: a task picked", "Add task: write one", "Add task refused", "Compare menu open", "Compare: no experiment declared", "More actions sheet"];
  function addForm(state) {
    const write = state === "Add task: write one";
    const refused = state === "Add task refused";
    const copied = { label: "Task to copy", help: "Only the text, labels and base commits are copied." };
    const copy =
      state === "Add task: finding a task"
        ? I.taskPicker({ ...copied, text: "21", open: true })
        : I.taskPicker({ ...copied, text: refused ? "gh:acme/atlas#999" : "gh:acme/atlas#214", ...(refused ? {} : { help: "Retry flaky checks once" }) });
    const fields = write
      ? `${field("", { label: "Title", value: "Add a health check endpoint" })}<div class="stack" style="gap:4px"><label class="fx-label">Body</label>${textarea("", { rows: 4, value: "GET /health answers 200 with the version once the database answers." })}</div>${field("", { label: "Base commit of acme/atlas", value: "85c997c2a41e0d6b9f3c8e71d2a5b40f6e9c1a37", mono: true, help: "The full SHA its runs start at." })}`
      : copy;
    const error = refused ? `<p role="alert" style="margin:0;font-size:14px;color:var(--status-failed)">Could not add the task: no task gh:acme/atlas#999 in atlas.</p>` : "";
    const ready = state !== "Add task: finding a task";
    return `<form class="fx-form" aria-label="Add task">${seg(["Copy a task", "Write one"], write ? "Write one" : "Copy a task")}${fields}${error}<div class="row" style="gap:8px">${btn("Add task", { variant: "default", size: "sm", icon: "add", disabled: !ready })}${btn("Cancel", { size: "sm" })}</div></form>`;
  }
  const compareMenu = (none) => menu([{ group: "Compare the variants of" }, ...(none ? [{ row: ["", muted("No experiment declared.")] }] : [{ row: ["compare", mono("verify_tool")] }, { row: ["compare", mono("sonnet_review")] }])], 256);
  function actsDesktop(state) {
    const menuOpen = state.startsWith("Compare");
    const above = state.startsWith("Add task") ? addForm(state) : "";
    const float = menuOpen ? `<div class="mk-float" style="top:236px;right:20px">${compareMenu(state.includes("no experiment"))}</div>` : "";
    return I.desktop({ view: "Benchmarks", title: "Benchmarks", subtitle: SUB, actions: actions("admin"), body: above + rows(), who: "admin" }) + float;
  }
  function actsPhone(state) {
    const above = state.startsWith("Add task") ? addForm(state) : "";
    const none = state.includes("no experiment");
    const choices = state.startsWith("Compare")
      ? sheet([{ title: "Compare the variants of" }, ...(none ? [{ html: `<p class="cap">No experiment declared.</p>` }] : [{ row: ["", "verify_tool"] }, { row: ["", "sonnet_review"] }])], "Compare")
      : state === "More actions sheet" ? sheet([{ row: ["start", "Run all"] }, { row: ["compare", "Compare"] }], "More actions") : "";
    return I.phone({ view: "Benchmarks", title: "Benchmarks", actions: phoneActions("admin"), body: above + listRows(), who: "admin" }) + choices;
  }
  screen({
    id: "improve-benchmarks",
    area: "Improve",
    name: "Benchmarks: Add task, Compare",
    tab: "Improve",
    note: "Add task copies a task found by its number or its title, or takes one written by hand. Compare runs every task with one experiment's variants forced; Run all runs the tasks where something changed.",
    states: ACTS,
    desktop: actsDesktop,
    phone: actsPhone,
  });
})();
