// Home: a project's Home tab (web/src/components/home/home.tsx; docs/spec/ui-home.md, A project's home): its most
// severe problem's banner, its Inbox beside its Queue, its last 7 days, then Recently finished.
(() => {
  const H = HOME_PARTS;
  const byKey = (key) => DATA.tasks.find((t) => t.key === key);
  const mine = H.NEEDS.filter((r) => r.project === DATA.project && !r.chat && !r.problem).slice(0, 4);

  const inbox = (rows) =>
    H.hsec("Inbox", rows.length, ["inbox"], rows.length ? H.needsList(rows, false) : empty("coffee", "Nothing in your inbox", "", "small"));

  /** A row of the Queue (`home-row.tsx`): its marker, the title over its line, one value at the right. */
  const hrow = (marker, title, sub, right, mono = false) =>
    `<div class="fx-hrow"${go("task")}><span class="m ${marker.cls ?? ""}">${marker.html}</span><span class="x"><span>${title}</span><span class="s">${sub}</span></span><span class="r ${mono ? "mono" : ""}">${right}</span></div>`;
  const key = (k) => `<span class="key">${k}</span>`;
  const runningRow = ([k, status, doing, time]) =>
    hrow({ html: dot(status) }, byKey(k).title, `${key(k)}<span class="${status === "waiting" ? "w" : ""}">${doing}</span>`, time, true);
  const nextRow = ([k, after], i) =>
    hrow({ html: i + 1, cls: after ? "pos after" : "pos" }, byKey(k).title, key(k) + (after ? `<span>after ${key(after)}</span>` : ""), byKey(k).priority);
  /** A part of the card, shown only with something in it. */
  const part = (name, title, rows = []) =>
    rows.length ? `<div class="fx-qpart"><h3>${icon(name)}${title} <b>${rows.length}</b></h3>${rows.join("")}</div>` : "";
  const held = (chips) =>
    chips.length ? `<p class="fx-held"><span>Held ${mono(chips.reduce((s, c) => s + c[1], 0))}:</span>${chips.map(([status, n, label]) => `<a href="#"${go("tasks")}>${dot(status)}${n} ${label}</a>`).join("")}</p>` : "";

  const QUEUES = {
    busy: { running: [["#231", "running", "Implement", "6m"], ["#228", "waiting", "Waiting for you at Review", "38m"], ["#226", "running", "Wait for CI", "52m"]], next: [["#233"], ["#236", "#228"]], held: [["failed", 1, "failed too often"], ["waiting", 1, "needs you"]] },
    quiet: { running: [], next: [], held: [["queued", 1, "waiting on other tasks"]] },
    empty: { running: [], next: [], held: [] },
    noRunner: { running: [], next: [["#233"], ["#226"]], held: [] },
    paused: { running: [["#231", "running", "Implement", "6m"]], next: [], held: [["queued", 2, "project paused"]] },
    runsPaused: { running: [], paused: [["#231", "paused", "until Dec 24, 2026, 4:01 AM: pool linux reached its usage reserve", "2h"], ["#226", "paused", "runner build-01 is disconnected", "3h"]], next: [], held: [["queued", 2, "runner pool paused"]] },
    pausedQuiet: { running: [], next: [], held: [["queued", 3, "project paused"]] },
  };
  function queue(q) {
    const body = part("runs", "Running", q.running.map(runningRow)) + part("held", "Paused", q.paused?.map(runningRow)) + part("queue", "Next up", q.next.map(nextRow)) + held(q.held);
    return H.hsec("Queue", q.running.length + (q.paused?.length ?? 0) + q.next.length, ["tasks"], body ? `<div class="fx-queue">${body}</div>` : empty("ticked", "The queue is empty", "", "small"));
  }

  /** The week: the Insights tiles, then merged and runs per day, then cost and human actions per day. */
  const WEEKS = {
    busy: { tiles: ["48", "7", "$38.40", "$5.49", "3", "4"], merged: [[1, 0], [0, 0], [1, 1], [1, 0], [0, 0], [2, 0], [0, 1]], runs: [[2, 1, 1, 0], [1, 0, 2, 1], [3, 1, 0, 0], [2, 2, 1, 1], [0, 1, 0, 0], [4, 1, 1, 0], [2, 1, 2, 1]], cost: [4, 6, 9, 5, 1, 8, 5], actions: [1, 0, 2, 3, 0, 1, 2] },
    quiet: { tiles: ["6", "1", "$4.20", "$4.20", "0", "1"], merged: [[0, 0], [0, 0], [1, 0], [0, 0], [0, 0], [0, 0], [0, 0]], runs: [[0, 0, 1, 0], [0, 0, 0, 0], [1, 0, 0, 0], [0, 0, 2, 0], [0, 0, 0, 0], [0, 0, 1, 1], [0, 0, 0, 0]], cost: [0, 0, 2, 1, 0, 1, 0], actions: [0, 0, 0, 0, 0, 0, 0] },
  };
  WEEKS.empty = { tiles: ["0", "0", "$0.00", "–", "0", "0"], merged: WEEKS.quiet.merged.map(() => [0, 0]), runs: WEEKS.quiet.runs.map(() => [0, 0, 0, 0]), cost: [0, 0, 0, 0, 0, 0, 0], actions: [0, 0, 0, 0, 0, 0, 0] };
  const TILE_NAMES = ["Runs", "Tasks done", "Total cost", "Average cost per task", "Needed a human", "Auto merged"];
  const sum = (days, i) => days.reduce((s, d) => s + (Array.isArray(d) ? d[i] : d), 0);
  function chart(title, days, colors, labels) {
    const peak = Math.max(1, ...days.map((d) => (Array.isArray(d) ? d.reduce((a, b) => a + b, 0) : d)));
    const col = (d) => `<span class="col">${(Array.isArray(d) ? d : [d]).map((n, i) => (n ? `<i style="height:${(n / peak) * 100}%;background:var(${colors[i]})"></i>` : "")).join("")}</span>`;
    const legend = labels.map((l, i) => `<span style="--c:var(${colors[i]})">${l} <b style="font-family:var(--font-mono)">${Array.isArray(days[0]) ? sum(days, i) : sum(days)}</b></span>`).join("");
    return `<div class="stack" style="gap:8px"><h3 style="font-size:16px;line-height:24px">${title}</h3><div class="fx-legend">${legend}</div><div class="fx-bars fx-days">${days.map(col).join("")}</div><div class="fx-daymarks"><span>Thu</span><span>Wed</span></div></div>`;
  }
  function week(w) {
    const tiles = `<div style="display:grid;grid-template-columns:repeat(6,1fr);gap:12px">${TILE_NAMES.map((n, i) => stat(n, w.tiles[i])).join("")}</div>`;
    const two = (a, b) => `<div style="display:grid;grid-template-columns:1fr 1fr;gap:24px">${a}${b}</div>`;
    const days = two(chart("Change sets merged per day", w.merged, ["--chart-auto-merged", "--chart-human-review"], ["No human action", "Human action"]), chart("Runs per day", w.runs, ["--chart-auto-merged", "--chart-human-review", "--chart-other", "--chart-failed"], ["Auto merged", "Human review", "Other", "Failed"]));
    const trends = two(chart("Cost per day", w.cost, ["--chart-other"], ["Cost"]).replace(/(<b[^>]*>)(\d+)<\/b>/, "$1$$$2</b>"), chart("Human actions per day", w.actions, ["--chart-human-review"], ["Human actions"]));
    return `<div class="stack" style="grid-column:span 2;gap:24px">${H.hsec("Last 7 days", null, ["insights"], tiles)}${days}${trends}</div>`;
  }

  const FINISHED = [["#214", "Merged", "1 run, 38m, $2.83", "yesterday"], ["#210", "Merged", "1 run, 21m, $0.88", "2 days ago"]];
  const finished = (rows) =>
    `<div style="grid-column:span 2;min-width:0">${H.hsec("Recently finished", null, ["tasks", "Finished"], rows.length ? table(["Task", "Outcome", "Priority", "Runs", "Closed"], rows.map(([k, out, runs, when]) => ({ cells: [`${taskRef(k)} ${byKey(k).title}`, out, tag(byKey(k).priority, true), mono(runs), muted(when)], to: ["task"] }))) : empty("seedling", "No finished tasks yet", "", "small"))}</div>`;

  const grid = (html) => HOME_PARTS.fill(`${pageHead("Home")}<div style="display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:stretch">${html}</div>`);
  const home = ({ rows = mine, q = "busy", w = "busy", done = FINISHED } = {}) => grid(inbox(rows) + queue(QUEUES[q]) + week(WEEKS[w]) + finished(done));
  const sections = (inboxBody, queueBody, weekBody, doneBody) =>
    grid(H.hsec("Inbox", "–", ["inbox"], inboxBody) + H.hsec("Queue", "–", ["tasks"], queueBody) + `<div style="grid-column:span 2">${H.hsec("Last 7 days", null, ["insights"], weekBody)}</div>` + `<div style="grid-column:span 2">${H.hsec("Recently finished", null, ["tasks", "Finished"], doneBody)}</div>`);

  /** What a project's Home holds under a problem's banner. */
  H.problemHome = (p) => (p.quiet ? { rows: [], q: p.q, w: "quiet", done: FINISHED.slice(0, 1) } : { rows: mine.slice(0, 2), q: p.q });

  const DESKTOP = {
    Busy: () => home(),
    Quiet: () => home({ rows: [], q: "quiet", w: "quiet", done: FINISHED.slice(0, 1) }),
    Paused: () => H.BANNERS.paused + home({ rows: mine.slice(0, 2), q: "paused" }),
    "Paused, nothing open": () => H.BANNERS.pausedQuiet + home({ rows: [], q: "pausedQuiet", w: "quiet", done: FINISHED.slice(0, 1) }),
    ...Object.fromEntries(Object.entries(H.PROBLEM_STATES).map(([state, p]) => [state, () => p.html + home(H.problemHome(p)) + (p.over ?? "")])),
    "Just set up": () => home({ rows: [], q: "empty", w: "empty", done: [] }),
    "Read viewer": () => H.BANNERS.viewer + home(),
    "Public visitor": () => H.BANNERS.public + home(),
    "Project switcher open": () => home() + H.switcherFloat(DATA.project),
    Loading: () => sections(loading("Loading the inbox…"), loading("Loading the queue…"), `<div class="fx-loading page" role="status"><span class="ring"></span><span>Loading the last 7 days…</span></div>`, loading("Loading the finished tasks…")),
    Error: () => sections(errorBox("Could not load the inbox: the API did not answer."), errorBox("Could not load the queue: the API did not answer."), errorBox("Could not load the last 7 days: the API did not answer."), errorBox("Could not load the finished tasks: the API did not answer.")),
    "Not found": () => HOME_PARTS.fill(empty("signpost", "No project named atlsa", "Never heard of it.", "page"), "narrow"),
  };
  HOME_PARTS.projectHome = { QUEUES, WEEKS, FINISHED, mine, byKey };

  screen({
    id: "project-home",
    area: "Home",
    name: "A project's Home",
    tab: "Home",
    note: "One project at a glance: what asks something of you beside what runs and what is next, then its week and what finished.",
    states: Object.keys(DESKTOP),
    desktop: (state) => DESKTOP[state](),
    phone: (state) => HOME_PARTS.projectPhone(state),
  });
})();
