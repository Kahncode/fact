// Improve: a benchmark task's page (web/src/components/improve/benchmark-task.tsx): where it stands and how its latest
// runs went, then Results (`MeasureChart` for every measure alike, and the History they number), Runs, and Task.
(() => {
  const C = INSIGHT_CHARTS;
  const I = IMPROVE;
  const TITLE = "Retry flaky checks once";
  // first run, what changed, its workflow version, runs, cost [low, median, high], change, minutes [low, median, high], change, code quality, change
  const HISTORY = [
    ["Nov 30", "First runs", "", "ppp", [2.5, 2.9, 3.4], "", [19, 22, 26], "", 0.71, ""],
    ["Dec 3", "Workflow changed", "9a03f2e", "ppp", [2.4, 2.8, 3.1], "−3%", [18, 21, 25], "−5%", 0.74, "+4%"],
    ["Dec 8", "fact 0.28.0", "", "ppp", [2.5, 2.7, 3.0], "−4%", [18, 20, 23], "−5%", 0.74, "0%"],
    ["Dec 13", "claude-code 2.4.0", "", "ppp", [2.3, 2.6, 2.9], "−4%", [17, 20, 22], "0%", 0.76, "+3%"],
    ["Dec 17", "Workflow changed", "4f2a9c1", "ppp", [2.4, 2.62, 2.8], "+1%", [18, 20, 21], "0%", 0.78, "+3%"],
    ["Dec 21", "Model: sonnet", "", "ppf", [2.1, 2.31, 2.6], "−12%", [16, 19, 20], "−5%", 0.79, "+1%"],
  ];
  const COMPARED = [["Dec 22", "tool", "ppp", "$1.90", "−18%", "17m 30s", "−8%", "0.80", "+1%"], ["Dec 22", "default", "ppf", "$2.31", "", "19m 00s", "", "0.79", ""]];
  const STATES = ["Results", "A version hovered", "All scores", "A comparison", "Long history", "Runs", "Task", "Written by hand", "First runs", "Never run", "Delete asks first", "Loading", "Error", "Public visitor"];
  const MARKS = HISTORY.slice(1).map((_, i) => ({ index: i + 1, label: String(i + 1) }));
  const flat = (v) => ({ low: v, median: v, high: v });
  const spreadOf = ([low, median, high]) => ({ low, median, high });
  const around = (k) => (h) => ({ low: k(h) - 5, median: k(h), high: k(h) + 5 });

  // every measure: its name, its value, its change, a column per version, its axis
  const MEASURES = [
    ["Succeeded", "2 of 3", "", HISTORY.map((h) => flat((h[3].split("p").length - 1) / 3)), { fmt: (t) => `${Math.round(t * 100)}%`, max: 1 }],
    ["Cost", "$2.31", C.change("−12%"), HISTORY.map((h) => spreadOf(h[4])), { fmt: (t) => `$${t}` }],
    ["Machine time", "19m 00s", C.change("−5%"), HISTORY.map((h) => spreadOf(h[6])), { fmt: (t) => `${t}m` }],
    ["Code quality", "0.79", I.plain("+1%"), HISTORY.map(around((h) => h[8] * 100)), { fmt: (t) => t / 100, max: 100 }],
  ];
  const MORE = [["CI fixes", "1", I.plain("0%"), [2, 1, 1, 1, 1, 1].map(flat), {}], ["Review rounds", "1", I.plain("0%"), [2, 2, 1, 1, 1, 1].map(flat), {}]];
  function chart([title, value, delta, cols, axis], phone, hover) {
    const svg = C.narrow(() => C.spread(cols, { labels: HISTORY.map((h) => h[0]), marks: phone ? [] : MARKS, height: phone ? 60 : 84, ...axis }), phone ? 172 : 420);
    const tip = hover ? C.tip("claude-code 2.4.0", [["var(--sage-ink)", "Median", "$2.60"], ["var(--sage)", "Lowest to highest", "$2.30 – $2.90"], ["", "Runs", "3"]], { index: 3, count: 6 }) : "";
    return card(`<section class="fx-chart" style="gap:4px"><span class="fx-label">${title}</span><div class="row" style="gap:8px;align-items:baseline"><b style="font:700 18px var(--font-mono)">${value}</b>${delta}</div><div class="fx-plot-area">${svg}${tip}</div></section>`);
  }
  function charts(state, phone) {
    const all = state === "All scores";
    const cards = [...MEASURES, ...(all ? MORE : [])].map((m) => chart(m, phone, state === "A version hovered" && m[0] === "Cost" && !phone));
    const caption = `Line: the median of each version's runs. Band: lowest to highest run.${phone ? "" : " Numbers mark the changes below."}`;
    return `<div style="display:grid;gap:${phone ? 8 : 16}px;grid-template-columns:repeat(2,minmax(0,1fr))">${cards.join("")}</div><div class="row" style="gap:12px">${btn(all ? "Show fewer scores" : "Show 2 more scores", { size: "sm" })}<span class="cap">${caption}</span></div>`;
  }

  const NUM = [["Cost", "num"], ["Machine time", "num"], ["Code quality", "num"], ["First run", "num"]];
  const cell = (value, delta) => `<span style="white-space:nowrap">${mono(value)} ${delta}</span>`;
  /** The history (`HistoryTable`), newest first: what changed, the runs that followed, what they measured. */
  function history(phone) {
    const rows = HISTORY.map((h, i) => [h, i]).reverse();
    if (phone) return list(rows.map(([h, i]) => ({ title: `${i ? `${i}. ` : ""}${h[1]}`, facts: [I.dots(h[3]), cell(C.usd(h[4][1]), h[5] ? C.change(h[5]) : ""), cell(`${h[6][1]}m 00s`, h[7] ? C.change(h[7]) : ""), h[0]] })));
    return table([["#", "num"], "What changed", "Runs", ...NUM], rows.map(([h, i]) => [muted(mono(i || "–")), `${h[1]} ${h[2] ? `<span class="cap" style="font-family:var(--font-mono)">${h[2]}</span>` : ""}`, I.dots(h[3]), cell(C.usd(h[4][1]), h[5] ? C.change(h[5]) : ""), cell(`${h[6][1]}m 00s`, h[7] ? C.change(h[7]) : ""), cell(h[8], h[9] ? I.plain(h[9]) : ""), muted(h[0])]));
  }
  /** A comparison's lines: each variant's runs, against the default's, with every version they ran on. */
  function comparison(phone) {
    if (phone) return list(COMPARED.map((c) => ({ title: mono(c[1]), facts: [I.dots(c[2]), cell(c[3], c[4] ? C.change(c[4]) : ""), cell(c[5], c[6] ? C.change(c[6]) : ""), c[0]] })));
    return table(["Variant", "Ran on", "Runs", ...NUM], COMPARED.map((c) => [mono(c[1]), muted(`Workflow ${mono("4f2a9c1")}, fact 0.28.0, fact 0.28.1`), I.dots(c[2]), cell(c[3], c[4] ? C.change(c[4]) : ""), cell(c[5], c[6] ? C.change(c[6]) : ""), cell(c[7], c[8] ? I.plain(c[8]) : ""), muted(c[0])]));
  }
  function results(state, phone) {
    const compared = state === "A comparison";
    const title = `<div class="fx-section-h" style="align-items:center;flex-wrap:wrap"><h4>History</h4>${seg(["Timeline", "verify_tool"], compared ? "verify_tool" : "Timeline")}</div>`;
    const earlier = state === "Long history" ? `<div>${btn("Show earlier", { size: "sm" })}</div>` : "";
    return `${charts(state, phone)}<section class="stack">${title}${compared ? comparison(phone) : history(phone)}</section>${earlier}`;
  }

  /** The runs (`BenchmarkRuns`), newest first: [status, state, what changed, time, cost, queued]. */
  function runs(rows, phone) {
    if (phone) return list(rows.map((r) => ({ title: `${dot(r[0])} ${r[1]}`, facts: [r[2], mono(r[3]), mono(r[4]), r[5]], to: ["run"] })));
    return table(["Status", "What changed", ["Machine time", "num"], ["Cost", "num"], ["Queued", "num"]], rows.map((r) => ({ cells: [`<span class="row" style="gap:6px">${dot(r[0])}${r[1]}</span>`, r[2], mono(r[3]), mono(r[4]), muted(r[5])], to: ["run"] })));
  }
  const RUNS = [["failed", "Failed", "Model: sonnet", "16m 02s", "$2.10", "4 days ago"], ["passed", "Succeeded", "Model: sonnet", "19m 00s", "$2.31", "4 days ago"], ["passed", "Succeeded", "Model: sonnet", "20m 11s", "$2.60", "4 days ago"], ["passed", "Succeeded", "Workflow changed", "20m 04s", "$2.62", "last week"], ["passed", "Succeeded", "Workflow changed", "18m 20s", "$2.40", "last week"]];
  const FIRST = [["queued", "Queued", "First runs", "—", "—", "12 minutes ago"], ["running", "Running", "First runs", "6m 00s", "$0.71", "12 minutes ago"], ["passed", "Succeeded", "First runs", "18m 10s", "$2.24", "32 minutes ago"]];

  /** The Task tab: its text as a task's page shows it, beside where it came from and the commit it starts at. */
  function text(phone, written) {
    const label = written ? "Description" : "Description, as copied";
    const words = `<p>A check marked flaky that fails runs again, once. The step fails only when both attempts fail.</p><p>Keep the first failure's log beside the retry's, so a person can see both.</p><h3>Acceptance criteria</h3><ul><li>A flaky check that passes on its second attempt passes.</li><li>Both logs show on the step.</li></ul>`;
    const box = `<section class="fx-surface fx-desc"><div class="h"><span class="fx-label">${label}</span>${btn("", { icon: "copy", variant: "ghost", size: "icon-xs", aria: "Copy the description" })}</div><div class="b">${words}</div></section>`;
    const facts = [["Copied from", written ? muted("Written by hand") : taskRef("gh:acme/atlas#214")], ["Type", "feature"], ["Complexity", "standard"], ["Starts at", `<a class="fx-link-mono" href="#">3e91b0a</a>`], ["Added", "25 days ago"]];
    const side = `<dl class="fx-tside${phone ? " narrow" : ""}">${facts.map(([term, value]) => `<div><dt>${term}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
    return phone ? box + card(side) : `<div style="display:grid;grid-template-columns:minmax(0,1fr) 232px;gap:32px;align-items:start">${box}${side}</div>`;
  }

  const who = (state) => (state === "Public visitor" ? "public" : "admin");
  function body(state, phone) {
    if (state === "Loading") return loading("Loading the benchmark task…");
    if (state === "Error") return errorBox("Could not load the benchmark task.");
    const never = state === "Never run", first = state === "First runs", written = state === "Written by hand";
    const status = never ? ["queued", "Never run"] : first ? ["running", "Running, 1 of 3"] : ["passed", "Up to date"];
    const latest = never ? "" : `<span class="row" style="gap:8px">${I.dots(first ? "prq" : "ppf")}<span class="cap" style="font-size:14px">${first ? "1 of 1 succeeded, 32 minutes ago" : "2 of 3 succeeded, 4 days ago"}</span></span>`;
    const top = I.head({
      above: written ? "Benchmark, written by hand" : `Benchmark of ${taskRef("#214")}`,
      title: TITLE,
      facts: chip(...status, { sm: false }) + latest,
      main: I.act("Run", who(state), { icon: "start", variant: "default", disabled: !never }),
      more: I.act("Delete", who(state), { icon: "delete", variant: "destructive" }),
      phone,
    });
    const tab = state === "Runs" ? 1 : state === "Task" || written ? 2 : 0;
    const names = ["Results", state === "Long history" ? "Runs" : `Runs ${never ? 0 : first ? 3 : 24}`, "Task"];
    const shown = tab === 2 ? text(phone, written)
      : tab === 1 ? runs(RUNS, phone)
      : never ? empty("clock", "No runs yet", "It takes a few laps.", phone ? "section" : "page")
      : first ? `<section class="stack">${sectionHead("First runs")}<p class="cap" style="font-size:14px">Each version is run 3 times, so one lucky run decides nothing. They start behind the ready tasks.</p>${runs(FIRST, phone)}</section>`
      : results(state, phone);
    return top + contentTabs(names, names[tab]) + shown;
  }
  const confirm = (state) => (state === "Delete asks first" ? dialog("Delete this benchmark task?", `<p style="margin:0">It leaves the benchmarks and is never run again. This cannot be undone.</p><p class="cap" style="margin:0;font-size:14px">The runs it had stay, with their results.</p>`, btn("Cancel") + btn("Delete", { variant: "destructive", icon: "delete" })) : "");

  screen({
    id: "improve-benchmark",
    area: "Improve",
    name: "Improve: a benchmark task",
    tab: "Improve",
    note: "One benchmark task: every measure in the same chart, and the history of what changed with the runs that followed. Run is off while nothing changed since its last runs.",
    states: STATES,
    desktop: (state) => I.desktop({ view: "Benchmarks", sub: TITLE, subTo: ["improve-benchmark"], body: body(state, false), who: who(state) }) + confirm(state),
    phone: (state) => I.phone({ view: "Benchmarks", body: body(state, true), who: who(state), detail: true }) + confirm(state),
    narrow: () => ({ back: true, title: "Benchmarks", line: "atlas" }),
  });
})();
