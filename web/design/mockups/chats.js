// Chats: the list of chats, a project's and Home's (web/src/routes/chats.tsx, components/chats/; docs/spec/ui-chats.md,
// Chats). The area's files share their parts through MK_CHATS: chat-parts.js (the conversation's rows), chat-composer.js,
// chat-plan.js (the side panel), chat-page.js (the list, the header, the layout), chat-states*.js (a chat's states,
// by name) and chat.js (the `chat` screen, and `MK_CHATS.open`, a state drawn beside the list).
const MK_CHATS = {
  STATES: {},
  /** A chat's states as its row and its header say them (web/src/components/chats/model.ts, CHAT_STATES): [dot, word, pulsing]. */
  SAYS: {
    answering: ["running", "Answering…", true],
    yourTurn: ["waiting", "Your turn"],
    readyToCommit: ["passed", "Ready to commit"],
    committing: ["running", "Committing the plan…", true],
    readyForPr: ["passed", "Ready for PR"],
    openingPr: ["running", "Opening the PR…", true],
    paused: ["paused", "Paused"],
    inReview: ["waiting", "In review"],
    draft: ["queued", "Draft"],
  },
};
(() => {
  const M = MK_CHATS;
  const listOnly = (inner) => `<div class="fx-chatsview"><aside class="fx-chatlist" aria-label="Chats">${inner}</aside></div>`;
  const ERROR = "Could not load the chats: the API did not answer.";

  // New chat's own states, on the list: its menu, its main part giving the prompt, and the prompt while no runner is there.
  const STARTS = {
    "New chat: where it runs": { menu: {} },
    "New chat: with your agent remembered": { agent: true, menu: { agent: true } },
    "New chat: no runner connected": { only: true },
    "New chat: the prompt": { agent: true },
  };
  const PROMPTED = {
    "New chat: the prompt": () => agentDialog("New chat"),
    "New chat: no runner connected": () => agentDialog("New chat", "chat", NO_RUNNER),
  };
  // Home's asks for the project first, so its button cannot know yet that fact cannot run the chat
  const startOf = (state, home) => (home && STARTS[state]?.only ? {} : STARTS[state]);

  // The History's states: the chats that ended, a search of them that finds some, one that finds none, and none ended yet.
  const HISTORY = {
    History: {},
    "History: a search": { q: "retry budget" },
    "History: nothing found": { q: "kubernetes", missed: true },
    "History: none ended": { noneEnded: true },
  };

  // The open chat going on by itself, or paused: its row says what its header does; on a phone, the list alone.
  const GOING = { "Committing the plan": "Committing", "Opening the PR": "AI edit: Opening the PR", Paused: "Paused" };

  /** The desktop page of each state: the list, and the chat the tab opened by itself beside it. */
  function desktop(state, home) {
    if (state === "Loading") return listOnly(loading("Loading the chats…"));
    if (state === "Error") return listOnly(errorBox(ERROR));
    if (state === "No chat yet") return M.view(M.chatList({ home, none: true }), M.none());
    if (state === "Your turn") return M.view(M.chatList({ home, filter: "Your turn", opened: "c-8" }), M.open("Gate's chat", home));
    if (state === "Nobody waiting") return M.view(M.chatList({ home, filter: "Your turn", nobody: true, opened: "c-11" }), M.open("Draft", home));
    // the chat open when History was chosen stays; opened at its address, History opens none
    if (state === "History") return M.view(M.chatList({ home, filter: "History", opened: "e-8" }), M.open("Plan committed", home));
    if (HISTORY[state]) return M.view(M.chatList({ home, filter: "History", ...HISTORY[state] }), M.none());
    if (GOING[state]) return M.view(M.chatList({ home, ...M.openRow(GOING[state]) }), M.open(GOING[state], home));
    const picking = state === "New chat: which project";
    const listed = M.chatList({ home, opened: "c-12", picking, start: startOf(state, home) });
    return M.view(listed, M.open("Your turn with a question", home)) + (PROMPTED[state]?.() ?? "");
  }

  const PICK = sheet([{ title: "Which project?" }, { html: '<div class="it"><span>atlas</span></div>' }, { html: '<div class="it"><span>ledger</span></div>' }], "Which project?");
  /** The narrow layout opens on the list, which takes the whole page; nothing opens by itself. */
  function phone(state, home) {
    if (state === "Loading") return loading("Loading the chats…");
    if (state === "Error") return errorBox(ERROR);
    if (state === "No chat yet") return M.phoneList({ home, none: true });
    if (state === "Your turn") return M.phoneList({ home, filter: "Your turn" });
    if (state === "Nobody waiting") return M.phoneList({ home, filter: "Your turn", nobody: true });
    if (HISTORY[state]) return M.phoneList({ home, filter: "History", ...HISTORY[state] });
    if (GOING[state]) return M.phoneList({ home, ...M.openRow(GOING[state]) });
    const { menu: places, ...start } = startOf(state, home) ?? {};
    const over = state === "New chat: which project" ? PICK : PROMPTED[state] ? PROMPTED[state]() : places ? placesSheet(places) : "";
    return M.phoneList({ home, start }) + over;
  }

  screen({
    id: "chats",
    area: "Chats",
    name: "Chats",
    tab: "Chats",
    note: "Every chat of the project not settled yet, newest message first, the open one beside the list. Following and settling them all happens here. History lists those that ended, how each did, and searches what was said in them. New chat runs in fact or gives a prompt for your own agent, as you chose last.",
    states: ["All", ...Object.keys(STARTS), "Your turn", "Nobody waiting", ...Object.keys(GOING), ...Object.keys(HISTORY), "No chat yet", "Loading", "Error"],
    desktop: (state) => desktop(state, undefined),
    phone: (state) => phone(state, undefined),
  });

  screen({
    id: "home-chats",
    area: "Home",
    name: "Home: Chats",
    frame: "home",
    tab: "Chats",
    note: "The chats of every project you can read, each with its project as a tag. New chat asks which project first. History lists those that ended, across the same projects.",
    states: ["All", "New chat: which project", "Your turn", "Nobody waiting", ...Object.keys(GOING), ...Object.keys(HISTORY), "No chat yet", "Loading", "Error"],
    desktop: (state) => desktop(state, true),
    phone: (state) => phone(state, true),
  });
})();
