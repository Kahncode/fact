// Improve: the Experiments view (web/src/components/improve/experiments-view.tsx): active experiments, declared in
// .fact/project.yaml, then ended ones, kept in their runs; New experiment opens AI edit.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  // name, description, arms, exposed, cost change, time change, report [status, label] or null, analysed, active
  const EXPERIMENTS = [
    ["verify_tool", "Give implement a verify tool with trimmed output instead of running checks by hand. Expect fewer turns and checks fixes at the same outcome; watch that review rounds do not rise.", ["default 50%", "tool 50%"], "24 · 22", "−14%", "−9%", ["running", "Continue"], "2 days ago", true],
    ["sonnet_review", "Review with Sonnet instead of Opus. Expect a lower cost per review at the same number of review rounds.", ["default 80%", "sonnet 20%"], "31 · 4", "few", "few", null, "—", true],
    ["deploy_preview", "Open a preview deploy after Implement, so review reads the running page. Tried on chosen tasks first.", ["default 100%", "preview 0%"], "18 · 0", "few", "few", null, "—", true],
    ["short_plan", "Plan in one paragraph instead of a list. Expect a shorter plan step at the same outcome.", ["default 50%", "short 50%"], "40 · 38", "−3%", "+2%", ["failed", "Stop"], "3 weeks ago", false],
  ];
  const STATES = ["Experiments", "Empty", "Loading", "Error", "Member", "Read viewer"];
  const SUB = "Changes tried on a share of live runs, beside the runs that kept the default.";
  const hint = (h) => `<span class="hint">${h}</span>`;
  const to = (e) => ["improve-experiment", e[8] ? (e[6] ? "Active, with a report" : "Not analysed yet") : "Ended"];
  const report = (e) => (e[6] ? chip(e[6][0], e[6][1]) : muted("Not analysed yet"));

  function rows() {
    const cols = ["Experiment", "Arms", [hint("Exposed runs"), "num"], [hint("Cost (median)"), "num"], ["Machine time", "num"], "Latest report", ["Analysed", "num"]];
    const row = (e) => ({ cells: [`<div class="stack" style="gap:2px;max-width:60ch"><b style="font:500 14px var(--font-mono)">${e[0]}</b><span class="cap">${e[1]}</span></div>`, `<span class="row" style="gap:4px;flex-wrap:nowrap">${e[2].map((a) => tag(a, true)).join("")}</span>`, mono(e[3]), C.change(e[4]), C.change(e[5]), report(e), muted(e[7])], to: to(e) });
    return table(cols, [{ group: "Active" }, ...EXPERIMENTS.filter((e) => e[8]).map(row), { group: "Ended" }, ...EXPERIMENTS.filter((e) => !e[8]).map(row)]);
  }
  const listRows = () =>
    list(EXPERIMENTS.map((e) => ({ title: mono(e[0]), facts: [e[8] ? dot("running") : dot("queued"), e[8] ? "Active" : "Ended", `${e[3]} runs`, `cost ${C.change(e[4])}`, e[6] ? e[6][1] : "Not analysed yet"], to: to(e) })));

  const body = (state, phone) =>
    ({ Empty: () => empty("seedling", "No experiments yet", "Got a hunch?", phone ? "section" : "page"), Loading: () => loading("Loading the experiments…"), Error: () => errorBox("Could not load the experiments.") })[state]?.() ?? (phone ? listRows() : rows());
  const action = (who) => I.act("New experiment", who, { variant: "default", icon: "ai", admin: true });

  screen({
    id: "improve-experiments",
    area: "Improve",
    name: "Improve: Experiments",
    tab: "Improve",
    note: "Changes tried on a share of live runs beside the default, each with its arms, its exposed runs, how the variant's cost and time compare, and its latest report.",
    states: STATES,
    desktop: (state) => I.desktop({ view: "Experiments", title: "Experiments", subtitle: SUB, actions: action(I.viewer(state)), body: body(state, false), who: I.viewer(state) }) + I.why(I.viewer(state), true),
    phone: (state) => I.phone({ view: "Experiments", title: "Experiments", actions: action(I.viewer(state)), body: body(state, true), who: I.viewer(state) }),
  });
})();
