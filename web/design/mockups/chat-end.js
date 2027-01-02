// Chats: a chat that only answered a question (docs/spec/planning-sessions.md, End chat): its agent offers End chat, in
// Commit plan's place; the person finds it in ⋯ without the offer; once ended, it takes a follow-up as after a commit.
(() => {
  const M = MK_CHATS;
  const TITLE = "Do we need an app or just a token?";
  const PLACEHOLDER = "Message the agent…";
  const ROWS = [
    M.user("Do we need an app or just a token?"),
    M.turn(["You need the App. A token acts as one person, and its PRs would be theirs: nobody else could approve them.", "Nothing is left to do here. The <b>End chat</b> button ends the chat."], { age: "2 min ago", work: M.fold("Worked 21s · read 2 files") }),
  ];
  const head = (state) => ({ crumbs: M.taskCrumbs(), title: TITLE, facts: "1 turn · $0.09", state });
  const endBtn = (size) => btn("End chat", { variant: "default", icon: "done", size });

  const offered = () => ({
    head: head(M.SAYS.yourTurn),
    rows: ROWS,
    composer: M.composer({ model: "closed", placeholder: PLACEHOLDER, end: true, after: endBtn() }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ placeholder: PLACEHOLDER, sendPrimary: false, commit: endBtn("sm") }) },
  });
  const inMenu = () => ({
    ...offered(),
    rows: [ROWS[0], M.turn(["You need the App. A token acts as one person, and its PRs would be theirs: nobody else could approve them."], { age: "2 min ago", work: M.fold("Worked 21s · read 2 files") })],
    composer: M.composer({ model: "closed", placeholder: PLACEHOLDER, end: true, moreOpen: true, sendPrimary: true, after: M.commit() }),
    phone: { tabs: false, composer: M.phoneComposer({ placeholder: PLACEHOLDER }), overlay: M.moreSheet(false, { end: true }) },
  });
  const ended = () => ({
    head: head(["passed", "Ended"]),
    rows: ROWS,
    composer: M.composer({ discard: false, pause: false, placeholder: "Ask for a follow-up…", sendPrimary: true, beside: split("New chat", { to: ["chat", "New chat"] }) }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ placeholder: "Ask for a follow-up…", more: false, commit: split("New chat", { size: "sm" }) }) },
  });

  Object.assign(M.STATES, { "End chat offered": offered, "End chat in the menu": inMenu, Ended: ended });
})();
