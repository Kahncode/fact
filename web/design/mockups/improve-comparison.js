// Improve: a comparison's page (docs/spec/benchmarks.md, Comparisons): how far it is, one line per setup (a variant on a pool)
// against the reference, the agent's report with the next step, the same per task, then its runs.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const NAME = "sonnet_review";
  const UNSURE = "no clear change", FEW = "too few runs";
  const GONE = "Public visitor, no longer declared";
  const STATES = ["Waiting", "Running", "Finished", "Report open", "Scoring before the report", "Too few runs", "Two pools", "Different machines", "A variant that never succeeds", "A task left out", "Stop asks first", "Stopped", "Ended early", "Experiment ended", GONE, "More actions sheet", "Member", "Public visitor", "Loading", "Error"];
  const GOING = ["Waiting", "Running", "Stop asks first", "More actions sheet"];
  const NEVER = "A variant that never succeeds", LEFT_OUT = "A task left out", SCORING = "Scoring before the report";
  const who = (state) => ({ Member: "member", "Public visitor": "public", [GONE]: "public" })[state] ?? "admin";
  const halted = (state) => state === "Stopped" || state === "Ended early";
  const going = (state) => GOING.includes(state);

  // variant, succeeded, cost, change, machine time, change, code quality, change
  const FULL = [
    ["default", "8 of 9", "$2.11", "", "17m 20s", "", "0.80", ""],
    ["sonnet", "8 of 9", "$1.38", "−35%", "17m 50s", UNSURE, "0.79", UNSURE],
    ["haiku", "5 of 9", "$0.82", "−61%", "22m 20s", "+29%", "0.66", "−0.14"],
  ];
  const PART = [
    ["default", "3 of 4", "$2.24", "", "18m 40s", "", "0.80", ""],
    ["sonnet", "1 of 2", "$1.52", FEW, "18m 10s", FEW, "0.78", FEW],
    ["haiku", "1 of 1", "$0.90", FEW, "24m 00s", FEW, "0.70", FEW],
  ];
  const SPARSE = FULL.map((r, i) => [r[0], ["3 of 3", "2 of 3", "2 of 3"][i], r[2], i ? FEW : "", r[4], i ? FEW : "", r[6], i ? FEW : ""]);
  const LOST = [...FULL.slice(0, 2), ["haiku", "0 of 9", "", "", "", "", "", ""]];
  const LESS = FULL.map((r, i) => [r[0], ["5 of 6", "6 of 6", "4 of 6"][i], ...r.slice(2)]);
  const POOLS = [["default on studio", "8 of 9", "$2.11", "", "17m 20s", "", "0.80", ""], ["default on cloud", "8 of 9", "$1.74", "−18%", "21m 05s", "+22%", "0.81", UNSURE]];
  const measured = (state) => (state === "Two pools" ? POOLS : going(state) || halted(state) ? PART : state === "Too few runs" ? SPARSE : state === NEVER ? LOST : state === LEFT_OUT ? LESS : FULL);

  const delta = (text, name) => (!text ? "" : text === UNSURE || text === FEW ? `<span class="cap" style="white-space:nowrap">${text}</span>` : name === "score" ? I.plain(text) : C.change(text));
  const cell = (value, text, name) => (value ? `<div class="stack" style="gap:0;align-items:flex-end">${mono(value)}${delta(text, name)}</div>` : muted("—"));
  const NUM = [["Cost", "num"], ["Machine time", "num"], ["Code quality", "num"]];
  const cells = (r) => [cell(r[2], r[3]), cell(r[4], r[5]), cell(r[6], r[7], "score")];
  const facts = (r) => (r[2] ? [`${mono(r[2])} ${delta(r[3])}`, `${mono(r[4])} ${delta(r[5])}`, `Code quality ${mono(r[6])} ${delta(r[7], "score")}`] : ["No run succeeded, so no cost, time or score."]);

  function result(state, phone) {
    if (state === "Waiting") return `<section class="stack">${sectionHead("Result")}${empty("clock", "No runs yet", "Good things take turns.")}</section>`;
    const rows = measured(state);
    const few = state === "Too few runs" ? callout("attention", "info", "<b>Too few runs to conclude</b>: 1 run each on 3 tasks. Run more to tell the setups apart.") : state === "Different machines" ? callout("attention", "info", `<b>Machine times may show the machines</b>: most runs of ${mono("default")} were on ${mono("studio-1")}, most of ${mono("sonnet")} on ${mono("studio-2")}. Success, cost and scores do not depend on it.`) : "";
    const soFar = going(state) ? "So far. " : "";
    const note = `<p class="cap" style="max-width:88ch">${soFar}Each task is compared with itself, then the changes are combined. Cost, machine time and scores are those of the runs that succeeded.</p>`;
    const body = phone ? list(rows.map((r) => ({ title: mono(r[0]), facts: [`<b>${r[1]}</b> succeeded`, ...facts(r)] }))) : table(["Setup", ["Succeeded", "num"], ...NUM], rows.map((r) => [`<b style="font:500 14px var(--font-mono)">${r[0]}</b>`, `<b>${mono(r[1])}</b>`, ...cells(r)]));
    return `<section class="stack">${sectionHead("Result")}${few}${body}${note}</section>`;
  }

  // what each state's report says: next step, its line, the ranking [variant, why]
  const REPORTS = {
    "Too few runs": ["Run more", "sonnet looks cheaper, but one run each cannot tell it from luck.", [["sonnet", "Cheaper on all 3 tasks, failed once."], ["default", "Succeeded every time."], ["haiku", "Cheapest, failed once and scored lowest."]]],
    [NEVER]: ["Try on live runs", "sonnet costs 35% less and succeeds as often as the default. haiku never finished a task.", [["sonnet", "Same success and quality, 35% cheaper."], ["default", "Same success and quality."], ["haiku", "No run succeeded: the reviewer kept asking a person."]]],
  };
  REPORTS[LEFT_OUT] = ["Try on live runs", "On the 2 tasks that count, sonnet costs 35% less and never failed.", [["sonnet", "Every run succeeded, 35% cheaper."], ["default", "Failed once, same quality."], ["haiku", "61% cheaper, but 2 of 6 runs failed and quality fell."]]];
  REPORTS["Two pools"] = [null, "cloud costs 18% less at the same quality, and is slower.", [["default on cloud", "Same success and quality, 18% cheaper."], ["default on studio", "Same success and quality, faster."]]];
  const REPORT = ["Try on live runs", "sonnet costs 35% less and succeeds as often as the default.", [["sonnet", "Same success and quality, 35% cheaper."], ["default", "Same success and quality."], ["haiku", "61% cheaper, but 4 of 9 runs failed and quality fell."]]];
  const STEPS = ["Ship", "Try on live runs", "Run more", "Drop"];
  const OPENS = { "Run more": "Comparison's chat: Run more proposed", "Try on live runs": "Comparison's chat: Try on live runs proposed" };
  /** The next steps: the recommended one first and primary, each opening the chat with its request sent. */
  function steps(state, pick) {
    const off = state === "Experiment ended" || state === GONE;
    const one = (s) => I.chatAct(s, who(state), { size: "sm", variant: s === pick ? "default" : "secondary", admin: s !== "Run more", disabled: off, to: ["chat", OPENS[s] ?? "Comparison's chat: starting"] });
    if (!pick) return "";
    return [pick, ...STEPS.filter((s) => s !== pick)].filter(Boolean).map(one).join("");
  }
  function report(state) {
    const title = sectionHead("Report");
    if (going(state)) return "";
    if (halted(state)) return `<section class="stack">${title}<div class="stack" style="align-items:center">${empty("coffee", "No report", "Half a race still has a leader.")}<p class="cap" style="font-size:14px;text-align:center">A comparison that ended before its last run is not analysed by itself.</p></div></section>`;
    if (state === SCORING) return `<section class="stack">${title}${callout("neutral", "time", "4 runs left to score. The report is written by itself after that.")}</section>`;
    const [pick, line, ranking] = REPORTS[state] ?? REPORT;
    const open = state === "Report open";
    const link = `<a class="fx-link-mono" href="#"${go("improve-comparison", open ? "Finished" : "Report open")} style="font:14px var(--font-sans)">${open ? "Hide the report" : "Read the report"}</a>`;
    const ranked = `<ol style="margin:0;padding-left:20px;display:grid;gap:4px">${ranking.map(([name, reason]) => `<li><b style="font:500 14px var(--font-mono)">${name}</b> <span class="cap" style="font-size:14px">${reason}</span></li>`).join("")}</ol>`;
    const whole = open ? `<div class="fx-report" style="border-top:1px solid var(--border);padding-top:12px"><p>27 runs on 3 past tasks, 9 per setup.</p><ul><li>sonnet's reviews found the same defects as the default's on 2 of 3 tasks, and one more on <b>Tidy the header</b>.</li><li>haiku missed the failing edge case of <b>Retry flaky checks once</b> in all 3 runs, and its fixes cost another round.</li><li>Machine time does not separate sonnet from the default.</li></ul><p>Past tasks cannot show how people take its reviews: give sonnet a share of the live runs before shipping it.</p></div>` : "";
    const head = `<div class="row" style="gap:8px">${pick ? `<span class="cap">Next step</span><b>${pick}</b><span class="cap">·</span>` : ""}<span class="cap">1 hour ago · <a class="fx-link-mono" href="#"${go("run")} style="font:inherit">analysis run</a></span></div>`;
    return `<section class="stack">${title}${card(`<div class="stack" style="gap:12px">${head}<p style="margin:0;font-weight:500;max-width:72ch">${line}</p>${ranked}<div class="row" style="gap:8px 12px">${steps(state, pick)}${link}</div>${whole}</div>`)}</section>`;
  }

  // per task: title, copied from, runs and figures of each variant once all ended
  const BY_TASK = [
    ["Retry flaky checks once", "#214", [["default", "ppf", "$2.31", "", "19m 00s", "", "0.79", ""], ["sonnet", "ppp", "$1.50", "−35%", "19m 20s", "+2%", "0.80", "+0.01"], ["haiku", "fpf", "$0.90", "−61%", "24m 30s", "+29%", "0.62", "−0.17"]]],
    ["Tidy the header", "#210", [["default", "ppp", "$0.62", "", "6m 10s", "", "0.88", ""], ["sonnet", "ppp", "$0.38", "−39%", "6m 00s", "−3%", "0.88", "0"], ["haiku", "ppp", "$0.21", "−66%", "7m 20s", "+19%", "0.78", "−0.1"]]],
    ["Paginate the run list", "#198", [["default", "ppp", "$3.40", "", "27m 05s", "", "0.74", ""], ["sonnet", "pfp", "$2.26", "−34%", "28m 00s", "+3%", "0.70", "−0.04"], ["haiku", "pff", "$1.35", "−60%", "35m 10s", "+30%", "0.59", "−0.15"]]],
  ];
  const SO_FAR = { default: ["ppf", "pqq", "qqq"], sonnet: ["pfq", "qqq", "qqq"], haiku: ["pqq", "rqq", "qqq"] };
  /** With two pools, each task's setups are the default on each: the same figures, moved by the pool. */
  const ON_CLOUD = [["$1.89", "23m 10s"], ["$0.51", "7m 30s"], ["$2.79", "33m 00s"]];
  const onPools = ([first, second], [cost, time]) => [["default on studio", ...first.slice(1)], ["default on cloud", second[1], cost, "−18%", time, "+22%", second[6], second[7]]];
  function byTask(state, phone) {
    if (state === "Waiting") return "";
    const tasks = state === "Two pools" ? BY_TASK.map(([title, key, variants], i) => [title, key, onPools(variants, ON_CLOUD[i])]) : BY_TASK;
    const partial = going(state) || halted(state);
    const runsOf = (r, i) => {
      if (state === NEVER && r[0] === "haiku") return "fff";
      if (!partial) return state === "Too few runs" ? r[1][1] : r[1];
      const each = SO_FAR[r[0]][i];
      return halted(state) ? each.replace(/[qr]/g, "") : each;
    };
    const known = (runs, r) => (runs.includes("p") ? cells(partial || state === "Too few runs" ? r.map((v, i) => ([3, 5, 7].includes(i) && v ? FEW : v)) : r) : [muted("—"), muted("—"), muted("—")]);
    const out = state === LEFT_OUT ? `<span class="cap">Left out: Its run succeeded without reaching the experiment's code, so it measured nothing of a variant.</span>` : "";
    const rows = tasks.flatMap(([title, key, variants], i) => {
      const group = { group: `<span class="row" style="gap:4px 8px"><b>${title}</b>${taskRef(key)}${i === 2 ? out : ""}</span>` };
      return i === 2 && out ? [group] : [group, ...variants.map((r) => { const runs = runsOf(r, i); return [mono(r[0]), I.dots(runs), ...known(runs, r)]; })];
    });
    const narrow = tasks.map(([title, key, variants], i) => `<div class="stack" style="gap:4px"><span class="row" style="gap:8px"><b style="font-weight:500">${title}</b>${mono(key)}</span>${i === 2 && out ? out : list(variants.map((r) => { const runs = runsOf(r, i); return { title: mono(r[0]), facts: [I.dots(runs), ...(runs.includes("p") ? [mono(r[2]), mono(r[4]), mono(r[6])] : [])] }; }))}</div>`).join("");
    return `<section class="stack">${sectionHead("By task")}${phone ? narrow : table(["Setup", "Runs", ...NUM], rows)}</section>`;
  }

  // the runs, newest first: status, state, task, variant, version, time, cost, ended, a note
  const DONE = [
    ["passed", "Succeeded", "#214", "sonnet", "4f2a9c1", "19m 20s", "$1.50", "35 minutes ago"],
    ["failed", "Failed", "#214", "sonnet", "4f2a9c1", "22m 10s", "$1.71", "1 hour ago"],
    ["passed", "Succeeded", "#214", "haiku", "9a03f2e", "24m 30s", "$0.90", "1 hour ago"],
    ["passed", "Succeeded", "#210", "default", "9a03f2e", "6m 10s", "$0.62", "4 days ago", "Done before this comparison"],
    ["passed", "Succeeded", "#214", "default", "9a03f2e", "19m 00s", "$2.31", "4 days ago", "Done before this comparison"],
  ];
  const NOW = ["running", "Running", "#210", "haiku", "4f2a9c1", "3m 02s", "$0.11", "—"];
  const CUT = ["queued", "Stopped", "#210", "haiku", "4f2a9c1", "4m 40s", "$0.14", "30 minutes ago", "Counts in no result"];
  function runs(state, phone) {
    if (state === "Waiting") return "";
    const failed = ([, , ...r]) => ["failed", "Failed", ...r];
    const done = state === "Two pools" ? DONE.map((r, i) => [r[0], r[1], r[2], `default on ${i % 2 ? "cloud" : "studio"}`, ...r.slice(4)]) : state === "Too few runs" ? DONE.filter((r) => r[0] === "passed") : state === NEVER ? DONE.map((r) => (r[3] === "haiku" ? failed(r) : r)) : DONE;
    const rows = [...(going(state) ? [NOW] : state === "Stopped" ? [CUT] : []), ...done];
    const count = going(state) ? 8 : halted(state) ? 7 : state === "Too few runs" ? 9 : state === LEFT_OUT ? 19 : state === "Two pools" ? 18 : 27;
    const status = (r) => `<div class="stack" style="gap:0"><span class="row" style="gap:6px">${dot(r[0])}${r[1]}</span>${r[8] ? `<span class="cap">${r[8]}</span>` : ""}</div>`;
    const body = phone
      ? list(rows.map((r) => ({ title: `${dot(r[0])} ${r[1]}`, facts: [mono(r[2]), mono(r[3]), mono(r[5]), mono(r[6]), r[7], ...(r[8] ? [r[8]] : [])], to: ["run"] })))
      : table(["Status", "Task", "Setup", "Workflow version", ["Machine time", "num"], ["Cost", "num"], ["Ended", "num"]], rows.map((r) => ({ cells: [status(r), taskRef(r[2]), mono(r[3]), muted(mono(r[4])), mono(r[5]), mono(r[6]), muted(r[7])], to: ["run"] })));
    return `<section class="stack">${sectionHead("Runs", count)}${body}${count > rows.length ? `<div>${btn("Show more", { size: "sm", icon: "more" })}</div>` : ""}</section>`;
  }

  const CHIP = { Waiting: ["queued", "Waiting"], Stopped: ["failed", "Stopped"], "Ended early": ["failed", "Ended early"], [SCORING]: ["running", "Scoring"] };
  function head(state, phone) {
    const w = who(state);
    const count = state === "Waiting" ? "0 of 27" : going(state) || halted(state) ? "7 of 27" : state === "Too few runs" ? "9 of 9" : state === LEFT_OUT ? "19 of 19" : state === "Two pools" ? "18 of 18" : "27 of 27";
    const cost = { "0 of 27": "", "7 of 27": "$11.65", "9 of 9": "$12.93", "19 of 19": "$22.40", "18 of 18": "$34.65", "27 of 27": "$39.86" }[count];
    const quiet = (html) => `<span class="cap" style="font-size:14px">${html}</span>`;
    const each = state === "Too few runs" ? "1 run each" : "3 runs each";
    const again = I.act("Compare again", w, { icon: "compare", disabled: state === "Experiment ended" || state === GONE || state === "Ended early", to: ["improve-comparisons-new", "From an experiment"] });
    const stop = I.act("Stop comparison", w, { icon: "stop", variant: "destructive", to: ["improve-comparison", "Stop asks first"] });
    const chat = I.chatAct("Chat", w, { to: ["chat", "Comparison's chat: starting"] });
    const analyze = I.chatAct("Analyze", w, { variant: "default" });
    const below = {
      Waiting: callout("neutral", "time", "<b>Waiting for a turn.</b> 10 or more ready tasks wait too, and every 4th start goes to a background run. 1 comparison is ahead of this one."),
      "Ended early": callout("attention", "info", `<b>Ended early</b>: The project no longer declares the experiment ${NAME}. What ran is kept.`),
      "Experiment ended": callout("neutral", "info", `The experiment has ended: the project no longer declares ${mono(NAME)} with these variants. This comparison is kept with its runs.`),
      [GONE]: callout("neutral", "info", "The project no longer declares its experiment, one of its variants or one of its runner pools. This comparison is kept with its runs."),
    }[state] ?? "";
    const pools = state === "Two pools";
    return I.head({
      above: pools ? "Comparison of runner pools" : `Comparison of experiment <a href="#"${go("improve-experiment")}>${mono(NAME)}</a>`,
      title: pools ? `${mono("default on cloud")} against ${mono("default on studio")}` : `${mono("sonnet")} and ${mono("haiku")} against ${mono("default")}`,
      facts: chip(...(CHIP[state] ?? (going(state) ? ["running", "Running"] : ["passed", "Finished"])), { sm: false }) + quiet(`${mono(count)} runs done`) + quiet(`3 tasks, ${each}`) + (pools ? "" : quiet(`On ${mono("studio")}`)) + (cost ? quiet(`${mono(cost)}${going(state) ? " so far" : ""}`) : "") + quiet(`Started by ${DATA.me.name} ${going(state) ? "2 hours ago" : "yesterday"}`),
      main: halted(state) ? analyze : chat,
      second: going(state) ? stop : halted(state) ? chat : again,
      rows: halted(state) && !going(state) ? [["compare", "Compare again"]] : undefined,
      below,
      phone,
    });
  }
  function body(state, phone) {
    if (state === "Loading") return loading("Loading the comparison…");
    if (state === "Error") return errorBox("Could not load the comparison: the API did not answer.");
    return head(state, phone) + result(state, phone) + report(state) + byTask(state, phone) + runs(state, phone);
  }
  const over = (state) => (state === "Stop asks first" ? dialog("Stop this comparison?", `<p style="margin:0">Its run in progress is stopped, and the 19 others never start. The 7 that ended stay, with their results.</p><p class="cap" style="margin:0;font-size:14px">Comparing again later runs only what is missing.</p>`, btn("Cancel", { icon: "close" }) + btn("Stop comparison", { variant: "destructive", icon: "stop" })) : "");
  const more = sheet([{ row: ["stop", "Stop comparison"], danger: true }], "More actions");

  screen({
    id: "improve-comparison",
    area: "Improve",
    name: "Improve: a comparison",
    tab: "Improve",
    note: "One comparison: how often each setup succeeded first, then its cost, time and scores against the reference. The pool is named once when all setups share it, else in each setup's name. Once every run is scored an agent ranks the setups and names the next step; each button opens the chat with that request sent.",
    states: STATES,
    desktop: (state) => I.desktop({ view: "Comparisons", sub: state === "Two pools" ? "Runner pools" : NAME, subTo: ["improve-comparison"], body: body(state, false), who: who(state) }) + over(state) + (state === "Member" ? I.why("member", true) : ""),
    phone: (state) => I.phone({ view: "Comparisons", body: body(state, true), who: who(state), detail: true }) + over(state) + (state === "More actions sheet" ? more : ""),
    narrow: () => ({ back: true, title: "Comparisons", line: "atlas" }),
  });
})();
