// Improve: the Experiments view (web/src/components/improve/experiments-view.tsx): active experiments, declared in
// .fact/project.yaml, then ended ones, kept in their runs; New experiment opens AI edit.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const UNSURE = "no clear change", FEW = "too few runs";
  // name, description, arms, exposed, cost change, time change, report [status, label] or null, analysed, active
  const EXPERIMENTS = [
    ["verify_tool", "Give implement a verify tool with trimmed output instead of running checks by hand. Expect fewer turns and checks fixes at the same outcome; watch that review rounds do not rise.", ["default 50%", "tool 50%"], "24 · 22", "−14%", UNSURE, ["running", "Continue"], "2 days ago", true],
    ["sonnet_review", "Review with Sonnet instead of Opus. Expect a lower cost per review at the same number of review rounds.", ["default 60%", "sonnet 20%", "haiku 20%"], "31 · 12 · 9", [["sonnet", "−35%"], ["haiku", "−61%"]], [["sonnet", UNSURE], ["haiku", "+29%"]], null, "—", true],
    ["deploy_preview", "Open a preview deploy after Implement, so review reads the running page. Tried on chosen tasks first.", ["default 100%", "preview 0%"], "18 · 0", FEW, FEW, null, "—", true],
    ["short_plan", "Plan in one paragraph instead of a list. Expect a shorter plan step at the same outcome.", ["default 50%", "short 50%"], "40 · 38", UNSURE, UNSURE, ["failed", "Drop"], "3 weeks ago", false],
  ];
  const STATES = ["Experiments", "Empty", "Loading", "Error", "Member", "Read viewer"];
  const SUB = "Changes tried on a share of live runs, beside the runs that kept the default.";
  const hint = (h) => `<span class="hint">${h}</span>`;
  const to = (e) => ["improve-experiment", e[8] ? (e[6] ? "Active, with a report" : "Not analysed yet") : "Ended"];
  const delta = (text) => (text === UNSURE || text === FEW ? `<span class="cap" style="white-space:nowrap">${text}</span>` : C.change(text));
  /** Each variant's change, a line per variant, named when there are several (`MeasureChanges`). */
  const changes = (each) => (typeof each === "string" ? delta(each) : `<div class="stack" style="gap:0;align-items:flex-end">${each.map(([arm, text]) => `<span style="white-space:nowrap"><span class="cap">${arm}</span> ${delta(text)}</span>`).join("")}</div>`);
  const runsOf = (e) => e[3].split(" · ").reduce((all, n) => all + Number(n), 0);
  const report = (e) => (e[6] ? chip(e[6][0], e[6][1]) : muted("Not analysed yet"));

  function rows() {
    const cols = ["Experiment", "Arms", [hint("Exposed runs"), "num"], [hint("Cost"), "num"], ["Machine time", "num"], "Latest report", ["Analysed", "num"]];
    const row = (e) => ({ cells: [`<div class="stack" style="gap:2px;max-width:60ch"><b style="font:500 14px var(--font-mono)">${e[0]}</b><span class="cap">${e[1]}</span></div>`, `<span class="row" style="gap:4px;flex-wrap:nowrap">${e[2].map((a) => tag(a, true)).join("")}</span>`, mono(e[3]), changes(e[4]), changes(e[5]), report(e), muted(e[7])], to: to(e) });
    return table(cols, [{ group: "Active" }, ...EXPERIMENTS.filter((e) => e[8]).map(row), { group: "Ended" }, ...EXPERIMENTS.filter((e) => !e[8]).map(row)]);
  }
  const listRows = () => {
    const item = (e) => ({ title: mono(e[0]), facts: [report(e), `${runsOf(e)} exposed runs`, ...(e[6] ? [e[7]] : [])], to: to(e) });
    const part = (title, each) => `<section class="stack">${sectionHead(title, each.length)}${list(each.map(item))}</section>`;
    return part("Active", EXPERIMENTS.filter((e) => e[8])) + part("Ended", EXPERIMENTS.filter((e) => !e[8]));
  };

  const body = (state, phone) =>
    ({ Empty: () => empty("seedling", "No experiments yet", "Got a hunch?", phone ? "section" : "page"), Loading: () => loading("Loading the experiments…"), Error: () => errorBox("Could not load the experiments: the API did not answer.") })[state]?.() ?? (phone ? listRows() : rows());
  const action = (who) => I.chatAct("New experiment", who, { variant: "default", admin: true });

  screen({
    id: "improve-experiments",
    area: "Improve",
    name: "Improve: Experiments",
    tab: "Improve",
    note: "Changes tried on a share of live runs beside the default, each with its arms, its exposed runs, how each variant's cost and time compare, and its latest report.",
    states: STATES,
    desktop: (state) => I.desktop({ view: "Experiments", title: "Experiments", subtitle: SUB, actions: action(I.viewer(state)), body: body(state, false), who: I.viewer(state) }) + I.why(I.viewer(state), true),
    phone: (state) => I.phone({ view: "Experiments", title: "Experiments", actions: action(I.viewer(state)), body: body(state, true), who: I.viewer(state) }),
  });
})();
