// Chats: one chat in full (web/src/components/chats/open-chat.tsx, plan/session-view.tsx; docs/spec/ui-chats.md,
// Planning view, AI edit; docs/spec/planning-sessions.md): a planning session with its plan, an AI edit ending with its
// PR's card, a gate's chat, a chat on a task. Its states are in chat-states.js and chat-states-more.js, by name.
(() => {
  const M = MK_CHATS;
  const ORDER = [
    "New chat", "New chat: model picker open", "First message sent", "Answering", "Background work", "Your turn with a question",
    "Command menu", "Ready to commit", "Ready to update its task", "Plan: a task opened", "Committing", "Commit failed", "Plan committed", "Draft", "Turn failed",
    "Discard confirm", "Viewer", "AI edit: Answering", "AI edit: Ready for PR", "AI edit: Opening the PR", "AI edit: In review",
    "AI edit: Merged", "Gate's chat: before the first message", "Gate's chat", "Gate's chat: plan", "Gate's chat: answered", "Chat on a task",
    "Chat on a held task", "Chat on a held task: answer proposed", "Chat on a held task: answered", "Loading", "Error",
  ];
  const LOADING = "Loading the planning session…";
  const ERROR = "Could not load #245.";
  const bare = (inner) => `<section class="fx-session" aria-label="Chat"><div class="main">${inner}</div></section>`;

  /** A state of a chat, opened beside the list; on Home its header names its project. */
  M.open = (name, home) => {
    const s = M.STATES[name]();
    return M.session({ head: { ...s.head, home: home ? DATA.project : undefined }, rows: s.rows, composer: s.composer, panel: s.panel });
  };

  function desktop(state) {
    if (state === "Loading") return M.view(M.chatList({ opened: "c-12" }), bare(loading(LOADING, { page: true })));
    if (state === "Error") return M.view(M.chatList({ opened: "c-12" }), bare(`<div style="padding-top:24px">${errorBox(ERROR)}</div>`));
    const s = M.STATES[state]();
    return M.view(M.chatList({ opened: s.opened, readOnly: state === "Viewer" }), M.open(state)) + (s.overlay ?? "");
  }

  function phone(state) {
    if (state === "Loading") return loading(LOADING, { page: true });
    if (state === "Error") return errorBox(ERROR);
    const s = M.STATES[state]();
    const p = s.phone;
    return M.phoneChat({ title: s.head.title, state: s.head.state, tabs: s.panel ? p.tabs : null, tab: p.tab, rows: s.rows, plan: p.plan, composer: p.composer, overlay: p.overlay ?? s.phoneOverlay ?? "" });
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
    narrow: () => M.narrow(),
  });
})();
