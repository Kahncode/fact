// Chats: one chat in full (web/src/components/chats/open-chat.tsx, plan/chat-page.tsx; docs/spec/ui-chats.md,
// Planning view, AI edit; docs/spec/planning-sessions.md): a planning session with its plan, an AI edit ending with its
// PR's card, a gate's chat, a chat on a task or on results. Its states are in chat-states.js,
// chat-live.js, chat-end.js, chat-states-more.js, chat-files.js, chat-attach.js, chat-requests.js, chat-gate.js and chat-results.js, by name.
(() => {
  const M = MK_CHATS;
  const ORDER = [
    "New chat", "New chat: model picker open", "New chat: no pool can run it", "First message sent", "Answering", "Background work", "Your turn with a question", "Your turn: back on an answered question", "Your turn: the question folded", "Your turn: several options", "Your turn: an open question",
    "Asks to act: consequences", "Asks to act: easy to undo", "Asks to act: another project", "Asks to act: admin, Allow all on", "Allow all actions in the menu",
    "Dictating", "Dictating: microphone refused", "Command menu", "Other chats are ready", "Ready to commit", "Ready to commit: spec alone", "Ready to commit: tasks and a .fact/ change", "Ready to update its task", "Plan: a task opened", "Committing", "Paused", "Commit failed", "Plan committed", "Plan committed, its PR in review", "Draft", "End chat offered", "End chat in the menu", "Ended", "Turn failed",
    "Shows a picture", "Shows a page", "Page full screen", "Shows a text and another file", "Text full screen", "File uploading", "File deleted", "File not shown",
    "Files attached", "Attached file uploading", "Attached file refused", "Message with files",
    "Discard confirm", "Viewer", "AI edit: Answering", "AI edit: a question", "AI edit: Ready for PR", "AI edit: Opening the PR", "AI edit: In review",
    "AI edit: Merged", "Gate's chat: starting", "Gate's chat: a message before its first turn", "Gate's chat: a question", "Gate's chat",
    "Gate's chat: editing the answer", "Gate's chat: a choice", "Gate's chat: stop", "Gate's chat: plan", "Gate's chat: answered", "Gate's chat: not started", "Plan on a task: starting",
    "Chat on a task: not started",
    "Chat on a held task", "Chat on a held task: answer proposed", "Chat on a held task: Drop proposed", "Chat on a held task: answered",
    "Comparison's chat: starting", "Comparison's chat", "Comparison's chat: Try on live runs proposed", "Comparison's chat: changing .fact/",
    "Comparison's chat: Run more proposed", "Comparison's chat: Run more started", "Experiment's chat: Drop proposed", "Benchmark task's chat: Compare proposed", "Loading", "Error",
  ];
  const LOADING = "Loading the planning session…";
  const ERROR = "Could not load #245: the API did not answer.";
  const bare = (inner) => `<section class="fx-session" aria-label="Chat"><div class="main">${inner}</div></section>`;

  /** A state of a chat, opened beside the list; on Home its header names its project. */
  M.open = (name, home) => {
    const s = M.STATES[name]();
    return M.session({ head: { ...s.head, home: home ? DATA.project : undefined }, rows: s.rows, composer: s.composer, panel: s.panel });
  };

  /** The row of a state's open chat, for the list's options: what its header says, with `row`, the parts its state changes. */
  M.openRow = (name) => {
    const s = M.STATES[name]();
    return { opened: s.opened, now: { said: s.head.state, ...s.row } };
  };

  function desktop(state) {
    if (state === "Loading") return M.view(M.chatList({ opened: "c-12" }), bare(loading(LOADING, { page: true })));
    if (state === "Error") return M.view(M.chatList({ opened: "c-12" }), bare(`<div style="padding-top:24px">${errorBox(ERROR)}</div>`));
    const s = M.STATES[state]();
    return M.view(M.chatList({ ...M.openRow(state), readOnly: state === "Viewer" }), M.open(state)) + (s.overlay ?? "");
  }

  function phone(state) {
    if (state === "Loading") return loading(LOADING, { page: true });
    if (state === "Error") return errorBox(ERROR);
    const s = M.STATES[state]();
    const p = s.phone;
    return M.phoneChat({ crumbs: s.head.crumbs, tabs: p.tabs, tab: p.tab, rows: p.rows ?? s.rows, plan: p.plan, composer: p.composer, overlay: p.overlay ?? s.phoneOverlay ?? "" });
  }

  screen({
    id: "chat",
    area: "Chats",
    name: "A chat",
    tab: "Chats",
    note: "One chat with an agent: the conversation, the composer docked under it with every action, and what the session changes or proposes in the panel at the right edge.",
    states: ORDER,
    desktop,
    phone,
    narrow: (state) => M.narrow(M.STATES[state]?.().head),
  });
})();
