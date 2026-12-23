// Chats: the list of chats, a project's and Home's (web/src/routes/chats.tsx, components/chats/; docs/spec/ui-chats.md,
// Chats). The area's files share their parts through MK_CHATS: chat-parts.js (the conversation's rows), chat-composer.js,
// chat-plan.js (the side panel), chat-page.js (the list, the header, the layout), chat-states*.js (a chat's states,
// by name) and chat.js (the `chat` screen, and `MK_CHATS.open`, a state drawn beside the list).
const MK_CHATS = { STATES: {} };
(() => {
  const M = MK_CHATS;
  const listOnly = (inner) => `<div class="fx-chatsview"><aside class="fx-chatlist" aria-label="Chats">${inner}</aside></div>`;
  const ERROR = "Could not load the chats: the API did not answer.";

  // New chat's own states, on the list: its menu, its main part giving the prompt, and its menu while no runner is there.
  const STARTS = {
    "New chat: where it runs": { menu: {} },
    "New chat: with your agent remembered": { agent: true, menu: { agent: true } },
    "New chat: no runner connected": { agent: true, menu: { off: NO_RUNNER } },
    "New chat: the prompt": { agent: true },
  };
  const PROMPT = "New chat: the prompt";

  /** The desktop page of each state: the list, and the chat the tab opened by itself beside it. */
  function desktop(state, home) {
    if (state === "Loading") return listOnly(loading("Loading the chats…"));
    if (state === "Error") return listOnly(errorBox(ERROR));
    if (state === "No chat yet") return M.view(M.chatList({ home, none: true }), M.none());
    if (state === "Your turn") return M.view(M.chatList({ home, filter: "Your turn", opened: "c-8" }), M.open("Gate's chat", home));
    if (state === "Nobody waiting") return M.view(M.chatList({ home, filter: "Your turn", nobody: true, opened: "c-11" }), M.open("Draft", home));
    const picking = state === "New chat: which project";
    const listed = M.chatList({ home, opened: "c-12", picking, start: STARTS[state] });
    return M.view(listed, M.open("Your turn with a question", home)) + (state === PROMPT ? agentDialog("New chat") : "");
  }

  const PICK = sheet([{ title: "Which project?" }, { html: '<div class="it"><span>atlas</span></div>' }, { html: '<div class="it"><span>ledger</span></div>' }], "Which project?");
  /** The narrow layout opens on the list, which takes the whole page; nothing opens by itself. */
  function phone(state, home) {
    if (state === "Loading") return loading("Loading the chats…");
    if (state === "Error") return errorBox(ERROR);
    if (state === "No chat yet") return M.phoneList({ home, none: true });
    if (state === "Your turn") return M.phoneList({ home, filter: "Your turn" });
    if (state === "Nobody waiting") return M.phoneList({ home, filter: "Your turn", nobody: true });
    const { agent, menu: places } = STARTS[state] ?? {};
    const over = state === "New chat: which project" ? PICK : state === PROMPT ? agentDialog("New chat") : places ? placesSheet(places) : "";
    return M.phoneList({ home, start: { agent } }) + over;
  }

  screen({
    id: "chats",
    area: "Chats",
    name: "Chats",
    tab: "Chats",
    note: "Every chat of the project not settled yet, newest message first, the open one beside the list. Following and settling them all happens here. New chat runs in fact or gives a prompt for your own agent, as you chose last.",
    states: ["All", ...Object.keys(STARTS), "Your turn", "Nobody waiting", "No chat yet", "Loading", "Error"],
    desktop: (state) => desktop(state, undefined),
    phone: (state) => phone(state, undefined),
  });

  screen({
    id: "home-chats",
    area: "Home",
    name: "Home: Chats",
    frame: "home",
    tab: "Chats",
    note: "The chats of every project you can read, each with its project as a tag. New chat asks which project first.",
    states: ["All", "New chat: which project", "Your turn", "Nobody waiting", "No chat yet", "Loading", "Error"],
    desktop: (state) => desktop(state, true),
    phone: (state) => phone(state, true),
  });
})();
