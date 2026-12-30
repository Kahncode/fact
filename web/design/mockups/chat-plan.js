// Chats: the session page's side panel (web/src/components/plan/plan-panel.tsx, planning-panel, spec-changes,
// proposal-cards, proposal-tasks, edit-parts; gate-chat/answer-panel.tsx, gate-plan.tsx): planning's Spec and Tasks,
// an AI edit's `.fact/` changes, the answer a gate's or a held task's chat proposes; and the narrow layout's Plan tab.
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

  /** A proposed task: its badge (new, edited, created), the toggle, title (an edit's old one struck through), tags, and
   * its Details row; `diff` is an edit's body, its lines "+…", "-…" or context. */
  function pcard({ badge = "new", title, old, ready = false, tags = [], open = false, key, human = false, depth = 0, off = false, agent = "planner", diff }) {
    const chipOf = chip(badge === "edited" ? "waiting" : "passed", badge);
    const lead = key ? `${chipOf}${taskRef(key)}` : chipOf;
    const name = old ? `<s>${old}</s> <ins>${title}</ins>` : title;
    const toggle = human ? chip("waiting", "for a person") : seg(["Planned", "Ready"], ready ? "Ready" : "Planned").replace("<div", `<div aria-label="Planned or ready"${off ? ' aria-disabled="true"' : ""}`);
    const meta = tags.length ? `<div class="meta">${tags.map((t) => tag(t, true)).join("")}</div>` : "";
    const count = (sign) => diff.filter((l) => l.startsWith(sign)).length;
    const stat = diff ? `<span class="stat"><ins>+${count("+")}</ins><b>−${count("-")}</b></span>` : "";
    const details = `<details class="det"${open ? " open" : ""}><summary><svg class="fx-icon"><use href="#i-more"/></svg>Details${stat}</summary>${openedBody(off, agent, diff)}</details>`;
    return `<div class="fx-surface fx-pcard"${depth ? ` style="margin-left:${depth * 24}px"` : ""}><div class="top">${lead}<span class="end">${toggle}</span></div><div class="t">${name}</div>${meta}${details}</div>`;
  }
  const bodyDiff = (lines) =>
    `<div class="lines">${lines.map((l) => `<div${l.startsWith("+") ? ' class="add"' : l.startsWith("-") ? ' class="del"' : ""}>${l.slice(1)}</div>`).join("")}</div>`;
  const openedBody = (off, agent, diff) =>
    `<div class="body">${diff ? bodyDiff(diff) : `<p>The queue shows <b>Waiting</b> where it said Blocked, with what it waits for beside it: "Waiting on #228".</p>`}<div><p style="font-weight:500">Acceptance criteria</p><ul><li>No page says Blocked for a task.</li><li>The reason names the task it waits on, linked.</li></ul></div><div class="row" style="flex-wrap:wrap">${btn("Edit", { size: "sm", icon: "edit", disabled: off })}${btn(`Ask the ${agent} about this`, { size: "sm", icon: "ai" })}${moreBtn({ sm: true })}</div></div>`;

  // the plan of "Rename the queue states": its commit's subject, its spec files, its tasks
  const SUBJECT = "Waiting replaces Blocked in the queue";
  const FILES = [
    ["design/queue.md", "+6 −4", ["@@ -41,4 +41,6 @@ The queue", "-A task waiting on another is Blocked.", "-Blocked tasks sit at the end of the queue.", "+A task waiting on another is Waiting, with what it waits for:", "+\"Waiting on #228\", linked.", "+Waiting tasks sit at the end of the queue.", " The scheduler starts none of them."]],
    ["design/glossary.md", "+2 −1", ["@@ -88,1 +88,2 @@ Words", "-Blocked: a task that waits on another.", "+Waiting: a task that waits on another, or a run that", "+waits on a person."]],
  ];
  const TASKS = (o = {}) => [
    { title: "Rename Blocked to Waiting in the queue", ready: true, tags: ["type:feature", "complexity:standard"], open: o.open, key: o.created && "#250" },
    { title: "Show what a waiting task waits for", tags: ["type:feature", "complexity:standard", "after Rename Blocked"], depth: 1, key: o.created && "#251" },
    { badge: "edited", old: "Glossary: Blocked", title: "Update the glossary's Waiting", ready: true, tags: ["type:chore"], open: o.open, diff: [" The glossary names every state of a task.", "-Blocked: a task that waits on another.", "+Waiting: a task that waits on another, or a run that waits on a person."] },
  ];

  const specBody = () => `<h2 style="font-size:18px;line-height:28px">${SUBJECT}</h2>${FILES.map(([p, s, l]) => diffCard(p, s, l)).join("")}`;
  function tasksBody(o) {
    const note = o.editable ? `<p class="fx-panelnote">Your edits reach the ${o.agent ?? "planner"} with your next message.</p>` : "";
    return note + TASKS(o).map((t) => pcard({ ...t, agent: o.agent, badge: o.created && t.key ? "created" : t.badge, off: !o.editable })).join("");
  }

  /** Planning's panel: Spec or Tasks, and .fact/ once it changed. o: { tab, live, empty, open, created, editable, specAlone, changes (`diffCard`'s) }. */
  function plan(o = {}) {
    const answer = o.answer ?? "";
    const tab = o.tab ?? "Spec";
    const more = o.changes ? [[".fact/", 1]] : [];
    const head = o.empty ? seg([["Spec", 0], ["Tasks", 0]], tab) : seg([["Spec", 2], ["Tasks", o.specAlone ? 0 : 3], ...more], tab);
    let body;
    if (o.empty) body = tab === "Spec" ? empty("folder", "No spec change yet", "Blank pages, for now.") : empty("seedling", "No proposal yet", "Questions first.");
    else if (tab === ".fact/") body = diffCard(...o.changes);
    else body = tab === "Spec" ? specBody() : tasksBody(o);
    return panel("Plan", head, o.live, answer + body + (o.after ?? ""));
  }

  /** A plan that only updates its own task: no spec, one edited card; its commit reads Update task. */
  function updatePlan() {
    const head = seg([["Spec", 0], ["Tasks", 1]], "Tasks");
    return panel("Plan", head, "done", pcard({ badge: "edited", key: "#245", old: "Rename the queue states", title: "Rename Blocked to Waiting in the queue", ready: true, tags: ["type:feature"] }));
  }

  const EDIT_FILE = ["@@ -18,3 +18,6 @@ def standard(task):", "     yield implement(task)", "     yield review(task)", "     yield merge(task)", "+    yield deploy(task, environment=\"staging\")", "+", "+# a merge to main deploys to staging"];
  /** An AI edit's panel: what its work branch changes in `.fact/`: one file, its stat and its diff. */
  function edit({ live, path = ".fact/workflows/standard.py", stat = "+3 −0", lines = EDIT_FILE } = {}) {
    const head = `<span class="row" style="gap:8px"><h2>.fact/ changes</h2>${tag(1, true)}</span>`;
    const body = diffCard(path, stat, lines);
    return panel("Changes", head, live, body);
  }

  /**
   * The answer the agent proposes, as the run gets it: its text, with Edit, which turns it into a field; the button that
   * sends it is the composer's. o: { text (paragraphs), label (the field's, when its heading does not name it), editing, sent, fixed (nothing to edit) }.
   */
  function answerText({ text, label = "", editing = false, sent = false, fixed = false }) {
    if (editing) {
      const field = `<div class="stack" style="gap:4px">${label ? `<label class="fx-label">${label}</label>` : ""}${textarea("", { rows: 9, value: text.join("\n\n").replace(/<[^>]+>/g, "`") })}</div>`;
      return `${field}<div class="row">${btn("Use the agent's version", { size: "sm", icon: "ai" })}</div>`;
    }
    const edit = sent || fixed ? "" : `<div class="row">${btn("Edit", { size: "sm", icon: "edit" })}</div>`;
    return `<div class="fx-prose">${text.map((t) => `<p>${t}</p>`).join("")}</div>${edit}`;
  }
  /** The panel of a chat that ends with an answer, a gate's or a held task's: there only once the agent proposes one. */
  const answer = ({ head = "Your answer", ...o }) => panel("Answer", `<h2>${head}</h2>`, o.sent ? undefined : "done", answerText(o));
  /** The same as the narrow layout's Answer tab, the buttons that send it at the bottom edge there too. */
  const phoneAnswer = ({ head = "Your answer", ...o }, send = "") =>
    `<div class="panel"><h3>${head}</h3>${answerText(o)}</div><div class="bar"><div class="row" style="justify-content:flex-end">${send}</div></div>`;

  /** A gate's chat's plan that goes on: the answer above planning's tabs' body, then what the commit does. */
  const gatePlan = (text) =>
    plan({
      tab: "Tasks",
      live: "done",
      editable: true,
      agent: "agent",
      answer: `<h2>Your answer</h2>${answerText({ text })}`,
      after: `<p class="cap" style="font-size:12px">Committing also sends your answer, and the run of ${taskRef("#228")} goes on.</p>`,
    });

  const INSTRUCTIONS = ["Raise <code>test_login</code>'s timeout to 30 s: the checks' runner is slower than a laptop.", "Then run the checks again."];
  /** A chat on a held task's panel: Reschedule, with the instructions the planner proposes. */
  const taskAnswer = ({ answered = false } = {}) => answer({ head: "Answer: Reschedule", text: INSTRUCTIONS, label: "Instructions for the next run", sent: answered });

  /** The same proposing Drop, which takes no instructions: what it does, nothing to edit. */
  const taskDrop = () => answer({ head: "Answer: Drop", text: ["fact closes the task as not planned."], fixed: true });

  // the tasks a plan closes, after its new and edited ones: what it does with each, its title, the reason, its own text
  const CLOSES = [
    { how: "drop", key: "#250", title: "Scrub database text off the event loop", reason: "Not worth a run: the longest transcript takes 40 ms since the last release.", text: "Scrubbing a long transcript blocks the API's event loop for up to a second. Move it to a thread." },
    { how: "done", key: "#238", title: "Say what a queued task waits for", reason: "The queue has said it since #231 merged.", text: "A queued task says only Blocked. Name what it waits for, linked." },
  ];
  /** A task to close: its marker, key, title and reason, and its Details; no planned or ready toggle, nothing to edit. */
  function closeCard({ how, key, title, reason, text }, { open = false, committed = false } = {}) {
    const marker = chip(how === "drop" ? "queued" : "passed", how === "drop" && committed ? "dropped" : how);
    const actions = `<div class="row" style="flex-wrap:wrap">${btn("Ask the planner about this", { size: "sm", icon: "ai" })}${moreBtn({ sm: true })}</div>`;
    const details = `<details class="det"${open ? " open" : ""}><summary><svg class="fx-icon"><use href="#i-more"/></svg>Details</summary><div class="body"><p>${text}</p>${actions}</div></details>`;
    return `<div class="fx-surface fx-pcard"><div class="top">${marker}${taskRef(key)}</div><div class="t">${title}</div><p class="fx-reading" style="color:var(--ink-muted)">${reason}</p>${details}</div>`;
  }
  /** The tasks of a plan that closes some: one new, two to close. o: { open (the first's Details), committed }. */
  function closesBody(o = {}) {
    const note = o.committed ? "" : `<p class="fx-panelnote">Your edits reach the planner with your next message.</p>`;
    const made = pcard({ badge: o.committed ? "created" : "new", key: o.committed && "#252", title: "Time every scrub in the logs", ready: true, tags: ["type:feature", "complexity:standard"], off: o.committed });
    return note + made + CLOSES.map((c, i) => closeCard(c, { open: o.open && i === 0, committed: o.committed })).join("");
  }
  const closesPlan = (o = {}) => panel("Plan", seg([["Spec", 0], ["Tasks", 3]], "Tasks"), o.committed ? undefined : "done", closesBody(o));
  /** The same in the narrow layout's Plan tab. */
  const phoneClosesPlan = (o) => `<div class="panel"><h3>Tasks ${mono("3")}</h3>${closesBody(o)}</div>`;

  /** The narrow layout's Plan: the tasks' cards, then the spec files, each folded to its path and stat. */
  function phonePlan(changes) {
    const tasks = tasksBody({ editable: true });
    const spec = FILES.map(([p, s, l]) => fold(mono(p), mono(s), `<div class="fx-diff">${l.map((r) => `<div>${r}</div>`).join("")}</div>`)).join("");
    return `<div class="panel"><h3>Tasks ${mono("3")}</h3>${tasks}<h3>Spec ${mono("2")}</h3>${spec}${changes ? `<h3>.fact/ ${mono("1")}</h3>${diffCard(...changes)}` : ""}</div>`;
  }

  Object.assign(MK_CHATS, { plan, updatePlan, edit, answer, phoneAnswer, gatePlan, taskAnswer, taskDrop, phonePlan, closesPlan, phoneClosesPlan });
})();
