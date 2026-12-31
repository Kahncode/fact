// Chats: what this session added to a planning chat's states: its questions looked back at and folded, dictation, what the
// commit button names, a plan with a `.fact/` change, and the cards of the other chats that are ready
// (docs/spec/ui-chats.md, Questions, Dictation; docs/spec/notifications.md, While fact is in front).
(() => {
  const M = MK_CHATS;
  const { waiting, committed, ASKED, DONE, ASK, head, PUSHED } = M.planning;
  const MORE = "Ask for a change to the plan…";

  /** One card per chat whose turn it is, over the page: pressed, it opens the chat. */
  const READY = [
    ["Retry webhook deliveries", DATA.project, M.SAYS.yourTurn, "Gate's chat"],
    ["What is out of date in .fact/?", "ledger", M.SAYS.readyForPr, "AI edit: Ready for PR"],
  ];
  const card = ([title, project, [status, word], to]) =>
    `<div class="fx-ready"${go("chat", to)}>${icon("ai")}<span class="t"><span class="h"><b>${title}</b><small>${project}</small></span><span class="m">${M.small(status)}${word}</span></span>${btn("", { variant: "ghost", size: "icon-xs", icon: "close", aria: `Dismiss ${title}` })}</div>`;
  const cards = (list) => `<div class="fx-readies" role="status" aria-label="Chats ready for you">${list.map(card).join("")}</div>`;

  const FACT = [".fact/workflows/standard.py", "+2 −0", ["@@ -12,2 +12,4 @@ def standard(task):", "     yield implement(task)", "+    # the queue's words are checked against the glossary", "+    yield check_words(task)", "     yield review(task)"]];
  const BOTH = [...DONE, M.user("Have the workflow check the words too."), M.edited([[FACT[0], FACT[1]]]), M.turn(["Done: the standard workflow now checks the queue's words, in a PR of its own. The three tasks stay as they were."], { age: "just now", work: M.fold("Worked 44s · ran 3 commands · edited 1 file") })];
  const both = () => {
    const state = waiting(BOTH, { ready: true, label: "Commit 3 tasks + PR", plain: true, facts: "3 turns · $1.12", placeholder: MORE });
    return { ...state, panel: M.plan({ tab: ".fact/", live: "done", changes: FACT }), phone: { ...state.phone, plan: M.phonePlan(FACT) } };
  };
  const bothDone = () => {
    const state = committed();
    const steps = [PUSHED, ["ok", `<a href="#">Merged #418</a>`], ["ok", "Created 2 tasks and edited 1"], ["ok", `<a href="#">Opened #419</a>`]];
    const composer = { placeholder: "Ask for a change to this PR…", sendPrimary: false };
    return {
      ...state,
      head: head(M.SAYS.inReview, "3 turns · $1.15"),
      rows: [...BOTH, M.action("done", "Plan committed", steps), M.prCard("Check the queue's words against the glossary", 419)],
      composer: M.composer({ ...composer, discard: false, pause: false }),
      panel: M.plan({ tab: ".fact/", created: true, changes: FACT }),
      phone: { ...state.phone, plan: M.phonePlan(FACT), composer: M.phoneComposer({ ...composer, more: false, commit: "" }) },
    };
  };
  const specAlone = () => {
    const state = waiting(DONE, { ready: true, label: "Commit spec", facts: "2 turns · $0.86", placeholder: MORE });
    return { ...state, panel: M.plan({ tab: "Spec", live: "done", specAlone: true }), phone: { ...state.phone, tabs: [["Chat"], ["Plan"]] } };
  };

  const SAID = "Rename Blocked to Waiting on the board, but";
  const REFUSED = `<p class="err" role="alert">The microphone was refused: allow it for this site in your browser to dictate.</p>`;
  Object.assign(M.STATES, {
    "Your turn: back on an answered question": () => waiting(ASKED, { ask: { ...ASK, picked: 0 } }),
    "Your turn: the question folded": () => waiting(ASKED, { ask: { ...ASK, folded: true } }),
    Dictating: () => waiting(ASKED, { value: SAID, listening: "0:12" }),
    "Dictating: microphone refused": () => waiting(ASKED, { line: REFUSED }),
    "Ready to commit: spec alone": specAlone,
    "Ready to commit: tasks and a .fact/ change": both,
    "Plan committed, its PR in review": bothDone,
    "Other chats are ready": () => ({ ...waiting(ASKED), overlay: cards(READY), phoneOverlay: cards(READY) }),
  });
})();
