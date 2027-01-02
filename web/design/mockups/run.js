// A run's page (web/src/routes/run.tsx, components/run/): what it is for and what it produced first, then the graph,
// the steps, the handoff note and assumptions, its usage, scores and details, and the task's earlier runs. Its parts are run-kit.js's.
(() => {
  const K = RUNS_KIT;
  const T = (key) => DATA.tasks.find((t) => t.key === key)?.title ?? "";
  const P = (status, secs, attempts = 1, cost) => (i) => [...[["Implement", "agent"], ["Checks", "checks"], ["Review", "agent"], ["Open PR", "github"], ["Wait for CI", "github"], ["Wait for review", "github"], ["Merge", "github"]][i], status, secs, attempts, cost];
  const done = (...rows) => K.nodesOf(rows.map((make, i) => make(i)));
  const VIEWER = "You can view this project, not change it: that needs write access to the repository on GitHub.";
  const PUBLIC = "This is a public view: it cannot be modified.";

  // the runs each state shows: #231 running, #228 at a gate, #226 across two repositories, #224 failed, #214 merged
  const RUNNING = { key: "#231", status: "running", state: "Running", time: "6m 02s", cost: "$0.42", nodes: done(P("running", 362, 1, "$0.42")), ago: "6 min ago" };
  const GATE = { key: "#228", status: "waiting", state: "Waiting", time: "38m 10s", cost: "$1.20", ago: "38 min ago" };
  const gateNodes = (label, executor = "gate") => K.nodesOf([P("passed", 1260, 1, "$0.81")(0), P("passed", 190)(1), [label, executor, "waiting", 760, 1]]);
  const CI = { key: "#226", status: "running", state: "Running", time: "52m 30s", cost: "$0.96", ago: "52 min ago", prs: [{ n: 418, state: "open", repo: "atlas" }, { n: 77, state: "open", repo: "atlas-web" }] };
  const MERGED = { key: "#214", status: "passed", state: "Succeeded", time: "38m 12s", cost: "$2.83", ago: "yesterday", ended: true, loops: [[1, 0, true]], classified: true };
  const allPassed = done(P("passed", 840, 2, "$1.60"), P("passed", 180, 2), P("passed", 240, 1, "$0.52"), P("passed", 12), P("passed", 540), P("passed", 300), P("passed", 8));

  const RUNS = {
    Queued: { key: "#233", status: "queued", state: "Queued", reason: "Waiting: a free runner in pool linux", time: "—", cost: "$0.00", nodes: K.nodesOf([]) },
    Running: RUNNING,
    "Resumed past its limit": { ...RUNNING, time: "1h 22m", cost: "$3.10", ago: "1 h ago", nodes: K.nodesOf([["Implement", "agent", "running", 4920, 2, "$3.10", "reached the 60 min limit, resumed (2 of 4)"]]) },
    "Stopped at its limit": { ...RUNNING, status: "failed", state: "Failed", time: "2h 00m", cost: "$4.02", ago: "2 h ago", ended: true, nodes: K.nodesOf([["Implement", "agent", "failed", 7200, 2, "$4.02", "the last 60 min changed nothing"]]) },
    "A checkpoint that warned": { ...RUNNING, time: "24m 10s", cost: "$0.81", ago: "24 min ago", nodes: K.nodesOf([["Implement", "agent", "passed", 1260, 1, "$0.81", undefined, "warning: the checkpoint of acme/atlas failed, the run goes on"], P("running", 190)(1)]) },
    "Waiting at a gate: a choice": { ...GATE, reason: "Waiting for you: Review the retry budget", nodes: gateNodes("Review") },
    "Waiting at a gate: an action": { ...GATE, reason: "Waiting for you: Add the signing key", nodes: gateNodes("Add the signing key") },
    "Waiting at a gate: a question": { ...GATE, reason: "Waiting for you: Implement asks a question", asked: [0, "waiting", "not_started", 760], nodes: K.nodesOf([["Implement", "agent", "waiting", 940, 1, "$0.88"]]) },
    "Waiting at a gate: checks out of fixes": { key: "#224", status: "waiting", state: "Waiting", reason: "Waiting for you: Checks out of fixes", time: "47m 05s", cost: "$1.94", ago: "47 min ago", loops: [[1, 0, true]], asked: [1, "waiting", "not_started", 420], nodes: K.nodesOf([P("passed", 610, 4, "$1.94")(0), P("failed", 150, 4)(1)]) },
    "Waiting for a deployment approval": { ...CI, status: "waiting", state: "Waiting", prs: [CI.prs[0]], reason: `Waiting for a deployment approval: production on <a href="#">https://github.com/acme/atlas/actions/runs/812</a>`, nodes: done(P("passed", 1140, 1, "$0.61"), P("passed", 200), P("passed", 300, 1, "$0.35"), P("passed", 14), P("passed", 640), P("waiting", 760)) },
    "Paused: usage reserve reached": { ...RUNNING, status: "paused", state: "Paused", reason: "Until Dec 24, 2026, 4:01 AM: Claude Code reached its usage limit on pool linux", time: "19m 20s", ago: "2 h ago", nodes: done(P("passed", 1160, 1, "$0.42")) },
    "Paused: runner disconnected": { ...RUNNING, status: "paused", state: "Paused", reason: "Runner build-01 is disconnected", nodes: done(P("paused", 362, 1, "$0.42")) },
    "Instruction queued": RUNNING,
    "Add instruction open": RUNNING,
    "Stop open": RUNNING,
    "Checks failed, fixing": { ...CI, alts: { "Fix CI": ["passed", 420, 1] }, nodes: done(P("passed", 1140, 1, "$0.61"), P("passed", 200), P("passed", 300, 1, "$0.35"), P("passed", 14), P("running", 640, 2)) },
    "Review asked for changes": { ...CI, prs: [CI.prs[0]], time: "2h 45m", ago: "3 h ago", alts: { "Reply to review": ["running", 200, 1] }, nodes: done(P("passed", 1140, 1, "$0.61"), P("passed", 200), P("passed", 300, 1, "$0.35"), P("passed", 14), P("passed", 640), P("not_approved", 7440)) },
    Failed: { key: "#224", status: "failed", state: "Failed", time: "51m 20s", cost: "$2.08", ago: "2 h ago", ended: true, nodes: done(P("passed", 1500, 1, "$1.31"), P("passed", 160), P("failed", 1220, 1, "$0.77")) },
    Stopped: { key: "#236", status: "queued", state: "Stopped", time: "11m 40s", cost: "$0.31", ago: "3 days ago", ended: true, nodes: K.nodesOf([P("stopped", 700, 1, "$0.31")(0), ...["Checks", "Review", "Open PR", "Wait for CI", "Wait for review", "Merge"].map((label, i) => [label, ["checks", "agent", "github", "github", "github", "github"][i], "skipped", null])]) },
    "On a provider, several models": { ...MERGED, pi: true, prs: [{ n: 412, state: "merged", repo: "atlas" }], merged: "Auto merged", nodes: allPassed },
    "Succeeded with a merged PR": { ...MERGED, prs: [{ n: 412, state: "merged", repo: "atlas" }], merged: "Auto merged", nodes: allPassed },
    "Pointing at a step": { ...MERGED, prs: [{ n: 412, state: "merged", repo: "atlas" }], merged: "Auto merged", nodes: allPassed },
    "Several PRs": { ...CI, status: "passed", state: "Succeeded", time: "3h 12m", cost: "$2.41", ago: "today", ended: true, merged: "Human review", prs: [{ n: 418, state: "merged", repo: "atlas" }, { n: 77, state: "merged", repo: "atlas-web" }], nodes: allPassed },
    "Dry run": { ...MERGED, above: `<span class="row" style="gap:8px">${mono("fact:atlas/bench-3")}${tag("dry run", true)}</span>`, extra: muted("A change ready to open as a PR"), nodes: K.nodesOf([P("passed", 840, 2, "$1.60")(0), P("passed", 180, 2)(1), P("passed", 240, 1, "$0.52")(2), ["Open PR", "github", "skipped", null], ["Wait for CI", "github", "skipped", null], ["Wait for review", "github", "skipped", null], ["Merge", "github", "skipped", null]]) },
    "Read viewer": RUNNING,
    "Public visitor": RUNNING,
  };
  const STATES = [...Object.keys(RUNS), "Loading", "Error", "Not found"];
  const runOf = (state) => ({ title: T(RUNS[state].key), ...RUNS[state] });
  const offFor = (state) => ({ "Read viewer": VIEWER, "Public visitor": PUBLIC })[state];

  const GATES = {
    "Waiting for a deployment approval": { lead: "Needs you.", icon: "needsHuman", reason: "The approved pull request waits for a deployment approval.", buttons: [["Approve production", "external", "default"]], chat: false },
    "Waiting at a gate: a choice": { lead: "Needs you.", icon: "gate", reason: "Review asks for a decision.", asked: "The retry budget: 5 attempts over 24 hours, then the delivery is dropped and logged. Approve to open the PR.", label: "Note (optional)", placeholder: "Why, or what the run should know", buttons: [["Approve", "approve", "default"], ["Decline", "decline", "secondary"]] },
    "Waiting at a gate: an action": { lead: "Needs human action.", icon: "needsHuman", reason: "Do this, then choose Done.", asked: "Add WEBHOOK_SIGNING_KEY to the repository's secrets on GitHub (Settings, Secrets and variables, Actions).", label: "Instructions (optional)", placeholder: "What you did or found, and what the agent should do next.", buttons: [["Done", "done", "default"], ["Stop", "stop", "destructive"]] },
    "Waiting at a gate: a question": { lead: "Needs instruction.", icon: "question", reason: "The agent has a question.", asked: "A receiver answers 410 Gone. Should the delivery retry like any other failure, or be dropped at once?", label: "Your answer", placeholder: "Your answer", buttons: [["Answer", "send", "default"], ["Stop", "stop", "destructive"]] },
    "Waiting at a gate: checks out of fixes": { lead: "Needs instruction.", icon: "question", reason: "The checks still fail: try again, or stop the run.", asked: "Checks failed after 3 fix sessions: tests/e2e/test_login.py::test_remember_me times out waiting for the session cookie.", label: "Instructions (optional)", placeholder: "What the next fix session should know.", buttons: [["Try again", "retry", "default"], ["Stop", "stop", "destructive"]] },
  };

  // ---- what the header's actions open under it (run-actions.tsx) ----
  const instructionForm = () =>
    `<form class="fx-ractform" aria-label="Add instruction">${field("", { label: "Your instruction for the agent", help: "The agent step running now gets it as soon as it can, without losing its work. With none running, the next step gets it." }).replace(/<input[^>]*>/, textarea("", { rows: 3, value: "Keep the form's field names as the API has them: no camelCase." }))}<div class="row" style="gap:8px">${btn("Send instruction", { variant: "default", size: "sm", icon: "instruct" })}${btn("Cancel", { size: "sm" })}</div></form>`;
  const stopForm = () =>
    `<form class="fx-ractform" aria-label="Stop run"><div class="stack" style="gap:4px"><span class="fx-label">Reason</span>${textarea("", { rows: 3, value: "The API's settings routes change in #229 first." })}<span class="fx-help">The next run reads it in the handoff note.</span></div>${checkbox("Terminate at once, only when no worker runs this run's version. No handoff note is written and the workspace stays")}<div class="row" style="gap:8px">${btn("Stop run", { variant: "destructive", size: "sm", icon: "stop" })}${btn("Cancel", { size: "sm" })}</div></form>`;
  const queued = () =>
    `<section aria-label="Queued instructions" class="stack" style="gap:4px"><h3 style="font-size:16px;line-height:24px">Queued for the next agent step</h3><ul class="stack" style="gap:8px;list-style:none;margin:0;padding:0"><li class="fx-instr queued"><span class="meta"><b>ada</b><span>2 minutes ago</span></span><div class="text">Keep the form's field names as the API has them: no camelCase.</div></li><li class="fx-instr queued"><span class="meta"><b>grace</b><span>just now</span></span><div class="text">The save button stays disabled until a field changed:
  web/src/components/settings/settings-form.tsx, useDirty() already exists in web/src/lib/use-dirty.ts and returns a boolean.</div></li></ul></section>`;
  const below = (state) => ({ "Add instruction open": instructionForm(), "Stop open": stopForm() })[state] ?? "";

  // ---- the sections under the graph ----
  /** The classifier's script, which calls a model without a harness, among a classified run's steps once CI passed. */
  const CLASSIFIER = ["Classify (Jev)", "script", "passed", 3, 1, "&lt;$0.01"];
  const withClassifier = (run, nodes) => (run.classified ? nodes.toSpliced(5, 0, CLASSIFIER) : nodes);
  /** The steps that ran a model: the agents' sessions, and the classifier's script. */
  const sessions = (run) => K.stepsOf(withClassifier(run, K.ranNodes(run))).filter((s) => s.executor === "agent" || s.executor === "script");
  /** What ran each session: Claude Code, or on a run of Pi (`pi`) a model on a provider, then several on its router. */
  const ranOn = (run, i, s) => {
    if (s.executor === "script") return ["subquadratic/subq-snap-1.3", ""];
    if (!run.pi) return ["claude-code / claude-opus-5-5", "asked for opus"];
    return ["pi / openrouter · z-ai/glm-5.4", i === 0 ? "" : "and 2 other models · asked for openrouter/auto-code"];
  };
  const usage = (run) => {
    const ran = (s, i) => ranOn(run, i, s).map((said, at) => (at === 1 && said ? `<div class="cap">${said}</div>` : said)).join("");
    const rows = sessions(run).map((s, i) => [s.label, s.attempt, ran(s, i), mono(K.dur(s.seconds)), ...(s.executor === "script" ? ["—", "—", "9.4K", "—", "—", "—"] : [14 * s.attempt + 17, "118K", "2.1K", "1.4M", "96K", "21K"]).map(mono), mono(s.cost)]);
    if (rows.length === 0) return sectionHead("Usage") + empty("clock", "No usage yet", "", "small");
    const cols = ["Stage", ["Attempt", "num"], "Harness and model", ["Duration", "num"], ["Turns", "num"], ["Peak context", "num"], ["Uncached input", "num"], ["Cache read", "num"], ["Cache write", "num"], ["Output", "num"], ["Cost", "num"]];
    return `<div class="stack">${sectionHead("Usage")}${table(cols, rows, { foot: ["Total", "", "", mono(run.time), "", mono("118K"), "", "", "", "", mono(run.cost)] })}</div>`;
  };
  /** The narrow layout's usage (usage-list.tsx): an item per session, the first one opened on its tokens; the total last. */
  const usageCard = (run) => {
    const rows = sessions(run);
    if (rows.length === 0) return fold("Usage", "none yet", empty("clock", "No usage yet", "", "small"));
    const columns = (...values) => `<dl class="fx-drows">${["Uncached input", "Cache read", "Cache write", "Output"].map((k, i) => [k, values[i]]).map(([k, v]) => `<div><dt>${k}</dt><dd>${mono(v)}</dd></div>`).join("")}</dl>`;
    const tokens = columns("2.1K", "1.4M", "96K", "21K");
    const item = (name, ran, turns, cost, time, open, used = tokens) => `<li><details${open ? " open" : ""}><summary><span class="x"><b>${name}</b><span class="sub">${ran ? `<span>${ran}</span>` : ""}${turns ? `<span>${turns} turns</span><span>peak 118K</span>` : ""}</span></span><span class="end"><b>${cost}</b>${time}</span>${icon("more")}</summary>${used}</details></li>`;
    const turnsOf = (s) => (s.executor === "script" ? 0 : 14 * s.attempt + 17);
    const items = rows.map((s, i) => item(s.attempt > 1 ? `${s.label}, attempt ${s.attempt}` : s.label, ranOn(run, i, s).filter(Boolean).join(" · "), turnsOf(s), s.cost, K.dur(s.seconds), i === 0, turnsOf(s) ? tokens : columns("9.4K", "—", "—", "—")));
    const total = item("Total", "", rows.reduce((sum, s) => sum + turnsOf(s), 0), run.cost, run.time);
    return fold("Usage", `${rows.length} ${rows.length === 1 ? "session" : "sessions"}, ${run.cost}`, `<ul class="fx-ulist">${items.join("")}${total}</ul>`);
  };

  // ---- what only some runs have: scores (scores.tsx) and the task's earlier runs (run-history.tsx) ----
  const SCORES = { "Succeeded with a merged PR": [["Code quality", "0.86", "Small, well tested; one name repeats its module's."], ["Diff size", "30", ""]] };
  const scorer = (name) => name.toLowerCase().replace(" ", "_"); // the scorer keeps its name in .fact/scorers/
  const PREVIOUS = { Failed: [["failed", "Failed", "yesterday", "44m 02s", "$1.72"]], "Succeeded with a merged PR": [["failed", "Failed", "2 days ago", "31m 40s", "$1.12"], ["queued", "Stopped", "3 days ago", "6m 05s", "$0.18"]] };
  const scores = (state) => {
    const rows = SCORES[state];
    if (!rows) return "";
    return `<div class="stack">${sectionHead("Scores")}${table(["Name", ["Value", "num"], "Scorer", "Scoring run"], rows.map(([name, value]) => [name, mono(value), `${scorer(name)} @ 4c1d9e2`, mono("run_01JF3S7C")]))}</div>`;
  };
  const scoresCard = (state) => {
    const rows = SCORES[state];
    const row = ([name, value, note]) => `<li><span class="x"><b>${name}</b>${note ? `<br>${note}` : ""}<br><span class="cap">${scorer(name)} @ 4c1d9e2</span></span>${mono(value)}</li>`;
    return rows ? fold("Scores", rows.length, `<ul class="fx-foldrows">${rows.map(row).join("")}</ul>`) : "";
  };
  const previous = (state) => {
    const rows = PREVIOUS[state];
    if (!rows) return "";
    return `<div class="stack">${sectionHead("Previous runs")}${table(["Status", "When", ["Duration", "num"], ["Cost", "num"]], rows.map(([status, word, age, time, cost]) => ({ cells: [chip(status, word), age, mono(time), mono(cost)], to: ["run", "Failed"] })))}</div>`;
  };
  const previousCard = (state) => {
    const rows = PREVIOUS[state];
    const row = ([status, word, , time, cost], i) => `<li${go("run", "Failed")}>${dot(status)}<span class="x">Run ${rows.length - i}, ${word.toLowerCase()}</span>${muted(`${time}, ${cost}`)}</li>`;
    return rows ? fold("Previous runs", rows.length, `<ul class="fx-foldrows">${rows.map(row).join("")}</ul>`) : "";
  };
  const details = (run, state) => {
    const item = (term, value) => `<div><dt>${term}</dt><dd>${value}</dd></div>`;
    const id = `<span class="row" style="gap:4px"><code>${DATA.runs.find((r) => r.task === run.key)?.id ?? "run_01JF3R1A"}</code>${btn("", { variant: "ghost", size: "icon-xs", icon: "copy", aria: "Copy run id" })}</span>${offFor(state) ? "" : `<a href="#" class="cap" style="display:flex;gap:4px;align-items:center">Open in Temporal ${icon("external")}</a>`}`;
    const ended = run.ended ? run.ago : "—";
    return `<dl class="fx-rsum" aria-label="Run summary">${item("Started by", run.key === "#231" ? "ada · run now" : "scheduler · ready")}${item("Workflow and build", `standard<small>atlas-7f3c2e1 · fact 0.28.3</small>`)}${item("Started", run.ago ?? "Not yet")}${item("Ended", ended)}${item("Total machine time", `${mono(run.time)}<small>waiting for you ${run.status === "waiting" ? "12m 40s" : "0s"}</small>`)}${item("Run id", id)}</dl>`;
  };
  const HANDOFF = {
    Failed: "Review stopped at its turn limit before it answered: it read the whole e2e suite to judge the login fix. The fix itself passed the checks; a new run can review it with the diff alone.",
    "Stopped at its limit": "Implement was stopped at its 60 min limit after a stretch that changed nothing: the dev server never answered, and it kept waiting for it. Its first hour's work is on the branch.",
    "Several PRs": "Insights shows merged PRs per day: the API counts them in atlas, the chart is in atlas-web. Both PRs merged after grace's review; atlas#418 had to merge first, as atlas-web reads its new route.",
    Stopped: "Stopped by ada: the CSV format is not settled yet. Implement had read the importer and written the parser's skeleton; nothing was pushed.",
  };
  /** The handoff note, open, then the folded assumptions; on a phone the note is a card like those under it. */
  const handoff = (state, narrow = false) => {
    const run = RUNS[state];
    if (!run.ended || !run.nodes.some((n) => n[2] !== "not_started")) return "";
    const text = HANDOFF[state] ?? "Flaky checks now run a second time, once. The list of flaky tests is read from checks.yaml; a test fails the step only when both attempts fail.";
    const note = narrow ? fold("Handoff note", "", `<p>${text}</p>`, true) : `<div class="stack">${sectionHead("Handoff note")}${card(`<p class="fx-prose" style="max-width:72ch">${text}</p>`)}</div>`;
    return `${note}<details class="fx-disc"><summary>Assumptions <b>2</b></summary><div class="body">The retry applies to tests only, never to lint. A test marked flaky in a PR's own change counts as flaky.</div></details>`;
  };
  const runAgain = (state) => (state === "Failed" ? `<div class="row">${btn("Run now", { variant: "default", icon: "start" })}</div>` : "");
  const banner = (state) =>
    ({
      "Public visitor": `<div class="fx-callout" role="status" style="border-radius:0;border-width:0 0 1px">${icon("makePublic")}<span><b>Public view, read only.</b> Sign in to interact.</span><a href="#"${go("login")} style="margin-left:auto">Sign in</a></div>`,
      "Read viewer": `<div class="fx-callout" role="status" style="border-radius:0;border-width:0 0 1px">${icon("info")}<span><b>Read only.</b> You can view this project. Your access comes from GitHub: write access to the repository lets you act here.</span></div>`,
    })[state] ?? "";

  function main(state) {
    const run = runOf(state);
    const off = offFor(state);
    const needs = GATES[state] ? K.needsCard(GATES[state], off) : "";
    const dry = state === "Dry run" ? callout("neutral", "info", "A dry run: it pushes nothing, opens no PR and asks no one. Its change is kept for the scorers.") : "";
    const steps = `<div class="stack">${sectionHead("Steps")}${K.stepsTable(withClassifier(run, K.ranNodes(run)), { ago: run.ago })}</div>`;
    return K.header(run, { off, below: below(state) }) + dry + needs + runAgain(state) + (state === "Instruction queued" ? queued() : "") + K.graph(run, { to: ["run-step"], pointed: state === "Pointing at a step" ? 5 : undefined }) + steps + handoff(state) + usage(run) + scores(state) + details(run, state) + previous(state);
  }
  const notFound = () => page(pageHead("Not found") + empty("signpost", "There is no page here", "Wrong turn?", "page"), "narrow");
  function desktop(state) {
    if (state === "Loading") return loading("Loading the run…", { page: true });
    if (state === "Error") return page(errorBox("Could not load the run: the API did not answer."));
    if (state === "Not found") return notFound();
    return banner(state) + page(main(state));
  }

  // ---- the narrow layout: the header, Steps | Graph, the steps list, the folded cards ----
  function phoneHead(run, state) {
    const off = offFor(state);
    const active = !run.ended && run.status !== "passed" && run.status !== "failed";
    const others = active || run.key?.startsWith("#") ? btn("", { size: "icon", icon: "actions", aria: "More actions" }) : ""; // Add to benchmarks, Stop
    const acts = others ? `<div class="row" style="gap:8px">${active ? btn("Add instruction", { icon: "instruct", disabled: Boolean(off) }) : ""}${others}</div>` : "";
    const facts = `<div class="row" style="gap:6px 16px">${chip(run.status, run.state)}${K.fig("time", "Duration", run.time)}${K.fig("cost", "Total cost", run.cost)}</div>`;
    return `${run.above ?? `<span>${taskRef(run.key)}</span>`}<h2 style="font-size:24px;line-height:32px">${run.title}</h2>${acts}${facts}${run.reason ? callout(run.status === "paused" ? "neutral" : "attention", run.status === "paused" ? "held" : "info", run.reason) : ""}${K.prList(run)}${below(state)}`;
  }
  function phone(state) {
    if (state === "Loading") return loading("Loading the run…");
    if (state === "Error") return errorBox("Could not load the run: the API did not answer.");
    if (state === "Not found") return empty("signpost", "There is no page here", "Wrong turn?", "section");
    const run = runOf(state);
    const needs = GATES[state] ? K.needsCard(GATES[state], offFor(state)) : "";
    const graph = ["Pointing at a step", "Several PRs", "Resumed past its limit", "Stopped at its limit", "A checkpoint that warned"].includes(state);
    const body = graph ? K.vgraph(run.nodes, ["run-step"]) : K.stepsList(withClassifier(run, K.ranNodes(run)));
    const tail = handoff(state, true) + usageCard(run) + scoresCard(state) + previousCard(state) + fold("Details", "standard", details(run, state));
    return banner(state) + phoneHead(run, state) + needs + runAgain(state) + (state === "Instruction queued" ? queued() : "") + K.switcher(graph ? "Graph" : "Steps") + body + tail;
  }
  const narrow = () => ({ back: true, title: "Runs", line: DATA.project });

  screen({
    id: "run",
    area: "Runs",
    name: "Run",
    tab: "Runs",
    note: "One run: what it is for and what it produced, why it waits, then its graph and steps. Stop and Add instruction sit at the header's right while it goes.",
    states: STATES,
    desktop,
    phone,
    narrow,
  });
})();
