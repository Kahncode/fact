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
  return { viewer, act, chatAct, why, desktop, phone };
})();

(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  // title, copied from, labels, points, cost, change, time, change, succeeded, cost line
  const TASKS = [
    ["Retry flaky checks once", "gh:acme/atlas#214", ["type:feature", "complexity:standard"], 6, "$2.31", "−12%", "18m 40s", "−8%", "3/3", [2.9, 2.8, 2.7, 2.6, 2.62, 2.31]],
    ["Tidy the header", "gh:acme/atlas#210", ["type:chore", "complexity:trivial"], 5, "$0.62", "+8%", "6m 10s", "+3%", "3/3", [0.7, 0.6, 0.58, 0.57, 0.62]],
    ["Paginate the run list", "gh:acme/atlas#198", ["type:feature", "complexity:standard"], 6, "$3.40", "−4%", "27m 05s", "+1%", "2/3", [3.1, 3.6, 3.5, 3.7, 3.54, 3.4]],
    ["Add a health check endpoint", null, [], 1, "$1.10", "", "9m 20s", "", "3/3", [1.1]],
  ];
  const SUB = "Copies of past tasks, run dry again whenever the workflow, fact or the harness changes.";
  const hint = (h) => `<span class="hint">${h}</span>`;
  const latest = (value, delta) => `<span style="white-space:nowrap">${mono(value)} ${delta ? C.change(delta) : ""}</span>`;
  const labels = (t) => [...t[2].map((l) => tag(l, true)), ...(t[1] ? [] : [tag("written by hand", true)])].join(" ");

  function rows() {
    const cols = ["Benchmark task", "Copied from", ["Points", "num"], [hint("Cost (latest)"), "num"], ["Machine time (latest)", "num"], [hint("Succeeded"), "num"], "Cost over time"];
    const row = (t) => ({ cells: [`<div class="stack" style="gap:2px"><b style="font-weight:500">${t[0]}</b><span class="row" style="gap:4px">${labels(t)}</span></div>`, t[1] ? `<span style="font:12px var(--font-mono)">${t[1]}</span>` : muted("—"), mono(t[3]), latest(t[4], t[5]), latest(t[6], t[7]), mono(t[8]), C.sparkline(t[9])], to: ["improve-benchmark", t[3] === 1 ? "Too few points" : "Timeline"] });
    return table(cols, TASKS.map(row));
  }
  const listRows = () => list(TASKS.map((t) => ({ title: t[0], facts: [`${t[3]} ${t[3] === 1 ? "point" : "points"}`, `${mono(t[4])} ${t[5] ? C.change(t[5]) : ""}`, mono(t[6]), `${t[8]} succeeded`], to: ["improve-benchmark", t[3] === 1 ? "Too few points" : "Timeline"] })));

  /** The view's buttons: Add task, Compare (an experiment's variants), Run (every task's current point). */
  const actions = (who, { pending } = {}) => I.act("Add task", who, { icon: "add" }) + I.act("Compare", who, { icon: "compare", after: "picker" }) + I.act("Run", who, { icon: "start", pending });

  // The list screen.
  const LIST = ["Benchmark tasks", "Empty", "Loading", "Error", "Read viewer", "Public visitor", "Picking a view"];
  const listBody = (state, phone) =>
    ({ Empty: () => empty("boat", "No benchmark tasks yet", "Same task, again and again.", phone ? "section" : "page"), Loading: () => loading("Loading the benchmarks…"), Error: () => errorBox("Could not load the benchmarks.") })[state]?.() ?? (phone ? listRows() : rows());
  screen({
    id: "improve",
    area: "Improve",
    name: "Improve: Benchmarks",
    tab: "Improve",
    note: "The tab opens on Benchmarks: copies of past tasks, run dry again whenever the workflow, fact or the harness changes, so their cost and time read as a timeline.",
    states: LIST,
    desktop: (state) => I.desktop({ view: "Benchmarks", title: "Benchmarks", subtitle: SUB, actions: actions(I.viewer(state)), body: listBody(state, false), who: I.viewer(state) }) + I.why(I.viewer(state)),
    phone: (state) => I.phone({ view: "Benchmarks", title: "Benchmarks", actions: I.act("Add task", I.viewer(state), { icon: "add" }) + I.act("", I.viewer(state), { icon: "actions", size: "icon", aria: "More actions" }), body: listBody(state, true), who: I.viewer(state), sheetOpen: state === "Picking a view" }),
  });

  // The actions screen: Add task's form, Compare's menu, a fill started.
  const ACTS = ["Add task: copy a task", "Add task: write one", "Add task refused", "Compare menu open", "Compare: no experiment declared", "Filling points"];
  function addForm(state) {
    const write = state === "Add task: write one";
    const refused = state === "Add task refused";
    const fields = write
      ? `${field("", { label: "Title", value: "Add a health check endpoint" })}<div class="stack" style="gap:4px"><label class="fx-label">Body</label>${textarea("", { rows: 4, value: "GET /health answers 200 with the version once the database answers." })}</div>${field("", { label: "Base commit of acme/atlas", value: "85c997c2a41e0d6b9f3c8e71d2a5b40f6e9c1a37", mono: true, help: "The full SHA its runs start at." })}`
      : field("gh:owner/repo#12", { label: "Task to copy", value: refused ? "gh:acme/atlas#999" : "gh:acme/atlas#214", mono: true, help: "The task's key, as shown on the task's page. Only the text, labels and base commits are copied." });
    const error = refused ? `<p role="alert" style="margin:0;font-size:14px;color:var(--status-failed)">Could not add the task: no task gh:acme/atlas#999 in atlas.</p>` : "";
    return `<form class="fx-form" aria-label="Add task">${seg(["Copy a task", "Write one"], write ? "Write one" : "Copy a task")}${fields}${error}<div class="row" style="gap:8px">${btn("Add task", { variant: "default", size: "sm", icon: "add" })}${btn("Cancel", { size: "sm" })}</div></form>`;
  }
  const compareMenu = (none) => menu([{ group: "Compare the variants of" }, ...(none ? [{ row: ["", muted("No experiment declared.")] }] : [{ row: ["compare", mono("verify_tool")] }, { row: ["compare", mono("sonnet_review")] }])], 256);
  const filling = callout("neutral", "time", "Filling 8 points, behind the ready tasks.");
  function actsDesktop(state) {
    const menuOpen = state.startsWith("Compare");
    const above = state.startsWith("Add task") ? addForm(state) : state === "Filling points" ? filling : "";
    const float = menuOpen ? `<div class="mk-float" style="top:236px;left:380px">${compareMenu(state.includes("no experiment"))}</div>` : "";
    return I.desktop({ view: "Benchmarks", title: "Benchmarks", subtitle: SUB, actions: actions("admin", { pending: state === "Filling points" }), body: above + rows(), who: "admin" }) + float;
  }
  function actsPhone(state) {
    const above = state.startsWith("Add task") ? addForm(state) : state === "Filling points" ? filling : "";
    const none = state.includes("no experiment");
    const choices = state.startsWith("Compare") ? sheet([{ title: "Compare the variants of" }, ...(none ? [{ html: `<p class="cap">No experiment declared.</p>` }] : [{ row: ["compare", "verify_tool"] }, { row: ["compare", "sonnet_review"] }])], "Compare") : "";
    return I.phone({ view: "Benchmarks", title: "Benchmarks", actions: btn("Add task", { icon: "add" }) + btn("", { icon: "actions", size: "icon", aria: "More actions" }), body: above + listRows(), who: "admin" }) + choices;
  }
  screen({
    id: "improve-benchmarks",
    area: "Improve",
    name: "Benchmarks: Add task, Compare, Run",
    tab: "Improve",
    note: "Add task copies a task by its key, or takes one written by hand. Compare runs every task with one experiment's variants forced; Run fills each task's current point.",
    states: ACTS,
    desktop: actsDesktop,
    phone: actsPhone,
  });
})();
