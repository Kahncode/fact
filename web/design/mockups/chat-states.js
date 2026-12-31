// Chats: the states of a planning chat, "Rename the queue states" (#245) and its draft neighbour, as `chat` and
// `chats` draw them: each gives the open chat's header, rows, composer and panel, and the phone's own composer.
// web/src/routes/plan.tsx, components/plan/; docs/spec/ui-chats.md, Planning view.
(() => {
  const M = MK_CHATS;
  const FIRST = "Blocked and Waiting mean the same thing to me. Can we keep one?";
  const H1 = M.user(FIRST);
  const EDITED = M.edited([["design/queue.md", "+6 −4"]]);
  const T1 = M.turn(
    [
      "Blocked is used for a task that waits on another task, and Waiting for a run that waits on you. In the queue they read the same.",
      "I'd keep Waiting everywhere, and say beside it what it waits for. Two things to settle first.",
    ],
    { work: M.fold("Worked 41s · ran 3 commands · read 2 files", { failed: 1 }) },
  );
  const ASKED = [H1, EDITED, T1];
  const ASK = {
    at: 1,
    of: 2,
    text: "Should Blocked become Waiting?",
    options: [
      ["Yes, with what it waits for", 'Such as "Waiting on #228", linked.', true],
      ["Yes, the word alone", "Shorter, but the reason takes a click."],
      ["No, keep both", "Blocked for tasks, Waiting for runs."],
    ],
  };
  const ASK_SEVERAL = {
    at: 2,
    of: 3,
    all: false,
    several: [0, 1],
    text: "Which pages change with it?",
    options: [
      ["The queue", "Where the two words meet.", true],
      ["The task's page", "Its state, at the top.", true],
      ["The Inbox", "Its cards name the state."],
    ],
  };
  const ASK_OPEN = { at: 3, of: 3, all: false, text: "What do you call it when you talk about it?" };
  const H2 = M.answers([["Should Blocked become Waiting?", "Yes, with what it waits for"], ["Should the glossary keep Blocked?", "No, one word is enough"]]);
  const T2 = M.turn(["The plan is complete: two spec files and three tasks, the first one ready.", "The glossary keeps one word, Waiting: I edited its entry rather than adding one."], {
    work: M.fold("Worked 1m 02s · ran 5 commands · edited 2 files"),
    age: "12 min ago",
  });
  const DONE = [...ASKED, H2, M.edited([["design/glossary.md", "+2 −1"]]), T2];

  const crumbs = M.taskCrumbs("#245");
  const head = (state, facts = "1 turn · $0.38") => ({ crumbs, title: "Rename the queue states", facts, state });
  const TABS = [["Chat"], ["Plan", 3]];
  const COMMIT = "Commit 3 tasks";
  const phoneCommit = (ready, label = COMMIT, plain = false) => (ready ? btn(label, { size: "sm", variant: "default", icon: plain ? undefined : "done" }) : undefined);

  /** A planning chat waiting for the person: its composer, normal, or with what the options change. */
  const waiting = (rows, o = {}) => ({
    opened: "c-12",
    head: head(o.ready ? M.SAYS.readyToCommit : M.SAYS.yourTurn, o.facts),
    rows,
    composer: M.composer({ model: o.model ?? "closed", sendPrimary: !o.ready, placeholder: o.placeholder, value: o.value, menu: o.menu, ask: o.ask, listening: o.listening, readOnly: o.readOnly, after: M.commit({ ready: o.ready, label: o.ready ? (o.label ?? COMMIT) : undefined }) }),
    panel: M.plan({ tab: o.tab ?? "Spec", live: "done", editable: !o.readOnly, open: o.open }),
    phone: { tabs: TABS, tab: o.phoneTab, plan: M.phonePlan(), composer: M.phoneComposer({ placeholder: o.placeholder, value: o.value, menu: o.menu, ask: o.ask, listening: o.listening, readOnly: o.readOnly, commit: phoneCommit(o.ready, o.label, o.plain), sendPrimary: !o.ready }) },
  });

  const NEW_EMPTY = `<li>${empty("cups", `What should ${DATA.project} do?`, "Tell me what's on your mind.")}</li>`;
  /** A new chat before its first message: nothing exists yet; no panel until there is a plan. */
  const BLOCKED = `<p class="err" role="status">This chat cannot start: No runner pool has Claude Code or Codex.</p>`;
  const newChat = (pickerOpen = false, line = undefined) => ({
    head: { crumbs: M.taskCrumbs(), title: "New chat", state: ["queued", "Not started"] },
    rows: [NEW_EMPTY],
    composer: M.composer({ discardOff: true, pauseOff: true, model: pickerOpen ? "open" : "closed", sendPrimary: true, sendOff: true, after: M.commit(), line }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ line }), overlay: pickerOpen ? M.modelSheet() : "" },
  });

  const working = (rows, o = {}) => ({
    opened: "c-12",
    head: head(o.state ?? M.SAYS.answering),
    rows,
    composer: M.composer({ pauseOff: true, model: "closed", sendPrimary: true, after: M.commit(), line: o.line }),
    panel: M.plan({ tab: "Spec", live: "live" }),
    phone: { tabs: TABS, composer: M.phoneComposer({ line: o.line }) },
  });

  /** Its turn cannot go on until a runner is back: the row and the live turn say why, the header Paused alone. */
  const NO_RUNNER_NOW = "No runner is connected";
  const paused = () => ({
    ...working([...ASKED, H2, M.pausedTurn(NO_RUNNER_NOW)], { state: M.SAYS.paused }),
    row: { why: NO_RUNNER_NOW, last: "Yes, with what it waits for", age: "2 min ago" },
  });

  const BACKGROUND = M.live("Waiting for 1 agent and 1 command", "1m 12s", {
    work:
      M.fold("Worked 1m 12s · ran 4 commands · ran 1 agent") +
      M.background([
        ["running", "agent", "Map where the queue says Blocked", "1m 04s"],
        ["running", "command", "uv run pytest api/tests/test_queue.py", "38s"],
        ["passed", "command", "git fetch origin", "done 4s"],
        ["failed", "command", "pnpm exec vitest run src/routes/tasks", "failed 1m 50s"],
      ]),
  });
  const REPLACED = `<p class="msg" role="status">This message replaced the one queued: only the last one runs.</p>`;

  /** Commit plan running, failed or done: a row of the conversation; the composer off while it runs. */
  const PUSHED = ["ok", "Pushed 2 spec files"];
  const OPENED = ["ok", `<a href="#">Opened #418</a>`];
  const committing = () => ({
    opened: "c-12",
    row: { last: "The plan is complete: two spec files and three tasks, the first one ready.", age: "just now" },
    head: head(M.SAYS.committing, "2 turns · $0.86"),
    rows: [...DONE, M.action("running", "Committing the plan", [PUSHED, OPENED, ["now", "Merge once GitHub's rules allow it", "18s"], ["next", "Write the tasks"]])],
    composer: M.composer({ off: true, placeholder: "Ask for a follow-up…", after: M.commit() }),
    panel: M.plan({ tab: "Tasks", live: "done" }),
    phone: { tabs: TABS, composer: M.phoneComposer({ off: true, placeholder: "Ask for a follow-up…" }) },
  });
  const failed = () => ({
    ...waiting([...DONE, M.action("failed", "The plan was not committed", [PUSHED, OPENED, ["bad", "The check docs failed on PR #418, so GitHub does not let it merge."], ["next", "Write the tasks"]])], { tab: "Tasks", facts: "2 turns · $0.86", placeholder: "Ask for a change to the plan…" }),
    opened: "c-12",
  });
  const MADE = M.made([["#250", "Rename Blocked to Waiting in the queue"], ["#251", "Show what a waiting task waits for"]]);
  const committed = () => ({
    opened: "c-12",
    head: head(["passed", "Committed"], "2 turns · $0.91"),
    rows: [...DONE, M.action("done", "Plan committed", [PUSHED, ["ok", `<a href="#">Merged #418</a>`], ["ok", "Created 2 tasks and edited 1", MADE]])],
    composer: M.composer({ discard: false, pause: false, placeholder: "Ask for a follow-up…", sendPrimary: true, beside: split("New chat", { to: ["chat", "New chat"] }) }),
    panel: M.plan({ tab: "Tasks", created: true }),
    phone: { tabs: TABS, composer: M.phoneComposer({ placeholder: "Ask for a follow-up…", more: false, commit: split("New chat", { size: "sm" }) }) },
  });

  // a plan that also closes tasks: a card each, after the new one
  const CLOSES = [
    M.user("Which of the scrubbing tasks are still worth doing?"),
    M.turn(["#250 is not worth a run any more, and #238 is done since #231 merged. I would drop the first, close the second as done, and time every scrub instead."], { age: "14 min ago" }),
    M.user("Yes, close both."),
    M.turn(["The plan is complete: one new task, and two to close. Nothing waits on #250."], { age: "12 min ago" }),
  ];
  const CLOSE_TABS = [["Chat"], ["Plan", 3]];
  function closing(open = false) {
    const state = waiting(CLOSES, { ready: true, facts: "2 turns · $0.52", placeholder: "Ask for a change to the plan…" });
    return { ...state, panel: M.closesPlan({ open }), phone: { ...state.phone, tabs: CLOSE_TABS, tab: "Plan", plan: M.phoneClosesPlan({ open }) } };
  }
  function closed() {
    const state = committed();
    const made = M.made([["#252", "Time every scrub in the logs"]]);
    return {
      ...state,
      head: head(["passed", "Committed"], "2 turns · $0.55"),
      rows: [...CLOSES, M.action("done", "Plan committed", [["ok", "Created 1 task and closed 2", made]])],
      panel: M.closesPlan({ committed: true }),
      phone: { ...state.phone, tabs: CLOSE_TABS, tab: "Plan", plan: M.phoneClosesPlan({ committed: true }) },
    };
  }

  const DRAFT_ROWS = [
    M.user("Group the Runs tab by workflow, with each group's count."),
    M.turn(["Two views could do it: a group per workflow in the table, or a filter per workflow in the sidebar.", "Which view first?"], {
      age: "5 h ago",
      work: M.fold("Worked 18s · ran 2 commands · read 3 files", { open: ["Read web/src/routes/runs.tsx", "Read design/runs.md", { say: "The runs table has no grouping yet." }, "Bash: git grep -n workflow web/src/components/runs · done", "Read web/src/components/runs/runs-table.tsx", "Bash: git log -5 --oneline -- web/src/routes/runs.tsx · done"] }),
    }),
  ];
  /** A draft: its run ended and kept; a message resumes it, Discard draft beside Send. No plan yet, so no panel. */
  const draft = () => ({
    opened: "c-11",
    head: { crumbs: M.taskCrumbs("#246"), title: "Group runs by workflow", facts: "1 turn · $0.12", state: M.SAYS.draft },
    rows: DRAFT_ROWS,
    composer: M.composer({ discard: "Discard draft", pause: false, sendPrimary: true }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({}) },
  });

  M.planning = { waiting, committed, ASKED, DONE, ASK, head, PUSHED };

  const DISCARD = dialog(
    "Discard this draft?",
    `<div class="stack" style="gap:8px;font-size:14px"><p>The session's work branch and its proposal are deleted, and the planning run ends if it is open. This cannot be undone.</p><p class="cap" style="font-size:14px">The conversation and the runs stay, as history. You can start a new session on the task afresh.</p></div>`,
    btn("Cancel") + btn("Discard draft", { variant: "destructive", icon: "delete" }),
  );

  Object.assign(M.STATES, {
    "New chat": () => newChat(),
    "New chat: model picker open": () => newChat(true),
    "New chat: no pool can run it": () => newChat(false, BLOCKED),
    "First message sent": () => ({
      ...newChat(),
      head: { crumbs: M.taskCrumbs(), title: "New chat", state: M.SAYS.answering },
      rows: [M.user("Archive runs older than 90 days, but keep their costs on Insights.", { note: "Sending" }), M.live("Preparing the workspace", "3s")],
      composer: M.composer({ discardOff: true, pauseOff: true, model: "closed", sendPrimary: true, sendOff: true, after: M.commit() }),
    }),
    Answering: () => working([...ASKED, M.user("/compact"), M.notice("Context compacted · 182K → 2.7K tokens"), H2, M.live("Thinking", "12s")]),
    "Background work": () => working([...ASKED, H2, BACKGROUND, M.queued("Also say it on the Inbox's cards.")], { line: REPLACED }),
    "Your turn with a question": () => waiting(ASKED, { ask: ASK }),
    "Your turn: several options": () => waiting(ASKED, { ask: ASK_SEVERAL }),
    "Your turn: an open question": () => waiting(ASKED, { ask: ASK_OPEN }),
    "Command menu": () => waiting([...ASKED, M.user("/compact"), M.notice("Context compacted · 182K → 2.7K tokens")], { value: "/", menu: true }),
    "Ready to commit": () => ({ ...waiting(DONE, { ready: true, tab: "Tasks", facts: "2 turns · $0.86", placeholder: "Ask for a change to the plan…" }), opened: "c-12" }),
    "Plan: a task opened": () => ({ ...waiting(DONE, { ready: true, tab: "Tasks", open: true, facts: "2 turns · $0.86", placeholder: "Ask for a change to the plan…", phoneTab: "Plan" }), opened: "c-12" }),
    "Ready to update its task": () => ({ ...waiting(DONE, { ready: true, label: "Update task", tab: "Tasks", facts: "2 turns · $0.86", placeholder: "Ask for a change to the plan…" }), opened: "c-12", panel: M.updatePlan() }),
    "Plan that closes tasks": () => closing(),
    "Plan that closes tasks: a closed task's details": () => closing(true),
    "Plan that closes tasks: committed": closed,
    Committing: committing,
    Paused: paused,
    "Commit failed": failed,
    "Plan committed": committed,
    Draft: draft,
    "Turn failed": () => waiting([...ASKED, H2, M.failedTurn("timed out · no answer in 10 minutes")]),
    "Discard confirm": () => ({ ...waiting(ASKED, { ask: ASK }), overlay: DISCARD, phoneOverlay: DISCARD }),
    Viewer: () => waiting([M.user(FIRST, { who: DATA.me.login }), EDITED, T1], { ask: ASK, readOnly: true }),
  });
})();
