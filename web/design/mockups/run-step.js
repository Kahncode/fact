// A step opened from its node or its row (web/src/components/run/step-panel.tsx, components/output/): beside the run's
// page from 1280 px, its own page in the narrow layout. Its tabs go from what the step received to what it gave.
(() => {
  const K = RUNS_KIT;
  addIcons({ chevronUp: '<path d="m18 15-6-6-6 6"/>' });
  const AGENT_TABS = ["Prompt", "Inputs", "Instructions", "Transcript", "Log", "Files edited", "Answer"];
  const n = (label, executor, status, secs, attempts = 1, cost) => [label, executor, status, secs, attempts, cost];
  const MERGED = { key: "#214", status: "passed", state: "Succeeded", time: "38m 12s", cost: "$2.83", ago: "yesterday", ended: true, prs: [{ n: 412, state: "merged", repo: "atlas" }], merged: "Auto merged", back: "Succeeded with a merged PR", nodes: K.nodesOf([n("Implement", "agent", "passed", 840, 2, "$1.60"), n("Checks", "checks", "passed", 180, 2), n("Review", "agent", "passed", 240, 1, "$0.52"), n("Open PR", "github", "passed", 12), n("Wait for CI", "github", "passed", 540), n("Wait for review", "github", "passed", 300), n("Merge", "github", "passed", 8)]) };
  const RUNNING = { key: "#231", status: "running", state: "Running", time: "6m 02s", cost: "$0.42", ago: "6 min ago", back: "Running", nodes: K.nodesOf([n("Implement", "agent", "running", 362, 1, "$0.42")]) };
  const FAILED = { key: "#224", status: "failed", state: "Failed", time: "51m 20s", cost: "$2.08", ago: "2 h ago", ended: true, back: "Failed", nodes: K.nodesOf([n("Implement", "agent", "passed", 1500, 1, "$1.31"), n("Checks", "checks", "passed", 160), n("Review", "agent", "failed", 1220, 1, "$0.77")]) };
  const GATE = { key: "#228", status: "waiting", state: "Waiting", reason: "Waiting for you: Review the retry budget", time: "38m 10s", cost: "$1.20", ago: "38 min ago", back: "Waiting at a gate: a choice", nodes: K.nodesOf([n("Implement", "agent", "passed", 1260, 1, "$0.81"), n("Checks", "checks", "passed", 190), n("Review", "gate", "waiting", 760)]) };
  const title = (key) => DATA.tasks.find((t) => t.key === key)?.title ?? "";

  // the step of each state: its run, its node, its panel's details and tab
  const IMPLEMENT = { run: MERGED, node: 0, row: 0, title: "Implement", attempts: ["Attempt 1", "Attempt 2"], attempt: "Attempt 1", details: { status: "passed", state: "Passed", time: "11m 12s", cost: "$1.60" }, tabs: AGENT_TABS };
  const STEPS = {
    Transcript: { ...IMPLEMENT, tab: "Transcript" },
    "Transcript: an opened failed call": { ...IMPLEMENT, tab: "Transcript" },
    "Transcript: notices": { ...IMPLEMENT, tab: "Transcript" },
    Prompt: { ...IMPLEMENT, tab: "Prompt" },
    Inputs: { ...IMPLEMENT, tab: "Inputs" },
    Instructions: { ...IMPLEMENT, tab: "Instructions" },
    Log: { ...IMPLEMENT, tab: "Log" },
    Answer: { ...IMPLEMENT, tab: "Answer" },
    "Files edited": { ...IMPLEMENT, tab: "Files edited" },
    "Tasks it filed": { ...IMPLEMENT, tabs: [...AGENT_TABS.slice(0, -1), "Tasks", "Answer"], tab: "Tasks" },
    "Tabs sheet": { ...IMPLEMENT, tab: "Transcript" },
    "Attempts sheet": { ...IMPLEMENT, tab: "Transcript" },
    "A running agent step": { run: RUNNING, node: 0, row: 0, title: "Implement", attempts: ["Attempt 1"], attempt: "Attempt 1", details: { status: "running", state: "Running", time: "6m 02s", cost: "$0.42", ended: "—" }, tabs: ["Prompt", "Inputs", "Transcript", "Log"], tab: "Transcript" },
    "Log following live": { run: RUNNING, node: 0, row: 0, title: "Implement", attempts: ["Attempt 1"], attempt: "Attempt 1", details: { status: "running", state: "Running", time: "6m 02s", cost: "$0.42", ended: "—" }, tabs: ["Prompt", "Inputs", "Transcript", "Log"], tab: "Log" },
    "A failed step": { run: FAILED, node: 2, row: 2, title: "Review", attempts: ["Attempt 1"], attempt: "Attempt 1", details: { status: "failed", state: "Failed", time: "20m 20s", cost: "$0.77" }, tabs: ["Prompt", "Inputs", "Transcript", "Log", "Answer"], tab: "Transcript" },
    "Its checkpoint": { ...IMPLEMENT, attempts: ["Attempt 1", "Checkpoint 1", "Attempt 2"], attempt: "Checkpoint 1", details: { status: "failed", state: "Failed", time: "4s", executor: "shell", harness: false }, tabs: ["Log"], tab: "Log" },
    "Files deleted": { ...IMPLEMENT, run: { ...MERGED, ago: "Nov 20" }, tabs: ["Inputs", "Instructions", "Transcript", "Answer"], tab: "Transcript", gone: true },
    "A model on a provider": { ...IMPLEMENT, details: { ...IMPLEMENT.details, provider: true, open: true }, tab: "Answer" },
    "Several models answered": { ...IMPLEMENT, details: { ...IMPLEMENT.details, models: true, open: true }, tab: "Answer" },
    "A script that called a model": { run: MERGED, title: "Ask the classifier", attempts: ["Attempt 1"], attempt: "Attempt 1", details: { status: "passed", state: "Passed", time: "3s", executor: "shell", script: true, cost: "&lt;$0.01", open: true }, tabs: ["Inputs", "Log"], tab: "Log" },
    "A gate waiting": { run: GATE, node: 2, row: 2, title: "Review", attempts: ["Attempt 1"], attempt: "Attempt 1", details: { status: "waiting", state: "Waiting", time: "12m 40s", executor: "gate", harness: false, wait: "12m 40s", ended: "—", open: true } },
  };

  // ---- each tab's content ----
  const R = K.row, X = K.text;
  const call = (label, more = {}) => ({ label, ...more });
  const FAILED_CALL = call("Bash: uv run pytest api/tests/test_checks.py", { failed: true, open: true, input: "uv run pytest api/tests/test_checks.py -q", result: "FAILED api/tests/test_checks.py::test_flaky_runs_once - assert 2 == 1\n1 failed, 11 passed in 3.1s" });
  const ANSWER = K.answer({ fields: [["summary", "Flaky checks now run a second time, once. The step fails only when both attempts fail."], ["pr_title", "Retry a flaky check once"], ["follow_ups", "Drop the unused retry helper (#243)"]], usage: "$1.60 · 412K tokens in · 21K out · 31 turns · 11m 12s" });
  const ROWS = () => [
    R(1, X("I'll read how checks run and where their result is read.")),
    R(2, K.work("Worked 41s · read 6 files")),
    R(3, X("The retry belongs where the result is read, so a check that fails twice still fails the step.")),
    R(4, K.work("Worked 3m 05s · ran 22 commands · edited 1 file", { failed: 3 })),
    R(5, X("The failing test expected a single attempt. I updated it, as the behaviour changed on purpose.")),
    R(6, K.sub("review", "Check the config names against the glossary", "passed", "done", "38s")),
    R(7, K.work("Worked 1m 02s · edited 3 files")),
    R(8, X("Done. Flaky checks run a second time, once.")),
    R(9, ANSWER),
  ];
  const opened = () => {
    const calls = [call("Read: src/checks/run.py"), call("Edit: src/checks/run.py", { note: "+18 −4" }), { ...FAILED_CALL, hl: true }, call("Bash: uv run ruff check", { failed: true }), call("Bash: uv run pytest api/tests -q", { failed: true }), call("Bash: uv run pytest api/tests -q")];
    const rows = ROWS();
    rows[3] = R(4, K.work("Worked 3m 05s · ran 22 commands · edited 1 file", { failed: 3, calls }).replace(/pytest/g, "<mark>pytest</mark>"));
    return K.transcript({ query: "pytest", pos: "2 of 7", errors: 3 }, rows.slice(2, 6));
  };
  const notices = () =>
    K.transcript({ errors: 1 }, [
      R(12, X("Now the end-to-end suite, in the background while I read the docs.")),
      R(13, K.work("Worked 12s · ran 1 command", { calls: [call("Bash: pnpm e2e", { note: "background, running" })] })),
      R(undefined, K.notice("background_task", "Background task started: pnpm e2e (task 4)")),
      R(undefined, K.notice("compaction", "Context compacted · 182K → 41K tokens")),
      R(undefined, K.notice("rate_limit", "Rate limited · retrying in 30 s (attempt 2 of 10)", "warning")),
      R(undefined, K.notice("api_retry", "API error 529 · retrying (attempt 1 of 10)", "warning")),
      R(undefined, K.notice("rate_limit", "Usage limit reached (five-hour) · resets 15:00 UTC", "error")),
      R(undefined, K.notice("unknown", "system/vcs_state_changed")),
      R(14, X("The suite passed: 48 tests in 3m 40s.")),
    ]);
  const running = () =>
    K.transcript({ live: true }, [
      R(1, X("I'll read the settings form and the routes it calls.")),
      R(2, K.work("Worked 1m 12s · read 9 files")),
      R(3, X("The form posts to /api/v1/projects/{name}/settings, which takes the whole object. I'll send it whole.")),
      R(4, K.work("Worked 2m 40s · ran 4 commands · edited 2 files")),
      R(5, X("Now the form's submit handler.")),
      R(6, K.work("Working · edited 1 file", { calls: [call("Read: web/src/api/settings.ts"), call("Edit: web/src/components/settings/settings-form.tsx", { note: "running" })] })),
    ], "6 new");
  const failedStep = () =>
    K.transcript({ errors: 2 }, [
      R(21, X("I'll read the end-to-end suite to judge the login fix.")),
      R(22, K.work("Worked 14m 30s · read 48 files · ran 6 commands", { failed: 1 })),
      R(23, K.sub("explore", "Find every test that sets the session cookie", "failed", "failed", "4m 12s", 1)),
      R(24, K.endFail("error_max_turns")),
      R(25, K.answer({ outcome: "error_max_turns", bad: true, fields: [["result", "Reached the turn limit (60) before answering."]], usage: "$0.77 · 1.2M tokens in · 18K out · 60 turns · 20m 20s" })),
    ]);
  const pre = (t) => `<div class="fx-surface compact" style="flex:1;overflow:auto"><pre class="fx-pre">${esc(t)}</pre></div>`;
  const PROMPT = "You implement one task of this repository.\n\n<task key=\"#214\">\nRetry flaky checks once\n\nA check marked flaky that fails runs again, once. The step fails only when both attempts fail.\n</task>\n\n<!-- acceptance criteria -->\n- A flaky test that fails once passes the step.\n- A flaky test that fails twice fails it.\n\nRead AGENTS.md first. Run the tests of what you change.";
  const inputs = () => `<div class="fx-surface compact stack" style="flex:1">${`<span style="align-self:flex-end">${seg(["Fields", "JSON"], "Fields")}</span>`}${K.fieldList([["harness", "claude_code"], ["model", "opus"], ["task", mono("#214")], ["base", mono("main @ 4f1c2aa")], ["max_turns", mono("60")], ["paths", mono('["src/**", "tests/**", "checks.yaml"]')]])}</div>`;
  const instructions = () =>
    `<div class="fx-surface compact" style="flex:1"><ul class="stack" aria-label="Instructions received" style="gap:8px;list-style:none;margin:0;padding:0"><li class="fx-instr"><span class="meta"><b>grace</b><span>yesterday</span><span>· Instructions for the next run</span><span>· In its context at the start</span></span><div class="text">Keep the config name short: retry_flaky.</div></li><li class="fx-instr"><span class="meta"><b>ada</b><span>yesterday</span><span>· Add instruction</span><span>· Sent while it ran</span></span><div class="text">The flaky test still fails on main:
  File "/workspace/atlas/src/atlas/checks/runners/pytest/very/deep/module/path/flaky_retry_runner.py", line 128, in run_flaky_check_with_retry</div></li></ul></div>`;
  const diff = (path, delta, open) =>
    `<div class="fx-surface fx-diffcard"><div class="fh">${open ? "▾" : "▸"} ${path}<span style="margin-left:auto"><span style="color:var(--status-passed)">+${delta[0]}</span> <span style="color:var(--status-failed)">−${delta[1]}</span></span></div>${open ? `<div class="fx-diff"><div class="hunk">@@ -40,6 +40,10 @@ def run(check):</div><div>     result = execute(check)</div><div class="del">-    return result</div><div class="add">+    if result.failed and check.flaky:</div><div class="add">+        result = execute(check, attempt=2)</div><div class="add">+    return result</div></div>` : ""}</div>`;
  const files = () => `<div class="stack" style="gap:8px;flex:1">${diff("src/checks/run.py", [18, 4], true)}${diff("tests/test_retry.py", [9, 2])}${diff("checks.yaml", [3, 0])}</div>`;

  const answered = `<div style="flex:1;overflow:auto">${ANSWER}</div>`;
  const BODY = {
    Transcript: () => K.transcript({}, ROWS()),
    "Transcript: an opened failed call": opened,
    "Transcript: notices": notices,
    Prompt: () => pre(PROMPT),
    Inputs: inputs,
    Instructions: instructions,
    Log: () => K.logView({ label: "Latest", lines: K.LONG }),
    Answer: () => answered,
    "Files edited": files,
    "Tasks it filed": K.filed,
    "Tabs sheet": () => K.transcript({}, ROWS()),
    "Attempts sheet": () => K.transcript({}, ROWS()),
    "A running agent step": running,
    "Log following live": () => K.logView({ live: true, label: "6 new", lines: K.LOG.slice(0, 7), first: 1 }),
    "A failed step": failedStep,
    "Its checkpoint": () => K.logView({ label: "Latest", lines: K.LOG.slice(0, 3) }),
    "Files deleted": () => empty("folder", "Files deleted", "fact deletes a run's logs and transcripts 30 days after it ends."),
    "A model on a provider": () => answered,
    "Several models answered": () => answered,
    "A script that called a model": () => K.logView({ lines: ["$ python3 -I -c …"] }),
    "A gate waiting": () => "",
  };
  const GATE_CARD = { lead: "Needs you.", icon: "gate", reason: "Review asks for a decision.", asked: "The retry budget: 5 attempts over 24 hours, then the delivery is dropped and logged. Approve to open the PR.", label: "Note (optional)", placeholder: "Why, or what the run should know", buttons: [["Approve", "approve", "default"], ["Decline", "decline", "secondary"]] };

  // what stands above the output: the gate's card, or what the checkpoint warned of (step-details.tsx)
  const above = (state) => ({ "A gate waiting": () => K.needsCard(GATE_CARD), "Its checkpoint": () => callout("attention", "error", "<b>A step after it warned</b><br>warning: the checkpoint of acme/atlas failed, the run goes on: the remote closed the connection") })[state]?.() ?? "";

  function desktop(state) {
    const s = STEPS[state];
    const run = { title: title(s.run.key), ...s.run };
    const left = page(K.header(run) + K.graph({ ...run, loops: run.key === "#214" ? [[1, 0, true]] : [] }, { cols: 2, selected: s.node, to: ["run-step"] }) + `<div class="stack">${sectionHead("Steps")}${K.stepsTable(run.nodes, { selected: s.row, ago: run.ago })}</div>`);
    const before = above(state);
    const panel = K.stepPanel({ ...s, back: run.back, before, body: BODY[state]() });
    return `<div class="fx-rsplit"><div class="left">${left}</div>${panel}</div>`;
  }

  // ---- the narrow layout: the step as its own page, its tabs one button opening a sheet, its details
  // under its state, time and cost, the error stepper docked under the thumb ----
  const TAB_ICON = { Prompt: "instruct", Inputs: "queue", Instructions: "user", Transcript: "agent", Log: "script", "Files edited": "edit", Tasks: "tasks", Answer: "done" };
  const SHEETS = {
    "Tabs sheet": { label: "Output", rows: (s) => s.tabs.map((tab) => ({ row: [TAB_ICON[tab], tab, { Instructions: 2, "Files edited": 3 }[tab]], current: tab === s.tab })) },
    "Attempts sheet": { label: "Attempts", rows: (s) => s.attempts.map((attempt) => ({ row: ["runs", attempt, attempt === s.attempt ? "Passed, 11m 12s" : "Passed, 14m 00s"], current: attempt === s.attempt })) },
  };
  function phone(state) {
    const s = STEPS[state];
    const d = s.details;
    const own = s.attempts.filter((name) => name.startsWith("Attempt")).length;
    const attempt = s.attempt.startsWith("Attempt") ? `${s.attempt} of ${own}` : s.attempt;
    const status = `<div class="row" style="gap:6px 14px;min-height:44px"><span class="row" style="gap:8px"${s.tabs ? ' role="button" aria-expanded="false"' : ""}>${dot(d.status)}${d.state}<span class="fx-mono-muted">${d.time}${d.cost ? ` · ${d.cost}` : ""}</span>${s.tabs ? icon("more") : ""}</span><span class="cap row" style="gap:4px;margin-left:auto">${attempt}${s.attempts.length > 1 ? icon("picker") : ""}</span></div>`;
    const tabs = s.tabs ? `<div class="row" style="gap:8px">${btn(s.tab, { icon: TAB_ICON[s.tab], after: "picker", size: "lg" })}<span style="flex:1"></span>${s.gone ? "" : btn("", { size: "icon", icon: "search", aria: "Search" }) + btn("", { size: "icon", icon: "actions", aria: "More" })}</div>` : "";
    const errors = (BODY[state]().match(/(\d+) errors?</) ?? [])[1];
    const dock = errors ? `<div class="dock"><span class="bad">${errors} ${errors === "1" ? "error" : "errors"}</span><span class="sp"></span>${btn("", { size: "icon", icon: "chevronUp", aria: "Previous error" })}${btn("", { size: "icon", icon: "navGroup", aria: "Next error" })}</div>` : "";
    const before = above(state);
    // the bar's errors are docked and its search and download are beside the tabs: only an open search keeps a row
    const body = BODY[state]().replace(/<span class="fx-errors"[\s\S]*?<\/span><\/span>/, "").replace(/<div class="fx-otbar">[\s\S]*?<\/div>(?=<div class="fx-(trans|ofill))/, (bar) => (bar.includes("fx-tpos") ? bar.replace(/<button[\s\S]*?<\/button>/, "") : ""));
    const open = SHEETS[state] ? sheet(SHEETS[state].rows(s), SHEETS[state].label) : "";
    const about = s.tabs && !d.open ? "" : `<div class="stack" style="gap:0">${K.stepDetails({ ...d, open: true })}</div>`;
    return `<div class="mk-fill fx-npage"><div class="hd">${RUN_GRAPH.about(s.title)}${status}${tabs}</div><div class="bd">${before}${about && s.tabs ? "" : body}${about}</div>${dock}</div>${open}`;
  }
  const narrow = (state) => ({ back: true, title: STEPS[state].title, line: `${DATA.project} · ${STEPS[state].run.key}`, bottomBar: false });

  screen({
    id: "run-step",
    area: "Runs",
    name: "Run: a step",
    tab: "Runs",
    note: "One step attempt, beside its run: what it received, what it did and what it gave. Errors are never hidden: a failed call, an error notice and the step's own failure are red.",
    states: Object.keys(STEPS),
    desktop,
    phone,
    narrow,
  });
})();
