// Chats: the other variants of the session page: an AI edit of `.fact/` (web/src/routes/edit.tsx, plan/edit-parts.tsx),
// a gate's chat (components/gate-chat/), a chat on a task before its first message (plan/task-first-message.tsx); and a
// chat that is loading or could not be read.
(() => {
  const M = MK_CHATS;
  const me = DATA.me.name;

  // AI edit: the agent speaks first, then the person asks, then the agent edits `.fact/`
  const E1 = M.turn([`${DATA.project}'s .fact/ is up to date with fact 0.28. What would you like to change?`], { who: "Agent", age: "3 d ago" });
  const E2 = M.user("Add a deploy step after merge, to staging.", { who: me });
  const E3 = M.turn(["I added a deploy step after each merge, to staging, in <code>.fact/workflows/standard.py</code>. Its checks pass.", "Open the PR when it reads right to you."], {
    who: "Agent",
    age: "3 d ago",
    work: M.fold("Worked 52s · ran 4 commands · edited 1 file"),
  });
  const EDITED = [E1, E2, M.edited([[".fact/workflows/standard.py", "+3 −0"]]), E3];
  const PR_TITLE = "Deploy to staging after each merge";
  const editCrumbs = (pr) => `<a href="#"${go("settings")}>Settings</a> / AI edit${pr ? ` · <a href="#">PR #419</a>` : ""}`;
  const editHead = (state, pr = false) => ({ crumbs: editCrumbs(pr), title: `Edit .fact/ of ${DATA.project}`, facts: "2 turns · $0.44", state });
  const TABS = [["Chat"], ["Changes", 1]];
  const OPEN_PR = (ready) => M.commit({ label: "Open PR", glyph: "pr", ready });

  const editAnswering = () => ({
    opened: "c-9",
    head: { ...editHead(["running", "Thinking", true]), facts: "1 turn · $0.10" },
    rows: [E1, E2, M.live("Thinking", "24s", { who: "Agent" })],
    composer: M.composer({ placeholder: "Message the agent…", pauseOff: true, model: "closed", sendPrimary: true, after: OPEN_PR(false) }),
    panel: M.edit({ live: "live", none: true }),
    phone: { tabs: [["Chat"], ["Changes", 0]], composer: M.phoneComposer({ placeholder: "Message the agent…", commit: btn("Open PR", { size: "sm", icon: "pr", disabled: true }) }) },
  });
  const editReady = () => ({
    opened: "c-9",
    head: editHead(["waiting", "Waiting for you"]),
    rows: EDITED,
    composer: M.composer({ placeholder: "Ask for another change…", model: "closed", after: OPEN_PR(true) }),
    panel: M.edit({ live: "done" }),
    phone: { tabs: TABS, composer: M.phoneComposer({ placeholder: "Ask for another change…", sendPrimary: false, commit: btn("Open PR", { size: "sm", variant: "default", icon: "pr" }) }) },
  });
  const editOpening = () => ({
    ...editReady(),
    head: editHead(["running", "Opening the PR", true]),
    rows: [...EDITED, M.action("running", "Opening the PR", [["ok", "Saved the changes"], ["now", "Open the PR", "6s"]])],
    composer: M.composer({ off: true, placeholder: "Ask for a change to this PR…", after: OPEN_PR(false) }),
    phone: { tabs: TABS, composer: M.phoneComposer({ off: true, placeholder: "Ask for a change to this PR…", commit: btn("Open PR", { size: "sm", icon: "pr", disabled: true }) }) },
  });
  /** Its PR open: the card ends the conversation, Review PR the main action; Send starts a session on the PR's branch. */
  const editReview = (state) => ({
    head: editHead(state === "open" ? ["waiting", "In review"] : ["passed", "Merged"], true),
    rows: [...EDITED, M.prCard(PR_TITLE, 419, state)],
    composer: state === "open" ? M.composer({ placeholder: "Ask for a change to this PR…", discard: false, pause: false }) : M.endedEdit(),
    panel: M.edit({}),
    phone: { tabs: TABS, composer: state === "open" ? M.phoneComposer({ placeholder: "Ask for a change to this PR…", more: false, model: false, commit: "", sendPrimary: false }) : `<div class="bar">${M.endedEdit()}</div>` },
  });

  // a gate's chat: what the gate asks is the panel's; the answer is the person's, sent from it
  const gateHead = (state) => ({ crumbs: `<a href="#"${go("run", "Waiting at a gate")}>Gate review of its run</a>`, title: "Talk through gate review", facts: "1 turn · $0.21", state });
  const G = [
    M.user("Why per delivery? The spec says per hook.", { who: me }),
    M.turn(["The spec's sentence predates the delivery table. Per hook, one failing endpoint would use up the budget of every delivery behind it.", "I propose to go on, keeping it per delivery, and to fix the spec's sentence in the same PR."], {
      who: "Agent",
      age: "38 min ago",
      work: M.fold("Worked 33s · ran 2 commands · read 4 files"),
    }),
  ];
  const GATE_TABS = [["Chat"], ["Answer"]];
  const gate = () => ({
    opened: "c-8",
    head: gateHead(["waiting", "Waiting for you"]),
    rows: G,
    composer: M.composer({ placeholder: "Message the agent…", discard: false, model: "closed", sendPrimary: true }),
    panel: M.gate({}),
    phone: { tabs: GATE_TABS, composer: M.phoneComposer({ placeholder: "Message the agent…", commit: "" }) },
  });
  const gateFirst = () => ({
    opened: "c-8",
    head: { ...gateHead(["queued", "Not started"]), facts: "" },
    rows: [`<li>${empty("cups", "Gate review asks", M.QUESTION)}</li>`],
    composer: M.composer({ placeholder: "Message the agent…", discard: false, pauseOff: true, model: "closed", sendPrimary: true, sendOff: true }),
    panel: M.gate({ live: null, proposed: false }),
    phone: { tabs: GATE_TABS, composer: M.phoneComposer({ placeholder: "Message the agent…", commit: "" }) },
  });
  // the person asked for new work: the panel is the plan's, the gate's answer above it, and Commit plan gives both
  const gatePlan = () => ({
    ...gate(),
    head: { ...gateHead(["waiting", "Waiting for you"]), facts: "2 turns · $0.64" },
    rows: [
      ...G,
      M.user("Then go on. But Blocked is the wrong word in the queue: plan that change too.", { who: me }),
      M.turn(["The plan is complete: two tasks for the queue's words, the spec renamed, and the gate answered so this run goes on."], { who: "Agent", age: "2 min ago", work: M.fold("Worked 1 min 12s · ran 6 commands · edited 2 files") }),
    ],
    composer: M.composer({ placeholder: "Message the agent…", model: false, sendPrimary: false, after: M.commit({ ready: true, count: "2 + 3" }) }),
    panel: M.gatePlan(),
    phone: { tabs: [["Chat"], ["Plan"]], composer: M.phoneComposer({ placeholder: "Message the agent…", sendPrimary: false, commit: btn("Commit plan", { size: "sm", variant: "default", icon: "done" }) }) },
  });
  const gateAnswered = () => ({
    ...gate(),
    head: gateHead(["passed", "Answered"]),
    rows: [...G, M.action("done", "Answered", [["ok", "Send the answer to the gate"]])],
    composer: "",
    panel: M.gate({ answered: true }),
    phone: { tabs: GATE_TABS, composer: "" },
  });

  // a chat on a task, opened from its page: nothing starts before Send
  const ASK = empty("cups", "What would you like to know?", "Ask anything about this task.");
  const onTask = (key, held) => {
    const t = DATA.tasks.find((each) => each.key === key);
    const why = held ? `<li>${callout("attention", "held", `<b>Held</b>: the checks failed 3 times on PR #415, <code>test_login</code> times out.`)}</li>` : "";
    const plan = held ? "" : `<div class="row" style="justify-content:center">${btn("Plan this task", { icon: "ai" })}</div>`;
    return {
      head: { crumbs: M.taskCrumbs(key), title: t.title, state: ["queued", "Not started"] },
      rows: [why, `<li class="stack" style="align-items:center;gap:12px">${ASK}${plan}</li>`],
      composer: M.composer({ discardOff: true, pauseOff: true, model: "closed", sendPrimary: true, sendOff: true, after: M.commit() }),
      panel: "",
      phone: { composer: M.phoneComposer({}) },
    };
  };

  // a chat on a held task ending with an answer: Reschedule alone, no plan, sent from the composer in one click
  const HELD_ROWS = [
    M.user("Why does test_login time out?", { who: DATA.me.name }),
    M.turn(["The checks' runner is slower than a laptop: the login waits 10 s for the session cookie and it takes 14 s there.", "I propose to reschedule it with a longer timeout."], { age: "3 min ago", work: M.fold("Worked 28s · ran 2 commands · read 3 files") }),
  ];
  const ANSWER_TABS = [["Chat"], ["Answer"]];
  const heldHead = (state) => ({ crumbs: M.taskCrumbs("#224"), title: DATA.tasks.find((t) => t.key === "#224").title, facts: "1 turn · $0.21", state });
  const heldAnswer = () => ({
    head: heldHead(["waiting", "Waiting for you"]),
    rows: HELD_ROWS,
    composer: M.composer({ model: "closed", sendPrimary: false, after: btn("Reschedule", { variant: "default", icon: "retry" }) }),
    panel: M.taskAnswer({}),
    phone: { tabs: ANSWER_TABS, composer: M.phoneComposer({ sendPrimary: false, commit: btn("Reschedule", { size: "sm", variant: "default", icon: "retry" }) }) },
  });
  const heldAnswered = () => ({
    head: heldHead(["passed", "Answered"]),
    rows: [...HELD_ROWS, M.action("done", "Answered", [["ok", "Reschedule the task"]])],
    composer: "",
    panel: M.taskAnswer({ answered: true }),
    phone: { tabs: ANSWER_TABS, composer: "" },
  });

  Object.assign(M.STATES, {
    "AI edit: Answering": editAnswering,
    "AI edit: Ready for PR": editReady,
    "AI edit: Opening the PR": editOpening,
    "AI edit: In review": () => editReview("open"),
    "AI edit: Merged": () => editReview("merged"),
    "Gate's chat: before the first message": gateFirst,
    "Gate's chat": gate,
    "Gate's chat: plan": gatePlan,
    "Gate's chat: answered": gateAnswered,
    "Chat on a task": () => onTask("#241", false),
    "Chat on a held task": () => onTask("#224", true),
    "Chat on a held task: answer proposed": heldAnswer,
    "Chat on a held task: answered": heldAnswered,
  });
})();
