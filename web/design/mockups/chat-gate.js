// Chats: a gate's chat (web/src/components/gate-chat/; docs/spec/asking-a-person.md, Talking it through). Chat on the
// gate's card starts the agent at once: what the run asks tops the conversation, the agent says what it would answer,
// and the answer it proposes shows in the panel. The composer's main button sends it, named as on the gate's card.
(() => {
  const M = MK_CHATS;
  const me = DATA.me.name;
  const TASK = DATA.tasks.find((t) => t.key === "#228");
  const PLACEHOLDER = "Message the agent…";

  /** What the run asks, formatted as its agent wrote it: the conversation's first row, whatever comes after. */
  const asks = (html, who = "The run asks") => `<li class="fx-surface fx-asked"><span class="who">${who}</span><div class="fx-prose">${html}</div></li>`;
  const QUESTION = asks(
    `<p><b>The retry budget is per hook in the spec and per delivery in the code. Which one should the PR keep?</b></p><ol><li><b>Per delivery</b>, as the code has it: each delivery gets its own 5 attempts.</li><li><b>Per hook</b>, as <code>design/webhooks.md</code> says: every delivery of a hook shares 5 attempts.</li></ol>`,
  );
  /** What Chat sends with the click, as the person's message; the text typed in the card's field instead, if any. */
  const DEFAULT = "Help me answer this.";
  const HELP = M.user(DEFAULT, { who: me });
  const head = (state, facts = "1 turn · $0.21") => ({ crumbs: `${M.taskCrumbs("#228")} / <a href="#"${go("run", "Waiting at a gate: a choice")}>The run's question</a>`, title: TASK.title, facts, state });
  const YOURS = ["waiting", "Waiting for you"];
  const TABS = [["Chat"], ["Answer"]];

  const FIRST = M.turn(
    [
      "<b>I'd keep it per delivery.</b> The spec's sentence is older than the delivery table. Per hook, one failing endpoint would use up the attempts of every delivery behind it.",
      "The run has written the retries and their tests. It stopped because the spec says otherwise, so the answer also has it fix that sentence.",
      "The answer is ready. Is there a reason you wanted the budget per hook?",
    ],
    { who: "Agent", age: "1 min ago", work: M.fold("Worked 33s · ran 2 commands · read 4 files") },
  );
  const ANSWER = ["Keep the retry budget per delivery, as the code has it.", "In the same PR, fix the sentence of <code>design/webhooks.md</code> that says it is per hook."];

  /** The buttons that send the answer: [label, icon, variant], the main one last. */
  const buttons = (list, size) => list.map(([label, glyph, variant]) => btn(label, { size, variant, icon: glyph })).join("");
  /** The chat once an answer is proposed. o: { rows, send (`buttons`), answer (the panel's), state, facts, phoneTab }. */
  const proposed = (o = {}) => {
    const send = o.send ?? [["Answer", "done", "default"]];
    const answer = o.answer ?? { text: ANSWER };
    return {
      opened: "c-8",
      head: head(YOURS, o.facts),
      rows: o.rows ?? [QUESTION, HELP, FIRST],
      composer: M.composer({ placeholder: PLACEHOLDER, discard: false, model: false, after: buttons(send) }),
      panel: M.answer(answer),
      phone: { tabs: TABS, tab: o.phoneTab, plan: M.phoneAnswer(answer, buttons(send)), composer: M.phoneComposer({ placeholder: PLACEHOLDER, model: false, sendPrimary: false, commit: buttons(send, "sm") }) },
    };
  };

  /** Chat was just clicked, which sent its default message; what the person sends now goes into its first turn. */
  const starting = (rows, now, seconds) => ({
    opened: "c-8",
    head: head(["running", now, true], ""),
    rows: [QUESTION, HELP, ...rows, M.live(now, seconds, { who: "Agent" })],
    composer: M.composer({ placeholder: rows.length ? PLACEHOLDER : M.BEFORE, discard: false, pauseOff: true, model: false, sendPrimary: true, sendOff: true }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ placeholder: rows.length ? PLACEHOLDER : M.BEFORE, model: false, commit: "" }) },
  });
  /** Its page opened by a link before anyone clicked Chat: nothing runs, the default message waits in the field. */
  const notStarted = () => ({
    ...starting([], "", ""),
    head: head(["queued", "Not started"], ""),
    rows: [QUESTION],
    composer: M.composer({ value: DEFAULT, discard: false, pauseOff: true, model: false, sendPrimary: true }),
    phone: { tabs: false, composer: M.phoneComposer({ value: DEFAULT, model: false, commit: "" }) },
  });

  // the agent cannot tell yet: it asks as every chat's agent does, and proposes an answer once it knows
  const ASK = {
    text: "Does any customer already rely on the limit per hook?",
    options: [
      ["No, nobody does", "I'd then keep it per delivery and fix the spec."],
      ["Yes", "I'd then have the run follow the spec, and change the code."],
    ],
  };
  const question = () => ({
    ...starting([], "", ""),
    head: head(YOURS, "1 turn · $0.21"),
    rows: [QUESTION, HELP, M.turn(["The spec's sentence is older than the delivery table, so the code is probably right. One thing the code can't tell me."], { who: "Agent", age: "1 min ago", work: M.fold("Worked 33s · ran 2 commands · read 4 files") })],
    composer: M.composer({ ask: ASK, discard: false, model: false, sendPrimary: true, sendOff: true }),
    phone: { tabs: false, composer: M.phoneComposer({ ask: ASK, model: false, commit: "" }) },
  });

  // a project's own gate, a choice: its two buttons, by the names its workflow gave them, the agent's pick the main one
  const DEPLOY = asks(`<p><b>PR #412 is merged. Deploy it to production?</b></p><p>Staging has run it for 40 minutes: no error, and webhook deliveries take 210 ms, as before.</p>`);
  const choice = () =>
    proposed({
      rows: [DEPLOY, HELP, M.turn(["<b>I'd deploy.</b> Staging looks healthy, and the change can be rolled back: it only adds a column.", "One thing to know: the first retries go out about a minute after the deploy."], { who: "Agent", age: "1 min ago", work: M.fold("Worked 21s · ran 3 commands") })],
      send: [["Don't deploy", "decline", "secondary"], ["Deploy", "approve", "default"]],
      answer: { head: "Your note", label: "Note (optional)", text: ["Watch the delivery errors for 10 minutes after the deploy."] },
    });

  // the talk ends with giving up: the one button is Stop the run, and the panel holds the reason
  const stop = () =>
    proposed({
      facts: "2 turns · $0.34",
      rows: [QUESTION, HELP, FIRST, M.user("We are replacing webhooks next month. It isn't worth it.", { who: me }), M.turn(["Then I'd stop the run: nothing is merged yet, and its branch stays if you change your mind."], { who: "Agent", age: "just now", work: M.fold("Worked 8s") })],
      send: [["Stop the run", "stop", "destructive"]],
      answer: { head: "Reason", label: "Reason", text: ["Webhooks are replaced next month, so retries are not worth finishing."] },
    });

  // the person asked for new work too: the panel is the plan's, the answer above it, and Commit plan sends both
  const plan = () => ({
    ...proposed(),
    head: head(YOURS, "2 turns · $0.64"),
    rows: [
      QUESTION,
      HELP,
      FIRST,
      M.user("Per delivery is fine. But Blocked is the wrong word in the queue: plan that change too.", { who: me }),
      M.turn(["The plan is complete: two tasks for the queue's words and the spec renamed. Committing it also answers the run."], { who: "Agent", age: "just now", work: M.fold("Worked 1 min 12s · ran 6 commands · edited 2 files") }),
    ],
    composer: M.composer({ placeholder: PLACEHOLDER, model: false, after: M.commit({ ready: true, count: "2 + 3" }) }),
    panel: M.gatePlan(ANSWER),
    phone: { tabs: [["Chat"], ["Plan", 5]], composer: M.phoneComposer({ placeholder: PLACEHOLDER, model: false, sendPrimary: false, commit: btn(`Commit plan ${mono("2 + 3")}`, { size: "sm", variant: "default", icon: "done" }) }) },
  });

  const answered = () => ({
    ...proposed(),
    head: head(["passed", "Answered"]),
    rows: [QUESTION, HELP, FIRST, M.action("done", "Answered", [["ok", "Sent your answer"], ["ok", `The run goes on: <a href="#"${go("run")}>open it</a>`]])],
    composer: "",
    panel: M.answer({ text: ANSWER, sent: true }),
    phone: { tabs: TABS, composer: "" },
  });

  Object.assign(M.STATES, {
    "Gate's chat: starting": () => starting([], "Getting ready", "6s"),
    "Gate's chat: a message before its first turn": () => starting([M.user("I'd rather keep the spec as it is. What would per hook break?", { who: me })], "Thinking", "3s"),
    "Gate's chat: a question": question,
    "Gate's chat": () => proposed(),
    "Gate's chat: editing the answer": () => proposed({ answer: { text: ANSWER, editing: true }, phoneTab: "Answer" }),
    "Gate's chat: a choice": choice,
    "Gate's chat: stop": stop,
    "Gate's chat: plan": plan,
    "Gate's chat: answered": answered,
    "Gate's chat: not started": notStarted,
  });
})();
