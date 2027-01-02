// Chats: what the agent needs allowed before it acts in fact (`RequestCard`), in the question's place, by how much the action
// weighs; Allow all actions, in `⋯` and under the bar while it is on; and what was done, allowed or denied as rows of the
// conversation (docs/spec/chat-access.md, How it asks; docs/spec/ui-chats.md, A request to act).
(() => {
  const M = MK_CHATS;
  const { waiting, ASKED, head } = M.planning;
  const LINK = (key) => `<a href="#"${go("task")}>${key}</a>`;

  const STOPPED = M.notice(`<span>Stopped the run of ${LINK("#228")} · allowed by Allow all actions</span>`);
  const STARTED = M.notice(`<span>Started a run of ${LINK("#251")} · allowed by you</span>`);
  const DENIED = M.notice(`<span>Start a run of ${LINK("#252")} · denied by you</span>`);
  const TIDY = M.user("The queue's words change with this. Start what is ready, and stop what would conflict.");
  const THINKING = M.live("Thinking", "48s");

  const CONSEQUENCES = { at: 1, of: 2, text: `Stop the run of <a href="#"${go("run")}>#228</a>`, why: "Implement is running, 24 min in. The commits already pushed stay on the branch." };
  const EASY = { text: `Change the labels of ${LINK("#250")}`, why: "Adds type:chore. Changing labels will not ask again in this chat.", allow: "Allow in this chat" };
  const PROJECT = { text: `Use the project <a href="#">ledger</a> in this chat`, why: "The agent will read it, and act in it within your role there: member. Its actions ask as they do here." };
  const ADMIN = { text: `Pause the project <a href="#">atlas</a>`, why: "Nothing starts by itself until someone resumes it. Runs already going continue. Admin actions always ask." };

  /** The chat with a request open, or none: `o` is what its composer adds (`request`, `allowAll`, `moreOpen`). */
  function asks(rows, o) {
    const state = waiting([...ASKED, TIDY, ...rows]);
    const composer = M.composer({ model: "closed", sendPrimary: true, after: M.commit(), ...o });
    const phone = { ...state.phone, composer: M.phoneComposer(o), overlay: o.moreOpen ? M.moreSheet(o.allowAll) : "" };
    return { ...state, head: head(M.SAYS.yourTurn), composer, phone };
  }

  Object.assign(M.STATES, {
    "Asks to act: consequences": () => asks([STARTED, DENIED, THINKING], { request: CONSEQUENCES }),
    "Asks to act: easy to undo": () => asks([STARTED, THINKING], { request: EASY }),
    "Asks to act: another project": () => asks([THINKING], { request: PROJECT }),
    "Asks to act: admin, Allow all on": () => asks([STARTED, STOPPED, THINKING], { request: ADMIN, allowAll: true }),
    "Allow all actions in the menu": () => asks([STARTED, DENIED], { moreOpen: true }),
  });
})();
