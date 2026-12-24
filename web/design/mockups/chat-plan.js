// Chats: the session page's side panel (web/src/components/plan/plan-panel.tsx, planning-panel, spec-changes,
// proposal-cards, proposal-tasks, edit-parts; gate-chat/answer-panel.tsx, gate-plan.tsx): planning's Spec and Tasks,
// an AI edit's `.fact/` changes, a gate's answer; and the narrow layout's Plan tab.
(() => {
  const { small } = MK_CHATS;

  /** Whether the panel changes now: "live" (the agent works), "done" (up to date), or nothing once the session ended. */
  const liveDot = (live) =>
    live === "live" ? `<span class="fx-livedot">${small("running", true)}editing live</span>` : live === "done" ? `<span class="fx-livedot">${small("passed")}up to date</span>` : "";
  const panel = (label, head, live, body) =>
    `<aside class="side" aria-label="${label}"><div class="head">${head}${liveDot(live)}</div><div class="stack" style="gap:12px">${body}</div></aside>`;

  /** A file the session changed, its path, its stat and its diff: lines of "@@ …", "+…", "-…" or context. */
  function diffCard(path, stat, lines, fresh = false) {
    const row = (l) => {
      const cls = l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
      return `<div${cls ? ` class="${cls}"` : ""}>${l}</div>`;
    };
    const isNew = fresh ? `<span class="cap" style="font-size:12px">new</span>` : "";
    return `<div class="fx-surface fx-diffcard"><div class="fh"><span>${path}</span>${isNew}<span class="fx-tag muted" style="margin-left:auto">${stat}</span></div><div class="fx-diff">${lines.map(row).join("")}</div></div>`;
  }

  /** A proposed task: its badge (new, edited, created), title (an edit's old one struck through), the toggle, tags. */
  function pcard({ badge = "new", title, old, ready = false, tags = [], open = false, key, human = false, depth = 0, off = false, agent = "planner" }) {
    const chipOf = chip(badge === "edited" ? "waiting" : "passed", badge);
    const lead = key ? `${chipOf}${taskRef(key)}` : chipOf;
    const name = old ? `<s>${old}</s> ${title}` : title;
    const toggle = human ? chip("waiting", "for a person") : seg(["Planned", "Ready"], ready ? "Ready" : "Planned").replace("<div", `<div aria-label="Planned or ready"${off ? ' aria-disabled="true"' : ""}`);
    const meta = tags.length ? `<div class="meta">${tags.map((t) => tag(t, true)).join("")}</div>` : "";
    const details = btn(open ? "Hide details" : "Details", { variant: "tertiary", size: "sm" }).replace("<button", '<button style="align-self:flex-start"');
    const body = open ? openedBody(off, agent) : "";
    return `<div class="fx-surface fx-pcard"${depth ? ` style="margin-left:${depth * 24}px"` : ""}><div class="top">${lead}<span class="t">${name}</span>${toggle}</div>${meta}${details}${body}</div>`;
  }
  const openedBody = (off, agent) =>
    `<div class="body"><p>The queue shows <b>Waiting</b> where it said Blocked, with what it waits for beside it: "Waiting on #228".</p><div><p style="font-weight:500">Acceptance criteria</p><ul><li>No page says Blocked for a task.</li><li>The reason names the task it waits on, linked.</li></ul></div><div class="row" style="flex-wrap:wrap">${btn("Edit", { size: "sm", icon: "edit", disabled: off })}${btn(`Ask the ${agent} about this`, { size: "sm", icon: "ai" })}${btn("Remove", { size: "sm", icon: "delete", disabled: off })}</div></div>`;

  // the plan of "Rename the queue states": its commit's subject, its spec files, its tasks
  const SUBJECT = "Waiting replaces Blocked in the queue";
  const FILES = [
    ["design/queue.md", "+6 −4", ["@@ -41,4 +41,6 @@ The queue", "-A task waiting on another is Blocked.", "-Blocked tasks sit at the end of the queue.", "+A task waiting on another is Waiting, with what it waits for:", "+\"Waiting on #228\", linked.", "+Waiting tasks sit at the end of the queue.", " The scheduler starts none of them."]],
    ["design/glossary.md", "+2 −1", ["@@ -88,1 +88,2 @@ Words", "-Blocked: a task that waits on another.", "+Waiting: a task that waits on another, or a run that", "+waits on a person."]],
  ];
  const TASKS = (o = {}) => [
    { title: "Rename Blocked to Waiting in the queue", ready: true, tags: ["type:feature", "complexity:standard"], open: o.open, key: o.created && "#250" },
    { title: "Show what a waiting task waits for", tags: ["type:feature", "complexity:standard", "after Rename Blocked"], depth: 1, key: o.created && "#251" },
    { badge: "edited", old: "Glossary: Blocked", title: "Update the glossary's Waiting", ready: true, tags: ["type:chore"] },
  ];

  const specBody = () => `<h2 style="font-size:18px;line-height:28px">${SUBJECT}</h2>${FILES.map(([p, s, l]) => diffCard(p, s, l)).join("")}`;
  function tasksBody(o) {
    const note = o.editable ? `<p class="fx-panelnote">Your edits reach the ${o.agent ?? "planner"} with your next message.</p>` : "";
    return note + TASKS(o).map((t) => pcard({ ...t, agent: o.agent, badge: o.created && t.key ? "created" : t.badge, off: !o.editable })).join("");
  }

  /** Planning's panel: Spec or Tasks. o: { tab, live, empty, open, created, editable }. */
  function plan(o = {}) {
    const answer = o.answer ?? "";
    const tab = o.tab ?? "Spec";
    const head = o.empty ? seg([["Spec", 0], ["Tasks", 0]], tab) : seg([["Spec", 2], ["Tasks", 3]], tab);
    let body;
    if (o.empty) body = tab === "Spec" ? empty("folder", "No spec change yet", "Blank pages, for now.") : empty("seedling", "No proposal yet", "Questions first.");
    else body = tab === "Spec" ? specBody() : tasksBody(o);
    return panel("Plan", head, o.live, answer + body + (o.after ?? ""));
  }

  /** A plan that only updates its own task: no spec, one edited card; its commit reads Update task. */
  function updatePlan() {
    const head = seg([["Spec", 0], ["Tasks", 1]], "Tasks");
    return panel("Plan", head, "done", pcard({ badge: "edited", key: "#245", old: "Rename the queue states", title: "Rename Blocked to Waiting in the queue", ready: true, tags: ["type:feature"] }));
  }

  const EDIT_FILE = ["@@ -18,3 +18,6 @@ def standard(task):", "     yield implement(task)", "     yield review(task)", "     yield merge(task)", "+    yield deploy(task, environment=\"staging\")", "+", "+# a merge to main deploys to staging"];
  /** An AI edit's panel: what its work branch changes in `.fact/`. */
  function edit({ live, none = false } = {}) {
    const head = `<span class="row" style="gap:8px"><h2>.fact/ changes</h2>${tag(none ? 0 : 1, true)}</span>`;
    const body = none ? empty("folder", "No change yet", "Talk first, edit later.") : diffCard(".fact/workflows/standard.py", "+3 −0", EDIT_FILE);
    return panel("Changes", head, live, body);
  }

  const QUESTION = "The retry budget is per hook in the spec and per delivery in the code. Which one should the PR keep?";
  const gateFields = (text, rows) =>
    `${seg(["Go on", "Decline"], "Go on")}<div class="stack" style="gap:4px"><label class="fx-label">Instructions for the run</label>${textarea("What the run's next session should do", { rows, value: text })}</div>`;
  /** A gate's chat's plan that goes on: the gate's answer above planning's tabs' body, then what the commit does. */
  const gatePlan = () =>
    plan({
      tab: "Tasks",
      live: "done",
      editable: true,
      agent: "agent",
      answer: `<h2>The gate's answer</h2>${gateFields("Keep the budget per delivery. The queue's words change in a task of their own.", 4)}`,
      after: `<p class="cap" style="font-size:12px">The commit also answers the gate ${taskRef("#226")} waits at: Go on, with the instructions above.</p>`,
    });
  /** A gate's panel: what it asks, then the answer the agent proposes, which the person edits and sends. */
  function gate({ live = "done", answered = false, proposed = true } = {}) {
    const head = `<h2>The gate's answer</h2>`;
    const asked = `<p class="fx-prose">${QUESTION}</p>`;
    if (answered) return panel("Answer", head, undefined, asked + callout("neutral", "info", "This gate is answered: the run goes on, and this chat is over."));
    const hint = proposed ? "" : `<p class="cap" style="font-size:14px">The agent proposes an answer here once it has one. You can write your own.</p>`;
    const form = `${hint}${gateFields(proposed ? "Keep the budget per delivery, as the code has it, and fix the spec's sentence in the same PR." : "", 6)}<div class="row">${btn("Send answer", { size: "sm", variant: "default", icon: "send" })}</div>`;
    return panel("Answer", head, live, asked + form);
  }

  const INSTRUCTIONS = "Raise test_login's timeout to 30 s: the checks' runner is slower than a laptop. Then run the checks again.";
  /** A chat on a held task's panel: the answer the planner proposes, Reschedule with instructions the person edits. */
  function taskAnswer({ answered = false } = {}) {
    const head = `<h2>Answer: Reschedule</h2>`;
    if (answered) return panel("Answer", head, undefined, `<p class="fx-prose">${INSTRUCTIONS}</p>` + callout("neutral", "info", "The task is rescheduled: its next run gets these instructions, and this chat is over."));
    const form = `<div class="stack" style="gap:4px"><label class="fx-label">Instructions for the next run</label>${textarea("What the task's next run should do", { rows: 6, value: INSTRUCTIONS })}</div>`;
    return panel("Answer", head, "done", form);
  }

  /** The narrow layout's Plan tab: the tasks, then the spec files, as lists. */
  function phonePlan() {
    const tasks = list(TASKS().map((t) => ({ title: t.title, facts: [chip(t.badge === "edited" ? "waiting" : "passed", t.badge ?? "new"), t.ready ? "ready" : "planned"], to: ["chat", "Ready to commit"] })));
    const spec = list(FILES.map(([p, s]) => ({ title: mono(p), facts: [mono(s)] })));
    return `<div class="panel"><h3>Tasks ${mono("3")}</h3>${tasks}<h3>Spec ${mono("2")}</h3>${spec}</div>`;
  }

  Object.assign(MK_CHATS, { plan, updatePlan, edit, gate, gatePlan, taskAnswer, phonePlan, QUESTION });
})();
