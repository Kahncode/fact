// Improve: an experiment's page (web/src/components/improve/experiment-page.tsx): its description, Run on a task,
// Analyze, Ship and Stop, its numbers, its latest report, the By arm table and the forced runs.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const NAME = "verify_tool";
  const DESCRIPTION = "Give implement a verify tool with trimmed output instead of running checks by hand. Expect fewer turns and checks fixes at the same outcome; watch that review rounds do not rise.";
  const STATES = ["Active, with a report", "Run on a task", "Run on a task refused", "Ship: several variants", "Scoring before the analysis", "Analysis started", "Not analysed yet", "By work type", "Ended", "Member", "Public visitor", "Loading", "Error"];
  const SCORING = "Scoring before the analysis";
  // measure, default, tool, change, interval
  const BUILT_IN = [
    ["Cost per run", "$2.54", "$2.18", "−14%", "−22% to −5%"],
    ["Machine time", "23m 20s", "21m 10s", "−9%", "−18% to +1%"],
    ["Wall time", "41m", "38m", "−7%", "−19% to +6%"],
    ["Human wait", "12m", "12m", "0%", "−15% to +14%"],
    ["Turns", "48", "39", "−19%", "−27% to −10%"],
    ["Step attempts", "9", "8", "−11%", "−20% to 0%"],
    ["Human touches", "1", "1", "0%", "−50% to +50%"],
  ];
  const SCORES = [["code_quality", "0.76", "0.81", "+7%", "+1% to +12%"], ["tests_pass", "1.00", "1.00", "0%", "0% to 0%"]];

  const who = (state) => ({ Member: "member", "Public visitor": "public" })[state] ?? "admin";
  function actions(state) {
    const w = who(state);
    const ended = state === "Ended";
    const ship = state === "Ship: several variants" ? { after: "picker" } : {};
    return I.act("Run on a task", w, { icon: "start", disabled: ended }) + I.chatAct("Analyze", w, { pending: state === "Analysis started", disabled: state === SCORING }) + I.chatAct("Ship", w, { admin: true, disabled: ended, ...ship }) + I.chatAct("Stop", w, { admin: true, disabled: ended });
  }
  const subtitle = (state) => `<span class="stack" style="gap:4px;align-items:flex-start">${state === "Ended" ? chip("queued", "Ended") : chip("running", "Active")}<span style="font-size:14px;line-height:20px;color:var(--ink)">${DESCRIPTION}</span></span>`;

  function tiles(state, phone) {
    const few = state === "Not analysed yet";
    const list = few
      ? [stat("Exposed runs", 7, "5 default, 2 tool"), stat("Cost per run (median, tool)", "$2.20", "−13% vs $2.52"), stat("Succeeded", "100%", "default 80%"), stat("code_quality", "0.80", "default 0.77")]
      : [stat("Exposed runs", 46, "24 default, 22 tool"), stat("Cost per run (median, tool)", "$2.18", "−14% vs $2.54"), stat("Succeeded", "86%", "default 83%"), stat("code_quality", "0.81", "default 0.76")];
    return `<div class="${phone ? "fx-stats2" : "fx-stats6"}" style="${phone ? "" : "grid-template-columns:repeat(4,minmax(0,1fr))"}">${list.join("")}</div>`;
  }

  /** The latest report (`ExperimentReport`): its recommendation, how sure, its summary and body; earlier ones folded. */
  function report(state) {
    if (state === "Not analysed yet") return `<section class="stack">${sectionHead("Latest report")}${empty("coffee", "Not analysed yet", "The jury is still out.")}</section>`;
    const meta = `<span class="cap">directional · 2 days ago · analysis run <a class="fx-link-mono" href="#"${go("run")}>run_01JE</a></span>`;
    const body = `<div class="fx-report"><p style="font-weight:500">With the verify tool, a run costs about 14% less and needs a third fewer checks fixes, at the same outcome.</p><p>Directional: 46 exposed runs, 24 default and 22 tool. Medians compared with bootstrap intervals.</p><ul><li>Turns fell from 48 to 39; the drop is in Implement, where the agent no longer reads full test logs.</li><li>Review rounds did not rise: 1.3 in both arms.</li><li>By work type the gain holds for features; bugs are too few to say.</li></ul><p>Recommendation: continue until each arm has 40 runs.</p></div>`;
    return `<section class="stack">${sectionHead("Latest report")}${card(`<div class="stack" style="gap:8px"><div class="row" style="gap:8px">${chip("running", "Continue")}${meta}</div>${body}</div>`)}<a class="fx-link-mono" href="#" style="font:14px var(--font-sans)">Earlier reports (1)</a></section>`;
  }

  /** The By arm table (`ArmTable`): each measure's median per arm and the change with its 90% interval. */
  function arms(state, phone) {
    const split = state === "By work type" ? "By work type" : "All";
    const head = `<div class="fx-section-h" style="align-items:center"><h4>By arm</h4>${seg(["All", "By work type", "By complexity"], split)}</div>`;
    const row = (r, higher) => [r[0].includes("_") ? mono(r[0]) : r[0], mono(r[1]), mono(r[2]), `${C.change(r[3], higher)} ${muted(`(${r[4]})`)}`];
    if (phone) return head + list([...BUILT_IN, ...SCORES].map((r) => ({ title: r[0], facts: [`default ${mono(r[1])}`, `tool ${mono(r[2])}`, C.change(r[3], r[0].includes("_"))] })));
    const cols = ["Measure", ["default", "num"], ["tool", "num"], `<span class="hint">Change (90% interval)</span>`];
    const rows = split === "All"
      ? [{ group: "Built in" }, ...BUILT_IN.map((r) => row(r)), { group: "Scores" }, ...SCORES.map((r) => row(r, true))]
      : [{ group: "type:feature" }, ...BUILT_IN.slice(0, 4).map((r) => row(r)), { group: "type:bug" }, ...BUILT_IN.slice(0, 4).map((r) => row([r[0], r[1], r[2], "few", ""]).map((c, i) => (i === 3 ? C.change("few") : c)))];
    return head + table(cols, rows);
  }

  /** Forced runs (`ForcedRuns`): the live runs Run on a task started, apart from the arms. */
  function forced(phone) {
    const runs = [["running", "Running", "#241", "A weekly digest of what merged", "$0.84", "—"], ["passed", "Succeeded", "#214", "Retry flaky checks once", "$2.02", "code_quality 0.83"], ["queued", "Finished", "#210", "Tidy the header", "$0.31", "—", true]];
    const note = `<p class="cap">Started with Run on a task, on a task a person picked: no arm or analysis counts them.</p>`;
    const status = (r) => `${chip(r[0], r[1])}${r[6] ? `<span class="cap" style="display:block">Never reached the experiment's code</span>` : ""}`;
    const body = phone
      ? list(runs.map((r) => ({ title: r[3], facts: [dot(r[0]), r[1], mono(r[2]), "tool", mono(r[4]), ...(r[6] ? ["Never reached the experiment's code"] : [])], to: ["run"] })))
      : table(["Status", "Task", "Variant", ["Cost", "num"], "Scores"], runs.map((r) => ({ cells: [status(r), `${taskRef(r[2])} ${r[3]}`, mono("tool"), mono(r[4]), r[5] === "—" ? muted("—") : tag(r[5])], to: ["run"] })));
    return `<section class="stack">${sectionHead("Forced runs", 3)}${body}${note}</section>`;
  }

  /** Run on a task's form, under the header: the task's key, the variant when there are several, and Start. */
  function runForm(state) {
    const refused = state === "Run on a task refused";
    const error = refused ? `<p role="alert" style="margin:0;font-size:14px;color:var(--status-failed)">Could not start the run: gh:acme/atlas#231 has a run going.</p>` : "";
    return `<form class="fx-form" aria-label="Run on a task">${field("gh:owner/repo#12", { label: "Task", value: refused ? "gh:acme/atlas#231" : "gh:acme/atlas#241", mono: true, help: "The task's key, as shown on the task's page. Any open task of the project, ready or not." })}<p class="cap" style="font-size:14px;line-height:20px">This is a live run: it opens a PR and can merge it.</p>${error}<div class="row" style="gap:8px">${btn("Start", { variant: "default", size: "sm", icon: "start" })}${btn("Cancel", { size: "sm" })}</div></form>`;
  }

  function body(state, phone) {
    if (state === "Loading") return loading("Loading the experiment…");
    if (state === "Error") return errorBox(`Could not load experiment ${NAME}.`);
    const form = state.startsWith("Run on a task") ? runForm(state) : "";
    const started = state === "Analysis started" ? `<p role="status" class="cap" style="font-size:14px">Analysis started: its report shows here once recorded.</p>` : "";
    const scoring = state === SCORING ? `<p role="status" class="cap" style="font-size:14px">12 runs left to score. The analysis starts by itself.</p>` : "";
    return `${form}${scoring}${started}${tiles(state, phone)}${report(state)}<section class="stack">${arms(state, phone)}</section>${forced(phone)}`;
  }

  const shipMenu = `<div class="mk-float" style="top:282px;left:533px">${menu([{ group: "Keep the variant" }, { row: ["done", mono("tool")] }, { row: ["done", mono("tool_strict")] }], 256)}</div>`;
  const shipSheet = sheet([{ title: "Keep the variant" }, { row: ["done", "tool"] }, { row: ["done", "tool_strict"] }], "Ship");

  screen({
    id: "improve-experiment",
    area: "Improve",
    name: "Improve: an experiment",
    tab: "Improve",
    note: "One experiment: its arms side by side, what the analysis recommends, and the decision. Ship and Stop open AI edit; Run on a task starts one live run of a variant on a task a person picks.",
    states: STATES,
    desktop: (state) =>
      I.desktop({ view: "Experiments", sub: NAME, subTo: ["improve-experiment"], title: mono(NAME), subtitle: state === "Loading" ? "" : subtitle(state), actions: state === "Loading" || state === "Error" ? "" : actions(state), body: body(state, false), who: who(state) }) +
      (state === "Ship: several variants" ? shipMenu : "") + (state === "Member" ? I.why("member", true) : ""),
    phone: (state) => {
      const top = state === "Loading" ? "" : `${subtitle(state)}<div class="row" style="gap:8px">${actions(state)}</div>`;
      return I.phone({ view: "Experiments", title: mono(NAME), body: top + body(state, true), who: who(state), detail: true }) + (state === "Ship: several variants" ? shipSheet : "");
    },
    narrow: () => ({ back: true, title: NAME, line: "Experiments" }),
  });
})();
