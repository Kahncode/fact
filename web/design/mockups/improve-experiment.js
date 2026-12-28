// Improve: an experiment's page (web/src/components/improve/experiment-page.tsx): Analyze and Run on a task in its header,
// its description, its latest report with Ship and Drop, the By arm table, its comparisons and the forced runs.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const NAME = "verify_tool";
  const DESCRIPTION = "Give implement a verify tool with trimmed output instead of running checks by hand. Expect fewer turns and checks fixes at the same outcome; watch that review rounds do not rise.";
  const STATES = ["Active, with a report", "Report open", "Several variants", "Run on a task", "Run on a task refused", "Ship: several variants", "Scoring before the analysis", "Analysis started", "Not analysed yet", "By work type", "Ended", "Member", "Public visitor", "Loading", "Error"];
  const SCORING = "Scoring before the analysis";
  const UNSURE = "no clear change", FEW = "too few runs";
  // measure, default, tool, its change
  const BUILT_IN = [
    ["Succeeded", "83%", "86%", UNSURE],
    ["Cost per run", "$2.54", "$2.18", "−14%"],
    ["Machine time", "23m 20s", "21m 10s", UNSURE],
    ["Wall time", "41m 00s", "38m 00s", UNSURE],
    ["Human wait", "12m 00s", "12m 00s", UNSURE],
    ["Turns", "48", "39", "−19%"],
    ["Step attempts", "9", "8", "−11%"],
    ["Human touches", "1", "1", UNSURE],
  ];
  const SCORES = [["Code quality", "0.76", "0.81", "+7%"], ["CI fixes", "1", "1", UNSURE]];
  // the same for `tool_strict`, beside `tool`: its value, its change
  const STRICT = { Succeeded: ["61%", "−22%"], "Cost per run": ["$1.92", "−24%"], "Machine time": ["29m 40s", "+27%"], "Code quality": ["0.69", "−9%"] };
  const several = (state) => state === "Several variants" || state === "Ship: several variants";

  const who = (state) => ({ Member: "member", "Public visitor": "public" })[state] ?? "admin";
  /** The header (`DetailHeader`): Analyze is the main action; Ship and Drop are beside the report. */
  function head(state, phone) {
    const w = who(state);
    const ended = state === "Ended";
    const n = state === "Not analysed yet" ? [["default", 5], ["tool", 2]] : [["default", 24], ["tool", 22], ...(several(state) ? [["tool_strict", 18]] : [])];
    const exposed = `<span class="cap" style="font-size:14px">${mono(n.reduce((all, arm) => all + arm[1], 0))} exposed runs: ${n.map(([arm, runs]) => `${mono(arm)} ${runs}`).join(", ")}</span>`;
    const said = { [SCORING]: "12 runs left to score. The analysis starts by itself.", "Analysis started": "Analysis started: its report shows here once recorded." }[state];
    const below = (said ? `<p role="status" class="cap" style="margin:0;font-size:14px">${said}</p>` : "") + (state.startsWith("Run on a task") ? runForm(state) : "");
    return I.head({
      above: "Experiment",
      title: mono(NAME),
      facts: (ended ? chip("queued", "Ended", { sm: false }) : chip("running", "Active", { sm: false })) + exposed,
      main: I.chatAct("Analyze", w, { variant: "default", disabled: state === SCORING }),
      more: I.chatAct("Chat", w, { to: ["chat", "Experiment's chat: Drop proposed"] }) + I.act("Compare", w, { icon: "compare", disabled: ended, to: ["improve-comparisons-new", "From an experiment"] }) + I.act("Run on a task", w, { icon: "start", disabled: ended }),
      below,
      phone,
    });
  }

  /** The latest report (`ExperimentReport`): what it recommends, how sure, its summary, Ship and Drop; the rest on demand. */
  function report(state) {
    const w = who(state);
    const off = { admin: true, size: "sm", disabled: state === "Ended" };
    const decide = I.chatAct("Ship", w, off) + I.chatAct("Drop", w, off);
    const title = sectionHead("Latest report");
    if (state === "Not analysed yet") return `<section class="stack">${title}<div class="stack" style="align-items:center">${empty("coffee", "Not analysed yet", "The jury is still out.")}<div class="row" style="gap:8px">${decide}</div></div></section>`;
    const open = state === "Report open";
    const meta = `<span class="cap">directional · 2 days ago · <a class="fx-link-mono" href="#"${go("run")} style="font:inherit">analysis run</a></span>`;
    const link = (text) => `<a class="fx-link-mono" href="#" style="font:14px var(--font-sans)">${text}</a>`;
    const whole = `<div class="fx-report" style="border-top:1px solid var(--border);padding-top:12px"><p>Directional: 46 exposed runs, 24 default and 22 tool. Medians compared with bootstrap intervals.</p><ul><li>Turns fell from 48 to 39; the drop is in Implement, where the agent no longer reads full test logs.</li><li>Review rounds did not rise: 1.3 in both arms.</li><li>By work type the gain holds for features; bugs are too few to say.</li></ul><p>Recommendation: continue until each arm has 40 runs.</p></div><div style="border-top:1px solid var(--border);padding-top:12px">${link("Report of last week")}</div>`;
    return `<section class="stack">${title}${card(`<div class="stack" style="gap:12px"><div class="row" style="gap:8px">${chip("running", "Continue")}${meta}</div><p style="margin:0;font-weight:500;max-width:72ch">With the verify tool, a run costs about 14% less and needs a third fewer checks fixes, at the same outcome.</p><div class="row" style="gap:8px 12px">${decide}${link(open ? "Hide the report" : "Read the report")}</div>${open ? whole : ""}</div>`)}</section>`;
  }

  /** The By arm table (`ArmTable`): each measure's median per arm, a variant's change under it once it is one. */
  function arms(state, phone) {
    const split = state === "By work type" ? "By work type" : "All";
    const few = state === "Not analysed yet";
    const title = `<div class="fx-section-h" style="align-items:center;flex-wrap:wrap"><h4>By arm</h4>${seg(["All", "By work type", "By complexity"], split)}</div>`;
    const delta = (name, text) => (text === UNSURE || text === FEW ? `<span class="cap">${text}</span>` : SCORES.some((s) => s[0] === name) ? I.plain(text) : C.change(text, name === "Succeeded"));
    /** [value, change] of each variant. */
    const variants = (r) => [["tool", r[2], few || r[4] ? FEW : r[3]], ...(several(state) ? [["tool_strict", ...(STRICT[r[0]] ?? [r[2], UNSURE])]] : [])];
    const note = `<p class="cap">The median of each arm's exposed runs. A change shows once each arm has 5 runs and their 90% intervals no longer overlap.</p>`;
    const value = (name, [, v, text]) => `<div class="stack" style="gap:0;align-items:flex-end">${mono(v)}${delta(name, text)}</div>`;
    const row = (r) => [r[0], mono(r[1]), ...variants(r).map((v) => value(r[0], v))];
    if (phone) return title + list([...BUILT_IN, ...SCORES].map((r) => ({ title: r[0], facts: [`default ${mono(r[1])}`, ...variants(r).map(([arm, v, text]) => `${arm} ${mono(v)} ${delta(r[0], text)}`)] }))) + note;
    const cols = ["Measure", [mono("default"), "num"], [mono("tool"), "num"], ...(several(state) ? [[mono("tool_strict"), "num"]] : [])];
    const rows = split === "All"
      ? [{ group: "Built in" }, ...BUILT_IN.map(row), { group: "Scores" }, ...SCORES.map(row)]
      : [{ group: "feature" }, ...BUILT_IN.slice(1, 5).map(row), { group: "bug" }, ...BUILT_IN.slice(1, 5).map((r) => row([...r, true]))];
    return title + table(cols, rows) + note;
  }

  /** Its comparisons on benchmark tasks, newest first; the ones that ended stay. */
  function comparisons(state, phone) {
    const title = sectionHead("Comparisons", state === "Not analysed yet" ? 0 : 1);
    if (state === "Not analysed yet") return `<section class="stack">${title}<p class="cap">Compare runs the variants on past tasks, with no effect outside the runs.</p></section>`;
    const to = ["improve-comparison", "Finished"];
    const said = "tool costs 14% less and succeeds as often.";
    const body = phone
      ? list([{ title: "tool against default", facts: [chip("passed", "Finished"), `${mono("24 of 24")} runs`, "4 tasks", "5 days ago"], to }])
      : table(["Variants", ["Tasks", "num"], "State", ["Runs done", "num"], "Result", ["Started", "num"]], [{ cells: [`<span class="row" style="gap:4px">${tag("default", true)}${tag("tool", true)}</span>`, mono(4), chip("passed", "Finished"), mono("24 of 24"), said, muted("5 days ago")], to }]);
    return `<section class="stack">${title}${body}</section>`;
  }

  /** Forced runs (`ForcedRuns`): the live runs Run on a task started, apart from the arms. */
  function forced(phone) {
    const runs = [["running", "Running", "#241", "A weekly digest of what merged", "$0.84", "—"], ["passed", "Succeeded", "#214", "Retry flaky checks once", "$2.02", "Code quality 0.83"], ["queued", "Finished", "#210", "Tidy the header", "$0.31", "—", true]];
    const note = `<p class="cap">Started with Run on a task, on a task a person picked: no arm or analysis counts them.</p>`;
    const status = (r) => `${chip(r[0], r[1])}${r[6] ? `<span class="cap" style="display:block">Never reached the experiment's code</span>` : ""}`;
    const body = phone
      ? list(runs.map((r) => ({ title: r[3], facts: [dot(r[0]), r[1], mono(r[2]), "tool", mono(r[4]), ...(r[6] ? ["Never reached the experiment's code"] : [])], to: ["run"] })))
      : table(["Status", "Task", "Variant", ["Cost", "num"], "Scores"], runs.map((r) => ({ cells: [status(r), `${taskRef(r[2])} ${r[3]}`, mono("tool"), mono(r[4]), r[5] === "—" ? muted("—") : `<span class="cap">${r[5]}</span>`], to: ["run"] })));
    return `<section class="stack">${sectionHead("Forced runs", 3)}${body}${note}</section>`;
  }

  /** Run on a task's form, under the header: the task's key, the variant when there are several, and Start. */
  function runForm(state) {
    const refused = state === "Run on a task refused";
    const error = refused ? actionError("Could not start the run: gh:acme/atlas#231 has a run going.") : "";
    return `<form class="fx-form" aria-label="Run on a task">${I.taskPicker({ label: "Task", text: refused ? "gh:acme/atlas#231" : "gh:acme/atlas#241", help: refused ? "Any open task of the project, ready or not." : "A weekly digest of what merged" })}<div class="stack" style="gap:4px"><span class="fx-label">Runner pool</span><div style="display:flex">${select("By priority", { size: "", width: 280 })}</div></div><p class="cap" style="font-size:14px;line-height:20px">This is a live run: it opens a PR and can merge it.</p>${error}<div class="row" style="gap:8px">${btn("Start", { variant: "default", size: "sm", icon: "start" })}${btn("Cancel", { size: "sm" })}</div></form>`;
  }

  function body(state, phone) {
    if (state === "Loading") return loading("Loading the experiment…");
    if (state === "Error") return errorBox(`Could not load experiment ${NAME}: the API did not answer.`);
    return `${head(state, phone)}<p style="margin:0;max-width:72ch">${DESCRIPTION}</p>${report(state)}<section class="stack">${arms(state, phone)}</section>${comparisons(state, phone)}${forced(phone)}`;
  }

  const shipMenu = `<div class="mk-float" style="top:505px;left:339px">${menu([{ group: "Keep the variant" }, { row: ["done", mono("tool")] }, { row: ["done", mono("tool_strict")] }], 256)}</div>`;
  const shipSheet = sheet([{ title: "Keep the variant" }, { row: ["done", "tool"] }, { row: ["done", "tool_strict"] }], "Ship");

  screen({
    id: "improve-experiment",
    area: "Improve",
    name: "Improve: an experiment",
    tab: "Improve",
    note: "One experiment: what the analysis recommends with the decision beside it, then every arm side by side, a change shown only once the runs tell the arms apart. Ship and Drop open a chat that changes .fact/; Compare tries the variants on past tasks first; Run on a task starts one live run of a variant on a task a person picks.",
    states: STATES,
    desktop: (state) =>
      I.desktop({ view: "Experiments", sub: NAME, subTo: ["improve-experiment"], body: body(state, false), who: who(state) }) +
      (state === "Ship: several variants" ? shipMenu : "") + (state === "Member" ? I.why("member", true) : ""),
    phone: (state) => I.phone({ view: "Experiments", body: body(state, true), who: who(state), detail: true }) + (state === "Ship: several variants" ? shipSheet : ""),
    narrow: () => ({ back: true, title: "Experiments", line: "atlas" }),
  });
})();
