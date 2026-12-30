// Chats: the other variants of the session page: an AI edit of `.fact/` (web/src/routes/edit.tsx, plan/edit-parts.tsx),
// a chat on a task before its first reply and one on a held task. A gate's: chat-gate.js.
(() => {
  const M = MK_CHATS;

  // AI edit: its button's default message and the agent's reply, then the person asks and the agent edits `.fact/`
  const E0 = M.user("What is out of date in .fact/?");
  const E1 = M.turn([`${DATA.project}'s .fact/ is up to date with fact 0.28. Nothing to update. What would you like to change?`], { who: "Agent", age: "3 d ago" });
  const E2 = M.user("Add a deploy step after merge, to staging.");
  const E3 = M.turn(["I added a deploy step after each merge, to staging, in <code>.fact/workflows/standard.py</code>. Its checks pass.", "Open the PR when it reads right to you."], {
    who: "Agent",
    age: "3 d ago",
    work: M.fold("Worked 52s · ran 4 commands · edited 1 file"),
  });
  const EDITED = [E0, E1, E2, M.edited([[".fact/workflows/standard.py", "+3 −0"]]), E3];
  const PR_TITLE = "Deploy to staging after each merge";
  const editCrumbs = (pr) => `<a href="#"${go("settings")}>Settings</a> / AI edit${pr ? ` · <a href="#">PR #419</a>` : ""}`;
  const editHead = (state, pr = false) => ({ crumbs: editCrumbs(pr), title: `Edit .fact/ of ${DATA.project}`, facts: "2 turns · $0.44", state });
  const TABS = [["Chat"], ["Changes", 1]];
  const OPEN_PR = (ready) => M.commit({ label: "Open PR", glyph: "pr", ready });

  const editAnswering = () => ({
    opened: "c-9",
    head: { ...editHead(M.SAYS.answering), facts: "1 turn · $0.10" },
    rows: [E0, E1, E2, M.live("Thinking", "24s", { who: "Agent" })],
    composer: M.composer({ placeholder: "Message the agent…", pauseOff: true, model: "closed", sendPrimary: true, after: OPEN_PR(false) }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ placeholder: "Message the agent…", commit: btn("Open PR", { size: "sm", icon: "pr", disabled: true }) }) },
  });
  // the agent asks: the same questions on the composer as in every chat
  const EDIT_ASK = {
    text: "Which merges should deploy to staging?",
    options: [
      ["Every merge to main", "Staging always runs what main holds.", true],
      ["Only merges that change the API", "Fewer deploys, but staging can lag behind."],
    ],
  };
  const editAsking = () => ({
    ...editAnswering(),
    head: { ...editHead(M.SAYS.yourTurn), facts: "1 turn · $0.10" },
    rows: [E0, E1, E2, M.turn(["The deploy step goes after the merge, in <code>.fact/workflows/standard.py</code>."], { who: "Agent", age: "just now", work: M.fold("Worked 14s · read 3 files") })],
    composer: M.composer({ ask: EDIT_ASK, model: "closed", sendPrimary: true, sendOff: true, after: OPEN_PR(false) }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ ask: EDIT_ASK, commit: btn("Open PR", { size: "sm", icon: "pr", disabled: true }) }) },
  });
  const editReady = () => ({
    opened: "c-9",
    head: editHead(M.SAYS.readyForPr),
    rows: EDITED,
    composer: M.composer({ placeholder: "Ask for another change…", model: "closed", after: OPEN_PR(true) }),
    panel: M.edit({ live: "done" }),
    phone: { tabs: TABS, composer: M.phoneComposer({ placeholder: "Ask for another change…", sendPrimary: false, commit: btn("Open PR", { size: "sm", variant: "default", icon: "pr" }) }) },
  });
  const editOpening = () => ({
    ...editReady(),
    row: { last: "I added a deploy step after each merge, to staging.", age: "just now" },
    head: editHead(M.SAYS.openingPr),
    rows: [...EDITED, M.action("running", "Opening the PR", [["ok", "Saved the changes"], ["now", "Open the PR", "6s"]])],
    composer: M.composer({ off: true, placeholder: "Ask for a change to this PR…", after: OPEN_PR(false) }),
    phone: { tabs: TABS, composer: M.phoneComposer({ off: true, placeholder: "Ask for a change to this PR…", commit: btn("Open PR", { size: "sm", icon: "pr", disabled: true }) }) },
  });
  /** Its PR open: the card ends the conversation, Review PR the main action; Send starts a session on the PR's branch. */
  const editReview = (state) => ({
    head: editHead(state === "open" ? M.SAYS.inReview : ["passed", "Merged"], true),
    rows: [...EDITED, M.prCard(PR_TITLE, 419, state)],
    composer: state === "open" ? M.composer({ placeholder: "Ask for a change to this PR…", discard: false, pause: false }) : M.composer({ placeholder: "Ask for a follow-up…", discard: false, pause: false, sendPrimary: true, beside: split("New chat", { to: ["chat", "New chat"] }) }),
    panel: M.edit({}),
    phone: { tabs: TABS, composer: state === "open" ? M.phoneComposer({ placeholder: "Ask for a change to this PR…", more: false, commit: "", sendPrimary: false }) : M.phoneComposer({ placeholder: "Ask for a follow-up…", more: false, commit: split("New chat", { size: "sm" }) }) },
  });

  // a chat on a task: Plan, or Chat on a held one, sends its default message with the click; opened by its
  // link, or after a discard, nothing runs and that message waits in the field
  const taskHead = (key, state) => ({ crumbs: M.taskCrumbs(key), title: DATA.tasks.find((each) => each.key === key).title, state });
  const HELD = `<li>${callout("attention", "held", `<b>Held</b>: the checks failed 3 times on PR #415, <code>test_login</code> times out.`)}</li>`;
  const onTask = (key, rows, state, { placeholder, value, held = false } = {}) => ({
    head: taskHead(key, state),
    rows,
    composer: M.composer({ placeholder, value, discardOff: true, pauseOff: true, model: "closed", sendPrimary: true, sendOff: !value, after: held ? "" : M.commit() }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ placeholder, value, commit: held ? "" : undefined }) },
  });
  const PLAN = "Plan this task.";
  const WHY = M.user("Why is this held, and what should I do?");
  const taskStarting = (key, rows, { held } = {}) => onTask(key, [...rows, M.live("Getting ready", "6s")], M.SAYS.answering, { placeholder: M.BEFORE, held });
  const taskNotStarted = () =>
    onTask("#241", [`<li>${empty("cups", "What would you like to know?", "Ask anything about this task.")}</li>`], ["queued", "Not started"], { value: PLAN });

  // a chat on a held task ending with an answer: Reschedule alone, no plan, sent from the composer in one click
  const HELD_ROWS = [
    WHY,
    M.turn(["The checks' runner is slower than a laptop: the login waits 10 s for the session cookie and it takes 14 s there.", "I propose to reschedule it with a longer timeout."], { age: "3 min ago", work: M.fold("Worked 28s · ran 2 commands · read 3 files") }),
  ];
  const ANSWER_TABS = [["Chat"], ["Answer"]];
  const heldHead = (state) => ({ crumbs: M.taskCrumbs("#224"), title: DATA.tasks.find((t) => t.key === "#224").title, facts: "1 turn · $0.21", state });
  const heldAnswer = () => ({
    head: heldHead(M.SAYS.yourTurn),
    rows: [HELD, ...HELD_ROWS],
    composer: M.composer({ model: "closed", sendPrimary: false, after: btn("Reschedule", { variant: "default", icon: "retry" }) }),
    panel: M.taskAnswer({}),
    phone: { tabs: ANSWER_TABS, composer: M.phoneComposer({ sendPrimary: false, commit: btn("Reschedule", { size: "sm", variant: "default", icon: "retry" }) }) },
  });
  // the planner proposes Drop: destructive, where Reschedule is, as the answer proposed is always beside Send
  const heldDrop = () => ({
    head: heldHead(M.SAYS.yourTurn),
    rows: [HELD, WHY, M.turn(["<code>test_login</code> covers the old login page, which is gone from <code>main</code>. There is nothing left to fix.", "I propose to drop the task."], { age: "just now", work: M.fold("Worked 28s · ran 2 commands · read 3 files") })],
    composer: M.composer({ model: "closed", sendPrimary: false, after: btn("Drop", { variant: "destructive", icon: "drop" }) }),
    panel: M.taskDrop(),
    phone: { tabs: ANSWER_TABS, composer: M.phoneComposer({ sendPrimary: false, commit: btn("Drop", { size: "sm", variant: "destructive", icon: "drop" }) }) },
  });
  const heldAnswered = () => ({
    head: heldHead(["passed", "Answered"]),
    rows: [HELD, ...HELD_ROWS, M.action("done", "Answered", [["ok", "Reschedule the task"]])],
    composer: "",
    panel: M.taskAnswer({ answered: true }),
    phone: { tabs: ANSWER_TABS, composer: "" },
  });

  Object.assign(M.STATES, {
    "AI edit: Answering": editAnswering,
    "AI edit: a question": editAsking,
    "AI edit: Ready for PR": editReady,
    "AI edit: Opening the PR": editOpening,
    "AI edit: In review": () => editReview("open"),
    "AI edit: Merged": () => editReview("merged"),
    "Plan on a task: starting": () => taskStarting("#241", [M.user(PLAN)]),
    "Chat on a task: not started": taskNotStarted,
    "Chat on a held task": () => taskStarting("#224", [HELD, WHY], { held: true }),
    "Chat on a held task: answer proposed": heldAnswer,
    "Chat on a held task: Drop proposed": heldDrop,
    "Chat on a held task: answered": heldAnswered,
  });
})();
