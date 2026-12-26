// Improve: the Scorers view (web/src/components/improve/scorers-view.tsx): the project's scorers in .fact/scorers/,
// each with its scores, what asks for it, its sample, the runs it scored and its cost; Score past runs and New scorer.
(() => {
  const I = IMPROVE;
  // name, version, batch, scores, runs as, used by, sample, runs scored, cost
  const SCORERS = [
    ["code_quality", "4f2a9c1", 10, ["Code quality"], "Agent", ["verify_tool", "benchmarks"], "10%", 312, "$18.40"],
    ["tests_pass", "9a03f2e", 20, ["Tests added", "Tests pass"], "Script", ["benchmarks"], "0%", 96, "$0.00"],
  ];
  const STATES = ["Scorers", "A scorer held", "Score past runs menu open", "Scoring started", "Empty", "Loading", "Error", "Member", "Read viewer"];
  const SUB = `Project code in ${mono(".fact/scorers/")} that scores finished runs. Built-in measures need none.`;
  const hint = (h) => `<span class="hint">${h}</span>`;
  const score = (who) => I.act("Score past runs", who, { size: "sm", icon: "scorer", after: "picker" });

  const needsYou = chip("waiting", "Needs you");
  function rows(who, held) {
    const cols = ["Scorer", "Scores", "Runs as", hint("Used by"), [hint("Sample"), "num"], ["Runs scored", "num"], ["Cost (30 d)", "num"], ""];
    const row = (s) => [`<div class="stack" style="gap:2px"><span class="row" style="gap:8px"><b style="font:500 14px var(--font-mono)">${s[0]}</b>${s[0] === held ? needsYou : ""}</span><span class="cap">version ${mono(s[1])} · ${s[2]} runs a batch</span></div>`, s[3].map((n) => tag(n)).join(" "), s[4], s[5].map((n) => tag(n, true)).join(" "), mono(s[6]), mono(s[7]), mono(s[8]), `<div style="text-align:right">${score(who)}</div>`];
    return table(cols, SCORERS.map((s) => ({ cells: row(s), to: ["improve-scorer", s[0] === held ? "Held" : "Scores"] })));
  }
  const listRows = (who, held) => list(SCORERS.map((s) => ({ title: mono(s[0]), facts: [...(s[0] === held ? [needsYou] : []), s[4], `scores ${s[3].join(", ")}`, `sample ${s[6]}`, `${s[7]} runs scored`, mono(s[8]), score(who)], to: ["improve-scorer", s[0] === held ? "Held" : "Scores"] })));

  function body(state, phone) {
    const who = I.viewer(state);
    if (state === "Empty") return empty("folder", "No scorers yet", "Nobody is keeping score.", phone ? "section" : "page");
    if (state === "Loading") return loading("Loading the scorers…");
    if (state === "Error") return errorBox("Could not load the scorers: the API did not answer.");
    const started = state === "Scoring started" ? callout("neutral", "time", `${mono("code_quality")} will score 214 runs that ended in the last 30 days, in batches of 10, behind the ready tasks.`) : "";
    const held = state === "A scorer held" ? "code_quality" : "";
    return started + (phone ? listRows(who, held) : rows(who, held));
  }
  const ranges = menu([{ group: "Score the runs that ended in" }, { row: ["", "The last 7 days"] }, { row: ["", "The last 30 days"], active: true }, { row: ["", "The last 90 days"] }], 256);
  const action = (who) => I.chatAct("New scorer", who, { variant: "default", admin: true });

  screen({
    id: "improve-scorers",
    area: "Improve",
    name: "Improve: Scorers",
    tab: "Improve",
    note: "Scorers are project code that score finished runs, a batch at a time. Experiments and benchmarks ask for them; Score past runs scores a recent range. A scorer whose task is held needs you: its page releases it.",
    states: STATES,
    desktop: (state) =>
      I.desktop({ view: "Scorers", title: "Scorers", subtitle: SUB, actions: action(I.viewer(state)), body: body(state, false), who: I.viewer(state) }) +
      (state === "Score past runs menu open" ? `<div class="mk-float" style="top:344px;right:44px">${ranges}</div>` : "") +
      I.why(I.viewer(state), true),
    phone: (state) => {
      const sheetHtml = state === "Score past runs menu open" ? sheet([{ title: "Score the runs that ended in" }, { row: ["time", "The last 7 days"] }, { row: ["time", "The last 30 days"] }, { row: ["time", "The last 90 days"] }], "Score past runs") : "";
      return I.phone({ view: "Scorers", title: "Scorers", actions: action(I.viewer(state)), body: body(state, true), who: I.viewer(state) }) + sheetHtml;
    },
  });
})();
