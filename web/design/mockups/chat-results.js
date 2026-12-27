// Chats: a chat on results (docs/spec/experiments.md, A chat on the results): on a comparison, an experiment or a
// benchmark task. It starts as a discussion; the agent may propose an ending, which the composer's main button does.
// Ship, Try on live runs and Drop go on in the same chat, changing `.fact/`, and end with Open PR as an AI edit does.
(() => {
  const M = MK_CHATS;
  const me = DATA.me.name;
  const YOURS = ["waiting", "Waiting for you"];
  const PLACEHOLDER = "Message the agent…";
  const TABS = [["Chat"], ["Answer"]];
  const crumbs = (to, name) => `<a href="#"${go("improve")}>Improve</a> / <a href="#"${go(to)}>${name}</a>`;
  const ABOUT = {
    comparison: { crumbs: crumbs("improve-comparison", "Comparison"), title: "sonnet and haiku against default" },
    experiment: { crumbs: crumbs("improve-experiment", "Experiment"), title: "short_plan" },
    task: { crumbs: crumbs("improve-benchmark", "Benchmark task"), title: "Retry flaky checks once" },
  };
  const said = (paras, age, work) => M.turn(paras, { who: "Agent", age, work: M.fold(work) });
  const ask = (text) => M.user(text, { who: me });

  /** A chat with no ending proposed: it is a discussion, and may stay one. */
  const talk = (about, state, facts, rows, o = {}) => ({
    opened: "c-13",
    head: { ...ABOUT[about], facts, state },
    rows,
    composer: M.composer({ placeholder: o.placeholder ?? PLACEHOLDER, pauseOff: o.busy, model: false, sendPrimary: true, sendOff: true }),
    panel: "",
    phone: { tabs: false, composer: M.phoneComposer({ model: false, placeholder: o.placeholder ?? PLACEHOLDER, commit: "" }) },
  });
  /** An ending proposed: the panel says what it does, the button beside Send does it. button: [label, icon, variant]. */
  const proposed = (about, facts, rows, answer, [label, glyph, variant = "default"]) => ({
    ...talk(about, YOURS, facts, rows),
    composer: M.composer({ placeholder: PLACEHOLDER, model: false, after: btn(label, { variant, icon: glyph }) }),
    panel: M.answer({ ...answer, fixed: true }),
    phone: { tabs: TABS, composer: M.phoneComposer({ model: false, placeholder: PLACEHOLDER, sendPrimary: false, commit: btn(label, { size: "sm", variant, icon: glyph }) }) },
  });

  const HELP = ask("Help me decide what to do with these results.");
  const WHY = ask("Why did haiku fail on the flaky checks task?");
  const FAILED = said(["All 3 of haiku's reviews passed a retry that swallowed the first failure's log. The checks caught it later, twice too late to fix in the run.", "sonnet and the default both asked for the log in their first review."], "4 min ago", "Worked 38s · read 6 transcripts");
  const starting = () => talk("comparison", ["running", "Getting ready", true], "", [HELP, M.live("Getting ready", "6s", { who: "Agent" })], { placeholder: M.BEFORE, busy: true });
  const discussing = () => talk("comparison", YOURS, "2 turns · $0.38", [HELP, said(["sonnet is the best of the three: 35% cheaper, and it succeeds as often as the default.", "I would try it on live runs next. Anything you want to look into first?"], "6 min ago", "Worked 24s · read the report"), WHY, FAILED]);

  const TRY = ["Give <code>sonnet</code> 20% of the live runs that review, and leave <code>default</code> the rest.", "It changes one line of <code>.fact/project.yaml</code>, in a PR you review."];
  const TRY_ROWS = [ask("Try sonnet on live runs."), said(["20% gives about 4 sonnet runs a day here, enough to compare in 10 days or so. haiku stays at 0.", "Shall I make the change?"], "1 min ago", "Worked 19s · ran 2 commands")];
  const tryLive = () => proposed("comparison", "1 turn · $0.17", TRY_ROWS, { head: "Try on live runs", text: TRY }, ["Try on live runs", "runs"]);
  const CHANGE = { path: ".fact/project.yaml", stat: "+1 −1", lines: ["@@ -31,5 +31,5 @@ experiments:", "   sonnet_review:", "     variants:", "       default: {}", "-      sonnet: { probability: 0 }", "+      sonnet: { probability: 0.2 }", "       haiku: { probability: 0 }"] };
  const changed = () => ({
    ...talk("comparison", YOURS, "2 turns · $0.29", [...TRY_ROWS, M.action("done", "Try on live runs", [["ok", "Told the agent to go on"]]), M.edited([[CHANGE.path, CHANGE.stat]]), said(["sonnet now takes 20% of the live runs. The project's checks pass.", "Open the PR when it reads right to you."], "just now", "Worked 31s · ran 3 commands · edited 1 file")]),
    composer: M.composer({ placeholder: "Ask for another change…", model: false, after: M.commit({ label: "Open PR", glyph: "pr", ready: true }) }),
    panel: M.edit({ live: "done", ...CHANGE }),
    phone: { tabs: [["Chat"], ["Changes", 1]], composer: M.phoneComposer({ model: false, placeholder: "Ask for another change…", sendPrimary: false, commit: btn("Open PR", { size: "sm", variant: "default", icon: "pr" }) }) },
  });

  const MORE_ROWS = [ask("Run more."), said(["With 1 run each, one lucky run decides everything. 3 runs each would tell sonnet from the default.", "haiku is far enough behind that I would leave it out, which saves 6 runs."], "just now", "Worked 15s")];
  const more = () => proposed("comparison", "1 turn · $0.12", MORE_ROWS, { head: "Run more", text: ["Go from 1 to 3 runs each for <code>default</code> and <code>sonnet</code>, on the same 3 tasks.", "12 runs, about $21."] }, ["Run more: 12 runs", "start"]);
  const moreStarted = () => ({ ...talk("comparison", ["passed", "Answered"], "1 turn · $0.12", [...MORE_ROWS, M.action("done", "Run more", [["ok", `Queued 12 runs: <a href="#"${go("improve-comparison", "Running")}>open the comparison</a>`]])]), composer: "", phone: { tabs: false, composer: "" } });

  const drop = () => proposed("experiment", "1 turn · $0.14", [ask("Drop this experiment."), said(["40 and 38 runs show no difference in cost, time or success. A shorter plan buys nothing here.", "I would remove the experiment and keep the default."], "just now", "Worked 17s · read the report")], { head: "Drop", text: ["Remove <code>short_plan</code> from <code>.fact/project.yaml</code>, and the branch of the workflow that reads it, in a PR you review.", "Its runs and reports stay."] }, ["Drop", "drop", "destructive"]);
  const compare = () => proposed("task", "2 turns · $0.33", [ask("Why did the last run fail?"), said(["Its review asked for a second log format that the task never mentions, and the run used up its attempts.", "The Sonnet review variant did not do that on another task. Comparing it on this one takes 3 new runs."], "just now", "Worked 42s · read 2 transcripts")], { head: "Compare", text: ["<code>sonnet</code> of <code>sonnet_review</code> against <code>default</code> on this task, 3 runs each.", "3 of the 6 runs are done already. The other 3 cost about $5."] }, ["Compare: 3 runs", "compare"]);

  Object.assign(M.STATES, {
    "Comparison's chat: starting": starting,
    "Comparison's chat": discussing,
    "Comparison's chat: Try on live runs proposed": tryLive,
    "Comparison's chat: changing .fact/": changed,
    "Comparison's chat: Run more proposed": more,
    "Comparison's chat: Run more started": moreStarted,
    "Experiment's chat: Drop proposed": drop,
    "Benchmark task's chat: Compare proposed": compare,
  });
})();
