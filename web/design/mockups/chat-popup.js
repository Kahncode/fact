// Chats: a chat over the page the person is on (docs/spec/ui-chats.md, A chat over any page): the popup the header's chats
// icon opens from 1024 px, holding the narrow layout's chat; on a phone the same chat fills the window, and Back
// returns to the page.
(() => {
  const M = MK_CHATS;
  const RUN = { screen: "run", state: "Failed", about: "the failed run of #224", glyph: "runs" };
  const TASK = { screen: "task", state: "Ready", about: "#233", glyph: "tasks" };
  const LIST = { screen: "tasks", state: "Queue" };
  const behind = (at) => SCREENS.find((s) => s.id === at.screen);

  /** What a chat was started from; before its first message, × removes it. */
  const about = ({ about: name, glyph }, { fixed = true } = {}) =>
    `<div class="fx-about">${icon(glyph)}<span>About ${fixed ? `<a href="#"${go(glyph === "runs" ? "run" : "task")}>${name}</a>` : `<b>${name}</b>`}</span>${fixed ? "" : btn("", { variant: "ghost", size: "icon-xs", icon: "close", aria: "Do not tell the agent about this page" })}</div>`;

  const RUN_ROWS = [
    M.user("Why did this fail?"),
    M.turn(["The review ran out of turns: it read the whole test suite to judge a one-line fix.", "I can write a task that gives it only the changed files."], { age: "just now", work: M.fold("Worked 38s · read 6 files") }),
  ];
  const BLANK = [`<li>${empty("cups", `What should ${DATA.project} do?`, "Tell me what's on your mind.")}</li>`];
  const fresh = (at) => ({ at, title: "New chat", said: ["queued", "Not started"], rows: BLANK, tabs: false, above: at.about ? about(at, { fixed: false }) : "", composer: M.phoneComposer({}) });
  const ofRun = (at) => ({ at, title: "Why did this run fail?", said: M.SAYS.yourTurn, cost: "$0.11", rows: RUN_ROWS, tabs: false, above: about(RUN), composer: M.phoneComposer({ placeholder: "Message the agent…" }) });
  /** One of the `chat` screen's states, over a page. */
  function drawn(name, at, tab) {
    const s = M.STATES[name]();
    return { at, title: s.head.title, said: s.head.state, cost: s.head.facts?.split(" · ").find((fact) => fact.startsWith("$")), rows: s.rows, tabs: s.phone.tabs, tab: tab ?? s.phone.tab, plan: s.phone.plan, composer: s.phone.composer, above: "" };
  }
  const STATES = {
    Closed: () => ({ at: RUN }),
    "New chat about a run": () => fresh(RUN),
    "New chat from a list": () => fresh(LIST),
    "Your turn": () => ofRun(RUN),
    "On another page": () => ofRun(TASK),
    "Moved and resized": () => ({ ...ofRun(TASK), box: "left:72px;right:auto;top:180px;width:560px;height:480px" }),
    "Over another project": () => ({ ...ofRun(TASK), project: "ledger", above: "" }),
    "Recent chats": () => ({ ...ofRun(TASK), menu: true }),
    "Asks a question": () => drawn("Your turn with a question", RUN),
    "Ready to commit": () => drawn("Ready to commit", TASK),
    "Its plan": () => drawn("Ready to commit", TASK, "Plan"),
    Viewer: () => ({ ...drawn("Viewer", TASK), readOnly: true }),
  };

  const RECENT = [["Why did this run fail?", "waiting", "Your turn"], ["Rename the queue states", "waiting", "Your turn"], ["What is out of date in .fact/?", "running", "Answering"], ["Group runs by workflow", "queued", "Draft"], ["Round the totals once", "waiting", "Your turn", "ledger"]];
  const menu = (open) =>
    `<div class="fx-popover fx-menu" role="menu" aria-label="Recent chats">${RECENT.map(([title, status, word, project]) => `<div class="item${title === open ? " active" : ""}" role="menuitem">${M.small(status)}<span class="t">${title}</span>${project ? `<small class="of">${project}</small>` : ""}<small>${word}</small></div>`).join("")}<div class="sep"></div><div class="item" role="menuitem"${go("home-chats")}>${icon("ai")}All chats</div></div>`;

  const chat = (s) => {
    const body = !s.tabs || (s.tab ?? "Chat") === "Chat" ? M.convo(s.rows) + s.composer : s.plan;
    const top = s.tabs ? `<div class="top">${seg(s.tabs, s.tab ?? "Chat")}</div>` : "";
    return `<div class="mk-fill fx-pchat">${s.above}${top}${body}</div>`;
  };
  const line = (s) => [s.project ? `<span class="of">${s.project}</span>` : DATA.project, s.said[1], s.cost && mono(s.cost)].filter(Boolean).join(" · ");
  function popup(s) {
    const tools = btn(s.project ? `New chat in ${DATA.project}` : "New chat", { size: "sm", icon: "add", disabled: s.readOnly || s.title === "New chat", to: ["chat-popup", "New chat about a run"] }) + btn("", { variant: "ghost", size: "icon-sm", icon: "fullScreen", aria: "Open the chat's page", to: ["chat"] }) + btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close", to: ["chat-popup", "Closed"] });
    const title = `<button class="t" aria-haspopup="menu" aria-expanded="${Boolean(s.menu)}"${go("chat-popup", "Recent chats")}><b>${s.title}${icon("picker")}</b><small>${line(s)}</small></button>`;
    return `<section class="fx-chatpop"${s.box ? ` style="${s.box}"` : ""} role="dialog" aria-label="${s.title}"><header>${title}${tools}${s.menu ? menu(s.title) : ""}</header>${chat(s)}</section>`;
  }

  screen({
    id: "chat-popup",
    area: "Chats",
    name: "A chat over a page",
    note: "From any page, the header's chats icon opens a chat over it, about that page. It follows the person from page to page, into another project too, until they close it; opened again, it is the last chat of the project they are in. It is dragged by its header and resized from its edges. On a phone it fills the window, and Back returns to the page.",
    states: Object.keys(STATES),
    frameFor: (state) => ({ tab: behind(STATES[state]().at).tab }),
    desktop: (state) => {
      const s = STATES[state]();
      return behind(s.at).desktop(s.at.state) + (s.title ? popup(s) : "");
    },
    phone: (state) => {
      const s = STATES[state]();
      return s.title ? chat(s) : behind(s.at).phone(s.at.state);
    },
    narrow: (state) => {
      const s = STATES[state]();
      return s.title ? { back: true, title: s.title, line: line(s), bottomBar: false, newChat: true } : behind(s.at).narrow?.(s.at.state);
    },
  });
})();
